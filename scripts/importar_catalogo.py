"""Importa las hojas Productos y Familias del Excel de Globex a conocimiento/.

Uso: python scripts/importar_catalogo.py ruta/Globex_Productos_y_Familias.xlsx
Solo el importador necesita openpyxl. El bot lee los CSV al arrancar.
"""

import argparse
import csv
from math import isfinite
from pathlib import Path

from openpyxl import load_workbook


DESTINO = Path(__file__).resolve().parents[1] / "conocimiento"

# El Excel original no incluye estas cuatro referencias del catálogo de Globix.
# Si se incorporan al libro, el valor de la hoja prevalecerá.
ANTERIORES = {
    "AirPods Pro": 0.25,
    "MacBook Air M2": 2.10,
    "Nintendo Switch OLED": 1.50,
    "PlayStation 5": 6.50,
}


def leer_hoja(hoja):
    filas = {}
    for numero, (nombre, peso) in enumerate(
        hoja.iter_rows(min_row=2, max_col=2, values_only=True), start=2
    ):
        if nombre is None and peso is None:
            continue
        if not isinstance(nombre, str) or not nombre.strip():
            raise ValueError(f"{hoja.title}, fila {numero}: falta el nombre")
        if type(peso) not in (int, float) or not isfinite(peso) or peso <= 0:
            raise ValueError(f"{hoja.title}, fila {numero}: peso inválido para {nombre}")
        clave = nombre.strip().casefold()
        if clave in filas:
            raise ValueError(f"{hoja.title}, fila {numero}: nombre repetido {nombre}")
        filas[clave] = (nombre.strip(), peso)
    if not filas:
        raise ValueError(f"La hoja {hoja.title} está vacía")
    return filas


def importar(archivo):
    libro = load_workbook(archivo, read_only=True, data_only=True)
    try:
        productos = leer_hoja(libro["Productos"])
        familias = leer_hoja(libro["Familias"])
    finally:
        libro.close()

    for nombre, peso in ANTERIORES.items():
        productos.setdefault(nombre.casefold(), (nombre, peso))

    for tipo, filas in (("productos", productos), ("familias", familias)):
        ruta = DESTINO / f"pesos_{tipo}.csv"
        with ruta.open("w", encoding="utf-8-sig", newline="") as salida:
            escritor = csv.writer(salida, lineterminator="\n")
            escritor.writerow(("nombre", "peso_kg"))
            escritor.writerows(filas[clave] for clave in sorted(filas))
        print(f"{ruta.name}: {len(filas)} referencias")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("excel", type=Path)
    importar(parser.parse_args().excel)
