"""Base de conocimiento ampliada de Globex: 132 preguntas frecuentes con su respuesta orientativa.

Fuente: `conocimiento/respuestas_globex_132.txt` y `conocimiento/preguntas_globex_132.txt`,
preparados por el equipo a partir de consultas reales, flyers y reglas comerciales (14/11/2026).
Cada entrada trae la respuesta para el cliente y los criterios de calidad (indispensable,
no aceptable, orientación al asesor), que también usa la evaluación.

El LLM no redacta estas respuestas: busca candidatas con `buscar` y Globix envía la respuesta
orientativa tal cual, para que el cliente reciba solo texto revisado por el equipo.
"""

import math
import os
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from typing import Dict, List, Optional

CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "conocimiento")
ARCHIVO_RESPUESTAS = os.path.join(CARPETA, "respuestas_globex_132.txt")
ARCHIVO_PREGUNTAS = os.path.join(CARPETA, "preguntas_globex_132.txt")

# Rótulo en el archivo -> campo
CAMPOS = {
    "Respuesta orientativa": "respuesta",
    "Indispensable": "indispensable",
    "Opcional": "opcional",
    "Alternativas aceptables": "alternativas",
    "Aclaración pertinente": "aclaracion",
    "Orientación al asesor": "orientacion_asesor",
    "No aceptable": "no_aceptable",
    "Fuente comercial": "fuente",
}
_ENCABEZADO = re.compile(r"^(G\d{3})\s*(.*)$")
SIN_ASESOR = "No se requiere"
# Fuera de la búsqueda (14/11, decisión del usuario): hablan del "free tax" de Amazon/eBay por la
# alianza, que contradice la regla vigente (7 % de TAX en cualquier tienda si el precio no lo incluye).
# Siguen en el archivo; el equipo actualizará el banco.
EXCLUIDAS = {f"G{n:03d}" for n in range(61, 83)} | {"G084"}

# Respuestas que siempre terminan en el asesor, decida lo que decida el LLM (pedido del usuario, 14/11)
# Se derivan siempre (guía de criterios §6): reempaque y operaciones físicas con las cajas (regla A17),
# reclamos e incidencias (G037) y compra asistida, cuando Globex compraría por el cliente (G058)
DERIVA_SIEMPRE = {"G126", "G127", "G037", "G058"}
# Pagos: no son motivo de derivación (guía §6, "pagos concretos" fuera de los 8 motivos). La respuesta
# aprobada ya dice que el asesor da la cuenta; se ignora derivar=true del LLM. El cliente igual puede
# pedir un asesor (derivar_a_asesor).
NUNCA_DERIVA = {"G029", "G032", "G116", "G117", "G119", "G120", "G121",
                # Rutas no ofrecidas (guía §6: no se deriva solo por preguntar por otra ruta)
                "G013", "G059", "G060"}

# Palabras con que los clientes preguntan por cada FAQ del menú (para que la búsqueda las encuentre)
PALABRAS_KB = {
    "direccion_miami": "dirección de Miami casillero dónde envío cómo mando mis paquetes compras al almacén shipping address",
    "olvido_gx": "olvidé poner GX ya compré sin GX no puse GX me faltó agregarlo cómo corregir el destinatario",
    "despues_compra_miami": "ya hice mi compra ya compré y ahora qué sigue qué hago después de comprar en la tienda",
    "plazos_entrega": "cuánto demora cuántos días tarda en llegar plazo de entrega",
    "entrega_lima": "recojo en Lima oficina delivery domicilio dónde recojo horario",
    "cobertura_provincias": "envían a provincias Arequipa Trujillo Cusco Piura Chiclayo Olva Shalom agencia",
    "como_funciona": "cómo funciona el servicio cómo compro pasos courier",
    "metodos_pago": "cómo pago formas de pago Yape Plin tarjeta transferencia",
    "reglas_productos": "ropa nueva usada cumple condición estado máximo cuántos perfumes cremas maquillaje "
                        "calzado zapatos juguetes figuras de colección shampoo receta no admitidos se puede traer",
    "tax_incluido": "precio final con tax incluido agrego otro 7 % sumo impuesto otra vez total ya incluye "
                    "tax no separa el impuesto desglose",
    "tarifas": "tarifa por kilo cuánto cobran por kg precio por kilogramo peso mínimo facturable desaduanaje "
               "peso que se cobra",
}  # inicio de "Orientación al asesor" cuando no hace falta


def _normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in sin_tildes if not unicodedata.combining(c))


# Consultas de la dirección del almacén que mantienen los botones de Miami.
CAMPOS_MIAMI = {
    "G002", "G003", "G004", "G005", "G006", "G007", "G008", "G035", "G036", "G039", "G040",
    "G041", "G042", "G043", "G044", "G045", "G046", "G047", "G048", "G049", "G050", "G051",
    "G052", "G053", "KB-despues_compra_miami",
}


def consulta_miami(texto: str, tras_flyer: bool = False, *, entrega_peru: bool = False) -> Optional[str]:
    """Atajos a las FAQ para una sola pregunta. Las consultas mixtas siguen el flujo normal."""
    if "\n" in texto or texto.count("?") > 1:
        return None
    t = re.sub(r"[^a-z0-9/]+", " ", _normalizar(texto)).strip()
    t = re.sub(r"^(?:hola |y )| por favor$", "", t)
    if re.fullmatch(r"(?:que direccion (?:de envio )?(?:pongo|uso|coloco|ingreso) en (?:la tienda|amazon|ebay)"
                    r"|(?:cual es |me repites |me das )?la direccion (?:del almacen )?(?:de|en) miami)", t):
        return "KB-direccion_miami"
    envio = re.fullmatch(
        r"(?:como(?: hago para| puedo| debo)?|a ?donde|donde|a que direccion|quiero|necesito) "
        r"(?:(?:les|te) )?(?:envio|mando|enviar(?:les)?|mandar(?:les)?) "
        r"(?:(?:mis?|los?|las?|el|un|una) )?(?:paquetes?|compras?|pedidos?|productos?)"
        r"(?P<destino> a (?:miami|globex|(?:su |sus |los |el )?almacen(?:es)?(?: (?:de|en) miami)?)"
        r"| al almacen(?: (?:de|en) miami)?)?", t
    )
    # Al coordinar la entrega local, «quiero enviar mi pedido» puede referirse a la agencia.
    if envio and (not entrega_peru or "miami" in (envio["destino"] or "")):
        return "KB-direccion_miami"

    # «¿Y si no lo puse?» solo se entiende después de hablar de la dirección.
    if not tras_flyer and not re.search(r"\bgx\b", t):
        return None
    t = re.sub(r"^(?:que (?:hago|pasa) si |si )", "", t)
    if re.fullmatch(r"(?:(?:ya )?(?:compre|hice (?:mi|la) compra) (?:y )?)?"
                    r"(?:(?:(?:se me olvido|olvide)(?: poner| agregar| colocar)?|no puse|sin) (?:el )?gx"
                    r"|no lo puse|(?:se me olvido|olvide) (?:ponerlo|agregarlo))"
                    r"(?: al comprar| en mi nombre)?(?: que hago)?", t):
        return "KB-olvido_gx"
    if re.fullmatch(r"(?:la tienda )?no (?:me )?(?:acepta|permite|deja poner) (?:la barra|el /|/)|"
                    r"(?:puedo (?:poner|escribir) )?(?:gx )?sin (?:la )?barra", t):
        return "G050"
    if re.fullmatch(r"(?:que (?:es|significa)|para que (?:es|sirve)|por que (?:poner|usar)) (?:el )?gx", t):
        return "G046"
    if re.fullmatch(r"(?:donde|en que campo) (?:lo pongo|(?:pongo|escribo|coloco|va) (?:el )?gx)", t):
        return "G003"
    if re.fullmatch(r"(?:me pide |la tienda (?:me )?pide )?(?:el )?nombre y (?:el )?apellido (?:por separado|separados)", t):
        return "G004"
    if t in ("ya compre", "ya compre y ahora", "ya compre que sigue", "ya hice mi compra", "ya compre que hago"):
        return "KB-despues_compra_miami"
    if t in ("envio o facturacion", "es de envio o facturacion", "shipping o billing", "es para facturacion"):
        return "G044"
    if t in ("la suite", "que es la suite", "que significa suite 101"):
        return "G042"
    if re.fullmatch(r"(?:que (?:pongo|va) en )?(?:la )?(?:linea|address line) [12]", t):
        return "G002"
    return None


def leer_respuestas(ruta: str = ARCHIVO_RESPUESTAS) -> Dict[str, Dict]:
    entradas: Dict[str, Dict] = {}
    actual = None
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea:
                continue
            m = _ENCABEZADO.match(linea)
            if m:
                actual = {"id": m.group(1), "tema": m.group(2).strip()}
                entradas[actual["id"]] = actual
                continue
            if actual is None:
                continue
            for rotulo, campo in CAMPOS.items():
                if linea.startswith(rotulo + " "):
                    actual[campo] = linea[len(rotulo) + 1:].strip()
                    break
    return entradas


def leer_preguntas(ruta: str = ARCHIVO_PREGUNTAS) -> Dict[str, str]:
    preguntas: Dict[str, List[str]] = {}
    actual = None
    with open(ruta, encoding="utf-8") as f:
        for linea in f:
            linea = linea.rstrip("\n")
            m = re.match(r"^(G\d{3})\s*$", linea.strip())
            if m:
                actual = m.group(1)
                preguntas[actual] = []
            elif actual and linea.strip():
                preguntas[actual].append(linea.strip())
    return {k: " ".join(v) for k, v in preguntas.items()}


# Respuestas de rutas actualizadas (16/11, decisión del usuario: seguir el criterio del juez del equipo).
# Las del banco de 132 decían "un asesor debe confirmar", y el juez pide una negativa clara: Globex hace
# courier de EE. UU. a Perú y no ofrece otras rutas ni excepciones mediante asesor. El archivo
# conocimiento/respuestas_globex_132.txt no se modifica.
RESPUESTAS_ACTUALIZADAS = {
    "G013": ("Por el momento no realizamos envíos desde otros países (por ejemplo, España) hacia Perú. "
             "Nuestro servicio es courier de Estados Unidos a Perú."),
    "G059": ("No realizamos ese recorrido: un envío directo de China a Perú, sin pasar por nuestro almacén de Miami, "
             "queda fuera del servicio. Globex hace courier de Estados Unidos a Perú; lo que cuenta es desde dónde se "
             "despacha el paquete, no el país de la marca. Si el vendedor puede enviarlo a nuestro almacén de Miami, "
             "desde ahí sí te lo traemos a Perú."),
    "G060": ("Nuestro servicio cubre Estados Unidos hacia Perú; no hacemos envíos en sentido inverso, "
             "de Perú a Estados Unidos."),
    # Banco de desarrollo de 137 (16/11, el usuario pidió ajustarlas al criterio del juez):
    # VFAQ002: los campos pueden venir traducidos; VFAQ019: G056 empezaba con "No" ante "¿puedo
    # informarme antes?"; VFAQ024: G093 decía "ambos" y el cliente puede tener tres o más trackings.
    "G002": ("En *Address line 1* (o *Dirección principal*) escribe 7270 NW 35TH TERRACE y en *Address line 2* "
             "(o *Apartamento/Suite*) coloca SUITE 101. Tu nombre no va en la suite: va en el campo del "
             "destinatario, con GX."),
    "G003": ("En *Nombre del destinatario*, coloca *GX* una sola vez, antes o después de tu nombre y apellido "
             "reales. Por ejemplo, *GX / Ana Pérez*."),
    "G004": ("Si la tienda separa los campos, en *Nombre* escribe *GX* seguido de tu nombre y en *Apellido* escribe "
             "tu apellido. Usa tus datos reales y coloca GX una sola vez."),
    "G044": ("Usa la dirección del almacén en *Dirección de envío* (Shipping address). "
             "En *Dirección de facturación* (Billing address) ingresa los datos que correspondan a tu medio de pago."),
    "G046": ("*GX* nos ayuda a identificar tu paquete en el almacén de Miami. Escríbelo junto a tu nombre "
             "y apellido reales en el campo del destinatario."),
    "G050": ("Si la tienda no acepta la barra, puedes omitirla. Por ejemplo, *GX Ana Pérez*. "
             "Usa tu nombre y apellido reales y conserva *GX*."),
    "G056": ("Sí. Puedes informarte antes de comprar, sin iniciar una operación ni enviar documentos. Así funciona: "
             "compras en la tienda de EE. UU. usando la dirección de nuestro almacén en Miami, la tienda entrega ahí "
             "y Globex lleva tu compra a Perú."),
    "G093": ("Informa todos los trackings (dos, tres o los que sean) y a qué productos o paquetes corresponden. Si son "
             "parte de una misma cotización, en Miami se espera a que lleguen todos y luego se consolidan en una sola "
             "guía para el envío a Perú. Los trackings originales se conservan; no se sustituyen por uno inventado."),
    # VFAQ025 y VFAQ036: decir dónde se encuentra el tracking y qué tramo hace cada uno
    "G089": ("Es el número de seguimiento que te da la tienda o el transportista. Lo encuentras en la información de "
             "envío de tu orden (en tu cuenta de la tienda o en su correo de despacho). Sirve para seguir el envío; no "
             "es una confirmación automática de recepción de Globex."),
    "G038": ("Sí. Globex trae tu compra desde el almacén de Miami a Perú y prepara su despacho a una agencia Shalom; "
             "Shalom hace el tramo nacional hasta la agencia de tu destino, donde la recoges. Se debe confirmar la "
             "agencia exacta."),
}

# Palabras de búsqueda extra: la pregunta del banco no siempre usa las mismas palabras que el cliente
PALABRAS_EXTRA = {
    "G002": "dirección principal apartamento suite campos separados formulario traducido address line 1 line 2",
    "G004": "nombre apellido separados first name last name dónde va GX ambos campos",
    "G044": "shipping address billing address dirección de envío o facturación",
    "G046": "qué significa GX para qué sirve dónde escribo GX en qué campo lo pongo",
    "G050": "sin barra slash no acepta el símbolo caracteres especiales entre GX y mi nombre",
    "G056": "comparando tiendas aún no compro sin orden antes de pagar información cómo usar Miami",
    "G093": "tres trackings varios códigos de seguimiento paquetes divididos misma cotización",
    "G013": "otro país España Madrid Europa sin pasar por Estados Unidos trayecto desde otro país hacia Perú",
    "G059": "China Shenzhen Guangzhou despacho directo desde China sin recepción en Miami proveedor chino",
    "G115": "diferenciar pagos tienda Globex Shalom qué pago a quién pagos separados distintos conceptos provincia",
}


@lru_cache(maxsize=1)
def entradas() -> Dict[str, Dict]:
    datos = leer_respuestas()
    for gid, pregunta in leer_preguntas().items():
        if gid in datos:
            datos[gid]["pregunta"] = pregunta
    for gid, texto in RESPUESTAS_ACTUALIZADAS.items():
        if gid in datos:
            datos[gid]["respuesta"] = texto
    for gid, extra in PALABRAS_EXTRA.items():
        if gid in datos:
            datos[gid]["pregunta"] = f"{datos[gid].get('pregunta', '')} {extra}"
    # Las FAQ aprobadas del menú (knowledge_base.py) también son candidatas: cubren datos que
    # las 132 no tienen (por ejemplo, que a provincias solo se envía por Shalom y no por Olva)
    from knowledge_base import KB_GLOBEX
    for tema, faq in KB_GLOBEX.items():
        if tema not in PALABRAS_KB:
            continue
        datos[f"KB-{tema}"] = {"id": f"KB-{tema}", "tema": faq["titulo"],
                               "pregunta": f"{faq['titulo']} {PALABRAS_KB[tema]}",
                               "respuesta": faq["contenido"], "orientacion_asesor": SIN_ASESOR + " (FAQ del menú)."}
    return datos


def requiere_asesor(entrada: Dict) -> bool:
    """La entrada indica que, en algún caso, interviene un asesor."""
    return not (entrada.get("orientacion_asesor") or "").startswith(SIN_ASESOR)


# ------------------------------------------------------------------ búsqueda

def _trigramas(texto: str) -> List[str]:
    """Trigramas de caracteres por palabra: toleran faltas ("direcsion", "k llegue")."""
    salida = []
    for palabra in re.findall(r"[a-z0-9]+", _normalizar(texto)):
        p = f" {palabra} "
        salida += [p[i:i + 3] for i in range(len(p) - 2)]
    return salida


@lru_cache(maxsize=1)
def _indice():
    docs = {}
    for gid, e in entradas().items():
        if gid in EXCLUIDAS:
            continue
        # La pregunta y el tema pesan el doble que la respuesta
        texto = " ".join([e.get("pregunta", "")] * 2 + [e.get("tema", "")] * 2 + [e.get("respuesta", "")])
        docs[gid] = Counter(_trigramas(texto))
    n = len(docs)
    df = Counter(t for c in docs.values() for t in c)
    idf = {t: math.log((1 + n) / (1 + d)) + 1 for t, d in df.items()}
    vectores = {}
    for gid, c in docs.items():
        v = {t: f * idf[t] for t, f in c.items()}
        norma = math.sqrt(sum(x * x for x in v.values())) or 1.0
        vectores[gid] = {t: x / norma for t, x in v.items()}
    return vectores, idf


# Ciudades de origen frecuentes -> país, para que la búsqueda encuentre las respuestas de rutas
_PAIS_DE_CIUDAD = {
    "china": ("shenzhen", "guangzhou", "shanghai", "shangai", "yiwu", "pekin", "beijing", "hong kong", "aliexpress",
              "alibaba", "temu", "shein"),
    "españa": ("madrid", "barcelona", "valencia", "sevilla"),
}


def _con_pais(pregunta: str) -> str:
    bajo = pregunta.lower()
    extra = [pais for pais, ciudades in _PAIS_DE_CIUDAD.items() if any(c in bajo for c in ciudades)]
    return pregunta + (" " + " ".join(extra) if extra else "")


def buscar(pregunta: str, k: int = 4) -> List[Dict]:
    """Las k entradas más parecidas a la pregunta (similitud coseno de trigramas TF-IDF)."""
    vectores, idf = _indice()
    c = Counter(_trigramas(_con_pais(pregunta)))
    q = {t: f * idf[t] for t, f in c.items() if t in idf}
    norma = math.sqrt(sum(x * x for x in q.values())) or 1.0
    puntajes = []
    for gid, v in vectores.items():
        s = sum(x * v.get(t, 0.0) for t, x in q.items()) / norma
        puntajes.append((s, gid))
    puntajes.sort(reverse=True)
    datos = entradas()
    return [{**datos[gid], "puntaje": round(s, 3)} for s, gid in puntajes[:k] if s > 0]


def candidatos_para_llm(pregunta: str, k: int = 4) -> List[Dict]:
    """Lo que ve el LLM de cada candidata: lo justo para elegir y decidir si deriva."""
    return [{"id": e["id"], "tema": e["tema"], "pregunta_ejemplo": e.get("pregunta", ""),
             "respuesta": e.get("respuesta", ""), "orientacion_asesor": e.get("orientacion_asesor", "")}
            for e in buscar(pregunta, k)]
