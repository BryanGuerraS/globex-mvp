"""Elige el modelo de Antigravity para cada tarea según su tipo y la cuota que queda.

Lo usa `delegar_antigravity.py --modelo auto`. Es determinista y no gasta cuota en decidir (no llama a otro
LLM para clasificar), en línea con lo que recomiendan los routers de referencia (antigravity-for-claude-code:
"la decisión de punto de equilibrio queda en Claude"; llm-router: bajar de nivel cuando la cuota se acerca al
límite; RouteLLM: modelo fuerte solo cuando la tarea lo justifica).

1. Tipo de tarea. Lo indica el orquestador (Claude) con --tipo; si no, se deduce del texto:
   - mecanica: documentar, renombrar, formato, pruebas simples, código repetitivo.
   - codigo: implementar o corregir algo acotado (por defecto).
   - dificil: depurar causas no evidentes, concurrencia, arquitectura, refactor o migración de varios archivos.
   - revision: segunda opinión o auditoría de un cambio (conviene otra familia de modelos que el autor).
   - grande: funcionalidad de varios pasos que necesita planificar y ejecutar (Orchestrator).
2. Candidatos por tipo, del preferido al último recurso (benchmarks del 12/2026, ver docs/colaboracion_con_agentes.md):
   Helium es el modelo rápido y eficiente de Gemini para ejecución enfocada; Neon el de razonamiento profundo
   (índice de agentes de código 61 vs 59 de Opus 5.5, a la mitad del costo por tarea); Opus 5.5 y Sonnet 5.5
   usan otra cuota (grupo "Claude and GPT") y sirven de revisión cruzada y de respaldo cuando Gemini se agota.
3. Cuota (`agy usage --json`): dos grupos (Gemini; Claude y GPT), cada uno con límite de 5 h y semanal. La cuota
   se consume en proporción al costo de los tokens, así que:
   - un grupo con menos del 10 % en 5 h o del 5 % semanal no se usa;
   - con presión (menos del 35 % en 5 h, o gastando la semana más rápido que el tiempo que pasa) se saltan los
     modelos caros (costo relativo > 1.5) salvo que la tarea sea difícil, y entonces se prefiere el otro grupo;
   - si nada cabe, se usa el modelo más barato disponible o se informa cuándo se libera la cuota.
4. Escalamiento: si un intento falla, el siguiente usa el siguiente candidato (`excluir`).
"""

from __future__ import annotations

import json
import re
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Optional, Sequence

GRUPO_GEMINI = "Gemini Models"
GRUPO_CLAUDE = "Claude and GPT models"

# Costo relativo por token (Helium/Hydrogen = 1; precios de API: Neon 3/15, Carbon 4/20, Helium 1.5/7.5) y el
# esfuerzo sube el gasto de razonamiento. Claude se estima con el precio público relativo de Sonnet/Opus.
MODELOS: Dict[str, Dict] = {
    "gemini-helium-low": {"grupo": GRUPO_GEMINI, "costo": 0.7},
    "gemini-helium-medium": {"grupo": GRUPO_GEMINI, "costo": 1.0},
    "gemini-helium-high": {"grupo": GRUPO_GEMINI, "costo": 1.3},
    "gemini-4-hydrogen-medium": {"grupo": GRUPO_GEMINI, "costo": 0.9},
    "gemini-4-neon-medium": {"grupo": GRUPO_GEMINI, "costo": 1.8},
    "gemini-4-neon-high": {"grupo": GRUPO_GEMINI, "costo": 2.3},
    "gemini-4-carbon-high": {"grupo": GRUPO_GEMINI, "costo": 3.0},
    "gemini-pro-orchestrator-neon": {"grupo": GRUPO_GEMINI, "costo": 1.6},
    "claude-sonnet-5-5-medium": {"grupo": GRUPO_CLAUDE, "costo": 1.5},
    "claude-sonnet-5-5-high": {"grupo": GRUPO_CLAUDE, "costo": 1.8},
    "claude-opus-5-5-medium": {"grupo": GRUPO_CLAUDE, "costo": 2.5},
    "claude-opus-5-5-high": {"grupo": GRUPO_CLAUDE, "costo": 3.0},
}

CANDIDATOS: Dict[str, List[str]] = {
    "mecanica": ["gemini-helium-medium", "gemini-4-hydrogen-medium", "gemini-helium-low",
                 "claude-sonnet-5-5-medium"],
    "codigo": ["gemini-helium-high", "gemini-4-neon-medium", "claude-sonnet-5-5-high", "gemini-helium-medium"],
    "dificil": ["gemini-4-neon-high", "claude-opus-5-5-high", "gemini-4-carbon-high", "gemini-4-neon-medium",
                "claude-sonnet-5-5-high"],
    "revision": ["claude-opus-5-5-high", "gemini-4-neon-high", "claude-sonnet-5-5-high", "gemini-helium-high"],
    "grande": ["gemini-pro-orchestrator-neon", "gemini-4-neon-high", "claude-opus-5-5-high",
               "gemini-helium-high"],
}

PISO_5H = 0.10
PISO_SEMANAL = 0.05
PRESION_5H = 0.35
COSTO_CARO = 1.5

_TIPOS = [
    ("revision", r"\b(revisa|revisi[oó]n|review|audita|auditor[ií]a|segunda opini[oó]n|critica)\b"),
    ("grande", r"\b(funcionalidad completa|m[oó]dulo nuevo|varias etapas|de punta a punta|end.to.end|"
               r"implementa .* y .* y)\b"),
    ("dificil", r"\b(depura|debug|causa ra[ií]z|race|concurrenc\w*|condici[oó]n de carrera|arquitectura|"
                r"refactor\w*|migra\w*|intermitente|no se reproduce|rendimiento|optimiza\w*|seguridad)\b"),
    ("mecanica", r"\b(documenta\w*|docstring|readme|renombra\w*|formato|typo|comentarios?|boilerplate|"
                 r"actualiza (la )?dependencia|agrega (una )?prueba|test simple|traduce)\b"),
]


def clasificar(tarea: str) -> str:
    """Tipo de tarea según palabras clave (el orquestador puede fijarlo con --tipo)."""
    texto = (tarea or "").lower()
    for tipo, patron in _TIPOS:
        if re.search(patron, texto):
            return tipo
    return "codigo"


@dataclass
class Cuota:
    restante_5h: float = 1.0
    restante_semanal: float = 1.0
    reinicio_5h: Optional[datetime] = None
    reinicio_semanal: Optional[datetime] = None


def _fecha(texto: Optional[str]) -> Optional[datetime]:
    if not texto:
        return None
    try:
        return datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None


def leer_uso(datos: Dict) -> Dict[str, Cuota]:
    """Cuota por grupo desde la salida de `agy usage --json` (campo command.data.groups)."""
    grupos = (((datos or {}).get("command") or {}).get("data") or {}).get("groups") or []
    out: Dict[str, Cuota] = {}
    for g in grupos:
        c = Cuota()
        for b in g.get("buckets", []):
            frac = b.get("remaining_fraction")
            if not isinstance(frac, (int, float)):
                continue
            if b.get("window") == "5h":
                c.restante_5h, c.reinicio_5h = float(frac), _fecha(b.get("reset_time"))
            elif b.get("window") == "weekly":
                c.restante_semanal, c.reinicio_semanal = float(frac), _fecha(b.get("reset_time"))
        out[g.get("name", "")] = c
    return out


def consultar_uso(agy: str) -> Dict[str, Cuota]:
    """Llama a `agy usage --json`; si falla, se asume cuota completa (y se avisa en la razón)."""
    try:
        r = subprocess.run([agy, "usage", "--json"], capture_output=True, text=True, timeout=60,
                           encoding="utf-8", errors="replace")
        return leer_uso(json.loads(r.stdout))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {}


def adelanto_semanal(c: Cuota, ahora: datetime) -> float:
    """Cuánto va por delante (+) o por detrás (−) del ritmo parejo de la semana.

    Ritmo parejo: lo que queda debería ser al menos la fracción de la semana que falta. Negativo = se está
    gastando más rápido que el tiempo que pasa."""
    if not c.reinicio_semanal:
        return 0.0
    falta = max(0.0, (c.reinicio_semanal - ahora).total_seconds()) / (7 * 24 * 3600)
    return c.restante_semanal - min(1.0, falta)


@dataclass
class Eleccion:
    modelo: Optional[str]
    tipo: str
    razon: str
    alternativas: List[str]


def elegir_modelo(tipo: str, uso: Dict[str, Cuota], ahora: Optional[datetime] = None,
                  excluir: Sequence[str] = ()) -> Eleccion:
    """Mejor modelo disponible para el tipo de tarea según la cuota que queda."""
    ahora = ahora or datetime.now(timezone.utc)
    tipo = tipo if tipo in CANDIDATOS else "codigo"
    cuota = {g: uso.get(g, Cuota()) for g in (GRUPO_GEMINI, GRUPO_CLAUDE)}

    def usable(grupo):
        c = cuota[grupo]
        return c.restante_5h >= PISO_5H and c.restante_semanal >= PISO_SEMANAL

    def presion(grupo):
        c = cuota[grupo]
        return c.restante_5h < PRESION_5H or adelanto_semanal(c, ahora) < -0.10

    lista = [m for m in CANDIDATOS[tipo] if m not in excluir]
    notas = []
    elegibles = []
    for m in lista:
        g = MODELOS[m]["grupo"]
        if not usable(g):
            notas.append(f"{m}: sin cuota en {g}")
            continue
        if presion(g) and MODELOS[m]["costo"] > COSTO_CARO:
            # Difícil o revisión: se prueba primero el otro grupo con un modelo fuerte antes de bajar de nivel
            notas.append(f"{m}: {g} con poca cuota, se evita un modelo caro")
            continue
        elegibles.append(m)
    if elegibles:
        m = elegibles[0]
        c = cuota[MODELOS[m]["grupo"]]
        razon = (f"tipo {tipo}: {m} ({MODELOS[m]['grupo']}: {c.restante_5h:.0%} en 5 h, "
                 f"{c.restante_semanal:.0%} semanal)")
        if notas:
            razon += "; descartados: " + "; ".join(notas)
        return Eleccion(m, tipo, razon, elegibles[1:])
    # Nada de la lista: el modelo más barato de cualquier grupo con cuota
    baratos = sorted((m for m in MODELOS if m not in excluir and usable(MODELOS[m]["grupo"])),
                     key=lambda m: MODELOS[m]["costo"])
    if baratos:
        return Eleccion(baratos[0], tipo, f"tipo {tipo}: sin candidatos con cuota suficiente; se usa el más "
                                          f"barato disponible ({baratos[0]})", baratos[1:3])
    reinicios = [c.reinicio_5h for c in cuota.values() if c.reinicio_5h]
    cuando = min(reinicios).astimezone().strftime("%d/%m %H:%M") if reinicios else "más tarde"
    return Eleccion(None, tipo, f"sin cuota en ningún grupo; se libera hacia {cuando}", [])
