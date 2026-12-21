"""Fallback de Groq: ante un 429 de la key principal se usa la de respaldo."""

from types import SimpleNamespace

import httpx
import pytest
from openai import OpenAI, RateLimitError

import llm_cliente
from llm_cliente import ClienteGroqConRespaldo, crear_cliente


TPM = ("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service tier `on_demand` "
       "on tokens per minute (TPM): Limit 8000, Used 6311, Requested 1893. Please try again in 1.529999999s.")
TPD = ("Rate limit reached for model `openai/gpt-oss-120b` in organization `org_x` service tier `on_demand` "
       "on tokens per day (TPD): Limit 200000, Used 198467, Requested 1828. Please try again in 2m7.44s.")


def _error_429(mensaje=TPD, headers=None):
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    return RateLimitError(mensaje, response=httpx.Response(429, request=req, headers=headers), body=None)


class Falso:
    def __init__(self, nombre, falla=False, error=None):
        self.nombre, self.falla, self.error, self.llamadas = nombre, falla, error, 0
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kwargs):
        self.llamadas += 1
        if self.falla:
            raise self.error or _error_429()
        return f"respuesta de {self.nombre}"


class Reloj:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_usa_la_principal_si_responde():
    p, r = Falso("principal"), Falso("respaldo")
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)])
    assert c.chat.completions.create(model="m") == "respuesta de principal"
    assert r.llamadas == 0 and c.ultimo_usado == "principal"


def test_429_pasa_a_respaldo_y_pausa_la_principal():
    reloj = Reloj()
    p, r = Falso("principal", falla=True), Falso("respaldo")
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], reloj=reloj)
    assert c.create(model="m") == "respuesta de respaldo"
    assert c.create(model="m") == "respuesta de respaldo"
    assert p.llamadas == 1  # en pausa: no se gasta otra llamada fallida
    reloj.t += 128  # TPD: "try again in 2m7.44s"
    p.falla = False
    assert c.create(model="m") == "respuesta de principal"


def test_limite_por_minuto_pausa_solo_unos_segundos():
    reloj = Reloj()
    p, r = Falso("principal", falla=True, error=_error_429(TPM)), Falso("respaldo")
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], reloj=reloj)
    assert c.create(model="m") == "respuesta de respaldo"
    reloj.t += 2  # TPM: "try again in 1.53s"
    p.falla = False
    assert c.create(model="m") == "respuesta de principal"


@pytest.mark.parametrize("error, tipo, espera", [
    (_error_429(TPM), "TPM", 1.53),
    (_error_429(TPD), "TPD", 127.44),
    (_error_429("... per day (RPD) ... Please try again in 1h2m3s."), "RPD", 3723),
    (_error_429("... per minute (TPM) ... Please try again in 840ms. Need more tokens?"), "TPM", 0.84),
    (_error_429("... per minute (TPM) ... Please try again in 1m2.5s."), "TPM", 62.5),
    (_error_429("limite", headers={"retry-after": "7"}), "desconocido", 7),
    (_error_429("limite"), "desconocido", llm_cliente.PAUSA_POR_DEFECTO_S),
])
def test_leer_limite(error, tipo, espera):
    t, s = llm_cliente.leer_limite(error)
    assert t == tipo and s == pytest.approx(espera, abs=0.01)


def test_si_ambas_tienen_429_propaga_el_error():
    c = ClienteGroqConRespaldo([("principal", Falso("p", falla=True)), ("respaldo", Falso("r", falla=True))])
    with pytest.raises(RateLimitError):
        c.create(model="m")


def test_otros_errores_no_cambian_de_key():
    r = Falso("respaldo")
    c = ClienteGroqConRespaldo([("principal", Falso("p", falla=True, error=ValueError("400"))), ("respaldo", r)])
    with pytest.raises(ValueError):
        c.create(model="m")
    assert r.llamadas == 0


def test_crear_cliente_sin_reintentos_ocultos():
    """Ninguna key reintenta sola en el SDK: las esperas las hace y las mide llm_cliente."""
    solo = crear_cliente("k1", None)
    assert [n for n, _ in solo._clientes] == ["principal"]
    c = crear_cliente("k1", ["k2", "", "k3"])
    assert [n for n, _ in c._clientes] == ["principal", "respaldo 1", "respaldo 2"]
    assert all(x.max_retries == 0 for _, x in c._clientes)


def test_mide_la_espera_por_cuota():
    reloj = Reloj()
    dormidas = []

    def dormir(s):
        dormidas.append(s)
        reloj.t += s

    p, r = Falso("p", falla=True, error=_error_429(TPM)), Falso("r", falla=True, error=_error_429(TPM))
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], reloj=reloj, dormir=dormir)
    llm_cliente.tomar_espera_ms()

    def libera_tras_esperar(**kw):  # tras la espera, la principal ya responde
        if reloj.t >= 1.5:
            return "ok"
        raise _error_429(TPM)

    p.create = libera_tras_esperar
    assert c.create(model="m") == "ok"
    assert dormidas == [pytest.approx(1.53, abs=0.01)]
    assert llm_cliente.tomar_espera_ms() == pytest.approx(1530, abs=10)
    assert llm_cliente.tomar_espera_ms() == 0  # se reinicia al leerla


def test_espera_con_tope_y_luego_propaga_el_429():
    reloj = Reloj()

    def dormir(s):
        reloj.t += s

    c = ClienteGroqConRespaldo([("principal", Falso("p", falla=True)), ("respaldo", Falso("r", falla=True))],
                               reloj=reloj, dormir=dormir)
    with pytest.raises(RateLimitError):
        c.create(model="m")  # TPD: 127 s > tope de 60 s, no espera
    assert reloj.t == 0


def test_errores_transitorios_reintentan_en_la_misma_key():
    from openai import APIConnectionError
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    p, r = Falso("p"), Falso("r")
    intentos = []

    def inestable(**kw):
        intentos.append(1)
        if len(intentos) < 2:
            raise APIConnectionError(request=req)
        return "ok"

    p.create = inestable
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], dormir=lambda s: None)
    assert c.create(model="m") == "ok" and r.llamadas == 0


def test_medidor_separa_latencia_y_espera():
    from metricas import MedidorTurno, resumir
    m = MedidorTurno("c1")
    m.registrar_llamada_llm(SimpleNamespace(usage=None), 12000, espera_limite_ms=9000)
    fila = m.fila(12500, 12500)
    assert fila["latencia_llm_ms"] == 3000 and fila["espera_limite_ms"] == 9000
    otra = MedidorTurno("c2").fila(2000, 2000)
    res = resumir([{**fila, "latencia_total_ms": 12500}, {**otra, "llamadas_llm": 0}])
    assert res["espera_limite"]["turnos_afectados"] == 1
    assert res["latencia_total_sin_limites"]["p95_ms"] < res["latencia_total_cliente"]["p95_ms"]


def test_keys_de_respaldo_en_orden():
    entorno = {"GROQ_API_KEY_RESPALDO_2": "b", "GROQ_API_KEY_RESPALDO": "a", "GROQ_API_KEY_RESPALDO_3": ""}
    assert llm_cliente.keys_de_respaldo(entorno) == ["a", "b"]


def test_tres_keys_pasa_a_la_tercera():
    p, r1, r2 = Falso("p", falla=True), Falso("r1", falla=True), Falso("r2")
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo 1", r1), ("respaldo 2", r2)])
    assert c.create(model="m") == "respuesta de r2" and c.ultimo_usado == "respaldo 2"


def _error_status(codigo):
    from openai import APIStatusError
    req = httpx.Request("POST", "https://api.cerebras.ai/v1/chat/completions")
    return APIStatusError("Payment required", response=httpx.Response(codigo, request=req), body=None)


@pytest.mark.parametrize("codigo", [401, 402, 403])
def test_key_sin_creditos_o_revocada_pasa_a_la_siguiente(codigo):
    """16/11: una key gratuita de Cerebras se quedó sin créditos (402) y cortaba la llamada."""
    reloj = Reloj()
    p, r = Falso("principal", falla=True, error=_error_status(codigo)), Falso("respaldo")
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], reloj=reloj)
    assert c.create(model="m") == "respuesta de respaldo"
    assert c.create(model="m") == "respuesta de respaldo" and p.llamadas == 1  # apartada por horas


def test_otro_error_http_se_propaga():
    p = Falso("principal", falla=True, error=_error_status(400))
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", Falso("respaldo"))])
    with pytest.raises(Exception):
        c.create(model="m")


def test_cliente_mixto_usa_el_modelo_de_cada_proveedor():
    """Regresiones con Groq y Cerebras gratuitas en un solo cliente: cada key con su nombre de modelo."""
    vistos = []

    class ConModelo(Falso):
        def create(self, **kwargs):
            vistos.append((self.nombre, kwargs["model"]))
            return super().create(**kwargs)

    g, c = ConModelo("groq", falla=True), ConModelo("cerebras")
    cliente = ClienteGroqConRespaldo([("groq 1", g, "openai/gpt-oss-120b"), ("cerebras 1", c, "gpt-oss-120b")])
    assert cliente.create(model="openai/gpt-oss-120b") == "respuesta de cerebras"
    assert vistos == [("groq", "openai/gpt-oss-120b"), ("cerebras", "gpt-oss-120b")]


class FalsoConCuota:
    """Cliente con encabezados de cuota, como el SDK real (with_raw_response)."""

    def __init__(self, nombre, headers, total_tokens=3000):
        self.nombre, self.headers, self.llamadas = nombre, headers, 0
        self.total_tokens = total_tokens
        self.chat = SimpleNamespace(completions=SimpleNamespace(with_raw_response=self))

    def create(self, **kwargs):
        self.llamadas += 1
        respuesta = SimpleNamespace(texto=f"respuesta de {self.nombre}",
                                    usage=SimpleNamespace(total_tokens=self.total_tokens))
        return SimpleNamespace(headers=self.headers, parse=lambda: respuesta)


def test_aparta_la_key_antes_de_agotar_los_tokens_del_minuto():
    """18/12: si a la key no le alcanzan los tokens para otra llamada, la siguiente va directo a la otra key."""
    reloj = Reloj()
    p = FalsoConCuota("principal", {"x-ratelimit-remaining-tokens": "2000", "x-ratelimit-reset-tokens": "7.5s"})
    r = FalsoConCuota("respaldo", {"x-ratelimit-remaining-tokens": "60000", "x-ratelimit-reset-tokens": "1s"})
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], reloj=reloj, dormir=lambda s: None)
    assert c.create(model="m").texto == "respuesta de principal"
    assert c.create(model="m").texto == "respuesta de respaldo" and p.llamadas == 1  # sin un 429 de por medio
    reloj.t = 8.0
    assert c.create(model="m").texto == "respuesta de principal"


def test_aparta_la_key_sin_solicitudes_del_dia_con_encabezados_de_cerebras():
    reloj = Reloj()
    p = FalsoConCuota("principal", {"x-ratelimit-remaining-requests-day": "0",
                                    "x-ratelimit-reset-requests-day": "3600.5"})
    r = FalsoConCuota("respaldo", {})
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", r)], reloj=reloj, dormir=lambda s: None)
    c.create(model="m")
    reloj.t = 100.0
    assert c.create(model="m").texto == "respuesta de respaldo" and p.llamadas == 1


def test_aprende_el_limite_por_minuto_y_no_vuelve_a_chocar():
    """Groq no informa las solicitudes por minuto: se aprenden del primer 429 RPM y no se vuelve a chocar."""
    rpm = ("Rate limit reached for model `openai/gpt-oss-120b` on requests per minute (RPM): Limit 10, Used 10, "
           "Requested 1. Please try again in 6s.")
    reloj = Reloj()

    class Limitada(Falso):  # 2 solicitudes por minuto
        def __init__(self, nombre):
            super().__init__(nombre)
            self.hechas, self.rechazos = [], 0

        def create(self, **kwargs):
            self.llamadas += 1
            if len([t for t in self.hechas if reloj.t - t < 60]) >= 2:
                self.rechazos += 1
                raise _error_429(rpm)
            self.hechas.append(reloj.t)
            return f"respuesta de {self.nombre}"

    p = Limitada("principal")
    c = ClienteGroqConRespaldo([("principal", p), ("respaldo", Falso("respaldo"))], reloj=reloj,
                               dormir=lambda s: None)
    for minuto in (0, 70, 140):
        for i in range(6):
            reloj.t = minuto + i
            c.create(model="m")
    assert p.rechazos == 1  # el primero enseña el límite; después la key descansa sola


def test_reparte_las_llamadas_entre_las_keys():
    """Distribuidor (18/12): con capacidad igual, va rotando en vez de gastar siempre la primera."""
    reloj = Reloj()
    keys = [Falso(f"k{i}") for i in range(3)]
    c = ClienteGroqConRespaldo([(k.nombre, k) for k in keys], reloj=reloj, dormir=lambda s: None)
    for i in range(6):
        reloj.t = i
        c.create(model="m")
    assert [k.llamadas for k in keys] == [2, 2, 2]


def test_prefiere_la_key_con_mas_tokens_y_deja_la_reserva_al_final():
    reloj = Reloj()
    poca = FalsoConCuota("poca", {"x-ratelimit-remaining-tokens": "20000", "x-ratelimit-reset-tokens": "30s"})
    mucha = FalsoConCuota("mucha", {"x-ratelimit-remaining-tokens": "90000", "x-ratelimit-reset-tokens": "30s"})
    pago = FalsoConCuota("pago", {})
    c = ClienteGroqConRespaldo([("poca", poca), ("mucha", mucha), ("pago", pago)], reloj=reloj,
                               dormir=lambda s: None, reserva=1)
    for i in range(4):
        reloj.t = i
        c.create(model="m", messages=[{"role": "user", "content": "hola"}])
    assert pago.llamadas == 0 and mucha.llamadas >= 2


def test_no_reintenta_en_keys_donde_la_llamada_no_cabe():
    """413: la llamada no cabe en el límite de la key; las siguientes del mismo tamaño no la vuelven a probar."""
    req = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    from openai import APIStatusError

    class Chica(Falso):
        def create(self, **kwargs):
            self.llamadas += 1
            raise APIStatusError("Request too large", response=httpx.Response(413, request=req), body=None)

    chica, grande = Chica("groq"), Falso("cerebras")
    c = ClienteGroqConRespaldo([("groq", chica), ("cerebras", grande)], reloj=Reloj(), dormir=lambda s: None)
    mensajes = [{"role": "user", "content": "x" * 40000}]
    assert c.create(model="m", messages=mensajes) == "respuesta de cerebras"
    assert c.create(model="m", messages=mensajes) == "respuesta de cerebras"
    assert chica.llamadas == 1


def test_keys_sin_cuota_del_dia_no_se_vuelven_a_probar():
    """18/12: con todas las keys sin solicitudes del día, cada llamada recibía un 429 de cada una."""
    rpd = ("Rate limit reached for model `openai/gpt-oss-120b` on requests per day (RPD): Limit 100, Used 100, "
           "Requested 1. Please try again in 14m24s.")
    keys = [Falso(f"k{i}", falla=True, error=_error_429(rpd)) for i in range(4)]
    c = ClienteGroqConRespaldo([(k.nombre, k) for k in keys], reloj=Reloj(), dormir=lambda s: None)
    for _ in range(3):
        with pytest.raises(RateLimitError):
            c.create(model="m")
    assert [k.llamadas for k in keys] == [1, 1, 1, 1]  # un solo 429 por key, no uno por llamada


def test_limites_de_texto():
    from llm_cliente import limites_de
    assert limites_de("rpm=10, rpd=100,tpm=8000") == {"rpm": 10, "rpd": 100, "tpm": 8000}
    assert limites_de("") == {} and limites_de("rpm=x,otro=3") == {}


def test_limite_conocido_cambia_de_key_antes_del_429():
    """18/12: con el límite por minuto conocido (10), cada key recibe a lo más 9 por minuto y nunca un 429."""
    reloj = Reloj()

    class Limitada(Falso):
        def __init__(self, nombre):
            super().__init__(nombre)
            self.instantes, self.rechazos = [], 0

        def create(self, **kwargs):
            self.instantes = [t for t in self.instantes if reloj.t - t < 60]
            if len(self.instantes) >= 10:
                self.rechazos += 1
                raise _error_429("Rate limit reached on requests per minute (RPM): Limit 10, Used 10. "
                                 "Please try again in 6s.")
            self.instantes.append(reloj.t)
            return super().create(**kwargs)

    keys = [Limitada("a"), Limitada("b")]
    c = ClienteGroqConRespaldo([(k.nombre, k) for k in keys], reloj=reloj, dormir=lambda s: None,
                               limites={"rpm": 10})
    for i in range(18):  # 18 llamadas en el mismo minuto: 9 y 9
        reloj.t = i * 2
        c.create(model="m")
    assert [k.rechazos for k in keys] == [0, 0]
    assert [k.llamadas for k in keys] == [9, 9]


def test_reparte_en_proporcion_a_la_cuota_que_queda():
    """La key con más uso del día recibe menos llamadas: el reparto iguala la fracción usada de cada una."""
    reloj = Reloj()
    usada, nueva = Falso("usada"), Falso("nueva")
    c = ClienteGroqConRespaldo([("usada", usada), ("nueva", nueva)], reloj=reloj, dormir=lambda s: None,
                               limites={"rpd": 100})
    c._solicitudes_dia["usada"] = [-1000.0] * 60  # ya hizo 60 de 100 hoy
    for i in range(40):
        reloj.t = i * 61  # minutos distintos: solo cuenta el día
        c.create(model="m")
    assert nueva.llamadas == 40 and usada.llamadas == 0  # la nueva llega a 40/100, aún menos que 61/100
    for i in range(40, 60):
        reloj.t = i * 61
        c.create(model="m")
    assert abs((60 + usada.llamadas) - nueva.llamadas) <= 1  # desde ahí se alternan: misma fracción usada


def test_key_sin_solicitudes_del_dia_no_se_prueba():
    reloj = Reloj()
    agotada, otra = Falso("agotada"), Falso("otra")
    c = ClienteGroqConRespaldo([("agotada", agotada), ("otra", otra)], reloj=reloj, dormir=lambda s: None,
                               limites={"agotada": {"rpd": 100}, "otra": {"rpd": 100}})
    c._solicitudes_dia["agotada"] = [0.0] * 100
    c._solicitudes_dia["otra"] = [0.0] * 99
    reloj.t = 10
    c.create(model="m")
    assert agotada.llamadas == 0 and otra.llamadas == 1


def test_con_tpm_conocido_espera_sin_probar_y_recibir_429():
    """8 000 tokens/min y llamadas de ~3 300: la tercera del minuto no se envía; se espera a que quepa."""
    reloj = Reloj()
    dormido = []

    class Uso(Falso):
        def create(self, **kwargs):
            self.llamadas += 1
            return SimpleNamespace(usage=SimpleNamespace(total_tokens=3300, prompt_tokens=3000))

    k = Uso("k")
    c = ClienteGroqConRespaldo([("k", k)], reloj=reloj, limites={"tpm": 8000},
                               dormir=lambda s: (dormido.append(s), setattr(reloj, "t", reloj.t + s)))
    mensajes = [{"role": "user", "content": "x" * 10000}]
    for _ in range(3):
        c.create(model="m", messages=mensajes, max_tokens=300)
    assert k.llamadas == 3 and dormido and 55 <= reloj.t <= 61  # esperó a que saliera la primera del minuto


def test_descanso_proactivo_solo_hasta_recuperar_lo_que_falta():
    """21/12: con 1 414 tokens y una llamada de ~3 300, la key descansaba 49 s (hasta llenarse);
    a 8 000 por minuto le bastan ~16 s."""
    reloj = Reloj()
    k = FalsoConCuota("k", {"x-ratelimit-remaining-tokens": "1414", "x-ratelimit-reset-tokens": "49s"})
    c = ClienteGroqConRespaldo([("k", k)], reloj=reloj, dormir=lambda s: None, limites={"tpm": 8000})
    c._ultimo_consumo = 2750
    c.create(model="m", messages=[{"role": "user", "content": "hola"}])
    assert 10 <= c._pausado_hasta["k"] <= 20


def test_llamada_estimada_sobre_el_limite_se_intenta_sin_esperar_en_bucle():
    """21/12: con una estimación mayor a 8 000 tokens, Globix esperaba 0.1 s más de mil veces sin llamar nunca."""
    reloj, esperas = Reloj(), []
    k = FalsoConCuota("k", {"x-ratelimit-remaining-tokens": "2000", "x-ratelimit-reset-tokens": "45s"}, total_tokens=6000)

    def dormir(s):
        esperas.append(s)
        reloj.t += s
    c = ClienteGroqConRespaldo([("k", k)], reloj=reloj, dormir=dormir, limites={"tpm": 8000})
    largo = [{"role": "user", "content": "x" * 30000}]  # se estima en más de 8 000 tokens
    c.create(model="m", messages=largo)
    c.create(model="m", messages=largo)
    assert k.llamadas == 2 and len(esperas) <= 3 and sum(esperas) <= 60
