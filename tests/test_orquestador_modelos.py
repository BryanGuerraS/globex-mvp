"""Orquestador de modelos de Antigravity: tipo de tarea + cuota de 5 h y semanal -> modelo."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import orquestador_modelos as orq  # noqa: E402
from orquestador_modelos import GRUPO_CLAUDE, GRUPO_GEMINI, Cuota, elegir_modelo  # noqa: E402

AHORA = datetime(2026, 12, 21, 20, 0, tzinfo=timezone.utc)


def _uso(g5=1.0, gsem=1.0, c5=1.0, csem=1.0, dias_para_reinicio=7.0):
    reinicio = AHORA + timedelta(days=dias_para_reinicio)
    return {GRUPO_GEMINI: Cuota(g5, gsem, AHORA + timedelta(hours=3), reinicio),
            GRUPO_CLAUDE: Cuota(c5, csem, AHORA + timedelta(hours=2), reinicio)}


def test_clasifica_por_palabras():
    assert orq.clasificar("Documenta la función y actualiza el README") == "mecanica"
    assert orq.clasificar("Depura por qué el recordatorio se envía dos veces (condición de carrera)") == "dificil"
    assert orq.clasificar("Revisa el diff de la rama bryan/x y dame una segunda opinión") == "revision"
    assert orq.clasificar("Agrega el campo nombre al resumen del caso") == "codigo"


def test_con_cuota_llena_usa_el_preferido_de_cada_tipo():
    uso = _uso()
    assert elegir_modelo("mecanica", uso, AHORA).modelo == "gemini-helium-medium"
    assert elegir_modelo("codigo", uso, AHORA).modelo == "gemini-helium-high"
    assert elegir_modelo("dificil", uso, AHORA).modelo == "gemini-4-neon-high"
    assert elegir_modelo("revision", uso, AHORA).modelo == "claude-opus-5-5-high"


def test_dificil_con_gemini_presionado_pasa_a_claude():
    """Con poca cuota de 5 h en Gemini no se gasta Neon High: se usa Opus, que tiene su propia cuota."""
    e = elegir_modelo("dificil", _uso(g5=0.2), AHORA)
    assert e.modelo == "claude-opus-5-5-high"
    assert "poca cuota" in e.razon


def test_grupo_agotado_no_se_usa():
    e = elegir_modelo("mecanica", _uso(g5=0.05), AHORA)
    assert e.modelo == "claude-sonnet-5-5-medium"


def test_gasto_semanal_adelantado_evita_modelos_caros():
    """Queda 30 % de la semana pero faltan 6 días (86 %): se está gastando demasiado rápido."""
    e = elegir_modelo("codigo", _uso(gsem=0.3, csem=0.3, dias_para_reinicio=6), AHORA)
    assert e.modelo == "gemini-helium-high"  # el preferido ya es barato
    e = elegir_modelo("dificil", _uso(gsem=0.3, csem=0.3, dias_para_reinicio=6), AHORA)
    assert orq.MODELOS[e.modelo]["costo"] <= orq.COSTO_CARO


def test_escalamiento_excluye_lo_ya_intentado():
    e = elegir_modelo("codigo", _uso(), AHORA, excluir=["gemini-helium-high"])
    assert e.modelo == "gemini-4-neon-medium"


def test_sin_cuota_en_ningun_grupo():
    e = elegir_modelo("codigo", _uso(g5=0.0, c5=0.0), AHORA)
    assert e.modelo is None and "se libera" in e.razon


def test_lee_la_salida_de_agy_usage():
    datos = {"command": {"data": {"groups": [
        {"name": GRUPO_GEMINI, "buckets": [
            {"window": "weekly", "remaining_fraction": 0.99, "reset_time": "2026-12-28T19:46:11Z"},
            {"window": "5h", "remaining_fraction": 0.42, "reset_time": "2026-12-22T00:46:11Z"}]},
        {"name": GRUPO_CLAUDE, "buckets": [
            {"window": "weekly", "remaining_fraction": 1}, {"window": "5h", "remaining_fraction": 1}]}]}}}
    uso = orq.leer_uso(datos)
    assert uso[GRUPO_GEMINI].restante_5h == 0.42 and uso[GRUPO_GEMINI].reinicio_semanal.year == 2026
    assert uso[GRUPO_CLAUDE].restante_semanal == 1.0
    assert orq.leer_uso({}) == {}


def test_todos_los_candidatos_existen():
    for lista in orq.CANDIDATOS.values():
        assert all(m in orq.MODELOS for m in lista)
