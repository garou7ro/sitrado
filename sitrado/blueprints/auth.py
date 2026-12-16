"""Autenticación: inicio/cierre de sesión, registro ciudadano, recuperación de
contraseña con enlace firmado de un solo uso y perfil del usuario."""
from datetime import datetime, timedelta

from flask import Blueprint, current_app, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer

from sitrado.config import (
    HORAS_VIGENCIA_TOKEN_RECUPERACION,
    MAX_INTENTOS_LOGIN,
    MINUTOS_BLOQUEO_LOGIN,
)
from sitrado.extensions import db
from sitrado.models import Usuario
from sitrado.security import (
    errores_password,
    limite_excedido,
    url_segura,
    validar_dni,
    validar_email,
    validar_telefono,
)
from sitrado.services.auditoria import registrar_bitacora
from sitrado.services.notificaciones import enviar_correo

bp = Blueprint("auth", __name__)

SAL_RECUPERACION = "sitrado-recuperar-contrasena"
INTENTOS_LOGIN_POR_IP = 20


def _serializador() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt=SAL_RECUPERACION)


def generar_token_recuperacion(usuario: Usuario) -> str:
    # Incluir parte del hash actual invalida el enlace en cuanto se cambia la contraseña.
    return _serializador().dumps({"uid": usuario.id, "h": usuario.huella_sesion})


def usuario_desde_token(token: str):
    try:
        datos = _serializador().loads(token, max_age=HORAS_VIGENCIA_TOKEN_RECUPERACION * 3600)
    except (SignatureExpired, BadSignature):
        return None
    usuario = db.session.get(Usuario, datos.get("uid"))
    if not usuario or not usuario.activo or usuario.huella_sesion != datos.get("h"):
        return None
    return usuario


def _mensaje_password(password: str, confirmacion: str):
    errores = errores_password(password)
    if errores:
        return "La contraseña debe tener " + ", ".join(errores) + "."
    if password != confirmacion:
        return "Las contraseñas no coinciden."
    return None


# ---------------------------------------------------------------------------
# Inicio y cierre de sesión
# ---------------------------------------------------------------------------
def _pantalla_login(identificador: str):
    demo = None
    if current_app.config.get("SITRADO_MODO_DEMO"):
        from sitrado.demo import PASSWORD_DEMO

        demo = PASSWORD_DEMO
    return render_template("auth/login.html", identificador=identificador, demo_password=demo)


def _registrar_fallo(usuario: Usuario):
    usuario.intentos_fallidos += 1
    if usuario.intentos_fallidos >= MAX_INTENTOS_LOGIN:
        usuario.bloqueado_hasta = datetime.now() + timedelta(minutes=MINUTOS_BLOQUEO_LOGIN)
        usuario.intentos_fallidos = 0
        registrar_bitacora("BLOQUEO_CUENTA", "Usuario", usuario.id,
                           f"{MAX_INTENTOS_LOGIN} intentos fallidos consecutivos", usuario=usuario)
    db.session.commit()


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("panel.dashboard"))
    if request.method == "POST":
        identificador = (request.form.get("identificador") or "").strip().lower()
        password = request.form.get("password") or ""
        if limite_excedido(f"login:{request.remote_addr}", INTENTOS_LOGIN_POR_IP, 300):
            flash("Demasiados intentos desde este equipo. Espere unos minutos.", "danger")
            return _pantalla_login(identificador), 429
        usuario = Usuario.query.filter((Usuario.email == identificador) | (Usuario.dni == identificador)).first()
        if usuario and usuario.esta_bloqueado:
            flash("Credenciales incorrectas o cuenta bloqueada temporalmente por seguridad. "
                  f"Si falló {MAX_INTENTOS_LOGIN} veces, espere {MINUTOS_BLOQUEO_LOGIN} minutos.", "danger")
        elif usuario and usuario.activo and usuario.check_password(password):
            usuario.intentos_fallidos, usuario.bloqueado_hasta = 0, None
            usuario.ultimo_acceso = datetime.now()
            session.clear()
            login_user(usuario, remember=bool(request.form.get("recordar")))
            registrar_bitacora("INICIO_SESION", "Usuario", usuario.id, f"Acceso como {usuario.rol_label}", usuario=usuario)
            db.session.commit()
            flash(f"Bienvenido(a), {usuario.nombres}.", "success")
            destino = request.args.get("next", "")
            return redirect(destino if url_segura(destino) else url_for("panel.dashboard"))
        else:
            if usuario and usuario.activo:
                _registrar_fallo(usuario)
            flash("Credenciales incorrectas o cuenta inactiva. Verifique su correo/DNI y contraseña.", "danger")
        return _pantalla_login(identificador), 401
    return _pantalla_login("")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    registrar_bitacora("CIERRE_SESION", "Usuario", current_user.id, "Salida del sistema")
    db.session.commit()
    logout_user()
    session.clear()
    flash("Sesión cerrada correctamente.", "info")
    return redirect(url_for("public.index"))


# ---------------------------------------------------------------------------
# Registro ciudadano
# ---------------------------------------------------------------------------
def _validar_registro(form) -> str:
    if not validar_dni(form["dni"]):
        return "El DNI debe tener exactamente 8 dígitos numéricos."
    if len(form["nombres"]) < 2 or len(form["apellidos"]) < 2:
        return "Ingrese sus nombres y apellidos completos."
    if not validar_email(form["email"]):
        return "Ingrese un correo electrónico válido."
    if not validar_telefono(form["telefono"]):
        return "El celular debe tener 9 dígitos y empezar con 9."
    if not form["acepta"]:
        return "Debe aceptar el tratamiento de sus datos personales (Ley N.° 29733)."
    error_pw = _mensaje_password(form["password"], form["confirm_password"])
    if error_pw:
        return error_pw
    if Usuario.query.filter((Usuario.dni == form["dni"]) | (Usuario.email == form["email"])).first():
        return "Ya existe una cuenta registrada con ese DNI o correo electrónico."
    return ""


@bp.route("/registro", methods=["GET", "POST"])
def registro_ciudadano():
    if current_user.is_authenticated:
        return redirect(url_for("panel.dashboard"))
    form = {k: " ".join((request.form.get(k) or "").split()) for k in ("dni", "nombres", "apellidos", "telefono")}
    form["email"] = (request.form.get("email") or "").strip().lower()
    form["password"] = request.form.get("password") or ""
    form["confirm_password"] = request.form.get("confirm_password") or ""
    form["acepta"] = bool(request.form.get("acepta"))
    if request.method == "POST":
        error = _validar_registro(form)
        if error:
            flash(error, "danger")
        else:
            nuevo = Usuario(dni=form["dni"], nombres=form["nombres"], apellidos=form["apellidos"],
                            email=form["email"], telefono=form["telefono"], rol="ciudadano", activo=True)
            nuevo.set_password(form["password"])
            db.session.add(nuevo)
            db.session.flush()
            registrar_bitacora("REGISTRO_CIUDADANO", "Usuario", nuevo.id, f"Alta ciudadana DNI {nuevo.dni}", usuario=nuevo)
            enviar_correo(nuevo.email, "[SITRADO] Bienvenido(a) a la Mesa de Partes Virtual",
                          f"Hola {nuevo.nombres}, su cuenta ciudadana fue creada correctamente.")
            db.session.commit()
            flash("Cuenta creada correctamente. Ya puede iniciar sesión.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/registro.html", form=form)


# ---------------------------------------------------------------------------
# Recuperación de contraseña
# ---------------------------------------------------------------------------
@bp.route("/recuperar", methods=["GET", "POST"])
def recuperar_contrasena():
    enlace_demo = None
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        if not validar_email(email):
            flash("Ingrese un correo electrónico válido.", "danger")
            return render_template("auth/recuperar.html", enlace_demo=None)
        usuario = Usuario.query.filter_by(email=email, activo=True).first()
        if usuario:
            enlace = url_for("auth.restablecer_contrasena", token=generar_token_recuperacion(usuario), _external=True)
            enviar_correo(usuario.email, "[SITRADO] Restablecimiento de contraseña",
                          f"Hola {usuario.nombres}: use el siguiente enlace (válido por "
                          f"{HORAS_VIGENCIA_TOKEN_RECUPERACION} hora) para crear una nueva contraseña.", enlace)
            registrar_bitacora("SOLICITUD_RECUPERACION", "Usuario", usuario.id, "Enlace enviado", usuario=usuario)
            db.session.commit()
            if current_app.config.get("SITRADO_MODO_DEMO"):
                enlace_demo = enlace
        # Mismo mensaje exista o no la cuenta: evita la enumeración de usuarios.
        flash("Si el correo está registrado, recibirá un enlace para restablecer su contraseña.", "info")
    return render_template("auth/recuperar.html", enlace_demo=enlace_demo)


@bp.route("/restablecer/<token>", methods=["GET", "POST"])
def restablecer_contrasena(token):
    usuario = usuario_desde_token(token)
    if not usuario:
        flash("El enlace no es válido o ya expiró. Solicite uno nuevo.", "danger")
        return redirect(url_for("auth.recuperar_contrasena"))
    if request.method == "POST":
        error = _mensaje_password(request.form.get("password") or "", request.form.get("confirm_password") or "")
        if error:
            flash(error, "danger")
        else:
            usuario.set_password(request.form["password"])
            usuario.intentos_fallidos, usuario.bloqueado_hasta = 0, None
            registrar_bitacora("RESTABLECER_CONTRASENA", "Usuario", usuario.id, "Contraseña restablecida", usuario=usuario)
            db.session.commit()
            flash("Contraseña actualizada. Inicie sesión con su nueva clave.", "success")
            return redirect(url_for("auth.login"))
    return render_template("auth/restablecer.html", usuario=usuario)


# ---------------------------------------------------------------------------
# Perfil del usuario
# ---------------------------------------------------------------------------
def _actualizar_datos_contacto():
    email = (request.form.get("email") or "").strip().lower()
    telefono = (request.form.get("telefono") or "").strip()
    if not validar_email(email):
        return "Ingrese un correo electrónico válido.", "danger"
    if not validar_telefono(telefono):
        return "El celular debe tener 9 dígitos y empezar con 9.", "danger"
    if Usuario.query.filter(Usuario.email == email, Usuario.id != current_user.id).first():
        return "Ese correo ya está en uso por otra cuenta.", "danger"
    current_user.email, current_user.telefono = email, telefono
    registrar_bitacora("ACTUALIZAR_PERFIL", "Usuario", current_user.id, "Datos de contacto")
    db.session.commit()
    return "Datos de contacto actualizados.", "success"


def _cambiar_password():
    if not current_user.check_password(request.form.get("password_actual") or ""):
        return "La contraseña actual no es correcta.", "danger"
    nueva = request.form.get("password") or ""
    error = _mensaje_password(nueva, request.form.get("confirm_password") or "")
    if error:
        return error, "danger"
    current_user.set_password(nueva)
    registrar_bitacora("CAMBIAR_CONTRASENA", "Usuario", current_user.id, "Cambio desde el perfil")
    db.session.commit()
    return "Contraseña cambiada correctamente.", "success"


@bp.route("/perfil", methods=["GET", "POST"])
@login_required
def perfil():
    if request.method == "POST":
        operacion = request.form.get("operacion")
        if operacion == "contacto":
            flash(*_actualizar_datos_contacto())
        elif operacion == "password":
            flash(*_cambiar_password())
        return redirect(url_for("auth.perfil"))
    return render_template("auth/perfil.html")
