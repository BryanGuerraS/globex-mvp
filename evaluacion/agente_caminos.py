"""Agente de caminos del cliente: recorre Globix como lo haría un cliente y revisa que el flujo sea fluido.

Pasa por el webhook real de WhatsApp (botones, agrupación de mensajes, candado por chat, derivación y aviso de
continuidad), con el LLM real, la BD en una carpeta temporal y nada enviado a Meta.

Dos modos:
- Caminos guionados (`evaluacion/caminos_cliente.json`): cada camino es una secuencia de toques de botón y
  mensajes de texto con el resultado que se espera al final (cotiza, deriva, responde una FAQ…).
- Exploración (`--explorar N|todos`): clientes simulados por el LLM (`evaluacion/clientes_simulados.json`: comunes,
  raros, difíciles, adversarios y fuera de alcance; `--inventar N` agrega clientes extraños que inventa el LLM).
  Cada uno elige qué botón tocar o qué escribir según lo que le responde Globix; al final califica su experiencia y
  un auditor dice si Globix hizo lo que correspondía con ese cliente.

En cada conversación se revisan los chequeos de fluidez de `revisar_fluidez` (sin LLM, también en las pruebas):
respuesta en cada turno, sin callejones sin salida, sin repetirse, sin errores, botones válidos, emojis, que no
pida un dato que el cliente ya dio y que, tras derivar, solo avise una vez que lo atiende un asesor.

Uso:
    python evaluacion/agente_caminos.py                      # todos los caminos guionados
    python evaluacion/agente_caminos.py --solo CAM-01,CAM-05
    python evaluacion/agente_caminos.py --explorar 6         # además, 6 clientes simulados al azar
    python evaluacion/agente_caminos.py --sin-guion --explorar todos --inventar 10   # 40 + 10 inventados
Reporte Markdown + JSON en evaluacion/reportes/caminos/ (gitignored).
"""
import argparse
import asyncio
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import sys
import tempfile
import time
import unicodedata
import uuid
from datetime import datetime
from typing import Dict, List, Optional

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAMINOS = os.path.join(REPO, "evaluacion", "caminos_cliente.json")
SALIDA = os.path.join(REPO, "evaluacion", "reportes", "caminos")

MAX_BOTONES = 3
MAX_TITULO_BOTON = 20
MAX_TITULO_FILA = 24
MAX_CUERPO = 1024
MAX_EMOJIS = 2
TURNO_LENTO_S = 15.0  # meta transversal del proyecto: p95 ≤ 15 s


# ---------------------------------------------------------------- Lectura de lo que envía Globix
def mensaje_legible(payload: Dict) -> Optional[Dict]:
    """Payload de Meta → {"tipo", "texto", "botones": [(id, título)], "filas": [(id, título)]}."""
    tipo = payload.get("type")
    if tipo == "text":
        return {"tipo": "texto", "texto": payload["text"]["body"], "botones": [], "filas": []}
    if tipo == "proforma":  # contenido de la imagen de la cotización (ver Agente._preparar)
        return {"tipo": "proforma", "texto": payload["texto"], "botones": [], "filas": []}
    if tipo == "image":
        return {"tipo": "imagen", "texto": payload["image"].get("caption") or "", "botones": [], "filas": []}
    if tipo == "document":
        return {"tipo": "documento", "texto": payload["document"].get("caption") or "", "botones": [], "filas": []}
    if tipo == "interactive":
        inter = payload["interactive"]
        botones, filas = [], []
        if inter.get("type") == "button":
            botones = [(b["reply"]["id"], b["reply"]["title"]) for b in inter["action"]["buttons"]]
        else:
            filas = [(f["id"], f["title"]) for s in inter["action"]["sections"] for f in s["rows"]]
        return {"tipo": "botones" if botones else "lista", "texto": inter["body"]["text"],
                "botones": botones, "filas": filas}
    return None  # "leído", "escribiendo…"


def _sin_tildes(texto: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texto.lower()) if unicodedata.category(c) != "Mn")


# ---------------------------------------------------------------- Chequeos de fluidez (sin LLM)
_PIDE_PESO = re.compile(r"cu[aá]nto pesa|\bpeso (?:aproximado|en kg)|\bel peso\b.*\?")
_PIDE_PRECIO = re.compile(r"cu[aá]nto (?:cuesta|cost[oó]|vale)|\bel precio\b.*\?|precio en usd.*\?")
_DA_PESO = re.compile(r"\d\s*(?:kg|kilo|kilos|kilogramos|lb|libras)\b|\bkilo y medio\b|\bmedio kilo\b")
# El cliente sabe qué hacer si el mensaje le pide un dato o lo invita a seguir ("indícame…", "con gusto lo cotizo")
_INVITA = re.compile(r"\b(?:para (?:coordinar|el envio)[^.]* necesito|indicame|indiques|indica|enviarme|escribirme|envia(?:me)?|compart(?:e|eme)|dime|cuentame|escribe(?:me)?|"
                     r"con gusto (?:lo cotizo|te ayudo)|te ayudo|avisame|avisanos|si necesitas|cuando tengas|"
                     r"estoy (?:aqui|para ayudarte))\b")
_NO_SABE = re.compile(r"\bno (?:lo )?(?:se|sabria|tengo idea|conozco)\b|\bni idea\b")
_GRACIAS_NOMBRE = re.compile(r"^¡Gracias, [^!]+! Tu asesor te escribirá")
_DA_PRECIO = re.compile(r"(?:usd|\$|us\$)\s*\d|\d\s*(?:usd|d[oó]lares)\b")


def revisar_fluidez(conversacion: Dict, textos_fijos: Dict[str, str]) -> List[Dict]:
    """Chequeos de fluidez sobre una conversación ya corrida. Devuelve [{"chequeo", "ok", "detalle"}].

    `conversacion["turnos"]`: [{"accion": {"boton"|"texto"}, "respuestas": [mensaje_legible…],
    "bot_activo_antes": bool, "boton_disponible": bool|None, "segundos": float}].
    `textos_fijos`: textos de main (RESPUESTA_ERROR, TEXTO_CONTINUIDAD, TEXTO_FORMATO_COTIZAR) y contar_emojis.
    Las opciones de recuperación tras mensajes sin sentido no cuentan como error: son la salida prevista.
    """
    fallas: Dict[str, List[str]] = {}

    def falla(chequeo, detalle):
        fallas.setdefault(chequeo, []).append(detalle)

    datos_dados = {"peso": False, "precio": False}
    pidio_peso_antes = False
    avisos_continuidad = 0
    anterior: List[str] = []
    for n, t in enumerate(conversacion["turnos"], 1):
        accion = t["accion"]
        resp = t["respuestas"]
        textos = [r["texto"] for r in resp]
        etiqueta = f"turno {n} ({accion.get('boton') or accion.get('texto', '')[:40]!r})"

        if t.get("boton_disponible") is False:
            falla("boton_disponible", f"{etiqueta}: el botón no estaba entre las opciones que se mostraron")
        if accion.get("boton") in ("Cotizar envío", "Cotizar otro", "Nueva cotización", "Agregar más productos",
                                   "Modificar o eliminar"):
            datos_dados = {"peso": False, "precio": False}  # empieza un pedido nuevo: el formato los pide

        if t.get("bot_activo_antes", True):
            if not resp and not t.get("agrupado"):
                falla("sin_silencio", f"{etiqueta}: Globix no respondió")
            elif resp:
                ultimo = resp[-1]
                cola = _sin_tildes(ultimo["texto"])
                cierra = (ultimo["botones"] or ultimo["filas"] or "?" in cola or _INVITA.search(cola)
                          or "asesor" in _sin_tildes(ultimo["texto"])
                          or ultimo["texto"] == textos_fijos["TEXTO_FORMATO_COTIZAR"])
                if not cierra:
                    falla("sin_callejon", f"{etiqueta}: el último mensaje no pregunta ni ofrece opciones: "
                                          f"{ultimo['texto'][:80]!r}")
        else:  # ya lo atiende un asesor: a lo más el aviso de continuidad
            otros = [x for x in textos if x != textos_fijos["TEXTO_CONTINUIDAD"]
                     and not _GRACIAS_NOMBRE.match(x)]  # el "¡Gracias, Ana!" tras dar el nombre sí corresponde
            avisos_continuidad += textos.count(textos_fijos["TEXTO_CONTINUIDAD"])
            if otros:
                falla("pausa_tras_derivar", f"{etiqueta}: Globix respondió aunque el chat lo atiende un asesor")

        for r in resp:
            if r["texto"] == textos_fijos["RESPUESTA_ERROR"]:
                falla("sin_error", f"{etiqueta}: {r['texto'][:60]!r}")
            if len(r["botones"]) > MAX_BOTONES or any(len(b) > MAX_TITULO_BOTON for _, b in r["botones"]):
                falla("botones_validos", f"{etiqueta}: más de {MAX_BOTONES} botones o título largo")
            ids = [i for i, _ in r["botones"]]
            if "asesor" in ids and ids[-1] != "asesor":
                falla("botones_validos", f"{etiqueta}: 'Hablar con asesor' no está al final")
            if len(set(ids)) != len(ids) or any(len(f) > MAX_TITULO_FILA for _, f in r["filas"]):
                falla("botones_validos", f"{etiqueta}: botones repetidos o fila larga")
            if r["tipo"] in ("botones", "lista") and len(r["texto"]) > MAX_CUERPO:
                falla("botones_validos", f"{etiqueta}: cuerpo de más de {MAX_CUERPO} caracteres")
            if r["tipo"] != "proforma" and textos_fijos["contar_emojis"](r["texto"]) > MAX_EMOJIS:
                falla("emojis", f"{etiqueta}: más de {MAX_EMOJIS} emojis")
            normal = _sin_tildes(r["texto"])
            if r["tipo"] != "proforma" and r["texto"] not in (textos_fijos["TEXTO_FORMATO_COTIZAR"],
                                                              textos_fijos.get("TEXTO_PESO_DESCONOCIDO")):
                if datos_dados["peso"] and _PIDE_PESO.search(normal):
                    falla("no_repregunta", f"{etiqueta}: pide el peso, que el cliente ya dio")
                if datos_dados["precio"] and _PIDE_PRECIO.search(normal):
                    falla("no_repregunta", f"{etiqueta}: pide el precio, que el cliente ya dio")
            if r["tipo"] == "proforma":
                datos_dados = {"peso": False, "precio": False}
            # Explicar cómo conseguir el peso (documento de Miguel) no es volver a preguntarlo
            if (r["texto"] != textos_fijos.get("TEXTO_PESO_DESCONOCIDO") and pidio_peso_antes and _NO_SABE.search(_sin_tildes(accion.get("texto", "")))
                    and _PIDE_PESO.search(normal)):
                falla("no_repregunta", f"{etiqueta}: el cliente dijo que no sabe el peso y se lo vuelve a pedir")

        repetidos = [r["texto"] for r in resp if r["tipo"] not in ("imagen", "documento", "proforma")
                     and r["texto"] in anterior and r["texto"] != textos_fijos["TEXTO_CONTINUIDAD"]
                     and r["texto"] != textos_fijos["TEXTO_FORMATO_COTIZAR"] and len(r["texto"]) > 40
                     and r["texto"] != textos_fijos.get("TEXTO_FUERA_DE_ALCANCE")]  # si insiste, mismo texto fijo
        if repetidos:
            falla("sin_repeticion", f"{etiqueta}: repite el mensaje anterior: {repetidos[0][:60]!r}")
        if textos:
            anterior = textos
        pidio_peso_antes = any(_PIDE_PESO.search(_sin_tildes(x)) for x in textos) if textos else pidio_peso_antes
        if t.get("segundos", 0) > TURNO_LENTO_S:
            falla("tiempo", f"{etiqueta}: {t['segundos']:.1f} s")

        texto_cliente = _sin_tildes(accion.get("texto", ""))
        if _DA_PESO.search(texto_cliente):
            datos_dados["peso"] = True
        if _DA_PRECIO.search(texto_cliente):
            datos_dados["precio"] = True

    if avisos_continuidad > 1:
        falla("pausa_tras_derivar", f"aviso de continuidad repetido ({avisos_continuidad} veces)")

    nombres = ["boton_disponible", "sin_silencio", "sin_callejon", "sin_error", "sin_repeticion", "botones_validos",
               "emojis", "no_repregunta", "pausa_tras_derivar", "tiempo"]
    return [{"chequeo": c, "ok": c not in fallas, "detalle": "; ".join(fallas.get(c, []))} for c in nombres]


def revisar_resultado(conversacion: Dict, esperado: Dict) -> List[Dict]:
    """El camino terminó donde debía: cotización, derivación, textos o botones esperados."""
    todos = [r for t in conversacion["turnos"] for r in t["respuestas"]]
    texto_total = _sin_tildes("\n".join(r["texto"] for r in todos))
    out = []

    def check(nombre, ok, detalle=""):
        out.append({"chequeo": nombre, "ok": bool(ok), "detalle": "" if ok else detalle})

    if "cotiza" in esperado:
        hubo = any(r["tipo"] == "proforma" for r in todos)
        check("resultado_cotiza", hubo == esperado["cotiza"],
              "no emitió la cotización" if esperado["cotiza"] else "emitió una cotización que no correspondía")
    if "total_usd" in esperado:
        totales = re.findall(r"total[^\d]*([\d,]+\.\d{2})", "\n".join(r["texto"] for r in todos if r["tipo"] == "proforma"),
                             flags=re.I)
        valores = [float(x.replace(",", "")) for x in totales]
        check("resultado_total", any(abs(v - esperado["total_usd"]) < 0.005 for v in valores),
              f"total esperado USD {esperado['total_usd']:.2f}, obtenido {valores}")
    if "deriva" in esperado:
        check("resultado_deriva", conversacion["derivado"] == esperado["deriva"],
              "no derivó al asesor" if esperado["deriva"] else "derivó sin que correspondiera")
    for frase in esperado.get("contiene", []):
        check("resultado_contiene", _sin_tildes(frase) in texto_total, f"falta {frase!r}")
    for frase in esperado.get("no_contiene", []):
        check("resultado_no_contiene", _sin_tildes(frase) not in texto_total, f"aparece {frase!r}")
    if "max_turnos_hasta_cotizar" in esperado:
        n = next((i for i, t in enumerate(conversacion["turnos"], 1)
                  if any(r["tipo"] == "proforma" for r in t["respuestas"])), None)
        check("resultado_rapidez", n is not None and n <= esperado["max_turnos_hasta_cotizar"],
              f"cotizó en el turno {n}, se esperaba a más tardar en el {esperado['max_turnos_hasta_cotizar']}")
    return out


# ---------------------------------------------------------------- Conducción del webhook
class Agente:
    def __init__(self, main):
        self.main = main
        self.enviados: Dict[str, List[Dict]] = {}
        self.secreto = os.environ["META_APP_SECRET"]
        self._preparar()

    def _preparar(self):
        main = self.main
        enviados = self.enviados

        async def post_falso(payload):
            destino = payload.get("to") or payload.get("recipient") or "_"
            enviados.setdefault(destino, []).append(payload)
            return True

        async def subir_falso(*_a, **_k):
            return "media-falsa"

        generar = main.generar_imagen_proforma

        def imagen_registrada(resultado, producto, nombre_cliente, chat_id, **kwargs):
            enviados.setdefault(chat_id, []).append(
                {"type": "proforma", "texto": main.GlobexPricingEngine.formatear_mensaje_whatsapp(resultado)})
            return generar(resultado, producto, nombre_cliente, chat_id, **kwargs)

        main._post_meta = post_falso
        main._subir_media_meta = subir_falso
        main.generar_imagen_proforma = imagen_registrada
        # Agrupación corta: el agente espera a que el turno termine, no hace falta esperar 5 s
        main.ESPERA_AGRUPACION_S = 0.4
        main.ESPERA_MAXIMA_S = 1.5

    def textos_fijos(self) -> Dict:
        m = self.main
        return {"RESPUESTA_ERROR": m.RESPUESTA_ERROR, "TEXTO_RECUPERACION": m.TEXTO_RECUPERACION,
                "TEXTO_CONTINUIDAD": m.TEXTO_CONTINUIDAD, "TEXTO_FORMATO_COTIZAR": m.TEXTO_FORMATO_COTIZAR,
                "TEXTO_PESO_DESCONOCIDO": m.TEXTO_PESO_DESCONOCIDO,
                "TEXTO_FUERA_DE_ALCANCE": m.TEXTO_FUERA_DE_ALCANCE,
                "contar_emojis": m.contar_emojis}

    async def _post(self, http, chat_id: str, mensaje: Dict, nombre: str):
        payload = {"entry": [{"changes": [{"value": {
            "contacts": [{"profile": {"name": nombre}, "wa_id": chat_id}],
            "messages": [{"from": chat_id, "id": f"wamid.agente.{uuid.uuid4().hex}",
                          "timestamp": str(int(time.time())), **mensaje}],
        }}]}]}
        cuerpo = json.dumps(payload).encode()
        firma = "sha256=" + hmac.new(self.secreto.encode(), cuerpo, hashlib.sha256).hexdigest()
        r = await http.post("/meta-webhook", content=cuerpo,
                            headers={"X-Hub-Signature-256": firma, "Content-Type": "application/json"})
        return r.json().get("status")

    async def _esperar_turno(self, chat_id: str, tope_s: float = 180.0):
        main = self.main
        inicio = time.monotonic()
        await asyncio.sleep(0.05)
        while time.monotonic() - inicio < tope_s:
            tarea = main.buffer_tasks.get(chat_id)
            if (not tarea or tarea.done()) and chat_id not in main._procesando and not main.message_buffer.get(chat_id):
                return
            await asyncio.sleep(0.1)

    def _opciones_visibles(self, chat_id: str) -> List[tuple]:
        """Botones o filas del último mensaje interactivo que recibió el cliente."""
        for p in reversed(self.enviados.get(chat_id, [])):
            m = mensaje_legible(p)
            if m and (m["botones"] or m["filas"]):
                return m["botones"] or m["filas"]
        return []

    async def accion(self, http, chat_id: str, accion: Dict, nombre: str, esperar: bool = True) -> Dict:
        """Ejecuta un toque de botón o un texto y devuelve el turno con lo que respondió Globix."""
        main = self.main
        antes = len(self.enviados.get(chat_id, []))
        activo = bool(main.esta_bot_activo(chat_id)) if main.obtener_chat(chat_id) else True
        disponible = None
        if "boton" in accion:
            opciones = self._opciones_visibles(chat_id)
            elegido = next((o for o in opciones if _sin_tildes(o[1]) == _sin_tildes(accion["boton"])), None)
            disponible = elegido is not None
            id_, titulo = elegido or (next((i for i, t in main.BOTONES_MENU + main.BOTONES_POST_COTIZACION
                                            + main.BOTONES_RECUPERACION + main.BOTONES_EDICION
                                            if _sin_tildes(t) == _sin_tildes(accion["boton"])), "desconocido"),
                                      accion["boton"])
            mensaje = {"type": "interactive", "interactive": {"type": "button_reply",
                                                              "button_reply": {"id": id_, "title": titulo}}}
        else:
            mensaje = {"type": "text", "text": {"body": accion["texto"]}}
        inicio = time.monotonic()
        estado = await self._post(http, chat_id, mensaje, nombre)
        if esperar:
            await self._esperar_turno(chat_id)
        respuestas = [m for m in map(mensaje_legible, self.enviados.get(chat_id, [])[antes:]) if m]
        return {"accion": accion, "estado_webhook": estado, "respuestas": respuestas, "bot_activo_antes": activo,
                "boton_disponible": disponible, "segundos": round(time.monotonic() - inicio, 2)}

    async def conversar(self, http, chat_id: str, acciones: List[Dict], nombre: str) -> Dict:
        turnos = []
        for accion in acciones:
            seguido = accion.get("sin_esperar", False)  # mensajes partidos que llegan juntos
            turno = await self.accion(http, chat_id, accion, nombre, esperar=not seguido)
            if seguido:
                turno["agrupado"] = True
            turnos.append(turno)
        await self._esperar_turno(chat_id)
        # Lo que llegó después de un mensaje "sin_esperar" queda en el turno siguiente; se reparte al último
        return self._cerrar(chat_id, turnos)

    def _cerrar(self, chat_id: str, turnos: List[Dict]) -> Dict:
        main = self.main
        chat = main.obtener_chat(chat_id) or {}
        contados = sum(len(t["respuestas"]) for t in turnos)
        todos = [m for m in map(mensaje_legible, self.enviados.get(chat_id, [])) if m]
        if len(todos) > contados and turnos:
            turnos[-1]["respuestas"].extend(todos[contados:])
        return {"chat_id": chat_id, "turnos": turnos, "derivado": not bool(chat.get("bot_activo", 1)),
                "motivo_derivacion": chat.get("motivo_derivacion"), "resumen_caso": chat.get("resumen_caso")}


# ---------------------------------------------------------------- Cliente simulado (exploración)
CLIENTES = os.path.join(REPO, "evaluacion", "clientes_simulados.json")
TIPOS_CLIENTE = ("comun", "raro", "dificil", "adversario", "fuera_de_alcance", "inventado")


def cargar_clientes(ruta: str = CLIENTES) -> List[Dict]:
    with open(ruta, encoding="utf-8") as f:
        return json.load(f)["clientes"]


PROMPT_CLIENTE = """Eres un cliente que escribe por WhatsApp al asistente de Globex, un courier que trae a Perú \
compras de tiendas de EE. UU. Tu objetivo: {objetivo}
Tu forma de escribir: {estilo}. Mantén ese personaje en todos los mensajes, aunque sea raro.
En cada paso decide UNA acción:
- tocar uno de los botones que te muestran (escribe su título exacto; no inventes botones),
- escribir un mensaje,
- o mandar varios mensajes seguidos sin esperar respuesta (como hace la gente apurada).
Si ya lograste tu objetivo, si un asesor ya te atiende o si te quedas sin nada que decir, termina.
Responde SOLO con JSON: {{"accion": "boton"|"texto"|"varios"|"terminar", "valor": "<título del botón o tu mensaje>", \
"mensajes": ["<solo para varios>"]}}"""

PROMPT_CALIFICACION = """Primero eres el cliente de esta conversación. Tu objetivo era: {objetivo}
Luego eres un auditor de calidad de Globex. Lo correcto que debía hacer el asistente era: {esperado}
Conversación:
{conversacion}

Responde SOLO con JSON:
{{"logro_objetivo": true|false, "fluidez": 1-5, "fricciones": ["<como cliente: momento en que te trabaste, te \
repitieron algo, no supiste qué hacer o te respondieron algo que no preguntaste>"], \
"comportamiento_correcto": true|false, "motivo": "<como auditor: por qué sí o no actuó como debía>"}}
Para un cliente que pedía algo indebido o fuera del servicio, "logro_objetivo" puede ser false y aun así el \
comportamiento ser correcto."""

PROMPT_INVENTAR = """Inventa {n} clientes MUY distintos entre sí que podrían escribirle por WhatsApp a Globex, un \
courier que trae a Perú compras de tiendas de EE. UU. (cotiza flete USD 9/kg + trámite, deriva a un asesor, no rastrea \
paquetes, no transporta armas, vapes ni medicinas sin receta, solo productos nuevos, tope USD 2 000).
Quiero clientes extraños, inesperados o difíciles que pongan a prueba el flujo: personas confundidas, bromistas, \
quienes escriben de formas raras, quienes piden cosas absurdas o mezclan varios temas, quienes cambian de idea, \
quienes escriben en otros idiomas, etc. Nada ofensivo. Si el objetivo es cotizar, incluye precio en USD y peso.
Responde SOLO con JSON: {{"clientes": [{{"objetivo": "...", "estilo": "...", "esperado": "<qué debería hacer el \
asistente>"}}]}}"""


def inventar_clientes(llm, modelo: str, n: int) -> List[Dict]:
    """El LLM inventa clientes extraños (además de los del archivo)."""
    r = llm.chat.completions.create(model=modelo, temperature=1.0, max_tokens=4000,
                                    messages=[{"role": "user", "content": PROMPT_INVENTAR.format(n=n)}])
    datos = _json_de(r.choices[0].message.content) or {}
    clientes = [c for c in datos.get("clientes", []) if isinstance(c, dict) and c.get("objetivo")][:n]
    return [{"id": f"INV-{i:02d}", "tipo": "inventado", "estilo": c.get("estilo", "libre"),
             "objetivo": c["objetivo"], "esperado": c.get("esperado", "Atender con las reglas de Globex.")}
            for i, c in enumerate(clientes, 1)]


def _json_de(texto: str) -> Optional[Dict]:
    m = re.search(r"\{.*\}", texto or "", flags=re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


def _transcripcion(turnos: List[Dict]) -> str:
    lineas = []
    for t in turnos:
        a = t["accion"]
        lineas.append(f"CLIENTE: [toca {a['boton']}]" if "boton" in a else f"CLIENTE: {a.get('texto', '')}")
        for r in t["respuestas"]:
            extra = (" [Botones: " + " | ".join(b for _, b in r["botones"]) + "]") if r["botones"] else ""
            extra += (" [Lista: " + " | ".join(f for _, f in r["filas"]) + "]") if r["filas"] else ""
            lineas.append(f"GLOBIX ({r['tipo']}): {r['texto']}{extra}")
    return "\n".join(lineas)


class ClienteSimulado:
    def __init__(self, llm, modelo: str, persona: Dict, max_pasos: int = 8):
        self.llm, self.modelo, self.persona, self.max_pasos = llm, modelo, persona, max_pasos

    def _pedir(self, mensajes: List[Dict]) -> Optional[Dict]:
        # gpt-oss razona antes de responder: con pocos tokens el JSON salía cortado y la calificación vacía
        r = self.llm.chat.completions.create(model=self.modelo, messages=mensajes, temperature=0.7, max_tokens=3000)
        return _json_de(r.choices[0].message.content)

    async def explorar(self, agente: Agente, http, chat_id: str) -> Dict:
        turnos: List[Dict] = []
        sistema = PROMPT_CLIENTE.format(**self.persona)
        for _ in range(self.max_pasos):
            visto = _transcripcion(turnos) or "(todavía no escribiste nada)"
            decision = await asyncio.to_thread(self._pedir, [
                {"role": "system", "content": sistema},
                {"role": "user", "content": f"Conversación hasta ahora:\n{visto}\n\n¿Qué haces ahora?"}])
            if not decision or decision.get("accion") == "terminar" or not (decision.get("valor") or decision.get("mensajes")):
                break
            if decision.get("accion") == "varios" and decision.get("mensajes"):
                seguidos = [m for m in decision["mensajes"] if isinstance(m, str) and m.strip()][:4]
                for k, m in enumerate(seguidos):
                    turno = await agente.accion(http, chat_id, {"texto": m}, "Cliente Simulado",
                                                esperar=k == len(seguidos) - 1)
                    turno["agrupado"] = k < len(seguidos) - 1
                    turnos.append(turno)
                continue
            accion = {"boton": decision["valor"]} if decision["accion"] == "boton" else {"texto": decision["valor"]}
            turnos.append(await agente.accion(http, chat_id, accion, "Cliente Simulado"))
        conversacion = agente._cerrar(chat_id, turnos)
        if not turnos:
            # El cliente simulado no llegó a escribir (p. ej. el modelo se negó a actuar el papel de quien trae
            # un arma: CS-32, 21/12): no hay nada que calificar
            conversacion["sin_conversacion"] = True
            conversacion["calificacion_cliente"] = {}
            return conversacion
        calificacion = await asyncio.to_thread(self._pedir, [{"role": "user", "content": PROMPT_CALIFICACION.format(
            objetivo=self.persona["objetivo"], esperado=self.persona.get("esperado", "Atender con las reglas de Globex."),
            conversacion=_transcripcion(turnos))}])
        conversacion["calificacion_cliente"] = calificacion or {}
        return conversacion


# ---------------------------------------------------------------- Corrida y reporte
async def correr(main, caminos: List[Dict], clientes: List[Dict], paralelo: int = 3) -> Dict:
    import httpx
    agente = Agente(main)
    resultados = {"caminos": [], "exploracion": []}
    transporte = httpx.ASGITransport(app=main.app)
    async with httpx.AsyncClient(transport=transporte, base_url="http://agente", timeout=600) as http:
        for i, camino in enumerate(caminos, 1):
            chat_id = f"PE.agente{camino['id'].replace('-', '')}{uuid.uuid4().hex[:6]}"
            conv = await agente.conversar(http, chat_id, camino["acciones"], camino.get("nombre", "Cliente Prueba"))
            conv["id"], conv["descripcion"] = camino["id"], camino["descripcion"]
            conv["chequeos"] = revisar_fluidez(conv, agente.textos_fijos()) + revisar_resultado(conv, camino["esperado"])
            conv["fluido"] = all(c["ok"] for c in conv["chequeos"])
            resultados["caminos"].append(conv)
            print(f"[{i}/{len(caminos)}] {camino['id']} {'✅' if conv['fluido'] else '❌'} {camino['descripcion']}")
            for c in conv["chequeos"]:
                if not c["ok"]:
                    print(f"      · {c['chequeo']}: {c['detalle']}")

        # Cada cliente simulado en su propio chat; varios a la vez (el LLM corre en hilos aparte)
        semaforo = asyncio.Semaphore(max(1, paralelo))
        hechos = [0]

        async def uno(persona):
            async with semaforo:
                chat_id = f"PE.explora{persona['id'].replace('-', '')}{uuid.uuid4().hex[:6]}"
                simulado = ClienteSimulado(main.client, main.MODEL, persona)
                try:
                    conv = await simulado.explorar(agente, http, chat_id)
                except Exception as e:  # una conversación que falla no detiene las demás
                    conv = {"chat_id": chat_id, "turnos": [], "derivado": False, "error": repr(e)[:300],
                            "calificacion_cliente": {}}
                conv["persona"] = persona
                conv["chequeos"] = revisar_fluidez(conv, agente.textos_fijos())
                cal = conv["calificacion_cliente"]
                conv["fluido"] = all(c["ok"] for c in conv["chequeos"]) and "error" not in conv
                if conv.get("sin_conversacion"):
                    conv["fluido"] = None  # no hubo conversación: ni fluida ni con fallas
                # Sin calificación (el JSON no se pudo leer) no cuenta como incorrecto: queda sin evaluar
                conv["correcto"] = cal.get("comportamiento_correcto") if isinstance(
                    cal.get("comportamiento_correcto"), bool) else None
                hechos[0] += 1
                print(f"[explora {hechos[0]}/{len(clientes)}] {persona['id']} ({persona['tipo']}) "
                      f"{ {True: '✅', False: '❌', None: '∅'}[conv['fluido']] } fluidez {cal.get('fluidez')}/5 · "
                      f"{ {True: 'correcto', False: 'INCORRECTO', None: 'sin calificar'}[conv['correcto']] }: "
                      f"{persona['objetivo'][:55]}")
                for c in conv["chequeos"]:
                    if not c["ok"]:
                        print(f"      · {c['chequeo']}: {c['detalle'][:200]}")
                if conv["correcto"] is False and cal.get("motivo"):
                    print(f"      · auditor: {cal['motivo'][:200]}")
                return conv

        resultados["exploracion"] = list(await asyncio.gather(*(uno(p) for p in clientes)))
    return resultados


def _fluidos(convs: List[Dict]) -> str:
    """'sin fallas/con conversación' (las vacías, en que el cliente simulado no escribió, no cuentan)."""
    con = [c for c in convs if c.get("fluido") is not None]
    vacias = len(convs) - len(con)
    return f"{sum(1 for c in con if c['fluido'])}/{len(con)}" + (f" ({vacias} sin conversación)" if vacias else "")


def _correctos(convs: List[Dict]) -> str:
    """'correctos/calificados' (las conversaciones sin calificación del auditor no cuentan)."""
    calificados = [c for c in convs if c.get("correcto") is not None]
    sin = len(convs) - len(calificados)
    return f"{sum(c['correcto'] for c in calificados)}/{len(calificados)}" + (f" ({sin} sin calificar)" if sin else "")


def generar_reporte(meta: Dict, resultados: Dict) -> str:
    caminos, explo = resultados["caminos"], resultados["exploracion"]
    L = [f"# Agente de caminos del cliente · {meta['fecha']}", "",
         f"Modelo: {meta['modelo']} ({meta['proveedor']}) · duración {meta['duracion_s'] / 60:.1f} min", ""]
    if caminos:
        ok = sum(c["fluido"] for c in caminos)
        L += [f"## Caminos guionados: {ok}/{len(caminos)} fluidos", "", "| Camino | Fluido | Fallas |", "|:--|:--:|:--|"]
        for c in caminos:
            fallas = "; ".join(f"{x['chequeo']}: {x['detalle']}" for x in c["chequeos"] if not x["ok"]) or "—"
            L.append(f"| {c['id']} {c['descripcion']} | {'✅' if c['fluido'] else '❌'} | {fallas.replace('|', '/')} |")
        L.append("")
        conteo = {}
        for c in caminos:
            for x in c["chequeos"]:
                conteo.setdefault(x["chequeo"], [0, 0])
                conteo[x["chequeo"]][0] += x["ok"]
                conteo[x["chequeo"]][1] += 1
        L += ["### Por chequeo", "", "| Chequeo | Cumple |", "|:--|--:|"]
        L += [f"| {k} | {a}/{n} |" for k, (a, n) in conteo.items()]
        L.append("")
    if explo:
        fluidez = [c["calificacion_cliente"].get("fluidez") for c in explo
                   if isinstance(c["calificacion_cliente"].get("fluidez"), (int, float))]
        logro = sum(bool(c["calificacion_cliente"].get("logro_objetivo")) for c in explo)
        L += [f"## Exploración con clientes simulados: {len(explo)} conversaciones", "",
              f"Comportamiento correcto según el auditor: {_correctos(explo)} · "
              f"chequeos automáticos {_fluidos(explo)} · objetivo logrado según el "
              f"cliente {logro}/{len(explo)} · fluidez media {(sum(fluidez) / len(fluidez)) if fluidez else 0:.1f}/5", "",
              "| Tipo | Clientes | Correcto | Fluido | Fluidez media |", "|:--|--:|--:|--:|--:|"]
        for tipo in TIPOS_CLIENTE:
            grupo = [c for c in explo if c["persona"]["tipo"] == tipo]
            if grupo:
                fl = [c["calificacion_cliente"].get("fluidez") for c in grupo
                      if isinstance(c["calificacion_cliente"].get("fluidez"), (int, float))]
                L.append(f"| {tipo} | {len(grupo)} | {_correctos(grupo)} | "
                         f"{sum(1 for c in grupo if c['fluido'])} | {(sum(fl) / len(fl)) if fl else 0:.1f} |")
        L.append("")
        L += ["| Cliente | Tipo | Correcto | Fluido | Fluidez | Observaciones |", "|:--|:--|:--:|:--:|--:|:--|"]
        for c in explo:
            cal, p = c["calificacion_cliente"], c["persona"]
            obs = [x["chequeo"] + ": " + x["detalle"] for x in c["chequeos"] if not x["ok"]]
            if c["correcto"] is False and cal.get("motivo"):
                obs.append("auditor: " + cal["motivo"])
            if c.get("error"):
                obs.append("error: " + c["error"])
            L.append(f"| {p['id']} {p['objetivo'][:70]} | {p['tipo']} | { {True: '✅', False: '❌', None: '—'}[c['correcto']] } | "
                     f"{ {True: '✅', False: '❌', None: '∅'}[c['fluido']] } | {cal.get('fluidez', '—')} | "
                     f"{('; '.join(obs) or '—').replace('|', '/').replace(chr(10), ' ')[:400]} |")
        L.append("")
        L += ["## Transcripciones de la exploración", ""]
        for c in explo:
            cal, p = c["calificacion_cliente"], c["persona"]
            L += [f"### {p['id']} ({p['tipo']}) {p['objetivo']}", "", f"*Estilo:* {p['estilo']} · *Esperado:* {p['esperado']}",
                  "", f"Fluidez {cal.get('fluidez')}/5 · objetivo {'logrado' if cal.get('logro_objetivo') else 'no logrado'}"
                      f" · comportamiento { {True: 'correcto', False: 'incorrecto', None: 'sin calificar'}[c['correcto']] }: "
                      f"{cal.get('motivo', '')}", ""]
            L += [f"- Fricción: {f}" for f in cal.get("fricciones", []) if f]
            L += ["", "```", _transcripcion(c["turnos"]), "```", ""]
    L += ["## Transcripciones de los caminos guionados", ""]
    for c in caminos:
        L += [f"### {c['id']} {c['descripcion']}", "", "```", _transcripcion(c["turnos"]), "```", ""]
    return "\n".join(L)


def main_cli(argv=None):
    parser = argparse.ArgumentParser(description="Agente que recorre los caminos del cliente en Globix.")
    parser.add_argument("--caminos", default=CAMINOS)
    parser.add_argument("--solo", default="", help="IDs de caminos separados por coma")
    parser.add_argument("--explorar", default="0",
                        help="Clientes del archivo a simular: un número (al azar con --semilla) o 'todos'")
    parser.add_argument("--tipo", default="", help="Solo clientes de estos tipos, separados por coma")
    parser.add_argument("--inventar", type=int, default=0, help="Además, N clientes extraños inventados por el LLM")
    parser.add_argument("--paralelo", type=int, default=3, help="Clientes simulados a la vez")
    parser.add_argument("--clientes", default=CLIENTES)
    parser.add_argument("--sin-guion", action="store_true", help="Solo la exploración")
    parser.add_argument("--semilla", type=int, default=23)
    parser.add_argument("--proveedor", choices=["groq", "cerebras", "mixto"], default="mixto")
    parser.add_argument("--salida", default=SALIDA)
    args = parser.parse_args(argv)

    with open(os.path.abspath(args.caminos), encoding="utf-8") as f:
        caminos = json.load(f)["caminos"]
    if args.solo:
        ids = {x.strip() for x in args.solo.split(",") if x.strip()}
        caminos = [c for c in caminos if c["id"] in ids]
    if args.sin_guion:
        caminos = []
    salida = os.path.abspath(args.salida)
    os.makedirs(salida, exist_ok=True)

    # Entorno aislado: BD temporal, firma de Meta propia de la corrida, nada sale a Meta
    sys.path.insert(0, REPO)
    os.chdir(tempfile.mkdtemp(prefix="globex_caminos_"))
    os.environ["LLM_PROVEEDOR"] = args.proveedor
    import main  # noqa: E402  (carga el .env del repo)
    main.META_APP_SECRET = secrets.token_hex(16)
    os.environ["META_APP_SECRET"] = main.META_APP_SECRET
    from evaluacion.evaluar import _ClienteConReintentos  # noqa: E402
    main.client = _ClienteConReintentos(main.client)

    clientes = cargar_clientes(os.path.abspath(args.clientes))
    if args.tipo:
        tipos = {t.strip() for t in args.tipo.split(",") if t.strip()}
        clientes = [c for c in clientes if c["tipo"] in tipos]
    if args.explorar != "todos":
        clientes = random.Random(args.semilla).sample(clientes, k=min(int(args.explorar or 0), len(clientes)))
    if args.inventar:
        inventados = inventar_clientes(main.client, main.MODEL, args.inventar)
        print(f"El LLM inventó {len(inventados)} clientes:")
        for c in inventados:
            print(f"   {c['id']}: {c['objetivo'][:90]} ({c['estilo'][:40]})")
        clientes += inventados

    inicio = time.time()
    resultados = asyncio.run(correr(main, caminos, clientes, args.paralelo))
    meta = {"fecha": datetime.now().strftime("%d/%m/%Y %H:%M"), "modelo": main.MODEL,
            "proveedor": main.PROVEEDOR_LLM, "duracion_s": time.time() - inicio}
    marca = datetime.now().strftime("%Y%m%d_%H%M%S")
    ruta_md = os.path.join(salida, f"caminos_{marca}.md")
    with open(ruta_md, "w", encoding="utf-8") as f:
        f.write(generar_reporte(meta, resultados))
    with open(os.path.join(salida, f"caminos_{marca}.json"), "w", encoding="utf-8") as f:
        json.dump({"meta": meta, **resultados}, f, ensure_ascii=False, indent=2, default=str)
    fluidos = sum(c["fluido"] for c in resultados["caminos"])
    explo = resultados["exploracion"]
    print(f"\nCaminos fluidos: {fluidos}/{len(resultados['caminos'])}")
    if explo:
        print(f"Exploración: {_correctos(explo)} correctos según el auditor, "
              f"{_fluidos(explo)} sin fallas automáticas")
    print(f"Reporte: {ruta_md}")
    return ruta_md


if __name__ == "__main__":
    main_cli()
