"""Consola de asesores en el celular: detección del dispositivo y vista de una pantalla a la vez."""

from pathlib import Path

import pytest

from dispositivo import es_movil_por_agente

RAIZ = Path(__file__).resolve().parent.parent

ANDROID = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
IPAD = "Mozilla/5.0 (iPad; CPU OS 18_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.1 Mobile/15E148 Safari/604.1"
WINDOWS = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"


@pytest.mark.parametrize("agente,esperado", [
    (ANDROID, True), (IPHONE, True), (IPAD, False), (WINDOWS, False), ("", False), (None, False),
])
def test_detecta_el_celular_por_el_navegador(agente, esperado):
    assert es_movil_por_agente(agente) is esperado


CHATS = [
    {"chat_id": "DEMO-1", "nombre": "Ana Demo", "estado": "Listo para Asesor", "bot_activo": 0,
     "servicio": "Cotización Courier", "cotizacion_total": 177.65},
    {"chat_id": "DEMO-2", "nombre": "Luis Demo", "estado": "Atendido por Bot", "bot_activo": 1,
     "servicio": "Cotización Courier", "cotizacion_total": None},
]


def _app(monkeypatch, movil: bool):
    """La consola con un asesor ya autenticado y la API simulada (sin backend)."""
    from streamlit.testing.v1 import AppTest
    import httpx

    class Respuesta:
        def __init__(self, datos):
            self._datos = datos
            self.status_code = 200

        def json(self):
            return self._datos

        def raise_for_status(self):
            return None

    def get(self, url, *a, **k):
        if url.endswith("/api/chats"):
            return Respuesta(CHATS)
        return Respuesta([])

    monkeypatch.setattr(httpx.Client, "get", get)
    monkeypatch.setenv("BACKEND_URL", "http://backend.prueba")
    at = AppTest.from_file(str(RAIZ / "dashboard.py"), default_timeout=30)
    at.session_state["autenticado"] = True
    at.session_state["usuario_actual"] = {"nombre": "Bryan", "rol": "asesor"}
    at.session_state["vista_movil"] = movil
    return at


def test_en_el_celular_se_ve_solo_la_bandeja_con_kpis_compactos(monkeypatch):
    at = _app(monkeypatch, movil=True).run()
    assert not at.exception
    assert [m.label for m in at.metric] == ["Requieren asesor", "Esperan > 45 min"]
    assert len(at.tabs) == 0  # ningún chat abierto todavía: no se muestra la conversación
    assert any(b.label == "Ana Demo" for b in at.button)


def test_en_el_celular_al_abrir_un_chat_se_ven_conversacion_y_caso_en_pestanas(monkeypatch):
    at = _app(monkeypatch, movil=True).run()
    next(b for b in at.button if b.label == "Ana Demo").click().run()
    assert not at.exception
    assert [t.label for t in at.tabs] == [":material/chat: Conversación", ":material/assignment: Caso y acciones"]
    assert not {"Requieren asesor", "Esperan > 45 min"} & {m.label for m in at.metric}  # sin KPIs de la bandeja
    # Volver a la bandeja
    next(b for b in at.button if b.label == "Bandeja").click().run()
    assert len(at.tabs) == 0 and [m.label for m in at.metric] == ["Requieren asesor", "Esperan > 45 min"]


def test_en_la_computadora_se_mantiene_la_vista_de_tres_columnas(monkeypatch):
    at = _app(monkeypatch, movil=False).run()
    assert not at.exception
    etiquetas = [m.label for m in at.metric]
    assert etiquetas[:4] == ["Conversaciones", "Requieren asesor", "Esperan más de 45 min", "Cotizado"]
    assert len(at.tabs) == 0 and "Cotización" in etiquetas  # el detalle del caso se ve junto a la bandeja
