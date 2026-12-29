"""Editar la cotización por WhatsApp (documento "Mejoras para cotizar por WhatsApp", Miguel, 21/12/2026)."""

import pytest

import borrador
import edicion_pedido as ed
import main
from tests.test_tool_calling import _respuesta, _tool_call
from tests.test_ux import _boton, _ids_botones, _interactivos, _payload, _post_firmado, _textos, turno, webhook  # noqa: F401

NIKE = {"producto": "Camiseta Nike", "tienda": "Nike", "precio_unitario_usd": 30, "cantidad": 2, "peso_kg": 0.8,
        "tax_tienda_usd": 20}
SONY = {"producto": "Audífonos Sony", "tienda": "Amazon", "precio_unitario_usd": 120, "cantidad": 1, "peso_kg": 0.25,
        "sin_tax": True}
APPLE = {"producto": "Audífonos Apple", "tienda": "Amazon", "precio_unitario_usd": 100, "cantidad": 2, "peso_kg": 0.6}
PEDIDO = ("Camiseta Nike, 2 unidades, Nike, USD 30 por unidad, 0,4 kg por unidad, TAX total USD 20\n"
          "Audífonos Sony, 1 unidad, Amazon, USD 120 en total, 0,25 kg, sin TAX")


def _llama(nombre, args, id_="t1"):
    return _respuesta(tool_calls=[_tool_call(id_, nombre, args)])


@pytest.fixture
def cotizado(turno):  # noqa: F811
    """Chat con el pedido del documento ya cotizado (Nike y Sony; con `apple`, los tres)."""
    def preparar(chat, apple=False):
        turno(chat, PEDIDO, [_llama("calcular_cotizacion", {"productos": [NIKE, SONY]})])
        if apple:
            turno(chat, "agrega Audífonos Apple, Amazon, 2 unidades, USD 100 y 0,3 kg por unidad",
                  [_llama("calcular_cotizacion", {"productos": [APPLE]})])
        return lambda texto, respuestas=(): turno(chat, texto, list(respuestas))
    return preparar


def _lineas(chat):
    return {l["producto"]: l for l in borrador.leer(chat)["lineas"]}


def _cuerpos(enviados):
    return _textos(enviados) + [p["interactive"]["body"]["text"] for p in _interactivos(enviados)]


# ---------- 1 y 3: ejemplo del formato y menú de cuatro opciones ----------

def test_el_ejemplo_del_formato_se_cotiza_bien(cotizado):
    cotizado("PE.ed1")
    l = _lineas("PE.ed1")
    assert l["Camiseta Nike"]["peso_kg"] == 0.8 and l["Camiseta Nike"]["tax"] == {"estado": "confirmado", "monto_usd": 20.0}
    assert (l["Camiseta Nike"]["base_precio"], l["Camiseta Nike"]["base_peso"]) == ("unidad", "unidad")
    assert l["Audífonos Sony"]["tax"]["estado"] == "tax_free"
    # 60 + 20 + 120 = 200 -> tributos 48; peso 1.05 kg -> 9.45 + 9
    assert main.obtener_chat("PE.ed1")["cotizacion_total"] == pytest.approx(266.45)


def test_peso_por_unidad_aunque_el_llm_pase_el_de_una(turno):  # noqa: F811
    turno("PE.ed2", PEDIDO, [_llama("calcular_cotizacion", {"productos": [{**NIKE, "peso_kg": 0.4}, SONY]})])
    assert _lineas("PE.ed2")["Camiseta Nike"]["peso_kg"] == 0.8


@pytest.mark.parametrize("texto, opcion", [
    ("1", "modificar"), ("2.", "cotizar_otro"), ("la opción 3", "datos_miami"), ("4", "asesor"), ("5", None),
    ("Agregar más productos", "agregar"), ("Modificar cotización", "modificar"),
    ("Nueva cotización", "cotizar_otro"), ("cotizar otro", "cotizar_otro"),
    ("Continuar la compra", "continuar_compra"), ("4. Continuar con la compra", "continuar_compra"),
    ("hablar con un asesor por favor", "asesor"), ("Almacén en Miami", "datos_miami"), ("2 kg", None), ("quiero 2 camisetas", None),
])
def test_opcion_por_numero_o_nombre(texto, opcion):
    orden = [i for i, _ in main.BOTONES_POST_COTIZACION]
    assert ed.opcion_escrita(texto, orden, acepta_numero=True) == opcion


@pytest.mark.parametrize("texto, si, no", [
    ("si", 1, 0), ("siii", 1, 0), ("ya", 1, 0), ("sí, claro", 1, 0), ("ok retíralo", 1, 0), ("Sí, se mantiene", 1, 0),
    ("ok elimina el 2", 0, 0), ("sí pero cambia el precio", 0, 0), ("no", 0, 1), ("nooo", 0, 1), ("no lo retires", 0, 1),
    ("no entiendo", 0, 0), ("ya no", 0, 0), ("es de Amazon", 0, 0),
])
def test_si_y_no_solo_cuando_son_la_respuesta_completa(texto, si, no):
    assert (ed.es_si(texto), ed.es_no(texto)) == (bool(si), bool(no))


@pytest.mark.parametrize("texto, orden", [
    ("elimíname el 3", ("eliminar", [2])), ("quita la camiseta", ("eliminar", [0])), ("Eliminar 3 y 1", ("eliminar", [2, 0])),
    ("quiero modificar el 1", ("modificar", [0])), ("modificar", ("modificar", [])), ("eliminar 9", ("eliminar", None)),
    ("ya no quiero la camiseta", ("eliminar", [0])), ("ya no quiero", None), ("no quiero pagar tanto", None),
    ("quitar audífonos", None), ("eliminar 2 camisetas", None), ("cambia la camiseta a 5", None),  # los ve el LLM
])
def test_ordenes_directas(texto, orden):
    lineas = [{"id": f"P{i}", "producto": p} for i, p in enumerate(("Camiseta Nike", "Audífonos Sony", "Audífonos Apple"), 1)]
    assert ed.instruccion(texto, lineas) == orden


def test_un_numero_solo_es_opcion_si_acaba_de_ver_el_menu(cotizado):
    correr = cotizado("PE.ed3")
    assert main.opcion_del_mensaje("PE.ed3", "1") == "modificar"
    _, enviados = correr("3")  # sin LLM
    assert len(_imagenes(enviados)) == 1
    orden = ["modificar", "cotizar_otro", "datos_miami", "asesor"]
    assert _ids_botones(_interactivos(enviados)[-1]) == orden
    assert [main.opcion_del_mensaje("PE.ed3", str(i)) for i in range(1, 5)] == orden
    main.registrar_mensaje_saliente("PE.ed3", "bot", "¿Cuántas unidades son?", None)
    assert main.opcion_del_mensaje("PE.ed3", "1") is None


def test_el_menu_va_numerado_y_en_lista(cotizado):
    cotizado("PE.ed4")
    menu = main.interactivo_menu("Total. ¿Qué deseas hacer ahora?", main.BOTONES_POST_COTIZACION)
    assert "1. Modificar cotización" in menu["body"]["text"]
    assert "3. Datos del almacén en Miami" in menu["body"]["text"]
    filas = menu["action"]["sections"][0]["rows"]
    assert [f["id"] for f in filas] == ["modificar", "cotizar_otro", "datos_miami", "asesor"]
    assert filas[2]["title"] == "Almacén en Miami"


# ---------- 4: agregar ----------

def test_agregar_conserva_los_productos_y_sus_datos(cotizado, webhook):  # noqa: F811
    chat = "51900000901"
    correr = cotizado(chat)
    antes = _lineas(chat)
    cliente, _, enviados = webhook
    _post_firmado(cliente, _payload(chat, "wamid.ag1", _boton("agregar", "Agregar más productos")))
    assert _textos(enviados)[-1] == main.TEXTO_FORMATO_AGREGAR
    assert "tax" not in main.TEXTO_FORMATO_AGREGAR.lower()
    # El LLM pasa solo el nuevo: los otros siguen iguales, con su TAX de USD 20
    _, env = correr("Audífonos Apple, 2 unidades, Amazon, USD 100 por unidad, 0,3 kg por unidad",
                    [_llama("calcular_cotizacion", {"productos": [APPLE]})])
    l = _lineas(chat)
    assert list(l) == ["Camiseta Nike", "Audífonos Sony", "Audífonos Apple"]
    assert l["Camiseta Nike"] == antes["Camiseta Nike"] and l["Audífonos Sony"] == antes["Audífonos Sony"]
    (imagen,) = [p for p in env if p.get("type") == "image"]
    assert "Agregué Audífonos Apple, 2 unidades, Amazon" in imagen["image"]["caption"]
    assert main.contar_emojis(imagen["image"]["caption"]) <= main.MAX_EMOJIS_POR_MENSAJE
    assert _ids_botones(_interactivos(env)[-1])[-1] == "asesor"
    assert all("tax free" not in t.lower() for t in _cuerpos(env) + _imagenes(env))


def test_agregar_aunque_el_llm_repita_los_anteriores_con_errores(cotizado):
    correr = cotizado("PE.ed5")
    correr("agrega también Audífonos Apple, Amazon, 2 unidades, USD 100 y 0,3 kg por unidad",
           [_llama("calcular_cotizacion", {"productos": [{**NIKE, "tax_tienda_usd": None}, SONY, APPLE]})])
    assert _lineas("PE.ed5")["Camiseta Nike"]["tax"]["monto_usd"] == 20.0 and len(_lineas("PE.ed5")) == 3


@pytest.mark.parametrize("respuesta, cantidad", [("Sí", 4), ("agregar 2 más", 4), ("dejar 2 en total", 2)])
def test_agregar_uno_que_ya_esta_pregunta_una_vez(cotizado, respuesta, cantidad):
    chat = f"PE.dup{respuesta[:3]}{cantidad}"
    correr = cotizado(chat)
    main.borrador.fijar(chat, edicion={"modo": "agregar", "respaldo": {
        k: borrador.leer(chat).get(k) for k in ("lineas", "peso_total_kg", "ultima_cotizacion", "pendientes")}})
    _, env = correr("Camiseta Nike, 2 unidades, Nike, USD 30 por unidad, 0,4 kg por unidad, TAX total USD 20",
                    [_llama("calcular_cotizacion", {"productos": [NIKE]})])
    assert "¿Quieres agregar 2 más o dejar 2 en total?" in _cuerpos(env)[-1]
    correr(respuesta)
    assert _lineas(chat)["Camiseta Nike"]["cantidad"] == cantidad
    assert _lineas(chat)["Camiseta Nike"]["tax"]["monto_usd"] == 10.0 * cantidad
    assert len(borrador.leer(chat)["lineas"]) == 2


def test_agregar_un_prohibido_deja_la_cotizacion_como_estaba(cotizado):
    correr = cotizado("PE.ed6")
    antes = borrador.leer("PE.ed6")
    main._AGREGA_EXPLICITO.search("agrega")
    correr("agrega un producto más: USD 50, 1 kg, Amazon", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "vape", "tienda": "Amazon", "precio_unitario_usd": 50, "peso_kg": 1}]})])
    despues = borrador.leer("PE.ed6")
    assert despues["lineas"] == antes["lineas"] and borrador.cotizado(despues) and not despues["edicion"]


# ---------- 5: modificar ----------

def test_menu_de_un_articulo_con_dos_unidades_y_cancelacion(turno, webhook):  # noqa: F811
    chat = "PE.ed_iphone"
    turno(chat, "iPhone 16, 2 unidades, Amazon, USD 1,200 en total", [
        _llama("calcular_cotizacion", {"productos": [
            {"producto": "iPhone 16", "cantidad": 2, "tienda": "Amazon", "precio_unitario_usd": 600}]})])
    antes = borrador.leer(chat)
    cliente, _, enviados = webhook
    _post_firmado(cliente, _payload(chat, "wamid.ed_iphone", _boton("modificar", "Modificar cotización")))
    assert _textos(enviados)[-1] == (
        "¡Claro! 😊 Este es el artículo de tu cotización actual.\n\n"
        "1. iPhone 16, 2 unidades, Amazon\n\n"
        "¿Qué te gustaría cambiar?\n\n"
        "*Puedes escribir:*\n"
        "• «Modificar 1»\n• «Eliminar 1»\n• «Agregar más productos»\n• «Cancelar»"
    )
    _, env = turno(chat, "Cancelar", [])
    despues = borrador.leer(chat)
    assert not despues["edicion"] and despues["lineas"] == antes["lineas"]
    assert despues["ultima_cotizacion"] == antes["ultima_cotizacion"]
    assert main.TEXTO_CAMBIO_CANCELADO in _cuerpos(env)[-1] and "USD 1,506.00" in _cuerpos(env)[-1]


def test_modificar_muestra_la_lista_y_luego_los_elegidos(cotizado, webhook):  # noqa: F811
    chat = "PE.ed_tres"
    correr = cotizado(chat)
    correr("Agregar más productos")
    correr("Audífonos Apple, 2 unidades, Amazon, USD 100 por unidad, 0,3 kg por unidad",
           [_llama("calcular_cotizacion", {"productos": [APPLE]})])
    cliente, _, enviados = webhook
    _post_firmado(cliente, _payload(chat, "wamid.mo1", _boton("modificar", "Modificar cotización")))
    texto = _textos(enviados)[-1]
    assert texto.startswith("¡Claro! 😊 Estos son los artículos de tu cotización actual.\n\n1. Camiseta Nike")
    assert "3. Audífonos Apple, 2 unidades, Amazon" in texto
    assert "Puedes elegir uno o varios artículos." in texto
    assert texto.endswith(
        "*Puedes escribir:*\n"
        "• «Modificar 1 y 2»\n• «Eliminar 1 y 2»\n• «Agregar más productos»\n• «Cancelar»"
    )
    _, env = correr("Modificar 1 y 2")
    (texto,) = _cuerpos(env)
    assert "escribe un producto a modificar por línea" in texto
    assert "*1. Camiseta Nike*\nTienda: Nike\nCantidad: 2 unidades\nPrecio: USD 30.00 por unidad\nPeso: 0,80 kg en total" in texto
    assert "*2. Audífonos Sony*\nTienda: Amazon\nCantidad: 1 unidad\nPrecio: USD 120.00\nPeso: 0,25 kg" in texto
    assert "tax free" not in texto.lower() and "Apple" not in texto
    _, env = correr("no entiendo")
    assert "un producto por línea" in _cuerpos(env)[-1]


def test_solo_modificar_muestra_la_lista_y_luego_el_detalle(cotizado):
    correr = cotizado("PE.ed7")
    _, env = correr("Modificar")
    assert "1. Camiseta Nike, 2 unidades, Nike" in _cuerpos(env)[-1]
    assert "• «Modificar 1 y 2»\n• «Eliminar 1 y 2»" in _cuerpos(env)[-1]
    _, env = correr("el 2")
    assert "*2. Audífonos Sony*" in _cuerpos(env)[-1] and "Camiseta Nike" not in _cuerpos(env)[-1]


def test_modificar_dos_a_la_vez_como_en_el_documento(cotizado):
    """Cinco camisetas: USD 150 y 2.25 kg; Sony USD 115 y 0.30 kg; Apple sin cambios; el TAX se confirma."""
    correr = cotizado("PE.ed8", apple=True)
    apple = _lineas("PE.ed8")["Audífonos Apple"]
    correr("Modificar 1 y 2")
    _, env = correr("Camiseta Nike, cantidad: 5, peso: 0,45 kg por unidad\nAudífonos Sony, precio: USD 115, peso: 0,30 kg",
                    [_llama("editar_pedido", {"cambios": [
                        {"numero": 1, "cantidad": 5, "peso_kg": 0.45, "peso_es": "unidad"},
                        {"numero": 2, "precio_usd": 115, "peso_kg": 0.30}]})])
    assert _cuerpos(env) == ["¿El TAX de Camiseta Nike (5 unidades) sigue siendo USD 20.00 en total?"]
    assert _lineas("PE.ed8")["Camiseta Nike"]["cantidad"] == 2  # nada cambia hasta confirmar
    _, env = correr("Sí")
    l = _lineas("PE.ed8")
    nike, sony = l["Camiseta Nike"], l["Audífonos Sony"]
    assert nike["precio_unitario_usd"] * nike["cantidad"] == 150 and nike["peso_kg"] == 2.25
    assert (sony["precio_unitario_usd"], sony["peso_kg"]) == (115, 0.30) and l["Audífonos Apple"] == apple
    assert len([p for p in env if p.get("type") == "image"]) == 1  # una sola cotización actualizada
    # 150 + 20 + 115 + 200 = 485; tributos 116.40; 3.15 kg -> 28.35 + 9
    assert main.obtener_chat("PE.ed8")["cotizacion_total"] == pytest.approx(638.75)


@pytest.mark.parametrize("respuestas, tax", [
    (["ahora es USD 45"], {"estado": "confirmado", "monto_usd": 45.0}),
    (["No", "50 dólares"], {"estado": "confirmado", "monto_usd": 50.0}),
    (["No", "no lo sé"], {"estado": "desconocido", "monto_usd": None}),
])
def test_si_el_tax_cambio_lo_toma_o_lo_estima(cotizado, respuestas, tax):
    chat = f"PE.tax{len(respuestas)}{tax['monto_usd']}"
    correr = cotizado(chat)
    correr("que sean 5 camisetas", [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 5}]})])
    for r in respuestas:
        correr(r)
    nike = _lineas(chat)["Camiseta Nike"]
    assert nike["tax"] == tax and nike["cantidad"] == 5 and nike["peso_kg"] == 2.0


def test_editar_cantidad_conserva_precio_unitario_y_peso_total(turno):  # noqa: F811
    turno("PE.ed9", "3 polos de Zara, USD 60 en total, 0.9 kg en total", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "polos", "tienda": "Zara", "precio_unitario_usd": 20, "cantidad": 3, "peso_kg": 0.9}]})])
    linea = _lineas("PE.ed9")["polos"]
    assert (linea["base_precio"], linea["base_peso"]) == ("total", "total")
    _, env = turno("PE.ed9", "ahora son 4", [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 4}]})])
    linea = _lineas("PE.ed9")["polos"]
    assert (linea["cantidad"], linea["precio_unitario_usd"], linea["peso_kg"]) == (4, 20, 0.9)
    assert len(_imagenes(env)) == 1 and main.obtener_chat("PE.ed9")["cotizacion_total"] == pytest.approx(103.6)


def test_cambiar_de_tienda_recalcula_solo_su_tax(turno):  # noqa: F811
    turno("PE.ed10", "Una tablet de Target, USD 100, 0.5 kg, TAX USD 8 y una mochila de Zara, USD 50, 1 kg, TAX USD 4",
          [_llama("calcular_cotizacion", {"productos": [
              {"producto": "tablet", "tienda": "Target", "precio_unitario_usd": 100, "peso_kg": 0.5, "tax_tienda_usd": 8},
              {"producto": "mochila", "tienda": "Zara", "precio_unitario_usd": 50, "peso_kg": 1, "tax_tienda_usd": 4}]})])
    _, env = turno("PE.ed10", "la tablet la compro en Amazon",
                   [_llama("editar_pedido", {"cambios": [{"numero": 1, "tienda": "Amazon"}]})])
    l = _lineas("PE.ed10")
    assert l["tablet"]["tax"] == {"estado": "tax_free", "monto_usd": 0.0} and l["mochila"]["tax"]["monto_usd"] == 4.0
    assert [p for p in env if p.get("type") == "image"]


def test_datos_repetidos_por_el_llm_no_cuentan_como_cambio(turno):  # noqa: F811
    """CAM-26: con "mejor la compro en Amazon" el LLM repetía el precio y el TAX, y el cambio se rechazaba."""
    turno("PE.ed24", "Una tablet de Target, USD 300, 0.6 kg, TAX USD 21", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "tablet", "tienda": "Target", "precio_unitario_usd": 300, "peso_kg": 0.6, "tax_tienda_usd": 21}]})])
    turno("PE.ed24", "mejor la compro en Amazon", [_llama("editar_pedido", {"cambios": [
        {"numero": 1, "accion": "modificar", "producto": "tablet", "tienda": "Amazon", "cantidad": 1,
         "precio_usd": 300, "peso_kg": 0.6, "tax_usd": 21}]})])
    assert main.obtener_chat("PE.ed24")["cotizacion_total"] == pytest.approx(390.0)


def test_corregir_con_la_lista_completa_usa_las_mismas_reglas(cotizado):
    """Si el LLM corrige con calcular_cotizacion, el TAX dicho también se confirma y el resto no se toca."""
    correr = cotizado("PE.ed26")
    _, env = correr("mejor que sean 5 camisetas", [_llama("calcular_cotizacion", {"productos": [
        {**NIKE, "cantidad": 5, "peso_kg": 2.0}, SONY]})])
    assert _cuerpos(env) == ["¿El TAX de Camiseta Nike (5 unidades) sigue siendo USD 20.00 en total?"]
    correr("sí")
    assert _lineas("PE.ed26")["Camiseta Nike"]["peso_kg"] == 2.0


def test_corregir_la_tienda_con_datos_parciales_no_pierde_la_cotizacion(turno):  # noqa: F811
    """CAM-26: el LLM registró solo la tienda y Globix volvía a pedir el precio que ya tenía."""
    turno("PE.ed27", "Una tablet de Target, USD 300, 0.6 kg, TAX USD 21", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "tablet", "tienda": "Target", "precio_unitario_usd": 300, "peso_kg": 0.6, "tax_tienda_usd": 21}]})])
    turno("PE.ed27", "mejor la compro en Amazon", [_llama("registrar_datos_pedido", {"productos": [
        {"producto": None, "tienda": "Amazon", "precio_unitario_usd": None}]})])
    assert main.obtener_chat("PE.ed27")["cotizacion_total"] == pytest.approx(390.0)


def test_sin_peso_cotiza_con_el_catalogo_sin_derivar(turno):  # noqa: F811
    _, env = turno("PE.ed25", "Juego de ollas, 1 unidad, Target, USD 90", [_llama("registrar_datos_pedido", {"productos": [
        {"producto": "Juego de ollas", "tienda": "Target", "precio_unitario_usd": 90}]})])
    linea = _lineas("PE.ed25")["Juego de ollas"]
    assert (linea["peso_kg"], linea["origen_peso"]) == (7, "catalogo")
    assert len(_imagenes(env)) == 1 and main.esta_bot_activo("PE.ed25")


def test_dos_productos_con_el_mismo_nombre_piden_el_numero(turno):  # noqa: F811
    turno("PE.ed11", "Unos audífonos de Amazon de USD 40, 0.3 kg, otros audífonos de Best Buy de USD 70, 0.5 kg y una taza de Target de USD 10, 0.4 kg",
          [_llama("calcular_cotizacion", {"productos": [
              {"producto": "audífonos", "tienda": "Amazon", "precio_unitario_usd": 40, "peso_kg": 0.3},
              {"producto": "audífonos", "tienda": "Best Buy", "precio_unitario_usd": 70, "peso_kg": 0.5},
              {"producto": "taza", "tienda": "Target", "precio_unitario_usd": 10, "peso_kg": 0.4}]})])
    _, env = turno("PE.ed11", "los audífonos cuestan 45 y la taza 12", [_llama("editar_pedido", {"cambios": [
        {"numero": 1, "precio_usd": 45}, {"numero": 3, "precio_usd": 12}]})])
    assert "más de un producto con ese nombre" in _cuerpos(env)[-1]
    turno("PE.ed11", "el 2", [])
    assert [l["precio_unitario_usd"] for l in borrador.leer("PE.ed11")["lineas"]] == [40, 45, 12]


def test_cancelar_mantiene_la_cotizacion(cotizado):
    correr = cotizado("PE.ed12")
    antes = borrador.leer("PE.ed12")["lineas"]
    correr("que sean 5 camisetas", [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 5}]})])
    _, env = correr("Cancelar")
    assert borrador.leer("PE.ed12")["lineas"] == antes and not borrador.leer("PE.ed12")["edicion"]
    assert main.TEXTO_CAMBIO_CANCELADO in _cuerpos(env)[-1] and "USD 266.45" in _cuerpos(env)[-1]


def test_un_numero_que_no_dijo_el_cliente_se_rechaza(cotizado):
    correr = cotizado("PE.ed13")
    llm, _ = correr("ponle más peso", [_llama("editar_pedido", {"cambios": [{"numero": 1, "peso_kg": 3}]}),
                                      _respuesta(content="¿Cuánto pesa ahora en kg?")])
    assert "no aparece en el mensaje" in llm.llamadas[1][-1]["content"]
    assert _lineas("PE.ed13")["Camiseta Nike"]["peso_kg"] == 0.8


# ---------- 7: eliminar ----------

def test_eliminar_dos_desde_el_menu_pide_confirmacion_y_permite_cancelar(cotizado):
    chat = "PE.ed_eliminar_dos"
    correr = cotizado(chat)
    antes = borrador.leer(chat)
    _, menu = correr("Modificar cotización")
    assert "«Eliminar 1 y 2»" in _cuerpos(menu)[-1]
    _, env = correr("Eliminar 1 y 2")
    detalle = _cuerpos(env)[-1]
    assert "Camiseta Nike" in detalle and "Audífonos Sony" in detalle
    assert "Tu cotización quedaría vacía." in detalle
    assert _ids_botones(_interactivos(env)[-1]) == ["edit_si", "edit_no"]
    assert borrador.leer(chat)["lineas"] == antes["lineas"]
    correr("Cancelar")
    despues = borrador.leer(chat)
    assert not despues["edicion"] and despues["lineas"] == antes["lineas"]
    assert despues["ultima_cotizacion"] == antes["ultima_cotizacion"]


def test_eliminar_confirma_y_retira_con_todos_sus_datos(cotizado):
    correr = cotizado("PE.ed14", apple=True)
    _, env = correr("Eliminar 3")
    (texto,) = _cuerpos(env)
    assert "¿Estás seguro de que deseas eliminar este producto" in texto
    assert "*Audífonos Apple*\nTienda: Amazon\nCantidad: 2 unidades\nPrecio: USD 100.00 por unidad" in texto
    assert "Peso: 0,60 kg en total" in texto and "Los demás productos se mantendrán" in texto
    assert _ids_botones(_interactivos(env)[0]) == ["edit_si", "edit_no"]
    _, env = correr("Sí")
    assert list(_lineas("PE.ed14")) == ["Camiseta Nike", "Audífonos Sony"]
    assert main.obtener_chat("PE.ed14")["cotizacion_total"] == pytest.approx(266.45)
    assert "Retiré Audífonos Apple" in [p for p in env if p.get("type") == "image"][0]["image"]["caption"]


def test_eliminar_y_arrepentirse_conserva_todo(cotizado):
    correr = cotizado("PE.ed15", apple=True)
    correr("elimina los audífonos apple")
    _, env = correr("No, conservar")
    assert len(_lineas("PE.ed15")) == 3 and not [p for p in env if p.get("type") == "image"]
    assert "conservé tu pedido completo" in _cuerpos(env)[-1]


def test_quitar_una_unidad_ajusta_la_cantidad(cotizado):
    correr = cotizado("PE.ed16", apple=True)
    correr("quita una unidad de los Apple", [_llama("editar_pedido", {"cambios": [{"numero": 3, "sumar_unidades": -1}]})])
    apple = _lineas("PE.ed16")["Audífonos Apple"]
    assert apple["cantidad"] == 1 and apple["peso_kg"] == 0.3


def test_eliminar_todo_no_permite_recuperar_un_pedido_vacio(cotizado):
    correr = cotizado("PE.ed17")
    correr("Eliminar todo")
    _, env = correr("sí")
    assert _cuerpos(env) == [main.TEXTO_COTIZACION_VACIA] and borrador.leer("PE.ed17")["lineas"] == []
    assert _ids_botones(_interactivos(env)[0]) == ["cotizar"]
    assert not borrador.cotizaciones_emitidas(borrador.leer("PE.ed17"))
    _, intento = correr("¿Puedo modificar mi cotización anterior?")
    assert _cuerpos(intento) == [main.TEXTO_SIN_ANTERIORES]
    assert _ids_botones(_interactivos(intento)[0]) == ["cotizar"]


def test_vaciar_una_cotizacion_retomada_conserva_las_demas(turno):
    chat = "PE.qa_historial"
    for n, producto in enumerate(("Audífonos Sony", "Mochila", "Tablet")):
        if n:
            turno(chat, "Nueva cotización", [])
        turno(chat, f"{producto}, 1 unidad, Amazon, USD 100 en total, 0,50 kg en total", [])
    turno(chat, "Nueva cotización", [])
    turno(chat, "Retomar cotización 2", [])
    turno(chat, "Sí, retomar", [])
    turno(chat, "Eliminar 1", [])
    _, vacia = turno(chat, "Confirmar", [])
    assert _cuerpos(vacia) == [main.TEXTO_COTIZACION_VACIA]
    assert [c["numero"] for c in borrador.cotizaciones_emitidas(borrador.leer(chat))] == [1, 3]
    assert _ids_botones(_interactivos(vacia)[0]) == ["cotizar", "retomar"]
    _, historial = turno(chat, "quiero retomar las cotizaciones anteriores", [])
    assert _cuerpos(historial) == ["¿Cuál de tus cotizaciones quieres retomar?"]
    assert [i.rsplit("_", 1)[0] for i in _ids_botones(_interactivos(historial)[0])] == ["retomar_1", "retomar_3"]
    _, invalida = turno(chat, "2", [])
    assert [i.rsplit("_", 1)[0] for i in _ids_botones(_interactivos(invalida)[0])] == ["retomar_1", "retomar_3"]
    assert not borrador.leer(chat)["lineas"]
    _, elegida = turno(chat, "3", [])
    assert _ids_botones(_interactivos(elegida)[0]) == ["modificar", "cotizar_otro", "datos_miami", "asesor"]
    assert list(_lineas(chat)) == ["Tablet"]
    assert [c["numero"] for c in borrador.leer(chat)["anteriores"]] == [1]


def test_lista_cotizaciones_abrevia_productos_y_permite_cambiar_de_pagina():
    pedidos = [{"numero": n, "fecha": "2026-12-29 18:09:28", "total_usd": 613.2,
                "lineas": [{"producto": "iPhone 16", "cantidad": 2, "tienda": "Amazon"},
                           {"producto": "Audífonos Sony", "cantidad": 2, "tienda": "eBay"}]}
               for n in range(1, 13)]
    pedidos[0]["lineas"].append({"producto": "Cámara deportiva con una descripción de muchas palabras"})
    nuevas, viejas = (ed.filas_cotizaciones(pedidos, p) for p in (0, 1))
    assert max(len(nuevas), len(viejas)) <= 10
    assert nuevas[-1]["id"] == "historial_1" and viejas[-1]["id"] == "historial_0"
    assert nuevas[0]["description"] == "29/12 · 18:09 · USD 613.20\niPhone 16, Audífonos Sony"
    assert len(viejas[0]["description"]) <= 72 and viejas[0]["description"].endswith("…")
    assert [f["id"] for f in viejas[:-1] + nuevas[:-1]] == [f"retomar_{n}" for n in range(1, 13)]


def test_numero_que_no_existe(cotizado):
    correr = cotizado("PE.ed18")
    _, env = correr("Eliminar 7")
    assert "Tu cotización tiene 2 productos" in _cuerpos(env)[-1]


# ---------- 8: nueva cotización, retomar y asesor ----------

def test_nueva_cotizacion_guarda_la_anterior_y_se_retoma(cotizado):
    correr = cotizado("PE.ed19")
    _, env = correr("2")
    assert _textos(env) == [main.TEXTO_FORMATO_COTIZAR] and borrador.leer("PE.ed19")["lineas"] == []
    correr("Taza, 1 unidad, Target, USD 10 en total, 1 kg en total", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "taza", "tienda": "Target", "precio_unitario_usd": 10, "peso_kg": 1}]})])
    _, env = correr("quiero volver a mi primera cotización", [_llama("retomar_cotizacion", {"numero": 1})])
    texto = _cuerpos(env)[-1]
    assert "Cotización N.º 1" in texto and "Camiseta Nike" in texto and "¿Retomo esta cotización?" in texto
    correr("Sí, retomar")
    b = borrador.leer("PE.ed19")
    assert [l["producto"] for l in b["lineas"]] == ["Camiseta Nike", "Audífonos Sony"] and b["numero"] == 1
    assert [c["numero"] for c in b["anteriores"]] == [2]  # la de la taza también quedó guardada
    emitidas = borrador.cotizaciones_emitidas(b)
    assert [c["numero"] for c in emitidas] == [1, 2]
    assert [c["total_usd"] for c in emitidas] == pytest.approx([266.45, 28.70])
    assert main.obtener_chat("PE.ed19")["cotizacion_total"] == pytest.approx(266.45)


def test_asesor_recibe_la_cotizacion_actualizada(cotizado):
    correr = cotizado("PE.ed20", apple=True)
    _, env = correr("4")
    assert _textos(env)[-1].startswith(main.TEXTO_DERIVACION_COTIZACION)
    resumen = main.obtener_chat("PE.ed20")["resumen_caso"]
    assert "Audífonos Apple" in resumen and "total USD" in resumen
    assert not main.esta_bot_activo("PE.ed20")


def test_no_entiendo_tras_el_formato_va_paso_a_paso(turno):  # noqa: F811
    main.registrar_mensaje_saliente("PE.ed21", "bot", main.TEXTO_FORMATO_COTIZAR, None)
    _, env = turno("PE.ed21", "No entiendo", [])
    assert _textos(env) == [main.TEXTO_PASO_A_PASO]
    assert "paso a paso" in borrador.bloque_para_llm(borrador.leer("PE.ed21"))


def test_pregunta_en_medio_de_un_cambio_no_pierde_el_cambio_ni_repite_el_menu(cotizado):
    correr = cotizado("PE.ed22")
    correr("Modificar 1")
    _, env = correr("¿cuánto demora?", [_llama("consultar_faq_comercial", {"tema": "plazos_entrega"})])
    assert main.TEXTO_SEGUIR_EDITANDO in _textos(env)[-1] and _interactivos(env) == []
    assert borrador.leer("PE.ed22")["edicion"]["modo"] == "modificar"


def test_montos_coinciden_en_whatsapp_pdf_y_consola(cotizado, monkeypatch):
    pdfs = []
    original = main.generar_pdf_cotizacion
    monkeypatch.setattr(main, "generar_pdf_cotizacion", lambda c, n, r: pdfs.append(r) or original(c, n, r))
    correr = cotizado("PE.ed23", apple=True)
    correr("Eliminar 3")
    _, env = correr("sí")
    total = main.obtener_chat("PE.ed23")["cotizacion_total"]
    assert pdfs[-1]["costo_total"] == total and [p["producto"] for p in pdfs[-1]["productos"]] == ["Camiseta Nike", "Audífonos Sony"]
    assert f"USD {total:,.2f}" in _cuerpos(env)[-1]


# ---------- Flyers y bienvenida ----------

def _imagenes(env):
    return [p["image"]["caption"] for p in env if p.get("type") == "image"]


def test_flyer_de_direccion_una_vez_por_solicitud(turno):  # noqa: F811
    faq = [_llama("consultar_faq_comercial", {"tema": "direccion_miami"}),
           _llama("enviar_faq", {"ids": ["KB-direccion_miami"]}, "t2")]
    _, env = turno("PE.fl1", "¿cuál es la dirección en Miami?", faq)
    assert len(_imagenes(env)) == 1 and env[-1]["type"] == "interactive"
    _, env = turno("PE.fl1", "¿me repites la dirección de Miami?", faq)
    assert len(_imagenes(env)) == 1 and all("7270 NW 35th Terrace" not in t for t in _cuerpos(env))
    assert _ids_botones(_interactivos(env)[-1]) == ["cotizar_otro", "asesor"]


@pytest.mark.parametrize("texto, flyers", [("¿envían a Arequipa?", 1), ("¿envían a Arequipa por Olva?", 0)])
def test_flyer_de_tarifas_solo_si_aplican(turno, texto, flyers):  # noqa: F811
    _, env = turno(f"PE.fl{flyers}x", texto, [
        _llama("consultar_faq_comercial", {"tema": "provincias"}),
        _llama("enviar_faq", {"ids": ["KB-cobertura_provincias"]}, "t2")])
    assert any("Shalom" in t for t in _cuerpos(env))
    assert len(_imagenes(env)) == flyers


def test_bienvenida_sin_la_invitacion_a_escribir_directo():
    assert "escribirme directo" not in main.texto_bienvenida(None, True)
    assert main.texto_bienvenida(None, True).endswith("¿En qué te ayudo?")


# ---------- Casos de la segunda opinión (Antigravity, 21/12): montos y pedidos que se perdían ----------

POLOS = "3 polos de Zara, USD 60 en total, 0.9 kg en total"


def _polos(turno, chat):
    """El LLM deja la cantidad vacía porque el precio es el total (regla del prompt)."""
    turno(chat, POLOS, [_llama("calcular_cotizacion", {"productos": [
        {"producto": "polos", "tienda": "Zara", "precio_unitario_usd": 60, "cantidad": None, "peso_kg": 0.9}]})])
    return lambda texto, respuestas=(): turno(chat, texto, list(respuestas))


def test_total_de_varias_unidades_no_se_multiplica(turno):  # noqa: F811
    correr = _polos(turno, "PE.rv1")
    l = _lineas("PE.rv1")["polos"]
    assert (l["cantidad"], l["precio_unitario_usd"], l["base_precio"]) == (3, 20, "total")
    assert main.obtener_chat("PE.rv1")["cotizacion_total"] == pytest.approx(82.2)  # 60 + 4.20 + 9 + 9, sin cambio
    _, env = correr("ahora quiero 4 polos", [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 4}]})])
    linea = _lineas("PE.rv1")["polos"]
    assert (linea["cantidad"], linea["precio_unitario_usd"], linea["peso_kg"]) == (4, 20, 0.9)
    assert len(_imagenes(env)) == 1 and main.obtener_chat("PE.rv1")["cotizacion_total"] == pytest.approx(103.6)


@pytest.mark.parametrize("texto, campo, cantidad, valor", [
    ("800 gramos", "peso", 4, 0.8), ("3 libras", "peso", 1, 1.3608), ("20 c/u", "precio", 4, 80), ("45", "tax", 5, 45),
    ("ok ahora es 45", "tax", 5, 45), ("como un kilo y medio", "peso_total", 1, 1.5), ("5", "tax", 5, 5),
    ("para las 5 camisetas no sé", "tax", 5, None), ("¿el tax de las 5 camisetas?", "tax", 5, None),
    ("para las 5 camisetas", "tax", 5, None), ("entre 40 y 50", "tax", 5, None),
])
def test_total_en_respuesta(texto, campo, cantidad, valor):
    from validaciones import total_en_respuesta
    assert total_en_respuesta(texto, campo, cantidad) == (pytest.approx(valor, abs=1e-3) if valor else None)


def test_gramos_en_una_correccion_no_son_kilos(cotizado):
    correr = cotizado("PE.rv2")
    correr("los sony pesan 800 gramos", [_llama("editar_pedido", {"cambios": [{"numero": 2, "peso_kg": 800}]})])
    assert _lineas("PE.rv2")["Audífonos Sony"]["peso_kg"] == 0.8


def test_cambiar_de_idea_mientras_agrega_no_borra_la_cotizacion(cotizado):
    correr = cotizado("PE.rv3")
    correr("Modificar cotización")
    correr("Agregar más productos")
    correr("mochila, 1 unidad, Zara, 1 kg en total")
    correr("Eliminar 2")
    _, env = correr("Confirmar")
    assert "mochila" in _cuerpos(env)[-1] and "precio" in _cuerpos(env)[-1]
    correr("USD 50", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "mochila", "tienda": "Zara", "precio_unitario_usd": 50, "peso_kg": 1}]})])
    assert [l["producto"] for l in borrador.leer("PE.rv3")["lineas"]] == ["Camiseta Nike", "mochila"]
    assert borrador.cotizado(borrador.leer("PE.rv3"))


def test_un_error_del_motor_no_borra_la_cotizacion(cotizado, monkeypatch):
    correr = cotizado("PE.rv4")
    antes = borrador.leer("PE.rv4")["lineas"]

    def falla(*a, **k):
        raise ValueError("error del motor")
    monkeypatch.setattr(main.GlobexPricingEngine, "calcular_pedido", falla)
    correr("los sony cuestan 100", [_llama("editar_pedido", {"cambios": [{"numero": 2, "precio_usd": 100}]})])
    b = borrador.leer("PE.rv4")
    assert b["lineas"] == antes and borrador.cotizado(b)


def test_dejar_en_total_con_un_solo_peso_para_todo(turno):  # noqa: F811
    chat = "PE.rv5"
    turno(chat, "una taza de Target de USD 10 y un polo de Target de USD 20, pesan 2 kg en total",
          [_llama("calcular_cotizacion", {"peso_total_kg": 2, "productos": [
              {"producto": "taza", "tienda": "Target", "precio_unitario_usd": 10},
              {"producto": "polo", "tienda": "Target", "precio_unitario_usd": 20}]})])
    turno(chat, "agrega 2 tazas de Target de USD 10 c/u, 0.5 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "taza", "tienda": "Target", "precio_unitario_usd": 10, "cantidad": 2, "peso_kg": 0.5}]})])
    turno(chat, "ok dejar 2", [])
    b = borrador.leer(chat)
    assert borrador.cotizado(b) and _lineas(chat)["taza"]["cantidad"] == 2 and b["peso_total_kg"] == 2


def test_se_puede_quitar_el_tax_estimado(turno):  # noqa: F811
    turno("PE.rv6", "Zapatillas Nike de Nike, USD 100, 1 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "Zapatillas Nike", "tienda": "Nike", "precio_unitario_usd": 100, "peso_kg": 1}]})])
    assert main.obtener_chat("PE.rv6")["cotizacion_total"] == pytest.approx(125)
    turno("PE.rv6", "el tax es 0", [_llama("editar_pedido", {"cambios": [{"numero": 1, "tax_usd": 0}]})])
    assert main.obtener_chat("PE.rv6")["cotizacion_total"] == pytest.approx(118)


def test_corregir_de_unidad_a_total(cotizado):
    correr = cotizado("PE.rv7")
    _, env = correr("perdón, los USD 30 son en total por las 2 camisetas",
                    [_llama("editar_pedido", {"cambios": [{"numero": 1, "precio_usd": 30, "precio_es": "total"}]})])
    correr("sí")  # el TAX que dijo se confirma
    assert _lineas("PE.rv7")["Camiseta Nike"]["precio_unitario_usd"] == 15


def test_el_tax_y_el_peso_de_un_producto_no_pasan_al_que_se_agrega(turno):  # noqa: F811
    chat = "PE.rv8"
    turno(chat, "2 zapatillas Nike de Nike, USD 100 y 0.4 kg por unidad, el precio ya incluye USD 7 de TAX",
          [_llama("calcular_cotizacion", {"productos": [{"producto": "zapatillas Nike", "tienda": "Nike",
                                                         "precio_unitario_usd": 100, "cantidad": 2, "peso_kg": 0.8,
                                                         "sin_tax": True}]})])
    turno(chat, "agrega 2 gorras de Target, USD 20 c/u, 0.4 kg en total", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "gorras", "tienda": "Target", "precio_unitario_usd": 20, "cantidad": 2, "peso_kg": 0.4}]})])
    gorras = _lineas(chat)["gorras"]
    assert gorras["tax"]["estado"] == "desconocido" and gorras["peso_kg"] == 0.4


def test_corregir_un_peso_ajusta_el_peso_total(turno):  # noqa: F811
    chat = "PE.rv9"
    turno(chat, "una taza de Target de USD 10 y un polo de Target de USD 20, pesan 2 kg en total",
          [_llama("calcular_cotizacion", {"peso_total_kg": 2, "productos": [
              {"producto": "taza", "tienda": "Target", "precio_unitario_usd": 10},
              {"producto": "polo", "tienda": "Target", "precio_unitario_usd": 20}]})])
    turno(chat, "agrega una mochila de Zara, USD 50, 0.8 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "mochila", "tienda": "Zara", "precio_unitario_usd": 50, "peso_kg": 0.8}]})])
    turno(chat, "la mochila pesa 1.5 kg", [_llama("editar_pedido", {"cambios": [{"numero": 3, "peso_kg": 1.5}]})])
    assert borrador.leer(chat)["peso_total_kg"] == pytest.approx(3.5)
    turno(chat, "Eliminar 1", [])
    _, env = turno(chat, "sí", [])
    assert len(_imagenes(env)) == 1 and borrador.leer(chat)["peso_total_kg"] is None
    lineas = _lineas(chat)
    assert [(l["peso_kg"], l["origen_peso"]) for l in lineas.values()] == [(0.25, "catalogo"), (1.5, "cliente")]


@pytest.mark.parametrize("respuesta, cantidad", [("sí pero deja 1", 2), ("ok no", 2), ("sí", None)])
def test_un_si_con_condiciones_no_elimina(cotizado, respuesta, cantidad):
    chat = f"PE.rvs{len(respuesta)}"
    correr = cotizado(chat)
    correr("Eliminar 1")
    correr(respuesta, [_respuesta(content="¿Cuántas unidades dejamos?")])
    linea = _lineas(chat).get("Camiseta Nike")
    assert (linea["cantidad"] if linea else None) == cantidad


def test_una_edicion_abandonada_no_se_mezcla_dias_despues(cotizado):
    from database import guardar_borrador
    correr = cotizado("PE.rv10")
    b = borrador.leer("PE.rv10")
    respaldo = {k: b.get(k) for k in ("lineas", "peso_total_kg", "ultima_cotizacion", "pendientes")}
    guardar_borrador("PE.rv10", {**b, "edicion": {"modo": "agregar", "respaldo": respaldo},
                                 "actualizado_at": "2026-01-01 10:00:00"})
    correr("Hola, quiero cotizar una lámpara de Amazon de USD 80, 1 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "lámpara", "tienda": "Amazon", "precio_unitario_usd": 80, "peso_kg": 1}]})])
    assert list(_lineas("PE.rv10")) == ["lámpara"]


def test_dijo_que_cambio_y_corrige_otra_cosa_se_le_vuelve_a_pedir(cotizado):
    correr = cotizado("PE.rv11")
    correr("que sean 5 camisetas", [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 5}]})])
    correr("No, cambió")
    _, env = correr("mejor también cambia el precio a 25 por unidad", [_llama("editar_pedido", {"cambios": [{"numero": 1, "precio_usd": 25}]})])
    assert "¿Cuál es ahora el tax de Camiseta Nike" in _cuerpos(env)[-1]
    correr("60 dólares")
    nike = _lineas("PE.rv11")["Camiseta Nike"]
    assert (nike["precio_unitario_usd"], nike["cantidad"], nike["tax"]["monto_usd"]) == (25, 5, 60)


def test_agregar_otro_igual_en_singular_y_en_dos_turnos(cotizado):
    correr = cotizado("PE.rv12")
    correr("Agregar más productos")
    correr("otro audifono sony de amazon, 0,25 kg", [
        _llama("registrar_datos_pedido", {"productos": [{"producto": "Audífonos Sony", "tienda": "Amazon", "peso_kg": 0.25}]})])
    correr("USD 120", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "Audífonos Sony", "tienda": "Amazon", "precio_unitario_usd": 120, "peso_kg": 0.25}]})])
    assert _lineas("PE.rv12")["Audífonos Sony"]["cantidad"] == 2


def test_unidades_dichas_no_confunde_importes_con_cantidades():
    from validaciones import unidades_dichas
    assert unidades_dichas("Audífonos Sony", ["Camiseta, TAX total USD 20\nAudífonos Sony, Amazon, 1 unidad"]) == 1
    assert unidades_dichas("Audífonos Sony", ["cuesta 20", "audífonos Sony"]) == 1
    assert unidades_dichas("tazas", ["un juego de 4 tazas, USD 40"]) == 1
    assert unidades_dichas("zapatillas", ["2 pares de zapatillas, 180 dólares en total"]) == 2
    assert unidades_dichas("polos", ["tres polos por 60 dólares"]) == 3
    assert unidades_dichas("iPhone 15", ["un iPhone 15 de 900"]) == 1


def test_peso_ya_multiplicado_no_se_lee_como_libras(cotizado):
    correr = cotizado("PE.rv13")
    correr("Camiseta Nike, cantidad: 5, peso: 0,45 kg por unidad",
           [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 5, "peso_kg": 2.25}]})])
    correr("sí")
    assert _lineas("PE.rv13")["Camiseta Nike"]["peso_kg"] == 2.25


def test_nombres_de_campo_de_la_otra_herramienta_no_se_pierden(cotizado):
    """CAM-20/21: el LLM pasó precio_unitario_usd y tax_tienda_usd, y el cambio se ignoraba sin avisar."""
    correr = cotizado("PE.rv14")
    correr("5 camisetas con TAX de 45 dólares y los sony a 115", [_llama("editar_pedido", {"cambios": [
        {"numero": 1, "cantidad": 5, "tax_tienda_usd": 45}, {"numero": 2, "precio_unitario_usd": 115}]})])
    l = _lineas("PE.rv14")
    assert l["Camiseta Nike"]["tax"]["monto_usd"] == 45 and l["Audífonos Sony"]["precio_unitario_usd"] == 115
    llm, _ = correr("sube el color", [_llama("editar_pedido", {"cambios": [{"numero": 1, "color": "rojo"}]}),
                                     _respuesta(content="¿Qué dato quieres cambiar?")])
    assert "Campos no válidos: color" in llm.llamadas[1][-1]["content"]


@pytest.mark.parametrize("texto, dijo", [
    ("Audífonos Apple, Amazon, 2 unidades, USD 100 y 0,3 kg por unidad", ["precio USD 100 por unidad", "peso 0,3 kg por unidad"]),
    ("una taza de 15 dólares", ["precio USD 15"]), ("una taza", []),
    ("una taza de 15 dólares, TAX USD 1", ["precio USD 15"]), ("una taza de USD 15 o USD 18", []),
])
def test_datos_que_si_dijo(texto, dijo):
    from validaciones import datos_que_si_dijo
    assert datos_que_si_dijo({"producto": "x"}, texto) == dijo


def test_no_vuelve_a_preguntar_el_precio_que_ya_dijo_al_agregar(cotizado):
    correr = cotizado("PE.rv15")
    correr("Agregar más productos")
    llm, env = correr("Audífonos Apple, Amazon, 2 unidades, USD 100 y 0,3 kg por unidad", [
        _llama("registrar_datos_pedido", {"productos": [NIKE, SONY, {**APPLE, "precio_unitario_usd": None}]}),
        _llama("calcular_cotizacion", {"productos": [NIKE, SONY, APPLE]}, "t2")])
    assert "precio USD 100 por unidad" in llm.llamadas[1][-1]["content"]
    assert len(_lineas("PE.rv15")) == 3 and [p for p in env if p.get("type") == "image"]


def test_un_solo_producto_no_necesita_su_numero(turno):  # noqa: F811
    turno("PE.rv16", "Laptop Lenovo de 650 dólares, 2.5 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "Laptop Lenovo", "precio_unitario_usd": 650, "peso_kg": 2.5}]})])
    turno("PE.rv16", "Perdón, pesa 3 kg", [_llama("editar_pedido", {"cambios": [{"peso_kg": 3}]})])
    assert _lineas("PE.rv16")["Laptop Lenovo"]["peso_kg"] == 3


def test_nueva_cotizacion_no_arrastra_mensajes_de_la_anterior(cotizado):
    """MEJ-08: el LLM veía los mensajes viejos y sumaba esos productos al pedido nuevo."""
    correr = cotizado("PE.rv17")
    correr("Nueva cotización")
    llm, _ = correr("Un polo de 25 dólares, 0.3 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "polo", "precio_unitario_usd": 25, "peso_kg": 0.3}]})])
    vistos = " ".join(str(m["content"]) for m in llm.llamadas[0][1:])
    assert "Un polo" in vistos and "TAX total USD 20" not in vistos and "Sony" not in vistos
    assert main.obtener_chat("PE.rv17")["cotizacion_total"] == pytest.approx(44.75)


def test_llamada_de_edicion_fuera_del_esquema_se_aprovecha(cotizado):
    """MEJ-05: Groq rechazó {"producto": 2, "eliminar": true} y el cliente recibía el mensaje de error."""
    import json

    class Error400(Exception):
        body = {"error": {"code": "tool_use_failed", "failed_generation": json.dumps(
            {"name": "editar_pedido", "arguments": {"cambios": [{"producto": 2, "eliminar": True}]}})}}
    llamada = main._llamada_recuperada(Error400()).choices[0].message.tool_calls[0].function
    assert llamada.name == "editar_pedido"
    correr = cotizado("PE.rv18")
    _, env = correr("ya no quiero los sony", [_llama("editar_pedido", json.loads(llamada.arguments))])
    (texto,) = _cuerpos(env)
    assert "¿Estás seguro de que deseas eliminar este producto" in texto
    assert "*Audífonos Sony*" in texto and "Camiseta Nike" not in texto


@pytest.mark.parametrize("cambio", [
    {"producto": "Audífonos Sony"}, {"numero": 2}, {"numero": 2, "cantidad": 0}, {"producto_nro": 2, "accion": "eliminar"},
])
def test_eliminar_aunque_el_llm_no_lo_marque(cotizado, cambio):
    chat = f"PE.rv19{len(str(cambio))}"
    correr = cotizado(chat)
    _, env = correr("al final ya no voy a llevar los audífonos esos", [_llama("editar_pedido", {"cambios": [cambio]})])
    (texto,) = _cuerpos(env)
    assert "¿Estás seguro de que deseas eliminar este producto" in texto
    assert "*Audífonos Sony*" in texto and "Camiseta Nike" not in texto
    assert len(_lineas(chat)) == 2  # sin confirmar, no se quita nada


@pytest.mark.parametrize("texto, tax", [
    ("Un parlante de Target de 150 dólares sin TAX, pesa 2 kg", 0.0),
    ("Un parlante, Target, USD 150, 2 kg, sin tax", 0.0),
    ("Un parlante de Target de 150 dólares sin incluir el TAX, pesa 2 kg", None),
    ("Un parlante de Target de 150 dólares antes de TAX, pesa 2 kg", None),
    ("Un parlante de Target de 150 dólares sin el TAX, pesa 2 kg", None),
    ("Un parlante de Target, 150 sin tax y 160.5 con tax, pesa 2 kg", None),
    ("Un parlante de Target de 150 dólares, pesa 2 kg", None),
])
def test_sin_tax_es_cero_en_cualquier_tienda(texto, tax):
    """Decisión del usuario (21/12): "sin TAX" es TAX 0; "sin incluir el TAX" sigue sumando el 7 %."""
    from validaciones import validar_productos
    (p,), _ = validar_productos({"productos": [
        {"producto": "parlante", "tienda": "Target", "precio_unitario_usd": 150, "peso_kg": 2}]}, [texto])
    assert p["tax"] == tax


@pytest.mark.parametrize("texto", [
    "Camiseta Nike, Target, 1 unidad, USD 50, 1 kg\nTaza azul, Target, 1 unidad, USD 20, 1 kg, sin TAX",
    "una camiseta nike de Target de 50 dólares, 1 kg y una taza azul de 20 dólares sin tax, 1 kg",
])
def test_sin_tax_vale_solo_para_el_producto_que_lo_dice(turno, texto):  # noqa: F811
    chat = f"PE.st{len(texto)}"
    _, env = turno(chat, texto, [_llama("calcular_cotizacion", {"productos": [
        {"producto": "Camiseta Nike", "tienda": "Target", "precio_unitario_usd": 50, "peso_kg": 1},
        {"producto": "Taza azul", "tienda": "Target", "precio_unitario_usd": 20, "peso_kg": 1, "sin_tax": True}]})])
    l = _lineas(chat)
    assert l["Camiseta Nike"]["tax"]["estado"] == "desconocido" and l["Taza azul"]["tax"]["estado"] == "cero_confirmado"
    registro = " ".join(m["texto"] for m in main.obtener_mensajes_chat(chat) if m["emisor"] == "bot")
    assert "· sin TAX" in registro and "TAX incluido" not in registro
    # 50 + 3.50 + 20 = 73.50; 2 kg -> 18 + 9
    assert main.obtener_chat(chat)["cotizacion_total"] == pytest.approx(100.5)


# ---------- Continuar con la compra: pide lo necesario y pasa al asesor (21/12) ----------

def test_continuar_la_compra_pide_entrega_y_nombre_y_deriva(cotizado):
    chat = "PE.cp1"
    correr = cotizado(chat)
    _, env = correr("Continuar con la compra")
    assert _ids_botones(_interactivos(env)[-1]) == ["ent_recojo", "ent_delivery", "ent_provincia"]
    assert "7270 NW 35th Terrace" in _cuerpos(env)[-1] and main.esta_bot_activo(chat)  # todavía no pasa al asesor
    _, env = correr("Recojo en Lima")
    assert _cuerpos(env) == [main.TEXTO_COMPRA_NOMBRE]
    _, env = correr("Ana Torres")
    assert _cuerpos(env)[0].startswith("¡Listo, Ana!") and not main.esta_bot_activo(chat)
    chat_db = main.obtener_chat(chat)
    resumen = chat_db["resumen_caso"]
    assert chat_db["motivo_derivacion"] == "compra" and chat_db["nombre_cliente"] == "Ana Torres"
    for dato in ("*Motivo:* Quiere continuar con la compra", "*Entrega:* recojo en la oficina de Lima", "Ana Torres",
                 "Camiseta Nike", "total USD 266.45", "Acompañar la compra"):
        assert dato in resumen


def test_continuar_la_compra_con_el_nombre_ya_dicho_no_lo_repite(cotizado):
    chat = "PE.cp2"
    correr = cotizado(chat)
    main.guardar_nombre_cliente(chat, "Luis Ramos")
    correr("Continuar con la compra")
    _, env = correr("delivery por favor")
    assert _cuerpos(env)[0].startswith("¡Listo, Luis!") and not main.esta_bot_activo(chat)


def test_continuar_la_compra_a_provincia(cotizado):
    chat = "PE.cp3"
    correr = cotizado(chat)
    correr("Continuar con la compra")
    _, env = correr("Envío a provincia")
    assert _cuerpos(env) == [main.TEXTO_COMPRA_PROVINCIA] and "Shalom" in _imagenes(env)[0]
    _, env = correr("María Quispe Mamani, 45678912, 987654321, Arequipa", [_llama("registrar_envio_provincia", {
        "nombre_destinatario": "María Quispe Mamani", "dni": "45678912", "celular": "987654321", "destino": "Arequipa"})])
    db = main.obtener_chat(chat)
    assert "¿me indicas tu nombre" not in _cuerpos(env)[-1] and not main.esta_bot_activo(chat)
    assert db["motivo_derivacion"] == "compra" and "cel. 987654321" in db["resumen_caso"]
    assert "*Entrega:* envío a provincia" in db["resumen_caso"] and _imagenes(env) == []


def test_pregunta_durante_la_compra_vuelve_a_ofrecer_la_entrega(cotizado):
    correr = cotizado("PE.cp4")
    correr("Continuar con la compra")
    _, env = correr("¿cuánto demora?", [_llama("consultar_faq_comercial", {"tema": "plazos_entrega"})])
    assert _ids_botones(_interactivos(env)[-1])[0] == "ent_recojo"
    assert main.TEXTO_PREGUNTA_ENTREGA in _cuerpos(env)[-1]


def test_volver_a_modificar_durante_la_compra(cotizado):
    correr = cotizado("PE.cp5", apple=True)
    correr("Continuar con la compra")
    correr("Eliminar 3")
    correr("sí")
    b = borrador.leer("PE.cp5")
    assert len(b["lineas"]) == 2 and not b["compra"] and main.esta_bot_activo("PE.cp5")


@pytest.mark.parametrize("texto, entrega", [
    ("lo recojo yo", "recojo"), ("delivery", "delivery"), ("a mi casa", "delivery"), ("que me lo lleven a mi domicilio en Surco", "delivery"), ("a provincia", "provincia"),
    ("¿cuánto cuesta el delivery?", None), ("no quiero delivery", None), ("recojo o delivery, me da igual", None), ("ok", None),
])
def test_entrega_escrita(texto, entrega):
    assert main.entrega_escrita(texto) == entrega
