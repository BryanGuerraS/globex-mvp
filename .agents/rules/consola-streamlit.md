---
trigger: glob
globs: "dashboard.py, dispositivo.py, .streamlit/*"
description: Consola de asesores en Streamlit.
---

# Consola de asesores (dashboard.py)

- Tiene un responsable (ver `docs/colaboracion_con_agentes.md`). Coordinar en el PR antes de cambiar algo que use otro módulo.
- Consume el backend solo por `/api/*` con `BACKEND_URL` y `X-API-Key`; no importa `main.py` ni abre
  `globex.db`.
- Seguir la skill oficial de Streamlit que viene con el paquete:
  `.venv/Lib/site-packages/streamlit/.agents/skills/developing-with-streamlit/`.
  Tema en `.streamlit/config.toml` (sin CSS propio), íconos Material, `st.navigation`.
- `whatsapp_a_markdown` escapa `$` (Streamlit lo toma como LaTeX). Hora siempre de Lima.
- Vista móvil: los asesores responden desde el celular (`dispositivo.py`). Probar en ancho de 375 px.
- Probar local: backend con base demo (`scripts/datos_demo.py`) y `META_ACCESS_TOKEN` vacío, y
  `streamlit run dashboard.py` con `BACKEND_URL` local.
