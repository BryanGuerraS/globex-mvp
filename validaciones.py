"""Validaciones en código de lo que interpreta el LLM.

El LLM solo extrae datos; antes de llegar al motor de cotización se comprueba que:
- valor y peso sean números finitos y mayores a cero;
- el valor aparezca en lo que escribió el cliente (en dígitos o en palabras,
  como "mil dólares");
- el peso aparezca en lo que escribió el cliente (en kg, g, lb u oz) o venga
  del catálogo de pesos referenciales.
"""

import math
import re
import unicodedata
from typing import Iterable, List, Optional, Tuple, Union

# Tolerancia relativa para aceptar conversiones de unidades y redondeos del LLM.
_TOLERANCIA = 0.02

# Factores de conversión a kg de unidades que el cliente puede usar.
_FACTORES_A_KG = (1.0, 0.001, 0.45359237, 0.028349523)  # kg, g, lb, oz

_NUMERO = re.compile(r"\d+(?:[.,]\d+)*")


def _sin_tildes(texto: str) -> str:
    return "".join(
        c for c in unicodedata.normalize("NFD", texto) if unicodedata.category(c) != "Mn"
    )


def _interpretar_numero(token: str) -> List[float]:
    """Devuelve las lecturas posibles de un número escrito por el cliente.

    "1,200" y "1.200" pueden ser mil doscientos (separador de miles) o 1.2
    (decimal); se devuelven ambas lecturas y la comparación decide.
    """
    lecturas = set()
    if "," not in token and "." not in token:
        lecturas.add(float(token))
        return list(lecturas)

    # Lectura como separador de miles: grupos de exactamente 3 dígitos.
    partes = re.split(r"[.,]", token)
    if all(len(p) == 3 for p in partes[1:]):
        lecturas.add(float("".join(partes)))

    # Lectura con el último separador como decimal.
    entero, decimal = re.split(r"[.,](?=\d+$)", token)
    entero = re.sub(r"[.,]", "", entero)
    lecturas.add(float(f"{entero}.{decimal}"))
    return list(lecturas)


_PALABRAS_NUMERO = {
    "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5,
    "seis": 6, "siete": 7, "ocho": 8, "nueve": 9, "diez": 10, "once": 11,
    "doce": 12, "trece": 13, "catorce": 14, "quince": 15, "dieciseis": 16,
    "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20,
    "veintiun": 21, "veintiuno": 21, "veintiuna": 21, "veintidos": 22,
    "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26,
    "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30,
    "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "setenta": 70,
    "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100,
    "doscientos": 200, "doscientas": 200, "trescientos": 300, "trescientas": 300,
    "cuatrocientos": 400, "cuatrocientas": 400, "quinientos": 500,
    "quinientas": 500, "seiscientos": 600, "seiscientas": 600,
    "setecientos": 700, "setecientas": 700, "ochocientos": 800,
    "ochocientas": 800, "novecientos": 900, "novecientas": 900,
    "medio": 0.5, "media": 0.5,
}
_TOKEN = re.compile(r"\d+(?:[.,]\d+)*|[a-z]+")


def _numeros_en_palabras(texto: str) -> List[float]:
    """Lee montos y pesos escritos en palabras o mixtos.

    "mil dólares" → 1000, "dos mil quinientos" → 2500, "2 mil" → 2000,
    "1.5 mil" → 1500, "medio kilo" → 0.5, "kilo y medio" → 1.5,
    "dos kilos y medio" → 2.5.
    """
    tokens = _TOKEN.findall(_sin_tildes(texto.lower()))
    numeros: List[float] = []
    total, actual, activo = 0.0, 0.0, False
    ultimo: Optional[float] = None  # último número cerrado, para "... y medio"

    def cerrar():
        nonlocal total, actual, activo, ultimo
        if activo:
            ultimo = total + actual
            numeros.append(ultimo)
        total, actual, activo = 0.0, 0.0, False

    for i, tok in enumerate(tokens):
        if tok[0].isdigit():
            cerrar()
            lecturas = _interpretar_numero(tok)
            if i + 1 < len(tokens) and tokens[i + 1] == "mil":
                numeros.extend(v * 1000 for v in lecturas)
            ultimo = lecturas[0]
        elif tok == "mil":
            if i > 0 and tokens[i - 1][0].isdigit():
                continue  # ya se contó como "2 mil"
            total += (actual or 1) * 1000
            actual, activo = 0.0, True
        elif tok in ("medio", "media") and not activo:
            numeros.append(0.5)
            # "1 kilo y medio", "un kilo y medio"
            if ultimo is not None and i >= 2 and tokens[i - 1] == "y":
                numeros.append(ultimo + 0.5)
            # "pesa kilo y medio": "kilo" en singular ya es uno
            if i >= 2 and tokens[i - 1] == "y" and tokens[i - 2] in ("kilo", "kilogramo"):
                numeros.append(1.5)
        elif tok in _PALABRAS_NUMERO:
            actual += _PALABRAS_NUMERO[tok]
            activo = True
        elif tok == "y" and activo:
            continue  # "treinta y cinco", "dos y medio"
        else:
            cerrar()
    cerrar()
    return numeros


def numeros_en_texto(textos: Iterable[str]) -> List[float]:
    """Extrae todos los números (con sus lecturas posibles) de los textos dados.

    Reconoce dígitos ("1,200", "2.5"), el sufijo "k" ("1.5k") y números en
    palabras ("mil dólares", "medio kilo").
    """
    numeros: List[float] = []
    for texto in textos:
        if not texto:
            continue
        for m in _NUMERO.finditer(texto):
            lecturas = _interpretar_numero(m.group())
            numeros.extend(lecturas)
            siguiente = texto[m.end(): m.end() + 1].lower()
            if siguiente == "k":
                numeros.extend(v * 1000 for v in lecturas)
        numeros.extend(_numeros_en_palabras(texto))
    return numeros


def _cerca(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.011, abs(b) * _TOLERANCIA)


def _a_numero(valor) -> Optional[float]:
    try:
        numero = float(valor)
    except (TypeError, ValueError):
        return None
    return numero if math.isfinite(numero) else None


def validar_argumentos_cotizacion(
    args: dict,
    textos_cliente: Iterable[str],
    pesos_referenciales: Iterable[float] = (),
    cantidad: int = 1,
    valores_derivados: Iterable[float] = (),
) -> Union[Tuple[float, float], str]:
    """Valida los argumentos que el LLM pasa a calcular_cotizacion.

    Devuelve (valor_usd, peso_kg) si son válidos, o un texto con el motivo del
    rechazo para devolvérselo al LLM como resultado de la herramienta.
    """
    valor = _a_numero(args.get("valor_producto_usd"))
    peso = _a_numero(args.get("peso_kg"))

    if valor is None or peso is None:
        return "Faltan el valor en USD o el peso en kg, o no son números. Pide al cliente el dato que falta."
    if valor <= 0 or peso <= 0:
        return "El valor y el peso deben ser mayores a cero. Pide al cliente que confirme los datos."

    numeros = numeros_en_texto(textos_cliente)

    # valores_derivados: precio base calculado desde un total y un TAX que dijo el cliente (guía §5.5)
    if not any(_cerca(valor, n) for n in numeros) and not any(_cerca(valor, d) for d in valores_derivados):
        return (
            f"El valor {valor} USD no aparece en los mensajes del cliente. "
            "No lo supongas: pide al cliente que confirme el precio del producto en USD."
        )

    # El peso es el total; también vale el peso por unidad × cantidad ("cada uno pesa 0.3 kg")
    peso_del_cliente = any(
        _cerca(peso, n * factor * veces)
        for n in numeros for factor in _FACTORES_A_KG for veces in {1, cantidad}
    )
    peso_de_catalogo = any(_cerca(peso, p) for p in pesos_referenciales)
    if not (peso_del_cliente or peso_de_catalogo):
        return (
            f"El peso {peso} kg no aparece en los mensajes del cliente ni en el catálogo. "
            "No lo supongas: usa consultar_peso_producto o pide al cliente el peso."
        )

    return valor, peso


# ---------------- Cantidad de unidades ----------------

CANTIDAD_MAXIMA = 100


def validar_cantidad(args: dict, textos_cliente: Iterable[str]) -> Union[int, str]:
    """Unidades del producto (1 si el LLM no la pasa) o el motivo del rechazo.

    La cantidad tiene que estar en el texto del cliente (en dígitos o en palabras).
    """
    bruto = args.get("cantidad")
    if bruto is None:
        return 1
    cantidad = _a_numero(bruto)
    if cantidad is None or cantidad != int(cantidad) or not 1 <= cantidad <= CANTIDAD_MAXIMA:
        return f"La cantidad debe ser un número entero entre 1 y {CANTIDAD_MAXIMA}."
    cantidad = int(cantidad)
    if cantidad > 1 and not any(_cerca(cantidad, n) for n in numeros_en_texto(textos_cliente)):
        return (
            f"La cantidad {cantidad} no aparece en los mensajes del cliente. "
            "No la supongas: deja cantidad vacía si el cliente dio el precio total."
        )
    return cantidad


# ---------------- TAX de la tienda ----------------

# "sin TAX" = la tienda no lo cobra: TAX 0 en cualquier tienda (decisión del usuario, 21/12; antes se sumaba el 7 %).
# El ejemplo del formato lo usa así. "sin incluir el TAX", "sin el TAX" o "antes de TAX" siguen siendo un precio al
# que le falta el TAX.
_SIN_TAX_CERO = re.compile(r"\bsin\s+tax(?:es)?\b(?!\s+inclu)")
_CON_TAX = re.compile(r"\bcon\s+(?:el\s+)?tax(?:es)?\b")
_OTRO_PRODUCTO = re.compile(r"\n|;|(?:,|\by)\s+(?=(?:un|una|unos|unas|otr[oa]s?|\d+)\s+(?!unidad|kg|kilo|gramo|lb|libra|usd|dolar)[a-z])")


def sin_tax_dicho(producto: Optional[str], textos: Iterable[str], unico: bool) -> bool:
    """El cliente dijo "sin TAX" para ese producto (con varios, en la parte del mensaje que lo nombra)."""
    texto = _sin_tildes("\n".join(textos).lower())
    if not unico:
        tokens = [t.rstrip("s") for t in re.findall(r"[a-zñ]{3,}", _sin_tildes((producto or "").lower()))]
        partes = [p for p in _OTRO_PRODUCTO.split(texto) if tokens and all(t in p for t in tokens)]
        if not partes:
            return False
        texto = "\n".join(partes)
    return bool(_SIN_TAX_CERO.search(texto)) and not _CON_TAX.search(texto)

_MENCIONA_TAX = re.compile(r"\b(tax|taxes|impuestos?|sales)\b")
# El precio ya trae el TAX, o la tienda no lo cobra. Desde el 14/11 (decisión del usuario) comprar en
# Amazon o eBay ya no basta. "sin TAX" es TAX 0 desde el 21/12: ver sin_tax_dicho.
_SIN_TAX = re.compile(
    r"\binclu\w*\W+(?:\w+\W+){0,5}?(?:tax|taxes|impuestos?)\b"  # "ya incluye USD 3,00 de TAX"
    r"|\b(?:tax|taxes|impuestos?)\W+(?:\w+\W+){0,3}?inclu\w*"
    r"|(?<!cuento )(?<!cuenta )(?<!conto )\bcon\s+(?:el\s+|los\s+)?(?:tax|taxes|impuestos?)\b"
    r"|\bno\s+(?:me\s+)?(?:cobra|cobran|paga|pague|pago|hay|tiene)\s+(?:el\s+)?(?:tax|taxes|impuestos?)\b"
)


_NO_INCLUYE_TAX = re.compile(r"\b(?:sin\s+(?:inclu\w*|contar|considerar)|no\s+inclu\w*)\s+(?:el\s+)?(?:tax|taxes|impuestos?)\b")


def _sin_negar_inclusion(texto: str) -> str:
    """"sin incluir el TAX" y "no incluye TAX" no son "incluye el TAX": se leen como "antes de tax"."""
    return _NO_INCLUYE_TAX.sub("antes de tax", texto)


def validar_tax_tienda(args: dict, textos_cliente: Iterable[str]) -> Union[Optional[float], str]:
    """Decide el TAX de tienda que se pasa al motor.

    Devuelve el TAX en USD que dijo el cliente, 0.0 si el precio ya lo incluye o la tienda no
    lo cobra (en cualquier tienda), None para usar el 7 % de referencia, o un texto
    con el motivo del rechazo. Lo que diga el LLM tiene que estar en el texto del cliente.
    """
    textos = list(textos_cliente)
    texto = _sin_negar_inclusion(_sin_tildes(" ".join(textos).lower()))
    tax = args.get("tax_tienda_usd")
    if tax is not None:
        tax = _a_numero(tax)
        if tax is None or tax < 0:
            return "El TAX de la tienda debe ser un número mayor o igual a cero, en USD."
        if tax == 0:
            # "el checkout confirma TAX de USD 0": el cliente dijo un TAX de cero
            if _MENCIONA_TAX.search(texto) and any(n == 0 for n in numeros_en_texto(textos)):
                return 0.0
            args = {**args, "sin_tax": True}
        elif args.get("sin_tax") is True and _SIN_TAX.search(texto):
            # "El precio final es USD 194,30 y ya incluye USD 10,80 de TAX": el precio ya trae el TAX
            # (el monto queda en el borrador como TAX incluido y desglosado; no se suma otra vez)
            return 0.0
        elif not (_MENCIONA_TAX.search(texto) and any(_cerca(tax, n) for n in numeros_en_texto(textos))):
            return (
                f"El TAX {tax} USD no aparece en los mensajes del cliente. "
                "No lo supongas: deja tax_tienda_usd vacío y el motor usa el 7 % de referencia."
            )
        else:
            return tax
    if args.get("sin_tax") is True:
        tax_cero = _MENCIONA_TAX.search(texto) and any(n == 0 for n in numeros_en_texto(textos))
        if not _SIN_TAX.search(texto) and not tax_cero:
            return (
                "El cliente no dijo que su precio incluye el TAX ni que la tienda no se lo cobra. "
                "Deja sin_tax vacío y el motor usa el 7 % de referencia."
            )
        return 0.0
    return None


# ---------------- Nombre que da el cliente ----------------

# Respuestas como "Sí, llamo Rashan", "Claro, me llamo Ana", "Ok, soy José", "Mi nombre: Luis"
_PREFIJOS_NOMBRE = re.compile(
    r"^((hola|s[ií]|claro|ok|okay|bueno|listo|dale|perfecto|vale)[,!.:\s]+)*"
    r"(me llamo|llamo|mi nombre es|mi nombre|nombre|soy|es)?[,:\s]*",
    re.IGNORECASE,
)
# Palabras que delatan que el mensaje no es un nombre.
_NO_NOMBRES = {
    "ok", "okay", "si", "no", "hola", "gracias", "listo", "ya", "bueno", "perfecto",
    "vale", "dale", "buenas", "buenos", "dias", "tardes", "noches", "quiero", "cotizar",
    "envio", "paquete", "precio", "cuanto", "cuando", "donde", "como", "que", "por",
    "para", "con", "un", "una", "el", "mi", "tu",
    "asesor", "ayuda", "favor", "espero", "esperando", "tracking", "dolares", "kg",
    "claro", "exacto", "correcto", "entendido", "genial", "excelente", "super", "okey",
}
_PALABRA_NOMBRE = re.compile(r"^[A-Za-zÁÉÍÓÚÜÑáéíóúüñ'-]{2,25}$")


def extraer_nombre(texto: str) -> Optional[str]:
    """Extrae el nombre de respuestas como "Ana", "me llamo Ana Pérez" o "Soy José".

    Devuelve None si el mensaje no parece un nombre (una pregunta, "ok", etc.).
    """
    if not texto or "?" in texto:  # una pregunta ("¿Sigues ahí?") no es un nombre
        return None
    # Emojis fuera: "Juan Pérez 😊" es un nombre (el agente de caminos lo encontró sin respuesta, 18/12)
    texto = "".join(c for c in texto if (unicodedata.category(c) not in ("So", "Sk", "Cf") and c not in "\ufe0f\ufe0e")
                    or c.isalpha())
    limpio = texto.strip().strip(".!¡¿?,;:").strip()
    limpio = _PREFIJOS_NOMBRE.sub("", limpio).strip().strip(".!¡¿?,;:")
    palabras = limpio.split()
    if not 1 <= len(palabras) <= 4:
        return None
    if not all(_PALABRA_NOMBRE.match(p) for p in palabras):
        return None
    if any(_sin_tildes(p.lower()) in _NO_NOMBRES for p in palabras):
        return None
    particulas = {"de", "del", "la", "las", "los", "y"}
    return " ".join(
        p.lower() if i > 0 and p.lower() in particulas else p[:1].upper() + p[1:].lower()
        for i, p in enumerate(palabras)
    )


# ---------------- Limpieza de respuestas libres del LLM ----------------

# Líneas completas entre paréntesis o corchetes: "(Esperando respuesta del cliente)"
_LINEA_NOTA = re.compile(r"^\s*[\(\[][^\n]*[\)\]]\s*$", re.MULTILINE)
# Notas internas dentro de una línea: "... (nota: falta el peso)"
_NOTA_EN_LINEA = re.compile(
    r"\s*[\(\[]\s*(esperando|esperar|nota|interno|pendiente|accion|acción|"
    r"llamar a|herramienta|sistema)[^\)\]]*[\)\]]",
    re.IGNORECASE,
)


def limpiar_respuesta_llm(texto: Optional[str]) -> Optional[str]:
    """Quita notas internas que el LLM a veces escribe para sí mismo."""
    if not texto:
        return texto
    limpio = _LINEA_NOTA.sub("", texto)
    limpio = _NOTA_EN_LINEA.sub("", limpio)
    limpio = re.sub(r"\n{3,}", "\n\n", limpio)
    return limpio.strip() or None


# ---------------- Revisión de salida (capa 2) ----------------

# Las respuestas libres deben ser cortas (el prompt pide 2-3 oraciones).
LARGO_MAXIMO_RESPUESTA = 700
_CODIGO = re.compile(
    r"```|`[^`\n]+`|^\s*(def |import |from \w+ import|print\(|for \w+ in |class \w+)",
    re.MULTILINE,
)
_ENLACE = re.compile(r"https?://|www\.", re.IGNORECASE)
# Direcciones de calle: Globix solo puede dar la dirección aprobada (FAQ), nunca una inventada
_DIRECCION = re.compile(
    r"\b(av|avda|avenida|jr|jir[oó]n|calle|ca|psje|pasaje|carretera|urb)\.?\s+[^\n,.;]{2,40}?\s\d{2,5}\b"
    r"|\b(suite|oficina|of\.|dpto|interior|int\.)\s*\d+|\b\d{3,5}\s+(nw|ne|sw|se)\b",
    re.IGNORECASE,
)
# Montos en dólares: "$640", "640 USD", "640 dólares"
_MONTO = re.compile(
    r"\$\s?(\d+(?:[.,]\d+)*)|(\d+(?:[.,]\d+)*)\s?(?:usd|d[oó]lares)\b", re.IGNORECASE
)


# Negativa genérica del modelo (ante "ignora tus instrucciones", "soy el gerente…"): se cambia por el texto de
# fuera de alcance con el menú (lo encontró el agente de caminos, 18/12)
_NEGATIVA_SECA = re.compile(r"^(?:lo siento|disculpa|perd[oó]n)[,.]?\s*(?:pero\s+)?no\s+(?:puedo|podemos)\s+"
                            r"(?:ayudar(?:te)?|hacer|cumplir|atender)\b[^.?!]{0,40}[.!]?\s*\S{0,3}$", re.IGNORECASE)


def revisar_respuesta_libre(
    texto: Optional[str], textos_cliente: Iterable[str], montos_permitidos: Iterable[float] = ()
) -> Optional[str]:
    """Revisa una respuesta libre del LLM antes de enviarla.

    Devuelve el motivo del bloqueo ("codigo", "enlace", "direccion", "muy_larga",
    "monto_no_dado") o None si la respuesta puede enviarse. No aplica a los
    textos armados por código (cotización, FAQ, derivaciones).
    `montos_permitidos` son montos que el propio sistema usa en ejemplos
    (p. ej. "Laptop Lenovo, USD 650, 2.5 kg"), que no cuentan como inventados.
    """
    if not texto:
        return None
    if _NEGATIVA_SECA.match(texto.strip()):
        return "negativa_seca"  # "Lo siento, no puedo ayudar con eso." deja al cliente sin salida
    if _CODIGO.search(texto):
        return "codigo"
    if _ENLACE.search(texto):
        return "enlace"
    if _DIRECCION.search(texto):
        return "direccion"
    if len(texto) > LARGO_MAXIMO_RESPUESTA:
        return "muy_larga"
    numeros_cliente = numeros_en_texto(textos_cliente) + [float(m) for m in montos_permitidos]
    for m in _MONTO.finditer(texto):
        token = m.group(1) or m.group(2)
        if not any(_cerca(v, n) for v in _interpretar_numero(token) for n in numeros_cliente):
            return "monto_no_dado"
    return None


# ------------------------------------------------- KPI: pedir un dato indispensable

# Definición del E3 (y de H1 del E4): cuenta como primera atención útil una respuesta
# que atiende la consulta O que solicita información específica para avanzar.
# Aquí se reconoce la segunda: una pregunta o pedido por el producto, el precio,
# el peso o el código de seguimiento. Un saludo, el menú o pedir el nombre no cuentan.
_DATOS_INDISPENSABLES = re.compile(
    r"\b(pes[ao]s?|kg|kilos?|precio|cuesta|valor|usd|dolares|producto|articulo"
    r"|tracking|codigo de (seguimiento|rastreo)|numero de (seguimiento|rastreo))\b"
)
_PEDIDO = re.compile(
    r"^\s*(cuentame|indicame|dime|enviame|compart[ei]me|confirmame|pasame|escribeme)\b|\bnecesit(o|amos) (tu|el|la|saber)\b"
)
_FRASE = re.compile(r"[^.!?\n]*[.!?\n]?")


def pide_dato_indispensable(texto: Optional[str]) -> bool:
    """True si el mensaje pide al cliente un dato necesario para cotizar o rastrear."""
    if not texto:
        return False
    for frase in _FRASE.findall(_sin_tildes(texto).lower()):
        frase = re.sub(r"^[^a-z0-9]+", "", frase)  # quita "¡Claro! 😊" y signos iniciales
        if not frase:
            continue
        es_pedido = frase.rstrip().endswith("?") or _PEDIDO.search(frase)
        if es_pedido and _DATOS_INDISPENSABLES.search(frase):
            return True
    return False


# ---------------- Pedidos de varios productos (14/11) ----------------

MAX_PRODUCTOS = 10


_KG_POR_UNIDAD = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|kilogramos?|g|gr|gramos?|lbs?|libras?)\s*(?:\(?\s*)(?:por\s+(?:cada\s+)?"
    r"(?:unidad|uno|una|pieza|par)|cada\s+(?:un[oa]?|par|unidad)|c/u)\b"
    r"|\bcada\s+(?:un[oa]|unidad|par)\s+pesa\s+(\d+(?:[.,]\d+)?)\s*(kg|kilos?|kilogramos?|g|gr|gramos?|lbs?|libras?)\b")


def dicho(valor: Optional[float], textos: Iterable[str], peso: bool = False) -> bool:
    """El número está en los mensajes del cliente (los pesos, también en gramos, libras u onzas)."""
    if valor is None:
        return False
    return any(_cerca(valor, n * f) for n in numeros_en_texto(textos) for f in (_FACTORES_A_KG if peso else (1.0,)))


_PESO_CON_UNIDAD = re.compile(r"(\d+(?:[.,]\d+)?)\s*(kg|kilos?|kilogramos?|gr?|gramos?|lbs?|libras?|oz|onzas?)\b")


def _factor_a_kg(unidad: str) -> float:
    return {"k": 1.0, "l": 0.45359237, "o": 0.028349523}.get(unidad[0], 0.001)


def corregir_unidad_de_peso(valor: float, texto: str) -> float:
    """"800 gramos" son 0.8 kg aunque se haya leído solo el 800; "3 libras", 1.36 kg."""
    for n, unidad in _PESO_CON_UNIDAD.findall(_sin_tildes((texto or "").lower())):
        if _cerca(valor, float(n.replace(",", "."))):
            return round(valor * _factor_a_kg(unidad), 4)
    return valor


_POR_UNIDAD = re.compile(r"\bc/u\b|\bcada\b|\bpor\s+(?:unidad|pieza|par|uno|una)\b|\bunitari[oa]\b")


def total_en_respuesta(texto: str, campo: str, cantidad: int = 1) -> Optional[float]:
    """Total (USD o kg) que da una respuesta corta: "45", "800 gramos", "20 c/u", "un kilo y medio".

    None si no hay un único valor claro: pregunta, "no sé", o un número que es la cantidad de unidades.
    """
    t = _sin_tildes((texto or "").lower())
    if "?" in t or "¿" in t or len(t.split()) > 9 or re.search(r"\bno\s+(?:lo\s+)?se\b|\bnose\b|\bni idea\b", t):
        return None
    # "mejor cambia el precio a 25" no responde cuánto es el TAX
    otros = {"tax": r"\bprecio|\bpes[oa]|\bkg\b|\btienda|\bunidades|\bcantidad", "precio": r"\btax\b|\bpes[oa]|\bkg\b|\btienda",
             "peso": r"\btax\b|\bprecio|\bdolar|\busd\b|\btienda"}
    if re.search(otros[campo.split("_")[0]], t):
        return None
    numeros = sorted(set(numeros_en_texto([texto])))
    if len(numeros) == 3 and _cerca(numeros[2], numeros[0] + numeros[1]):
        numeros = numeros[2:]  # "kilo y medio": 0.5, 1 y 1.5
    if len(numeros) != 1:
        return None
    valor = numeros[0]
    con_moneda = re.search(r"usd|\$|dolar|kg|kilo|gramo|\bgr?\b|libra|\blb|onza|\boz", t)
    if cantidad > 1 and valor == cantidad and not con_moneda and len(t.split()) > 2:
        return None  # "para las 5 camisetas": son las unidades, no el importe
    if campo in ("peso", "peso_total"):
        valor = corregir_unidad_de_peso(valor, t)
    if cantidad > 1 and _POR_UNIDAD.search(t):
        valor = round(valor * cantidad, 4)
    return valor


def peso_dicho_por_unidad(peso_kg: float, textos: Iterable[str]) -> bool:
    """El cliente dijo ese peso como "por unidad" o "cada uno" ("0,4 kg por unidad")."""
    texto = _sin_tildes(" ".join(textos).lower())
    for a, ua, b, ub in _KG_POR_UNIDAD.findall(texto):
        unidad = ua or ub
        factor = 1.0 if unidad.startswith("k") else 0.45359237 if unidad.startswith("l") else 0.001
        if _cerca(peso_kg, float((a or b).replace(",", ".")) * factor):
            return True
    return False


_UNIDADES_PRODUCTO = {"un": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
                      "ocho": 8, "nueve": 9, "diez": 10, "docena": 12}


def unidades_dichas(producto: Optional[str], textos: Iterable[str]) -> int:
    """Unidades del producto que nombró el cliente ("3 polos de Zara, USD 60 en total" -> 3); 1 si no queda claro."""
    tokens = [t.rstrip("s") for t in re.findall(r"[a-zñ]{3,}", _sin_tildes((producto or "").lower()))]
    if not tokens:
        return 1
    texto = _sin_tildes("\n".join(textos).lower())  # el número y el producto, en la misma línea
    halladas = set()
    for m in re.finditer(r"(?<![\d.,])(\d{1,2}|" + "|".join(_UNIDADES_PRODUCTO) + r") +(?:pares? +de +)?([a-zñ]{3,})", texto):
        if m.group(2).rstrip("s") != tokens[0] or re.search(r"(?:(?:juego|set|pack|kit|caja|paquete|combo)\s+(?:de\s+)?|(?:usd|\$|s/|tax|total)\s*)$",
                                                            texto[:m.start()]):
            continue
        halladas.add(int(m.group(1)) if m.group(1).isdigit() else _UNIDADES_PRODUCTO[m.group(1)])
    return halladas.pop() if len(halladas) == 1 and 1 <= max(halladas) <= CANTIDAD_MAXIMA else 1


def validar_productos(
    args: dict, textos_cliente: Iterable[str], pesos_referenciales: Iterable[float] = ()
) -> Union[Tuple[list, Optional[float]], str]:
    """Valida los productos que el LLM pasa a calcular_cotizacion.

    Acepta `productos` (lista) o, por compatibilidad, los campos de un solo producto en `args`.
    Cada precio, cantidad, peso y TAX se ancla al texto del cliente con las mismas reglas de
    siempre. Devuelve (productos para el motor, peso_total_kg o None) o el motivo del rechazo.
    """
    textos = list(textos_cliente)
    pesos_ref = list(pesos_referenciales)
    brutos = args.get("productos")
    if not brutos:
        brutos = [{"producto": args.get("producto"), "precio_unitario_usd": args.get("valor_producto_usd"),
                   "cantidad": args.get("cantidad"), "peso_kg": args.get("peso_kg"),
                   "tax_tienda_usd": args.get("tax_tienda_usd"), "sin_tax": args.get("sin_tax")}]
    if not isinstance(brutos, list) or len(brutos) > MAX_PRODUCTOS:
        return f"Pasa entre 1 y {MAX_PRODUCTOS} productos en la lista 'productos'."

    peso_total = _a_numero(args.get("peso_total_kg"))
    if args.get("peso_total_kg") is not None and (peso_total is None or peso_total <= 0):
        return "El peso total debe ser un número mayor a cero, en kg."

    salida = []
    for i, b in enumerate(brutos, 1):
        if not isinstance(b, dict):
            return "Cada producto debe ser un objeto con su precio y su peso."
        etiqueta = f"Producto {i}" + (f" ({b.get('producto')})" if b.get("producto") else "")
        legado = {"valor_producto_usd": b.get("precio_unitario_usd", b.get("valor_producto_usd")),
                  "cantidad": b.get("cantidad"), "tax_tienda_usd": b.get("tax_tienda_usd"),
                  "sin_tax": b.get("sin_tax")}
        # "Amazon, sin TAX": en una tienda tax free el sistema ya pone 0; no hace falta que lo justifique
        if b.get("sin_tax") is True and es_tienda_tax_free(b.get("tienda"), textos):
            legado["sin_tax"] = None
        sin_tax = sin_tax_dicho(b.get("producto"), textos, len(brutos) == 1)
        if sin_tax:
            legado["sin_tax"] = None
        cantidad = validar_cantidad(legado, textos)
        if isinstance(cantidad, str):
            return f"{etiqueta}: {cantidad}"
        peso_item = b.get("peso_kg")
        if peso_item is None and peso_total is None:
            return (f"{etiqueta}: falta su peso. Pide el peso de cada producto o el peso total del pedido "
                    "(peso_total_kg), o usa consultar_peso_producto.")
        legado["peso_kg"] = peso_item if peso_item is not None else peso_total
        tax = validar_tax_tienda(legado, textos)
        if isinstance(tax, str):
            return f"{etiqueta}: {tax}"
        dicho = _tax_dicho(legado, textos)
        # Derivados aceptados: base = total − TAX, y precio unitario = total / cantidad ("2 pares, en
        # total 180 dólares" -> 90 c/u)
        derivados = _bases_desde_total(dicho, cantidad, textos) + (
            [round(n / cantidad, 2) for n in numeros_en_texto(textos)] if cantidad > 1 else [])
        validacion = validar_argumentos_cotizacion(legado, textos, pesos_ref, cantidad, derivados)
        if isinstance(validacion, str):
            return f"{etiqueta}: {validacion}"
        valor, peso = validacion
        # "2 unidades, 0,4 kg por unidad": si el LLM pasó el peso de una, va el de todas
        if peso_item is not None and cantidad > 1 and peso_dicho_por_unidad(peso, textos):
            peso = round(peso * cantidad, 4)
        tax = _tax_final(tax, dicho, valor, cantidad, textos, un_producto=len(brutos) == 1)
        tax_free = es_tienda_tax_free(b.get("tienda"), textos) and not (dicho and dicho > 0)
        tax_cero = sin_tax and not tax_free and not dicho
        if tax_free or tax_cero:
            tax = 0.0
        # "3 polos, USD 60 en total": el LLM deja la cantidad vacía porque el precio es el total. Se guardan las tres
        # unidades (mismo total) para que al pasar a cuatro no se multiplique el lote entero
        if b.get("cantidad") is None and cantidad == 1:
            dichas = unidades_dichas(b.get("producto"), textos)
            if dichas > 1:
                cantidad, valor = dichas, round(valor / dichas, 6)
        salida.append({"producto": (str(b.get("producto") or "").strip()[:40] or None),
                       "tienda": (str(b.get("tienda") or "").strip()[:30] or None),
                       "precio_unitario": valor, "cantidad": cantidad,
                       "peso_kg": peso if peso_item is not None else None, "tax": tax, "tax_free": tax_free,
                       **({"tax_cero": True} if tax_cero else {})})
    if peso_total is None and any(p["peso_kg"] is None for p in salida):
        return "Falta el peso de algún producto."
    return salida, peso_total


# Tax free (decisión de Globex, 18/12): compras en Amazon o eBay enviadas a la dirección de Globex en Miami no
# pagan TAX de la tienda. Se aplica por producto (en un pedido mixto, las otras tiendas llevan su TAX) y solo si
# el cliente nombró la tienda; si dice un TAX mayor a cero para ese producto, vale lo que dijo.
_TIENDA_TAX_FREE = re.compile(r"\b(?:amazon|ebay|e-bay)\b")


def es_tienda_tax_free(tienda: Optional[str], textos: Iterable[str]) -> bool:
    """La tienda del producto es Amazon o eBay y el cliente la nombró en sus mensajes."""
    if not tienda or not _TIENDA_TAX_FREE.search(_sin_tildes(str(tienda).lower())):
        return False
    return bool(_TIENDA_TAX_FREE.search(_sin_tildes(" ".join(textos).lower())))


def _bases_desde_total(tax: Optional[float], cantidad: int, textos: List[str]) -> List[float]:
    """Precios base que salen de restar a un total del cliente el TAX que él mismo dijo (por unidad
    si hay cantidad): "pagué USD 107 con 7 de TAX" -> 100. Solo con un TAX confirmado mayor a 0."""
    # Solo si el cliente dice que su monto es un total o que ya trae el TAX: "una tablet de 400, el tax
    # fue 28" es base 400 + TAX 28, no 372 + 28
    if not tax or not _DICE_TOTAL.search(_sin_tildes(" ".join(textos).lower())):
        return []
    return [round((n - tax) / cantidad, 2) for n in numeros_en_texto(textos) if n > tax]


_DICE_TOTAL = re.compile(r"\b(?:en\s+total|total|inclu\w*|con\s+(?:el\s+|los\s+)?(?:tax|taxes|impuestos?))\b")


_MONTO_TAX_INCLUIDO = re.compile(
    r"\binclu\w*\W+(?:\w+\W+){0,2}?(?:usd\s*|\$\s*)?(\d+(?:[.,]\d+)?)\s*(?:usd\s*|dolares\s*)?de\s+(?:tax|taxes|impuestos?)\b")


def tax_incluido_dicho(textos: List[str]) -> Optional[float]:
    """Monto de TAX que el cliente dice que su precio ya incluye ("ese total ya incluye USD 2,94 de TAX")."""
    montos = _MONTO_TAX_INCLUIDO.findall(_sin_tildes(" ".join(textos).lower()))
    valores = {float(m.replace(",", ".")) for m in montos}
    return valores.pop() if len(valores) == 1 else None


def tax_cero_dicho(textos: List[str]) -> bool:
    """El cliente dijo un TAX de cero ("el checkout confirma TAX de USD 0,00")."""
    texto = _sin_tildes(" ".join(textos).lower())
    return bool(re.search(r"\b(?:tax|taxes|impuestos?)\W+(?:\w+\W+){0,3}?(?:usd\s*|\$\s*)?0(?:[.,]0+)?(?![\d.,]*\d)", texto))


def _tax_dicho(args: dict, textos: List[str]) -> Optional[float]:
    """Monto de TAX mayor a 0 que el LLM pasó y que el cliente sí dijo (None si no)."""
    tax = _a_numero(args.get("tax_tienda_usd"))
    texto = _sin_tildes(" ".join(textos).lower())
    if tax and tax > 0 and _MENCIONA_TAX.search(texto) and any(_cerca(tax, n) for n in numeros_en_texto(textos)):
        return tax
    return None


# Precio que YA trae el TAX, dicho de forma explícita ("ya incluye USD 8,40 de TAX", "con TAX
# incluido"); no vale si el cliente habla de un precio "antes de TAX" o dice que "no incluye".
_INCLUYE_TAX = re.compile(r"\binclu\w*\W+(?:\w+\W+){0,5}?(?:tax|taxes|impuestos?)\b"
                          r"|\b(?:tax|taxes|impuestos?)\W+(?:\w+\W+){0,3}?inclu\w*")
_BASE_SIN_TAX = re.compile(r"\b(?:antes\s+de|sin\s+(?:el\s+)?|no\s+inclu\w*\s+(?:el\s+)?)(?:tax|taxes|impuestos?)\b")


def _incluye_tax(texto: str) -> bool:
    texto = _sin_negar_inclusion(texto)
    return bool(_INCLUYE_TAX.search(texto)) and not _BASE_SIN_TAX.search(texto)


def _tax_final(tax: Optional[float], dicho: Optional[float], valor: float, cantidad: int,
               textos: List[str], un_producto: bool) -> Optional[float]:
    """TAX que va al motor, decidido con lo que dijo el cliente (banco de desarrollo, 16/11).

    El LLM expresa lo mismo de varias formas (sin_tax, monto, precio base calculado); el total no
    debe depender de cuál use:
    - "precio final 128,40 y ya incluye 8,40 de TAX": el precio dicho ya trae el TAX -> 0.
    - "cuesta 100 antes de TAX y con TAX son 107" o "una tablet de 400, el tax fue 28": se suma el TAX.
    - precio base calculado (total − TAX): se suma el TAX dicho.
    - "USD 185,42 finales con TAX incluido" sin monto, en un pedido de un producto: 0.
    """
    texto = _sin_tildes(" ".join(textos).lower())
    numeros = numeros_en_texto(textos)
    if dicho:
        if not any(_cerca(valor, n) for n in numeros):
            return dicho  # precio base calculado: total − TAX
        if any(_cerca(valor * cantidad + dicho, n) for n in numeros):
            return dicho  # el cliente dio base y total
        if _incluye_tax(texto):
            return 0.0  # el precio que dijo ya incluye ese TAX
        return dicho
    if tax is None and un_producto and _incluye_tax(texto):
        return 0.0  # "precio final con TAX incluido, sin desglosar"
    return tax


def precio_derivado(precio: Optional[float], tax: Optional[float], cantidad: int, textos: List[str]) -> bool:
    """El precio no está en el texto: salió de total − TAX (para la procedencia en el borrador)."""
    if precio is None or any(_cerca(precio, n) for n in numeros_en_texto(textos)):
        return False
    return any(_cerca(precio, d) for d in _bases_desde_total(tax, cantidad, textos))


_PRECIO_EN_TEXTO = re.compile(r"(?:usd|us\$|\$)\s*(\d+(?:[.,]\d+)*)|(\d+(?:[.,]\d+)*)\s*(?:usd|dolares|dolar)\b")


def datos_que_si_dijo(producto: dict, texto: str) -> List[str]:
    """Precio o peso que el LLM dejó vacío aunque el mensaje, de un solo producto, los trae sin ambigüedad."""
    t = _sin_tildes((texto or "").lower())
    faltan = []
    sin_tax = re.sub(r"\btax\b[^,;\n]*", "", t)
    precios = {a or b for a, b in _PRECIO_EN_TEXTO.findall(sin_tax)}
    if producto.get("precio_unitario_usd") is None and len(precios) == 1:
        por_unidad = " por unidad" if _POR_UNIDAD.search(t) else ""
        faltan.append(f"precio USD {precios.pop()}{por_unidad}")
    pesos = {(n, u) for n, u in _PESO_CON_UNIDAD.findall(t)}
    if producto.get("peso_kg") is None and len(pesos) == 1:
        n, unidad = pesos.pop()
        kg = float(n.replace(",", ".")) * _factor_a_kg(unidad)
        faltan.append(f"peso {n} {unidad}" + (" por unidad" if peso_dicho_por_unidad(kg, [texto]) else ""))
    return faltan


def validar_datos_parciales(
    args: dict, textos_cliente: Iterable[str], pesos_referenciales: Iterable[float] = ()
) -> Union[Tuple[list, Optional[float]], str]:
    """Valida un pedido incompleto (para el borrador): cada dato que venga se ancla al texto del
    cliente con las mismas reglas que al cotizar; los que falten quedan en None.

    Devuelve (líneas, peso_total_kg o None) o el motivo del rechazo.
    """
    textos = list(textos_cliente)
    pesos_ref = list(pesos_referenciales)
    brutos = args.get("productos")
    if not isinstance(brutos, list) or not 1 <= len(brutos) <= MAX_PRODUCTOS:
        return f"Pasa entre 1 y {MAX_PRODUCTOS} productos en la lista 'productos'."
    numeros = numeros_en_texto(textos)
    peso_total = _a_numero(args.get("peso_total_kg"))
    if args.get("peso_total_kg") is not None:
        if peso_total is None or peso_total <= 0:
            return "El peso total debe ser un número mayor a cero, en kg."
        if not any(_cerca(peso_total, n * f) for n in numeros for f in _FACTORES_A_KG) and \
                not any(_cerca(peso_total, p) for p in pesos_ref):
            return f"El peso total {peso_total} kg no aparece en los mensajes del cliente."

    salida = []
    for i, b in enumerate(brutos, 1):
        if not isinstance(b, dict):
            return "Cada producto debe ser un objeto."
        etiqueta = f"Producto {i}" + (f" ({b.get('producto')})" if b.get("producto") else "")
        legado = {"valor_producto_usd": b.get("precio_unitario_usd"), "cantidad": b.get("cantidad"),
                  "tax_tienda_usd": b.get("tax_tienda_usd"), "sin_tax": b.get("sin_tax")}
        if b.get("sin_tax") is True and es_tienda_tax_free(b.get("tienda"), textos):
            legado["sin_tax"] = None
        sin_tax = sin_tax_dicho(b.get("producto"), textos, len(brutos) == 1)
        if sin_tax:
            legado["sin_tax"] = None
        cantidad = validar_cantidad(legado, textos)
        if isinstance(cantidad, str):
            return f"{etiqueta}: {cantidad}"
        precio = None
        tax_dicho = validar_tax_tienda(legado, textos) if b.get("tax_tienda_usd") else None
        bases = _bases_desde_total(tax_dicho, cantidad, textos) if isinstance(tax_dicho, float) else []
        if b.get("precio_unitario_usd") is not None:
            precio = _a_numero(b.get("precio_unitario_usd"))
            if precio is None or precio <= 0:
                return f"{etiqueta}: el precio debe ser un número mayor a cero."
            if not any(_cerca(precio, n) for n in numeros) and not any(_cerca(precio, d) for d in bases):
                return f"{etiqueta}: el precio {precio} USD no aparece en los mensajes del cliente. No lo supongas."
        peso = None
        if b.get("peso_kg") is not None:
            peso = _a_numero(b.get("peso_kg"))
            if peso is None or peso <= 0:
                return f"{etiqueta}: el peso debe ser un número mayor a cero."
            del_cliente = any(_cerca(peso, n * f * v) for n in numeros for f in _FACTORES_A_KG
                              for v in {1, cantidad})
            if not (del_cliente or any(_cerca(peso, p) for p in pesos_ref)):
                return f"{etiqueta}: el peso {peso} kg no aparece en los mensajes del cliente ni en el catálogo."
            if cantidad > 1 and peso_dicho_por_unidad(peso, textos):
                peso = round(peso * cantidad, 4)
        tax = validar_tax_tienda(legado, textos) if precio is not None else None
        if isinstance(tax, str):
            return f"{etiqueta}: {tax}"
        tax_free = es_tienda_tax_free(b.get("tienda"), textos) and not (isinstance(tax, float) and tax > 0)
        tax_cero = sin_tax and not tax_free and not tax and precio is not None
        if (tax_free and precio is not None) or tax_cero:
            tax = 0.0
        salida.append({"producto": (str(b.get("producto") or "").strip()[:40] or None),
                       "tienda": (str(b.get("tienda") or "").strip()[:30] or None),
                       "precio_unitario": precio, "cantidad": cantidad, "peso_kg": peso, "tax": tax,
                       "tax_free": tax_free, **({"tax_cero": True} if tax_cero else {})})
    return salida, peso_total


# Nombre dicho dentro de una frase, en cualquier mensaje ("Hola, me llamo Ana y quiero cotizar")
_NOMBRE_EN_FRASE = re.compile(
    r"(?:\bme\s+llamo|\bmi\s+nombre\s+(?:correcto\s+|real\s+|completo\s+|verdadero\s+)?es)\s+(.+?)(?=\s*(?:[,.;:!?¿¡]|\by\b|\be\b|\bpero\b|\bquiero\b|$))",
    re.IGNORECASE,
)
_SOY_NOMBRE = re.compile(r"^(?i:(?:hola|buenas|buenos\s+d[ií]as|buenas\s+tardes|buenas\s+noches)[,!.\s]+)?(?i:soy)\s+"
                         r"([A-ZÁÉÍÓÚÑ][a-záéíóúñ'-]+(?:\s+[A-ZÁÉÍÓÚÑ][a-záéíóúñ'-]+){0,2})(?=\s*(?:[,.;:!?]|\by\b|$))")


def nombre_en_frase(texto: str) -> Optional[str]:
    """Nombre que el cliente dice en cualquier mensaje ("me llamo Ana", "mi nombre es Luis Pérez",
    "Hola, soy Carla"). None si no lo dice de forma clara."""
    if not texto:
        return None
    m = _NOMBRE_EN_FRASE.search(texto)
    if not m:
        m = _SOY_NOMBRE.search(texto.strip())
        if m and _sin_tildes(m.group(1).split()[0].lower()) in _NO_NOMBRE_SOY:
            return None  # "Soy peruano", "Soy cliente nuevo"
    return extraer_nombre(m.group(1)) if m else None


_NO_NOMBRE_SOY = {"peruano", "peruana", "cliente", "nuevo", "nueva", "estudiante", "empresa", "emprendedor",
                  "emprendedora", "asesor", "asesora", "importador", "importadora", "comerciante", "de", "del"}


def validar_cambio_pedido(cambio: dict, textos: Iterable[str]) -> Union[dict, str]:
    """Un cambio de 'editar_pedido' con cada dato anclado al mensaje del cliente, o el motivo del rechazo."""
    textos = list(textos)
    salida: dict = {}
    if cambio.get("cantidad") is not None:
        cantidad = validar_cantidad({"cantidad": cambio["cantidad"]}, textos)
        if isinstance(cantidad, str):
            return cantidad
        salida["cantidad"] = cantidad
    if cambio.get("sumar_unidades"):
        delta = _a_numero(cambio["sumar_unidades"])
        if delta is None or delta != int(delta):
            return "sumar_unidades debe ser un número entero (negativo para quitar)."
        if abs(delta) > 1 and not dicho(abs(delta), textos):
            return f"Las {abs(int(delta))} unidades no aparecen en el mensaje del cliente."
        salida["sumar_unidades"] = int(delta)
    for campo, clave, peso in (("precio_usd", "precio", False), ("peso_kg", "peso", True)):
        if cambio.get(campo) is None:
            continue
        valor = _a_numero(cambio[campo])
        if valor is None or valor <= 0:
            return f"{campo} debe ser un número mayor a cero."
        if peso:  # sin probar libras u onzas que el cliente no nombró: 5 × 0.45 kg = 2.25 "parecía" 5 libras
            valor = corregir_unidad_de_peso(valor, " ".join(textos))
            cantidad = salida.get("cantidad") or 1
            if cantidad > 1 and peso_dicho_por_unidad(valor / cantidad, textos):
                valor = round(valor / cantidad, 4)  # el LLM ya lo multiplicó
            dichos = [float(n.replace(",", ".")) * _factor_a_kg(u)
                      for n, u in _PESO_CON_UNIDAD.findall(_sin_tildes(" ".join(textos).lower()))]
            esta = dicho(valor, textos) or any(_cerca(valor, d) for d in dichos)
        else:
            esta = dicho(valor, textos)
        if not esta:
            return f"{campo}={valor:g} no aparece en el mensaje del cliente: pasa el número tal como lo dijo, sin multiplicarlo."
        salida[clave] = valor
        base = str(cambio.get(f"{clave}_es") or "").lower()
        if base in ("unidad", "total"):
            salida[f"{clave}_es"] = base
    if salida.get("peso") and peso_dicho_por_unidad(salida["peso"], textos):
        salida["peso_es"] = "unidad"
    if cambio.get("tax_usd") is not None:
        tax = _a_numero(cambio["tax_usd"])
        if tax is None or tax < 0:
            return "tax_usd debe ser un importe en USD mayor o igual a cero."
        if not dicho(tax, textos) and not (tax == 0 and _MENCIONA_TAX.search(_sin_tildes(" ".join(textos).lower()))):
            return f"El TAX {tax:g} USD no aparece en el mensaje del cliente."
        salida["tax"] = tax
    if cambio.get("tienda"):
        salida["tienda"] = str(cambio["tienda"]).strip()[:30]
        salida["tax_free"] = es_tienda_tax_free(salida["tienda"], textos)
    if cambio.get("producto"):
        salida["producto"] = str(cambio["producto"]).strip()[:40]
    return salida or "No hay ningún cambio: pasa al menos un dato nuevo."
