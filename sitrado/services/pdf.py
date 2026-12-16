"""Documentos PDF institucionales (sin logotipos): cargo de recepción con código QR
de verificación, hoja de ruta del expediente y reportes gerenciales."""
import io
from datetime import datetime
from xml.sax.saxutils import escape

import qrcode
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_RIGHT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.platypus import (
    HRFlowable,
    Image,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

AZUL = colors.HexColor("#123A6B")
AZUL_CLARO = colors.HexColor("#EAF1FB")
GRIS = colors.HexColor("#475569")
BORDE = colors.HexColor("#CBD5E1")
FILA_ALTERNA = colors.HexColor("#F8FAFC")

ESTILOS = {
    "entidad": ParagraphStyle("entidad", fontName="Helvetica-Bold", fontSize=12.5, textColor=AZUL, alignment=TA_CENTER, leading=15),
    "sistema": ParagraphStyle("sistema", fontName="Helvetica", fontSize=8.5, textColor=GRIS, alignment=TA_CENTER, leading=11),
    "banner": ParagraphStyle("banner", fontName="Helvetica-Bold", fontSize=13, textColor=colors.white, alignment=TA_CENTER, leading=16),
    "etiqueta": ParagraphStyle("etiqueta", fontName="Helvetica-Bold", fontSize=8.2, textColor=AZUL, leading=10.5),
    "valor": ParagraphStyle("valor", fontName="Helvetica", fontSize=8.8, leading=11.5),
    "nota": ParagraphStyle("nota", fontName="Helvetica-Oblique", fontSize=7.8, textColor=GRIS, leading=10.5),
    "titulo": ParagraphStyle("titulo", fontName="Helvetica-Bold", fontSize=13, textColor=AZUL, leading=16, spaceAfter=2),
    "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=8.5, textColor=GRIS, leading=11),
    "cabecera": ParagraphStyle("cabecera", fontName="Helvetica-Bold", fontSize=8, textColor=colors.white, leading=10),
    "celda": ParagraphStyle("celda", fontName="Helvetica", fontSize=7.8, leading=9.8),
    "celda_num": ParagraphStyle("celda_num", fontName="Helvetica", fontSize=7.8, leading=9.8, alignment=TA_RIGHT),
}


def _p(texto, estilo="valor"):
    return Paragraph(escape(str(texto if texto not in (None, "") else "-")), ESTILOS[estilo])


def _qr(contenido: str, lado_cm: float = 3.2) -> Image:
    img = qrcode.make(contenido, box_size=6, border=1)
    buffer = io.BytesIO()
    img.save(buffer, format="PNG")
    buffer.seek(0)
    return Image(buffer, width=lado_cm * cm, height=lado_cm * cm)


def _pie_pagina(texto: str):
    def dibujar(canvas, doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 7)
        canvas.setFillColor(GRIS)
        ancho = doc.pagesize[0]
        canvas.drawString(doc.leftMargin, 0.9 * cm, texto)
        canvas.drawRightString(ancho - doc.rightMargin, 0.9 * cm, f"Página {doc.page}")
        canvas.restoreState()

    return dibujar


def _tabla(filas, anchos, estilos_extra=()):
    tabla = Table(filas, colWidths=anchos, repeatRows=1)
    tabla.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.45, BORDE),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        *estilos_extra,
    ]))
    return tabla


def _encabezado(entidad: str, region: str) -> list:
    return [
        Paragraph(escape(entidad.upper()), ESTILOS["entidad"]),
        Paragraph(escape(f"{region} · Sistema de Trámite Documentario y Mesa de Partes Virtual (SITRADO)"), ESTILOS["sistema"]),
        Spacer(1, 4),
        HRFlowable(width="100%", thickness=1.4, color=AZUL, spaceAfter=8),
    ]


def _banner(texto: str, ancho: float) -> Table:
    banner = Table([[Paragraph(escape(texto), ESTILOS["banner"])]], colWidths=[ancho])
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), AZUL),
        ("TOPPADDING", (0, 0), (-1, -1), 8),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 8),
    ]))
    return banner


def generar_cargo_pdf(exp, url_verificacion: str, entidad: str, region: str) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=2 * cm, rightMargin=2 * cm,
                            topMargin=1.6 * cm, bottomMargin=1.8 * cm,
                            title=f"Cargo de recepción {exp.codigo}", author="SITRADO")
    ancho = A4[0] - 4 * cm
    tupa = exp.tipo_procedimiento
    datos = [
        [_p("N.° de expediente", "etiqueta"), _p(exp.codigo), _p("Modalidad", "etiqueta"), _p(exp.modalidad.capitalize())],
        [_p("Fecha y hora de recepción", "etiqueta"), _p(exp.fecha_registro.strftime("%d/%m/%Y %H:%M:%S")),
         _p("Fecha límite de atención", "etiqueta"), _p(exp.fecha_limite.strftime("%d/%m/%Y"))],
        [_p("Solicitante", "etiqueta"), _p(exp.solicitante_nombre), _p("DNI", "etiqueta"), _p(exp.solicitante_dni)],
        [_p("Correo / celular", "etiqueta"), _p(f"{exp.solicitante_email or '-'} / {exp.solicitante_telefono or '-'}"),
         _p("Folios", "etiqueta"), _p(exp.folios)],
        [_p("Procedimiento TUPA", "etiqueta"), _p(f"{tupa.codigo} — {tupa.nombre}"),
         _p("Plazo / calificación", "etiqueta"), _p(f"{tupa.plazo_dias_habiles} días hábiles · {tupa.calificacion_label}")],
        [_p("Oficina de destino", "etiqueta"), _p(exp.oficina_actual.nombre), _p("Derecho de trámite", "etiqueta"),
         _p(f"S/ {float(tupa.costo_soles):,.2f}")],
    ]
    tabla_datos = _tabla(datos, [3.7 * cm, 5.6 * cm, 3.4 * cm, 4.3 * cm], [
        ("BACKGROUND", (0, 0), (0, -1), AZUL_CLARO), ("BACKGROUND", (2, 0), (2, -1), AZUL_CLARO)])
    detalle = _tabla(
        [[_p("Asunto", "etiqueta")], [_p(exp.asunto)], [_p("Descripción", "etiqueta")], [_p(exp.descripcion)]],
        [ancho], [("BACKGROUND", (0, 0), (-1, 0), AZUL_CLARO), ("BACKGROUND", (0, 2), (-1, 2), AZUL_CLARO)])
    filas_adj = [[_p(h, "etiqueta") for h in ("N.°", "Documento", "Tipo", "Tamaño", "Huella SHA-256 (inicio)")]]
    for idx, doc_adj in enumerate(exp.documentos, 1):
        filas_adj.append([_p(idx), _p(doc_adj.nombre_original), _p(doc_adj.tipo_label),
                          _p(f"{doc_adj.tamano_bytes / 1024:.1f} KB"), _p((doc_adj.sha256 or "-")[:16])])
    if len(filas_adj) == 1:
        filas_adj.append([_p("-"), _p("Sin documentos digitales (ingreso físico)."), _p("-"), _p("-"), _p("-")])
    adjuntos = _tabla(filas_adj, [1.1 * cm, 7.4 * cm, 2.6 * cm, 2.3 * cm, 3.6 * cm],
                      [("BACKGROUND", (0, 0), (-1, 0), AZUL_CLARO)])
    nota = Paragraph(
        escape(
            "Conserve este cargo como constancia de presentación. Puede consultar el estado de su trámite en "
            f"la opción «Consulta ciudadana» con el código {exp.codigo} o su DNI. Escanee el código QR para "
            "verificar la autenticidad de este documento. Generado el "
            f"{datetime.now().strftime('%d/%m/%Y a las %H:%M')}."
        ),
        ESTILOS["nota"],
    )
    verificacion = Table([[nota, _qr(url_verificacion)]], colWidths=[ancho - 3.8 * cm, 3.8 * cm])
    verificacion.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("ALIGN", (1, 0), (1, 0), "RIGHT")]))
    historia = _encabezado(entidad, region) + [
        _banner(f"CARGO DE RECEPCIÓN · {exp.codigo}", ancho), Spacer(1, 12), tabla_datos, Spacer(1, 10),
        detalle, Spacer(1, 10), adjuntos, Spacer(1, 16), verificacion,
    ]
    doc.build(historia, onFirstPage=_pie_pagina(f"SITRADO · Cargo {exp.codigo}"),
              onLaterPages=_pie_pagina(f"SITRADO · Cargo {exp.codigo}"))
    return buffer.getvalue()


def generar_hoja_ruta_pdf(exp, entidad: str, region: str) -> bytes:
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm,
                            topMargin=1.6 * cm, bottomMargin=1.8 * cm,
                            title=f"Hoja de ruta {exp.codigo}", author="SITRADO")
    ancho = A4[0] - 3.6 * cm
    resumen = _tabla([
        [_p("Expediente", "etiqueta"), _p(exp.codigo), _p("Estado", "etiqueta"), _p(exp.estado_label)],
        [_p("Procedimiento", "etiqueta"), _p(f"{exp.tipo_procedimiento.codigo} — {exp.tipo_procedimiento.nombre}"),
         _p("Fecha límite", "etiqueta"), _p(exp.fecha_limite.strftime("%d/%m/%Y"))],
        [_p("Solicitante", "etiqueta"), _p(f"{exp.solicitante_nombre} (DNI {exp.solicitante_dni})"),
         _p("Ubicación", "etiqueta"), _p(exp.oficina_actual.sigla)],
    ], [3 * cm, 7.6 * cm, 2.6 * cm, ancho - 13.2 * cm],
        [("BACKGROUND", (0, 0), (0, -1), AZUL_CLARO), ("BACKGROUND", (2, 0), (2, -1), AZUL_CLARO)])
    filas = [[Paragraph(h, ESTILOS["cabecera"]) for h in ("N.°", "Fecha", "Acción", "Origen / destino", "Responsable", "Proveído")]]
    for idx, mov in enumerate(exp.movimientos, 1):
        ruta = f"{mov.oficina_origen.sigla if mov.oficina_origen else '-'} a {mov.oficina_destino.sigla if mov.oficina_destino else '-'}"
        filas.append([_p(idx, "celda"), _p(mov.fecha_movimiento.strftime("%d/%m/%Y %H:%M"), "celda"),
                      _p(mov.accion_label, "celda"), _p(ruta, "celda"),
                      _p(mov.usuario.nombre_completo if mov.usuario else "-", "celda"), _p(mov.proveido, "celda")])
    tabla = _tabla(filas, [0.9 * cm, 2.4 * cm, 2.2 * cm, 2.4 * cm, 3.4 * cm, ancho - 11.3 * cm], [
        ("BACKGROUND", (0, 0), (-1, 0), AZUL), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FILA_ALTERNA])])
    historia = _encabezado(entidad, region) + [
        _banner(f"HOJA DE RUTA · {exp.codigo}", ancho), Spacer(1, 10), resumen, Spacer(1, 12), tabla,
    ]
    doc.build(historia, onFirstPage=_pie_pagina(f"SITRADO · Hoja de ruta {exp.codigo}"),
              onLaterPages=_pie_pagina(f"SITRADO · Hoja de ruta {exp.codigo}"))
    return buffer.getvalue()


def generar_reporte_pdf(titulo, descripcion_filtros, columnas, filas, entidad, region, numericas=()) -> bytes:
    buffer = io.BytesIO()
    pagina = landscape(A4)
    doc = SimpleDocTemplate(buffer, pagesize=pagina, leftMargin=1.4 * cm, rightMargin=1.4 * cm,
                            topMargin=1.3 * cm, bottomMargin=1.6 * cm, title=titulo, author="SITRADO")
    ancho = pagina[0] - 2.8 * cm
    anchas = ("Oficina", "Procedimiento", "Asunto", "Servidor", "Solicitante")
    pesos = [1.0 if i in numericas else (3.2 if c in anchas else 1.7) for i, c in enumerate(columnas)]
    anchos = [ancho * p / sum(pesos) for p in pesos]
    datos = [[Paragraph(escape(c), ESTILOS["cabecera"]) for c in columnas]]
    for fila in filas:
        datos.append([_p(v, "celda_num" if i in numericas else "celda") for i, v in enumerate(fila)])
    if len(datos) == 1:
        datos.append([_p("No se encontraron registros para los filtros seleccionados.", "celda")] + [""] * (len(columnas) - 1))
    tabla = _tabla(datos, anchos, [
        ("BACKGROUND", (0, 0), (-1, 0), AZUL), ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, FILA_ALTERNA])])
    historia = _encabezado(entidad, region) + [
        Paragraph(escape(titulo), ESTILOS["titulo"]),
        Paragraph(escape(f"{descripcion_filtros} · Registros: {len(filas)} · Emitido: {datetime.now().strftime('%d/%m/%Y %H:%M')}"), ESTILOS["sub"]),
        Spacer(1, 8), tabla,
    ]
    pie = _pie_pagina(f"SITRADO · {titulo}")
    doc.build(historia, onFirstPage=pie, onLaterPages=pie)
    return buffer.getvalue()
