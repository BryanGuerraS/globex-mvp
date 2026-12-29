"""Generador oficial de Proformas y Cotizaciones en PDF para Globex Courier."""

from datetime import datetime

from database import ahora
from pricing_engine import GlobexPricingEngine
import hashlib
import os
import re
from typing import Dict, Optional
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

# Carpeta donde se guardarán los PDFs generados
PDF_DIR = "cotizaciones_pdf"
os.makedirs(PDF_DIR, exist_ok=True)


def id_archivo_chat(chat_id: str) -> str:
    """Identificador opaco del chat para nombres de archivo (no expone el teléfono)."""
    numero_limpio = chat_id.replace("@c.us", "").strip()
    return hashlib.sha256(numero_limpio.encode()).hexdigest()[:16]


def _patron_pdf_chat(chat_id: str) -> "re.Pattern[str]":
    return re.compile(
        rf"Proforma_Globex_{id_archivo_chat(chat_id)}_\d{{8}}_\d{{6}}(?:_\d{{6}})?\.pdf"
    )


def resolver_pdf(chat_id: str, nombre: Optional[str]) -> Optional[str]:
    """Acepta exclusivamente el nombre de una proforma del chat solicitado."""
    if not nombre or not _patron_pdf_chat(chat_id).fullmatch(nombre):
        return None
    ruta = os.path.join(PDF_DIR, nombre)
    return ruta if os.path.isfile(ruta) else None


def buscar_ultimo_pdf(chat_id: str) -> Optional[str]:
    """Devuelve la ruta de la proforma más reciente del chat, o None."""
    if not os.path.isdir(PDF_DIR):
        return None
    patron = _patron_pdf_chat(chat_id)
    pdfs = sorted(f for f in os.listdir(PDF_DIR) if patron.fullmatch(f))
    return os.path.join(PDF_DIR, pdfs[-1]) if pdfs else None


def generar_pdf_cotizacion(chat_id: str, nombre_cliente: str, calculo: Dict[str, float]) -> str:
    """Genera un archivo PDF corporativo con el desglose oficial de Globex y devuelve la ruta."""
    numero_limpio = chat_id.replace("@c.us", "")
    fecha_hoy = ahora().strftime("%Y%m%d_%H%M%S_%f")
    nombre_archivo = f"Proforma_Globex_{id_archivo_chat(chat_id)}_{fecha_hoy}.pdf"
    ruta_completa = os.path.join(PDF_DIR, nombre_archivo)

    doc = SimpleDocTemplate(
        ruta_completa,
        pagesize=letter,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36
    )

    styles = getSampleStyleSheet()
    elementos = []

    # 1. Cabecera Corporativa
    titulo_style = ParagraphStyle(
        'TituloGlobex',
        parent=styles['Heading1'],
        fontName='Helvetica-Bold',
        fontSize=18,
        textColor=colors.HexColor("#1A2B4C"),
        spaceAfter=4
    )
    subtitulo_style = ParagraphStyle(
        'SubtituloGlobex',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=10,
        textColor=colors.HexColor("#555555")
    )

    elementos.append(Paragraph("📦 GLOBEX COURIER PERÚ", titulo_style))
    elementos.append(Paragraph("Importaciones y Envíos de USA a Perú | Miami - Lima", subtitulo_style))
    elementos.append(Spacer(1, 15))

    # 2. Datos del Documento y Cliente
    codigo_proforma = f"GX-{ahora().strftime('%y%m')}-{numero_limpio[-4:]}"
    fecha_emision = ahora().strftime("%d/%m/%Y %H:%M")

    datos_cliente = [
        [
            Paragraph(f"<b>N° Proforma:</b> {codigo_proforma}", styles['Normal']),
            Paragraph(f"<b>Fecha:</b> {fecha_emision}", styles['Normal'])
        ],
        [
            Paragraph(f"<b>Cliente:</b> {nombre_cliente}", styles['Normal']),
            Paragraph(f"<b>ID cliente:</b> {numero_limpio}", styles['Normal'])
        ],
        [
            Paragraph("<b>Ruta:</b> Miami (Doral) ➔ Lima, Perú", styles['Normal']),
            Paragraph("<b>Modalidad:</b> Courier Aéreo Estándar", styles['Normal'])
        ]
    ]

    t_cliente = Table(datos_cliente, colWidths=[270, 270])
    t_cliente.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, -1), colors.HexColor("#F4F6F9")),
        ('BOX', (0, 0), (-1, -1), 1, colors.HexColor("#D1D5DB")),
        ('INNERGRID', (0, 0), (-1, -1), 0.5, colors.HexColor("#E5E7EB")),
        ('TOPPADDING', (0, 0), (-1, -1), 6),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 6),
    ]))
    elementos.append(t_cliente)
    elementos.append(Spacer(1, 20))

    # 3. Tabla de Desglose Financiero y Aduanero
    val_prod = calculo.get("valor_producto", 0.0)
    peso = calculo.get("peso_kg", 0.0)
    # Montos tomados del motor (no se recalculan aquí)
    peso_facturable = calculo.get("peso_facturable_kg", peso)
    flete = calculo.get("costo_flete", round(peso_facturable * 9.0, 2))
    tramite = round(calculo.get("costo_envio", flete + 9.0) - flete, 2)
    tributos = calculo.get("tributos_aprox", 0.0)
    total = calculo.get("costo_total", 0.0)
    tax = calculo.get("tax_tienda", 0.0)

    # Solo concepto e importe (pedido de Globex, 18/12): sin explicaciones, fórmulas ni ejemplos junto a
    # cada concepto. Los productos se identifican por nombre, tienda, cantidad y peso.
    def _producto(nombre, tienda, cantidad, peso_kg):
        partes = [nombre + (f" ({tienda})" if tienda else "")]
        if cantidad and cantidad > 1:
            partes.append(f"{cantidad} unid.")
        if peso_kg is not None:
            partes.append(f"{peso_kg:g} kg")
        return " · ".join(partes)

    tabla_cotizacion = [["CONCEPTO", "IMPORTE (USD)"]]
    cantidad = int(calculo.get("cantidad", 1))
    productos = calculo.get("productos") or []
    if productos:
        tabla_cotizacion += [
            [_producto(p["producto"], p.get("tienda"), p.get("cantidad"), p.get("peso_kg") if len(productos) > 1 else peso),
             f"USD {p['valor']:,.2f}"]
            for p in productos
        ]
    else:
        tabla_cotizacion.append([_producto("Producto", None, cantidad, peso), f"USD {val_prod:,.2f}"])
    tabla_cotizacion += [
        ["TAX de la tienda", f"USD {tax:,.2f}"],
        ["Flete", f"USD {flete:,.2f}"],
        ["Trámite aduanero", f"USD {tramite:,.2f}"],
        ["Tributos de importación", f"USD {tributos if calculo.get('aplica_impuesto', False) else 0:,.2f}"],
        ["TOTAL", f"USD {total:,.2f}"],
    ]

    t_calculo = Table(tabla_cotizacion, colWidths=[400, 140])
    t_calculo.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor("#1A2B4C")),
        ('TEXTCOLOR', (0, 0), (-1, 0), colors.whitesmoke),
        ('FONTNAME', (0, 0), (-1, 0), 'Helvetica-Bold'),
        ('ALIGN', (1, 0), (1, -1), 'RIGHT'),
        ('GRID', (0, 0), (-1, -2), 0.5, colors.HexColor("#D1D5DB")),
        ('LINEBELOW', (0, -1), (-1, -1), 2, colors.HexColor("#1A2B4C")),
        ('FONTNAME', (0, -1), (-1, -1), 'Helvetica-Bold'),
        ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor("#EBF3FB")),
        ('TOPPADDING', (0, 0), (-1, -1), 8),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 8),
    ]))
    elementos.append(t_calculo)
    elementos.append(Spacer(1, 25))

    # 4. Términos Legales y Condiciones (Disclaimer del Manual)
    disclaimer_style = ParagraphStyle(
        'DisclaimerGlobex',
        parent=styles['Normal'],
        fontName='Helvetica',
        fontSize=8,
        textColor=colors.HexColor("#6B7280"),
        leading=11
    )
    disclaimer_text = (
        "<b>TÉRMINOS Y CONDICIONES DEL SERVICIO:</b><br/>"
        "1. Esta proforma es un cálculo preliminar referencial y no constituye una liquidación definitiva ni factura comercial.<br/>"
        "2. El peso facturable final será ratificado con el pesaje oficial en balanza a la llegada al almacén de Miami.<br/>"
        "3. Mercancías con baterías, cosméticos o restricciones sanitarias están sujetas a validación previa por el asesor asignado.<br/>"
        "4. Vigencia de esta cotización referencial: 24 horas a partir de su emisión."
    )
    elementos.append(Paragraph(disclaimer_text, disclaimer_style))

    doc.build(elementos)
    return ruta_completa