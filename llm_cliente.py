"""Cliente de Groq con keys de respaldo y medición de la espera por límites.

Si una key recibe un 429 (límite de uso), la misma llamada se repite con la
siguiente key. La key que falló queda en pausa solo el tiempo que indica Groq:
- límite por minuto (TPM/RPM): unos segundos; vuelve a usarse enseguida;
- límite por día (TPD/RPD): minutos u horas; se salta hasta entonces.

Groq lo informa en el mensaje ("... on tokens per minute (TPM) ... Please try
again in 1.53s") y en el header `retry-after`.

Ninguna key reintenta sola (max_retries=0 en el SDK): los reintentos los hace
este módulo, para poder medir cuánto tiempo se pierde por la cuota. Ese tiempo
(llamadas rechazadas con 429 + esperas) se acumula por hilo y se lee con
`tomar_espera_ms()`; así la latencia del LLM y la espera por cuota se reportan
por separado.

Expone la misma interfaz que el cliente de OpenAI que usa main.py:
`cliente.chat.completions.create(**kwargs)`.
"""

import json
import re
import threading
import time
from typing import Callable, List, Optional, Tuple

from openai import APIConnectionError, APIStatusError, APITimeoutError, InternalServerError, OpenAI, RateLimitError

GROQ_BASE_URL = "https://api.groq.com/openai/v1"
CEREBRAS_BASE_URL = "https://api.cerebras.ai/v1"  # misma API compatible con OpenAI
PAUSA_POR_DEFECTO_S = 60  # si Groq no dice cuánto esperar
PAUSA_KEY_INVALIDA_S = 6 * 3600  # key sin créditos o revocada: no se reintenta en horas
ESPERA_MAXIMA_S = 60  # tope de espera por cuota en una llamada; después se propaga el 429
REINTENTOS_TRANSITORIOS = 2  # errores de red o 5xx, en la misma key
_TRANSITORIOS = (APIConnectionError, APITimeoutError, InternalServerError)

_TIPO = re.compile(r"\((TPM|TPD|RPM|RPD)\)")
_ESPERA = re.compile(r"try again in ([\d.hms]+)")
_PARTE = re.compile(r"([\d.]+)(ms|h|m|s)")  # "ms" antes que "m": "840ms" son 0.84 s, no 840 min

# Espera por cuota acumulada en el hilo actual (cada turno corre su llamada en un hilo)
_estado = threading.local()


def sumar_espera_ms(ms: float):
    _estado.espera_ms = getattr(_estado, "espera_ms", 0.0) + ms


def tomar_espera_ms() -> float:
    """Devuelve la espera por cuota acumulada en este hilo y la reinicia."""
    ms = getattr(_estado, "espera_ms", 0.0)
    _estado.espera_ms = 0.0
    return ms


def _segundos(texto: str) -> Optional[float]:
    """'2m7.44s' -> 127.44; '1.53s' -> 1.53; '1h2m' -> 3720; '840ms' -> 0.84."""
    partes = _PARTE.findall(texto or "")
    if not partes:
        return None
    factor = {"h": 3600, "m": 60, "s": 1, "ms": 0.001}
    return sum(float(n) * factor[u] for n, u in partes)


def leer_limite(error: Exception) -> Tuple[str, float]:
    """(tipo, segundos de espera) de un 429 de Groq.

    tipo: 'TPM', 'TPD', 'RPM', 'RPD' o 'desconocido'.
    """
    mensaje = str(error)
    m = _TIPO.search(mensaje)
    tipo = m.group(1) if m else "desconocido"
    espera = None
    m = _ESPERA.search(mensaje)
    if m:
        espera = _segundos(m.group(1))
    if espera is None:
        respuesta = getattr(error, "response", None)
        try:
            espera = float(respuesta.headers.get("retry-after"))
        except (AttributeError, TypeError, ValueError):
            espera = None
    return tipo, espera if espera is not None else PAUSA_POR_DEFECTO_S


# Cuota anticipada (18/12, pedido del usuario: "que no se note que se acabó la cuota de una clave"): cada respuesta
# trae en sus encabezados cuántos tokens y solicitudes le quedan a la key. Si lo que queda no alcanza para la
# siguiente llamada, la key se aparta hasta que se reinicie su ventana y la llamada va directo a la siguiente, sin
# el viaje perdido del 429. Groq: x-ratelimit-remaining-tokens (por minuto) / -requests (por día) y
# x-ratelimit-reset-*; Cerebras: los mismos con sufijo -minute / -day.
MARGEN_TOKENS = 1.2  # se aparta la key si le quedan menos tokens que 1.2 × lo que usó la última llamada
# Límites conocidos de antemano (18/12): con ellos el distribuidor cambia de key ANTES del 429. Se usa hasta el
# 90 % del límite por minuto (9 de 10 solicitudes en Groq gratuito) y el resto queda de holgura.
MARGEN_USO = 0.9
DIA_S = 24 * 3600


def limites_de(texto: Optional[str]) -> dict:
    """'rpm=10,rpd=100,tpm=8000' -> {"rpm": 10, "rpd": 100, "tpm": 8000} (vacío o inválido -> {})."""
    out = {}
    for parte in (texto or "").replace(";", ",").split(","):
        clave, _, valor = parte.partition("=")
        clave = clave.strip().lower()
        try:
            numero = float(valor)
        except ValueError:
            continue
        if clave in ("rpm", "rpd", "tpm") and numero > 0:
            out[clave] = numero
    return out


def _cuota_de(headers) -> dict:
    """{"tokens": (restantes, reinicio_s), "solicitudes": (restantes, reinicio_s)} según los encabezados."""
    if not headers:
        return {}
    h = {k.lower(): v for k, v in dict(headers).items()}
    out = {}
    for clave, palabra in (("tokens", "token"), ("solicitudes", "request")):
        restantes = next((v for k, v in h.items() if k.startswith("x-ratelimit-remaining-" + palabra)), None)
        reinicio = next((v for k, v in h.items() if k.startswith("x-ratelimit-reset-" + palabra)), None)
        limite = next((v for k, v in h.items() if k.startswith("x-ratelimit-limit-" + palabra)), None)
        try:
            out["limite_" + clave] = float(limite)
        except (TypeError, ValueError):
            pass
        try:
            restantes = float(restantes)
        except (TypeError, ValueError):
            continue
        segundos = _segundos(reinicio) if reinicio and not re.fullmatch(r"[\d.]+", reinicio) else (
            float(reinicio) if reinicio else None)
        out[clave] = (restantes, segundos if segundos is not None else PAUSA_POR_DEFECTO_S)
    return out


class ClienteGroqConRespaldo:
    def __init__(self, clientes: List[Tuple], reloj: Callable[[], float] = time.monotonic,
                 dormir: Callable[[float], None] = time.sleep, reserva: int = 0,
                 limites: Optional[dict] = None, margen_uso: float = MARGEN_USO):
        """clientes: [(nombre, cliente_openai), ...] o [(nombre, cliente_openai, modelo), ...] en orden de
        preferencia. Con modelo, esa key usa su propio nombre de modelo (proveedores mezclados).
        reserva: las últimas N keys (p. ej. la de pago) solo se usan si ninguna otra puede atender la llamada.
        limites: límites conocidos de cada key, {"rpm", "rpd", "tpm"}: un dict para todas o {nombre: dict}.
        Con (nombre, cliente, modelo, limites) cada key trae los suyos (proveedores mezclados)."""
        self._modelos = {c[0]: c[2] for c in clientes if len(c) > 2 and c[2]}
        comunes = limites if limites and not any(isinstance(v, dict) for v in limites.values()) else None
        self._limites = {c[0]: dict((c[3] if len(c) > 3 and c[3] else None)
                                    or (limites or {}).get(c[0]) or comunes or {}) for c in clientes}
        self._margen_uso = margen_uso
        clientes = [(c[0], c[1]) for c in clientes]
        self._clientes = clientes
        self._reloj = reloj
        self._dormir = dormir
        self._pausado_hasta = {nombre: 0.0 for nombre, _ in clientes}
        self._solicitudes = {nombre: [] for nombre, _ in clientes}  # instantes de las del último minuto
        self._solicitudes_dia = {nombre: [] for nombre, _ in clientes}  # instantes de las últimas 24 h
        self._cuota_dia = {}  # nombre -> (solicitudes del día restantes según el proveedor, instante medido)
        self._rpm = {}  # solicitudes por minuto aprendidas de un 429 RPM (Groq no las informa en encabezados)
        self._ultimo_consumo = 0  # tokens de la última llamada: lo que hace falta para la siguiente
        self._candado = threading.Lock()
        # Distribuidor (18/12): estado de cada key para repartir las llamadas
        self._orden_original = {nombre: i for i, (nombre, _) in enumerate(clientes)}
        self._reserva = {nombre for nombre, _ in clientes[len(clientes) - reserva:]} if reserva else set()
        self._cuota = {}  # nombre -> (tokens restantes, instante en que se midió, instante en que se reinicia)
        self._gasto = {nombre: [] for nombre, _ in clientes}  # (instante, tokens) del último minuto
        self._ultimo_uso = {nombre: float("-inf") for nombre, _ in clientes}
        self._limite_tamano = {}  # nombre -> tokens de la llamada más chica que no cupo (413)
        self._chars_por_token = 3.5  # se ajusta con lo que informa el proveedor
        self._ultimo_error = None
        self.ultimo_usado: Optional[str] = None
        self.chat = self
        self.completions = self

    def _llamar(self, cliente, kwargs, nombre=None):
        """Una key, con reintentos solo para errores transitorios (red, 5xx)."""
        crudo = getattr(cliente.chat.completions, "with_raw_response", None)
        for intento in range(REINTENTOS_TRANSITORIOS + 1):
            try:
                if crudo is None:  # clientes de prueba
                    return cliente.chat.completions.create(**kwargs)
                respuesta_cruda = crudo.create(**kwargs)
                respuesta = respuesta_cruda.parse()
                self._anotar_cuota(nombre, respuesta_cruda.headers, respuesta)
                return respuesta
            except _TRANSITORIOS:
                if intento == REINTENTOS_TRANSITORIOS:
                    raise
                self._dormir(0.5 * 2 ** intento)

    def _anotar_cuota(self, nombre, headers, respuesta):
        """Aparta la key ANTES de que se le acabe la cuota (ver MARGEN_TOKENS)."""
        uso = getattr(respuesta, "usage", None)
        total = getattr(uso, "total_tokens", None) if uso else None
        with self._candado:
            if isinstance(total, (int, float)) and total > 0:
                self._ultimo_consumo = total
            cuota = _cuota_de(headers)
            ahora = self._reloj()
            if "tokens" in cuota:
                self._cuota[nombre] = (cuota["tokens"][0], ahora, ahora + cuota["tokens"][1])
            if "solicitudes" in cuota:  # en Groq son las del día (RPD)
                self._cuota_dia[nombre] = (cuota["solicitudes"][0], ahora)
            if cuota.get("limite_tokens") and nombre in self._limites:
                self._limites[nombre].setdefault("tpm", cuota["limite_tokens"])
            if cuota.get("limite_solicitudes") and nombre in self._limites:
                self._limites[nombre].setdefault("rpd", cuota["limite_solicitudes"])
            necesita = self._ultimo_consumo * MARGEN_TOKENS
            if "tokens" in cuota and necesita and cuota["tokens"][0] < necesita:
                # Los tokens del minuto se recuperan de a poco (Groq: 8 000/min = 133 por segundo): la key
                # descansa solo hasta tener lo que hace falta, no hasta llenarse (21/12: descansaba ~50 s)
                tpm = self._limites.get(nombre, {}).get("tpm")
                descanso = cuota["tokens"][1]
                if tpm:
                    descanso = min(descanso, (necesita - cuota["tokens"][0]) / (tpm / 60))
                self._pausado_hasta[nombre] = max(self._pausado_hasta.get(nombre, 0.0), ahora + descanso)
                print(f"🔀 [LLM] Key {nombre}: quedan {cuota['tokens'][0]:.0f} tokens; descansa "
                      f"{descanso:.0f} s antes de agotarse")
            if "solicitudes" in cuota and cuota["solicitudes"][0] < 1:
                self._pausado_hasta[nombre] = max(self._pausado_hasta.get(nombre, 0.0),
                                                  ahora + cuota["solicitudes"][1])
                print(f"🔀 [LLM] Key {nombre}: sin solicitudes; descansa {cuota['solicitudes'][1]:.0f} s")

    # ------------------------------------------------------------ Distribuidor de llamadas entre keys
    def estimar_tokens(self, kwargs) -> int:
        """Tokens aproximados de una llamada: texto de los mensajes y herramientas / caracteres por token."""
        try:
            texto = json.dumps(kwargs.get("messages", []), ensure_ascii=False, default=str)
            texto += json.dumps(kwargs.get("tools", []) or [], ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            return 0
        return int(len(texto) / self._chars_por_token) + int(kwargs.get("max_tokens") or 500)

    def capacidad(self, nombre, ahora) -> float:
        """Tokens que le quedan a la key en este minuto (infinito si todavía no se sabe)."""
        self._gasto[nombre] = [(t, n) for t, n in self._gasto[nombre] if ahora - t < 60]
        medida = self._cuota.get(nombre)
        if not medida or ahora >= medida[2]:
            return float("inf")
        restantes, medido_en, _ = medida
        gastado_despues = sum(n for t, n in self._gasto[nombre] if t > medido_en)
        tpm = self._limites.get(nombre, {}).get("tpm")
        if tpm:  # se recupera de a poco desde que se midió
            restantes = min(tpm, restantes + (ahora - medido_en) * tpm / 60)
        return restantes - gastado_despues

    def limite_rpm(self, nombre) -> Optional[int]:
        """Solicitudes por minuto que se le permiten a la key: el 90 % del límite conocido (mínimo 1) o el
        aprendido de un 429."""
        conocido = self._limites.get(nombre, {}).get("rpm")
        if conocido:
            return max(1, int(conocido * self._margen_uso))
        return self._rpm.get(nombre)

    def restantes_dia(self, nombre, ahora) -> float:
        """Solicitudes que le quedan hoy: las que informó el proveedor menos las hechas después, o el límite
        conocido menos las de las últimas 24 h (infinito si no se sabe)."""
        self._solicitudes_dia[nombre] = [t for t in self._solicitudes_dia[nombre] if ahora - t < DIA_S]
        medida = self._cuota_dia.get(nombre)
        if medida:
            restantes, medido_en = medida
            return restantes - sum(1 for t in self._solicitudes_dia[nombre] if t > medido_en)
        rpd = self._limites.get(nombre, {}).get("rpd")
        return rpd - len(self._solicitudes_dia[nombre]) if rpd else float("inf")

    def _exigible(self, nombre, necesita: float) -> float:
        """Tokens que se le piden a la key: la estimación, sin pasar de su minuto completo.

        La estimación es aproximada (caracteres / token). Si supera el límite por minuto, ninguna espera la haría
        caber y Globix esperaba en bucle hasta un minuto (21/12); con el minuto casi entero libre se intenta, y si de
        verdad no cabe responde un 413, que ya pasa a otra key o acorta la conversación."""
        tpm = self._limites.get(nombre, {}).get("tpm")
        return min(necesita, tpm * 0.98) if tpm else necesita

    def carga(self, nombre, necesita: int, ahora: float) -> Tuple[bool, float]:
        """(cabe, carga) de la key si recibe esta llamada.

        carga = la fracción más alta de sus límites que quedaría usada (minuto de solicitudes, minuto de tokens
        y día de solicitudes). Elegir siempre la de menor carga reparte las llamadas en proporción a la cuota
        de cada key: ninguna llega a su límite mientras otra tenga holgura."""
        lim = self._limites.get(nombre, {})
        necesita = self._exigible(nombre, necesita)
        fracciones = []
        cabe = True
        self._solicitudes[nombre] = [t for t in self._solicitudes[nombre] if ahora - t < 60]
        rpm = self.limite_rpm(nombre)
        if rpm:
            hechas = len(self._solicitudes[nombre])
            cabe = cabe and hechas + 1 <= rpm
            fracciones.append((hechas + 1) / (lim.get("rpm") or rpm))
        cap = self.capacidad(nombre, ahora)
        if cap == float("inf") and lim.get("tpm"):
            cap = lim["tpm"] - sum(n for _, n in self._gasto[nombre])
        cabe = cabe and cap >= necesita
        if lim.get("tpm") and cap != float("inf"):
            fracciones.append((lim["tpm"] - cap + necesita) / lim["tpm"])
        restantes = self.restantes_dia(nombre, ahora)
        cabe = cabe and restantes >= 1
        if lim.get("rpd") and restantes != float("inf"):
            fracciones.append((lim["rpd"] - restantes + 1) / lim["rpd"])
        return cabe, max(fracciones, default=0.0)

    def espera_para_caber(self, nombre, necesita: int, ahora: float) -> float:
        """Segundos hasta que la llamada quepa en los límites conocidos de la key (0 si ya cabe).

        Con el límite conocido no hace falta probar y recibir un 429: se sabe cuándo sale del minuto la
        solicitud o los tokens que sobran."""
        lim = self._limites.get(nombre, {})
        necesita = self._exigible(nombre, necesita)
        espera = 0.0
        rpm = self.limite_rpm(nombre)
        recientes = sorted(t for t in self._solicitudes[nombre] if ahora - t < 60)
        if rpm and len(recientes) + 1 > rpm:
            espera = max(espera, recientes[len(recientes) - rpm] + 60 - ahora)
        medida = self._cuota.get(nombre)
        if medida and ahora < medida[2] and self.capacidad(nombre, ahora) < necesita:
            falta = necesita - self.capacidad(nombre, ahora)
            # lo informó el proveedor: hasta que se recupere lo que falta (o hasta su reinicio si no se sabe)
            espera = max(espera, min(medida[2] - ahora, falta / (lim["tpm"] / 60)) if lim.get("tpm")
                         else medida[2] - ahora)
        elif lim.get("tpm") and not (medida and ahora < medida[2]):
            gasto = sorted((t, n) for t, n in self._gasto[nombre] if ahora - t < 60)
            total = sum(n for _, n in gasto)
            for t, n in gasto:  # saca los consumos más antiguos hasta que la llamada quepa
                if total + necesita <= lim["tpm"]:
                    break
                total -= n
                espera = max(espera, t + 60 - ahora)
        if self.restantes_dia(nombre, ahora) < 1:
            dia = sorted(self._solicitudes_dia[nombre])
            espera = max(espera, dia[0] + DIA_S - ahora if dia and nombre not in self._cuota_dia
                         else PAUSA_POR_DEFECTO_S)
        return max(espera, 0.0)

    def ordenar(self, candidatos, necesita: int, ahora: float, forzar: bool = False):
        """Orden en que conviene probar las keys para esta llamada.

        1. Las de reserva al final. 2. Las que tienen espacio (tamaño, solicitudes y tokens del minuto y
        solicitudes del día, con los límites conocidos o aprendidos) primero. 3. Entre ellas, la de MENOR CARGA
        (fracción de su límite más usado). 4. Luego la que más tokens le quedan. 5. A igual carga, la que lleva
        más tiempo sin usarse. 6. Por último, el orden configurado.
        """
        def clave(item):
            nombre = item[0]
            cabe, carga = self.carga(nombre, necesita, ahora)
            cap = self.capacidad(nombre, ahora)
            return (nombre in self._reserva, not cabe, round(carga, 4), -min(cap, 1e12),
                    self._ultimo_uso[nombre], self._orden_original[nombre])

        with self._candado:
            utiles = [c for c in candidatos if forzar or necesita < self._limite_tamano.get(c[0], float("inf"))]
            return sorted(utiles, key=clave)

    def _anotar_uso(self, nombre, respuesta, kwargs):
        """Gasto de la key en el minuto y calibración de caracteres por token."""
        ahora = self._reloj()
        uso = getattr(respuesta, "usage", None)
        total = getattr(uso, "total_tokens", None) if uso else None
        entrada = getattr(uso, "prompt_tokens", None) if uso else None
        with self._candado:
            self._ultimo_uso[nombre] = ahora
            if isinstance(total, (int, float)) and total > 0:
                self._gasto[nombre].append((ahora, total))
            if isinstance(entrada, (int, float)) and entrada > 100:
                chars = len(json.dumps(kwargs.get("messages", []), ensure_ascii=False, default=str)) + len(
                    json.dumps(kwargs.get("tools", []) or [], ensure_ascii=False, default=str))
                self._chars_por_token = 0.8 * self._chars_por_token + 0.2 * max(1.5, min(6.0, chars / entrada))

    def _rpm_lleno(self, nombre, ahora) -> bool:
        """La key ya hizo en el último minuto tantas solicitudes como se le permiten (conocido o aprendido)."""
        recientes = [t for t in self._solicitudes[nombre] if ahora - t < 60]
        self._solicitudes[nombre] = recientes
        limite = self.limite_rpm(nombre)
        return bool(limite) and len(recientes) >= limite

    def _probar(self, candidatos, kwargs, forzar=False, grandes=None):
        """Prueba las keys en orden. Devuelve (respuesta, None) o (None, último 429).

        `grandes` acumula las keys en las que esta llamada no cabe (413): no se vuelven a probar en la llamada."""
        error = None
        grandes = set() if grandes is None else grandes
        necesita = self.estimar_tokens(kwargs)
        for nombre, cliente in self.ordenar(candidatos, necesita, self._reloj(), forzar):
            if nombre in grandes:
                continue
            inicio = self._reloj()
            with self._candado:
                if not forzar:  # se adelanta al 429: con el límite conocido se sabe cuándo vuelve a caber
                    espera = self.espera_para_caber(nombre, necesita, inicio)
                    if espera == float("inf"):
                        grandes.add(nombre)
                        continue
                    if espera > 0:
                        self._pausado_hasta[nombre] = max(self._pausado_hasta[nombre], inicio + espera)
                        continue
                self._solicitudes[nombre].append(inicio)
                self._solicitudes_dia[nombre].append(inicio)
                self._ultimo_uso[nombre] = inicio  # al elegirla: las llamadas simultáneas van a otras keys
            try:
                respuesta = self._llamar(cliente, {**kwargs, "model": self._modelos[nombre]}
                                         if nombre in self._modelos else kwargs, nombre)
                self.ultimo_usado = nombre
                self._anotar_uso(nombre, respuesta, kwargs)
                return respuesta, None
            except RateLimitError as e:
                sumar_espera_ms((self._reloj() - inicio) * 1000)  # la llamada rechazada también es espera
                tipo, espera = leer_limite(e)
                self._pausado_hasta[nombre] = self._reloj() + espera
                self._ultimo_error = e
                if tipo == "RPM":  # aprende el límite por minuto de la key para no volver a chocar
                    with self._candado:
                        hechas = len([t for t in self._solicitudes[nombre] if inicio - t < 60]) - 1
                        if hechas > 0:
                            self._rpm[nombre] = hechas
                error = e
                print(f"🔀 [LLM] Límite {tipo} en la key {nombre} (libre en {espera:.0f} s)")
            except APIStatusError as e:
                if e.status_code == 413:
                    # La llamada no cabe en el límite por minuto de ESTA key (Groq gratuito: 8 000 tokens), pero
                    # sí puede caber en otra (Cerebras): se pasa a la siguiente sin apartar la key (18/12)
                    error = e
                    grandes.add(nombre)
                    with self._candado:  # no se vuelve a probar con llamadas de este tamaño
                        self._limite_tamano[nombre] = min(self._limite_tamano.get(nombre, float("inf")), necesita)
                    print(f"🔀 [LLM] La llamada no cabe en la key {nombre} (413); paso a la siguiente")
                    continue
                # Key sin créditos (402), revocada o sin permiso (401/403): se aparta varias horas y se usa la
                # siguiente; antes cortaba la llamada aunque hubiera otras keys (16/11, key gratuita agotada)
                if e.status_code not in (401, 402, 403):
                    raise
                self._pausado_hasta[nombre] = self._reloj() + PAUSA_KEY_INVALIDA_S
                error = e
                print(f"🔀 [LLM] La key {nombre} no se puede usar ({e.status_code}); paso a la siguiente")
        return None, error

    def create(self, **kwargs):
        esperado_s = 0.0
        grandes = set()
        while True:
            ahora = self._reloj()
            disponibles = [(n, c) for n, c in self._clientes if self._pausado_hasta[n] <= ahora]
            respuesta, error = self._probar(disponibles, kwargs, grandes=grandes)
            if respuesta is not None:
                return respuesta
            necesita = self.estimar_tokens(kwargs)
            if error is not None and all(n in grandes or necesita >= self._limite_tamano.get(n, float("inf"))
                                         for n, _ in self._clientes):
                raise error  # no cabe en ninguna key: quien llama debe acortar la conversación
            # Todas las keys en pausa: esperar a la primera que se libere, con tope
            espera = max(min(self._pausado_hasta.values()) - self._reloj(), 0.05)
            if esperado_s + espera > ESPERA_MAXIMA_S:
                # Último intento solo con las keys en pausa corta (límite por minuto). Las que agotaron su cuota
                # del día no se vuelven a probar: antes cada llamada las recorría todas y recibía un 429 de cada
                # una (1 673 en una corrida del agente de caminos, 18/12)
                ahora = self._reloj()
                cortas = [(n, c) for n, c in self._clientes if self._pausado_hasta[n] - ahora <= ESPERA_MAXIMA_S]
                respuesta, error_final = self._probar(cortas, kwargs, forzar=True, grandes=grandes)
                if respuesta is not None:
                    return respuesta
                raise error_final or error or self._ultimo_error or RuntimeError("Sin keys disponibles")
            print(f"⏳ [LLM] Todas las keys en pausa; espero {espera:.1f} s")
            self._dormir(espera)
            sumar_espera_ms(espera * 1000)
            esperado_s += espera


def keys_de_respaldo(entorno, prefijo: str = "GROQ_API_KEY") -> List[str]:
    """<prefijo>_RESPALDO, <prefijo>_RESPALDO_2, _3... en ese orden (sin vacías)."""
    nombres = [f"{prefijo}_RESPALDO"] + [f"{prefijo}_RESPALDO_{i}" for i in range(2, 21)]
    return [entorno.get(n) for n in nombres if entorno.get(n)]


def crear_cliente_mixto(grupos: List[Tuple]) -> ClienteGroqConRespaldo:
    """Varias keys de distintos proveedores en un solo cliente, en orden.

    grupos: [(prefijo, keys, base_url, modelo[, limites]), ...]; cada key usa el modelo y los límites de su
    proveedor.
    """
    clientes = []
    for grupo in grupos:
        prefijo, keys, base_url, modelo = grupo[:4]
        limites = grupo[4] if len(grupo) > 4 else None
        for i, k in enumerate([k for k in keys if k], 1):
            clientes.append((f"{prefijo} {i}", OpenAI(api_key=k, base_url=base_url, max_retries=0), modelo,
                             limites))
    return ClienteGroqConRespaldo(clientes)


def crear_cliente(key_principal: Optional[str], respaldos: Optional[List[str]] = None,
                  base_url: str = GROQ_BASE_URL, reserva: int = 0,
                  limites: Optional[dict] = None) -> ClienteGroqConRespaldo:
    """Envoltorio con la key principal y las de respaldo (si las hay), en orden."""
    keys = [("principal", key_principal)] + [
        (f"respaldo {i}", k) for i, k in enumerate([k for k in (respaldos or []) if k], 1)
    ]
    return ClienteGroqConRespaldo([
        (nombre, OpenAI(api_key=k, base_url=base_url, max_retries=0)) for nombre, k in keys if k
    ], reserva=reserva, limites=limites)
