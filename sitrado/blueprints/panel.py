"""Panel de inicio con indicadores y centro de notificaciones."""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from sitrado.config import ITEMS_POR_PAGINA
from sitrado.extensions import db
from sitrado.models import Notificacion
from sitrado.security import url_segura
from sitrado.services.reportes import estadisticas_panel

bp = Blueprint("panel", __name__)


@bp.route("/panel")
@login_required
def dashboard():
    return render_template("panel/dashboard.html", stats=estadisticas_panel(current_user))


@bp.route("/notificaciones")
@login_required
def notificaciones():
    filtro = request.args.get("filtro", "todas")
    query = Notificacion.query.filter_by(usuario_id=current_user.id)
    if filtro == "no_leidas":
        query = query.filter_by(leida=False)
    pagina = query.order_by(Notificacion.fecha_creacion.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=ITEMS_POR_PAGINA, error_out=False
    )
    return render_template("panel/notificaciones.html", pagina=pagina, filtro=filtro)


@bp.route("/notificaciones/<int:noti_id>/abrir", methods=["POST"])
@login_required
def abrir_notificacion(noti_id):
    noti = db.session.get(Notificacion, noti_id)
    if not noti or noti.usuario_id != current_user.id:
        abort(404)
    noti.leida = True
    db.session.commit()
    if noti.expediente_id:
        return redirect(url_for("expedientes.detalle", exp_id=noti.expediente_id))
    return redirect(url_for("panel.notificaciones"))


@bp.route("/notificaciones/marcar-todas", methods=["POST"])
@login_required
def marcar_todas():
    cantidad = Notificacion.query.filter_by(usuario_id=current_user.id, leida=False).update({"leida": True})
    db.session.commit()
    flash(f"{cantidad} notificación(es) marcada(s) como leída(s).", "info")
    destino = request.form.get("next", "")
    return redirect(destino if url_segura(destino) else url_for("panel.notificaciones"))
