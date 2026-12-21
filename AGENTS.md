# Globex MVP: instrucciones para agentes de código

Este archivo lo leen los agentes de código del equipo (Google Antigravity, Claude Code, Codex, Cursor y otros).
Las reglas por área están en `.agents/rules/` y los procedimientos en `.agents/skills/`. La guía para las
personas está en `docs/colaboracion_con_agentes.md`.

## Qué es
Globix: chatbot de primera atención comercial de Globex (courier EE. UU. → Perú) por WhatsApp. Responde con
información aprobada, pide los datos que faltan, cotiza con un motor determinista y deriva al asesor con un
resumen del caso. Fuera de alcance: negociación, cierre, pagos, embarques.

## Stack
- `main.py`: FastAPI (webhook de Meta, tool calling del LLM, envío a WhatsApp, APIs `/api/*`). Desplegado en
  Render desde la rama `main` (cada push a `main` se publica).
- `dashboard.py`: consola de asesores en Streamlit (Streamlit Cloud), consume `/api/*` con `BACKEND_URL`.
- LLM: `openai/gpt-oss-120b` en Groq (varias keys, reparto en `llm_cliente.py`). El LLM interpreta; los montos
  los calcula siempre `pricing_engine.py`.
- SQLite (`globex.db`), proformas en imagen (`proforma_imagen.py`) y PDF (`pdf_generator.py`).

## Reglas que no se negocian
1. Nunca leer, imprimir, copiar ni subir `.env`, `globex.db`, `cotizaciones_pdf/`, ni tokens o teléfonos.
2. No abrir ni usar para ajustar los bancos de evaluación reservados (`evaluacion/reservado/`, `bancos/`,
   `Globex_Bancos_*`, `Globex_Banco_Validation_*`, `Globex_Base_Conocimiento_*`, `entregables/`,
   carpetas `Globex_Entrega_*` e `Globex_Informe_*`). Tienen datos reales o son la prueba independiente.
3. No cambiar reglas de precios, textos que ve el cliente ni FAQ aprobadas sin la confirmación explícita del
   equipo. Si hace falta un texto nuevo, proponerlo y esperar la aprobación.
4. Cada dato que el LLM pasa al motor se valida en código (`validaciones.py`). No mover cálculos al prompt.
5. Hora del sistema: siempre `database.ahora()` (Lima), nunca `datetime.now()`.
6. Montos para el cliente: `USD 62.70` (nunca `US$` ni `$62.70`). Máximo dos emojis por mensaje.
7. "Hablar con asesor" va siempre al final de los botones.
8. Todo lo que se envía a Meta pasa por `_post_meta` o `_subir_media_meta`, que las pruebas bloquean.
9. Responder y escribir commits en español. Sin coautorías de IA en los commits.

## Cómo trabajamos en conjunto
- Nadie hace commit directo a `main`: cada cambio va en una rama (`nombre/tema`, por ejemplo
  `nombre/panel-movil`) y entra por pull request. `main` es lo que está en producción.
- Antes de empezar: `git pull` en `main` y crear la rama. Antes de abrir el PR: rebase sobre `main`.
- Responsables (detalle en `docs/colaboracion_con_agentes.md`): la consola (`dashboard.py`, `dispositivo.py`,
  `.streamlit/`) la lleva el compañero del panel con ChatGPT; todo lo demás (backend, conversación, motor,
  evaluación) lo lleva Bryan con Claude Code y Antigravity. Un agente que trabaje en un área ajena no la cambia:
  lo propone en el PR.
- Claude Code y Antigravity corren en la misma máquina: nunca los dos a la vez sobre la misma rama. Si se
  necesitan en paralelo, cada uno en su propio worktree (`git worktree add ../globex-<tema> -b bryan/<tema>`).
- Un PR por tema, pequeño y con las pruebas pasando. La descripción dice qué cambia para el cliente o el
  asesor y cómo se probó.

## Probar antes de entregar
```powershell
.venv\Scripts\python.exe -m pytest tests -q
```
Las pruebas corren en una carpeta temporal y no tocan `globex.db` ni envían nada a Meta. Si el cambio afecta la
conversación, correr además los caminos del cliente que correspondan (skill `probar-cambios`).
