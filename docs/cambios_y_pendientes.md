# Cambios de Globix y pendientes del panel

Actualizado el 21/12/2026. Cubre lo que se subió a `main` desde el 18/12 (commits `a52a14e` a `3ad0854`) y lo que
falta en la consola de asesores.

## 1. Pendiente por el lado del panel

Todo está en `dashboard.py`. El backend no necesita cambios: los datos ya llegan por la API.

### Necesario

**1.1. Mostrar los motivos de derivación que faltan.** `MOTIVOS_CORTOS` no tiene tres motivos que el backend ya envía
en `motivo_derivacion`, así que el panel los muestra como «Derivado». El más importante es `compra`: es el cliente que
decidió comprar.

```python
MOTIVOS_CORTOS = {
    "compra": "Quiere comprar",
    "asesor": "Pidió asesor",
    "tope": "Compra de más de USD 2,000",
    "seguimiento": "Seguimiento de paquete",
    "viajero": "Modalidad viajero",
    "restringido": "Mercancía restringida",
    "provincia": "Envío a provincia",
    "consulta": "Consulta para el asesor",
}
```

**1.2. Nombrar los tipos de respuesta nuevos en Métricas.** En `NOMBRES_TIPO`:

- Agregar `"edicion": "Edición de la cotización"`.
- Cambiar `"menu"` de «Bienvenida» a «Menú u opción»: ahora también incluye cuando el cliente elige una opción.

### Recomendado

**1.3. Destacar los casos «Quiere comprar»** en la bandeja o ponerlos primero. Se reconocen con
`motivo_derivacion == "compra"` y estado «Listo para Asesor».

**1.4. Mostrar mejor los flyers en la conversación.** Se guardan como texto con una marca al inicio, por ejemplo
`[Flyer: direccion_miami] 📍 Guarda esta imagen…`. Conviene quitar la marca y mostrar «Flyer enviado», o la imagen
desde `assets/flyers/`. Las marcas son tres:

| Marca | Imagen en `assets/flyers/` |
| :-- | :-- |
| `[Flyer: direccion_miami]` | `flyer_direccion_miami.jpg` |
| `[Flyer: tarifas_provincia]` | `flyer_shalom_tarifas_provincia.jpg` |
| `[Flyer de Shalom: datos de envío]` | `flyer_shalom_datos_agencia.jpg` |

**1.5. Cuidar los datos personales.** En los envíos a provincia, el resumen del caso trae el DNI y el celular del
destinatario. No deben ir en notificaciones, exportaciones ni capturas.

### Cómo comprobarlo

1. En WhatsApp, cotizar un producto y elegir «Continuar con la compra» → «Recojo en Lima» → dar un nombre.
2. En la consola, el caso debe aparecer como «Quiere comprar». El resumen debe mostrar el motivo, la línea
   *Entrega*, la cotización y el nombre.
3. Cambiar una cantidad con «Modificar 1» en otro chat y confirmar que el total del panel coincide con el de WhatsApp.
4. Repetirlo desde un celular.

### Cómo entregarlo

```powershell
git switch main
git pull
git switch -c nombre/panel-motivos
```

Correr `python -m pytest tests -q` y abrir un pull request hacia `main`. Si usas una IA, pídele que lea primero
`AGENTS.md` y `.agents/rules/consola-streamlit.md`: solo debe tocar `dashboard.py`, `dispositivo.py` y `.streamlit/`.
Si el panel necesita un dato nuevo del backend, pídeselo a Bryan en vez de cambiar `main.py`.

## 2. Qué cambió en Globix

### Cotizar

La bienvenida conserva el botón **Cotizar envío**. El [formato y los ejemplos de la API](api_chat.md) usan un producto por línea.

- Si falta el nombre o precio de uno o varios productos, Globix pide solo esos datos juntos. Si falta la cantidad, considera una unidad.
- Los precios y pesos se entienden como totales de cada línea, salvo que el cliente indique que son por unidad. La indicación también se aplica al completar o corregir una línea.
- El peso proporcionado tiene prioridad. Si falta, se usa la referencia del producto, luego la de la familia y por último 1 kg por unidad. El peso de toda la compra se usa una sola vez.
- El impuesto se calcula por línea. Amazon y eBay tienen 0 %. Para las demás tiendas o si falta la tienda, se estima 7 %. Se respetan los importes explícitos y se evita sumar dos veces un impuesto incluido.
- La proforma mantiene el TAX, incluso si es cero. No se agrega un anuncio automático.

### Después de cotizar

El cliente recibe la imagen y el total estimado con cuatro acciones en este orden.

1. **Modificar cotización** permite editar, eliminar previa confirmación o agregar productos. Cada recálculo actualiza el mismo pedido y presenta los cambios.
2. **Nueva cotización** archiva la anterior para el asesor y abre un pedido independiente.
3. **Datos del almacén en Miami** envía el flyer con un texto breve y las opciones **Nueva cotización** y **Hablar con un asesor**.
4. **Hablar con un asesor** pausa el bot y entrega en la consola las cotizaciones de esa conversación, numeradas cuando hay varias. Si falta el nombre, se pide una vez sin demorar la derivación.

### Historial del asesor

Cada número identifica un pedido. Retomar o modificar un pedido conserva el número. El asesor recibe su última emisión válida, con productos, tiendas, cantidades, precios, pesos, desglose, fecha y total. Las correcciones sin calcular figuran aparte. La ventana de 12 horas del modelo no recorta el historial almacenado.

En **Caso y acciones**, el asesor puede descargar los PDF anteriores por número. La acción de validar y enviar al cliente usa solo la proforma vigente. La consulta autenticada de la consola `GET /api/download-pdf/{chat_id}?numero=1` requiere que el archivo pertenezca a esa cotización de ese chat. Los registros antiguos solo muestran los datos que tenían guardados. La conservación depende de que sigan disponibles SQLite y los archivos de proformas en el servidor.

### Flyers

- **Miami** y **tarifas a provincia** muestran el flyer una vez por solicitud explícita. Si la imagen no se envía, se ofrece la información en texto.
- **Provincias** mantiene Shalom y otras empresas. Se piden nombre y apellidos, DNI, destino, empresa y agencia de recojo si se conoce. El celular se conserva si el cliente lo proporciona.
- La tarifa de Shalom no se aplica a otra empresa.

### Conversación y control de mercancía

- La bienvenida ya no dice «También puedes escribirme directo…» y ofrece solo «Cotizar envío».
- Si llegan varios mensajes seguidos, ninguno se queda sin respuesta.
- Si el chat ya lo atiende un asesor y el cliente escribe, recibe un aviso una sola vez.
- El control de armas distingue herramientas y juguetes de armas reales, y tolera errores de tipeo.

### Funcionamiento

- Globix reparte las llamadas al LLM entre las claves de Groq antes de llegar a su límite.
- Los ejemplos de aceptación en `tests/test_informe_qa.py` simulan WhatsApp y el modelo. Los casos de cantidades, peso y tope están en `tests/test_pesos_y_bases.py`. La evaluación con clientes simulados y proveedor real se mantiene por separado.

## 3. Por confirmar con Miguel

- Si en la atención general se pedirá algún dato adicional al nombre.
- Qué indicación específica dar si el cliente pregunta en qué campo de una tienda debe colocar la suite o la identificación GX.

## 4. Pendiente por el lado de Bryan

- Probar los flujos nuevos en un WhatsApp real.
- Decidir si el recordatorio de los 20 minutos lleva botones y si también se envía a quien dejó un pedido a medias.
- Definir pesos de referencia para calzado: hoy no están en el catálogo y Globix siempre los pregunta.
