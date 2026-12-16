"""Administración: oficinas, procedimientos TUPA, usuarios, feriados, bitácora y correos."""
import io
from datetime import datetime
from decimal import Decimal, InvalidOperation

from flask import Blueprint, flash, redirect, render_template, request, send_file, url_for
from flask_login import current_user

from sitrado.config import ITEMS_POR_PAGINA
from sitrado.extensions import db
from sitrado.models import (
    CALIFICACIONES_TUPA,
    ROLES_VALIDOS,
    Bitacora,
    CorreoSimulado,
    Expediente,
    Feriado,
    Oficina,
    TipoProcedimiento,
    Usuario,
)
from sitrado.security import errores_password, rol_requerido, validar_dni, validar_email, validar_telefono
from sitrado.services.auditoria import registrar_bitacora
from sitrado.services.excel import generar_reporte_excel

bp = Blueprint("admin", __name__, url_prefix="/admin")


def _texto(campo: str, mayus: bool = False) -> str:
    valor = " ".join((request.form.get(campo) or "").split())
    return valor.upper() if mayus else valor


# ---------------------------------------------------------------------------
# Oficinas
# ---------------------------------------------------------------------------
def _guardar_oficina():
    of_id = request.form.get("id", type=int)
    codigo, sigla = _texto("codigo", True), _texto("sigla", True)
    nombre, descripcion = _texto("nombre"), _texto("descripcion")
    if not codigo or not nombre or not sigla:
        return "Código, nombre y sigla son obligatorios.", "danger"
    duplicada = Oficina.query.filter(
        ((Oficina.codigo == codigo) | (Oficina.sigla == sigla)), Oficina.id != (of_id or 0)
    ).first()
    if duplicada:
        return "Ya existe otra oficina con ese código o sigla.", "danger"
    oficina = db.session.get(Oficina, of_id) if of_id else Oficina(activo=True)
    if of_id and not oficina:
        return "Oficina no encontrada.", "danger"
    oficina.codigo, oficina.nombre, oficina.sigla, oficina.descripcion = codigo, nombre, sigla, descripcion
    db.session.add(oficina)
    db.session.flush()
    registrar_bitacora("EDITAR_OFICINA" if of_id else "CREAR_OFICINA", "Oficina", oficina.id, f"{codigo} - {nombre}")
    db.session.commit()
    return ("Oficina actualizada." if of_id else "Oficina registrada."), "success"


@bp.route("/oficinas", methods=["GET", "POST"])
@rol_requerido("administrador")
def oficinas():
    if request.method == "POST":
        flash(*_guardar_oficina())
        return redirect(url_for("admin.oficinas"))
    lista = Oficina.query.order_by(Oficina.codigo).all()
    carga = dict(
        db.session.query(Expediente.oficina_actual_id, db.func.count(Expediente.id))
        .filter(Expediente.activo.is_(True), Expediente.estado.in_(["registrado", "en_tramite", "observado", "subsanado"]))
        .group_by(Expediente.oficina_actual_id).all()
    )
    return render_template("admin/oficinas.html", oficinas=lista, carga=carga)


@bp.route("/oficinas/<int:of_id>/estado", methods=["POST"])
@rol_requerido("administrador")
def estado_oficina(of_id):
    oficina = db.get_or_404(Oficina, of_id)
    if oficina.codigo == "OF-MPV" and oficina.activo:
        flash("Mesa de Partes no puede darse de baja: es la oficina de ingreso de los trámites.", "warning")
        return redirect(url_for("admin.oficinas"))
    pendientes = Expediente.query.filter(
        Expediente.oficina_actual_id == oficina.id, Expediente.activo.is_(True),
        Expediente.estado.in_(["registrado", "en_tramite", "observado", "subsanado"]),
    ).count()
    if oficina.activo and pendientes:
        flash(f"La oficina tiene {pendientes} expediente(s) pendiente(s); derívelos antes de darla de baja.", "warning")
        return redirect(url_for("admin.oficinas"))
    oficina.activo = not oficina.activo
    registrar_bitacora("ACTIVAR_OFICINA" if oficina.activo else "BAJA_LOGICA_OFICINA", "Oficina", oficina.id, oficina.nombre)
    db.session.commit()
    flash(f"Oficina «{oficina.nombre}» {'activada' if oficina.activo else 'dada de baja (baja lógica)'}.", "info")
    return redirect(url_for("admin.oficinas"))


# ---------------------------------------------------------------------------
# Procedimientos TUPA
# ---------------------------------------------------------------------------
def _leer_tupa():
    try:
        costo = Decimal(request.form.get("costo_soles") or "0").quantize(Decimal("0.01"))
    except InvalidOperation:
        costo = Decimal("-1")
    return {
        "codigo": _texto("codigo", True), "nombre": _texto("nombre"), "descripcion": _texto("descripcion"),
        "plazo_dias_habiles": request.form.get("plazo_dias_habiles", type=int) or 0, "costo_soles": costo,
        "calificacion": request.form.get("calificacion", "positivo"),
        "requisitos": "; ".join(r.strip() for r in (request.form.get("requisitos") or "").replace("\n", ";").split(";") if r.strip()),
        "oficina_destino_id": request.form.get("oficina_destino_id", type=int),
    }


def _guardar_tupa():
    tp_id = request.form.get("id", type=int)
    datos = _leer_tupa()
    oficina = db.session.get(Oficina, datos["oficina_destino_id"] or 0)
    if not datos["codigo"] or not datos["nombre"] or not oficina or not oficina.activo:
        return "Complete código, nombre y oficina responsable (activa).", "danger"
    if not 1 <= datos["plazo_dias_habiles"] <= 90:
        return "El plazo debe estar entre 1 y 90 días hábiles.", "danger"
    if datos["costo_soles"] < 0:
        return "El derecho de trámite debe ser un monto válido mayor o igual a cero.", "danger"
    if datos["calificacion"] not in dict(CALIFICACIONES_TUPA):
        return "Seleccione una calificación válida.", "danger"
    if TipoProcedimiento.query.filter(TipoProcedimiento.codigo == datos["codigo"], TipoProcedimiento.id != (tp_id or 0)).first():
        return "Ya existe otro procedimiento con ese código.", "danger"
    tupa = db.session.get(TipoProcedimiento, tp_id) if tp_id else TipoProcedimiento(activo=True)
    if tp_id and not tupa:
        return "Procedimiento no encontrado.", "danger"
    for campo, valor in datos.items():
        setattr(tupa, campo, valor)
    db.session.add(tupa)
    db.session.flush()
    registrar_bitacora("EDITAR_TUPA" if tp_id else "CREAR_TUPA", "TipoProcedimiento", tupa.id,
                       f"{tupa.codigo} ({tupa.plazo_dias_habiles} d, S/ {tupa.costo_soles})")
    db.session.commit()
    return ("Procedimiento actualizado." if tp_id else "Procedimiento registrado."), "success"


@bp.route("/procedimientos", methods=["GET", "POST"])
@rol_requerido("administrador")
def procedimientos():
    if request.method == "POST":
        flash(*_guardar_tupa())
        return redirect(url_for("admin.procedimientos"))
    return render_template(
        "admin/procedimientos.html",
        procedimientos=TipoProcedimiento.query.order_by(TipoProcedimiento.codigo).all(),
        oficinas=Oficina.query.filter_by(activo=True).order_by(Oficina.nombre).all(),
        calificaciones=CALIFICACIONES_TUPA,
    )


@bp.route("/procedimientos/<int:tp_id>/estado", methods=["POST"])
@rol_requerido("administrador")
def estado_procedimiento(tp_id):
    tupa = db.get_or_404(TipoProcedimiento, tp_id)
    tupa.activo = not tupa.activo
    registrar_bitacora("ACTIVAR_TUPA" if tupa.activo else "BAJA_LOGICA_TUPA", "TipoProcedimiento", tupa.id, tupa.codigo)
    db.session.commit()
    flash(f"Procedimiento {tupa.codigo} {'activado' if tupa.activo else 'dado de baja'}.", "info")
    return redirect(url_for("admin.procedimientos"))


# ---------------------------------------------------------------------------
# Usuarios y roles
# ---------------------------------------------------------------------------
def _validar_usuario(datos, u_id):
    if not validar_dni(datos["dni"]) or len(datos["nombres"]) < 2 or len(datos["apellidos"]) < 2:
        return "Verifique DNI (8 dígitos), nombres y apellidos."
    if not validar_email(datos["email"]) or not validar_telefono(datos["telefono"]):
        return "Verifique el correo electrónico y el celular (9 dígitos, inicia con 9)."
    if datos["rol"] not in dict(ROLES_VALIDOS):
        return "Seleccione un rol válido."
    if datos["rol"] in ("jefe_oficina", "servidor", "mesa_partes") and not datos["oficina_id"]:
        return "Los roles internos de oficina requieren una oficina asignada."
    if Usuario.query.filter(((Usuario.dni == datos["dni"]) | (Usuario.email == datos["email"])), Usuario.id != (u_id or 0)).first():
        return "Ya existe otro usuario con ese DNI o correo."
    if u_id == current_user.id and datos["rol"] != "administrador":
        return "No puede quitarse a sí mismo el rol de Administrador."
    if datos["password"] or not u_id:
        errores = errores_password(datos["password"])
        if errores:
            return "La contraseña debe tener " + ", ".join(errores) + "."
    return ""


def _guardar_usuario():
    u_id = request.form.get("id", type=int)
    datos = {
        "dni": _texto("dni"), "nombres": _texto("nombres"), "apellidos": _texto("apellidos"),
        "email": _texto("email").lower(), "telefono": _texto("telefono"), "rol": request.form.get("rol", ""),
        "oficina_id": request.form.get("oficina_id", type=int), "password": request.form.get("password") or "",
    }
    error = _validar_usuario(datos, u_id)
    if error:
        return error, "danger"
    usuario = db.session.get(Usuario, u_id) if u_id else Usuario(activo=True)
    if u_id and not usuario:
        return "Usuario no encontrado.", "danger"
    for campo in ("dni", "nombres", "apellidos", "email", "telefono", "rol"):
        setattr(usuario, campo, datos[campo])
    usuario.oficina_id = datos["oficina_id"] if datos["rol"] != "ciudadano" else None
    if datos["password"]:
        usuario.set_password(datos["password"])
    db.session.add(usuario)
    db.session.flush()
    registrar_bitacora("EDITAR_USUARIO" if u_id else "CREAR_USUARIO", "Usuario", usuario.id, f"DNI {usuario.dni} ({usuario.rol})")
    db.session.commit()
    return ("Usuario actualizado." if u_id else "Usuario creado."), "success"


@bp.route("/usuarios", methods=["GET", "POST"])
@rol_requerido("administrador")
def usuarios():
    if request.method == "POST":
        flash(*_guardar_usuario())
        return redirect(url_for("admin.usuarios"))
    rol, q = request.args.get("rol", ""), (request.args.get("q") or "").strip()
    query = Usuario.query
    if rol in dict(ROLES_VALIDOS):
        query = query.filter(Usuario.rol == rol)
    if q:
        patron = f"%{q}%"
        query = query.filter(Usuario.dni.ilike(patron) | Usuario.nombres.ilike(patron)
                             | Usuario.apellidos.ilike(patron) | Usuario.email.ilike(patron))
    pagina = query.order_by(Usuario.rol, Usuario.apellidos).paginate(
        page=request.args.get("page", 1, type=int), per_page=ITEMS_POR_PAGINA, error_out=False)
    return render_template("admin/usuarios.html", pagina=pagina, roles=ROLES_VALIDOS, rol=rol, q=q,
                           oficinas=Oficina.query.filter_by(activo=True).order_by(Oficina.nombre).all())


@bp.route("/usuarios/<int:u_id>/estado", methods=["POST"])
@rol_requerido("administrador")
def estado_usuario(u_id):
    usuario = db.get_or_404(Usuario, u_id)
    if usuario.id == current_user.id:
        flash("No puede desactivar su propia cuenta.", "warning")
        return redirect(url_for("admin.usuarios"))
    usuario.activo = not usuario.activo
    usuario.bloqueado_hasta, usuario.intentos_fallidos = None, 0
    registrar_bitacora("ACTIVAR_USUARIO" if usuario.activo else "BAJA_LOGICA_USUARIO", "Usuario", usuario.id, usuario.email)
    db.session.commit()
    flash(f"Usuario {usuario.nombre_completo} {'activado' if usuario.activo else 'dado de baja (baja lógica)'}.", "info")
    return redirect(url_for("admin.usuarios"))


# ---------------------------------------------------------------------------
# Feriados (días inhábiles para el cómputo de plazos)
# ---------------------------------------------------------------------------
@bp.route("/feriados", methods=["GET", "POST"])
@rol_requerido("administrador")
def feriados():
    if request.method == "POST":
        try:
            fecha = datetime.strptime(request.form.get("fecha", ""), "%Y-%m-%d").date()
        except ValueError:
            fecha = None
        descripcion = _texto("descripcion")
        if not fecha or len(descripcion) < 3:
            flash("Indique una fecha válida y la descripción del feriado.", "danger")
        elif Feriado.query.filter_by(fecha=fecha).first():
            flash("Esa fecha ya está registrada como día inhábil.", "warning")
        else:
            feriado = Feriado(fecha=fecha, descripcion=descripcion, activo=True)
            db.session.add(feriado)
            db.session.flush()
            registrar_bitacora("CREAR_FERIADO", "Feriado", feriado.id, f"{fecha.isoformat()} {descripcion}")
            db.session.commit()
            flash("Día inhábil registrado. Se aplicará a los nuevos cómputos de plazo.", "success")
        return redirect(url_for("admin.feriados"))
    anio = request.args.get("anio", datetime.now().year, type=int)
    lista = Feriado.query.filter(db.extract("year", Feriado.fecha) == anio).order_by(Feriado.fecha).all()
    anios = sorted({f.fecha.year for f in Feriado.query.all()} | {datetime.now().year})
    return render_template("admin/feriados.html", feriados=lista, anio=anio, anios=anios)


@bp.route("/feriados/<int:fer_id>/estado", methods=["POST"])
@rol_requerido("administrador")
def estado_feriado(fer_id):
    feriado = db.get_or_404(Feriado, fer_id)
    feriado.activo = not feriado.activo
    registrar_bitacora("ACTIVAR_FERIADO" if feriado.activo else "BAJA_LOGICA_FERIADO", "Feriado", feriado.id,
                       feriado.fecha.isoformat())
    db.session.commit()
    flash(f"Feriado del {feriado.fecha.strftime('%d/%m/%Y')} {'activado' if feriado.activo else 'desactivado'}.", "info")
    return redirect(url_for("admin.feriados", anio=feriado.fecha.year))


# ---------------------------------------------------------------------------
# Bitácora de auditoría y correos simulados
# ---------------------------------------------------------------------------
def _consulta_bitacora():
    filtros = {
        "accion": (request.args.get("accion") or "").strip()[:60],
        "usuario": (request.args.get("usuario") or "").strip()[:80],
        "desde": request.args.get("desde", ""),
        "hasta": request.args.get("hasta", ""),
    }
    query = Bitacora.query
    if filtros["accion"]:
        query = query.filter(Bitacora.accion.ilike(f"%{filtros['accion']}%"))
    if filtros["usuario"]:
        query = query.filter(Bitacora.usuario_nombre.ilike(f"%{filtros['usuario']}%"))
    for clave, operador in (("desde", "ge"), ("hasta", "le")):
        try:
            fecha = datetime.strptime(filtros[clave], "%Y-%m-%d")
        except ValueError:
            continue
        if operador == "ge":
            query = query.filter(Bitacora.fecha_hora >= fecha)
        else:
            query = query.filter(Bitacora.fecha_hora <= fecha.replace(hour=23, minute=59, second=59))
    return query.order_by(Bitacora.fecha_hora.desc()), filtros


@bp.route("/bitacora")
@rol_requerido("administrador")
def bitacora():
    query, filtros = _consulta_bitacora()
    pagina = query.paginate(page=request.args.get("page", 1, type=int), per_page=25, error_out=False)
    acciones = [a for (a,) in db.session.query(Bitacora.accion).distinct().order_by(Bitacora.accion)]
    return render_template("admin/bitacora.html", pagina=pagina, filtros=filtros, acciones=acciones)


@bp.route("/bitacora/exportar")
@rol_requerido("administrador")
def exportar_bitacora():
    query, _ = _consulta_bitacora()
    filas = [[b.fecha_hora.strftime("%d/%m/%Y %H:%M:%S"), b.usuario_nombre, b.rol, b.accion, b.entidad,
              b.entidad_id or "", b.detalle, b.ip_origen] for b in query.limit(5000).all()]
    contenido = generar_reporte_excel(
        "Bitácora de auditoría", f"{len(filas)} registros", ("Fecha y hora", "Usuario", "Rol", "Acción", "Entidad",
                                                             "ID", "Detalle", "IP"), filas, "SITRADO")
    registrar_bitacora("EXPORTAR_BITACORA", "Bitacora", None, f"{len(filas)} registros")
    db.session.commit()
    return send_file(io.BytesIO(contenido), as_attachment=True, download_name="SITRADO_bitacora.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.route("/correos")
@rol_requerido("administrador")
def correos():
    pagina = CorreoSimulado.query.order_by(CorreoSimulado.fecha_envio.desc()).paginate(
        page=request.args.get("page", 1, type=int), per_page=ITEMS_POR_PAGINA, error_out=False)
    return render_template("admin/correos.html", pagina=pagina)
