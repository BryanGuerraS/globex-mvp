"""Delega una tarea de código a Google Antigravity (CLI `agy`) sin pasar por su chat.

Lo usa el agente orquestador (Claude Code) para mandarle trabajo a Antigravity y revisar el resultado:

1. Crea (o reutiliza) un worktree aparte en `../globex-agy-<tema>` con la rama `bryan/<tema>` desde `origin/main`,
   para que Antigravity nunca edite la carpeta en la que trabaja Claude Code.
2. Enlaza el `.venv` del repositorio principal (sin copiar `.env`: las pruebas no lo necesitan).
3. Corre `agy -p` en modo sin interfaz con el modelo elegido, la tarea y las reglas de entrega.
4. Guarda la respuesta JSON en `.agy_tareas/` del repositorio principal (ignorada por git) y muestra el resumen,
   el estado y los archivos que cambió la rama.

Uso:
    python scripts/delegar_antigravity.py --tema prueba-x --tarea "Agrega una prueba que..." [--modelo gemini-helium-medium]
    python scripts/delegar_antigravity.py --tema prueba-x --continuar "Corrige lo que falló en..."

Modelo: por defecto `--modelo auto`, que elige `scripts/orquestador_modelos.py` según el tipo de tarea
(`--tipo mecanica|codigo|dificil|revision|grande`, o lo deduce del texto) y la cuota de 5 h y semanal que informa
`agy usage --json`. Si el intento falla, escala una vez al siguiente candidato. También se puede fijar a mano
(`agy models` lista los nombres).
"""

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orquestador_modelos as orq  # noqa: E402
import revision_automatica as rev  # noqa: E402
AGY = Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin" / "agy.exe"
MODELO_POR_DEFECTO = "auto"

INSTRUCCIONES = """Trabajas en un worktree aparte del repositorio globex-mvp, en la rama {rama}. Sigue AGENTS.md y las
reglas de .agents/rules/.

Tarea:
{tarea}

Trabaja solo con archivos de esta carpeta (el worktree): no leas ni escribas fuera de ella; el .venv es un enlace
y se usa solo para correr las pruebas.

Al terminar:
- Corre `.venv\\Scripts\\python.exe -m pytest tests -q` y arregla lo que falle por tu cambio.
- Haz commit en la rama {rama} con un mensaje en español, sin coautorías de IA. No hagas push ni abras PR.
- No cambies textos que ve el cliente ni reglas de precios: si la tarea lo requiere, detente y explícalo.
- Responde con: qué cambiaste (archivos), el resultado de las pruebas y cualquier duda o riesgo."""

INSTRUCCIONES_REVISION = """Trabajas en un worktree aparte del repositorio globex-mvp. Sigue AGENTS.md y las reglas de
.agents/rules/. Esta tarea es SOLO de lectura y análisis: no modifiques archivos, no hagas commit ni push.

Tarea:
{tarea}

Lee el código necesario, haz el análisis completo en esta misma respuesta y termina con tus conclusiones concretas."""


def _correr(cmd, cwd=None, check=True):
    return subprocess.run(cmd, cwd=cwd, check=check, capture_output=True, text=True, encoding="utf-8",
                          errors="replace")


def preparar_worktree(tema: str) -> Path:
    destino = RAIZ.parent / f"globex-agy-{tema}"
    rama = f"bryan/{tema}"
    if not destino.exists():
        _correr(["git", "fetch", "origin"], cwd=RAIZ)
        existe = _correr(["git", "rev-parse", "--verify", rama], cwd=RAIZ, check=False).returncode == 0
        cmd = ["git", "worktree", "add", str(destino), rama] if existe else [
            "git", "worktree", "add", str(destino), "-b", rama, "origin/main"]
        _correr(cmd, cwd=RAIZ)
    venv = destino / ".venv"
    if not venv.exists():  # enlace al entorno del repositorio principal (no se versiona)
        _correr(["cmd", "/c", "mklink", "/J", str(venv), str(RAIZ / ".venv")])
    return destino


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--tema", required=True, help="Nombre corto de la tarea: rama bryan/<tema>")
    p.add_argument("--tarea", help="Qué debe hacer Antigravity")
    p.add_argument("--continuar", help="Mensaje para seguir la última conversación de este tema")
    p.add_argument("--modelo", default=MODELO_POR_DEFECTO, help="auto (orquestador) o un nombre de `agy models`")
    p.add_argument("--tipo", choices=sorted(orq.CANDIDATOS), help="Tipo de tarea para el orquestador")
    p.add_argument("--sin-escalar", action="store_true", help="No reintentar con otro modelo si falla")
    p.add_argument("--modo", default="auto", choices=["auto", "accept-edits", "plan"],
                   help="auto (por defecto; también para revisiones: 'plan' se detiene tras planificar)")
    p.add_argument("--limite", default="20m", help="Tiempo máximo de la corrida (p. ej. 20m)")
    args = p.parse_args()
    if not (args.tarea or args.continuar):
        p.error("Falta --tarea o --continuar")
    if not AGY.exists():
        sys.exit(f"No encuentro agy en {AGY}")

    destino = preparar_worktree(args.tema)
    rama = f"bryan/{args.tema}"
    registro = RAIZ / ".agy_tareas"
    registro.mkdir(exist_ok=True)
    ultimo = registro / f"{args.tema}.ultimo.json"

    conversacion = None
    if args.continuar:
        if not ultimo.exists():
            sys.exit("No hay una conversación previa de este tema: usa --tarea")
        conversacion = json.loads(ultimo.read_text(encoding="utf-8")).get("conversation_id")

    # Modelo: el orquestador decide por tipo de tarea y cuota, o se usa el que se indicó
    eleccion = None
    if args.modelo == "auto":
        tipo = args.tipo or orq.clasificar(args.tarea or args.continuar)
        eleccion = orq.elegir_modelo(tipo, orq.consultar_uso(str(AGY)))
        print(f"Orquestador: {eleccion.razon}")
        if not eleccion.modelo:
            sys.exit("No hay cuota disponible en Antigravity; intenta más tarde.")
        modelo = eleccion.modelo
    else:
        modelo = args.modelo

    inicio = datetime.now()
    intentos = []
    while True:
        plantilla = INSTRUCCIONES_REVISION if (eleccion and eleccion.tipo == "revision") or args.tipo == "revision" \
            else INSTRUCCIONES
        cmd = [str(AGY), "-p", args.continuar or plantilla.format(rama=rama, tarea=args.tarea),
               "--model", modelo, "--mode", args.modo, "--output-format", "json", "--print-timeout", args.limite]
        if conversacion:
            cmd += ["--conversation", conversacion]
        r = _correr(cmd, cwd=destino, check=False)
        try:
            salida = json.loads(r.stdout)
        except json.JSONDecodeError:
            salida = {"status": "ERROR", "error": (r.stdout or r.stderr)[-2000:]}
        if salida.get("status") == "SUCCESS" and not (salida.get("response") or "").strip():
            # Terminó sin responder (p. ej. una lectura denegada lo dejó sin seguir): cuenta como falla
            salida["status"] = "SIN_RESPUESTA"
        intentos.append({"modelo": modelo, "status": salida.get("status"),
                         "denegadas": [d.get("action") for d in salida.get("denied_actions", [])]})
        conversacion = salida.get("conversation_id") or conversacion
        if salida.get("status") == "SUCCESS" or not eleccion or args.sin_escalar or len(intentos) >= 2:
            break
        # Falló: escala al siguiente candidato y sigue la misma conversación (lo hecho no se pierde)
        siguiente = orq.elegir_modelo(eleccion.tipo, orq.consultar_uso(str(AGY)),
                                      excluir=[i["modelo"] for i in intentos])
        if not siguiente.modelo:
            break
        print(f"El intento con {modelo} terminó en {salida.get('status')}; escalo: {siguiente.razon}")
        modelo = siguiente.modelo
        args.continuar = args.continuar or ("El intento anterior no terminó. Retoma la tarea donde quedó y "
                                            "cumple las instrucciones de entrega. Trabaja solo con archivos de "
                                            "este worktree: no leas fuera de él.")
    salida.update({"tema": args.tema, "modelo": modelo, "tipo": eleccion.tipo if eleccion else None,
                   "razon_modelo": eleccion.razon if eleccion else "fijado a mano", "intentos": intentos,
                   "worktree": str(destino), "codigo_salida": r.returncode,
                   "inicio": inicio.isoformat(timespec="seconds")})
    # Control automático: corre las pruebas por su cuenta y decide cuánta revisión necesita el cambio
    tipo_tarea = (eleccion.tipo if eleccion else None) or args.tipo or orq.clasificar(args.tarea or args.continuar)
    control = rev.revisar_worktree(destino, tipo_tarea)
    salida["revision"] = {"nivel": control.nivel, "motivos": control.motivos, "archivos": control.archivos,
                          "lineas": control.lineas, "pruebas": control.pruebas}
    ultimo.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
    (registro / f"{args.tema}_{inicio:%Y%m%d_%H%M%S}.json").write_text(
        json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")

    cambios = _correr(["git", "diff", "--stat", "origin/main...HEAD"], cwd=destino, check=False).stdout
    pendientes = _correr(["git", "status", "--short"], cwd=destino, check=False).stdout
    print(f"Estado: {salida.get('status')} · modelo {modelo} · {salida.get('duration_seconds', 0):.0f} s · "
          f"tokens {salida.get('usage', {}).get('total_tokens', '?')}")
    print(f"Worktree: {destino} (rama {rama})\n")
    print(salida.get("response") or salida.get("error") or "(sin respuesta)")
    print("\nCommits de la rama frente a main:\n" + (cambios or "(ninguno)"))
    if pendientes:
        print("Sin commit en el worktree:\n" + pendientes)
    print(f"\nControl automático: revisión {control.nivel.upper()} · pruebas: {control.pruebas} · "
          f"{control.lineas} líneas")
    for m in control.motivos:
        print(f"  - {m}")


if __name__ == "__main__":
    main()
