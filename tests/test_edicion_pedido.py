"""Editar la cotización por WhatsApp (documento "Mejoras para cotizar por WhatsApp", Miguel, 21/12/2026)."""

import pytest

import borrador
import edicion_pedido as ed
import main
from tests.test_tool_calling import _respuesta, _tool_call
from tests.test_ux import _boton, _ids_botones, _interactivos, _payload, _post_firmado, _textos, turno, webhook  # noqa: F401

NIKE = {"producto": "Camiseta Nike", "tienda": "Nike.com", "precio_unitario_usd": 30, "cantidad": 2, "peso_kg": 0.8,
        "tax_tienda_usd": 20}
SONY = {"producto": "Audífonos Sony", "tienda": "Amazon", "precio_unitario_usd": 120, "cantidad": 1, "peso_kg": 0.25,
        "sin_tax": True}
APPLE = {"producto": "Audífonos Apple", "tienda": "Amazon", "precio_unitario_usd": 100, "cantidad": 2, "peso_kg": 0.6}
PEDIDO = ("Camiseta Nike, Nike.com, 2 unidades, USD 30 y 0,4 kg por unidad, TAX total USD 20\n"
          "Audífonos Sony, Amazon, 1 unidad, USD 120 en total, 0,25 kg, sin TAX")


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


# ---------- 1 y 3: ejemplo del formato y menú de cinco opciones ----------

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
    ("1", "agregar"), ("2.", "modificar"), ("la opción 3", "cotizar_otro"), ("4", "continuar_compra"), ("5", "asesor"),
    ("Agregar más productos", "agregar"), ("modificar o eliminar productos", "modificar"),
    ("Nueva cotización", "cotizar_otro"), ("cotizar otro", "cotizar_otro"),
    ("Continuar la compra", "continuar_compra"), ("4. Continuar con la compra", "continuar_compra"),
    ("hablar con un asesor por favor", "asesor"), ("7", None), ("2 kg", None), ("quiero 2 camisetas", None),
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
    ("quitar audífonos", None), ("eliminar 2 camisetas", None), ("cambia la camiseta a 5", None),  # los ve el LLM
])
def test_ordenes_directas(texto, orden):
    lineas = [{"id": f"P{i}", "producto": p} for i, p in enumerate(("Camiseta Nike", "Audífonos Sony", "Audífonos Apple"), 1)]
    assert ed.instruccion(texto, lineas) == orden


def test_un_numero_solo_es_opcion_si_acaba_de_ver_el_menu(cotizado):
    correr = cotizado("PE.ed3")
    assert main.opcion_del_mensaje("PE.ed3", "2") == "modificar"
    _, enviados = correr("4")  # sin LLM
    assert any("4 pasos" in t for t in _textos(enviados))
    main.registrar_mensaje_saliente("PE.ed3", "bot", "¿Cuántas unidades son?", None)
    assert main.opcion_del_mensaje("PE.ed3", "2") is None


def test_el_menu_va_numerado_y_en_lista(cotizado):
    cotizado("PE.ed4")
    menu = main.interactivo_menu("Total. ¿Qué deseas hacer ahora?", main.BOTONES_POST_COTIZACION)
    assert "2. Modificar o eliminar productos" in menu["body"]["text"]
    assert [f["id"] for f in menu["action"]["sections"][0]["rows"]][-1] == "asesor"


# ---------- 4: agregar ----------

def test_agregar_conserva_los_productos_y_sus_datos(cotizado, webhook):  # noqa: F811
    chat = "51900000901"
    correr = cotizado(chat)
    antes = _lineas(chat)
    cliente, _, enviados = webhook
    _post_firmado(cliente, _payload(chat, "wamid.ag1", _boton("agregar", "Agregar más productos")))
    assert _textos(enviados)[-1] == main.TEXTO_FORMATO_COTIZAR
    # El LLM pasa solo el nuevo: los otros siguen iguales, con su TAX de USD 20
    _, env = correr("Audífonos Apple, Amazon, 2 unidades, USD 100 y 0,3 kg por unidad",
                    [_llama("calcular_cotizacion", {"productos": [APPLE]})])
    l = _lineas(chat)
    assert list(l) == ["Camiseta Nike", "Audífonos Sony", "Audífonos Apple"]
    assert l["Camiseta Nike"] == antes["Camiseta Nike"] and l["Audífonos Sony"] == antes["Audífonos Sony"]
    (imagen,) = [p for p in env if p.get("type") == "image"]
    assert "Agregué Audífonos Apple, Amazon, 2 unidades" in imagen["image"]["caption"]
    assert main.contar_emojis(imagen["image"]["caption"]) <= main.MAX_EMOJIS_POR_MENSAJE
    assert _ids_botones(_interactivos(env)[-1])[-1] == "asesor"
    assert main.TEXTO_TAX_FREE not in _textos(env)  # el aviso va una vez por pedido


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
    _, env = correr("Camiseta Nike, Nike.com, 2 unidades, USD 30 y 0,4 kg por unidad, TAX total USD 20",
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

def test_modificar_muestra_la_lista_y_luego_los_elegidos(cotizado, webhook):  # noqa: F811
    chat = "51900000902"
    correr = cotizado(chat, apple=True)
    cliente, _, enviados = webhook
    _post_firmado(cliente, _payload(chat, "wamid.mo1", _boton("modificar", "Modificar o eliminar")))
    texto = _textos(enviados)[-1]
    assert "3. Audífonos Apple, Amazon, 2 unidades" in texto and "«Modificar 1 y 2» o «Eliminar 3»" in texto
    _, env = correr("Modificar 1 y 2")
    (texto,) = _cuerpos(env)
    assert "Elegiste estos 2 productos" in texto
    assert "1. Camiseta Nike, Nike.com, 2 unidades, USD 30.00 y 0.4 kg por unidad, TAX total USD 20.00" in texto
    assert "2. Audífonos Sony, Amazon, 1 unidad, USD 120.00, 0.25 kg, tax free" in texto and "Apple" not in texto
    _, env = correr("no entiendo")
    assert "Vamos paso a paso" in _cuerpos(env)[-1]


def test_solo_modificar_pregunta_cuales_con_su_detalle(cotizado):
    correr = cotizado("PE.ed7")
    _, env = correr("Modificar")
    assert _cuerpos(env)[-1].startswith("¿Qué productos deseas cambiar?") and "0.4 kg por unidad" in _cuerpos(env)[-1]
    _, env = correr("el 2")
    assert "Elegiste este producto" in _cuerpos(env)[-1] and "Audífonos Sony" in _cuerpos(env)[-1]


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


def test_total_dicho_se_confirma_y_no_se_multiplica(turno):  # noqa: F811
    turno("PE.ed9", "3 polos de Zara, USD 60 en total, 0.9 kg en total", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "polos", "tienda": "Zara", "precio_unitario_usd": 20, "cantidad": 3, "peso_kg": 0.9}]})])
    linea = _lineas("PE.ed9")["polos"]
    assert (linea["base_precio"], linea["base_peso"]) == ("total", "total")
    _, env = turno("PE.ed9", "ahora son 4", [_llama("editar_pedido", {"cambios": [{"numero": 1, "cantidad": 4}]})])
    texto = _cuerpos(env)[-1]
    assert "El precio total de polos (4 unidades): USD 60.00" in texto and "El peso total" in texto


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


def test_no_sabe_el_peso(turno):  # noqa: F811
    turno("PE.ed25", "un juego de ollas de Target de USD 90", [_llama("registrar_datos_pedido", {"productos": [
        {"producto": "juego de ollas", "tienda": "Target", "precio_unitario_usd": 90}]})])
    _, env = turno("PE.ed25", "no sé cuánto pesa", [])
    assert _textos(env) == [main.TEXTO_PESO_DESCONOCIDO]
    _, env = turno("PE.ed25", "no lo sé, no lo encuentro", [])
    assert _cuerpos(env) == [main.TEXTO_PESO_CON_ASESOR] and _ids_botones(_interactivos(env)[0]) == ["asesor"]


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

def test_eliminar_confirma_y_retira_con_todos_sus_datos(cotizado):
    correr = cotizado("PE.ed14", apple=True)
    _, env = correr("Eliminar 3")
    assert _cuerpos(env) == ["¿Retiro Audífonos Apple (2 unidades) y conservo Camiseta Nike y Audífonos Sony?"]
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


def test_pedido_vacio_pide_un_producto_y_se_puede_retomar(cotizado):
    correr = cotizado("PE.ed17")
    correr("Eliminar todo")
    _, env = correr("sí")
    assert _cuerpos(env) == [main.TEXTO_COTIZACION_VACIA] and borrador.leer("PE.ed17")["lineas"] == []
    assert borrador.leer("PE.ed17")["anteriores"][0]["total_usd"] == pytest.approx(266.45)


def test_numero_que_no_existe(cotizado):
    correr = cotizado("PE.ed18")
    _, env = correr("Eliminar 7")
    assert "Tu cotización tiene 2 productos" in _cuerpos(env)[-1]


# ---------- 8: nueva cotización, retomar y asesor ----------

def test_nueva_cotizacion_guarda_la_anterior_y_se_retoma(cotizado):
    correr = cotizado("PE.ed19")
    _, env = correr("3")
    assert _textos(env) == [main.TEXTO_FORMATO_COTIZAR] and borrador.leer("PE.ed19")["lineas"] == []
    correr("Una taza de Target, USD 10, 1 kg", [_llama("calcular_cotizacion", {"productos": [
        {"producto": "taza", "tienda": "Target", "precio_unitario_usd": 10, "peso_kg": 1}]})])
    _, env = correr("quiero volver a mi primera cotización", [_llama("retomar_cotizacion", {"numero": 1})])
    texto = _cuerpos(env)[-1]
    assert "Cotización N.º 1" in texto and "Camiseta Nike" in texto and "¿Retomo esta cotización?" in texto
    correr("Sí, retomar")
    b = borrador.leer("PE.ed19")
    assert [l["producto"] for l in b["lineas"]] == ["Camiseta Nike", "Audífonos Sony"] and b["numero"] == 1
    assert [c["numero"] for c in b["anteriores"]] == [2]  # la de la taza también quedó guardada
    assert main.obtener_chat("PE.ed19")["cotizacion_total"] == pytest.approx(266.45)


def test_asesor_recibe_la_cotizacion_actualizada(cotizado):
    correr = cotizado("PE.ed20", apple=True)
    _, env = correr("5")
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


def test_flyer_de_direccion_al_preguntar_y_una_sola_vez(turno):  # noqa: F811
    faq = [_llama("consultar_faq_comercial", {"tema": "direccion_miami"}),
           _llama("enviar_faq", {"ids": ["KB-direccion_miami"]}, "t2")]
    _, env = turno("PE.fl1", "¿cuál es la dirección en Miami?", faq)
    assert _imagenes(env) == [main.FLYERS["direccion_miami"][1]] and env[-1]["type"] == "interactive"
    _, env = turno("PE.fl1", "¿me repites la dirección de Miami?", faq)
    assert _imagenes(env) == [] and "7270 NW 35th Terrace" in _cuerpos(env)[-1]


@pytest.mark.parametrize("texto, flyers", [("¿envían a Arequipa?", 1), ("¿envían a Arequipa por Olva?", 0)])
def test_flyer_de_tarifas_solo_si_aplican(turno, texto, flyers):  # noqa: F811
    _, env = turno(f"PE.fl{flyers}x", texto, [
        _llama("consultar_faq_comercial", {"tema": "provincias"}),
        _llama("enviar_faq", {"ids": ["KB-cobertura_provincias"]}, "t2")])
    assert "Shalom" in _cuerpos(env)[-1]
    assert len(_imagenes(env)) == flyers


def test_bienvenida_sin_la_invitacion_a_escribir_directo():
    assert "escribirme directo" not in main.texto_bienvenida(None, True)
    assert main.texto_bienvenida(None, True).endswith("¿En qué te ayudo?")
