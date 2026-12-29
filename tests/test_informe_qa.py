"""Escenarios del informe Globix. Usan conversaciones ficticias y los envíos de Meta interceptados."""

import pytest
from PIL import ImageDraw

import borrador
import main
import pdf_generator
from tests.test_tool_calling import _respuesta, _tool_call
from tests.test_ux import (  # noqa: F401
    _boton, _ids_botones, _interactivos, _payload, _post_firmado, _textos, turno, webhook,
)

_POST_META_REAL = main._post_meta
MENU = ["modificar", "cotizar_otro", "datos_miami", "asesor"]
TITULOS = ["Modificar cotización", "Nueva cotización", "Almacén en Miami", "Hablar con un asesor"]
SONY = {"producto": "Audífonos Sony", "tienda": "Amazon", "precio_unitario_usd": 120, "peso_kg": 0.25}
MENSAJE_SONY = "Audífonos Sony, 1 unidad, Amazon, USD 120 en total, 0,25 kg en total"


def _llamada(nombre, **argumentos):
    return _respuesta(tool_calls=[_tool_call("qa", nombre, argumentos)])


def _cotizar(*productos):
    return _llamada("calcular_cotizacion", productos=list(productos))


def _contenido(envios):
    textos = _textos(envios) + [m["interactive"]["body"]["text"] for m in _interactivos(envios)]
    textos.extend(m["image"].get("caption", "") for m in envios if m.get("type") == "image")
    return "\n".join(textos).replace("*", "")


def _verificar_total(chat, envios, esperado):
    assert main.obtener_chat(chat)["cotizacion_total"] == pytest.approx(esperado)
    assert borrador.leer(chat)["ultima_cotizacion"]["total_usd"] == pytest.approx(esperado)
    assert f"USD {esperado:,.2f}" in _contenido(envios)
    assert "tax free" not in _contenido(envios).lower()
    assert [m["type"] for m in envios if "type" in m] == ["image", "interactive"]
    menu = _interactivos(envios)[-1]
    assert _ids_botones(menu) == MENU
    filas = menu["interactive"]["action"]["sections"][0]["rows"]
    assert [f["title"] for f in filas] == TITULOS
    assert "Datos del almacén en Miami" in menu["interactive"]["body"]["text"]


def test_bienvenida_y_formato_de_la_primera_cotizacion(turno, webhook):
    """QA01 · §1. Hola → Cotizar envío. Verificar las dos líneas de ejemplo y los campos."""
    chat = "PE.qa_inicio"
    _, saludo = turno(chat, "Hola", [_llamada("mostrar_menu")])
    assert "Soy Globix" in _contenido(saludo)
    assert _ids_botones(_interactivos(saludo)[0]) == ["cotizar"]
    cliente, cola, enviados = webhook
    _post_firmado(cliente, _payload(chat, "wamid.qa_inicio", _boton("cotizar", "Cotizar envío")))
    formato = _textos(enviados)[-1]
    assert not cola
    assert "Precio total en USD" in formato and "Peso en kg (opcional, colocar por unidad o total)" in formato
    assert ("iPhone 16, 2 unidades, Amazon, USD 1,200 en total\n\n"
            "Audífonos Sony, 2 unidades, eBay, USD 120 por unidad, 0,50 kg en total") in formato
    assert not any(t in formato.lower() for t in (".com", "tax", "asumiré"))


@pytest.mark.parametrize("estado", ["delivered", "read", "failed"])
def test_orden_proforma_y_menu(turno, webhook, monkeypatch, estado):
    """El envío aceptado no equivale a entrega. Los avisos repetidos no duplican el menú."""
    chat, wamid = f"PE.qa_orden_{estado}", f"wamid.proforma.{estado}"
    cliente, _, enviados = webhook
    rechazar_menu = estado == "read"

    async def post_simulado(self, url, *, json, **kwargs):
        nonlocal rechazar_menu
        if json.get("type") == "interactive" and rechazar_menu:
            rechazar_menu = False
            return main.httpx.Response(503)
        enviados.append(json)
        return main.httpx.Response(200, json={"messages": [{"id": wamid}]})

    def avisar(*avisos):
        payload = {"entry": [{"changes": [{"value": {"statuses": [
            {"id": identificador, "status": aviso}
        ]}} for identificador, aviso in avisos]}]}
        assert _post_firmado(cliente, payload).status_code == 200

    if estado == "failed":
        monkeypatch.setattr(main, "LIMITE_CUERPO_INTERACTIVO", 300)
    monkeypatch.setattr(main.httpx.AsyncClient, "post", post_simulado)
    monkeypatch.setattr(main, "_post_meta", _POST_META_REAL)
    turno(chat, "iPhone 16, 2 unidades, Amazon, USD 1,200 en total", [
        _cotizar({"producto": "iPhone 16", "cantidad": 2, "tienda": "Amazon", "precio_unitario_usd": 600})])
    avisar((wamid, "sent"), ("wamid.otra", "delivered"))
    assert [p["type"] for p in enviados if "type" in p] == ["image"]
    assert "Opciones:" not in main.obtener_mensajes_chat(chat)[-1]["texto"]
    if estado == "read":
        avisar((wamid, "delivered"))
        assert not _interactivos(enviados) and not rechazar_menu
        assert "Opciones:" not in main.obtener_mensajes_chat(chat)[-1]["texto"]
    avisar(("wamid.otra", "read"), (wamid, estado))
    avisar((wamid, estado), (wamid, "read"))
    assert main.opcion_del_mensaje(chat, "1") == "modificar"
    if estado == "failed":
        assert [p["type"] for p in enviados if "type" in p] == ["image", "text"]
        cuerpo = _textos(enviados)[0]
        assert "COTIZACIÓN ESTIMADA" in cuerpo
        assert cuerpo.index("USD 1,506.00") < cuerpo.index("1. Modificar cotización")
        return
    assert [p["type"] for p in enviados if "type" in p] == ["image", "interactive"]
    menu = _interactivos(enviados)[0]
    assert _ids_botones(menu) == MENU
    assert menu["interactive"]["body"]["text"] == (
        "💰 Total estimado: *USD 1,506.00*\n\n¿Qué deseas hacer ahora? 😊\n\n"
        "1. Modificar cotización\n2. Nueva cotización\n3. Datos del almacén en Miami\n4. Hablar con un asesor"
    )


def test_orden_de_flyers_y_opciones_sin_menus_atrasados(turno, webhook, monkeypatch):
    """Envíos interceptados. Cada entrega libera solo el siguiente mensaje del mismo turno."""
    cliente, _, _ = webhook
    enviados = []
    chat = "PE.qa_secuencias"

    async def aceptar(payload):
        enviados.append(payload)
        return f"wamid.orden.{len(enviados)}"

    def confirmar(numero, estado="delivered"):
        aviso = {"id": f"wamid.orden.{numero}", "status": estado}
        evento = {"entry": [{"changes": [{"value": {"statuses": [aviso]}}]}]}
        assert _post_firmado(cliente, evento).status_code == 200

    monkeypatch.setattr(main, "_post_meta", aceptar)
    turno(chat, MENSAJE_SONY, [_cotizar(SONY)])
    assert len(enviados) == 1
    confirmar(1)
    assert _ids_botones(enviados[1]) == MENU
    turno(chat, "Datos del almacén en Miami", [])
    assert len(enviados) == 3 and "Miami" in enviados[2]["image"]["caption"]
    confirmar(3, "sent")
    assert len(enviados) == 3
    confirmar(3, "read")
    confirmar(3)
    assert len(enviados) == 4 and _ids_botones(enviados[3]) == MENU

    turno(chat, "¿Hacen envíos a provincias?", [
        _llamada("consultar_faq_comercial", tema="provincias"),
        _llamada("enviar_faq", ids=["KB-cobertura_provincias"])])
    assert len(enviados) == 5 and enviados[4]["text"]["body"] == main.INTRO_PROVINCIAS
    confirmar(5)
    assert len(enviados) == 6 and "Shalom" in enviados[5]["image"]["caption"]
    confirmar(6)
    assert len(enviados) == 7 and "Datos necesarios" in enviados[6]["interactive"]["body"]["text"]

    turno(chat, "Datos del almacén en Miami", [])
    turno(chat, "Nueva cotización", [])
    confirmar(8)
    assert len(enviados) == 9 and enviados[-1]["text"]["body"] == main.TEXTO_FORMATO_COTIZAR

    # Si fallan los pasos iniciales, aún se muestra la dirección antes de las opciones.
    import asyncio
    asyncio.run(main.enviar_pasos_compra(chat))
    assert len(enviados) == 10 and "4 pasos" in enviados[9]["text"]["body"]
    confirmar(10, "failed")
    assert len(enviados) == 11 and "Miami" in enviados[10]["image"]["caption"]
    confirmar(11, "failed")
    assert len(enviados) == 12 and enviados[11]["text"]["body"] == main.KB_GLOBEX["direccion_miami"]["contenido"]
    confirmar(12)
    assert len(enviados) == 13 and _ids_botones(enviados[12]) == ["cotizar", "asesor"]


def test_importe_coincide_en_imagen_pdf_menu_y_consola(turno, monkeypatch):
    """QA02 · §5 y §10. Sony de Amazon a USD 120 con 0,25 kg. Total USD 138."""
    chat = "PE.qa_sony"
    dibujado, filas = [], []
    dibujar, tabla = ImageDraw.ImageDraw.text, pdf_generator.Table

    def texto(self, xy, text, *args, **kwargs):
        dibujado.append(text)
        return dibujar(self, xy, text, *args, **kwargs)

    def conceptos(datos, *args, **kwargs):
        filas.extend(datos)
        return tabla(datos, *args, **kwargs)

    monkeypatch.setattr(ImageDraw.ImageDraw, "text", texto)
    monkeypatch.setattr(pdf_generator, "Table", conceptos)
    _, enviados = turno(chat, MENSAJE_SONY, [_cotizar(SONY)])
    _verificar_total(chat, enviados, 138)
    assert "PRODUCTO" not in dibujado and not any("(estimado)" in t for t in dibujado)
    assert sum("Audífonos Sony" in t for t in dibujado) == 1
    assert "TAX de la tienda" in dibujado and "USD 0.00" in dibujado and "USD 138.00" in dibujado
    assert ["TAX de la tienda", "USD 0.00"] in filas and ["TOTAL", "USD 138.00"] in filas
    assert "Te envío adjunto tu cotización referencial" in _contenido(enviados)


def test_multitienda_sin_pesos_no_copia_la_exencion_a_otras_lineas(turno):
    """QA03 · §2 y §3. Celular, mochila y dos polos. El 7 % solo se aplica a los polos."""
    chat = "PE.qa_mixto"
    _, enviados = turno(chat, "Celular, 1 unidad, Amazon, USD 100 en total\n"
                             "Mochila, 1 unidad, eBay, USD 60 en total\nPolos, 2 unidades, USD 80 en total", [
        _cotizar({"producto": "Celular", "tienda": "Amazon", "precio_unitario_usd": 100},
                 {"producto": "Mochila", "tienda": "eBay", "precio_unitario_usd": 60},
                 {"producto": "polos", "cantidad": 2, "precio_unitario_usd": 80})])
    lineas = borrador.leer(chat)["lineas"]
    assert [l["peso_kg"] for l in lineas] == pytest.approx([0.36, 0.95, 0.50])
    assert [l["precio_unitario_usd"] for l in lineas] == [100, 60, 40]
    # Mercancía 240, TAX 5,60, tributos 58,94, flete 16,29 y trámite 9.
    _verificar_total(chat, enviados, 329.83)


def test_dos_precios_pendientes_sin_perder_la_tercera_linea(turno):
    """QA04 · §4 y §10. Completar los precios del iPhone y los audífonos, conservar la casaca."""
    chat = "PE.qa_pendientes"
    datos = [{"producto": "iPhone 16", "cantidad": 2, "tienda": "Amazon"},
             {"producto": "Audífonos Sony", "tienda": "eBay"},
             {"producto": "Casaca Nike", "tienda": "Amazon", "precio_unitario_usd": 80}]
    _, pregunta = turno(chat, "iPhone 16, 2 unidades, Amazon\nAudífonos Sony, 1 unidad, eBay\n"
                             "Casaca Nike, 1 unidad, Amazon, USD 80 en total",
                        [_llamada("registrar_datos_pedido", productos=datos)])
    texto = _contenido(pregunta)
    assert "iPhone 16" in texto and "Audífonos Sony" in texto and "Casaca Nike" not in texto
    assert "Solo me faltan los precios en USD" in texto and "por unidad" in texto
    assert "precios" in texto and "peso" not in texto.lower() and len(_textos(pregunta)) == 1
    _, enviados = turno(chat, "iPhone 16, USD 600 por unidad\nAudífonos Sony, USD 120 en total", [
        _cotizar({**datos[0], "precio_unitario_usd": 600}, {**datos[1], "precio_unitario_usd": 120})])
    lineas = borrador.leer(chat)["lineas"]
    assert [(l["cantidad"], l["precio_unitario_usd"]) for l in lineas] == [(2, 600), (1, 120), (1, 80)]
    assert sum(m.get("type") == "image" for m in enviados) == 1


def test_editar_dos_y_derivar_la_version_actual(turno):
    """QA05 · §6, §7 y §9. Modificar 1 y 2, actualizar a USD 2.376,43 y hablar con un asesor."""
    chat = "PE.qa_editar"
    turno(chat, "iPhone 16, 2 unidades, Amazon, USD 600 por unidad\n"
                "Audífonos Sony, 1 unidad, eBay, USD 120 en total, 0,25 kg en total",
          [_cotizar({"producto": "iPhone 16", "cantidad": 2, "tienda": "Amazon", "precio_unitario_usd": 600},
                    {**SONY, "tienda": "eBay"})])
    _, elegidos = turno(chat, "Modificar 1 y 2", [])
    detalle = _contenido(elegidos)
    assert "Estos son los productos que seleccionaste para modificar" in detalle
    assert all(t in detalle for t in ("iPhone 16", "Audífonos Sony", "a modificar por línea",
                                      "0,68 kg en total", "estimado", "¿Qué deseas modificar?"))
    _, envios = turno(chat, "iPhone 16, cantidad: 3\nAudífonos Sony, precio: USD 100", [
        _llamada("editar_pedido", cambios=[{"numero": 1, "cantidad": 3}, {"numero": 2, "precio_usd": 100}])])
    assert [l["peso_kg"] for l in borrador.leer(chat)["lineas"]] == pytest.approx([1.02, .25])
    _verificar_total(chat, envios, 2376.43)
    assert "Cantidad actualizada de 2 a 3 unidades" in _contenido(envios)
    assert "Precio actualizado de USD 120" in _contenido(envios)
    _, asesor = turno(chat, "Hablar con un asesor", [])
    assert "Te comunicaré con un asesor y le enviaré tu cotización actualizada" in _contenido(asesor)
    assert not main.esta_bot_activo(chat)
    resumen = main.obtener_chat(chat)["resumen_caso"]
    assert "USD 2,376.43" in resumen and "Audífonos Sony" in resumen and "iPhone 16" in resumen


def test_agregar_confirmar_cancelar_eliminar_y_empezar_de_nuevo(turno):
    """QA06 · §6, §7, §9 y §10. Dos cotizaciones distintas, una sola versión por pedido al derivar."""
    import asyncio

    chat = "PE.qa_eliminar"
    turno(chat, MENSAJE_SONY, [_cotizar(SONY)])
    _, editar = turno(chat, "Modificar cotización", [])
    assert "Agregar más productos" in _contenido(editar)
    _, formato = turno(chat, "Agregar más productos", [])
    assert "envíame los datos de los nuevos productos" in _contenido(formato)
    assert _textos(formato)[-1].partition("*Ejemplo*\n")[2] == "iPad Air, 1 unidad, Amazon, USD 450"
    turno(chat, "Tablet, 1 unidad, eBay, USD 90 en total",
          [_cotizar({"producto": "Tablet", "tienda": "eBay", "precio_unitario_usd": 90})])
    antes = borrador.leer(chat)["lineas"]
    assert len(antes) == 2
    _, confirmar = turno(chat, "Eliminar 2", [])
    texto = _contenido(confirmar)
    assert "Tablet" in texto and "¿Estás seguro de que deseas eliminar este producto" in texto
    assert "Los demás productos se mantendrán en tu cotización" in texto
    assert _ids_botones(_interactivos(confirmar)[0]) == ["edit_si", "edit_no"]
    botones = _interactivos(confirmar)[0]["interactive"]["action"]["buttons"]
    si, no = [b["reply"]["title"] for b in botones]
    assert "Confirmar" in si and "Cancelar" in no and max(len(si), len(no)) <= 20
    turno(chat, "Cancelar", [])
    assert borrador.leer(chat)["lineas"] == antes
    turno(chat, "Eliminar 2", [])
    _, eliminado = turno(chat, "Confirmar eliminación", [])
    _verificar_total(chat, eliminado, 138)
    pdf_inicial = main.api_descargar_pdf(chat)
    assert pdf_inicial.status_code == 200
    _, nuevo = turno(chat, "Nueva cotización", [])
    assert not borrador.leer(chat)["lineas"] and main.TEXTO_FORMATO_COTIZAR in _textos(nuevo)
    assert not main.obtener_chat(chat)["cotizacion_total"]
    assert main.api_descargar_pdf(chat).status_code == 404
    with pytest.raises(main.HTTPException) as bloqueada:
        asyncio.run(main.api_enviar_proforma_pdf(main.AsesorChatPayload(chat_id=chat, nombre_asesor="QA")))
    assert bloqueada.value.status_code == 404

    _, oferta = turno(chat, "Mochila, 2 unidades, eBay, USD 60 por unidad, 1,90 kg en total", [
        _cotizar({"producto": "Mochila", "cantidad": 2, "tienda": "eBay", "precio_unitario_usd": 60, "peso_kg": 1.9})])
    _verificar_total(chat, oferta, 146.10)
    pdf_1, pdf_2 = (main.api_descargar_pdf(chat, numero=n) for n in (1, 2))
    assert pdf_1.status_code == pdf_2.status_code == 200
    assert pdf_inicial.path == pdf_1.path != pdf_2.path == main.api_descargar_pdf(chat).path
    turno(chat, "Hablar con un asesor", [])
    assert not main.esta_bot_activo(chat)
    resumen = main.obtener_chat(chat)["resumen_caso"]
    lineas = resumen.splitlines()
    indices = [i for i, linea in enumerate(lineas) if linea.startswith("*Cotización")]
    assert [lineas[i].split(":*", 1)[0] for i in indices] == ["*Cotización 1", "*Cotización 2"]
    primera, segunda = (lineas[i] for i in indices)
    assert all(t in primera for t in ("Audífonos Sony", "Amazon", "1 × USD 120.00", "0.25 kg", "total USD 138.00"))
    assert all(t in segunda for t in ("Mochila", "eBay", "2 × USD 60.00", "1.9 kg", "total USD 146.10"))
    assert "Tablet" not in primera + segunda and "Mochila" not in primera and "Sony" not in segunda
    for indice, flete in zip(indices, ("9.00", "17.10")):
        desglose = lineas[indice + 1]
        assert all(t in desglose for t in ("Productos USD 120.00", "TAX USD 0.00", f"Flete USD {flete}",
                                           "Trámite USD 9.00", "Tributos USD 0.00"))


def test_vaciar_y_retomar_desde_la_lista_sin_reemitir_proforma(turno, webhook, monkeypatch):
    chat = "PE.qa_vaciar"
    cliente, _, enviados = webhook
    turno(chat, MENSAJE_SONY, [])
    turno(chat, "Nueva cotización", [])
    turno(chat, "iPhone 16, 2 unidades, Amazon, USD 1,200 en total", [])
    turno(chat, "Eliminar 1", [])
    _, vacia = turno(chat, "✅ Confirmar", [])
    assert [m["type"] for m in vacia if "type" in m] == ["interactive"]
    mensaje = _interactivos(vacia)[0]["interactive"]
    assert mensaje["body"]["text"] == "Tu cotización quedó vacía.\n\n¿Qué deseas hacer ahora? 😊"
    assert [b["reply"] for b in mensaje["action"]["buttons"]] == [
        {"id": "cotizar", "title": "Cotizar envío"}, {"id": "retomar", "title": "Retomar cotización"}]
    assert not main.obtener_chat(chat)["cotizacion_total"] and not borrador.leer(chat)["lineas"]
    assert [c["total_usd"] for c in borrador.cotizaciones_emitidas(borrador.leer(chat))] == [138]
    assert main.api_descargar_pdf(chat, numero=1).status_code == 200
    assert main.api_descargar_pdf(chat, numero=2).status_code == 404
    assert main.api_descargar_pdf(chat).status_code == 404
    inmediato = main.construir_resumen(chat, "asesor")
    assert "Audífonos Sony" in inmediato and "iPhone 16" not in inmediato
    assert not any(main.edicion.pide_retomar(t) for t in ("Quiero una cotización", "Cotización", "¿Qué opciones tengo?"))

    anterior = borrador.leer(chat)["anteriores"][0]
    inicio = len(enviados)
    _post_firmado(cliente, _payload(chat, "wamid.qa_retomar", _boton("retomar", "Retomar cotización")))
    lista = _interactivos(enviados[inicio:])[0]["interactive"]
    assert lista["type"] == "list" and lista["body"]["text"] == "¿Cuál de tus cotizaciones quieres retomar?"
    assert lista["action"]["button"] == "Ver cotizaciones"
    filas = lista["action"]["sections"][0]["rows"]
    fecha = anterior["fecha"]
    assert len(filas) == 1 and filas[0]["id"].startswith("retomar_1_")
    assert filas == [{"id": filas[0]["id"], "title": "Cotización N.º 1",
                      "description": f"{fecha[8:10]}/{fecha[5:7]} · {fecha[11:16]} · USD 138.00\nAudífonos Sony"}]
    assert not borrador.leer(chat)["lineas"]
    inicio = len(enviados)
    seleccion = {"type": "interactive", "interactive": {"type": "list_reply", "list_reply": filas[0]}}
    # Un envío rechazado no cambia el pedido ni el PDF, y la lista sigue disponible para reintentar.
    async def rechazar(_payload):
        return False

    with monkeypatch.context() as contexto:
        contexto.setattr(main, "_post_meta", rechazar)
        _post_firmado(cliente, _payload(chat, "wamid.qa_rechazo", seleccion))
    assert not borrador.leer(chat)["lineas"] and not main.obtener_chat(chat)["cotizacion_total"]
    assert main.api_descargar_pdf(chat).status_code == 404
    _post_firmado(cliente, _payload(chat, "wamid.qa_elegida", seleccion))
    respuestas = [m for m in enviados[inicio:] if "type" in m]
    assert len(respuestas) == 1 and _ids_botones(respuestas[0]) == MENU
    assert respuestas[0]["interactive"]["body"]["text"] == (
        "Total estimado: *USD 138.00*\n\n¿Qué deseas hacer ahora? 😊\n\n"
        "1. Modificar cotización\n2. Nueva cotización\n3. Datos del almacén en Miami\n4. Hablar con un asesor"
    )
    assert main.obtener_chat(chat)["cotizacion_total"] == 138
    assert borrador.leer(chat)["ultima_cotizacion"]["fecha"] == fecha
    assert main.api_descargar_pdf(chat).path == main.api_descargar_pdf(chat, numero=1).path
    assert borrador.leer(chat)["ultima_cotizacion"]["archivo_pdf"] == anterior["archivo_pdf"]
    assert not any("iPhone 16, 2 unidades" in m["content"] for m in main.get_or_create_history(chat)
                   if m["role"] == "user")
    _, editar = turno(chat, "Modificar cotización", [])
    assert "Audífonos Sony" in _contenido(editar) and "iPhone 16" not in _contenido(editar)
    _post_firmado(cliente, _payload(chat, "wamid.qa_lista_vieja", seleccion))
    assert borrador.leer(chat)["edicion"]["modo"] == "elegir"
    assert [c["total_usd"] for c in borrador.cotizaciones_emitidas(borrador.leer(chat))] == [138]
    turno(chat, "Cancelar", [])
    turno(chat, "Nueva cotización", [])
    turno(chat, "Mochila, 2 unidades, eBay, USD 60 por unidad, 1,90 kg en total", [])
    assert [c["numero"] for c in borrador.cotizaciones_emitidas(borrador.leer(chat))] == [1, 3]
    turno(chat, "Hablar con un asesor", [])
    resumen = main.obtener_chat(chat)["resumen_caso"]
    assert "Audífonos Sony" in resumen and "Mochila" in resumen
    assert "iPhone 16" not in resumen and "Cotización 2" not in resumen


def test_flyer_miami_sin_entrega_ni_derivacion(turno):
    """QA07 · §1, §8 y §10. Pedido literal del formato inicial y datos del almacén en Miami."""
    chat = "PE.qa_miami"
    _, oferta = turno(chat, "iPhone 16, 2 unidades, Amazon, USD 1,200 en total\n\n"
                            "Audífonos Sony, 2 unidades, eBay, USD 120 por unidad, 0,50 kg en total", [
        _cotizar({"producto": "iPhone 16", "cantidad": 2, "tienda": "Amazon", "precio_unitario_usd": 1200},
                 {**SONY, "tienda": "eBay", "cantidad": 2, "peso_kg": .50})])
    lineas = borrador.leer(chat)["lineas"]
    assert [(l["cantidad"], l["precio_unitario_usd"]) for l in lineas] == [(2, 600), (2, 120)]
    assert [l["peso_kg"] for l in lineas] == pytest.approx([.68, .50])
    _verificar_total(chat, oferta, 1805.22)
    _, envios = turno(chat, "Datos del almacén en Miami", [])
    assert [p["subida_media"] for p in envios if "subida_media" in p] == ["flyer_direccion_miami.jpg"]
    mensaje = _interactivos(envios)[-1]
    menu = mensaje["interactive"]
    assert menu["type"] == "list" and menu["action"]["button"] == "Ver opciones"
    assert _ids_botones(mensaje) == MENU
    assert [fila["title"] for fila in menu["action"]["sections"][0]["rows"]] == TITULOS
    assert menu["body"]["text"] == (
        "¿Qué deseas hacer ahora? 😊\n\n"
        "1. Modificar cotización\n2. Nueva cotización\n3. Datos del almacén en Miami\n4. Hablar con un asesor"
    )
    assert [p["type"] for p in envios if "type" in p] == ["image", "interactive"]
    leyenda = _contenido(envios)
    assert all(t in leyenda for t in ("dirección del flyer", "Dirección de envío", "Nombre del destinatario",
                                      "GX / tu nombre y apellido", "Miami"))
    assert not any(t in leyenda.lower() for t in ("tax free", "suite 101", "vuelos", "recibirás"))
    assert main.esta_bot_activo(chat) and not borrador.leer(chat).get("compra")
    _, aclaracion = turno(chat, "¿Y si la tienda no acepta la barra?", [])
    assert "GX Ana Pérez" in _contenido(aclaracion)
    assert _ids_botones(_interactivos(aclaracion)[0]) == MENU
    _, siguiente = turno(chat, "¿Ya compré y ahora?", [])
    assert "número de seguimiento" in _contenido(siguiente)
    assert _ids_botones(_interactivos(siguiente)[0]) == MENU
    _, edicion = turno(chat, "1", [])
    assert all(t in _contenido(edicion) for t in ("1. iPhone 16", "2. Audífonos Sony", "Modificar 1 y 2"))
    assert borrador.leer(chat)["ultima_cotizacion"]["total_usd"] == pytest.approx(1805.22)


def test_miami_por_escrito_y_dudas_sobre_gx(turno):
    chat = "PE.qa_miami_dudas"
    _, envios = turno(chat, "¿Cómo envío mis paquetes a su almacén de Miami?", [])
    assert [p["type"] for p in envios if "type" in p] == ["image", "interactive"]
    assert "GX / tu nombre y apellido" in _contenido(envios)
    assert _ids_botones(_interactivos(envios)[0]) == ["cotizar_otro", "asesor"]
    for pregunta, esperado in (
        ("¿Qué es GX?", "identificar tu paquete"),
        ("¿Y si no acepta la barra?", "GX Ana Pérez"),
        ("Ya compré y olvidé poner GX", "Hablar con un asesor"),
    ):
        _, envios = turno(chat, pregunta, [])
        assert [p["type"] for p in envios if "type" in p] == ["interactive"]
        assert esperado in _contenido(envios)
        assert _ids_botones(_interactivos(envios)[0]) == ["cotizar_otro", "asesor"]
    assert main.esta_bot_activo(chat)
    assert not main.faq_globex.consulta_miami("¿Cómo envío mi paquete a Arequipa?", True)
    assert not main.faq_globex.consulta_miami("¿Y si no lo puse?")


def test_provincias_envia_un_flyer_y_cinco_datos(turno):
    """QA08 · §8. Envíos a provincias por Shalom u otra empresa y botón Cotizar envío."""
    _, envios = turno("PE.qa_provincias", "¿Hacen envíos a provincias?", [
        _llamada("consultar_faq_comercial", tema="provincias"),
        _llamada("enviar_faq", ids=["KB-cobertura_provincias"])])
    assert [p["subida_media"] for p in envios if "subida_media" in p] == ["flyer_shalom_tarifas_provincia.jpg"]
    texto = _contenido(envios)
    assert all(t in texto for t in ("Nombre y apellidos", "Número de DNI", "Provincia o ciudad",
                                    "Empresa de transporte (Shalom", "Agencia de recojo (si la conoce)"))
    assert "S/" not in texto and _ids_botones(_interactivos(envios)[-1]) == ["cotizar"]
    _, siguientes = turno("PE.qa_provincias", "Quiero enviar mi pedido", [
        _llamada("registrar_envio_provincia"), _respuesta(content="¿A qué ciudad lo enviamos?")])
    assert "¿A qué ciudad lo enviamos?" in _contenido(siguientes)
    assert "Miami" not in _contenido(siguientes)


def test_peso_real_sustituye_a_la_estimacion_sin_volver_a_multiplicarlo(turno):
    """QA09 · §3 y §10. Dos unidades sin referencia y corrección posterior a 1,4 kg en total."""
    chat = "PE.qa_peso_real"
    _, primera = turno(chat, "Artefactos XYZ, 2 unidades, Amazon, USD 90 en total", [
        _cotizar({"producto": "artefactos XYZ", "cantidad": 2, "tienda": "Amazon", "precio_unitario_usd": 90})])
    _verificar_total(chat, primera, 117)
    assert borrador.leer(chat)["lineas"][0]["peso_kg"] == 2
    _, corregida = turno(chat, "1,4 kg en total", [
        _llamada("editar_pedido", cambios=[{"numero": 1, "peso_kg": 1.4, "peso_es": "total"}])])
    _verificar_total(chat, corregida, 111.60)
    linea = borrador.leer(chat)["lineas"][0]
    assert linea["peso_kg"] == pytest.approx(1.4) and linea["origen_peso"] == "cliente"
