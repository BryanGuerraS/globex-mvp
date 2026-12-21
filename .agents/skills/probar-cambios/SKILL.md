---
name: probar-cambios
description: Verifica un cambio de Globix antes de abrir el pull request. Corre las pruebas automáticas y, si el cambio toca la conversación, los caminos del cliente con el LLM real. Usar al terminar cualquier cambio de código.
---

# Probar un cambio de Globix

1. Pruebas automáticas (siempre; no tocan `globex.db` ni Meta):
   ```powershell
   .venv\Scripts\python.exe -m pytest tests -q
   ```
   Si falla alguna, arreglar el código, no la prueba (salvo que el cambio aprobado cambie el comportamiento
   esperado; en ese caso explicarlo en el PR).

2. Si el cambio toca la conversación (`main.py`, `validaciones.py`, `guardrails.py`, `faq_globex.py`,
   `knowledge_base.py`, `borrador.py`), correr solo los caminos relacionados con el LLM real:
   ```powershell
   .venv\Scripts\python.exe evaluacion\agente_caminos.py --proveedor groq --solo CAM-01,CAM-02
   ```
   Los caminos están en `evaluacion/caminos_cliente.json`. Si el cambio corrige un caso nuevo, agregar un camino
   que lo reproduzca (con su resultado esperado) y correrlo tres veces: debe pasar 3/3.

3. Si toca casos de la conversación más amplios, el set de desarrollo solo con los casos afectados:
   ```powershell
   .venv\Scripts\python.exe evaluacion\evaluar.py --solo COT-01,GUA-03
   ```

4. Si toca el motor de precios, ver la regla `precios-y-cotizacion` (oráculo y casos del motor).

No correr el set completo ni la exploración con clientes simulados salvo que se pida: gastan la cuota de Groq
que también usa producción. Anotar en el PR qué se corrió y el resultado.
