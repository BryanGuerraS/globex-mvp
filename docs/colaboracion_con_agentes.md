# Trabajo en conjunto con agentes de código

Guía para que el equipo desarrolle Globix con agentes de código sin pisarse: Bryan usa Claude Code y Google
Antigravity (incluido en Google AI Pro) en el backend; el compañero del panel usa ChatGPT en la consola. La
configuración compartida está versionada en el repositorio.

## Qué hay en el repositorio

| Archivo | Para qué | Lo lee |
| :-- | :-- | :-- |
| `AGENTS.md` | Reglas del proyecto que aplican siempre: alcance, datos privados, textos aprobados, forma de trabajo con ramas y PR | Antigravity (siempre activo), Codex de ChatGPT, Claude Code (importado desde su `CLAUDE.md` local) |
| `.agents/rules/*.md` | Reglas por área, activas solo al tocar esos archivos: cotización, textos y conversación, consola Streamlit, evaluación y keys | Antigravity |
| `.agents/skills/probar-cambios/` | Procedimiento para verificar un cambio (pytest + caminos del cliente) | Antigravity (`/probar-cambios`) |
| `.agents/skills/preparar-pr/` | Procedimiento para llevar un cambio a un PR sin tocar `main` | Antigravity (`/preparar-pr`) |
| `CLAUDE.md` (local, no se sube) | Historial y decisiones del proyecto; empieza con `@AGENTS.md` para que Claude Code siga las mismas reglas | Claude Code |

Las reglas de `.agents/rules/` usan `trigger: glob`: no ocupan contexto hasta que el agente toca uno de sus
archivos. `AGENTS.md` está siempre activo, así que se mantiene corto (Antigravity da 20 000 tokens en total
para las reglas siempre activas).

## Responsables por área

| Área | Archivos | Responsable | Herramienta |
| :-- | :-- | :-- | :-- |
| Consola de asesores | `dashboard.py`, `dispositivo.py`, `.streamlit/` | Compañero del panel | ChatGPT |
| Backend, conversación y motor | `main.py`, `validaciones.py`, `guardrails.py`, `pricing_engine.py`, `llm_cliente.py`… | Bryan | Claude Code y Antigravity |
| Evaluación | `evaluacion/`, `evaluacion.py`, `banco_final.py` | Bryan | Claude Code y Antigravity |

Quien cambia algo fuera de su área lo dice en el PR y pide la revisión del responsable. Si el panel necesita un
endpoint nuevo en `/api/*`, el compañero lo pide (issue o PR con la propuesta) y Bryan lo implementa en
`main.py`; así los dos no editan `main.py` a la vez.

## Flujo de trabajo

1. `git switch main` y `git pull`.
2. `git switch -c nombre/tema` (una rama por tema).
3. Pedirle al agente el cambio. Al terminar, `/probar-cambios`.
4. `/preparar-pr`: rebase sobre `main`, pruebas, push de la rama y PR con `gh pr create`.
5. La otra persona revisa y hace el merge. Render despliega `main` solo; el panel se despliega en Streamlit
   Cloud desde `main`.

Nunca dos agentes en la misma rama a la vez. Si los dos necesitan el mismo archivo (por ejemplo `main.py`), se
turnan o uno espera el merge del otro.

## Claude Code y Antigravity en la misma máquina (Bryan)

- Los dos agentes leen las mismas reglas: Antigravity `AGENTS.md` y `.agents/`; Claude Code su `CLAUDE.md`
  local, que importa `AGENTS.md` en la primera línea.
- Nunca los dos trabajando a la vez sobre la misma carpeta: los dos editan los mismos archivos y uno pisa al
  otro. Para tareas en paralelo, un worktree por agente:
  ```powershell
  git worktree add ..\globex-tarea -b bryan/tarea
  ```
  y se abre esa carpeta en el segundo agente. Al terminar, PR desde esa rama y `git worktree remove ..\globex-tarea`.
  Cada worktree necesita su propio `.venv` y su `.env` (copiarlo a mano, nunca subirlo).
- Reparto sugerido: Claude Code para los cambios que dependen del historial del proyecto (conversación,
  validaciones, evaluación); Antigravity para tareas acotadas y verificables (una prueba nueva, un refactor
  localizado, documentación), y para pedir una segunda revisión del PR con otro modelo.

## Claude Code dirige a Antigravity

Bryan escribe solo en Claude Code; las tareas acotadas se las pasa Claude a Antigravity por su CLI (`agy`, que
usa la misma sesión de Google AI Pro), sin copiar y pegar entre chats:

```powershell
.venv\Scripts\python.exe scripts\delegar_antigravity.py --tema prueba-x --tarea "Agrega una prueba que..."
.venv\Scripts\python.exe scripts\delegar_antigravity.py --tema prueba-x --continuar "Corrige..."
```

- Crea un worktree `..\globex-agy-<tema>` con la rama `bryan/<tema>` desde `origin/main` y enlaza el `.venv`;
  Antigravity nunca edita la carpeta en la que trabaja Claude Code.
- Corre `agy -p` sin interfaz, en modo `auto` (con sandbox). Antigravity corre las pruebas y hace commit en su
  rama, sin push; en las revisiones (`--tipo revision`) solo lee y responde.
- **Elección del modelo** (`scripts/orquestador_modelos.py`, `--modelo auto` por defecto): según el tipo de tarea
  y la cuota que informa `agy usage --json` (dos grupos, Gemini y Claude, cada uno con límite de 5 h y semanal;
  la cuota se gasta en proporción al costo de los tokens).

  | Tipo | Primer modelo | Después |
  | :-- | :-- | :-- |
  | mecánica (documentar, renombrar, pruebas simples) | Gemini Helium Medium | Hydrogen, Helium Low, Sonnet |
  | código (cambio acotado; por defecto) | Gemini Helium High | Neon Medium, Sonnet High |
  | difícil (depurar, concurrencia, arquitectura, refactor) | Gemini Neon High | Opus 5.5 High, Carbon High |
  | revisión (segunda opinión) | Claude Opus 5.5 High (otra familia que el autor) | Neon High, Sonnet |
  | grande (varios pasos) | Orchestrator (Neon) | Neon High, Opus |

  Un grupo con menos del 10 % en 5 h (o 5 % semanal) no se usa; con presión (menos del 35 % en 5 h o gastando
  la semana más rápido que el tiempo que pasa) se evitan los modelos caros y lo difícil pasa al otro grupo. Si
  un intento falla, escala una vez al siguiente candidato en la misma conversación. Referencias:
  [antigravity-for-claude-code](https://github.com/yuting0624/antigravity-for-claude-code) (niveles de modelo
  y la decisión en Claude), llm-router de ypollak2 (bajar de nivel con presión de cuota) y RouteLLM de LMSYS
  (modelo fuerte solo cuando la tarea lo justifica).
- Guarda cada respuesta en `.agy_tareas/` (ignorada por git) y muestra el resumen y los archivos cambiados.
- **Control automático** (`scripts/revision_automatica.py`): corre las pruebas por su cuenta (no se le cree al
  reporte del agente) y decide cuánta revisión necesita el cambio según su riesgo, para no gastar tokens de
  Claude en lo mecánico:

  | Nivel | Cuándo | Qué hace Claude |
  | :-- | :-- | :-- |
  | rechazar | Tocó archivos privados o reservados, o las pruebas fallan | No se integra |
  | completa | Precios, control de mercancía, validaciones, conversación, textos o botones que ve el cliente | Lee todo el diff y prueba el comportamiento (p. ej. compara antes y después sobre los textos de desarrollo) |
  | diff | Código normal grande (> 150 líneas), el área del panel, cambios sin commit o sin poder correr las pruebas | Lee el diff |
  | automatica | Cambio chico fuera de las áreas sensibles, con las pruebas pasando | Lee solo el resumen e integra |

  Los cambios en textos al cliente o en constantes de precio quedan marcados como pendientes de aprobación.
- El CLI tiene sus propios permisos en `~/.gemini/antigravity-cli/settings.json`, con las mismas reglas de
  Deny que la app (push a `main`, `--force`, `reset --hard`, `.env`, `globex.db`, bancos y reservados).
- Instalación del CLI: script oficial `https://antigravity.google/cli/install.ps1` (instala en
  `%LOCALAPPDATA%\agy\bin` y verifica el SHA-512); `agy login --status` confirma la sesión.

## El compañero del panel con ChatGPT

- **Codex (ChatGPT con acceso al repositorio):** lee `AGENTS.md` solo. Conectarlo al repositorio de GitHub,
  pedirle que trabaje en una rama `nombre/tema` y que abra un PR hacia `main` (nunca un push directo).
  Darle también `.agents/rules/consola-streamlit.md`, que tiene las reglas del panel.
- **ChatGPT en el chat (copiar y pegar):** crear un Proyecto en ChatGPT y subir como archivos `AGENTS.md`,
  `.agents/rules/consola-streamlit.md`, `dashboard.py` y la guía de Streamlit que usa el proyecto. En las
  instrucciones del proyecto: "Solo modificas dashboard.py, dispositivo.py y .streamlit/. Respetas AGENTS.md.
  Para datos nuevos del backend, describes el endpoint que necesitas en vez de cambiar main.py".
- Antes de pedirle cambios, `git pull` para que trabaje sobre la última versión del panel.
- Nunca pegarle el `.env`, la `DASHBOARD_API_KEY` ni conversaciones reales de clientes.

## Configurar Antigravity (una vez)

1. Descargar Antigravity desde https://antigravity.google e iniciar sesión con la cuenta que tiene Google AI Pro
   (solo Bryan; el compañero del panel no lo necesita).
2. Abrir la carpeta del repositorio y marcarla como confiable cuando lo pida (sin eso no carga
   `.agents/mcp_config.json` del proyecto).
3. **Permisos** (Settings → General → Permissions): dejar el preset **Request Review** (los comandos corren en el
   sandbox y lo demás pide aprobación). Agregar en *Allow* lo que se repite y es seguro, y en *Deny* lo
   irreversible o privado:
   - Allow: `command(regex:git (status|diff|log|fetch|switch|branch|add|commit|rebase|push -u origin [a-z]+/.*)( .*)?)`,
     `command(regex:\.venv\\Scripts\\python\.exe -m pytest.*)`, `command(regex:gh pr (create|view|list|status).*)`
   - Deny: `command(regex:git push.*\bmain\b.*)`, `command(regex:git push.*--force.*)`, `command(regex:git reset --hard.*)`,
     `read_file(.env)`, `read_file(globex.db)`, `read_file(evaluacion/reservado)`, `read_file(bancos)`
   En Windows los comandos de PowerShell se comparan con la línea completa: por eso las reglas usan `regex:`.
   El sandbox ya bloquea `.env` y las credenciales por defecto; la regla de Deny lo deja explícito.
4. **Modelos**: con Google AI Pro hay modelos Gemini de pago y Claude (Sonnet y Opus, en suscripciones que no
   son de prueba). Para cambios en la conversación o el motor, usar el modelo más capaz disponible; para tareas
   mecánicas (renombrar, documentar), uno más liviano ahorra cuota. La cuota se renueva cada 5 horas hasta un
   límite semanal.
5. **GitHub**: instalar `gh` (GitHub CLI) e iniciar sesión con `gh auth login`. Es más simple y seguro que un
   servidor MCP de GitHub con un token guardado en un archivo.

## MCP

El proyecto no necesita servidores MCP para trabajar: el agente usa `git`, `gh` y `pytest` desde la terminal.
Si alguien quiere uno (por ejemplo, el de GitHub), va en su configuración global
`~/.gemini/config/mcp_config.json`, no en el repositorio, porque lleva un token personal. Nunca poner tokens ni
keys en `.agents/mcp_config.json`.

## Qué no hacer con ningún agente

- Pegar en el chat del agente el contenido de `.env`, keys o teléfonos de clientes.
- Pedirle que lea los bancos reservados o los entregables para "mejorar los resultados".
- Aprobar cambios de textos al cliente o reglas de precios sin que el equipo los haya aprobado.
- Correr el set completo de evaluación o la exploración de clientes simulados sin necesidad: gastan la cuota de
  Groq que también usa producción.
