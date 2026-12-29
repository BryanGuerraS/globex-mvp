"""Pesos de referencia por unidad, par o presentación del catálogo de Globex.

Los CSV se importan desde el Excel con scripts/importar_catalogo.py y se leen
una vez al arrancar. El peso indicado por el cliente se gestiona en main.py.
"""

import csv
import re
import unicodedata
from pathlib import Path
from typing import Dict, Optional


_BASE = Path(__file__).resolve().parent / "conocimiento"
_PESO_SIN_REFERENCIA = 1.0


def _clave(texto: str) -> str:
    texto = unicodedata.normalize("NFD", texto.casefold())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    # Conservar modelos Plus, decimales de pantallas y variantes como 16e y S24.
    texto = texto.replace("+", " plus ").replace("×", "x")
    texto = re.sub(r"(?<=\d),(?=\d)", ".", texto)
    texto = re.sub(r"\b(iphone|ipad|airpods|macbook)(?=\d)", r"\1 ", texto)
    texto = texto.replace("promax", "pro max")
    texto = re.sub(r"(?<=\d)(pro|max|plus|ultra|mini|mm|ml|cm)\b", r" \1", texto)
    return " ".join(re.findall(r"[a-z0-9]+(?:\.\d+)*", texto))


def _cargar(tipo: str) -> Dict:
    referencias = {}
    with (_BASE / f"pesos_{tipo}.csv").open(encoding="utf-8-sig", newline="") as archivo:
        for fila in csv.DictReader(archivo):
            nombre = fila["nombre"]
            datos = {"producto": nombre, "peso_kg": float(fila["peso_kg"])}
            if "Validar con asesor" in nombre or _clave(nombre).startswith(
                ("colageno ", "creatina ", "proteina ", "vitamina ", "omega 3 ", "coricidin ")
            ):
                datos["validar_con_asesor"] = True
            # Mantener la presentación en la respuesta, aunque el cliente la omita.
            if tipo == "familias":
                nombre = nombre.split(" · ")[0].split(" (")[0]
            referencias[_clave(nombre)] = datos
    return referencias


PRODUCT_CATALOG = _cargar("productos")
_FAMILIAS = _cargar("familias")

# Nombres alternativos sin duplicar pesos. No acortar, por ejemplo, S24 Ultra a S24.
_ALIAS = {
    "celular": ("iphone", "smartphone", "telefono movil", "telefono celular", "movil"),
    "laptop": ("notebook", "macbook", "computadora portatil"),
    "tablet": ("ipad", "galaxy tab", "samsung tab"),
    "reloj inteligente": ("smartwatch", "apple watch"),
    "audifonos inalambricos pequenos": ("airpods", "audifonos inalambricos", "earbuds"),
    "audifonos de diadema": ("airpods max",),
    "zapatillas": ("zapatilla", "sneakers"),
    "zapatos": ("zapato",),
    "consola de sobremesa": ("playstation", "xbox"),
    "consola portatil": ("nintendo switch",),
    "protector de pantalla": ("mica de pantalla", "vidrio templado"),
    "colageno en polvo": ("colageno",),
    "proteina en polvo": ("proteina",),
    "suplemento en capsulas": ("suplemento", "omega 3"),
    "vitaminas": ("vitamina",),
}


def _indexar_modelos(catalogo: Dict) -> Dict:
    modelos = dict(catalogo)
    for clave, datos in catalogo.items():
        if clave.startswith("samsung galaxy "):
            modelo = clave.removeprefix("samsung galaxy ")
            for prefijo in ("galaxy ", "samsung ", ""):
                modelos.setdefault(prefijo + modelo, datos)
    return modelos


_MODELOS = _indexar_modelos(PRODUCT_CATALOG)
_GALAXY_TAB = {k: v for k, v in _MODELOS.items() if "tab" in k.split()}
_FAMILIAS.update({
    alias: _FAMILIAS[clave]
    for clave, formas in _ALIAS.items() if clave in _FAMILIAS
    for alias in formas if alias not in _FAMILIAS
})

# Reconocer plurales solo si la forma singular existe en el catálogo.
_VOCABULARIO = {p for nombre in _FAMILIAS for p in nombre.split()} | {"case", "carcasa"}


def _singular(palabra: str) -> str:
    if palabra not in _VOCABULARIO:
        for sufijo in ("s", "es"):
            raiz = palabra.removesuffix(sufijo)
            if raiz in _VOCABULARIO:
                return raiz
    return palabra


def _coincidencia(consulta: str, indice: Dict) -> Optional[Dict]:
    """Busca frases completas dentro de la consulta, nunca al revés."""
    if consulta in indice:
        return indice[consulta]
    frase = f" {consulta} "
    mejor = max((k for k in indice if f" {k} " in frase), key=len, default=None)
    return indice.get(mejor)


def _familia_accesorio(consulta: str) -> Optional[str]:
    # El equipo al que se ajusta una funda, pantalla o cargador no es el artículo.
    accesorio = re.search(r"\b(funda|case|carcasa|estuche|cargador|pantalla|soporte|correa)\b", consulta)
    if not accesorio:
        return None
    tipo = accesorio.group()
    if tipo in ("funda", "case", "carcasa", "estuche"):
        tipo = "funda"
    resto = consulta[accesorio.end():]
    if tipo == "pantalla" and re.search(r"\b(protector|mica|vidrio)\b", consulta):
        return "protector de pantalla"
    if tipo == "correa" and re.search(r"\b(apple watch|reloj|smartwatch)\b", resto):
        return "correa de reloj"
    for equipo, patron in (
        ("tablet", r"\b(tablet|ipad|galaxy tab|samsung tab)\b"),
        ("laptop", r"\b(laptop|macbook|notebook)\b"),
        ("celular", r"\b(celular|iphone|smartphone|galaxy|telefono|s\d{1,2})\b"),
    ):
        if re.search(patron, resto):
            if tipo == "pantalla":
                return "pantalla de repuesto para " + equipo
            if tipo == "soporte":
                return "soporte para " + equipo
            return f"{tipo} de {equipo}"
    return None


def buscar_peso_producto(nombre_consulta: str) -> Optional[Dict]:
    """Devuelve un peso unitario estimado. La admisión se determina por separado."""
    consulta = _clave(nombre_consulta or "")
    if not re.search("[a-z]", consulta) or consulta in {"none", "null", "producto", "sin especificar"}:
        return None

    producto = _MODELOS.get(consulta)
    if producto:
        return _resultado(producto, "producto")

    frase = " ".join(_singular(p) for p in consulta.split())
    accesorio = _familia_accesorio(frase)
    if accesorio:
        # Si falta esta clase de accesorio, no usar el peso del equipo.
        familia = _FAMILIAS.get(accesorio)
    else:
        # Una tablet Galaxy Tab S10 no debe heredar el peso del celular S10.
        modelos = _GALAXY_TAB if "tab" in consulta.split() else _MODELOS
        producto = _coincidencia(consulta, modelos)
        if producto:
            return _resultado(producto, "producto")
        familia = _coincidencia(frase, _FAMILIAS)

    if familia:
        return _resultado(familia, "familia")
    return _resultado({"producto": nombre_consulta.strip(), "peso_kg": _PESO_SIN_REFERENCIA}, "general")


def _resultado(datos: Dict, origen: str) -> Dict:
    return {
        **datos,
        "encontrado": True,
        "origen": origen,
        "estimado": True,
        "descripcion": f"{datos['producto']} (peso estimado por unidad o presentación)",
    }
