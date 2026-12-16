"""Gestión de expedientes: bandeja, registro, detalle, acciones del flujo y documentos."""
import io
import os
from datetime import date, timedelta

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    send_file,
    send_from_directory,
    url_for,
)
from flask_login import current_user, login_required

from sitrado.config import DIAS_ALERTA_POR_VENCER, ITEMS_POR_PAGINA
from sitrado.extensions import db
from sitrado.models import (
    ESTADOS_ABIERTOS,
    ESTADOS_EXPEDIENTE,
    ESTADOS_RESUELTOS,
    DocumentoAdjunto,
    Expediente,
    Oficina,
    TipoProcedimiento,
    Usuario,
)
from sitrado.security import (
    filtrar_por_alcance,
    obtener_expediente_visible,
    puede_operar_expediente,
    puede_ver_expediente,
    rol_requerido,
)
from sitrado.services.auditoria import registrar_bitacora
from sitrado.services.pdf import generar_cargo_pdf, generar_hoja_ruta_pdf
from sitrado.services.workflow import (
    ErrorFlujo,
    acciones_disponibles,
    editar_expediente,
    ejecutar_accion,
    fecha_limite_subsanacion,
    registrar_expediente,
)

bp = Blueprint("expedientes", __name__, url_prefix="/expedientes")

BANDEJAS = (
    ("todos", "Todos", "bi-collection"),
    ("pendientes", "Pendientes", "bi-inbox"),
    ("asignados", "Asignados a mí", "bi-person-workspace"),
    ("observados", "Observados", "bi-exclamation-triangle"),
    ("cerrados", "Concluidos", "bi-check2-all"),
)


def _aplicar_plazo(query, plazo: str):
    hoy = date.today()
    abiertos = query.filter(Expediente.estado.in_(ESTADOS_ABIERTOS))
    if plazo == "vencido":
        return abiertos.filter(Expediente.fecha_limite < hoy)
    if plazo == "por_vencer":
        return abiertos.filter(Expediente.fecha_limite.between(hoy, hoy + timedelta(days=DIAS_ALERTA_POR_VENCER)))
    if plazo == "en_plazo":
        return abiertos.filter(Expediente.fecha_limite > hoy + timedelta(days=DIAS_ALERTA_POR_VENCER))
    return query


def _aplicar_bandeja(query, bandeja: str):
    if bandeja == "pendientes":
        return query.filter(Expediente.estado.in_(ESTADOS_ABIERTOS))
    if bandeja == "asignados":
        return query.filter(Expediente.servidor_asignado_id == current_user.id)
    if bandeja == "observados":
        return query.filter(Expediente.estado == "observado")
    if bandeja == "cerrados":
        return query.filter(Expediente.estado.in_(ESTADOS_RESUELTOS + ("anulado",)))
    return query


@bp.route("/")
@login_required
def lista():
    filtros = {
        "bandeja": request.args.get("bandeja", "todos"),
        "estado": request.args.get("estado", ""),
        "oficina_id": request.args.get("oficina_id", type=int),
        "tupa_id": request.args.get("tupa_id", type=int),
        "plazo": request.args.get("plazo", ""),
        "q": (request.args.get("q") or "").strip()[:80],
    }
    query = filtrar_por_alcance(Expediente.query.filter(Expediente.activo.is_(True)), current_user)
    query = _aplicar_bandeja(query, filtros["bandeja"])
    query = _aplicar_plazo(query, filtros["plazo"])
    if filtros["estado"] in dict(ESTADOS_EXPEDIENTE):
        query = query.filter(Expediente.estado == filtros["estado"])
    if filtros["oficina_id"] and current_user.rol in ("administrador", "mesa_partes"):
        query = query.filter(Expediente.oficina_actual_id == filtros["oficina_id"])
    if filtros["tupa_id"]:
        query = query.filter(Expediente.tipo_procedimiento_id == filtros["tupa_id"])
    if filtros["q"]:
        patron = f"%{filtros['q']}%"
        query = query.filter(
            Expediente.codigo.ilike(patron) | Expediente.solicitante_dni.ilike(patron)
            | Expediente.solicitante_nombre.ilike(patron) | Expediente.asunto.ilike(patron)
        )
    pagina = query.order_by(Expediente.fecha_registro.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=ITEMS_POR_PAGINA, error_out=False
    )
    bandejas = [b for b in BANDEJAS if b[0] != "asignados" or current_user.rol in ("servidor", "jefe_oficina")]
    return render_template(
        "expedientes/lista.html",
        pagina=pagina,
        filtros=filtros,
        bandejas=bandejas,
        estados=ESTADOS_EXPEDIENTE,
        oficinas=Oficina.query.filter_by(activo=True).order_by(Oficina.nombre).all(),
        procedimientos=TipoProcedimiento.query.filter_by(activo=True).order_by(TipoProcedimiento.codigo).all(),
    )


@bp.route("/nuevo", methods=["GET", "POST"])
@rol_requerido("administrador", "mesa_partes", "ciudadano")
def nuevo():
    procedimientos = TipoProcedimiento.query.filter_by(activo=True).order_by(TipoProcedimiento.codigo).all()
    if request.method == "POST":
        try:
            exp = registrar_expediente(current_user, request.form.to_dict(), request.files.getlist("adjuntos"))
        except ErrorFlujo as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        else:
            flash(f"Expediente {exp.codigo} registrado. Descargue su cargo de recepción en PDF.", "success")
            return redirect(url_for("expedientes.detalle", exp_id=exp.id, nuevo=1))
    return render_template("expedientes/nuevo.html", procedimientos=procedimientos, form=request.form)


@bp.route("/<int:exp_id>")
@login_required
def detalle(exp_id):
    exp = obtener_expediente_visible(exp_id)
    servidores = []
    if current_user.rol in ("administrador", "jefe_oficina"):
        servidores = Usuario.query.filter(
            Usuario.oficina_id == exp.oficina_actual_id, Usuario.rol.in_(["servidor", "jefe_oficina"]),
            Usuario.activo.is_(True),
        ).order_by(Usuario.apellidos).all()
    return render_template(
        "expedientes/detalle.html",
        exp=exp,
        acciones=acciones_disponibles(exp, current_user),
        puede_operar=puede_operar_expediente(exp),
        oficinas=Oficina.query.filter(Oficina.activo.is_(True), Oficina.id != exp.oficina_actual_id)
        .order_by(Oficina.nombre).all(),
        servidores=servidores,
        limite_subsanacion=fecha_limite_subsanacion(exp),
        recien_creado=request.args.get("nuevo") == "1",
    )


@bp.route("/<int:exp_id>/editar", methods=["GET", "POST"])
@rol_requerido("administrador", "mesa_partes")
def editar(exp_id):
    exp = obtener_expediente_visible(exp_id)
    if request.method == "POST":
        try:
            editar_expediente(exp, current_user, request.form.to_dict())
        except ErrorFlujo as exc:
            db.session.rollback()
            flash(str(exc), "danger")
        else:
            flash("Expediente actualizado correctamente.", "success")
            return redirect(url_for("expedientes.detalle", exp_id=exp.id))
    procedimientos = TipoProcedimiento.query.filter_by(activo=True).order_by(TipoProcedimiento.codigo).all()
    return render_template("expedientes/editar.html", exp=exp, procedimientos=procedimientos)


@bp.route("/<int:exp_id>/accion", methods=["POST"])
@login_required
def accion(exp_id):
    exp = obtener_expediente_visible(exp_id)
    try:
        mensaje = ejecutar_accion(
            exp, current_user, request.form.get("accion", ""), request.form.to_dict(),
            request.files.getlist("archivo"),
        )
    except ErrorFlujo as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    else:
        flash(mensaje, "success")
    if not puede_ver_expediente(exp):
        return redirect(url_for("expedientes.lista"))
    return redirect(url_for("expedientes.detalle", exp_id=exp.id))


def _pdf(contenido: bytes, nombre: str, descargar: bool):
    return send_file(io.BytesIO(contenido), mimetype="application/pdf", as_attachment=descargar, download_name=nombre)


@bp.route("/<int:exp_id>/cargo.pdf")
@login_required
def cargo_pdf(exp_id):
    exp = obtener_expediente_visible(exp_id)
    url = url_for("public.verificar_cargo", token=exp.token_verificacion, _external=True)
    contenido = generar_cargo_pdf(exp, url, current_app.config["SITRADO_ENTIDAD"], current_app.config["SITRADO_REGION"])
    registrar_bitacora("DESCARGAR_CARGO", "Expediente", exp.id, exp.codigo)
    db.session.commit()
    return _pdf(contenido, f"Cargo_{exp.codigo}.pdf", request.args.get("ver") != "1")


@bp.route("/<int:exp_id>/hoja-ruta.pdf")
@login_required
def hoja_ruta_pdf(exp_id):
    exp = obtener_expediente_visible(exp_id)
    contenido = generar_hoja_ruta_pdf(exp, current_app.config["SITRADO_ENTIDAD"], current_app.config["SITRADO_REGION"])
    return _pdf(contenido, f"HojaRuta_{exp.codigo}.pdf", request.args.get("ver") != "1")


@bp.route("/documentos/<int:doc_id>")
@login_required
def descargar_documento(doc_id):
    doc = db.session.get(DocumentoAdjunto, doc_id)
    if not doc or not doc.expediente.activo:
        abort(404)
    if not puede_ver_expediente(doc.expediente):
        abort(403)
    carpeta = current_app.config["UPLOAD_FOLDER"]
    if not os.path.isfile(os.path.join(carpeta, doc.nombre_archivo)):
        flash("El archivo físico no está disponible en el almacenamiento.", "warning")
        return redirect(url_for("expedientes.detalle", exp_id=doc.expediente_id))
    registrar_bitacora("DESCARGAR_DOCUMENTO", "DocumentoAdjunto", doc.id, f"{doc.expediente.codigo}: {doc.nombre_original}")
    db.session.commit()
    return send_from_directory(carpeta, doc.nombre_archivo, as_attachment=True, download_name=doc.nombre_original)
