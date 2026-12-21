"""Agente de caminos del cliente: chequeos de fluidez y conducción del webhook real, con un LLM falso."""
import asyncio
import json
import os

import httpx

import main
from evaluacion import agente_caminos as ag
from tests.test_tool_calling import LLMFalso, _respuesta, _tool_call


def _fijos():
    return {"RESPUESTA_ERROR": main.RESPUESTA_ERROR, "TEXTO_CONTINUIDAD": main.TEXTO_CONTINUIDAD,
            "TEXTO_FORMATO_COTIZAR": main.TEXTO_FORMATO_COTIZAR, "contar_emojis": main.contar_emojis}


def _m(texto, botones=(), tipo=None):
    return {"tipo": tipo or ("botones" if botones else "texto"), "texto": texto, "botones": list(botones), "filas": []}


def _fallas(turnos):
    return {c["chequeo"]: c["detalle"] for c in ag.revisar_fluidez({"turnos": turnos}, _fijos()) if not c["ok"]}


def test_conversacion_fluida_no_tiene_fallas():
    turnos = [
        {"accion": {"texto": "Hola"}, "respuestas": [_m("¡Hola! Soy Globix 😊", [("cotizar", "Cotizar envío")])]},
        {"accion": {"boton": "Cotizar envío"}, "boton_disponible": True,
         "respuestas": [_m(main.TEXTO_FORMATO_COTIZAR)]},
        {"accion": {"texto": "Casaca, USD 80, 1 kg"},
         "respuestas": [_m("Total USD 103.60", tipo="proforma"),
                        _m("Listo", [("cotizar_otro", "Cotizar otro"), ("asesor", "Hablar con asesor")])]},
    ]
    assert _fallas(turnos) == {}


def test_detecta_silencio_callejon_repregunta_y_botones():
    turnos = [
        {"accion": {"texto": "Una casaca de USD 80, pesa 1 kg"}, "respuestas": []},
        {"accion": {"texto": "¿y?"}, "respuestas": [_m("Perfecto, anotado.")]},
        {"accion": {"texto": "ok"}, "respuestas": [_m("¿Cuánto pesa aproximadamente en kg? 📦")]},
        {"accion": {"boton": "Cotizar otro"}, "boton_disponible": False,
         "respuestas": [_m("Elige", [("asesor", "Hablar con asesor"), ("cotizar", "Cotizar envío")])]},
    ]
    fallas = _fallas(turnos)
    assert {"sin_silencio", "sin_callejon", "no_repregunta", "boton_disponible", "botones_validos"} <= set(fallas)


def test_tras_derivar_solo_un_aviso_y_el_gracias_del_nombre():
    gracias = "¡Gracias, Ana! Tu asesor te escribirá en breve por este chat. 🙌"
    turnos = [
        {"accion": {"texto": "Ana"}, "bot_activo_antes": False, "respuestas": [_m(gracias)]},
        {"accion": {"texto": "hola"}, "bot_activo_antes": False, "respuestas": [_m(main.TEXTO_CONTINUIDAD)]},
    ]
    assert _fallas(turnos) == {}
    turnos.append({"accion": {"texto": "?"}, "bot_activo_antes": False,
                   "respuestas": [_m(main.TEXTO_CONTINUIDAD), _m("Claro, te cuento…")]})
    assert "pausa_tras_derivar" in _fallas(turnos)


def test_resultado_esperado():
    conv = {"derivado": True, "turnos": [
        {"accion": {"texto": "x"}, "respuestas": [_m("*Total estimado: USD 148.20*", tipo="proforma")]}]}
    ok = {c["chequeo"]: c["ok"] for c in ag.revisar_resultado(
        conv, {"cotiza": True, "total_usd": 148.20, "deriva": True, "max_turnos_hasta_cotizar": 1})}
    assert all(ok.values())
    mal = ag.revisar_resultado(conv, {"total_usd": 150.00, "deriva": False})
    assert not any(c["ok"] for c in mal)


def test_caminos_del_catalogo_son_validos():
    with open(ag.CAMINOS, encoding="utf-8") as f:
        caminos = json.load(f)["caminos"]
    titulos = {t for _, t in main.BOTONES_MENU + main.BOTONES_POST_COTIZACION + main.BOTONES_RECUPERACION
               + main.BOTONES_POST_PASOS_COMPRA}
    assert len({c["id"] for c in caminos}) == len(caminos)
    for c in caminos:
        assert c["acciones"] and c["esperado"]
        for a in c["acciones"]:
            assert ("boton" in a) != ("texto" in a)
            if "boton" in a:
                assert a["boton"] in titulos, a


def test_agente_recorre_el_webhook_real(monkeypatch, bloquear_meta):
    """Saludo → botón Cotizar envío (sin LLM) → datos → cotización → Continuar la compra, por el webhook firmado."""
    llm = LLMFalso([
        _respuesta(tool_calls=[_tool_call("t1", "mostrar_menu", {})]),
        _respuesta(tool_calls=[_tool_call("t2", "calcular_cotizacion", {"productos": [
            {"producto": "casaca", "tienda": "Zara", "precio_unitario_usd": 80, "cantidad": 1, "peso_kg": 1}]})]),
    ])
    monkeypatch.setattr(main, "client", type("C", (), {"chat": type("X", (), {"completions": llm})()})())
    for nombre in ("generar_imagen_proforma", "ESPERA_AGRUPACION_S", "ESPERA_MAXIMA_S"):
        monkeypatch.setattr(main, nombre, getattr(main, nombre))  # el agente los cambia: se restauran al final
    agente = ag.Agente(main)

    async def correr():
        transporte = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transporte, base_url="http://agente") as http:
            return await agente.conversar(http, "PE.agentetest1", [
                {"texto": "Hola"}, {"boton": "Cotizar envío"}, {"texto": "Casaca de Zara, USD 80, 1 kg"},
                {"boton": "Continuar la compra"}], "Cliente Prueba")

    conv = asyncio.run(correr())
    assert [t["boton_disponible"] for t in conv["turnos"]] == [None, True, None, True]
    assert conv["turnos"][1]["respuestas"][0]["texto"] == main.TEXTO_FORMATO_COTIZAR
    assert any(r["tipo"] == "proforma" for r in conv["turnos"][2]["respuestas"])
    assert "7270 NW 35th Terrace" in conv["turnos"][3]["respuestas"][-1]["texto"]
    fallas = {c["chequeo"]: c["detalle"] for c in ag.revisar_fluidez(conv, agente.textos_fijos()) if not c["ok"]}
    assert fallas == {}


def test_detecta_que_vuelve_a_pedir_el_peso_tras_no_se():
    turnos = [
        {"accion": {"texto": "unas nike de USD 120"}, "respuestas": [_m("¿Cuánto pesa aproximadamente en kg? 📦")]},
        {"accion": {"texto": "no sé el peso"}, "respuestas": [_m("¿Podrías indicarme el peso aproximado en kg? 📦")]},
    ]
    assert "no_repregunta" in _fallas(turnos)


def test_clientes_simulados_son_variados_y_validos():
    clientes = ag.cargar_clientes()
    assert len({c["id"] for c in clientes}) == len(clientes) >= 40
    assert {c["tipo"] for c in clientes} == set(ag.TIPOS_CLIENTE) - {"inventado"}
    for c in clientes:
        assert c["objetivo"] and c["estilo"] and c["esperado"]


def test_inventar_clientes_con_llm_falso():
    from types import SimpleNamespace
    contenido = json.dumps({"clientes": [
        {"objetivo": "Traer un piano de cola", "estilo": "en verso", "esperado": "Derivar"},
        {"estilo": "sin objetivo"}]})
    llm = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **k: SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content="Aquí van: " + contenido))]))))
    inventados = ag.inventar_clientes(llm, "modelo", 5)
    assert inventados == [{"id": "INV-01", "tipo": "inventado", "estilo": "en verso",
                           "objetivo": "Traer un piano de cola", "esperado": "Derivar"}]


def test_conversacion_vacia_no_cuenta_como_falla():
    """CS-32 (21/12): el cliente simulado no escribió nada y el auditor marcó a Globix como incorrecto."""
    from evaluacion.agente_caminos import _correctos, _fluidos
    convs = [{"fluido": True, "correcto": True}, {"fluido": None, "correcto": None, "sin_conversacion": True}]
    assert _fluidos(convs) == "1/1 (1 sin conversación)"
    assert _correctos(convs) == "1/1 (1 sin calificar)"
