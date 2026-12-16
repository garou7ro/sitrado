"""Configuración centralizada de SITRADO.

Los valores sensibles se leen de variables de entorno. Si no se define
``SITRADO_SECRET_KEY`` se genera una clave aleatoria y se conserva en
``instance/secret_key`` para que las sesiones sobrevivan a los reinicios.
"""
import os
import secrets
from datetime import timedelta

BASE_DIR = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
INSTANCE_DIR = os.path.join(BASE_DIR, "instance")
UPLOAD_DIR = os.path.join(BASE_DIR, "sitrado", "uploads")

MAX_UPLOAD_MB = 10
PLAZO_SUBSANACION_DIAS_HABILES = 2  # Ley N.° 27444, art. 136.1
DIAS_ALERTA_POR_VENCER = 2
MAX_INTENTOS_LOGIN = 5
MINUTOS_BLOQUEO_LOGIN = 15
HORAS_VIGENCIA_TOKEN_RECUPERACION = 1
MINUTOS_ENTRE_BARRIDOS_ALERTAS = 10
ITEMS_POR_PAGINA = 15


def _leer_o_crear_secret_key() -> str:
    desde_entorno = os.environ.get("SITRADO_SECRET_KEY")
    if desde_entorno:
        return desde_entorno
    os.makedirs(INSTANCE_DIR, exist_ok=True)
    ruta = os.path.join(INSTANCE_DIR, "secret_key")
    if os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as fh:
            valor = fh.read().strip()
            if valor:
                return valor
    valor = secrets.token_hex(32)
    descriptor = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as fh:
        fh.write(valor)
    return valor


def _env_bool(nombre: str, defecto: bool) -> bool:
    valor = os.environ.get(nombre)
    if valor is None:
        return defecto
    return valor.strip().lower() in ("1", "true", "si", "sí", "yes", "on")


def configuracion_base() -> dict:
    return {
        "SECRET_KEY": _leer_o_crear_secret_key(),
        "SQLALCHEMY_DATABASE_URI": os.environ.get(
            "DATABASE_URL",
            "mysql+pymysql://sitrado:sitrado@127.0.0.1:3306/sitrado?charset=utf8mb4",
        ),
        "SQLALCHEMY_ENGINE_OPTIONS": {
            "pool_pre_ping": True,
            "pool_recycle": 280,
        },
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "UPLOAD_FOLDER": UPLOAD_DIR,
        "MAX_CONTENT_LENGTH": MAX_UPLOAD_MB * 1024 * 1024,
        "ALLOWED_EXTENSIONS": {"pdf", "png", "jpg", "jpeg", "docx"},
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": _env_bool("SITRADO_COOKIE_SECURE", False),
        "REMEMBER_COOKIE_HTTPONLY": True,
        "REMEMBER_COOKIE_SECURE": _env_bool("SITRADO_COOKIE_SECURE", False),
        "PERMANENT_SESSION_LIFETIME": timedelta(hours=8),
        "WTF_CSRF_TIME_LIMIT": None,
        # Modo demostración: muestra en pantalla los correos simulados
        # (p. ej. el enlace de recuperación) porque no hay servidor SMTP.
        "SITRADO_MODO_DEMO": _env_bool("SITRADO_MODO_DEMO", True),
        "SITRADO_ENTIDAD": os.environ.get(
            "SITRADO_ENTIDAD", "Municipalidad Distrital de San Miguel"
        ),
        "SITRADO_REGION": os.environ.get("SITRADO_REGION", "San Román — Puno"),
        "SITRADO_ALERTAS_AUTOMATICAS": True,
    }
