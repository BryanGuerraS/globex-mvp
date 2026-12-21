---
trigger: glob
globs: "evaluacion/*, evaluacion.py, banco_final.py, llm_cliente.py, metricas.py"
description: Evaluación, bancos reservados y uso de las keys del LLM.
---

# Evaluación y LLM

- Los bancos reservados son la prueba independiente: no abrir sus preguntas ni referencias para ajustar
  Globix (`evaluacion/reservado/`, `bancos/`, `Globex_Bancos_*`). Se ajusta con `evaluacion/casos_desarrollo.json`,
  `evaluacion/caminos_cliente.json` y `evaluacion/clientes_simulados.json`.
- Keys: producción usa Groq con varias keys gratuitas (10 solicitudes/min, 100/día y 8 000 tokens/min cada una
  desde el 14/12). Las corridas largas gastan esa cuota y compiten con producción: correr solo los casos que toca
  el cambio (`--solo`). La key de pago de Cerebras solo se usa en Render.
- Reportar cada resultado con su intervalo (Clopper-Pearson para n pequeño) y decir si el conjunto ya se usó para
  ajustar.
- `llm_cliente.py` reparte las llamadas por la carga de cada key; sus pruebas están en
  `tests/test_llm_cliente.py`.
