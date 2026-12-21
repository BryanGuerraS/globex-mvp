"""Edición de una cotización ya emitida: agregar, modificar, eliminar y retomar (Globex, 21/12/2026).

Funciones puras sobre las líneas del borrador (borrador.py): entienden lo que escribe el cliente cuando
es inequívoco ("Eliminar 3", "Modificar 1 y 2", "4", "Cancelar"), aplican un cambio a UNA línea sin tocar
las demás y arman los textos. No envían mensajes ni calculan el total: eso lo hacen main.py y el motor.

Reglas del documento "Mejoras para cotizar por WhatsApp":
- al cambiar la cantidad se multiplica solo lo que el cliente dio por unidad; los totales que dio (TAX, precio
  o peso total) se confirman con una sola pregunta;
- al cambiar de tienda, el TAX se recalcula solo para ese producto (Amazon/eBay: tax free);
- mientras no se confirme, la cotización anterior sigue intacta (los cambios viven en una propuesta).
"""

import copy
import re
import unicodedata
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

from borrador import (TAX_CERO, TAX_CONFIRMADO, TAX_DESCONOCIDO, TAX_FREE, TAX_INCLUIDO,
                      TAX_INCLUIDO_DESGLOSADO, _clave)
from pricing_engine import GlobexPricingEngine
from validaciones import dicho

# ---------------------------------------------------------------- Lectura de lo que escribe el cliente
_NOMBRES_OPCION = {
    "agregar": ("agregar mas productos", "agregar productos", "agregar mas", "agregar producto", "agregar",
                "agrega mas productos", "agregar otro producto", "agregar otro", "agregar un producto", "anadir productos",
                "anadir mas productos"),
    "modificar": ("modificar o eliminar productos", "modificar o eliminar", "modificar o eliminar producto",
                  "modificar eliminar"),
    "cotizar_otro": ("nueva cotizacion", "una nueva cotizacion", "cotizar otro", "cotizar otro producto",
                     "otra cotizacion", "hacer otra cotizacion", "iniciar otra cotizacion"),
    "continuar_compra": ("continuar con la compra", "continuar la compra", "continuar compra",
                         "seguir con la compra", "continuar", "comprar", "quiero comprar"),
    "asesor": ("hablar con un asesor", "hablar con asesor", "hablar con el asesor", "asesor", "un asesor"),
}
_VERBOS = {
    "modificar": r"(?:modific(?:ar|a|o)|cambi(?:ar|a|o)|correg(?:ir)|corrige|edit(?:ar|a))(?:me)?",
    "eliminar": r"(?:elimin(?:ar|a|o)|quit(?:ar|a|o)|retir(?:ar|a|o)|borr(?:ar|a|o)|sac(?:ar|a))(?:me)?|(?:ya )?no quiero",
}
_CORTESIA = re.compile(r"^(?:por favor|quiero|quisiera|deseo|me gustaria|puedes|podrias|ok|ya|entonces|la opcion|"
                       r"opcion)\s+|\s+(?:por favor|porfa|gracias)$")
_RELLENO = {"el", "la", "los", "las", "un", "una", "producto", "productos", "numero", "numeros", "nro", "n", "y",
            "e", "de", "del", "item", "items", "mi", "mis", "ese", "esa"}
# Solo afirmaciones completas: "ok, elimina el 2" o "sí, pero cambia el precio" traen otra orden y no confirman nada
_PALABRAS_SI = {"si", "sip", "claro", "ok", "okay", "oka", "dale", "ya", "confirmo", "correcto", "acuerdo", "exacto",
                "perfecto", "listo", "bueno", "asi", "es", "de", "por", "favor", "porfa", "gracias", "retiralo",
                "retiralos", "retirala", "retiralas", "retirar", "retomar", "retomala", "se", "mantiene", "mantienen",
                "sigue", "siguen", "igual", "todo", "confirmar", "que", "pues", "lo", "mismo", "el"}
_NUCLEO_SI = {"si", "sip", "claro", "ok", "okay", "oka", "dale", "ya", "confirmo", "correcto", "acuerdo", "exacto",
              "perfecto", "listo", "bueno", "retiralo", "retiralos", "retirala", "retiralas", "retomala", "mantiene",
              "mantienen", "igual", "mismo"}
_NO = re.compile(r"^(?:no|nop|negativo)(?:\s+(?:gracias|quiero|conservar?|conserval[oa]s?|cambio|por favor|porfa|"
                 r"l[oa]s? (?:retires?|elimines?|quites?|borres?)|ya cambio|es otro|dejarla))?$")
_CANCELAR = re.compile(r"^(?:cancelar?|cancela|cancelo|cancelalo|mejor no|mejor ya no|dejal[oa] asi|dejal[oa] como "
                       r"estaba|dejal[oa]|olvidalo|no cambies nada|ya no quiero cambiar(?: nada)?)(?:\s+(?:el cambio|los cambios|"
                       r"la modificacion|todo|gracias|por favor))?$")
_NO_ENTIENDE = re.compile(r"^(?:(?:hola|disculpa|perdon)\s+)?(?:no\s+(?:lo\s+|te\s+|le\s+)?entiend[oa]|no\s+entendi|"
                          r"no\s+comprendo|no\s+se\s+como(?:\s+\w+){0,3}|como\s+(?:es|hago|seria|lo\s+hago|lleno)"
                          r"(?:\s+\w+){0,3}|me\s+explicas|explicame)(?:\s+(?:nada|bien|el\s+formato|el\s+ejemplo|"
                          r"eso|como\s+\w+))?$")
_NO_SABE = re.compile(r"\bnose\b|\bni idea\b|\bno\s+(?:lo\s+)?(?:se|estoy\s+segur[oa]|tengo\s+(?:el|ese)\s+dato|recuerdo)\b")


def normalizar(texto: Optional[str]) -> str:
    """Minúsculas, sin tildes ni signos (conserva dígitos y su separador decimal)."""
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = re.sub(r"(?<=\d)[.,](?=\d)", "§", t)  # 0,45 no se parte
    return re.sub(r"\s+", " ", re.sub(r"[^\w§]+", " ", t)).replace("§", ".").strip()


def _sin_cortesia(t: str) -> str:
    anterior = None
    while anterior != t:
        anterior, t = t, _CORTESIA.sub("", t).strip()
    return t


def opcion_escrita(texto: str, orden: List[str], acepta_numero: bool) -> Optional[str]:
    """Opción del menú que el cliente escribió por nombre o, si acaba de ver el menú, por número."""
    t = _sin_cortesia(normalizar(texto))
    t = re.sub(r"^(?:la|el|numero|nro)\s+(?=\w+$)", "", t)
    if acepta_numero:
        t = {"uno": "1", "primera": "1", "dos": "2", "segunda": "2", "tres": "3", "tercera": "3", "cuatro": "4",
             "cuarta": "4", "cinco": "5", "quinta": "5"}.get(t, t)
    m = re.fullmatch(r"(\d)(?:\s+(.+))?", t)
    if m:
        numero, resto = int(m.group(1)), m.group(2)
        if resto:  # "4. Continuar con la compra": manda el nombre
            return next((k for k, nombres in _NOMBRES_OPCION.items() if resto in nombres), None)
        return orden[numero - 1] if acepta_numero and 1 <= numero <= len(orden) else None
    return next((k for k, nombres in _NOMBRES_OPCION.items() if t in nombres), None)


def _sin_repetidas(texto: str) -> str:
    """"siii", "nooo" -> "si", "no"."""
    return re.sub(r"([aeiou])\1+", r"\1", normalizar(texto))


def es_si(texto: str) -> bool:
    palabras = _sin_repetidas(texto).split()
    return 1 <= len(palabras) <= 5 and set(palabras) <= _PALABRAS_SI and bool(set(palabras) & _NUCLEO_SI)


def es_no(texto: str) -> bool:
    return bool(_NO.match(_sin_repetidas(texto)))


def es_cancelar(texto: str) -> bool:
    return bool(_CANCELAR.match(_sin_cortesia(normalizar(texto))))


def no_entiende(texto: str) -> bool:
    return bool(_NO_ENTIENDE.match(normalizar(texto)))


def no_sabe(texto: str) -> bool:
    return bool(_NO_SABE.search(normalizar(texto)))


def solo_numeros(texto: str) -> Optional[List[int]]:
    """'1 y 2', 'el 3', '1, 2' -> números; None si el mensaje trae algo más."""
    palabras = [p for p in _sin_cortesia(normalizar(texto)).split() if p not in _RELLENO]
    if not palabras or not all(p.isdigit() for p in palabras):
        return None
    return list(dict.fromkeys(int(p) for p in palabras))


def _coincide(nombre: str, producto: Optional[str]) -> bool:
    """El nombre escrito corresponde al producto: igual o con todas sus palabras dentro del nombre."""
    pedidas = {p.rstrip("s") for p in nombre.split() if p not in _RELLENO}
    tiene = {p.rstrip("s") for p in normalizar(producto).split()}
    return bool(pedidas) and pedidas <= tiene


_QUIERE_QUITAR = re.compile(r"\b(?:ya no|no quiero|elimin\w*|quit\w*|retir\w*|borr\w*|sac[aoe]\w*|sin (?:el|la|los|las))\b")


def quiere_quitar(texto: str) -> bool:
    return bool(_QUIERE_QUITAR.search(normalizar(texto)))


def numero_por_nombre(nombre, lineas: List[Dict]) -> Optional[int]:
    """N.º del único producto del pedido que corresponde a ese nombre."""
    iguales = [i for i, l in enumerate(lineas, 1) if _coincide(normalizar(str(nombre or "")), l.get("producto"))]
    return iguales[0] if len(iguales) == 1 else None


def instruccion(texto: str, lineas: List[Dict]) -> Optional[Tuple[str, Optional[List[int]]]]:
    """('modificar'|'eliminar', posiciones) si la orden es inequívoca; None si trae datos (lo ve el LLM).

    posiciones: índices desde 0; [] si no dijo cuáles; None si dijo un número que no existe.
    """
    t = _sin_cortesia(normalizar(texto))
    for accion, verbos in _VERBOS.items():
        m = re.match(rf"^(?:{verbos})(?:\s+(.*))?$", t)
        if not m:
            continue
        resto = (m.group(1) or "").strip()
        palabras = [p for p in resto.split() if p not in _RELLENO]
        if not palabras and "no quiero" in t:
            return None  # "ya no quiero", sin decir qué: lo conversa el LLM
        if not palabras:
            return accion, []
        if palabras in (["todo"], ["todos"], ["todas"]):
            return accion, list(range(len(lineas)))
        if all(p.isdigit() for p in palabras):
            indices = [int(p) - 1 for p in dict.fromkeys(palabras)]
            return accion, (indices if all(0 <= i < len(lineas) for i in indices) else None)
        # Por nombre: cada parte debe corresponder a un solo producto del pedido
        indices = []
        for parte in re.split(r"\s+y\s+", resto):
            iguales = [i for i, l in enumerate(lineas) if _coincide(parte, l.get("producto"))]
            if len(iguales) != 1 or re.search(r"\d", parte):
                return None
            indices += iguales
        return accion, list(dict.fromkeys(indices))
    return None


# ---------------------------------------------------------------- Textos de los productos
def _usd(valor: float) -> str:
    return f"USD {valor:,.2f}"


def unidades(n: int) -> str:
    return f"{n} unidad" if n == 1 else f"{n} unidades"


def nombre_de(linea: Dict) -> str:
    return linea.get("producto") or "Producto sin nombre"


def linea_corta(linea: Dict) -> str:
    return ", ".join(p for p in (nombre_de(linea), linea.get("tienda"), unidades(linea.get("cantidad") or 1)) if p)


def texto_tax(linea: Dict) -> str:
    """TAX de la línea como importe en USD (nunca como porcentaje)."""
    tax = linea.get("tax") or {}
    estado = tax.get("estado")
    if estado == TAX_CONFIRMADO and tax.get("monto_usd") is not None:
        return f"TAX total {_usd(tax['monto_usd'])}"
    if estado == TAX_FREE:
        return "tax free"
    if estado == TAX_CERO:
        return "sin TAX"
    if estado in (TAX_INCLUIDO, TAX_INCLUIDO_DESGLOSADO):
        return "TAX incluido en el precio"
    if linea.get("precio_unitario_usd") is None:
        return ""
    valor = Decimal(str(linea["precio_unitario_usd"])) * (linea.get("cantidad") or 1)
    return f"TAX estimado {_usd(float(GlobexPricingEngine._tax(valor, None)))}"


def precio_y_peso(linea: Dict) -> str:
    n = linea.get("cantidad") or 1
    precio, peso = linea.get("precio_unitario_usd"), linea.get("peso_kg")
    precio_unidad = linea.get("base_precio", "unidad") == "unidad"
    peso_unidad = linea.get("base_peso", "total") == "unidad"
    p = "" if precio is None else _usd(precio if precio_unidad else precio * n)
    k = "" if peso is None else f"{(peso / n if peso_unidad else peso):.4g} kg"
    if n == 1:
        return ", ".join(x for x in (p, k) if x)
    if p and k and precio_unidad == peso_unidad:
        return f"{p} y {k} {'por unidad' if precio_unidad else 'en total'}"
    partes = [f"{p} {'por unidad' if precio_unidad else 'en total'}" if p else "",
              f"{k} {'por unidad' if peso_unidad else 'en total'}" if k else ""]
    return ", ".join(x for x in partes if x)


def linea_detalle(linea: Dict) -> str:
    return ", ".join(p for p in (linea_corta(linea), precio_y_peso(linea), texto_tax(linea)) if p)


def lista(lineas: List[Dict], detalle: bool = False, indices: Optional[List[int]] = None) -> str:
    """Lista numerada con la posición de cada producto en el pedido (la misma de la cotización)."""
    texto = linea_detalle if detalle else linea_corta
    return "\n".join(f"{i}. {texto(l)}" for i, l in enumerate(lineas, 1) if indices is None or i - 1 in indices)


def enumerar(nombres: List[str]) -> str:
    return nombres[0] if len(nombres) == 1 else f"{', '.join(nombres[:-1])} y {nombres[-1]}" if nombres else ""


def texto_elegir(lineas: List[Dict]) -> str:
    ejemplo = "«Modificar 1 y 2» o «Eliminar 3»" if len(lineas) >= 3 else \
        "«Modificar 1» o «Eliminar 2»" if len(lineas) == 2 else "«Modificar 1» o «Eliminar 1»"
    return (f"{lista(lineas)}\n\n¿Quieres modificar los datos o eliminar algún producto?\n\n"
            f"Puedes escribir, por ejemplo, {ejemplo}.")


def _ejemplo_cambio(lineas: List[Dict]) -> str:
    """Ejemplo de corrección con los productos del propio cliente."""
    muestras = ("cantidad: 5, peso: 0.45 kg por unidad", "precio: USD 115, peso: 0.30 kg")
    return "\n".join(f"{nombre_de(l)}, {m}" for l, m in zip(lineas, muestras))


def texto_modificar(lineas: List[Dict], indices: List[int]) -> str:
    elegidas = [lineas[i] for i in indices]
    intro = "Elegiste este producto:" if len(elegidas) == 1 else f"Elegiste estos {len(elegidas)} productos:"
    return (f"{intro}\n{lista(lineas, True, indices)}\n\nPara los cambios, escribe primero el nombre del producto "
            f"seguido de los datos que vas a corregir.\n\nEjemplo:\n{_ejemplo_cambio(elegidas)}\n\n"
            "Si prefieres dejarla como estaba, escribe «Cancelar».")


def texto_explicar_cambio(lineas: List[Dict], indices: List[int]) -> str:
    """El cliente no entendió cómo modificar: un paso a la vez."""
    if len(indices) == 1:
        nombre = nombre_de(lineas[indices[0]])
        return (f"Vamos paso a paso 😊 ¿Qué dato de *{nombre}* quieres cambiar: cantidad, precio, peso, tienda o TAX?\n\n"
                "Escríbeme solo el dato y su nuevo valor, por ejemplo: «cantidad 3».")
    return ("Vamos paso a paso 😊 ¿Cuál de estos productos quieres cambiar primero? Escríbeme su número.\n\n"
            + lista(lineas, False, indices or None))


def texto_confirmar_eliminar(lineas: List[Dict], ids: List[str]) -> str:
    fuera = [f"{nombre_de(l)} ({unidades(l.get('cantidad') or 1)})" for l in lineas if l["id"] in ids]
    quedan = [nombre_de(l) for l in lineas if l["id"] not in ids]
    if not quedan:
        return f"¿Retiro {enumerar(fuera)}? Tu cotización quedaría vacía."
    return f"¿Retiro {enumerar(fuera)} y conservo {enumerar(quedan)}?"


# ---------------------------------------------------------------- Aplicar un cambio a una línea
def _tax_de_tienda(linea: Dict, tax_free: bool):
    linea["tax"] = {"estado": TAX_FREE, "monto_usd": 0.0} if tax_free else \
        {"estado": TAX_DESCONOCIDO, "monto_usd": None}
    linea["tipo_precio"] = "base"


def solo_lo_que_cambia(linea: Dict, cambio: Dict, texto: str = "") -> Dict:
    """Quita del cambio los datos que el LLM repite y ya son los del pedido.

    Si el cliente los dijo en su mensaje se conservan: "los USD 30 son por las dos" o "el TAX es 0" repiten un
    número que ya estaba, pero corrigen el pedido.
    """
    t = normalizar(texto)
    dijo_tax_cero = bool(re.search(r"\btax\b|\bimpuesto", t)) and (
        dicho(0, [texto]) or bool(re.search(r"\b(?:sin|no)\b", t)))
    n = linea.get("cantidad") or 1
    precio, peso = linea.get("precio_unitario_usd"), linea.get("peso_kg")
    tax = (linea.get("tax") or {}).get("monto_usd")
    actuales = {"cantidad": (n,), "precio_usd": (precio, precio and precio * n), "peso_kg": (peso, peso and peso / n),
                "tax_usd": (tax or 0,)}
    salida = {}
    for campo, valor in cambio.items():
        if valor is None or valor == "":
            continue
        if campo in actuales and isinstance(valor, (int, float)) and any(
                a is not None and abs(a - valor) < 0.005 for a in actuales[campo]):
            if not (dijo_tax_cero if campo == "tax_usd" and valor == 0 else
                    dicho(valor, [texto], peso=campo == "peso_kg")):
                continue
        if campo in ("producto", "tienda") and _clave(str(valor)) == _clave(linea.get(campo)):
            continue
        salida[campo] = valor
    # "que sean 5": el LLM a veces pasa también el peso ya multiplicado; eso lo hace el código
    if salida.get("cantidad") and peso and isinstance(salida.get("peso_kg"), (int, float)) and \
            abs(salida["peso_kg"] - peso / n * salida["cantidad"]) < 0.005:
        salida.pop("peso_kg")
    return salida


def cambios_desde_lista(lineas: List[Dict], productos, texto: str = "") -> Optional[List[Dict]]:
    """El LLM volvió a pasar el pedido entero para corregir algo: solo las diferencias, por N.º de producto.

    None si no son los mismos productos (es otro pedido) o si no cambia nada.
    """
    if not isinstance(productos, list) or len(productos) != len(lineas):
        return None
    cambios, libres = [], list(range(len(lineas)))
    for p in productos:
        if not isinstance(p, dict):
            return None
        i = next((i for i in libres if _clave(p.get("producto")) == _clave(lineas[i].get("producto"))), None)
        if i is None and len(lineas) == 1 and (
                not p.get("producto") or _coincide(normalizar(p["producto"]), lineas[0].get("producto"))):
            i = 0
        if i is None:
            return None
        libres.remove(i)
        linea = lineas[i]
        c = solo_lo_que_cambia(linea, {k: p.get(k) for k in ("tienda", "cantidad", "peso_kg")}
                               | {"precio_usd": p.get("precio_unitario_usd"), "tax_usd": p.get("tax_tienda_usd")},
                               texto)
        if c:
            cambios.append({"numero": i + 1, **c})
    return cambios or None


def aplicar_cambio(linea: Dict, cambio: Dict) -> Tuple[Dict, List[Dict]]:
    """(línea nueva, dudas). `cambio`: producto, tienda, tax_free, cantidad, precio, precio_es, peso, peso_es, tax.

    dudas: totales que dio el cliente y que podrían haber cambiado con la cantidad o el precio
    [{"id", "campo": "tax"|"precio"|"peso", "valor"}]; hasta que responda, se mantienen.
    """
    n = copy.deepcopy(linea)
    antes = linea.get("cantidad") or 1
    ahora = cambio.get("cantidad") or antes
    cambia_cantidad = ahora != antes
    dudas = []
    n["cantidad"] = ahora
    if cambio.get("producto"):
        n["producto"] = cambio["producto"]
    unitario, peso = linea.get("precio_unitario_usd"), linea.get("peso_kg")

    if cambio.get("precio") is not None:
        base = "unidad" if ahora == 1 else (cambio.get("precio_es") or linea.get("base_precio") or "unidad")
        n["precio_unitario_usd"] = cambio["precio"] if base == "unidad" else round(cambio["precio"] / ahora, 6)
        n["base_precio"], n["origen_precio"] = base, "cliente"
    elif cambia_cantidad and unitario is not None and linea.get("base_precio") == "total" and antes > 1:
        total = round(unitario * antes, 2)
        n["precio_unitario_usd"] = round(total / ahora, 6)
        dudas.append({"id": linea["id"], "campo": "precio", "valor": total})

    if cambio.get("peso") is not None:
        base = "unidad" if ahora == 1 else (cambio.get("peso_es") or linea.get("base_peso") or "unidad")
        n["peso_kg"] = round(cambio["peso"] * (ahora if base == "unidad" else 1), 4)
        n["base_peso"], n["origen_peso"] = base, "cliente"
    elif cambia_cantidad and peso is not None:
        if linea.get("base_peso") == "unidad" or antes == 1:
            n["peso_kg"], n["base_peso"] = round(peso / antes * ahora, 4), "unidad"
        else:
            dudas.append({"id": linea["id"], "campo": "peso", "valor": peso})

    estado = (linea.get("tax") or {}).get("estado")
    if cambio.get("tienda"):
        n["tienda"] = cambio["tienda"]
    if cambio.get("tax") is not None:
        n["tax"] = {"estado": TAX_CONFIRMADO if cambio["tax"] > 0 else TAX_CERO, "monto_usd": float(cambio["tax"])}
        n["tipo_precio"] = "base"
    elif cambio.get("tienda") and _clave(cambio["tienda"]) != _clave(linea.get("tienda")):
        _tax_de_tienda(n, bool(cambio.get("tax_free")))
    elif cambia_cantidad or cambio.get("precio") is not None:
        if estado == TAX_CONFIRMADO:
            dudas.append({"id": linea["id"], "campo": "tax", "valor": linea["tax"]["monto_usd"]})
        elif estado == TAX_INCLUIDO_DESGLOSADO:  # el monto que se conocía era del precio anterior
            n["tax"] = {"estado": TAX_INCLUIDO, "monto_usd": 0.0}
    return n, dudas


def resolver_duda(linea: Dict, campo: str, valor: Optional[float]) -> Dict:
    """Fija el total que confirmó o corrigió el cliente. None = no lo sabe: el TAX vuelve a estimarse."""
    n = copy.deepcopy(linea)
    cantidad = n.get("cantidad") or 1
    if campo == "tax":
        if valor is None:
            _tax_de_tienda(n, False)
        else:
            n["tax"] = {"estado": TAX_CONFIRMADO if valor > 0 else TAX_CERO, "monto_usd": float(valor)}
    elif valor is not None and campo == "precio":
        n["precio_unitario_usd"], n["base_precio"] = round(valor / cantidad, 6), "total"
    elif valor is not None and campo == "peso":
        n["peso_kg"], n["base_peso"] = float(valor), "total"
    return n


_ROTULO_DUDA = {"tax": "El TAX", "precio": "El precio total", "peso": "El peso total"}


def _valor_duda(d: Dict) -> str:
    return f"{d['valor']:g} kg" if d["campo"] == "peso" else _usd(d["valor"])


def texto_dudas(dudas: List[Dict], lineas: List[Dict]) -> str:
    por_id = {l["id"]: l for l in lineas}

    def de(d):
        l = por_id[d["id"]]
        return f"{_ROTULO_DUDA[d['campo']]} de {nombre_de(l)} ({unidades(l['cantidad'])})"
    if len(dudas) == 1:
        d = dudas[0]
        return f"¿{de(d)} sigue siendo {_valor_duda(d)}{' en total' if d['campo'] == 'tax' else ''}?"
    return ("¿Estos totales se mantienen?\n" + "\n".join(f"• {de(d)}: {_valor_duda(d)}" for d in dudas)
            + "\n\nSi alguno cambió, escríbeme el nuevo.")


def es_no_o_cambio(texto: str) -> bool:
    """"No" o "sí, cambió": el total ya no es el que se le mostró."""
    return es_no(texto) or bool(re.search(r"\b(?:ya\s+)?cambi(?:o|aron)\b|\bya no\b", normalizar(texto)))


def texto_pedir_duda(dudas: List[Dict], lineas: List[Dict]) -> str:
    por_id = {l["id"]: l for l in lineas}
    partes = [f"{_ROTULO_DUDA[d['campo']].lower()} de {nombre_de(por_id[d['id']])} "
              f"({'en kg' if d['campo'] == 'peso' else 'en USD'})" for d in dudas]
    return f"¿Cuál es ahora {enumerar(partes)}? Si aún no lo sabes, dímelo y actualizo con lo que tengo."


def resumen_cambios(antes: List[Dict], despues: List[Dict]) -> str:
    """Qué cambió, en una línea por producto (para la leyenda de la cotización actualizada)."""
    previas = {l["id"]: l for l in antes}
    cambios = []
    for l in despues:
        p = previas.pop(l["id"], None)
        if p is None:
            cambios.append(f"Agregué {linea_corta(l)}")
            continue
        partes = []
        if nombre_de(p) != nombre_de(l):
            partes.append(f"antes {nombre_de(p)}")
        if p.get("cantidad") != l.get("cantidad"):
            partes.append(unidades(l["cantidad"]))
        if _clave(p.get("tienda")) != _clave(l.get("tienda")):
            partes.append(f"tienda {l.get('tienda')}")
        if precio_y_peso(p) != precio_y_peso(l):
            partes.append(precio_y_peso(l))
        if texto_tax(p) != texto_tax(l):
            partes.append(texto_tax(l))
        if partes:
            cambios.append(f"{nombre_de(l)}: {', '.join(x for x in partes if x)}")
    cambios += [f"Retiré {linea_corta(l)}" for l in previas.values()]
    return "\n".join(f"• {c}" for c in cambios)


# ---------------------------------------------------------------- Del borrador al motor
def productos_para_motor(lineas: List[Dict]) -> List[Dict]:
    """Líneas del borrador en el formato de GlobexPricingEngine.calcular_pedido."""
    salida = []
    for l in lineas:
        tax = l.get("tax") or {}
        estado = tax.get("estado")
        monto = tax.get("monto_usd") if estado == TAX_CONFIRMADO else (None if estado == TAX_DESCONOCIDO else 0.0)
        salida.append({"producto": l.get("producto"), "tienda": l.get("tienda"),
                       "precio_unitario": l.get("precio_unitario_usd"), "cantidad": l.get("cantidad") or 1,
                       "peso_kg": l.get("peso_kg"), "tax": monto, "tax_free": estado == TAX_FREE,
                       **({"tax_cero": True} if estado == TAX_CERO else {})})
    return salida


# ---------------------------------------------------------------- Cotizaciones anteriores del chat
def titulo_cotizacion(c: Dict) -> str:
    fecha = c.get("fecha", "")
    dia = f"{fecha[8:10]}/{fecha[5:7]}, {fecha[11:16]}" if len(fecha) >= 16 else "sin fecha"
    total = f" · {_usd(c['total_usd'])}" if c.get("total_usd") else ""
    return f"Cotización N.º {c['numero']} ({dia}){total}"


def texto_elegir_cotizacion(anteriores: List[Dict]) -> str:
    filas = [f"*{titulo_cotizacion(c)}*\n   {enumerar([linea_corta(l) for l in c['lineas']])}" for c in anteriores]
    return "¿Cuál de tus cotizaciones quieres retomar? Escríbeme su número.\n\n" + "\n".join(filas)


def texto_confirmar_retomar(c: Dict) -> str:
    return f"*{titulo_cotizacion(c)}*\n{lista(c['lineas'], True)}\n\n¿Retomo esta cotización?"
