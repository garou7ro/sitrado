"""Reportes gerenciales con filtros y exportación a PDF y Excel."""
import io

from flask import Blueprint, abort, current_app, render_template, request, send_file
from flask_login import current_user

from sitrado.extensions import db
from sitrado.models import ESTADOS_EXPEDIENTE, Oficina, TipoProcedimiento
from sitrado.security import rol_requerido
from sitrado.services.auditoria import registrar_bitacora
from sitrado.services.excel import generar_reporte_excel
from sitrado.services.pdf import generar_reporte_pdf
from sitrado.services.reportes import (
    REPORTES,
    construir_reporte,
    consultar_expedientes,
    filtros_como_texto,
    filtros_para_url,
    leer_filtros,
)

bp = Blueprint("reportes", __name__, url_prefix="/reportes")
ROLES_REPORTES = ("administrador", "mesa_partes", "jefe_oficina")

# Columna que se grafica en la hoja Excel de cada reporte.
COLUMNA_GRAFICO = {
    "pendientes_vencidos": 2,
    "tiempo_atencion": 5,
    "por_procedimiento": 8,
    "productividad": 5,
}


@bp.route("/")
@rol_requerido(*ROLES_REPORTES)
def indice():
    clave = request.args.get("reporte", "pendientes_vencidos")
    if clave not in REPORTES:
        abort(404)
    filtros = leer_filtros(request.args, current_user)
    expedientes = consultar_expedientes(filtros, current_user)
    filas = construir_reporte(clave, expedientes)
    return render_template(
        "reportes/indice.html",
        reportes=REPORTES,
        reporte=REPORTES[clave],
        filas=filas,
        filtros=filtros,
        filtros_url=filtros_para_url(filtros),
        descripcion_filtros=filtros_como_texto(filtros),
        total_expedientes=len(expedientes),
        oficinas=Oficina.query.filter_by(activo=True).order_by(Oficina.nombre).all(),
        procedimientos=TipoProcedimiento.query.filter_by(activo=True).order_by(TipoProcedimiento.codigo).all(),
        estados=ESTADOS_EXPEDIENTE,
        columna_grafico=COLUMNA_GRAFICO.get(clave),
    )


@bp.route("/exportar/<clave>/<formato>")
@rol_requerido(*ROLES_REPORTES)
def exportar(clave, formato):
    if clave not in REPORTES or formato not in ("pdf", "excel"):
        abort(404)
    reporte = REPORTES[clave]
    filtros = leer_filtros(request.args, current_user)
    filas = construir_reporte(clave, consultar_expedientes(filtros, current_user))
    descripcion = filtros_como_texto(filtros)
    entidad, region = current_app.config["SITRADO_ENTIDAD"], current_app.config["SITRADO_REGION"]
    registrar_bitacora("EXPORTAR_REPORTE", "Reporte", None, f"{reporte.titulo} ({formato.upper()}) · {descripcion}")
    db.session.commit()
    if formato == "pdf":
        contenido = generar_reporte_pdf(reporte.titulo, descripcion, reporte.columnas, filas, entidad, region,
                                        numericas=reporte.numericas)
        return send_file(io.BytesIO(contenido), mimetype="application/pdf", as_attachment=True,
                         download_name=f"SITRADO_{clave}.pdf")
    contenido = generar_reporte_excel(reporte.titulo, descripcion, reporte.columnas, filas, entidad,
                                      numericas=reporte.numericas, columna_grafico=COLUMNA_GRAFICO.get(clave))
    return send_file(io.BytesIO(contenido), as_attachment=True, download_name=f"SITRADO_{clave}.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
