"""Controles de seguridad transversales: RBAC, políticas de contraseña,
redirecciones seguras, cabeceras HTTP y reglas de visibilidad de expedientes."""
import re
import time
from functools import wraps
from urllib.parse import urlparse

from flask import abort, current_app, flash, redirect, request, url_for
from flask_login import current_user, login_required

from sitrado.models import Expediente, Movimiento
from sitrado.extensions import db

PATRON_DNI = re.compile(r"\d{8}")
PATRON_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[A-Za-z]{2,}")
PATRON_TELEFONO = re.compile(r"9\d{8}")
LONGITUD_MINIMA_PASSWORD = 8


def rol_requerido(*roles):
    """Restringe una vista a los roles indicados (además de exigir sesión)."""

    def decorator(fn):
        @wraps(fn)
        @login_required
        def wrapper(*args, **kwargs):
            if current_user.rol not in roles:
                flash("No tiene permisos para acceder a esta funcionalidad.", "danger")
                return redirect(url_for("panel.dashboard"))
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def validar_dni(dni: str) -> bool:
    return bool(PATRON_DNI.fullmatch((dni or "").strip()))


def validar_email(email: str) -> bool:
    return bool(PATRON_EMAIL.fullmatch((email or "").strip()))


def validar_telefono(telefono: str) -> bool:
    """Teléfono opcional; si se registra, debe ser un celular peruano de 9 dígitos."""
    telefono = (telefono or "").strip()
    return telefono == "" or bool(PATRON_TELEFONO.fullmatch(telefono))


def errores_password(password: str) -> list:
    """Devuelve la lista de reglas incumplidas por la contraseña (vacía si es válida)."""
    errores = []
    if len(password or "") < LONGITUD_MINIMA_PASSWORD:
        errores.append(f"al menos {LONGITUD_MINIMA_PASSWORD} caracteres")
    if not re.search(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]", password or ""):
        errores.append("al menos una letra")
    if not re.search(r"\d", password or ""):
        errores.append("al menos un número")
    return errores


def url_segura(destino: str) -> bool:
    """Evita redirecciones abiertas: solo se aceptan rutas relativas del propio sitio."""
    if not destino:
        return False
    partes = urlparse(destino)
    return not partes.scheme and not partes.netloc and destino.startswith("/") and not destino.startswith("//")


def ip_cliente() -> str:
    return (request.remote_addr or "127.0.0.1")[:50]


def limite_excedido(clave: str, maximo: int, ventana_segundos: int) -> bool:
    """Limitador de frecuencia en memoria (ventana deslizante por proceso).

    Mitiga la enumeración de expedientes por DNI y los ataques de fuerza bruta.
    """
    if current_app.config.get("TESTING") and not current_app.config.get("SITRADO_LIMITES_EN_PRUEBAS"):
        return False
    registros = current_app.extensions.setdefault("sitrado_limites", {})
    ahora = time.monotonic()
    marcas = [t for t in registros.get(clave, []) if ahora - t < ventana_segundos]
    excedido = len(marcas) >= maximo
    if not excedido:
        marcas.append(ahora)
    registros[clave] = marcas
    if len(registros) > 5000:  # depuración para que el diccionario no crezca sin límite
        for antigua in [k for k, v in registros.items() if not v or ahora - v[-1] > ventana_segundos]:
            registros.pop(antigua, None)
    return excedido


def aplicar_cabeceras_seguridad(response):
    """Cabeceras defensivas (OWASP Secure Headers)."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()"
    )
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
        "script-src 'self'; font-src 'self'; object-src 'none'; base-uri 'self'; "
        "form-action 'self'; frame-ancestors 'none'",
    )
    if current_app.config.get("SESSION_COOKIE_SECURE"):
        response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.endpoint and not request.endpoint.endswith("static"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


# ---------------------------------------------------------------------------
# Visibilidad y alcance operativo sobre expedientes
# ---------------------------------------------------------------------------
def filtrar_por_alcance(query, usuario):
    """Limita una consulta de expedientes a lo que el usuario puede ver en su bandeja."""
    if usuario.rol == "ciudadano":
        return query.filter(Expediente.solicitante_id == usuario.id)
    if usuario.rol == "jefe_oficina":
        return query.filter(Expediente.oficina_actual_id == usuario.oficina_id)
    if usuario.rol == "servidor":
        return query.filter(
            (Expediente.servidor_asignado_id == usuario.id)
            | (Expediente.oficina_actual_id == usuario.oficina_id)
        )
    return query


def puede_ver_expediente(exp: Expediente, usuario=None) -> bool:
    usuario = usuario or current_user
    if not usuario or not usuario.is_authenticated:
        return False
    if usuario.rol in ("administrador", "mesa_partes"):
        return True
    if usuario.rol == "ciudadano":
        return exp.solicitante_id == usuario.id
    if exp.oficina_actual_id == usuario.oficina_id or exp.servidor_asignado_id == usuario.id:
        return True
    # Consulta de expedientes que pasaron por su oficina (solo lectura).
    paso_por_oficina = db.session.query(Movimiento.id).filter(
        Movimiento.expediente_id == exp.id,
        (Movimiento.oficina_origen_id == usuario.oficina_id)
        | (Movimiento.oficina_destino_id == usuario.oficina_id),
    ).first()
    return paso_por_oficina is not None


def puede_operar_expediente(exp: Expediente, usuario=None) -> bool:
    """Alcance de escritura: solo quien tiene el expediente en su bandeja puede operarlo."""
    usuario = usuario or current_user
    if not usuario or not usuario.is_authenticated:
        return False
    if usuario.rol in ("administrador", "mesa_partes"):
        return True
    if usuario.rol == "ciudadano":
        return exp.solicitante_id == usuario.id
    if usuario.rol == "jefe_oficina":
        return exp.oficina_actual_id == usuario.oficina_id
    if usuario.rol == "servidor":
        return exp.oficina_actual_id == usuario.oficina_id and exp.servidor_asignado_id in (
            None,
            usuario.id,
        )
    return False


def obtener_expediente_visible(exp_id: int) -> Expediente:
    exp = db.session.get(Expediente, exp_id)
    if not exp or not exp.activo:
        abort(404)
    if not puede_ver_expediente(exp):
        abort(403)
    return exp
