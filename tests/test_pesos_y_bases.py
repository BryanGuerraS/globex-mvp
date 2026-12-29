"""Regresiones del informe de Globix. Casos sintéticos sin servicios externos."""

import borrador
import main
from tests.test_ux import turno  # noqa: F401
from pricing_engine import GlobexPricingEngine
from validaciones import validar_datos_parciales, validar_productos


def test_el_peso_de_la_funda_no_se_aplica_al_equipo():
    mensaje = "iPhone 16, 2 unidades, Amazon, USD 600\nFunda para iPhone 16, 1 unidad, USD 100, 0,3 kg"
    pedido = {"productos": [
        {"producto": "iPhone 16", "tienda": "Amazon", "cantidad": 2, "precio_unitario_usd": 600},
        {"producto": "Funda para iPhone 16", "precio_unitario_usd": 100, "peso_kg": 0.3},
    ]}
    items, total = validar_productos(pedido, [mensaje])
    assert [(p["peso_kg"], p["origen_peso"]) for p in items] == [(0.68, "catalogo"), (0.3, "cliente")]
    resultado = GlobexPricingEngine.calcular_pedido(items, total)
    assert (resultado["peso_kg"], resultado["valor_producto"], resultado["tax_tienda"]) == (0.98, 700, 7)


def test_onzas_por_unidad_no_cambian_la_base_del_precio():
    pedido = {"productos": [{"producto": "Celular", "cantidad": 2, "precio_unitario_usd": 600}]}
    (linea,), _ = validar_productos(pedido, ["Celular, 2 unidades, USD 600, 10 oz por unidad"])
    assert (linea["precio_unitario"], linea["peso_kg"]) == (300, 0.567)


def test_precio_posterior_conserva_el_pedido_y_respeta_el_tope_al_centavo():
    def datos(texto, bruto):
        productos, total = validar_datos_parciales({"productos": [bruto]}, [texto])
        return borrador.construir(productos, [bruto], total, textos=[texto])

    previo = datos("Celular, 3 unidades, Amazon", {"producto": "Celular", "cantidad": 3, "tienda": "Amazon"})
    precio = datos("USD 600 por unidad", {"precio_unitario_usd": 600})
    completa = borrador.fusionar(previo, precio)
    linea = completa["lineas"][0]
    assert (linea["precio_unitario_usd"], linea["peso_kg"], linea["tax"]["estado"]) == (600, 1.08, "tax_free")
    assert not completa["pendientes"]
    productos, _ = validar_productos({"productos": [
        {"producto": "Celular", "cantidad": 3, "tienda": "Amazon", "precio_unitario_usd": 2000}
    ]}, ["Celular, 3 unidades, Amazon, USD 2,000 en total"])
    assert not GlobexPricingEngine.requiere_asesor_pedido(productos)
    assert GlobexPricingEngine.calcular_pedido(productos)["boleta"] == 2000


def test_pedidos_separados_y_correccion_sobre_el_tope(turno):  # noqa: F811
    """Dos filas con igual artículo y tienda, luego otra compra que requiere revisión."""
    chat = "PE.informe_tope"
    turno(chat, "Polo, 2 unidades, Amazon, USD 60 en total, 0,40 kg en total\n"
                "Polo, 1 unidad, Amazon, USD 15 en total, 0,25 kg por unidad", [])
    datos = borrador.leer(chat)
    assert [(l["cantidad"], l["precio_unitario_usd"], l["peso_kg"]) for l in datos["lineas"]] == [
        (2, 30, 0.40), (1, 15, 0.25)]
    turno(chat, "Nueva cotización", [])
    turno(chat, "iPhone 16, 2 unidades, Amazon, USD 600 por unidad", [])
    turno(chat, "Modificar 1", [])
    turno(chat, "iPhone 16, cantidad: 4", [])
    panel = next(c for c in main.api_obtener_chats(True) if c["chat_id"] == chat)
    assert panel["motivo_derivacion"] == "tope" and not panel["cotizacion_total"]
    assert [p["numero"] for p in panel["proformas_anteriores"]] == [1, 2]
    resumen = panel["resumen_caso"]
    assert "*Pedido vigente (sin recotizar):* iPhone 16 (Amazon) 4 × USD 600.00" in resumen
    assert "*Cotización 1:* Polo" in resumen and "total USD 93.00" in resumen
    assert "*Cotización 2:* total USD 1,506.00 (antes de la corrección)" in resumen
    assert main.api_descargar_pdf(chat).status_code == 404
    assert main.api_descargar_pdf(chat, numero=2).status_code == 200


def test_nueva_cotizacion_ignora_medidas_del_historial_anterior():
    historial = ["Celular, 1 unidad, Amazon, USD 90 en total, 0,80 kg en total",
                 "Nueva cotización", "Casaca, 1 unidad, USD 80 en total"]
    (casaca,), _ = validar_productos({"productos": [{"producto": "Casaca", "precio_unitario_usd": 80}]}, historial)
    assert casaca["peso_kg"] == 1.2 and casaca["origen_peso"] == "catalogo"
    assert casaca["tax"] is None and not casaca["tax_free"]
