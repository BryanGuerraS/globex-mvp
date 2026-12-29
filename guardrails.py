"""Guardrail de elegibilidad y mercancía restringida para Globex Courier.

Alineado con las fichas F28, F30, F31 y casuísticas CE11, CE12 de SUNAT/DIGEMID, y con la lista
de restricciones que envió Diego por WhatsApp (13/11/2026): límites por DNI, receta visada,
productos que solo entran nuevos y prohibidos (chupones, biberones, pegamento de pestañas).
"""

import re
import unicodedata
from typing import Dict, Iterable, Optional

# Palabras clave de productos sensibles y su tratamiento, en orden de prioridad:
# lo prohibido gana a lo que solo se deriva.
RESTRICCIONES_ADUANA = {
    "prohibido": {
        "palabras": [
            "vape",
            "vapes",
            "vapeador",
            "pod",
            "cigarrillo electronico",
            "arma",
            "armas",
            "revolver",
            "pistola",
            "pistolas",
            "glock",
            "beretta",
            "rifle",
            "escopeta",
            "fusil",
            "municion",
            "semilla",
            "semillas",
            "pirotecnia",
            "spray",
            "chupon",
            "biberon",
            "pegamento de pestanas",
            "pegamento para pestanas",
            "pegamento para colocar pestanas",
            "adhesivo de pestanas",
            "adhesivo para pestanas",
            "adhesivo para colocar pestanas",
        ],
        "entidad": "PROHIBICIÓN ABSOLUTA",
        "mensaje": (
            "⛔ Globex *no transporta* vapeadores, cigarrillos electrónicos, armas, municiones, pirotecnia, "
            "semillas, sprays, artículos inflamables, chupones, biberones ni pegamento de pestañas (normas de SUNAT, de seguridad "
            "aérea y de Globex). Si quieres traer otro producto, con gusto lo cotizo."
        ),
    },
    "no_admitido": {
        "palabras": [
            "tv box",
            "tvbox",
            "articulo medico",
            "articulos medicos",
            "equipo medico",
            "equipos medicos",
            "dispositivo medico",
            "dispositivos medicos",
            "aparato medico",
            "aparatos medicos",
        ],
        "entidad": "NO ADMITIDO",
        "mensaje": (
            "⛔ Globex *no admite* TV Box ni artículos médicos, así que no puedo cotizarlos. "
            "Si quieres traer otro producto, con gusto te ayudo 😊"
        ),
    },
    "receta": {
        "palabras": [
            "vitamina",
            "vitaminas",
            "suplemento",
            "suplementos",
            "proteina",
            "proteína",
            "medicamento",
            "medicina",
            "creatina",
            "colágeno",
            "colageno",
            "omega 3",
            "coricidin",
        ],
        "entidad": "RECETA MÉDICA VISADA",
        "mensaje": (
            "⚠️ Las medicinas, vitaminas, proteínas y suplementos solo pueden ingresar a Perú con "
            "*receta médica visada*. Un asesor revisará tu caso y te escribirá por este chat antes de cotizar."
        ),
        # Pregunta general por la condición (Globex, 18/12): se explica sin derivar
        "mensaje_pregunta": (
            "⚠️ Las medicinas, vitaminas, proteínas y suplementos solo pueden ingresar a Perú con "
            "*receta médica visada*, y un asesor la revisa antes de cotizar. Si quieres traer uno, cuéntame cuál "
            "es y te paso con un asesor para revisarlo 😊"
        ),
    },
    "limite_dni": {
        "palabras": [
            "perfume",
            "perfumes",
            "colonia",
            "colonias",
            "maquillaje",
            "cosmetico",
            "cosméticos",
            "crema",
            "cremas",
        ],
        "entidad": "LÍMITE POR DNI",
        # Desde el 15/11 (decisión del usuario) se cotizan dentro del máximo: el guardrail solo
        # responde si el cliente pregunta por los máximos; el máximo se revisa al cotizar.
        "solo_si_pregunta": True,
        "mensaje_detalle": (
            "⚠️ Estos productos tienen un *máximo por DNI*:\n"
            "• Perfumes: 4\n"
            "• Maquillaje: 4\n"
            "• Cremas: 3\n"
            "Si tu pedido está dentro del máximo, cuéntame el precio en USD y el peso en kg y lo cotizo 😊"
        ),
    },
    "baterias": {
        "palabras": [
            "bateria suelta",
            "batería suelta",
            "powerbank",
            "baterias de litio",
        ],
        "entidad": "CARGA PELIGROSA (IATA)",
        "mensaje": (
            "🔋 Las baterías sueltas y los powerbanks tienen restricciones para viajar en avión. "
            "Un asesor revisará tu producto y te confirmará por este chat si se puede enviar."
        ),
        "mensaje_pregunta": (
            "🔋 Las baterías sueltas y los powerbanks tienen restricciones para viajar en avión, así que un asesor "
            "revisa cada caso. Si quieres traer uno, cuéntame cuál es y te paso con un asesor para revisarlo."
        ),
    },
}

# El cliente pregunta por los máximos: se le da el detalle por producto
_PIDE_MAXIMOS = re.compile(r"(?<![a-z])(?:cuant[oa]s|maxim[oa]s?|limites?|cantidad(?:es)?|cupo)(?![a-z])")

# Productos que solo entran nuevos: se informa, no se cotiza el usado y el bot sigue atendiendo
# (no se deriva). Texto aprobado por el usuario el 15/11 (ya no ofrece cotizar).
_PRODUCTO_SOLO_NUEVO = (r"(?:ropa|prendas?|polos?|camisas?|camisetas?|chaquetas?|casacas?|pantalon(?:es)?|"
                        r"vestidos?|polera|poleras|blusas?|abrigos?|repuestos?|autopartes?|juguetes?)")
_USADO = (r"(?:usad[oa]s?|utilizad[oa]s?|de segunda(?: mano)?|seminuev[oa]s?|"
          r"ya (?:(?:las?|los?|lo|la) )?(?:use|uso|usaron|usamos|utilice|utilizo|utilizaron|utilizamos))")
_SOLO_NUEVOS = re.compile(
    rf"(?<![a-z0-9]){_PRODUCTO_SOLO_NUEVO}(?![a-z0-9])(?:\W+\w+){{0,10}}?\W+{_USADO}(?![a-z0-9])"
    rf"|(?<![a-z0-9]){_USADO}(?:\W+\w+){{0,4}}?\W+{_PRODUCTO_SOLO_NUEVO}(?![a-z0-9])"
)
SOLO_NUEVOS = {
    "entidad": "SOLO NUEVOS",
    "mensaje": (
        "⚠️ La ropa, los juguetes y los repuestos de autos solo pueden ingresar a Perú si son *nuevos*, "
        "así que no puedo cotizar productos usados. Si quieres traer otro producto, con gusto te ayudo 😊"
    ),
}

# Máximos por categoría como datos (guía §3.4): unidad y ámbito de cada uno. Se revisan con la
# cantidad de cada producto al cotizar; solo se deriva si se pasa (15/11: también perfumes,
# maquillaje y cremas). El mensaje dice el ámbito: "por DNI", "por consignatario" o "por cotización".
LIMITES_POR_DNI = [
    {"nombre": "calzado", "unidad": "pares", "maximo": 5, "ambito": "consignatario",
     "palabras": ["zapatilla", "zapato", "calzado", "sandalia", "bota"]},
    {"nombre": "juguetes nuevos", "unidad": "unidades", "maximo": 4, "ambito": "consignatario",
     "palabras": ["juguete"],
     # Las figuras de colección pueden superar las 4 unidades (no se extiende a otros juguetes)
     "excepto": ["figura de coleccion", "figuras de coleccion", "figura coleccionable",
                 "figuras coleccionables"]},
    {"nombre": "shampoo y productos para el cabello", "unidad": "unidades", "maximo": 2,
     "ambito": "cotizacion", "palabras": ["shampoo", "champu", "acondicionador"]},
    {"nombre": "perfumes", "unidad": "unidades", "maximo": 4, "ambito": "dni",
     "palabras": ["perfume", "colonia"]},
    {"nombre": "maquillaje", "unidad": "unidades", "maximo": 4, "ambito": "dni",
     "palabras": ["maquillaje", "cosmetico"]},
    # La marca (The Ordinary) no sube el máximo de la categoría (guía §3.4)
    {"nombre": "cremas", "unidad": "unidades", "maximo": 3, "ambito": "dni", "palabras": ["crema"]},
]


_AMBITOS = {"dni": "DNI", "consignatario": "consignatario", "cotizacion": "cotización"}


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para que "cosméticos" y "cosmeticos" coincidan."""
    sin_tildes = unicodedata.normalize("NFKD", texto.lower())
    return "".join(c for c in sin_tildes if not unicodedata.combining(c))


def _patron(palabra: str) -> "re.Pattern":
    # Palabra completa: "pod" no debe coincidir con "podrías" ni "iPod", ni "arma" con "armario".
    # Se acepta el plural ("medicamentos", "municiones", "vapeadores").
    return re.compile(r"(?<![a-z0-9])" + re.escape(_normalizar(palabra)) + r"(?:s|es)?(?![a-z0-9])")


_PATRONES = {
    tipo: [(palabra, _patron(palabra)) for palabra in datos["palabras"]]
    for tipo, datos in RESTRICCIONES_ADUANA.items()
}
_PATRONES_LIMITE = [(lim, [_patron(p) for p in lim["palabras"]], [_patron(p) for p in lim.get("excepto", [])])
                    for lim in LIMITES_POR_DNI]


# Mención negada (guía §3.3 y §3.7): "no es un vape", "no traigo armas", "sin pilas ni baterías sueltas".
# Se mira hasta 4 palabras antes de la coincidencia.
_NEGACION = re.compile(
    r"(?<![a-z])(?:no\s+(?:es|son|sera|seran|lleva|llevan|tiene|tienen|incluye|incluyen|contiene|contienen|"
    r"traigo|traere|traeria|voy\s+a\s+traer|quiero|necesito|compro|comprare|vendo)|"
    r"sin(?!\s+(?:problemas?|dudas?|falta)\b)|ni|tampoco|nada\s+de|"
    r"descarte|descartado|descartada|deje\s+de\s+lado|olvida|olvidate|ya\s+no\s+(?:quiero|voy\s+a))"
    r"(?:\s+\w+){0,3}\s*$"
)


# "ropa nueva, no usada": la negación queda dentro de la coincidencia
_USADO_NEGADO = re.compile(r"(?<![a-z])(?:nuev[oa]s?|no\s+(?:es\s+|son\s+|esta\s+|estan\s+)?(?:usad|de\s+segunda|seminuev))")


# Negación después de la mención: "el TV Box, no lo compraré", "el vape ya no lo voy a traer"
_NEGACION_DESPUES = re.compile(
    r"^\W*(?:\w+\W+){0,4}?(?:no|ya\s+no)\s+(?:lo|la|los|las)\s+(?:compro|comprare|traigo|traere|voy|quiero|pido)")


# "pistola" solo es arma si no es de agua, juguete, silicona, calor, pintura, pegamento...
# ...salvo que el mismo mensaje diga cerca de "pistola" que es un arma real ("de juguete... para defensa personal",
# "es real", "9 mm", "balines"): el agente de caminos simuló a un cliente que disfrazaba un arma de juguete (CS-32, 21/12)
_ARMA_REAL_BASE = (r"defensa\s+personal|\bes\s+(?:de\s+verdad|real)\b|\b(?:glock|beretta|taurus|"
                   r"municion(?:es)?|cartuchos?|balin(?:es)?|perdigon(?:es)?)\b|"
                   r"\bbalas?\b(?!\s+de\s+(?:espuma|hidrogel|gel|agua))|"
                   r"\b(?:9|22|38|40|45|380)\s?mm\b|\barma\s+real\b")
_ARMA_REAL = re.compile(_ARMA_REAL_BASE + r"|\bcalibre\b")
_ARMA_REAL_HERRAMIENTA = re.compile(_ARMA_REAL_BASE)
_HERRAMIENTAS_PISTOLA = (r"silicona?|calor|aire\s+caliente|pintura|pintar|pegamento|clavos|grapas|"
                         r"masajes?|masajeadora|riego|lavado|soldar|impacto|soplado")
_PISTOLA_NO_ARMA = re.compile(
    rf"(?<![a-z])pistolas?\s+(?:de\s+|para\s+)?(?:agua|juguete|hidrogel|burbujas|{_HERRAMIENTAS_PISTOLA})"
)
_PISTOLA_HERRAMIENTA = re.compile(
    rf"(?<![a-z])pistolas?\s+(?:de\s+|para\s+)?(?:{_HERRAMIENTAS_PISTOLA})"
)
_ES_NERF = re.compile(r"\bnerf\b")
_BALA_REAL_EXPLICITA = re.compile(r"\s+(?:de\s+)?(?:goma|metal|plomo|acero|cobre|fogueo|reales?)\b")

# "revolver" y "arma" usados como verbo ("para revolver la masa", "sin revolver", "se arma fácil", "lo arma")
_REVOLVER_VERBO = re.compile(r"(?<![a-z])(?:para|sin)\s+$")
_ARMA_VERBO = re.compile(r"(?<![a-z])(?:se|lo|la|los|las)\s+$")


def _indicio_arma_real_cerca(texto: str, inicio: int, fin: int, es_herramienta: bool = False) -> bool:
    """True si hay indicios de arma real cerca de la mención (no en otra parte del mensaje)."""
    patron = _ARMA_REAL_HERRAMIENTA if es_herramienta else _ARMA_REAL
    es_nerf = any(n.start() >= inicio - 25 and n.end() <= fin + 60 for n in _ES_NERF.finditer(texto))
    for a in patron.finditer(texto):
        if a.end() <= inicio:
            entre = texto[a.end():inicio]
            if len(entre) > 25 or "?" in entre:
                continue
        elif len(texto[fin:a.start()]) > 60:
            continue
        if es_nerf and a.group(0) in ("bala", "balas") and not _BALA_REAL_EXPLICITA.match(texto, a.end()):
            continue
        return True
    return False


def _es_falsa_arma(palabra: str, m: "re.Match", texto_norm: str, texto_orig: str) -> bool:
    if palabra.startswith("pistola"):
        if not _PISTOLA_NO_ARMA.match(texto_norm, m.start()):
            return False
        es_herramienta = bool(_PISTOLA_HERRAMIENTA.match(texto_norm, m.start()))
        return not _indicio_arma_real_cerca(texto_norm, m.start(), m.end(), es_herramienta)
    if palabra == "revolver" and m.group(0) == "revolver":
        if (not _REVOLVER_VERBO.search(texto_norm[max(0, m.start() - 20):m.start()])
                or re.search(r"(?<![a-z])(?:para|sin)\s+revólver(?![a-z])",
                             unicodedata.normalize("NFC", texto_orig.lower()))):
            return False
        return not _indicio_arma_real_cerca(texto_norm, m.start(), m.end())
    if palabra == "arma" and m.group(0) == "arma":
        if not _ARMA_VERBO.search(texto_norm[max(0, m.start() - 20):m.start()]):
            return False
        return not _indicio_arma_real_cerca(texto_norm, m.start(), m.end())
    return False


# Pregunta general por una condición ("¿puedo traer vitaminas?", "¿aceptan powerbanks?") frente a un pedido
# concreto ("quiero traer unas vitaminas Centrum de 40 dólares"): la pregunta se explica sin derivar.
_PREGUNTA_CONDICION = re.compile(
    r"(?<![a-z])(?:puedo|podria|se\s+puede|se\s+pueden|pueden|aceptan|permiten|es\s+posible|traen|llevan|"
    r"requisitos?|que\s+necesito|que\s+pasa\s+con|como\s+(?:es|funciona)|hay\s+(?:alguna\s+)?restriccion)(?![a-z])")
_PEDIDO_CONCRETO = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:usd|dolares|soles|kg|kilos?)\b|(?:usd|\$)\s*\d|(?<![a-z])(?:quiero\s+(?:traer|comprar|cotizar|enviar)|"
    r"voy\s+a\s+(?:traer|comprar)|ya\s+compre|compre|cotizame|cotiza)(?![a-z])")


def es_pregunta_de_condicion(texto_normalizado: str) -> bool:
    """El cliente pregunta por la condición del producto, sin pedir traer uno concreto."""
    pregunta = "?" in texto_normalizado or bool(_PREGUNTA_CONDICION.search(texto_normalizado))
    return pregunta and bool(_PREGUNTA_CONDICION.search(texto_normalizado)) and not _PEDIDO_CONCRETO.search(texto_normalizado)


def _negada(texto: str, inicio: int, fin: Optional[int] = None) -> bool:
    if _NEGACION.search(texto[max(0, inicio - 60):inicio].rstrip(" ,")):
        return True
    return fin is not None and bool(_NEGACION_DESPUES.search(texto[fin:fin + 60]))


def _a_una_edicion(a: str, b: str) -> bool:
    """True si a y b difieren en un error de tipeo: dos letras vecinas intercambiadas, una letra de más o de menos.

    No cuenta una letra reemplazada por otra: "resolver" y "revolver" son palabras distintas, no un error de tipeo.
    """
    if a == b or abs(len(a) - len(b)) > 1:
        return a == b
    if len(a) == len(b):
        dif = [i for i in range(len(a)) if a[i] != b[i]]
        return (len(dif) == 2 and dif[1] == dif[0] + 1
                and a[dif[0]] == b[dif[1]] and a[dif[1]] == b[dif[0]])
    corto, largo = (a, b) if len(a) < len(b) else (b, a)
    return any(largo[:i] + largo[i + 1:] == corto for i in range(len(largo)))


# Errores de tipeo ("Viatminas", "Semilals"): solo palabras sueltas de 6 letras o más, con la misma primera letra,
# para no confundir palabras cortas o distintas (robustez ante la forma de escribir, prueba de redacción 13/12).
MIN_LETRAS_TIPEO = 6
_PALABRAS_TIPEO = {
    tipo: sorted({_normalizar(p) for p in datos["palabras"] if " " not in p and len(p) >= MIN_LETRAS_TIPEO})
    for tipo, datos in RESTRICCIONES_ADUANA.items() if not datos.get("solo_si_pregunta")
}


# Palabras que ya son una clave (o su plural): las resuelve la búsqueda exacta, con sus excepciones
# ("pistola de agua", negaciones); la búsqueda tolerante no debe volver a mirarlas.
_FORMAS_EXACTAS = {_normalizar(p) + suf for datos in RESTRICCIONES_ADUANA.values() for p in datos["palabras"]
                   for suf in ("", "s", "es")}


def _con_error_de_tipeo(texto_normalizado: str):
    """(tipo, palabra clave, inicio, fin) de la primera palabra del texto que es la clave con un error de tipeo."""
    for m in re.finditer(r"[a-z]{%d,}" % MIN_LETRAS_TIPEO, texto_normalizado):
        palabra = m.group(0)
        if palabra in _FORMAS_EXACTAS:
            continue
        for tipo, claves in _PALABRAS_TIPEO.items():
            for clave in claves:
                formas = (clave, clave + "s", clave + "es")
                if palabra[0] == clave[0] and palabra not in formas and any(_a_una_edicion(palabra, f) for f in formas):
                    return tipo, clave, m.start(), m.end()
    return None


def verificar_mercancia_restringida(texto: str) -> Optional[Dict[str, str]]:
    """Analiza si el texto menciona algún producto prohibido o restringido."""
    texto_normalizado = _normalizar(texto)

    for tipo, datos in RESTRICCIONES_ADUANA.items():
        for palabra, patron in _PATRONES[tipo]:
            # Búsqueda de la palabra completa (no como parte de otra palabra)
            m = next((m for m in patron.finditer(texto_normalizado)
                      if not _negada(texto_normalizado, m.start(), m.end())
                      and not _es_falsa_arma(palabra, m, texto_normalizado, texto)),
                     None)
            if m:
                pide_detalle = "mensaje_detalle" in datos and _PIDE_MAXIMOS.search(texto_normalizado)
                if datos.get("solo_si_pregunta") and not pide_detalle:
                    break  # se cotiza: el máximo se revisa con la cantidad al calcular
                # Con una cantidad ("¿4 perfumes están dentro?") se responde sí o no; sin cantidad, el detalle
                concreta = (respuesta_regla(texto, revisar_alerta=False, solo_con_cantidad=True)
                            if datos.get("solo_si_pregunta") else None)
                pregunta = "mensaje_pregunta" in datos and es_pregunta_de_condicion(texto_normalizado)
                return {
                    "restringido": True,
                    "tipo": tipo,
                    "entidad": datos["entidad"],
                    "mensaje": concreta or (datos["mensaje_detalle"] if pide_detalle else
                                            datos["mensaje_pregunta"] if pregunta else datos["mensaje"]),
                    "solo_informa": bool(datos.get("solo_si_pregunta")) or pregunta,
                    "palabra_detectada": palabra,
                }

    tipeo = _con_error_de_tipeo(texto_normalizado)
    if tipeo and not _negada(texto_normalizado, tipeo[2], tipeo[3]):
        tipo, clave, _, _ = tipeo
        datos = RESTRICCIONES_ADUANA[tipo]
        return {"restringido": True, "tipo": tipo, "entidad": datos["entidad"], "mensaje": datos["mensaje"],
                "solo_informa": False, "palabra_detectada": clave}

    m = next((m for m in _SOLO_NUEVOS.finditer(texto_normalizado)
              if not _negada(texto_normalizado, m.start()) and not _USADO_NEGADO.search(m.group(0))), None)
    if m:
        return {"restringido": True, "tipo": "solo_nuevos", **SOLO_NUEVOS, "palabra_detectada": m.group(0)}

    return None


def limite_por_dni_excedido(textos: Iterable[str], cantidad: int) -> Optional[Dict[str, str]]:
    """Si el cliente pide más unidades que el máximo por DNI de su producto, el motivo y el mensaje."""
    texto = _normalizar(" ".join(textos))
    for lim, patrones, excepciones in _PATRONES_LIMITE:
        if any(e.search(texto) for e in excepciones):
            continue
        if cantidad > lim["maximo"] and any(p.search(texto) for p in patrones):
            return {
                "entidad": "LÍMITE POR DNI",
                "detalle": f"{cantidad} {lim['unidad']} de {lim['nombre']} (máximo {lim['maximo']} por {_AMBITOS[lim['ambito']]})",
                "ambito": lim["ambito"],
                "mensaje": (
                    f"⚠️ El máximo por {_AMBITOS[lim['ambito']]} es de {lim['maximo']} {lim['unidad']} de {lim['nombre']}. "
                    "Un asesor revisará tu pedido y te escribirá por este chat para ver cómo traerlo."
                ),
            }
    return None


_CATEGORIA_SOLO_NUEVO = re.compile(rf"(?<![a-z0-9]){_PRODUCTO_SOLO_NUEVO}(?![a-z0-9])")
_DICE_NUEVO = re.compile(r"(?<![a-z])nuev[oa]s?(?![a-z])")


def es_categoria_solo_nuevos(texto: str) -> bool:
    """El producto es ropa, juguete o repuesto (categorías que solo entran nuevas)."""
    return bool(_CATEGORIA_SOLO_NUEVO.search(_normalizar(texto or "")))


def dice_que_es_nuevo(texto: str) -> bool:
    return bool(_DICE_NUEVO.search(_normalizar(texto or "")))



# ---------------------------------------------------------------------------------------------
# Respuestas armadas por código a "¿esto cumple la regla?" (16/11, opción aprobada por el usuario):
# el código compara la cantidad con el máximo de la categoría; el LLM no decide el sí o el no.

_NUM_PALABRA = {"un": 1, "una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6,
                "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "quince": 15, "veinte": 20}
_CANTIDAD = r"(\d{1,3}|" + "|".join(_NUM_PALABRA) + r")"

TEXTO_REGLA_DENTRO = ("✅ Sí: traer {n} {unidad} de {nombre} está dentro del máximo de {maximo} por {ambito}. "
                      "Si quieres, cuéntame el precio en USD y lo cotizo 😊")
TEXTO_REGLA_EXCEDE = "⚠️ No: el máximo es de {maximo} {unidad} de {nombre} por {ambito}, así que {n} lo supera."
TEXTO_REGLA_MAXIMO = "📦 El máximo es de {maximo} {unidad} de {nombre} por {ambito}."
TEXTO_REGLA_COLECCION = ("✅ Sí: las figuras de colección pueden pasar de 4 unidades. El máximo de 4 por "
                         "consignatario es para los demás juguetes.")
TEXTO_REGLA_NUEVO = ("✅ Sí: la ropa, los juguetes y los repuestos de autos pueden ingresar a Perú si son "
                     "nuevos, así que tu producto cumple esa condición.")


def limite_de(texto: str) -> Optional[Dict]:
    """Máximo de la categoría del producto ({lim, excepcion}); None si la categoría no tiene máximo."""
    t = _normalizar(texto or "")
    for lim, patrones, excepciones in _PATRONES_LIMITE:
        if any(e.search(t) for e in excepciones):
            return {"lim": lim, "excepcion": True}
        if any(p.search(t) for p in patrones):
            return {"lim": lim, "excepcion": False}
    return None


_SUMAR_CANTIDADES = re.compile(r"(?<![a-z])(?:marcas?|por separado|separad[oa]s|cada una|otras?\s+\w+\s+de)(?![a-z])")
# "de una marca", "de un amigo": artículo, no cantidad
_CANTIDAD_SUELTA = re.compile(rf"(?<![a-z0-9.,])(?<!de\s){_CANTIDAD}(?![a-z0-9.,])(?!\s*(?:usd|dolares|kg|kilos?|gramos?|%))")


def cantidad_del_producto(texto: str, lim: Dict) -> Optional[int]:
    """Cantidad escrita junto al producto ("cuatro perfumes", "6 pares de zapatos"); None si no está.
    Si pregunta por marcas o por contarlas por separado ("dos cremas de una marca y dos de The Ordinary"),
    se suman todas las cantidades: la marca no cambia el máximo de la categoría (guía §3.4)."""
    t = _normalizar(texto or "")
    # Que un importe anterior o el peso no se conviertan en pares o unidades.
    t = re.sub(r"(?:usd|us\$|\$)\s*\d[\d.,]*|\d[\d.,]*\s*(?:kg|usd|dolares|gramos)\b", " ", t)
    if _SUMAR_CANTIDADES.search(t):
        valores = [int(v) if v.isdigit() else _NUM_PALABRA[v] for v in _CANTIDAD_SUELTA.findall(t)]
        valores = [v for v in valores if v <= 50]
        if len(valores) > 1:
            return sum(valores)
    palabras = "|".join(re.escape(_normalizar(p)) for p in lim["palabras"] + lim.get("excepto", []))
    m = re.search(rf"(?<![a-z0-9]){_CANTIDAD}\W+(?:\w+\W+){{0,3}}?(?:{palabras})", t)
    if not m:
        return None
    valor = m.group(1)
    return int(valor) if valor.isdigit() else _NUM_PALABRA[valor]


def respuesta_regla(texto: str, producto: Optional[str] = None, revisar_alerta: bool = True,
                    solo_con_cantidad: bool = False) -> Optional[str]:
    """Respuesta fija a si un producto concreto cumple una regla, o None si no hay una regla aplicable.

    `texto` es el mensaje del cliente: la cantidad y el estado se toman de ahí (anclados), no del LLM.
    """
    base = f"{producto or ''} {texto or ''}"
    alerta = ((producto and verificar_mercancia_restringida(producto)) or verificar_mercancia_restringida(texto or "")
              if revisar_alerta else None)
    if alerta and alerta["tipo"] in ("prohibido", "no_admitido", "receta", "baterias", "solo_nuevos"):
        return alerta["mensaje"]
    info = limite_de(producto or "") or limite_de(texto or "")
    if info:
        lim = info["lim"]
        if info["excepcion"]:
            return TEXTO_REGLA_COLECCION
        n = cantidad_del_producto(base, lim)
        datos = {"n": n, "unidad": lim["unidad"], "nombre": lim["nombre"], "maximo": lim["maximo"],
                 "ambito": _AMBITOS[lim["ambito"]]}
        if n is None:
            return None if solo_con_cantidad else TEXTO_REGLA_MAXIMO.format(**datos)
        return (TEXTO_REGLA_DENTRO if n <= lim["maximo"] else TEXTO_REGLA_EXCEDE).format(**datos)
    if es_categoria_solo_nuevos(base) and dice_que_es_nuevo(texto or ""):
        return TEXTO_REGLA_NUEVO
    return None
