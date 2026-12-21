"""Control automático del trabajo que entrega Antigravity, antes de que Claude lo revise.

Decide cuánta revisión humana (o de Claude) necesita un cambio según su riesgo, para no gastar tokens leyendo
cambios mecánicos y concentrar la revisión donde un error llega al cliente:

- rechazar: tocó archivos privados o de evaluación reservada, o las pruebas fallan.
- completa: toca precios, control de mercancía, validaciones, la conversación o textos que ve el cliente.
- diff: código normal grande o en el área de otra persona; se lee el diff.
- automatica: cambio chico fuera de las áreas sensibles con las pruebas pasando; basta el resumen.

Las pruebas las corre este script, no se le cree al reporte del agente.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

PROHIBIDOS = (".env", "globex.db", "cotizaciones_pdf/", "CLAUDE.md", "bancos/", "evaluacion/reservado/",
              "Globex_", "entregables/")
AREA_AJENA = ("dashboard.py", "dispositivo.py", ".streamlit/")  # la consola la lleva el compañero del panel
SENSIBLES = ("pricing_engine.py", "guardrails.py", "validaciones.py", "main.py", "knowledge_base.py",
             "faq_globex.py", "conocimiento/", "borrador.py", "resumen_caso.py", "envio_provincia.py",
             "proforma_imagen.py", "pdf_generator.py", "llm_cliente.py")
# Líneas que cambian algo que ve el cliente o una regla de negocio
_TEXTO_CLIENTE = re.compile(r"^[+-]\s*(?:TEXTO_\w+|BOTONES_\w+|LEYENDA_\w+|RESPUESTA_ERROR|\"(?:mensaje|contenido|"
                            r"mensaje_detalle|mensaje_pregunta)\"\s*:)")
_REGLA_PRECIO = re.compile(r"^[+-]\s*(?:TARIFA|TRAMITE|TASA|TOPE|MINIMO|PORCENTAJE|IMPUESTO|TAX)\w*\s*=", re.I)
LINEAS_GRANDE = 150


@dataclass
class Resultado:
    nivel: str
    motivos: List[str] = field(default_factory=list)
    archivos: List[str] = field(default_factory=list)
    lineas: int = 0
    pruebas: str = ""


def _toca(archivo: str, rutas) -> bool:
    archivo = archivo.replace("\\", "/")
    return any(archivo == r or archivo.startswith(r) or (r.endswith("_") and archivo.startswith(r))
               for r in rutas)


def evaluar(archivos: List[str], diff: str, pruebas_ok: Optional[bool], sin_commit: List[str] = (),
            tipo: str = "codigo") -> Resultado:
    """Nivel de revisión que necesita el cambio (función pura, sin git)."""
    motivos = []
    lineas = sum(1 for l in diff.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---")))
    prohibidos = [a for a in archivos if _toca(a, PROHIBIDOS)]
    if prohibidos:
        return Resultado("rechazar", [f"tocó archivos privados o reservados: {', '.join(prohibidos)}"], archivos,
                         lineas)
    if pruebas_ok is False:
        return Resultado("rechazar", ["las pruebas fallan"], archivos, lineas)
    if pruebas_ok is None:
        motivos.append("no se pudieron correr las pruebas")
    if sin_commit:
        motivos.append(f"dejó cambios sin commit: {', '.join(sin_commit[:5])}")
    if tipo == "revision" and archivos:
        motivos.append("era una revisión de solo lectura y cambió archivos")
    nivel = "automatica"
    textos = [l for l in diff.splitlines() if _TEXTO_CLIENTE.match(l)]
    precios = [l for l in diff.splitlines() if _REGLA_PRECIO.match(l)]
    sensibles = [a for a in archivos if _toca(a, SENSIBLES)]
    if textos:
        motivos.append(f"cambia textos o botones que ve el cliente ({len(textos)} líneas): requieren aprobación")
    if precios:
        motivos.append("cambia constantes de precio: requieren aprobación de Globex")
    if sensibles:
        motivos.append(f"toca áreas sensibles: {', '.join(sensibles)}")
    if textos or precios or sensibles or (tipo == "revision" and archivos):
        nivel = "completa"
    else:
        ajenos = [a for a in archivos if _toca(a, AREA_AJENA)]
        if ajenos:
            motivos.append(f"toca el área del panel (compañero): {', '.join(ajenos)}")
        if lineas > LINEAS_GRANDE:
            motivos.append(f"cambio grande ({lineas} líneas)")
        if ajenos or lineas > LINEAS_GRANDE or pruebas_ok is None or sin_commit:
            nivel = "diff"
    if not archivos and tipo != "revision":
        motivos.append("no cambió ningún archivo")
        nivel = "diff"
    return Resultado(nivel, motivos, archivos, lineas)


def _git(args, cwd) -> str:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace").stdout


def correr_pruebas(worktree: Path, limite_s: int = 900) -> Tuple[Optional[bool], str]:
    python = worktree / ".venv" / "Scripts" / "python.exe"
    if not python.exists():
        return None, "sin .venv en el worktree"
    try:
        r = subprocess.run([str(python), "-m", "pytest", "tests", "-q", "-p", "no:cacheprovider"], cwd=worktree,
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=limite_s)
    except subprocess.TimeoutExpired:
        return None, "las pruebas no terminaron a tiempo"
    ultima = next((l for l in reversed(r.stdout.splitlines()) if l.strip()), "")
    return r.returncode == 0, ultima


def revisar_worktree(worktree: Path, tipo: str = "codigo", base: str = "origin/main") -> Resultado:
    archivos = [a for a in _git(["diff", "--name-only", f"{base}...HEAD"], worktree).splitlines() if a]
    diff = _git(["diff", f"{base}...HEAD"], worktree)
    sin_commit = [l[3:] for l in _git(["status", "--short"], worktree).splitlines()
                  if l[3:] and not l[3:].startswith(".venv")]
    pruebas_ok, resumen = (True, "sin cambios que probar") if not archivos and not sin_commit else \
        correr_pruebas(worktree)
    r = evaluar(archivos, diff, pruebas_ok, sin_commit, tipo)
    r.pruebas = resumen
    return r
