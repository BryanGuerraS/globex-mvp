"""Control automático del trabajo delegado a Antigravity: nivel de revisión según el riesgo."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from revision_automatica import evaluar  # noqa: E402


def test_cambio_mecanico_chico_es_automatico():
    r = evaluar(["docs/guia.md", "tests/test_x.py"], "+una linea\n+otra\n", True, tipo="mecanica")
    assert r.nivel == "automatica" and r.lineas == 2


def test_archivo_privado_o_pruebas_fallando_se_rechaza():
    assert evaluar([".env"], "+X=1\n", True).nivel == "rechazar"
    assert evaluar(["evaluacion/reservado/casos.json"], "+{}\n", True).nivel == "rechazar"
    assert evaluar(["Globex_Bancos_V2/a.txt"], "+a\n", True).nivel == "rechazar"
    assert evaluar(["scripts/x.py"], "+a\n", False).nivel == "rechazar"


def test_area_sensible_o_textos_al_cliente_piden_revision_completa():
    r = evaluar(["guardrails.py"], "+    'glock',\n", True)
    assert r.nivel == "completa" and any("sensibles" in m for m in r.motivos)
    r = evaluar(["scripts/x.py"], '+TEXTO_BIENVENIDA = "Hola"\n', True)
    assert r.nivel == "completa" and any("aprobación" in m for m in r.motivos)
    r = evaluar(["scripts/x.py"], "+TARIFA_KG = 10\n", True)
    assert r.nivel == "completa"


def test_panel_del_companero_o_cambio_grande_piden_diff():
    assert evaluar(["dashboard.py"], "+x\n", True).nivel == "diff"
    grande = "".join(f"+linea {i}\n" for i in range(200))
    assert evaluar(["scripts/nuevo.py"], grande, True).nivel == "diff"


def test_revision_que_cambia_archivos_es_sospechosa():
    r = evaluar(["scripts/x.py"], "+a\n", True, tipo="revision")
    assert r.nivel == "completa"
    assert evaluar([], "", True, tipo="revision").nivel == "automatica"


def test_sin_cambios_o_cambios_sin_commit():
    assert evaluar([], "", True).nivel == "diff"
    r = evaluar(["docs/a.md"], "+a\n", True, sin_commit=["docs/b.md"])
    assert r.nivel == "diff" and any("sin commit" in m for m in r.motivos)
