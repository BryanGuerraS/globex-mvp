"""Lectura del formato de cotización. Los mensajes libres siguen la ruta del modelo.

Solo separa campos explícitos. Tanto aquí como en las llamadas del modelo, la
validación, las cantidades y los montos se resuelven en el mismo código.
"""

import re

import edicion_pedido as edicion


_DINERO = re.compile(
    r"(?:USD|US\$|\$)\s*(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:[.,]\d{1,2})?)"
    r"(?:\s+(?:en total|total|por (?:unidad|par)|cada un[oa]|c/u))?", re.I
)
_CANTIDAD = re.compile(r"(\d+)\s*(?:unidades|unidad|uds?\.?|pares|par)", re.I)
_PESO = re.compile(r"(\d+(?:[.,]\d+)?)\s*kg(?:\s+(?:en total|total|por (?:unidad|par)|cada un[oa]|c/u))?", re.I)
_SEPARADOR = re.compile(r",\s+|,(?!\d)|(?<!\d),|;\s*")
_ETIQUETA = re.compile(r"(precio|cantidad|tienda|peso)\s*:\s*(.+)", re.I)


def _importe(m):
    dato = m[1]
    if re.search(r",\d{3}(?:\.|$)", dato):
        return float(dato.replace(",", ""))
    return float(dato.replace(",", "."))


def _campos(linea):
    limpia = re.sub(r"^\s*(?:\d+[.)]\s+|[•-]\s*)", "", linea.strip()).rstrip(".")
    return [campo.strip() for campo in _SEPARADOR.split(limpia) if campo.strip()]


def _leer_articulo(linea, pendiente):
    campos = _campos(linea)
    datos = {"texto_linea": linea}
    if not campos or len(campos) < 2 and not pendiente:
        return None
    for pos, campo in enumerate(campos):
        if m := _CANTIDAD.fullmatch(campo):
            clave, valor = "cantidad", int(m[1])
        elif m := _DINERO.fullmatch(campo):
            clave, valor = "precio_unitario_usd", _importe(m)
        elif m := _PESO.fullmatch(campo):
            clave, valor = "peso_kg", float(m[1].replace(",", "."))
        elif re.search(r"[:?¿$]|\b(?:usd|tax|asesor|cotizar|agregar|modificar|eliminar|envío|quiero)\b", campo, re.I):
            return None
        elif pos == 0 and re.search(r"[^\W\d_]", campo):
            if re.search(r"^(?:un|una|unos|unas)\s+|\b(?:de|en)\s+(?:amazon|ebay|zara|target|walmart)\b", campo, re.I):
                return None  # La redacción libre requiere separar el producto de su tienda.
            cantidad = re.fullmatch(r"(\d+)\s+([^\d].*)", campo)
            if cantidad:
                datos["cantidad"] = int(cantidad[1])
            clave, valor = "producto", cantidad[2] if cantidad else campo
        elif re.fullmatch(r"[^\W\d_][\w &'.-]{0,29}", campo) and "precio_unitario_usd" not in datos:
            clave, valor = "tienda", campo
        else:
            return None
        if clave in datos:
            return None
        datos[clave] = valor
    if not ({"precio_unitario_usd", "cantidad"} & datos.keys()):
        return None
    return datos


def leer_pedido(texto, pendiente=False):
    """Devuelve solo un pedido inequívoco, nunca una selección parcial de las líneas."""
    lineas = [linea.strip() for linea in texto.splitlines() if linea.strip()]
    productos = [_leer_articulo(linea, pendiente) for linea in lineas]
    if not productos or not all(productos):
        return None
    if not pendiente and any(not p.get("producto") and not p.get("cantidad") for p in productos):
        return None
    return {"productos": productos}


def leer_cambios(texto, lineas):
    """Reconoce «iPhone 16, cantidad: 3, precio: USD 550 por unidad»."""
    cambios = []
    for fila in texto.splitlines():
        if not fila.strip():
            continue
        campos = _campos(fila)
        if len(campos) < 2:
            return None
        numero = edicion.numero_por_nombre(campos[0], lineas)
        if not numero:
            return None
        cambio = {"numero": numero}
        for campo in campos[1:]:
            etiqueta = _ETIQUETA.fullmatch(campo)
            if not etiqueta:
                return None
            nombre, valor = etiqueta[1].lower(), etiqueta[2]
            if nombre == "cantidad" and valor.isdigit():
                cambio["cantidad"] = int(valor)
            elif nombre == "precio" and (m := _DINERO.fullmatch(valor)):
                cambio["precio_usd"] = _importe(m)
            elif nombre == "peso" and (m := _PESO.fullmatch(valor)):
                cambio["peso_kg"] = float(m[1].replace(",", "."))
            elif nombre == "tienda":
                cambio["tienda"] = valor
            else:
                return None
            if nombre in ("precio", "peso"):
                cambio[nombre + "_es"] = "unidad" if re.search(r"por |cada |c/u", valor, re.I) else "total"
        cambios.append(cambio)
    return {"cambios": cambios} if cambios else None
