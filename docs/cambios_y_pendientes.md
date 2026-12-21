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

- El formato para cotizar trae dos ejemplos y pide el TAX como importe en USD.
- Si el cliente no entiende, Globix lo guía paso a paso. Si no sabe el peso, le sugiere un aproximado o buscarlo en
  internet.
- **«Sin TAX» es TAX 0 en cualquier tienda.** «Sin incluir el TAX» o «antes de TAX» suma el 7 %.
- Amazon y eBay van sin TAX (*tax free*) con la dirección de Globex.
- La proforma, en imagen y en PDF, muestra solo cada concepto y su monto.

### Después de cotizar

El cliente ve cinco opciones, que puede tocar o escribir por número o nombre:

1. **Agregar más productos**, sin perder los que ya tenía.
2. **Modificar o eliminar productos.** Se confirma antes de eliminar, y «Cancelar» deja todo como estaba.
3. **Nueva cotización.** La anterior se guarda y el cliente puede volver a ella.
4. **Continuar con la compra.** Globix da los pasos y la dirección de Miami, pregunta cómo recibirá el pedido, pide su
   nombre o los datos de provincia, y pasa el caso al asesor.
5. **Hablar con un asesor.**

Cada cambio emite una sola cotización actualizada, con el mismo total en WhatsApp, el PDF y la consola.

### Flyers

Se envían una vez cada 12 horas por chat, junto al texto:

- **Dirección de Miami:** al continuar la compra o al preguntar la dirección.
- **Tarifas a provincia:** al preguntar por envíos a provincia, salvo que pregunte por otra empresa.
- **Datos de la agencia Shalom:** al pedir el envío de su pedido a provincia.

### Conversación y control de mercancía

- La bienvenida ya no dice «También puedes escribirme directo…» y ofrece solo «Cotizar envío».
- Si llegan varios mensajes seguidos, ninguno se queda sin respuesta.
- Si el chat ya lo atiende un asesor y el cliente escribe, recibe un aviso una sola vez.
- El control de armas distingue herramientas y juguetes de armas reales, y tolera errores de tipeo.

### Funcionamiento

- Globix reparte las llamadas al LLM entre las claves de Groq antes de llegar a su límite.
- Un agente recorre 28 conversaciones de clientes con el LLM real para detectar fallas. Pruebas automáticas: 939.

## 3. Por confirmar con Miguel

- **Los textos nuevos** de la edición, los flyers y «Continuar con la compra». Los redactó la IA a partir de su
  documento.
- **Después de «Continuar con la compra» ya no vuelve el menú de cinco opciones**, porque el cliente pasa al asesor. Su
  documento pedía mostrarlo después de cada opción.

## 4. Pendiente por el lado de Bryan

- Probar los flujos nuevos en un WhatsApp real.
- Decidir si el recordatorio de los 20 minutos lleva botones y si también se envía a quien dejó un pedido a medias.
- Definir pesos de referencia para calzado: hoy no están en el catálogo y Globix siempre los pregunta.
