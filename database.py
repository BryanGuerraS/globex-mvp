import json
import os
from datetime import datetime, timedelta
import sqlite3
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

# Hora de Perú en todo el sistema: Render y Streamlit Cloud corren en UTC.
ZONA_HORARIA = ZoneInfo("America/Lima")


def ahora() -> datetime:
    """Fecha y hora actual de Lima (sin zona, como se guarda en SQLite)."""
    return datetime.now(ZONA_HORARIA).replace(tzinfo=None)

# Archivo de la base. La variable GLOBEX_DB (también desde .env) permite usar otra, por ejemplo la demo
DB_FILE = "globex.db"


def get_connection():
    conn = sqlite3.connect(os.getenv("GLOBEX_DB") or DB_FILE, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    """Inicializa y migra las tablas con los nuevos campos de negocio."""
    with get_connection() as conn:
        cursor = conn.cursor()

        # 1. Tabla de Chats / Leads
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS chats (
                chat_id TEXT PRIMARY KEY,
                nombre TEXT,
                tipo_contacto TEXT DEFAULT 'Nuevo prospecto',
                servicio TEXT DEFAULT 'Cotización Courier',
                producto TEXT,
                cotizacion_total REAL,
                asesor_asignado TEXT,
                estado TEXT DEFAULT 'Atendido por Bot',
                paso_happy_path INTEGER DEFAULT 1,
                bot_activo INTEGER DEFAULT 1,
                recordatorio_enviado INTEGER DEFAULT 0,
                ultimo_mensaje_cliente_at TIMESTAMP,
                updated_at TIMESTAMP
            )
        """
        )

        # 2. Tabla de Mensajes (con id_mensaje único para deduplicación HP01)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                id_mensaje TEXT UNIQUE,
                chat_id TEXT,
                emisor TEXT,
                texto TEXT,
                timestamp TIMESTAMP,
                FOREIGN KEY (chat_id) REFERENCES chats (chat_id)
            )
        """
        )

        # 3. Migraciones seguras para chats (por si la BD ya existía)
        cursor.execute("PRAGMA table_info(chats)")
        columnas = [row["name"] for row in cursor.fetchall()]

        if "tipo_contacto" not in columnas:
            cursor.execute(
                "ALTER TABLE chats ADD COLUMN tipo_contacto TEXT DEFAULT 'Nuevo prospecto'"
            )
        if "servicio" not in columnas:
            cursor.execute(
                "ALTER TABLE chats ADD COLUMN servicio TEXT DEFAULT 'Cotización Courier'"
            )
        if "ultimo_mensaje_cliente_at" not in columnas:
            cursor.execute(
                "ALTER TABLE chats ADD COLUMN ultimo_mensaje_cliente_at TIMESTAMP"
            )
        if "recordatorio_enviado" not in columnas:
            cursor.execute(
                "ALTER TABLE chats ADD COLUMN recordatorio_enviado INTEGER DEFAULT 0"
            )
        # Nombre que el cliente nos dio (distinto del nombre de perfil de WhatsApp)
        if "nombre_cliente" not in columnas:
            cursor.execute("ALTER TABLE chats ADD COLUMN nombre_cliente TEXT")
        if "esperando_nombre" not in columnas:
            cursor.execute(
                "ALTER TABLE chats ADD COLUMN esperando_nombre INTEGER DEFAULT 0"
            )
        # Teléfono solo si Meta lo envía; se usa como respaldo de envío, no se muestra
        if "telefono" not in columnas:
            cursor.execute("ALTER TABLE chats ADD COLUMN telefono TEXT")
        # Derivación al asesor: motivo, momento y resumen del caso
        if "motivo_derivacion" not in columnas:
            cursor.execute("ALTER TABLE chats ADD COLUMN motivo_derivacion TEXT")
        if "derivado_at" not in columnas:
            cursor.execute("ALTER TABLE chats ADD COLUMN derivado_at TIMESTAMP")
        if "resumen_caso" not in columnas:
            cursor.execute("ALTER TABLE chats ADD COLUMN resumen_caso TEXT")
        # KPI de primera atención útil en <= 60 min
        for columna, tipo in (
            ("primer_mensaje_at", "TIMESTAMP"),
            ("primera_util_at", "TIMESTAMP"),
            ("primera_util_actor", "TEXT"),
            ("primera_util_tipo", "TEXT"),
            # Versión estricta (dato secundario): solo respuestas que resuelven la consulta
            ("primera_resolutiva_at", "TIMESTAMP"),
            ("primera_resolutiva_actor", "TEXT"),
            ("primera_resolutiva_tipo", "TEXT"),
        ):
            if columna not in columnas:
                cursor.execute(f"ALTER TABLE chats ADD COLUMN {columna} {tipo}")

        # 3b. Métricas por turno del bot (costo, latencia y herramientas usadas)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS metricas_turno (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT,
                timestamp TIMESTAMP,
                tipo_respuesta TEXT,
                llamadas_llm INTEGER,
                tokens_entrada INTEGER,
                tokens_salida INTEGER,
                costo_usd REAL,
                latencia_llm_ms REAL,
                latencia_procesamiento_ms REAL,
                latencia_total_ms REAL,
                herramientas TEXT
            )
        """
        )
        # Espera por límites de Groq (429), aparte de la latencia del LLM
        cursor.execute("PRAGMA table_info(metricas_turno)")
        if "espera_limite_ms" not in [row["name"] for row in cursor.fetchall()]:
            cursor.execute("ALTER TABLE metricas_turno ADD COLUMN espera_limite_ms REAL DEFAULT 0")

        # 3b'. Revisión del asesor (componente 5 del E3): validaciones de
        # cotización y errores reportados, con quién y cuándo.
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS revisiones_asesor (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id TEXT,
                tipo TEXT,
                categoria TEXT,
                nota TEXT,
                mensaje_id INTEGER,
                asesor TEXT,
                cotizacion_total REAL,
                timestamp TIMESTAMP
            )
        """
        )

        # 3d. Borrador estructurado del pedido (lo que Globix entendió, aunque no haya cotización)
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS borrador_pedido (
                chat_id TEXT PRIMARY KEY,
                datos TEXT,
                actualizado_at TIMESTAMP
            )
        """
        )

        # El cambio de tabla y columna se confirma en una sola transacción.
        if not conn.in_transaction:
            cursor.execute("BEGIN IMMEDIATE")
        if cursor.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='menus_proforma'").fetchone():
            cursor.execute("ALTER TABLE menus_proforma RENAME TO envios_pendientes")
            cursor.execute("ALTER TABLE envios_pendientes RENAME COLUMN desglose TO datos")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS envios_pendientes (
                chat_id TEXT PRIMARY KEY,
                wamid TEXT NOT NULL UNIQUE,
                datos TEXT NOT NULL,
                reservado_hasta TIMESTAMP
            )
            """
        )

        # 3c. Valores antiguos: nombres de tipo de contacto y asesor de ejemplo
        cursor.execute("UPDATE chats SET tipo_contacto = 'Nuevo prospecto' WHERE tipo_contacto LIKE '%Prospecto Nuevo%'")
        cursor.execute("UPDATE chats SET tipo_contacto = 'Cliente recurrente' WHERE tipo_contacto LIKE '%Cliente Frecuente%'")
        cursor.execute("UPDATE chats SET asesor_asignado = NULL WHERE asesor_asignado LIKE '%(Asesor %'")

        # 4. Migración segura para messages
        cursor.execute("PRAGMA table_info(messages)")
        cols_msg = [row["name"] for row in cursor.fetchall()]
        if "id_mensaje" not in cols_msg:
            cursor.execute("ALTER TABLE messages ADD COLUMN id_mensaje TEXT")

        conn.commit()


def obtener_chats_para_recordatorio() -> List[Dict]:
    """Busca leads que cotizaron, llevan más de 20 min en silencio y no han recibido recordatorio."""
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM chats 
            WHERE estado = 'Atendido por Bot'
              AND cotizacion_total > 0
              AND recordatorio_enviado = 0
              AND bot_activo = 1
        """)
        return [dict(row) for row in cursor.fetchall()]


def marcar_recordatorio_enviado(chat_id: str):
    """Marca el lead para no enviarle recordatorios repetidos."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "UPDATE chats SET recordatorio_enviado = 1 WHERE chat_id = ?",
            (chat_id,),
        )
        conn.commit()


def calcular_tiempo_relativo(dt_str: Optional[str]) -> Dict[str, str]:
    """Calcula el tiempo transcurrido y devuelve un texto amigable con color de semáforo."""
    if not dt_str:
        return {"texto": "Sin actividad", "color": "gray", "minutos": 0}

    try:
        if isinstance(dt_str, str):
            dt_clean = dt_str.split(".")[0]
            dt = datetime.strptime(dt_clean, "%Y-%m-%d %H:%M:%S")
        else:
            dt = dt_str

        diferencia = ahora() - dt
        minutos = int(diferencia.total_seconds() / 60)

        if minutos < 1:
            texto = "Hace un momento"
        elif minutos < 60:
            texto = f"Hace {minutos} min"
        elif minutos < 1440:
            horas = minutos // 60
            texto = f"Hace {horas} h"
        else:
            dias = minutos // 1440
            texto = f"Hace {dias} d"

        if minutos < 15:
            color = "🟢"
        elif minutos <= 45:
            color = "🟡"
        else:
            color = "🔴"

        return {"texto": texto, "color": color, "minutos": minutos}
    except Exception:
        return {"texto": "Reciente", "color": "🟢", "minutos": 0}


def registrar_mensaje_saliente(
    chat_id: str, emisor: str, texto: str, cotizacion: Optional[Dict] = None,
    *, esperar: Optional[str] = None, pendientes: Optional[Dict] = None, anterior: Optional[str] = None,
    cambio_borrador: Optional[Tuple[Dict, Dict]] = None,
):
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        now = ahora()

        cursor.execute(
            """
            INSERT INTO messages (chat_id, emisor, texto, timestamp)
            VALUES (?, ?, ?, ?)
        """,
            (chat_id, emisor, texto, now),
        )

        # El historial y el total se activan juntos al aceptar WhatsApp el mensaje.
        # Si el cliente ya cambió el pedido durante el envío, conservar ese cambio.
        if cambio_borrador is not None:
            previo, nuevo = cambio_borrador
            fila = cursor.execute("SELECT datos FROM borrador_pedido WHERE chat_id = ?", (chat_id,)).fetchone()
            if not fila or json.loads(fila["datos"]) != previo:
                return
            cursor.execute(
                "UPDATE borrador_pedido SET datos = ?, actualizado_at = ? WHERE chat_id = ?",
                (json.dumps(nuevo, ensure_ascii=False), now.strftime("%Y-%m-%d %H:%M:%S"), chat_id),
            )

        # Una respuesta tardía no debe cancelar la secuencia nueva de otro turno.
        if anterior:
            vigente = cursor.execute(
                "DELETE FROM envios_pendientes WHERE chat_id = ? AND wamid = ?", (chat_id, anterior)
            ).rowcount
            if not vigente:
                return  # Ya hay otro turno. No sobrescribir su total ni su próxima respuesta.
        else:
            cursor.execute("DELETE FROM envios_pendientes WHERE chat_id = ?", (chat_id,))
        if esperar and pendientes:
            cursor.execute(
                "INSERT INTO envios_pendientes (chat_id, wamid, datos) VALUES (?, ?, ?)",
                (chat_id, esperar, json.dumps(pendientes, ensure_ascii=False)),
            )

        if cotizacion:
            cursor.execute(
                """
                UPDATE chats SET 
                    producto = ?,
                    cotizacion_total = ?,
                    paso_happy_path = 3,
                    servicio = 'Cotización Courier',
                    updated_at = ?
                WHERE chat_id = ?
            """,
                (
                    f"Envío de {cotizacion.get('peso_kg', 0)} kg",
                    cotizacion.get("costo_total", 0.0),
                    now,
                    chat_id,
                ),
            )
        else:
            cursor.execute(
                "UPDATE chats SET updated_at = ? WHERE chat_id = ?",
                (now, chat_id),
            )

        conn.commit()


def reservar_envio_pendiente(wamid: str) -> Optional[Dict]:
    """Reserva la continuación de un mensaje, incluso si llegan varios acuses a la vez."""
    with get_connection() as conn:
        fila = conn.execute(
            """SELECT p.chat_id, p.datos, c.cotizacion_total, c.bot_activo
               FROM envios_pendientes p JOIN chats c ON c.chat_id = p.chat_id
               WHERE p.wamid = ?""",
            (wamid,),
        ).fetchone()
        if not fila:
            return None
        momento = ahora()
        reserva = conn.execute(
            """UPDATE envios_pendientes SET reservado_hasta = ?
               WHERE wamid = ? AND (reservado_hasta IS NULL OR reservado_hasta < ?)""",
            (momento + timedelta(minutes=1), wamid, momento),
        )
        return dict(fila) if reserva.rowcount else None


def liberar_envio_pendiente(wamid: str):
    """Si Meta rechaza el mensaje, permite reintentar en la siguiente confirmación."""
    with get_connection() as conn:
        conn.execute("UPDATE envios_pendientes SET reservado_hasta = NULL WHERE wamid = ?", (wamid,))


def actualizar_clasificacion_chat(
    chat_id: str, servicio: str = None, estado: str = None, paso: int = None
):
    with get_connection() as conn:
        cursor = conn.cursor()
        updates = []
        params = []

        if servicio:
            updates.append("servicio = ?")
            params.append(servicio)
        if estado:
            updates.append("estado = ?")
            params.append(estado)
        if paso:
            updates.append("paso_happy_path = ?")
            params.append(paso)

        if updates:
            params.append(chat_id)
            query = f"UPDATE chats SET {', '.join(updates)}, updated_at = ? WHERE chat_id = ?"
            params.insert(len(params) - 1, ahora())
            cursor.execute(query, params)
            conn.commit()


def alternar_tipo_cliente(chat_id: str):
    """Cambia entre Nuevo prospecto y Cliente recurrente."""
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT tipo_contacto FROM chats WHERE chat_id = ?", (chat_id,)
        )
        row = cursor.fetchone()
        if row:
            actual = row["tipo_contacto"]
            nuevo = (
                "Cliente recurrente"
                if "prospecto" in (actual or "").lower()
                else "Nuevo prospecto"
            )
            cursor.execute(
                "UPDATE chats SET tipo_contacto = ? WHERE chat_id = ?",
                (nuevo, chat_id),
            )
            conn.commit()


def actualizar_estado_chat(
    chat_id: str,
    nuevo_estado: str,
    nuevo_asesor: str = None,
    bot_activo: int = None,
):
    with get_connection() as conn:
        cursor = conn.cursor()
        query = "UPDATE chats SET estado = ?"
        params = [nuevo_estado]

        if nuevo_asesor:
            query += ", asesor_asignado = ?"
            params.append(nuevo_asesor)
        if bot_activo is not None:
            query += ", bot_activo = ?"
            params.append(bot_activo)

        query += " WHERE chat_id = ?"
        params.append(chat_id)
        cursor.execute(query, params)
        conn.commit()


def obtener_todos_los_chats(*, con_borrador: bool = False) -> List[Dict]:
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        if con_borrador:
            cursor.execute(
                "SELECT c.*, b.datos AS datos_pedido FROM chats c "
                "LEFT JOIN borrador_pedido b ON b.chat_id = c.chat_id ORDER BY c.updated_at DESC"
            )
        else:
            cursor.execute("SELECT * FROM chats ORDER BY updated_at DESC")
        return [dict(row) for row in cursor.fetchall()]


def obtener_mensajes_chat(chat_id: str) -> List[Dict]:
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT * FROM messages WHERE chat_id = ? ORDER BY timestamp ASC",
            (chat_id,),
        )
        return [dict(row) for row in cursor.fetchall()]

def obtener_mensajes_recientes(
    chat_id: str, desde: datetime, limite: int = 40
) -> List[Dict]:
    """Últimos mensajes del chat desde una fecha, en orden cronológico."""
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            """
            SELECT emisor, texto, timestamp FROM (
                SELECT emisor, texto, timestamp, id FROM messages
                WHERE chat_id = ? AND timestamp >= ?
                ORDER BY timestamp DESC, id DESC
                LIMIT ?
            ) ORDER BY timestamp ASC, id ASC
            """,
            (chat_id, desde, limite),
        )
        return [dict(row) for row in cursor.fetchall()]


def esta_bot_activo(chat_id: str) -> bool:
    """Verifica si el bot tiene autorización para responder automáticamente."""
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT bot_activo FROM chats WHERE chat_id = ?", (chat_id,))
        row = cursor.fetchone()
        if row is None:
            return True  # Si es un chat nuevo, el bot inicia activo
        return bool(row["bot_activo"])

def obtener_chat(chat_id: str) -> Optional[Dict]:
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM chats WHERE chat_id = ?", (chat_id,))
        row = cursor.fetchone()
        return dict(row) if row else None


def guardar_borrador(chat_id: str, datos: Dict, *, reiniciar: bool = False):
    """Guarda (reemplaza) el borrador del pedido del chat."""
    with get_connection() as conn:
        conn.execute(
            "INSERT INTO borrador_pedido (chat_id, datos, actualizado_at) VALUES (?, ?, ?) "
            "ON CONFLICT(chat_id) DO UPDATE SET datos = excluded.datos, actualizado_at = excluded.actualizado_at",
            (chat_id, json.dumps(datos, ensure_ascii=False), ahora().strftime("%Y-%m-%d %H:%M:%S")),
        )
        if reiniciar:
            # El historial permanece archivado. El pedido nuevo ya no tiene proforma ni recordatorio.
            conn.execute(
                "UPDATE chats SET producto = NULL, cotizacion_total = NULL, paso_happy_path = 1, "
                "recordatorio_enviado = 0 WHERE chat_id = ?", (chat_id,)
            )
        conn.commit()


def obtener_borrador(chat_id: str) -> Optional[Dict]:
    init_db()
    with get_connection() as conn:
        fila = conn.execute("SELECT datos FROM borrador_pedido WHERE chat_id = ?", (chat_id,)).fetchone()
    return json.loads(fila["datos"]) if fila and fila["datos"] else None


def guardar_nombre_cliente(chat_id: str, nombre: str):
    """Guarda el nombre que dio el cliente y deja de esperarlo."""
    with get_connection() as conn:
        conn.execute(
            "UPDATE chats SET nombre_cliente = ?, esperando_nombre = 0 WHERE chat_id = ?",
            (nombre, chat_id),
        )
        conn.commit()


def marcar_esperando_nombre(chat_id: str, esperando: bool):
    with get_connection() as conn:
        conn.execute(
            "UPDATE chats SET esperando_nombre = ? WHERE chat_id = ?",
            (1 if esperando else 0, chat_id),
        )
        conn.commit()


def guardar_telefono(chat_id: str, telefono: str):
    with get_connection() as conn:
        conn.execute(
            "UPDATE chats SET telefono = ? WHERE chat_id = ?", (telefono, chat_id)
        )
        conn.commit()


def guardar_derivacion(chat_id: str, motivo: Optional[str], resumen: str, nueva: bool = True):
    """Guarda el resumen del caso. Si es una derivación nueva, registra motivo y hora."""
    with get_connection() as conn:
        if nueva:
            conn.execute(
                "UPDATE chats SET motivo_derivacion = ?, derivado_at = ?, resumen_caso = ? WHERE chat_id = ?",
                (motivo, ahora(), resumen, chat_id),
            )
        else:
            conn.execute("UPDATE chats SET resumen_caso = ? WHERE chat_id = ?", (resumen, chat_id))
        conn.commit()


def marcar_atencion_util(chat_id: str, actor: str, tipo: str, campo: str = "primera_util") -> bool:
    """Registra la primera atención útil del lead (actor: 'bot' o 'asesor').

    campo: 'primera_util' (definición del E3, incluye pedir un dato indispensable)
    o 'primera_resolutiva' (versión estricta). Solo cuenta la primera; las
    siguientes no cambian nada. Devuelve True si esta fue la primera.
    """
    if campo not in ("primera_util", "primera_resolutiva"):
        raise ValueError(f"Campo inválido: {campo}")
    with get_connection() as conn:
        cur = conn.execute(
            f"""UPDATE chats SET {campo}_at = ?, {campo}_actor = ?, {campo}_tipo = ?
               WHERE chat_id = ? AND {campo}_at IS NULL""",
            (ahora(), actor, tipo, chat_id),
        )
        conn.commit()
        return cur.rowcount > 0


def obtener_metricas_chat(chat_id: str) -> List[Dict]:
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM metricas_turno WHERE chat_id = ? ORDER BY id", (chat_id,))
        return [dict(row) for row in cursor.fetchall()]


def registrar_metrica_turno(metrica: Dict):
    """Guarda las métricas de un turno del bot (ver metricas.py)."""
    init_db()
    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO metricas_turno (
                chat_id, timestamp, tipo_respuesta, llamadas_llm, tokens_entrada,
                tokens_salida, costo_usd, latencia_llm_ms, latencia_procesamiento_ms,
                latencia_total_ms, herramientas, espera_limite_ms
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                metrica["chat_id"],
                ahora(),
                metrica["tipo_respuesta"],
                metrica["llamadas_llm"],
                metrica["tokens_entrada"],
                metrica["tokens_salida"],
                metrica["costo_usd"],
                metrica["latencia_llm_ms"],
                metrica["latencia_procesamiento_ms"],
                metrica["latencia_total_ms"],
                metrica["herramientas"],
                metrica.get("espera_limite_ms", 0.0),
            ),
        )
        conn.commit()


def obtener_metricas(desde: Optional[datetime] = None) -> List[Dict]:
    init_db()
    with get_connection() as conn:
        cursor = conn.cursor()
        if desde:
            cursor.execute(
                "SELECT * FROM metricas_turno WHERE timestamp >= ? ORDER BY id", (desde,)
            )
        else:
            cursor.execute("SELECT * FROM metricas_turno ORDER BY id")
        return [dict(row) for row in cursor.fetchall()]


def registrar_revision(
    chat_id: str,
    tipo: str,
    asesor: str,
    categoria: Optional[str] = None,
    nota: Optional[str] = None,
    mensaje_id: Optional[int] = None,
    cotizacion_total: Optional[float] = None,
) -> int:
    """Guarda una revisión del asesor y devuelve su id."""
    init_db()
    with get_connection() as conn:
        cursor = conn.execute(
            """INSERT INTO revisiones_asesor
               (chat_id, tipo, categoria, nota, mensaje_id, asesor, cotizacion_total, timestamp)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (chat_id, tipo, categoria, nota, mensaje_id, asesor, cotizacion_total, ahora()),
        )
        conn.commit()
        return cursor.lastrowid


def obtener_revisiones(chat_id: Optional[str] = None, desde: Optional[datetime] = None) -> List[Dict]:
    init_db()
    condiciones, params = [], []
    if chat_id:
        condiciones.append("chat_id = ?")
        params.append(chat_id)
    if desde:
        condiciones.append("timestamp >= ?")
        params.append(desde)
    where = f"WHERE {' AND '.join(condiciones)}" if condiciones else ""
    with get_connection() as conn:
        cursor = conn.execute(f"SELECT * FROM revisiones_asesor {where} ORDER BY id", params)
        return [dict(row) for row in cursor.fetchall()]


def es_mensaje_duplicado(id_mensaje: str) -> bool:
    """Verifica si este mensaje exacto de WhatsApp ya fue procesado antes (HP01 / T28)."""
    if not id_mensaje:
        return False
    with get_connection() as conn:
        cursor = conn.cursor()
        cursor.execute(
            "SELECT 1 FROM messages WHERE id_mensaje = ?", (id_mensaje,)
        )
        return cursor.fetchone() is not None


def registrar_mensaje_entrante(
    chat_id: str, nombre: str, texto: str, id_mensaje: str = None
):
    init_db()

    # Si ya lo registramos, lo ignoramos para evitar duplicados en la pantalla
    if id_mensaje and es_mensaje_duplicado(id_mensaje):
        return False

    with get_connection() as conn:
        cursor = conn.cursor()
        now = ahora()

        cursor.execute(
            """
            INSERT INTO chats (chat_id, nombre, updated_at, ultimo_mensaje_cliente_at, primer_mensaje_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(chat_id) DO UPDATE SET 
                nombre = excluded.nombre,
                updated_at = excluded.updated_at,
                ultimo_mensaje_cliente_at = excluded.ultimo_mensaje_cliente_at,
                primer_mensaje_at = COALESCE(chats.primer_mensaje_at, excluded.primer_mensaje_at)
        """,
            (chat_id, nombre, now, now, now),
        )

        cursor.execute(
            """
            INSERT INTO messages (id_mensaje, chat_id, emisor, texto, timestamp)
            VALUES (?, ?, 'cliente', ?, ?)
        """,
            (id_mensaje, chat_id, texto, now),
        )
        cursor.execute("DELETE FROM envios_pendientes WHERE chat_id = ?", (chat_id,))

        conn.commit()
    return True