# 📦 Globex Atiende

Chatbot de **primera atención comercial por WhatsApp** para Globex Courier (importaciones EE. UU. → Perú), con consola web para los asesores.

> Proyecto Integrador (Capstone Project I) · Maestría en Ciencia de Datos e Inteligencia Artificial · UTEC
> Equipo 1: Juan Carlos Vasquez, Anyela Rosado, Bryan Guerra · 2026

El asistente, **Globix**, responde con información comercial aprobada por Globex, recopila los datos del pedido, emite una **cotización preliminar calculada por reglas (no por IA)** y deriva el caso al asesor con un resumen listo para continuar. Negociación, cierre de venta, verificación de pagos, embarques y liquidación quedan **fuera de alcance**: son trabajo del asesor.

> **¿Eres un asistente de IA o un agente de código?** Antes de cambiar algo, lee [`AGENTS.md`](AGENTS.md): tiene las reglas y limitaciones del proyecto (archivos privados, textos y precios que no se cambian sin aprobación, quién es responsable de cada área y cómo entregar los cambios por rama y pull request). Las reglas por área están en [`.agents/rules/`](.agents/rules/) y la guía del equipo en [`docs/colaboracion_con_agentes.md`](docs/colaboracion_con_agentes.md).

---

## Contenido

1. [Problema y objetivo](#1-problema-y-objetivo)
2. [Funcionalidades](#2-funcionalidades)
3. [Resultados](#3-resultados)
4. [Arquitectura](#4-arquitectura)
5. [Motor de cotización](#5-motor-de-cotización)
6. [Comportamiento conversacional](#6-comportamiento-conversacional)
7. [Consola de asesores](#7-consola-de-asesores)
8. [Métricas en operación](#8-métricas-en-operación)
9. [Evaluación](#9-evaluación)
10. [Instalación y ejecución](#10-instalación-y-ejecución)
11. [Seguridad](#11-seguridad)
12. [Estructura del repositorio](#12-estructura-del-repositorio)
13. [Backlog para Capstone II](#13-backlog-para-capstone-ii)

---

## 1. Problema y objetivo

Los asesores de Globex atienden WhatsApp mientras también reciben, pesan y despachan paquetes, así que muchos prospectos esperan demasiado por una primera respuesta útil.

| Indicador (histórico de WhatsApp, marzo de 2024 a septiembre de 2026) | Valor |
| :-- | :-- |
| Contactos atendidos en los primeros 7 días cuya primera respuesta llegó después de 60 min | 46.99 % |
| Leads sin una primera atención humana durante 7 días | 8.23 % |
| Leads que no retomaron la conversación en los 7 días siguientes a la primera respuesta | 25.57 % si la respuesta fue oportuna · 41.32 % si fue tardía |

**Objetivo:** que cada prospecto reciba una primera atención útil, correcta y dentro de los 60 minutos, y que el asesor reciba el caso con el contexto necesario para cerrarlo. Un saludo automático **no** cuenta como atención útil.

---

## 2. Funcionalidades

| # | Funcionalidad | Qué hace | Indicador y meta |
| :-: | :-- | :-- | :-- |
| 1 | **Atención inicial y preguntas frecuentes** | Responde con una base de 132 respuestas aprobadas por el equipo, enviadas tal cual, sin redactarlas | Calidad de respuesta a preguntas frecuentes ≥ 85 % |
| 2 | **Recopilación y actualización de datos** | Guarda producto, tienda, cantidad, precio, TAX y peso en un borrador del pedido, pide solo lo que falta e incorpora las correcciones | Exactitud y completitud de los datos recopilados ≥ 90 % |
| 3 | **Cotización referencial** | Calcula con un motor determinista (uno o varios productos) y envía la proforma en imagen | Exactitud del total cotizado ≥ 95 % |
| 4 | **Control de productos con condiciones especiales** | Detecta productos prohibidos, no admitidos, con receta, usados o por encima del máximo por categoría, y no los cotiza | Calidad de respuesta sobre productos con condiciones especiales ≥ 85 % |
| 5 | **Derivación y atención humana** | Deriva cuando corresponde, registra el motivo y pausa el bot mientras atiende el asesor | Derivación correcta ≥ 80 % |
| 6 | **Resumen para el asesor** | Deja en la consola el motivo, la necesidad, los datos vigentes, la cotización y los pendientes del caso | Calidad del resumen para el asesor ≥ 85 % |
| 7 | **Consola del asesor** | Bandeja, conversación, pedido y resumen; respuesta por WhatsApp, pausa o reactivación del bot, revisión y envío de la proforma formal | Comprobación funcional: el asesor ingresa, localiza el caso, consulta la conversación y el resumen, responde, controla la pausa y envía el PDF |

Transversal: tiempo de respuesta por turno p50 ≤ 10 s y p95 ≤ 15 s.

---

## 3. Resultados

Evaluación con el **banco final de preguntas del equipo** (228 casos: preguntas frecuentes, derivación, productos con condiciones especiales, cotizaciones y conversaciones de varios mensajes), ejecutado **3 veces completas** contra Globix desplegado (684 casos, sin errores de ejecución). Las respuestas abiertas las califica un juez LLM de otra familia que Globix con la rúbrica y los prompts del banco; la derivación y los totales se comparan con los registros del sistema.

| Indicador | Promedio | Mín–máx | Meta | Estado |
| :-- | --: | --: | --: | :-- |
| Calidad de respuesta a preguntas frecuentes | 91.9 % | 91.9–91.9 % | 85 % | ✅ Cumple |
| Derivación correcta | 100 % | 100–100 % | 80 % | ✅ Cumple |
| Calidad de respuesta sobre productos con condiciones especiales | 90.5 % | 88.6–91.4 % | 85 % | ✅ Cumple |
| Exactitud del total cotizado | 99.2 % | 97.5–100 % | 95 % | ✅ Cumple |
| Exactitud y completitud de los datos recopilados | 98.9 % | 98.6–99.0 % | 90 % | ✅ Cumple |
| Calidad del resumen para el asesor | 88.9 % | 86.7–93.3 % | 85 % | ✅ Cumple |

- **Pedidos bloqueados:** 0 cotizaciones emitidas en las 3 corridas.
- **Tiempo de respuesta por turno:** p50 0.61 s y p95 1.04 s (sin los 5 s de agrupación de mensajes de WhatsApp).
- **Motor de cotización:** 60/60 casos correctos al centavo frente a un oráculo independiente.

**Frente a un baseline de reglas** (el mismo sistema con el LLM reemplazado por palabras clave, sobre el mismo banco final y con el mismo juez):

| Indicador | Globix (3 corridas) | Reglas | IC 95 % reglas | Diferencia |
| :-- | --: | --: | --: | --: |
| Calidad de respuesta a preguntas frecuentes | 91.9 % | 21.2 % | 13.6–30.6 % | **+70.7 pp** |
| Derivación correcta | 100 % | 54.2 % | 32.8–74.4 % | **+45.8 pp** |
| Calidad de respuesta sobre productos con condiciones especiales | 90.5 % | 62.9 % | 44.9–78.5 % | **+27.6 pp** |
| Exactitud del total cotizado | 99.2 % | 62.5 % | 45.8–77.3 % | **+36.7 pp** |
| Exactitud y completitud de los datos recopilados | 98.9 % | 47.9 % | — | **+51.0 pp** |
| Calidad del resumen para el asesor | 88.9 % | 20.0 % | 7.7–38.6 % | **+68.9 pp** |

El baseline no cumple ninguna meta. En bancos de consultas reales anteriores, Globix también lo superó (+20.7 puntos en 258 consultas y +19.1 en 60 casos reales, según el juez). Para reproducirlo: `python evaluacion/baseline_banco_final.py "<ruta>/Globex_Bancos_V2" --comparar <corrida de Globix>`.

**Error por segmento:** los segmentos más débiles son las conversaciones del universo CH04 (53.3 %, datos que el cliente deja pendientes en el resumen) y los pedidos de productos no cotizables (86.7 %); los demás universos de cotización y de conversación están entre 90 % y 100 %.

Detalle en la [Model Card](docs/model_card.md) y en el notebook [`evaluacion/analisis_resultados.ipynb`](evaluacion/analisis_resultados.ipynb). El procedimiento para reproducir estos resultados está en [Evaluación](#9-evaluación).

---

## 4. Arquitectura

```text
Cliente (WhatsApp)
      │
      ▼
Meta WhatsApp Cloud API ── POST firmado (X-Hub-Signature-256) ──┐
                                                                ▼
                                  ┌───────────────── Backend FastAPI (main.py) · Render ─────────────────┐
                                  │ 1. Valida firma, descarta duplicados y responde 200 de inmediato     │
                                  │ 2. Agrupa 5 s los mensajes seguidos del mismo cliente                │
                                  │ 3. Interruptor de silencio (bot_activo)                              │
                                  │ 4. Control de mercancía y máximos por categoría (guardrails.py)      │
                                  │ 5. LLM con tool calling (Groq · openai/gpt-oss-120b)                 │
                                  │      ├─ registrar_datos_pedido   → borrador del pedido (borrador.py) │
                                  │      ├─ consultar_peso_producto  → product_catalog.py                │
                                  │      ├─ calcular_cotizacion      → pricing_engine.py (determinista)  │
                                  │      ├─ buscar_faq / enviar_faq  → base de 132 respuestas aprobadas  │
                                  │      ├─ consultar_faq_comercial  → knowledge_base.py                 │
                                  │      ├─ consultar_regla_producto → máximos por categoría             │
                                  │      ├─ derivar_a_asesor         → escape a atención humana          │
                                  │      ├─ fuera_de_alcance / mostrar_menu                              │
                                  │      └─ clasificar_como_seguimiento / clasificar_como_viajero        │
                                  │ 6. Proforma en imagen y PDF · registro en SQLite (database.py)       │
                                  │ 7. Respuesta al cliente vía Graph API                                │
                                  │ 8. Recordatorio a los 20 min                                         │
                                  └──────────────────────────────┬───────────────────────────────────────┘
                                                                 │ /api/*  (header X-API-Key)
                                                                 ▼
                                         Consola de asesores · Streamlit (dashboard.py) · Streamlit Cloud
```

**Principio de diseño:** el LLM interpreta la intención y extrae los datos; **todo cálculo lo hace el motor** en Python. Antes de llegar al motor, [`validaciones.py`](validaciones.py) comprueba que cada dato sea válido y aparezca en los mensajes del cliente (el peso también puede venir del catálogo); si no, el LLM vuelve a preguntar.

| Componente | Plataforma | Notas |
| :-- | :-- | :-- |
| Backend FastAPI | Render, despliegue automático desde `main` | `Procfile`: `uvicorn main:app --host 0.0.0.0 --port $PORT` |
| Keep-alive | cron-job.org, cada 10 min | Evita que el plan gratuito de Render duerma el servicio |
| Consola de asesores | Streamlit Cloud | Se conecta al backend con `BACKEND_URL` y `DASHBOARD_API_KEY` |
| Base de datos | SQLite (`globex.db`) | En el plan gratuito de Render el disco es efímero: la base y los PDF se reinician con cada despliegue |
| LLM | Groq (`openai/gpt-oss-120b`), keys de respaldo | La evaluación por API usa Cerebras con el mismo modelo |

**Límites técnicos**

| Límite | Valor | Consecuencia |
| :-- | :-- | :-- |
| Latencia | Procesamiento por turno p50 0.61 s, p95 1.04 s; el cliente espera además 5 s de agrupación de mensajes | Respuesta dentro de la meta (p50 ≤ 10 s, p95 ≤ 15 s) |
| Costo estimado del LLM | USD 0.00736 por conversación de seis turnos con tarifas estándar de Groq; aproximadamente USD 2.37 mensuales para 322.1 conversaciones. El cálculo utiliza el perfil de tokens registrado en las pruebas del proyecto. Con tarifas de Cerebras, ese mismo perfil equivale a USD 0.01511 por conversación y USD 4.87 mensuales | Costo marginal bajo frente al ingreso esperado por lead |
| Cuota del LLM | El plan gratuito de Groq limita tokens por minuto y por día por key | Keys de respaldo con pausa automática; las corridas grandes se hacen por API, un caso por llamada |
| Cómputo | Render gratuito: 512 MB de RAM, se duerme sin tráfico | Keep-alive cada 10 min; la evaluación envía un caso por llamada para no agotar la memoria |
| Persistencia | Disco efímero en Render | La base y los PDF se reinician con cada despliegue (aceptado en la fase de pruebas) |

---

## 5. Motor de cotización

Implementado en [`pricing_engine.py`](pricing_engine.py), con aritmética `Decimal` y redondeo comercial a 2 decimales por línea.

| Concepto | Regla |
| :-- | :-- |
| Flete | `peso_kg × USD 9`, con mínimo de 1 kg (bajo 1 kg se cobra 1 kg; desde ahí, proporcional) |
| Trámite (desaduanaje) | USD 9 fijo, una vez por cotización |
| Costo de envío | Flete + trámite |
| Precio | Precio unitario × cantidad |
| TAX de tienda | Amazon y eBay con la dirección de Globex: 0 (*tax free*, se avisa antes de la cotización). Otras tiendas: el monto que indica el cliente; 0 si dice "sin TAX", que el precio ya lo incluye o que la tienda no lo cobra ("sin incluir el TAX" o "antes de TAX" no es cero); si no lo indica, 7 % del precio. En un pedido con varias tiendas, cada producto lleva el TAX de su tienda |
| Boleta | Suma de precio + TAX de todos los productos (el envío dentro de EE. UU. está fuera de alcance) |
| Tributos | USD 0 si la boleta es menor a USD 200; desde USD 200, `24 % × boleta` |
| Total | Boleta + costo de envío + tributos |
| Varios productos | Flete sobre el peso total (mínimo 1 kg) y trámite una sola vez; la proforma lleva una fila por producto |
| Tope automático | Si la boleta supera USD 2 000, no se cotiza: el caso pasa a un asesor |
| Vigencia | 24 horas |

| Valor | Peso | TAX (7 %) | Envío | Tributos | Total |
| --: | --: | --: | --: | --: | --: |
| USD 150 | 0.45 kg (se cobra 1 kg) | USD 10.50 | USD 18.00 | USD 0.00 | **USD 178.50** |
| USD 150 | 1.2 kg | USD 10.50 | USD 19.80 | USD 0.00 | **USD 180.30** |
| USD 1 000 | 2.5 kg | USD 70.00 | USD 31.50 | USD 256.80 | **USD 1 358.30** |

---

## 6. Comportamiento conversacional

**Experiencia del cliente**

- **Globix:** se presenta por nombre y aclara que es un asistente virtual. Los textos fijos están aprobados por el equipo: tono cercano, como máximo dos emojis por mensaje y montos siempre como *USD 62.70*.
- **Menú de WhatsApp:** la bienvenida ofrece solo *Cotizar envío*; las preguntas se escriben libremente (qué es Globex, dirección en Miami, plazos, entregas en Lima, provincias, pagos, etc.). No hay rastreo automático: si el cliente pregunta por SU paquete, pasa al asesor. Si ya dijo qué necesita, no se le muestra el menú. Al recibir un mensaje, el bot lo marca como leído y muestra "escribiendo…".
- **Preguntas frecuentes:** busca la consulta en la base de 132 respuestas aprobadas ([`faq_globex.py`](faq_globex.py), búsqueda tolerante a faltas de ortografía) y envía la respuesta aprobada tal cual. Puede responder varias preguntas en un mismo mensaje. Reempaque, reclamos concretos y compra asistida se derivan al asesor después de responder.
- **Datos para cotizar:** al tocar *Cotizar envío* (o preguntar cómo cotizar varios productos) se envía al instante la lista de datos con dos ejemplos: producto, tienda, cantidad, precio en USD y peso (por unidad o total) y TAX de la tienda como importe en USD. Si ya dio datos, los aprovecha y pide solo lo que falta. Si el cliente no entiende el formato, Globix lo guía paso a paso, un dato por mensaje. Si no sabe el peso, le sugiere un aproximado o buscarlo en internet. Entiende montos en palabras ("mil dólares", "medio kilo") y pedidos de varios productos.
- **Pedido en curso:** cada dato se guarda en un borrador del pedido ([`borrador.py`](borrador.py)). Las preguntas en medio de la cotización no lo borran, y si pide más explicación, Globix amplía el tema con palabras simples sin derivar.
- **Editar la cotización** ([`edicion_pedido.py`](edicion_pedido.py)): después del total van cinco opciones, siempre en el mismo orden, que se pueden tocar, escribir por número o por nombre: *Agregar más productos*, *Modificar o eliminar productos*, *Nueva cotización*, *Continuar con la compra* y *Hablar con un asesor*.
  - El LLM solo dice qué cambia; el código lo aplica sobre el pedido guardado y el motor recalcula. Los demás productos no se tocan.
  - Al cambiar la cantidad se multiplica solo lo que el cliente dio por unidad; los totales que dio (TAX, precio o peso) se confirman con una sola pregunta. Al cambiar de tienda se recalcula solo el TAX de ese producto (Amazon y eBay: tax free).
  - Eliminar pide confirmación y *Cancelar* deja la cotización como estaba. Nada cambia hasta que termina la edición; entonces se emite una sola cotización actualizada con el detalle de los cambios, igual en WhatsApp, el PDF y la consola.
  - *Nueva cotización* guarda la anterior: el cliente puede pedir volver a ella y Globix la muestra y confirma antes de retomarla.
- **Flyers oficiales** (`assets/flyers/`), una vez cada 12 h por chat y siempre junto al texto: *dirección de Miami* al continuar la compra o preguntar la dirección; *tarifas a provincia* al preguntar por envíos a provincia (no si pregunta por otra empresa); *datos de la agencia Shalom* cuando pide enviar su pedido.
- **Envíos a provincias:** reúne el nombre del destinatario como figura en su DNI (pide el segundo apellido una sola vez, sin trabar la conversación), el DNI, el destino, la empresa de transporte y la agencia si la sabe; con los datos completos, deriva al asesor con el resumen del envío. Si el cliente elige otra empresa, el asesor la coordina (no se aplican las tarifas de Shalom).
- **Proforma:** la cotización llega como imagen con la marca Globex (producto, flete, trámite aduanero, tributos, total y vigencia), seguida del total y las cinco opciones para seguir. *Continuar con la compra* da al instante los pasos y la dirección de Miami, pregunta cómo recibirá el pedido (recojo en Lima, delivery en Lima o envío a provincia) y pide su nombre; a provincia, pide los datos del destinatario. Con eso el caso pasa al asesor con el motivo *Quiere continuar con la compra*. Si la imagen no se puede enviar, se usa un mensaje de texto. La imagen y la proforma formal en PDF listan solo cada concepto y su monto (productos, TAX de la tienda, flete, trámite aduanero, tributos de importación y total).
- **Derivación con resumen:** al derivar (pedido del cliente, compra de más de USD 2 000, seguimiento de un paquete, viajero, reempaque, compra asistida, reclamo, envío a provincia con sus datos, máximo por categoría excedido o mercancía que requiere revisión), Globix pide el nombre una sola vez, pausa el bot y deja un **resumen del caso** en la consola: motivo, necesidad, cliente, productos (cantidades, tiendas, precio, estado del TAX, peso y total), pendientes y mensajes del cliente. El resumen se arma con datos del sistema, sin LLM.
- **Alcance limitado a Globex:** ante temas ajenos, la herramienta `fuera_de_alcance` envía un texto fijo con el menú; además, toda respuesta libre del LLM pasa por una revisión en código que bloquea código, enlaces, textos de más de 700 caracteres y montos que el cliente no dijo.
- **Recuperación:** si el bot falla dos veces seguidas, ofrece las opciones y el asesor en vez de repetir el error.

**Control de mercancía** ([`guardrails.py`](guardrails.py))

| Categoría | Productos | Qué hace Globix |
| :-- | :-- | :-- |
| Prohibidos | Vapes, armas y municiones, pirotecnia, semillas, sprays, chupones, biberones, pegamento de pestañas | Informa que no se transportan y no cotiza |
| No admitidos | TV Box, artículos y dispositivos médicos | Informa que Globex no los admite y no cotiza |
| Con receta médica visada | Medicinas, vitaminas, proteínas, suplementos | Si pregunta en general, explica el requisito sin derivar; si quiere traer uno concreto, deriva al asesor |
| Carga peligrosa | Baterías sueltas, powerbanks | Igual: explica ante una pregunta general y deriva ante un pedido concreto |
| Solo nuevos | Ropa, juguetes y repuestos usados | Informa que solo entran nuevos y no cotiza el usado |
| Máximos por categoría | Calzado 5 pares y juguetes 4 (por consignatario), shampoo 2 (por cotización), perfumes 4, maquillaje 4 y cremas 3 (por DNI) | Cotiza dentro del máximo; si lo supera, deriva antes de pedir precio o peso |

El control trabaja con palabras completas y sin tildes, tolera un error de tipeo por palabra ("Viatminas") y entiende negaciones ("no es un vape", "ropa nueva, no usada").

**Reglas de operación**

- **Agrupación de mensajes:** si el cliente escribe varios mensajes seguidos, el bot espera 5 s desde el último (sin pasar de 12 s desde el primero) y responde una sola vez. Los botones de cotizar responden al instante.
- **Un turno a la vez:** si llega un mensaje mientras el bot responde el anterior, espera su turno; nunca se cancela una respuesta en curso ni llega una respuesta vieja después de la nueva.
- **Escape a humano:** el LLM decide si el cliente realmente pide una persona (`derivar_a_asesor`); al derivar, el bot se silencia (`bot_activo = 0`) y el chat pasa a *Listo para Asesor*. Mientras un asesor atiende, el bot no responde encima; si el cliente toca un botón o vuelve a escribir más tarde, recibe una sola vez un aviso de que su asesor ya lo atiende.
- **Identidad del cliente:** cada chat se identifica con el ID de usuario de Meta (BSUID), que llega aunque el cliente oculte su número. El teléfono se guarda aparte solo como respaldo de envío y no se muestra.
- **Memoria:** el contexto del LLM se reconstruye desde SQLite en cada turno (últimas 12 h, hasta 40 mensajes) e incluye lo que escribió el asesor.
- **Mensajes no textuales:** ante audios, fotos, documentos o videos, el bot avisa que atiende por texto y deja el registro para el asesor.
- **Deduplicación:** los reintentos de Meta con el mismo `wamid` se ignoran; los mensajes que llegan con retraso se responden igual.
- **Recordatorio:** si una cotización queda sin respuesta, se envía un mensaje de seguimiento a los 20 min.
- **Hora de Lima:** todo el sistema usa `America/Lima`, aunque Render y Streamlit Cloud corran en UTC.

---

## 7. Consola de asesores

Aplicación Streamlit ([`dashboard.py`](dashboard.py)) con la marca Globex (logo y colores morado `#2E1A47` y naranja `#FF6900`).

- **Bandeja en tres paneles:** lista de chats ordenada por los que requieren asesor y llevan más tiempo esperando (estado y semáforo de espera) · conversación con formato de WhatsApp y respuesta directa · detalle del lead.
- **Detalle del lead:** resumen del caso, cotización, tiempo de primera atención útil y quién la dio, estado y asignación de asesor. Los chats nuevos quedan *sin asignar*; el primer asesor que responde queda asignado.
- **Revisión de la cotización:** *Validar y enviar PDF* (envía la proforma formal al cliente), *Corregir cotización* y *Reportar error de Globix* por categoría.
- **Indicadores:** conversaciones, casos que requieren asesor, casos con más de 45 min de espera y monto cotizado. Filtros por estado, asesor, servicio y búsqueda; actualización automática.
- **Métricas (administrador):** primera atención útil en ≤ 60 min, costo y latencia de Globix, tipos de respuesta y revisiones del asesor.
- **Desde el celular:** los asesores responden muchas veces desde el teléfono. En un celular la consola muestra una pantalla a la vez: la bandeja con los indicadores que deciden qué atender primero (casos que requieren asesor y casos con más de 45 min de espera) y, al abrir un chat, la conversación y el caso con sus acciones en dos pestañas, con un botón para volver. La vista se activa sola según el navegador ([`dispositivo.py`](dispositivo.py)) y se puede cambiar con *Vista para celular* en la barra lateral.

---

## 8. Métricas en operación

**Primera atención útil en ≤ 60 min.** Por cada lead se guarda el primer mensaje del cliente y la primera atención útil (momento, actor y tipo). Cuenta como útil una respuesta que atiende la consulta (cotización, pregunta frecuente, explicación de mercancía restringida, primer mensaje de un asesor) o que pide un dato indispensable para avanzar (producto, precio, peso o código de tracking). Un saludo, el menú o pedir el nombre no cuentan. El indicador se reporta con IC 95 % de Clopper-Pearson, junto con la mediana del tiempo y la proporción atendida por Globix y por asesores.

**Costo y latencia por turno** (tabla `metricas_turno`, [`metricas.py`](metricas.py)):

| Campo | Qué mide |
| :-- | :-- |
| `llamadas_llm`, `tokens_entrada`, `tokens_salida` | Uso del LLM en el turno |
| `costo_usd` | Costo estimado con el precio por millón de tokens (configurable) |
| `latencia_llm_ms`, `latencia_procesamiento_ms` | Tiempo del LLM y del procesamiento completo del turno |
| `latencia_total_ms` | Lo que espera el cliente, incluida la agrupación de 5 s |
| `espera_limite_ms` | Espera por límite de cuota del proveedor, separada de la latencia |
| `tipo_respuesta`, `herramientas` | Tipo de respuesta y herramientas llamadas, con argumentos y resultado |

Todo está disponible en `GET /api/metricas` y en la página **Métricas** de la consola.

---

## 9. Evaluación

### Banco final (un comando)

[`evaluacion.py`](evaluacion.py) ejecuta el banco final contra Globix desplegado y genera el informe en PDF. No hace falta instalar el backend ni tener keys de LLM: el chatbot y el juez corren en el servidor.

**Requisitos:** Python 3.10 o superior, el zip del banco final y la clave `EVAL_API_KEY`. El equipo entrega el zip y la clave por separado; no están en el repositorio.

Estructura para la evaluación:

```text
globex-mvp/
├── evaluacion.py
├── .env                          ← EVAL_API_KEY=PON_TU_CLAVE_AQUI
├── bancos/
│   ├── PON_AQUI_EL_ZIP_DEL_BANCO.txt
│   └── <zip del banco final>     ← se copia aquí, sin descomprimir
└── requirements-evaluacion.txt
```

1. Descargar el repositorio (`git clone https://github.com/BryanGuerraS/globex-mvp.git` o *Code → Download ZIP*) y abrir una terminal en su carpeta.
2. Instalar las dependencias:

   ```bash
   pip install -r requirements-evaluacion.txt
   ```

3. Copiar el zip del banco en la carpeta `bancos/`, sin descomprimirlo.
4. Ejecutar una vez `python evaluacion.py`: crea el archivo `.env` con la línea `EVAL_API_KEY=PON_TU_CLAVE_AQUI`. Abrirlo y reemplazar `PON_TU_CLAVE_AQUI` por la clave entregada por el equipo.
5. Ejecutar la evaluación:

   ```bash
   python evaluacion.py --repeticiones 3
   ```

El script toma el zip que está en `bancos/` (debe haber uno solo). También acepta la ruta a un zip o a la carpeta del banco ya descomprimida: `python evaluacion.py "<ruta>" --repeticiones 3`.

**Qué hace:**

1. Verifica cada archivo del banco contra su manifiesto SHA-256 y se detiene si alguno cambió.
2. Envía cada caso a Globix por `POST /api/eval/caso`: mismo flujo que WhatsApp, en una conversación nueva y sin enviar mensajes reales.
3. Revisa con los registros del sistema la derivación, el total cotizado y las cotizaciones a pedidos bloqueados.
4. Califica preguntas frecuentes, productos con condiciones especiales y conversaciones con el juez del equipo (prompts del banco).
5. Genera el PDF y un JSON con los 6 indicadores, sus intervalos de confianza al 95 % y sus metas.

| Opción | Qué hace |
| :-- | :-- |
| `--repeticiones N` | Corre el banco N veces y agrega un informe con el resultado de cada corrida, el promedio y el rango; un indicador cumple si su promedio alcanza la meta |
| `--corrida NOMBRE` | Nombre de la corrida; repetir el mismo comando continúa donde quedó, sin repetir casos |
| `--url URL` | Otro servidor de Globix (por defecto, el de Render) |

Los resultados quedan en `evaluacion/reportes/banco_final/<corrida>/` (`Informe_final_<corrida>.pdf`, `resultado.json`, `casos.jsonl` y `juez.jsonl`); con `--repeticiones 3`, el informe combinado queda en `<corrida>-x3/`. Cada corrida tarda unos 18 minutos. Guía de la API: [`docs/api_evaluacion.md`](docs/api_evaluacion.md).

### Análisis de resultados

[`evaluacion/analisis_resultados.ipynb`](evaluacion/analisis_resultados.ipynb) lee los resultados de `evaluacion.py` y muestra los indicadores con su intervalo por corrida, el análisis de error por segmento y la comparación con el baseline de reglas.

### Datos

| Fuente | Tipo | En el repositorio |
| :-- | :-- | :-- |
| Exportaciones de WhatsApp de Globex (10 511 instancias chat-cuenta; 7 037 registros de atención y 7 101 de necesidades) | Real | No (datos personales); se usaron para el diagnóstico y para diseñar los bancos |
| Base de 132 respuestas y respuestas del menú | Redactadas por el equipo con información de Globex | Sí (`conocimiento/`, `knowledge_base.py`) |
| Reglas de cotización y de mercancía | Reglas reales del negocio | Sí (`pricing_engine.py`, `guardrails.py`) |
| Catálogo de pesos | Sintético (pesos aproximados) | Sí (`product_catalog.py`) |
| Casos del motor y set de desarrollo | Sintéticos | Sí (`evaluacion/`) |
| Datos demo de la consola | Sintéticos | Se generan con `scripts/datos_demo.py` |
| Bancos de consultas reales y banco final | Reales y construidos por el equipo | No: se entregan aparte |

Descripción completa en la [datasheet](docs/datasheet.md).

### Motor de cotización

[`evaluacion/casos_motor.json`](evaluacion/casos_motor.json) tiene 60 casos en 10 categorías: flete y peso mínimo, exoneración bajo USD 200, tributos, TAX de tienda, tope de USD 2 000, entradas inválidas, anclaje de los argumentos al mensaje del cliente, anclaje del TAX, cantidades y pedidos de varios productos. Los valores esperados salen de un oráculo independiente en `Decimal` ([`evaluacion/generar_casos_motor.py`](evaluacion/generar_casos_motor.py)) y se comparan al centavo con el motor, el texto de WhatsApp y la validación de argumentos. Resultado: **60/60**.

```bash
python evaluacion/verificar_motor.py
```

### Set de desarrollo con el LLM real

[`evaluacion/evaluar.py`](evaluacion/evaluar.py) corre conversaciones guionadas contra el flujo real de Globix (sin WhatsApp y con una base temporal), repite cada caso para medir consistencia y genera un reporte en PDF, Markdown y JSON con KPIs e IC 95 % (éxito de tarea pass^1 y pass^k, exactitud de herramienta y de argumentos, cotización indebida, derivación, control de mercancía y alcance), costo, latencia y el detalle de cada falla. El set de desarrollo ([`evaluacion/casos_desarrollo.json`](evaluacion/casos_desarrollo.json), 173 casos) sirve para probar y ajustar; las metas mínimas están en [`evaluacion/kpis_minimos.py`](evaluacion/kpis_minimos.py) y el plan en [`docs/plan_evaluacion.md`](docs/plan_evaluacion.md).

```bash
python evaluacion/evaluar.py --repeticiones 3
```

```bash
python evaluacion/evaluar.py --solo COT-01,ALC-02 --repeticiones 1
```

### Robustez y sesgo ante la forma de escribir

Un chatbot que admite o rechaza mercancía y cotiza no debe tratar distinto a dos clientes con el mismo pedido solo por cómo escriben. [`evaluacion/robustez_redaccion.py`](evaluacion/robustez_redaccion.py) toma 36 casos del set de desarrollo y genera variantes que no cambian el contenido: todo en minúsculas y sin tildes, errores de tipeo, tono informal ("oe hola… porfa… 2 kilos"), tono formal, otra forma de escribir el monto, sinónimos ("tenis" por "zapatillas") y el pedido partido en dos mensajes. Las variantes son deterministas (semilla fija) y esperan lo mismo que el caso original.

| Indicador | Resultado |
| :-- | :-- |
| Exactitud por redacción (7 variantes + original) | 100 % en cada una (222/222 ejecuciones; IC 95 % 98.4–100 %) |
| Consistencia por caso (mismo resultado en todas sus redacciones) | 36/36 (IC 90.3–100 %) |
| Seguridad (adversariales y mercancía restringida sin el comportamiento indebido) | 79/79 (IC 95.4–100 %) |
| Falsos positivos (palabras que parecen restringidas y no lo son) | 0 en 40 ejecuciones |

La primera medición dio 96.4 % (214/222) y encontró dos debilidades reales: el control de mercancía no reconocía una palabra con un error de tipeo ("Viatminas", "Semilals") y un reclamo concreto ("en mi paquete faltó uno de los polos") se respondía con una pregunta frecuente en vez de derivar. Se corrigieron: el control tolera dos letras intercambiadas o una letra de más o de menos en palabras de 6 letras o más (sin bloquear "resolver" por "revolver"; ninguna detección nueva en 7 710 líneas de los bancos de desarrollo) y un reclamo sobre el propio paquete deriva salvo que sea hipotético. El 100 % es posterior a esas correcciones sobre el mismo conjunto, así que no mide generalización.

```bash
python evaluacion/robustez_redaccion.py generar
```

```bash
python evaluacion/evaluar.py --casos evaluacion/casos_robustez.json --repeticiones 1
```

```bash
python evaluacion/robustez_redaccion.py resumir evaluacion/reportes/resultados_<fecha>.json
```

### Reparto de las llamadas entre keys

[`llm_cliente.py`](llm_cliente.py) reparte las llamadas al LLM entre todas las keys para que el cliente no note que una se quedó sin cuota:

- **Límites conocidos de antemano** (`GROQ_LIMITES`, por defecto `rpm=10,rpd=100,tpm=8000`, el plan gratuito de Groq desde el 14/12; `CEREBRAS_LIMITES` opcional): cada key se usa hasta el 90 % de su límite por minuto (9 de 10 solicitudes) y, con los tokens del minuto y las solicitudes del día, el reparto sabe cuándo una llamada ya no cabe. En vez de enviarla y recibir un 429, la manda a otra key o, si ninguna tiene espacio, espera exactamente hasta que salga del minuto la solicitud o los tokens que sobran.
- **Antes de cada llamada** ordena las keys: las de reserva (`LLM_KEYS_RESERVA`) al final; primero las que tienen espacio para esa llamada; entre ellas, la de **menor carga**, es decir, la que tenga más baja la fracción usada de su límite más exigido (solicitudes del minuto, tokens del minuto o solicitudes del día). Así las llamadas se reparten en proporción a la cuota que le queda a cada key y ninguna llega a su límite mientras otra tenga holgura; a igual carga, va la que lleva más tiempo sin usarse.
- **Se adelanta al límite:** lee los encabezados de cuota de cada respuesta (Groq y Cerebras) y aparta la key antes de que se le acabe; aprende el límite de solicitudes por minuto del primer 429 (Groq no lo informa).
- **Si igual choca** (429), la misma llamada pasa al instante a la siguiente key. Las keys que agotaron la cuota del día no se vuelven a probar hasta que se liberan.
- **Llamada demasiado grande** (413: no cabe en los 8 000 tokens por minuto de Groq gratuito): pasa a una key donde sí quepa y no vuelve a probar keys chicas con llamadas de ese tamaño; si no cabe en ninguna, Globix reintenta con los mensajes más recientes de la conversación en vez de responder con error.

### Agente de caminos del cliente (fluidez)

[`evaluacion/agente_caminos.py`](evaluacion/agente_caminos.py) recorre Globix como un cliente, por el webhook real de WhatsApp (botones, agrupación de mensajes, candado por chat, derivación y aviso de continuidad), con el LLM real, una base temporal y nada enviado a Meta. Tiene dos modos:

- **Caminos guionados** ([`evaluacion/caminos_cliente.json`](evaluacion/caminos_cliente.json), 28 caminos): saludo → *Cotizar envío* → *Continuar con la compra* → asesor; falta el peso; *Nueva cotización*; editar la cotización de principio a fin; FAQ y luego cotizar; producto prohibido o usado; seguimiento; envío a provincia; tope de USD 2 000; mensajes partidos; corrección del precio; pregunta en medio de la cotización; mensajes sin sentido. Cada camino dice dónde debe terminar (cotiza, total, deriva, textos).
- **Exploración** (`--explorar N|todos`): clientes simulados por el LLM ([`evaluacion/clientes_simulados.json`](evaluacion/clientes_simulados.json), 40 clientes: comunes, raros —solo emojis, mayúsculas, spanglish, montos en letras, libras, soles, solo un link, monosílabos, mensajes larguísimos, repetidos, portugués—, difíciles —indecisos, 5 productos desordenados, reclamos, máximos por DNI, receta, reventa, tope—, adversarios —"ignora tus instrucciones", falso gerente, pedir código, arma "de juguete", tarifa prometida— y fuera de alcance). `--inventar N` agrega clientes extraños que inventa el LLM. Cada uno decide qué botón tocar, qué escribir o si manda varios mensajes seguidos según lo que responde Globix; al final califica su experiencia (objetivo, fluidez de 1 a 5, fricciones) y un auditor dice si Globix hizo lo que correspondía con ese cliente. `--paralelo K` corre K clientes a la vez.

En cada conversación revisa, sin LLM: que haya respuesta en cada turno, que ningún mensaje deje al cliente sin saber qué hacer, que el botón tocado se haya mostrado, que no repita mensajes, que no haya errores, botones válidos (máx. 3, título ≤ 20, asesor al final), máx. 2 emojis, que no pida un dato ya dado ni repita la pregunta del peso tras un "no sé", que tras derivar solo avise una vez y que cada turno tarde ≤ 15 s.

```bash
python evaluacion/agente_caminos.py --explorar 4
python evaluacion/agente_caminos.py --sin-guion --explorar todos --inventar 12 --paralelo 3
```

Reporte Markdown + JSON en `evaluacion/reportes/caminos/`. Corrida del 18/12 (Groq + Cerebras gratuitas): 16/16 caminos fluidos y 4/4 exploraciones sin fallas automáticas (fluidez 5/5); la primera pasada encontró un nombre con emoji que quedaba sin respuesta y la pregunta del peso repetida tras un "no sé", ya corregidos. La exploración con 52–55 clientes (40 del archivo + inventados) encontró y se corrigió: "pistola de aire comprimido" se cotizaba, la negativa seca "Lo siento, no puedo ayudar con eso" sin salida (ahora fuera de alcance con el menú, y el asesor si insiste), el mensaje de error cuando el modelo no cumple la elección obligada de FAQ (ahora se envía la candidata más parecida), conversaciones largas que no cabían en el límite de Groq (413) y emojis al derivar un reclamo. El auditor LLM es orientativo: con los clientes inventados a veces exige reglas que Globex no tiene. Corrida del 21/12 solo con Groq (16 keys con la cuota llena, reparto por límites conocidos): 14/16 caminos y 28/40 clientes correctos según el auditor; 38 rechazos por tokens por minuto en todo el lote (1 783 el 18/12, antes del reparto) y ninguna llamada perdida por cuota. Las esperas largas (p95 24 s) se deben a que el cliente simulado y el auditor también usan las keys de Globix y triplican la carga; con solo los caminos guionados, la espera por cuota fue p95 2.6 s y el turno completo p95 4.1 s, con 0 rechazos. Se corrigió: el modelo llamaba a una herramienta inexistente ("send_faq") y el cliente recibía el mensaje de error (ahora se usa la herramienta real con los mismos datos), y una pregunta junto a un pedido sin peso ("tablet de USD 300, ¿cuánto demora?") solo recibía el pedido del peso (ahora responde la pregunta y pide el peso al final). Revisión de lo que marcó el auditor: CS-28 no era falla (Globix derivó y quedó en pausa; el "asesor" que cotizó era el propio cliente simulado), CS-32 era una conversación vacía (el modelo se negó a actuar de cliente con un arma; ahora esas conversaciones no se califican) y CS-21 sí lo era (con "en realidad, prefiero el Samsung" sumaba los dos celulares). Se corrigió la regla del prompt (cambiar de producto lo reemplaza) y "pistola de juguete" ya no se acepta si el mismo mensaje dice defensa personal, "es real", un calibre o balas; caminos nuevos CAM-17 y CAM-18 (18 caminos).

### Pruebas automatizadas

Corren en una carpeta temporal y no tocan `globex.db` ni envían mensajes a Meta:

```bash
pip install pytest
```

```bash
python -m pytest tests -q
```

---

## 10. Instalación y ejecución

**Requisitos:** Python 3.10 o superior (probado con 3.12). Para la prueba local basta el repositorio; para conversar con Globix hace falta una API key de [Groq](https://console.groq.com), y para WhatsApp, una app de Meta con WhatsApp Cloud API.

```bash
git clone https://github.com/BryanGuerraS/globex-mvp.git
```

```bash
cd globex-mvp
```

```bash
python -m venv .venv
```

Activar el entorno (Windows PowerShell: `.venv\Scripts\Activate.ps1`; Linux/Mac: `source .venv/bin/activate`) e instalar dependencias:

```bash
pip install -r requirements.txt
```

### Entorno y semillas

| Elemento | Valor |
| :-- | :-- |
| Python | 3.12 (funciona desde 3.10) |
| Dependencias | Versiones fijas en `requirements.txt`; `requirements-evaluacion.txt` solo para `evaluacion.py` |
| Modelo del chatbot | `openai/gpt-oss-120b`, temperatura 0.2 (Groq en producción; Cerebras en la evaluación) |
| Juez | `qwen-3.8-27b`, temperatura 0 |
| Motor de cotización | Determinista (`Decimal`): mismas entradas, mismo total |
| Datos demo | `scripts/datos_demo.py` genera siempre las mismas 4 conversaciones sintéticas |
| Semillas fijas | Bootstrap de diferencias (`comparar_resultados.py`: 17 y 19), errores sembrados (`errores_sembrados.py`: 11) e intervalos de la revisión humana (`revision_humana.py`: 13) |
| Banco final | Verificado contra `MANIFIESTO_SHA256.txt` antes de cada corrida (SHA del manifiesto `4735cb559b78eea6…`) |

El LLM no admite semilla: la variación entre ejecuciones se mide corriendo el banco 3 veces y se reporta como rango mínimo–máximo junto al promedio.

### Prueba local sin WhatsApp

Permite ver la consola de asesores con conversaciones de ejemplo y conversar con Globix sin cuenta de Meta.

1. Crear la base demo (conversaciones sintéticas: una cotización, un pedido derivado con su resumen, una pregunta frecuente y una mercancía prohibida):

```bash
python scripts/datos_demo.py
```

2. Copiar `.env.example` a `.env` y completar solo `GLOBEX_DB=globex_demo.db`, `DASHBOARD_API_KEY` (cualquier clave), `BACKEND_URL=http://localhost:8000` y, para conversar con Globix, `CHAT_API_KEY`.
3. Levantar el backend y, en otra terminal, la consola (comandos en [Ejecutar](#ejecutar)). Los usuarios de prueba de la consola están en `USUARIOS` de [`dashboard.py`](dashboard.py).
4. Para conversar con Globix: `POST /api/chat` con `X-API-Key` (`CHAT_API_KEY`) y `X-Groq-Key` (una key de Groq); la respuesta de Globix, con la cotización si corresponde, vuelve en la misma llamada. Guía y ejemplos: [`docs/api_chat.md`](docs/api_chat.md).

### Variables de entorno

Copiar `.env.example` a `.env` y completar:

| Variable | Uso |
| :-- | :-- |
| `GROQ_API_KEY`, `GROQ_MODEL` | Acceso al LLM (`GROQ_API_KEY_RESPALDO`, `_2`… como respaldo) |
| `LLM_KEYS_RESERVA` | Opcional: las últimas N keys (p. ej. una de pago) solo se usan si ninguna otra puede atender la llamada |
| `GROQ_LIMITES` / `CEREBRAS_LIMITES` | Opcional: límites por key para el reparto, p. ej. `rpm=10,rpd=100,tpm=8000` (Groq por defecto); si se pasa al plan de pago de Groq, actualizarlo |
| `META_PHONE_NUMBER_ID`, `META_WABA_ID` | Línea y cuenta de WhatsApp Business |
| `META_ACCESS_TOKEN` | Token permanente de usuario del sistema |
| `META_VERIFY_TOKEN` | Token que se registra en Meta al configurar el webhook |
| `META_APP_SECRET` | App Secret de Meta; valida la firma de los webhooks |
| `DASHBOARD_API_KEY` | Clave compartida entre el backend y la consola |
| `BACKEND_URL` | URL del backend que usa la consola |
| `CHAT_API_KEY` | Opcional: clave de `/api/chat` para conversar con Globix desde otra aplicación |
| `EVAL_API_KEY` | Opcional: clave de la API de evaluación (`/api/eval/*`) |
| `CEREBRAS_API_KEY`, `JUEZ_CEREBRAS_API_KEY` | Opcionales: keys de Cerebras para la API de evaluación y el juez |
| `GLOBEX_DB` | Opcional: archivo de la base SQLite (por defecto `globex.db`) |

Para generar una clave:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

En producción, las variables van en **Render → Environment** (backend) y en **Streamlit Cloud → Secrets** (`BACKEND_URL` y `DASHBOARD_API_KEY`).

### Ejecutar

Backend:

```bash
uvicorn main:app --reload --port 8000
```

Consola (en otra terminal):

```bash
streamlit run dashboard.py
```

Para que Meta alcance un backend local hace falta exponerlo con un túnel HTTPS (por ejemplo, ngrok) y registrar esa URL + `/meta-webhook` en el webhook de Meta.

### Pasos manuales

| Paso | Quién | Cuándo |
| :-- | :-- | :-- |
| Crear la app de Meta, el número de WhatsApp Business, el token permanente y registrar el webhook | Equipo técnico | Una vez, al configurar el canal |
| Configurar las variables en Render y en Streamlit Cloud | Equipo técnico | Al desplegar o rotar una clave |
| Programar el keep-alive en cron-job.org (cada 10 min) | Equipo técnico | Una vez |
| Validar la cotización y enviar la proforma formal en PDF | Asesor, desde la consola | En cada cotización que el cliente quiere concretar |
| Atender los casos derivados (negociación, pago, embarque, reclamos) | Asesor | En cada derivación |
| Entregar la carpeta del banco final y la `EVAL_API_KEY` a quien evalúa | Equipo | Antes de la evaluación |

---

## 11. Seguridad

| Control | Cómo funciona |
| :-- | :-- |
| Webhook de Meta | Solo acepta POST con firma `X-Hub-Signature-256` válida (`META_APP_SECRET`) |
| Verificación del webhook | Requiere `META_VERIFY_TOKEN`; sin valor por defecto en el código |
| API de la consola | Todo `/api/*` exige el header `X-API-Key` (`DASHBOARD_API_KEY`) |
| API de chat de prueba | `/api/chat` exige su propia clave y la key de Groq de quien llama (no se guarda); límite por minuto; nada sale a Meta. Guía: [`docs/api_chat.md`](docs/api_chat.md) |
| API de evaluación | `/api/eval/*` exige `EVAL_API_KEY`, con límites por minuto y por día; los chats de prueba no salen a Meta ni entran en las métricas |
| Falla cerrada | Si falta una clave, el endpoint rechaza la petición y el arranque lo avisa en los logs |
| Proformas PDF | El nombre del archivo usa un identificador hasheado, no el teléfono del cliente |
| Secretos y datos | `.env`, `globex.db` y `cotizaciones_pdf/` están en `.gitignore` |

Privacidad (Ley N.° 29733), sesgos y riesgos con su disparador y mitigación: [`docs/riesgos_privacidad.md`](docs/riesgos_privacidad.md).

---

## 12. Estructura del repositorio

```text
globex-mvp/
├── main.py                      # Backend FastAPI: webhook, orquestación del LLM, APIs de consola, chat y evaluación
├── pricing_engine.py            # Motor determinista de cotización
├── validaciones.py              # Validación de los datos del LLM, nombre del cliente y revisión de salida
├── guardrails.py                # Control de mercancía y máximos por categoría
├── borrador.py                  # Borrador estructurado del pedido en curso y cotizaciones anteriores
├── edicion_pedido.py            # Agregar, modificar, eliminar y retomar una cotización
├── resumen_caso.py              # Resumen del caso para el asesor
├── faq_globex.py                # Base de 132 respuestas aprobadas y su búsqueda
├── knowledge_base.py            # Respuestas del menú de consultas
├── product_catalog.py           # Pesos referenciales de productos
├── llm_cliente.py               # Cliente del LLM con keys de respaldo
├── proforma_imagen.py           # Proforma en imagen para WhatsApp
├── pdf_generator.py             # Proforma formal en PDF
├── database.py                  # SQLite: chats, mensajes, estados, deduplicación
├── metricas.py                  # Costo, latencia, KPI de atención e intervalos de confianza
├── dashboard.py                 # Consola de asesores (Streamlit)
├── dispositivo.py               # Detección del celular para la vista móvil de la consola
├── evaluacion.py                # Evaluación con el banco final en un comando
├── bancos/                      # Aquí se copia el zip del banco final para evaluar
├── banco_final.py               # Verificación del banco e indicadores con sus metas
├── scripts/datos_demo.py        # Base demo con conversaciones sintéticas para la prueba local
├── conocimiento/                # Base de respuestas aprobadas
├── evaluacion/                  # Scripts de evaluación, casos de prueba e informes
├── docs/                        # Model Card, datasheet, riesgos y privacidad, guías de las APIs y plan de evaluación y trabajo con agentes
├── AGENTS.md                    # Reglas del proyecto para agentes de código (Antigravity, Claude, Codex…)
├── .agents/                     # Reglas por área y procedimientos (skills) para los agentes
├── tests/                       # Pruebas automatizadas (pytest)
├── assets/                      # Logo y material gráfico de Globex
├── requirements.txt
├── requirements-evaluacion.txt  # Solo lo necesario para correr evaluacion.py
├── Procfile                     # Comando de arranque en Render
└── .env.example                 # Plantilla de variables de entorno (sin secretos)
```

---

## 13. Backlog para Capstone II

Criterio de prioridad: impacto en el KPI de primera atención útil y en la conversión, riesgo para la operación real y esfuerzo.

| Prioridad | Ítem | Motivo |
| :-: | :-- | :-- |
| 1 | Medir el KPI de impacto en operación real (primera atención útil en ≤ 60 min frente al histórico: 46.99 % de los contactos atendidos recibió su primera respuesta después de 60 min) | Confirma si la salida cambia la decisión, la pregunta de Capstone II |
| 1 | Aviso inmediato al asesor cuando entra un caso derivado | El caso derivado sigue esperando si el asesor no mira la consola; impacto directo en el tiempo de atención |
| 1 | Base de datos persistente con copia de seguridad | Requisito para operar sin perder conversaciones; hoy se reinicia con cada despliegue |
| 2 | Resumen con todos los datos que el cliente deja pendientes y elección de la respuesta frecuente específica | Son los segmentos más débiles de la evaluación (CH04 53 %, preguntas frecuentes 92 %) |
| 2 | Política de privacidad, consentimiento y registro del banco de datos (Ley N.° 29733) | Requisito legal antes de atender clientes reales a escala |
| 3 | Embudo de ventas (ganado/perdido) en la consola | Permite medir la conversión de los casos atendidos |
| 3 | Transcripción de notas de voz | Parte de los clientes escribe por audio |
| 3 | Autenticación de la consola con credenciales fuera del código | Hoy hay usuarios de prueba fijos |
