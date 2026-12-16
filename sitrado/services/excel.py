"""Exportación de reportes a Excel (.xlsx) con formato, filtros y gráfico nativo."""
import io
from datetime import datetime

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

AZUL = "123A6B"
ZEBRA = "F1F5F9"
FILA_CABECERA = 5


def _seguro(valor):
    """Evita la inyección de fórmulas (CSV/Excel injection) en textos ingresados por usuarios."""
    if isinstance(valor, str) and valor[:1] in ("=", "+", "-", "@"):
        return "'" + valor
    return valor


def _ajustar_columnas(ws, columnas, filas):
    for idx, nombre in enumerate(columnas, 1):
        largo = max([len(str(nombre))] + [len(str(f[idx - 1])) for f in filas] or [10])
        ws.column_dimensions[get_column_letter(idx)].width = min(max(largo + 3, 11), 55)


def _agregar_grafico(ws, columnas, filas, columna_valor: int, titulo: str):
    if not filas:
        return
    grafico = BarChart()
    grafico.type = "bar"
    grafico.style = 10
    grafico.title = titulo
    grafico.y_axis.title = columnas[columna_valor]
    grafico.height = max(7, 0.6 * len(filas) + 4)
    grafico.width = 18
    inicio, fin = FILA_CABECERA + 1, FILA_CABECERA + len(filas)
    datos = Reference(ws, min_col=columna_valor + 1, min_row=FILA_CABECERA, max_row=fin)
    categorias = Reference(ws, min_col=1, min_row=inicio, max_row=fin)
    grafico.add_data(datos, titles_from_data=True)
    grafico.set_categories(categorias)
    grafico.legend = None
    ws.add_chart(grafico, f"{get_column_letter(len(columnas) + 2)}{FILA_CABECERA}")


def generar_reporte_excel(titulo, descripcion_filtros, columnas, filas, entidad, numericas=(), columna_grafico=None) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Reporte"
    borde = Border(*(Side(border_style="thin", color="CBD5E1"),) * 4)
    ultima = get_column_letter(len(columnas))

    ws.merge_cells(f"A1:{ultima}1")
    ws["A1"] = f"{entidad} — SITRADO"
    ws["A1"].font = Font(size=10, bold=True, color="475569")
    ws.merge_cells(f"A2:{ultima}2")
    ws["A2"] = titulo
    ws["A2"].font = Font(size=14, bold=True, color=AZUL)
    ws.merge_cells(f"A3:{ultima}3")
    ws["A3"] = f"{descripcion_filtros} · Emitido: {datetime.now().strftime('%d/%m/%Y %H:%M')}"
    ws["A3"].font = Font(size=9, italic=True, color="475569")

    for idx, nombre in enumerate(columnas, 1):
        celda = ws.cell(row=FILA_CABECERA, column=idx, value=nombre)
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = PatternFill("solid", start_color=AZUL, end_color=AZUL)
        celda.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        celda.border = borde
    ws.row_dimensions[FILA_CABECERA].height = 30

    for r, fila in enumerate(filas, FILA_CABECERA + 1):
        for c, valor in enumerate(fila, 1):
            celda = ws.cell(row=r, column=c, value=_seguro(valor))
            celda.border = borde
            celda.alignment = Alignment(vertical="center", wrap_text=True,
                                        horizontal="right" if (c - 1) in numericas else "left")
            if (r - FILA_CABECERA) % 2 == 0:
                celda.fill = PatternFill("solid", start_color=ZEBRA, end_color=ZEBRA)

    if filas:
        ws.auto_filter.ref = f"A{FILA_CABECERA}:{ultima}{FILA_CABECERA + len(filas)}"
        total = ws.cell(row=FILA_CABECERA + len(filas) + 2, column=1, value=f"Total de registros: {len(filas)}")
        total.font = Font(bold=True, color=AZUL)
    ws.freeze_panes = f"A{FILA_CABECERA + 1}"
    _ajustar_columnas(ws, columnas, filas)
    if columna_grafico is not None:
        _agregar_grafico(ws, columnas, filas, columna_grafico, titulo)
    ws.sheet_view.showGridLines = False
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    salida = io.BytesIO()
    wb.save(salida)
    return salida.getvalue()
