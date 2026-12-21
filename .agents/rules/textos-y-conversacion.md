---
trigger: glob
globs: "main.py, edicion_pedido.py, borrador.py, knowledge_base.py, faq_globex.py, guardrails.py, resumen_caso.py, envio_provincia.py, conocimiento/*"
description: Textos aprobados de Globix y reglas de la conversación.
---

# Textos y conversación

- Los textos que ve el cliente están aprobados por Globex (constantes `TEXTO_*` en `main.py`, FAQ en
  `knowledge_base.py`, respuestas de `conocimiento/respuestas_globex_132.txt`, mensajes de `guardrails.py`).
  No cambiarlos ni agregar nuevos sin aprobación: proponer el texto en el PR y marcarlo como pendiente.
- El bot se llama Globix, tutea, usa como máximo dos emojis por mensaje y ninguno en errores o reclamos.
- Las FAQ se envían tal cual (`enviar_faq`); el LLM no las redacta.
- La capa 2 (`validaciones.revisar_respuesta_libre`) bloquea código, enlaces, direcciones inventadas y montos
  que el cliente no dijo. No desactivarla para que pase una prueba.
- Al derivar, el bot queda en pausa y pide el nombre una vez. "Hablar con asesor" siempre al final de los
  botones.
- Cambios en la conversación: agregar o ajustar casos en `evaluacion/casos_desarrollo.json` o caminos en
  `evaluacion/caminos_cliente.json` y correrlos (skill `probar-cambios`).
- Editar la cotización (`edicion_pedido.py`): el LLM pasa solo lo que cambia (`editar_pedido`) y el código lo aplica;
  la cotización vigente no cambia hasta que el cliente confirma. Las cinco opciones van siempre en el mismo orden.
