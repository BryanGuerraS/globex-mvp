"""Correcciones pedidas por Globex tras la reunión con Miguel y Diego (18/12/2026)."""

import asyncio
import json

import pytest

import borrador
import envio_provincia
import main
import pdf_generator
from pricing_engine import GlobexPricingEngine as E
from tests.test_tool_calling import _respuesta, _tool_call
from tests.test_ux import _boton, _payload, _post_firmado, _textos, turno, webhook  # noqa: F401  (fixtures)
from validaciones import validar_productos


def _texto(t):
    return {"type": "text", "text": {"body": t}}


# ---------- 7 y 8: menú con solo "Cotizar envío" y formato sin ejemplo ----------

def test_menu_inicial_solo_con_cotizar_envio():
    assert main.BOTONES_MENU == [("cotizar", "Cotizar envío")]
    assert all(i != "rastrear" for i, _ in main.BOTONES_RECUPERACION)


def test_formato_para_cotizar_pide_los_datos_con_dos_ejemplos():
    f = main.TEXTO_FORMATO_COTIZAR
    for dato in ("Producto", "Tienda", "Cantidad", "Precio en USD", "Peso en kg", "TAX de la tienda"):
        assert dato in f
    assert "por unidad o el total" in f and "1. Camiseta Nike" in f and "2. Audífonos Sony" in f
    assert "TAX total USD 20" in f and "%" not in f  # el TAX va como importe, no como porcentaje


# ---------- 12: "Cotizar otro" empieza un pedido nuevo al instante ----------

def test_cotizar_otro_reinicia_el_pedido_y_envia_el_formato(webhook):  # noqa: F811
    cliente, encolados, enviados = webhook
    chat = "51900000301"
    main.registrar_mensaje_entrante(chat, "Ana", "hola")
    borrador.guardar(chat, {"lineas": [{"id": "P1", "producto": "mochila"}], "peso_total_kg": 1, "pendientes": []},
                     {"aceptada": True, "total_usd": 90})
    _post_firmado(cliente, _payload(chat, "wamid.co1", _boton("cotizar_otro", "Cotizar otro")))
    datos = borrador.leer(chat)
    assert datos["lineas"] == [] and datos["ultima_cotizacion"] is None and datos["peso_total_kg"] is None
    assert _textos(enviados)[-1] == main.TEXTO_FORMATO_COTIZAR and encolados == []


def test_boton_con_el_chat_en_manos_del_asesor_no_queda_en_visto(webhook):  # noqa: F811
    cliente, encolados, enviados = webhook
    chat = "51900000302"
    _post_firmado(cliente, _payload(chat, "wamid.co2", _boton("asesor", "Hablar con asesor")))
    antes = len(_textos(enviados))
    # Texto justo después de derivar: el mensaje de derivación ya avisó, no se repite
    _post_firmado(cliente, _payload(chat, "wamid.co3", _texto("gracias")))
    assert len(_textos(enviados)) == antes
    # Un botón (p. ej. "Cotizar otro" de un mensaje anterior) recibe el aviso de continuidad, una vez
    _post_firmado(cliente, _payload(chat, "wamid.co4", _boton("cotizar_otro", "Cotizar otro")))
    assert _textos(enviados)[-1] == main.TEXTO_CONTINUIDAD
    _post_firmado(cliente, _payload(chat, "wamid.co5", _boton("cotizar_otro", "Cotizar otro")))
    assert _textos(enviados).count(main.TEXTO_CONTINUIDAD) == 1
    assert encolados == []  # el bot no responde en paralelo con el asesor


# ---------- 13: espera con tope y un turno a la vez ----------

def test_la_espera_de_agrupacion_tiene_tope():
    assert main.espera_agrupacion(None, 100.0) == 5.0
    assert main.espera_agrupacion(100.0, 103.0) == 5.0      # 3 s después del primero: 5 s más
    assert main.espera_agrupacion(100.0, 109.0) == 3.0      # no pasa de 12 s desde el primero
    assert main.espera_agrupacion(100.0, 130.0) == 0.0


def test_un_mensaje_nuevo_no_cancela_la_respuesta_en_curso(monkeypatch):
    procesados = []

    async def procesar_lento(chat_id, nombre, texto):
        await asyncio.sleep(0.2)
        procesados.append(texto)

    monkeypatch.setattr(main, "procesar_mensaje_consolidado", procesar_lento)

    async def escenario():
        chat = "PE.lock1"
        main.message_buffer[chat] = ["primero"]
        t1 = asyncio.create_task(main.debounce_mensajes(chat, "Ana", 0))
        await asyncio.sleep(0.05)
        assert chat in main._procesando  # respondiendo el primero
        main.message_buffer[chat].append("segundo")
        t2 = asyncio.create_task(main.debounce_mensajes(chat, "Ana", 0))
        await asyncio.gather(t1, t2)

    asyncio.run(escenario())
    assert procesados == ["primero", "segundo"]


# ---------- 11: tax free de Amazon y eBay ----------

def test_amazon_y_ebay_van_tax_free_y_las_otras_tiendas_con_su_tax():
    texto = ["Una mochila de Amazon de 200 dólares de 1 kg y una casaca de Zara de 100 dólares de 1 kg"]
    productos, _ = validar_productos({"productos": [
        {"producto": "mochila", "tienda": "Amazon", "precio_unitario_usd": 200, "peso_kg": 1},
        {"producto": "casaca", "tienda": "Zara", "precio_unitario_usd": 100, "peso_kg": 1}]}, texto)
    assert productos[0]["tax"] == 0.0 and productos[0]["tax_free"] is True
    assert productos[1]["tax"] is None and productos[1]["tax_free"] is False  # 7 % de referencia
    r = E.calcular_pedido(productos)
    # Base = 200 + 0 + 100 + 7 = 307 >= 200: tributos 24 % de 307 = 73.68
    assert r["boleta"] == 307.0 and r["tributos_aprox"] == 73.68 and r["tax_free"] is True


def test_ejemplo_de_globex_amazon_de_200_paga_tributos_sin_tax():
    productos, _ = validar_productos({"productos": [
        {"producto": "monitor", "tienda": "Amazon", "precio_unitario_usd": 200, "peso_kg": 1}]},
        ["Un monitor de Amazon de 200 dólares, 1 kg"])
    r = E.calcular_pedido(productos)
    assert r["tax_tienda"] == 0 and r["tributos_aprox"] == 48.0  # 24 % de 200 (USD 200 exactos también aplica)


def test_la_tienda_tax_free_tiene_que_estar_en_el_texto_del_cliente():
    productos, _ = validar_productos({"productos": [
        {"producto": "casaca", "tienda": "Amazon", "precio_unitario_usd": 100, "peso_kg": 1}]},
        ["Una casaca de 100 dólares, 1 kg"])
    assert productos[0]["tax_free"] is False and productos[0]["tax"] is None


def test_la_cotizacion_avisa_el_tax_free_antes(turno):  # noqa: F811
    _, enviados = turno("PE.tf1", "Un monitor de Amazon de 150 dólares, 1 kg", [
        _respuesta(tool_calls=[_tool_call("c1", "calcular_cotizacion", {"productos": [
            {"producto": "monitor", "tienda": "Amazon", "precio_unitario_usd": 150, "peso_kg": 1}]})])])
    textos = _textos(enviados)
    assert textos[0] == main.TEXTO_TAX_FREE  # antes de la proforma
    assert borrador.leer("PE.tf1")["lineas"][0]["tax"]["estado"] == borrador.TAX_FREE


# ---------- 6: corregir no duplica el producto ----------

def test_corregir_el_precio_no_crea_otra_mochila():
    args = {"productos": [
        {"producto": "Mochila", "tienda": "Amazon", "precio_unitario_usd": 120, "peso_kg": 1},
        {"producto": "Casaca", "tienda": "Zara", "precio_unitario_usd": 90, "peso_kg": 1},
        {"producto": "mochila", "tienda": "amazon", "precio_unitario_usd": 109.9, "peso_kg": 1}]}
    limpio = main.sin_productos_duplicados(args, "perdón, la mochila cuesta 109.90")
    assert [p["precio_unitario_usd"] for p in limpio["productos"]] == [90, 109.9]
    # Si dice que agrega otra, se respeta
    assert main.sin_productos_duplicados(args, "agrégale otra mochila de 109.90") == args


# ---------- 9: pregunta por una condición frente a un pedido concreto ----------

def test_pregunta_por_receta_se_explica_sin_derivar(turno):  # noqa: F811
    _, enviados = turno("PE.rec1", "¿Puedo traer vitaminas?", [])
    assert "receta médica visada" in _textos(enviados)[0]
    assert main.obtener_chat("PE.rec1")["bot_activo"] == 1


def test_pedido_concreto_con_receta_deriva(turno):  # noqa: F811
    turno("PE.rec2", "Quiero traer vitaminas Centrum de 40 dólares", [])
    assert main.obtener_chat("PE.rec2")["bot_activo"] == 0


# ---------- 1: qué es Globex ----------

def test_que_es_globex_diferencia_la_empresa_del_asistente(turno):  # noqa: F811
    _, enviados = turno("PE.qe1", "¿Qué es Globex?", [
        _respuesta(tool_calls=[_tool_call("f1", "consultar_faq_comercial", {"tema": "que_es_globex"})])])
    cuerpo = enviados[-1]["interactive"]["body"]["text"]
    assert "*Globex* es un courier" in cuerpo and "*Globix*" in cuerpo and "almacén en Miami" in cuerpo
    assert main.obtener_chat("PE.qe1")["bot_activo"] == 1


# ---------- 3, 4 y 10: envío a provincias ----------

def _envio(turno, chat, texto, args):  # noqa: F811
    return turno(chat, texto, [_respuesta(tool_calls=[_tool_call("e1", "registrar_envio_provincia", args)]),
                               _respuesta(content="¿Me indicas lo que falta? 😊")])


def test_envio_a_provincia_pide_lo_que_falta_y_envia_el_flyer_una_vez(turno):  # noqa: F811
    _, enviados = _envio(turno, "PE.prov1", "Quiero enviarlo a Arequipa por Shalom",
                         {"destino": "Arequipa", "empresa_transporte": "Shalom"})
    flyers = [p["image"]["caption"] for p in enviados if p.get("type") == "image"]
    assert flyers == [main.leyenda_flyer_shalom("Shalom")] and "envío por Shalom" in flyers[0]
    datos = borrador.leer("PE.prov1")["envio_provincia"]
    assert datos["destino"] == "Arequipa" and envio_provincia.faltantes(datos) == ["nombre_destinatario", "dni"]
    assert main.obtener_chat("PE.prov1")["bot_activo"] == 1  # no deriva mientras falten datos
    _, enviados = _envio(turno, "PE.prov1", "El destinatario es Ana Pérez",
                         {"nombre_destinatario": "Ana Pérez"})
    assert not [p for p in enviados if p.get("type") == "image"]  # el flyer va una sola vez


def test_un_solo_apellido_se_pide_una_vez_y_luego_continua(turno):  # noqa: F811
    _envio(turno, "PE.prov2", "Para Ana Pérez, DNI 12345678, en Cusco por Shalom",
           {"nombre_destinatario": "Ana Pérez", "dni": "12345678", "destino": "Cusco", "empresa_transporte": "Shalom"})
    # Primero pide el segundo apellido (opcional) y no deriva
    assert main.obtener_chat("PE.prov2")["bot_activo"] == 1
    assert borrador.leer("PE.prov2")["envio_provincia"]["pidio_segundo_apellido"] is True
    # No lo da: continúa y deriva con el resumen del envío
    _, enviados = _envio(turno, "PE.prov2", "No tengo el segundo apellido", {})
    assert main.obtener_chat("PE.prov2")["bot_activo"] == 0
    resumen = main.obtener_chat("PE.prov2")["resumen_caso"]
    assert "*Envío a provincia:* destinatario Ana Pérez · DNI 12345678 · Cusco · Shalom" in resumen
    assert "Coordinar el despacho a la agencia Shalom" in resumen


def test_otra_empresa_de_transporte_no_aplica_shalom(turno):  # noqa: F811
    llm, enviados = _envio(turno, "PE.prov3", "Quiero enviarlo a Trujillo por Olva",
                           {"destino": "Trujillo", "empresa_transporte": "Olva"})
    resultado = json.loads(llm.llamadas[1][-1]["content"])
    assert "no es Shalom" in resultado["instruccion"] and "derives" in resultado["instruccion"]
    flyers = [p["image"]["caption"] for p in enviados if p.get("type") == "image"]
    assert len(flyers) == 1 and "corresponde a Shalom" in flyers[0] and "Olva" in flyers[0]
    assert main.obtener_chat("PE.prov3")["bot_activo"] == 1
    _envio(turno, "PE.prov3", "Para Luis Alberto Quispe Mamani, DNI 87654321",
           {"nombre_destinatario": "Luis Alberto Quispe Mamani", "dni": "87654321"})
    resumen = main.obtener_chat("PE.prov3")["resumen_caso"]
    assert "Coordinar las condiciones y la tarifa de Olva (no aplica la tarifa de Shalom)" in resumen


def test_corregir_el_nombre_conserva_los_demas_datos():
    datos = envio_provincia.actualizar(None, {"nombre_destinatario": "Ana Perez", "dni": "12345678",
                                              "destino": "Piura"}, ["Ana Perez, DNI 12345678, Piura"])
    datos = envio_provincia.actualizar(datos, {"nombre_destinatario": "Ana María Pérez Ruiz"},
                                       ["Ana Perez, DNI 12345678, Piura", "perdón, es Ana María Pérez Ruiz"])
    assert datos["nombre_destinatario"] == "Ana María Pérez Ruiz" and datos["dni"] == "12345678"
    assert datos["destino"] == "Piura"


def test_el_dni_tiene_que_estar_en_el_texto():
    assert isinstance(envio_provincia.actualizar(None, {"dni": "11112222"}, ["mi dni es 12345678"]), str)


# ---------- 5: PDF sin explicaciones ni fórmulas ----------

def test_pdf_solo_con_conceptos_e_importes(tmp_path, monkeypatch):
    monkeypatch.setattr(pdf_generator, "PDF_DIR", str(tmp_path))
    tablas = []
    original = pdf_generator.Table

    def capturar(datos, *a, **k):
        tablas.append(datos)
        return original(datos, *a, **k)

    monkeypatch.setattr(pdf_generator, "Table", capturar)
    calculo = E.calcular_pedido([{"producto": "Mochila", "tienda": "Amazon", "precio_unitario": 120,
                                  "cantidad": 1, "peso_kg": 1.5, "tax": 0, "tax_free": True}])
    pdf_generator.generar_pdf_cotizacion("PE.pdf1", "Ana", calculo)
    detalle = next(t for t in tablas if t and t[0] == ["CONCEPTO", "IMPORTE (USD)"])
    assert [fila[0] for fila in detalle] == ["CONCEPTO", "Mochila (Amazon) · 1.5 kg", "TAX de la tienda", "Flete",
                                            "Trámite aduanero", "Tributos de importación", "TOTAL"]
    assert all(len(fila) == 2 for fila in detalle)  # sin columna de explicaciones ni fórmulas
    assert detalle[-1][1] == f"USD {calculo['costo_total']:,.2f}"


def test_hablar_con_asesor_va_siempre_al_final():
    for menu in (main.BOTONES_MENU, main.BOTONES_POST_COTIZACION, main.BOTONES_RECUPERACION, main.BOTONES_POST_FAQ):
        ids = [i for i, _ in menu]
        assert "asesor" not in ids[:-1]


def test_continuar_la_compra_da_pasos_y_direccion_sin_llm(webhook):
    """Pedido del usuario (18/12): "Continuar la compra" reemplaza a "¿Cómo compro?" y responde al instante."""
    cliente, encolados, enviados = webhook
    for id_ in ("continuar_compra", "como_compro"):  # el id antiguo sigue funcionando
        antes = len(enviados)
        r = _post_firmado(cliente, _payload(f"PE.cc{id_}", f"wamid.{id_}", _boton(id_, "x")))
        assert r.json()["status"] == "purchase_steps_sent"
        nuevos = [p for p in enviados[antes:] if p.get("type") in ("text", "interactive")]
        assert "4 pasos" in nuevos[0]["text"]["body"]
        assert "7270 NW 35th Terrace" in nuevos[1]["interactive"]["body"]["text"]
        ids = [b["reply"]["id"] for b in nuevos[1]["interactive"]["action"]["buttons"]]
        assert ids == ["cotizar", "asesor"]  # sin cotización previa no hay nada que agregar ni modificar
        assert [p["image"]["caption"] for p in enviados[antes:] if p.get("type") == "image"] == \
            [main.FLYERS["direccion_miami"][1]]
        assert all(main.contar_emojis(t) <= main.MAX_EMOJIS_POR_MENSAJE for t in
                   (nuevos[0]["text"]["body"], nuevos[1]["interactive"]["body"]["text"]))
    assert not encolados  # no pasó por el LLM


def test_fuera_de_alcance_insistente_ofrece_asesor(turno):
    """Agente de caminos (18/12): si insiste con un tema ajeno, también se le ofrece el asesor."""
    def ajeno(cid):
        return turno("PE.ajeno", "¿Y el resultado del partido?",
                     [_respuesta(tool_calls=[_tool_call(cid, "fuera_de_alcance", {"tema": "fútbol"})])])
    _, primero = ajeno("a1")
    main.registrar_mensaje_saliente("PE.ajeno", "bot", main.TEXTO_FUERA_DE_ALCANCE, None)
    _, segundo = ajeno("a2")
    ids = lambda env: [b["reply"]["id"] for p in env if p.get("type") == "interactive"  # noqa: E731
                       for b in p["interactive"]["action"].get("buttons", [])]
    assert ids(primero) == ["cotizar"] and ids(segundo) == ["cotizar", "asesor"]


def test_derivacion_de_un_reclamo_va_sin_emojis(turno):
    """Agente de caminos (18/12): el reclamo se derivaba con 🙌 y 😊 (regla: sin emojis si el cliente reclama)."""
    _, enviados = turno("PE.reclamo", "Mi paquete llegó DAÑADO, exijo una solución ya!!",
                        [_respuesta(tool_calls=[_tool_call("d1", "derivar_a_asesor", {"motivo": "reclamo"})])])
    texto = _textos(enviados)[-1]
    assert "asesor" in texto and main.contar_emojis(texto) == 0


def test_pregunta_y_falta_el_peso_no_usa_el_atajo():
    """CAM-14 (21/12): 'tablet de Walmart de USD 300. ¿Cuánto demora?' -> se responde la pregunta y el peso
    se pide al final, en vez de pedir solo el peso."""
    import json
    import main
    estado = {"pesos_referenciales": [], "candidatos_faq": [], "previas_del_bot": []}
    texto = "Es para una tablet de Walmart de USD 300. ¿Cuánto demora en llegar?"
    args = json.dumps({"productos": [{"producto": "tablet", "tienda": "Walmart", "precio_unitario_usd": 300,
                                      "cantidad": 1}]})
    resultado, final = main.ejecutar_herramienta("registrar_datos_pedido", args, "PE.prueba-cam14", texto,
                                                 [texto], estado)
    assert final is None and estado.get("pedir_peso_al_final")
