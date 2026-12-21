---
trigger: glob
globs: "pricing_engine.py, validaciones.py, borrador.py, proforma_imagen.py, pdf_generator.py, evaluacion/generar_casos_motor.py, evaluacion/casos_motor.json"
description: Reglas de cotización de Globex y cómo se verifican.
---

# Cotización

Reglas vigentes (validadas por Globex; no cambiarlas sin la confirmación del equipo):
- Flete USD 9 por kg, mínimo 1 kg facturable, cobro proporcional sobre el mínimo.
- Trámite / desaduanaje USD 9, una vez por cotización.
- Precio = unitario × cantidad. Si el cliente da el precio, se suma el 7 % de TAX, salvo que diga que lo incluye,
  que la tienda no lo cobra o "sin TAX" (TAX 0 en cualquier tienda, 21/12). "Sin incluir el TAX" o "antes de TAX"
  sí suma el 7 %. Amazon y eBay (tax free) van con TAX 0.
- Tributos: 24 % de producto + TAX si esa suma es mayor o igual a USD 200.
- Más de USD 2 000 (producto + TAX) se deriva al asesor. Vigencia 24 h.
- Varios productos: flete sobre el peso total, un solo desaduanaje, tributos sobre la suma.
- El motor redondea cada línea al centavo (las líneas suman el total).

Cómo verificar un cambio:
```powershell
.venv\Scripts\python.exe evaluacion\verificar_motor.py
.venv\Scripts\python.exe -m pytest tests\test_motor_casos.py tests\test_pedido_varios.py tests\test_validaciones.py -q
```
El oráculo `evaluacion/generar_casos_motor.py` es independiente del motor: si cambia una regla, se cambian los
dos y se regenera `casos_motor.json`.
