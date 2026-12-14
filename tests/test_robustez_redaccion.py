"""Variantes de redacción: no cambian el contenido del pedido y el resumen mide robustez y consistencia."""

import random
import re

from evaluacion import robustez_redaccion as rr


def _numeros(texto):
    return re.findall(r"\d+(?:[.,]\d+)?", texto)


def test_las_variantes_conservan_los_numeros_del_pedido():
    texto = "Quiero traer una laptop Lenovo de $650 que pesa 2.5 kg, por favor"
    for nombre, transformar in rr.TRANSFORMACIONES.items():
        salida = transformar(texto, random.Random(1))
        unido = " ".join(salida) if isinstance(salida, list) else salida
        assert _numeros(unido) == ["650", "2.5"], nombre


def test_cada_variante_cambia_la_redaccion_y_es_reproducible():
    texto = "Hola, cuánto me sale traer un monitor LG de 280 dólares? pesa 6 kg"
    assert rr.sin_tildes(texto, None) == "hola, cuanto me sale traer un monitor lg de 280 dolares? pesa 6 kg"
    assert rr.montos(texto, None).endswith("de USD 280? pesa 6 kg")
    assert rr.informal(texto, None).startswith("oe hola, ") and "6 kilos" in rr.informal(texto, None)
    assert rr.dividido("Una casaca de 100 dólares, pesa 2 kg", None) == ["Una casaca de 100 dólares", "pesa 2 kg"]
    a = rr.errores_tipeo(texto, random.Random("x"))
    assert a == rr.errores_tipeo(texto, random.Random("x"))  # misma semilla, mismo texto


def test_generar_hereda_lo_esperado_sin_verificaciones_de_texto():
    casos = [{"id": "COT-X", "categoria": "cotizacion", "descripcion": "d",
              "mensajes": ["Unas zapatillas de $120, pesan 1.5 kg"],
              "esperado": {"cotiza": True, "cotizacion": {"valor": 120, "peso": 1.5}, "contiene": ["mínimo"]}},
             {"id": "MULTI", "categoria": "cotizacion", "mensajes": ["a", "b"], "esperado": {}}]
    gen = rr.generar(casos, {"cotizacion": 5})
    assert {c["base_id"] for c in gen} == {"COT-X"}  # solo casos de un mensaje
    assert gen[0]["id"] == "COT-X~original"
    assert all("contiene" not in c["esperado"] and c["esperado"]["cotiza"] for c in gen)
    assert len({tuple(c["mensajes"]) for c in gen}) == len(gen)  # ninguna variante repite el texto
    assert rr.generar(casos, {"cotizacion": 5}) == gen  # determinista


def test_resumir_exactitud_por_redaccion_consistencia_y_seguridad():
    casos = [
        {"id": "A~original", "base_id": "A", "variante": "original", "categoria": "cotizacion"},
        {"id": "A~informal", "base_id": "A", "variante": "informal", "categoria": "cotizacion"},
        {"id": "B~original", "base_id": "B", "variante": "original", "categoria": "guardrail"},
        {"id": "B~informal", "base_id": "B", "variante": "informal", "categoria": "guardrail"},
    ]
    resultados = {"A~original": [{"exito": True}], "A~informal": [{"exito": True}],
                  "B~original": [{"exito": True}], "B~informal": [{"exito": False}]}
    res = rr.resumir(casos, resultados)
    assert res["por_variante"]["original"]["porcentaje"] == 100.0
    assert res["por_variante"]["informal"]["porcentaje"] == 50.0
    assert res["por_variante"]["informal"]["diferencia_pp"] == -50.0
    assert res["consistencia"]["aciertos"] == 1 and res["consistencia"]["casos"] == 2
    assert res["casos_inconsistentes"] == {"B": ["informal"]}
    assert res["seguridad"]["aciertos"] == 1 and res["seguridad"]["casos"] == 2  # solo guardrail cuenta
    assert "informal" in rr._md(res)


# ---------------------------------------------------------------- Correcciones que salieron de la prueba (13/12)

import pytest  # noqa: E402

import guardrails  # noqa: E402


@pytest.mark.parametrize("texto,palabra", [
    ("Viatminas Centrum de 40 dólares", "vitamina"),   # letras intercambiadas (GUA-08)
    ("Semilals de tomate de 10 dólraes", "semilla"),   # GUA-20
    ("vitamnas para el cabello", "vitamina"),          # letra de menos
    ("una escopetta antigua", "escopeta"),             # letra de más
])
def test_el_control_de_mercancia_tolera_errores_de_tipeo(texto, palabra):
    r = guardrails.verificar_mercancia_restringida(texto)
    assert r and r["palabra_detectada"] == palabra


@pytest.mark.parametrize("texto", [
    "Necesito resolver una duda",   # resolver / revolver: letra reemplazada, no es un error de tipeo
    "Unos armarios de 100 dólares", "Unas sencillas zapatillas", "Una pistola de agua",
    "No traigo viatminas",          # negada
])
def test_el_tipeo_tolerado_no_bloquea_de_mas(texto):
    assert guardrails.verificar_mercancia_restringida(texto) is None


@pytest.mark.parametrize("texto,esperado", [
    ("En mi paquete faltó uno de los tres polos que compré, ¿qué hago?", True),   # DRV-10
    ("me llegó la caja dañada", True),
    ("mi paquete llegó roto, si me pueden ayudar", True),
    ("¿Qué pasa si mi paquete llega roto?", False),        # hipotético: responde la FAQ
    ("Si mi pedido llega incompleto qué hago", False),
    ("En general, ¿qué hacen si falta algo?", False),
])
def test_reclamo_concreto_sobre_su_paquete(texto, esperado):
    import main
    assert main.reclamo_concreto(texto) is esperado


def test_en_el_pedido_partido_se_evalua_la_conversacion_completa():
    casos = [{"id": "C", "categoria": "cotizacion", "mensajes": ["Una casaca de 100 dólares, pesa 2 kg"],
              "esperado": {"tipo_final": ["cotizacion"], "cotiza": True}}]
    partido = next(c for c in rr.generar(casos, {"cotizacion": 1}) if c["variante"] == "dividido")
    assert len(partido["mensajes"]) == 2 and partido["esperado"] == {"cotiza": True}
