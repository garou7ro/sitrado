"""Vistas públicas: portada, catálogo TUPA, consulta ciudadana, verificación de cargos y API."""
from flask import Blueprint, abort, flash, jsonify, render_template, request

from sitrado.extensions import csrf, db
from sitrado.models import ESTADOS_RESUELTOS, Expediente, Oficina, TipoProcedimiento
from sitrado.security import limite_excedido, validar_dni

bp = Blueprint("public", __name__)

PATRON_CODIGO = "EXP-"
CONSULTAS_POR_MINUTO = 30


def enmascarar_nombre(nombre: str) -> str:
    """Protección de datos personales (Ley N.° 29733): primer nombre + iniciales."""
    partes = (nombre or "").split()
    if not partes:
        return "-"
    return " ".join([partes[0]] + [f"{p[0]}." for p in partes[1:]])


def enmascarar_dni(dni: str) -> str:
    return f"{dni[:2]}****{dni[-2:]}" if dni and len(dni) == 8 else "-"


@bp.app_template_filter("nombre_publico")
def _filtro_nombre_publico(nombre):
    return enmascarar_nombre(nombre)


@bp.app_template_filter("dni_publico")
def _filtro_dni_publico(dni):
    return enmascarar_dni(dni)


@bp.route("/")
def index():
    procedimientos = TipoProcedimiento.query.filter_by(activo=True).order_by(TipoProcedimiento.codigo).all()
    activos = Expediente.query.filter(Expediente.activo.is_(True))
    resueltos = activos.filter(Expediente.estado.in_(ESTADOS_RESUELTOS)).count()
    return render_template(
        "public/index.html",
        procedimientos=procedimientos,
        total_expedientes=activos.count(),
        resueltos=resueltos,
        oficinas_count=Oficina.query.filter_by(activo=True).count(),
    )


@bp.route("/tupa")
def catalogo_tupa():
    procedimientos = TipoProcedimiento.query.filter_by(activo=True).order_by(TipoProcedimiento.codigo).all()
    return render_template("public/tupa.html", procedimientos=procedimientos)


def _buscar(criterio: str):
    criterio = criterio.strip().upper()
    if criterio.startswith(PATRON_CODIGO):
        return Expediente.query.filter(Expediente.codigo == criterio, Expediente.activo.is_(True)).all()
    if validar_dni(criterio):
        return (
            Expediente.query.filter(Expediente.solicitante_dni == criterio, Expediente.activo.is_(True))
            .order_by(Expediente.fecha_registro.desc())
            .limit(20)
            .all()
        )
    return None


@bp.route("/consulta")
def consulta_ciudadana():
    criterio = (request.args.get("criterio") or "").strip()
    expedientes, buscado = [], bool(criterio)
    if criterio:
        if limite_excedido(f"consulta:{request.remote_addr}", CONSULTAS_POR_MINUTO, 60):
            flash("Demasiadas consultas en poco tiempo. Espere un minuto e intente nuevamente.", "warning")
        else:
            resultado = _buscar(criterio)
            if resultado is None:
                flash("Ingrese un código de expediente (p. ej. EXP-2026-00001) o un DNI de 8 dígitos.", "warning")
                buscado = False
            else:
                expedientes = resultado
    return render_template("public/consulta.html", criterio=criterio, expedientes=expedientes, buscado=buscado)


@bp.route("/verificar/<token>")
def verificar_cargo(token):
    exp = Expediente.query.filter_by(token_verificacion=token).first()
    return render_template("public/verificar.html", exp=exp), (200 if exp else 404)


@bp.route("/api/v1/expedientes/<codigo>")
@csrf.exempt
def api_estado_expediente(codigo):
    """Interoperabilidad: estado público de un expediente en formato JSON."""
    if limite_excedido(f"api:{request.remote_addr}", CONSULTAS_POR_MINUTO, 60):
        return jsonify({"ok": False, "error": "Límite de consultas excedido"}), 429
    exp = Expediente.query.filter_by(codigo=codigo.upper(), activo=True).first()
    if not exp:
        return jsonify({"ok": False, "error": "Expediente no encontrado"}), 404
    return jsonify({
        "ok": True,
        "data": {
            "codigo": exp.codigo,
            "procedimiento": exp.tipo_procedimiento.nombre,
            "estado": exp.estado_label,
            "oficina_actual": exp.oficina_actual.nombre,
            "fecha_registro": exp.fecha_registro.isoformat(timespec="minutes"),
            "fecha_limite": exp.fecha_limite.isoformat(),
            "situacion_plazo": exp.estado_plazo_label,
        },
    })


@bp.route("/salud")
@csrf.exempt
def salud():
    """Verificación de disponibilidad para despliegues (health check)."""
    try:
        db.session.execute(db.text("SELECT 1"))
    except Exception:  # pragma: no cover - solo ante caída de la base de datos
        abort(503)
    return jsonify({"estado": "ok"})
