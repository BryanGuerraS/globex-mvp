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


def _cuota_de(headers) -> dict:
    """{"tokens": (restantes, reinicio_s), "solicitudes": (restantes, reinicio_s)} según los encabezados."""
    if not headers:
        return {}
    h = {k.lower(): v for k, v in dict(headers).items()}
    out = {}
    for clave, palabra in (("tokens", "token"), ("solicitudes", "request")):
        restantes = next((v for k, v in h.items() if k.startswith("x-ratelimit-remaining-" + palabra)), None)
        reinicio = next((v for k, v in h.items() if k.startswith("x-ratelimit-reset-" + palabra)), None)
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
                 dormir: Callable[[float], None] = time.sleep, reserva: int = 0):
        """clientes: [(nombre, cliente_openai), ...] o [(nombre, cliente_openai, modelo), ...] en orden de
        preferencia. Con modelo, esa key usa su propio nombre de modelo (proveedores mezclados).
        reserva: las últimas N keys (p. ej. la de pago) solo se usan si ninguna otra puede atender la llamada."""
        self._modelos = {c[0]: c[2] for c in clientes if len(c) > 2 and c[2]}
        clientes = [(c[0], c[1]) for c in clientes]
        self._clientes = clientes
        self._reloj = reloj
        self._dormir = dormir
        self._pausado_hasta = {nombre: 0.0 for nombre, _ in clientes}
        self._solicitudes = {nombre: [] for nombre, _ in clientes}  # instantes de las del último minuto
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
            necesita = self._ultimo_consumo * MARGEN_TOKENS
            if "tokens" in cuota and necesita and cuota["tokens"][0] < necesita:
                self._pausado_hasta[nombre] = max(self._pausado_hasta.get(nombre, 0.0), ahora + cuota["tokens"][1])
                print(f"🔀 [LLM] Key {nombre}: quedan {cuota['tokens'][0]:.0f} tokens; descansa "
                      f"{cuota['tokens'][1]:.0f} s antes de agotarse")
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
        return restantes - gastado_despues

    def ordenar(self, candidatos, necesita: int, ahora: float, forzar: bool = False):
        """Orden en que conviene probar las keys para esta llamada.

        1. Las de reserva al final. 2. Las que tienen espacio (tamaño, tokens y solicitudes del minuto) primero.
        3. Entre ellas, la que más capacidad le queda. 4. A igual capacidad, la que lleva más tiempo sin usarse
        (reparte la carga para que ninguna llegue al límite). 5. Por último, el orden configurado.
        """
        def clave(item):
            nombre = item[0]
            cap = self.capacidad(nombre, ahora)
            cabe = cap >= necesita and not (self._rpm.get(nombre) and self._rpm_lleno(nombre, ahora))
            return (nombre in self._reserva, not cabe, -min(cap, 1e12), self._ultimo_uso[nombre],
                    self._orden_original[nombre])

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
        """La key ya hizo en el último minuto tantas solicitudes como su límite aprendido."""
        recientes = [t for t in self._solicitudes[nombre] if ahora - t < 60]
        self._solicitudes[nombre] = recientes
        limite = self._rpm.get(nombre)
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
                if not forzar and self._rpm_lleno(nombre, inicio):  # se adelanta al 429 por solicitudes por minuto
                    self._pausado_hasta[nombre] = max(self._pausado_hasta[nombre],
                                                      min(self._solicitudes[nombre]) + 60)
                    continue
                self._solicitudes[nombre].append(inicio)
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


def crear_cliente_mixto(grupos: List[Tuple[str, List[str], str, str]]) -> ClienteGroqConRespaldo:
    """Varias keys de distintos proveedores en un solo cliente, en orden.

    grupos: [(prefijo, keys, base_url, modelo), ...]; cada key usa el modelo de su proveedor.
    """
    clientes = []
    for prefijo, keys, base_url, modelo in grupos:
        for i, k in enumerate([k for k in keys if k], 1):
            clientes.append((f"{prefijo} {i}", OpenAI(api_key=k, base_url=base_url, max_retries=0), modelo))
    return ClienteGroqConRespaldo(clientes)


def crear_cliente(key_principal: Optional[str], respaldos: Optional[List[str]] = None,
                  base_url: str = GROQ_BASE_URL, reserva: int = 0) -> ClienteGroqConRespaldo:
    """Envoltorio con la key principal y las de respaldo (si las hay), en orden."""
    keys = [("principal", key_principal)] + [
        (f"respaldo {i}", k) for i, k in enumerate([k for k in (respaldos or []) if k], 1)
    ]
    return ClienteGroqConRespaldo([
        (nombre, OpenAI(api_key=k, base_url=base_url, max_retries=0)) for nombre, k in keys if k
    ], reserva=reserva)
