"""Datos del envío a provincias (pedido de Globex, 18/12).

Globix reúne los datos del destinatario antes de derivar: nombre como figura en el DNI (de preferencia con
sus dos apellidos), DNI, provincia o lugar de destino, empresa de transporte (Shalom u otra) y la agencia o
sede de entrega si la conoce. Cada dato tiene que estar en los mensajes del cliente; una corrección
actualiza solo ese dato y conserva los demás.
"""

import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Tuple, Union

OBLIGATORIOS = ("nombre_destinatario", "dni", "destino", "empresa_transporte")
OPCIONALES = ("agencia", "celular")
NOMBRES_CAMPOS = {
    "nombre_destinatario": "nombre del destinatario como figura en su DNI",
    "dni": "DNI del destinatario",
    "destino": "provincia o ciudad de destino",
    "empresa_transporte": "empresa de transporte (Shalom u otra)",
    "agencia": "agencia o sede de entrega",
    "celular": "celular del destinatario",
}
_DNI = re.compile(r"(?<!\d)\d{8}(?!\d)")
_CELULAR = re.compile(r"(?<!\d)9\d{8}(?!\d)")


def _norm(texto: str) -> str:
    t = unicodedata.normalize("NFKD", (texto or "").lower())
    return "".join(c for c in t if not unicodedata.combining(c))


def _palabras(texto: str) -> List[str]:
    return re.findall(r"[a-zñ]+", _norm(texto))


def _en_textos(valor: str, textos: str) -> bool:
    """Cada palabra (de 3 letras o más) del valor aparece en lo que escribió el cliente."""
    palabras = [p for p in _palabras(valor) if len(p) >= 3] or _palabras(valor)
    return bool(palabras) and all(re.search(rf"(?<![a-zñ]){re.escape(p)}(?![a-zñ])", textos) for p in palabras)


def es_shalom(empresa: Optional[str]) -> bool:
    return bool(empresa) and "shalom" in _norm(empresa)


def actualizar(anterior: Optional[Dict], args: Dict, textos_cliente: Iterable[str]) -> Union[Dict, str]:
    """Fusiona los datos nuevos con los anteriores. Devuelve los datos o el motivo del rechazo."""
    textos = list(textos_cliente)
    texto = _norm(" ".join(textos))
    digitos = re.sub(r"[\s.-]", "", " ".join(textos))
    datos = dict(anterior or {})
    for campo in OBLIGATORIOS + OPCIONALES:
        valor = args.get(campo)
        if valor in (None, ""):
            continue
        valor = str(valor).strip()[:60]
        if campo == "dni":
            valor = re.sub(r"\D", "", valor)
            if not _DNI.fullmatch(valor) or valor not in digitos:
                return "El DNI debe tener 8 dígitos y estar en los mensajes del cliente. No lo supongas."
        elif campo == "celular":
            valor = re.sub(r"\D", "", valor)[-9:]
            if not _CELULAR.fullmatch(valor) or valor not in digitos:
                return "El celular debe tener 9 dígitos (empieza con 9) y estar en los mensajes del cliente."
        elif not _en_textos(valor, texto):
            return f"El dato '{valor}' ({NOMBRES_CAMPOS[campo]}) no está en los mensajes del cliente. No lo supongas."
        datos[campo] = valor.title() if campo == "nombre_destinatario" else valor
    return datos


def faltantes(datos: Dict) -> List[str]:
    return [c for c in OBLIGATORIOS if not datos.get(c)]


def falta_segundo_apellido(datos: Dict) -> bool:
    """Nombre y un solo apellido: se puede pedir el segundo una vez, sin trabar la conversación."""
    nombre = datos.get("nombre_destinatario") or ""
    return 0 < len(nombre.split()) < 3 and not datos.get("pidio_segundo_apellido")


def describir(datos: Optional[Dict]) -> str:
    """'Destinatario Ana Pérez Ruiz · DNI 12345678 · Arequipa · Shalom (agencia Av. Ejército)' para el resumen."""
    if not datos:
        return ""
    partes = []
    if datos.get("nombre_destinatario"):
        partes.append(f"destinatario {datos['nombre_destinatario']}")
    if datos.get("dni"):
        partes.append(f"DNI {datos['dni']}")
    if datos.get("celular"):
        partes.append(f"cel. {datos['celular']}")
    if datos.get("destino"):
        partes.append(datos["destino"])
    if datos.get("empresa_transporte"):
        empresa = datos["empresa_transporte"]
        partes.append(empresa + (f" (agencia {datos['agencia']})" if datos.get("agencia") else ""))
    elif datos.get("agencia"):
        partes.append(f"agencia {datos['agencia']}")
    return " · ".join(partes)


def pendientes(datos: Optional[Dict]) -> List[str]:
    """Pendientes del envío para el asesor."""
    if not datos:
        return []
    salida = [f"Pedir {NOMBRES_CAMPOS[c]}" for c in faltantes(datos)]
    empresa = datos.get("empresa_transporte")
    if empresa and not es_shalom(empresa):
        salida.append(f"Coordinar las condiciones y la tarifa de {empresa} (no aplica la tarifa de Shalom)")
    elif datos.get("destino") and not faltantes(datos):
        salida.append("Coordinar el despacho a la agencia Shalom")
        if not datos.get("celular"):
            salida.append(f"Pedir {NOMBRES_CAMPOS['celular']} (Shalom lo exige)")
    return salida


def campos_para_llm(datos: Dict) -> Tuple[List[str], bool]:
    faltan = [NOMBRES_CAMPOS[c] for c in faltantes(datos)]
    if faltan and not datos.get("celular"):  # el flyer de Shalom lo pide; si no lo da, no traba el envío
        faltan.append(NOMBRES_CAMPOS["celular"])
    return faltan, falta_segundo_apellido(datos)
