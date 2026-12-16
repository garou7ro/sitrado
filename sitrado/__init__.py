"""SITRADO — Sistema Web de Trámite Documentario y Mesa de Partes Virtual.

Fábrica de la aplicación Flask: configuración, extensiones, blueprints,
manejadores de error, cabeceras de seguridad y comandos de consola.
"""
import os
from datetime import datetime

import click
from flask import Flask, render_template, request
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from sqlalchemy import event
from sqlalchemy.engine import Engine

from sitrado.config import configuracion_base
from sitrado.extensions import csrf, db, login_manager

__version__ = "2.0.0"


@event.listens_for(Engine, "connect")
def _activar_claves_foraneas_sqlite(dbapi_connection, _record):
    """SQLite no aplica las claves foráneas salvo que se active el PRAGMA."""
    if dbapi_connection.__class__.__module__.startswith("sqlite3"):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def _registrar_contexto(app):
    from sitrado.models import ESTADOS_ABIERTOS, ESTADOS_LABELS, Expediente, Notificacion
    from sitrado.security import filtrar_por_alcance

    app.jinja_env.filters["estado_txt"] = lambda codigo: ESTADOS_LABELS.get(codigo, codigo)

    @app.context_processor
    def inyectar_globales():
        ctx = {"ahora": datetime.now(), "version": __version__, "no_leidas": 0, "alertas_plazo": 0,
               "ultimas_notificaciones": []}
        if current_user.is_authenticated:
            base = Notificacion.query.filter_by(usuario_id=current_user.id)
            ctx["no_leidas"] = base.filter_by(leida=False).count()
            ctx["ultimas_notificaciones"] = base.order_by(Notificacion.fecha_creacion.desc()).limit(5).all()
            if current_user.es_interno:
                query = filtrar_por_alcance(
                    Expediente.query.filter(Expediente.activo.is_(True), Expediente.estado.in_(ESTADOS_ABIERTOS)),
                    current_user,
                )
                ctx["alertas_plazo"] = query.filter(Expediente.fecha_limite < datetime.now().date()).count()
        return ctx


def _registrar_errores(app):
    def pagina_error(codigo, titulo, mensaje):
        return render_template("errores/error.html", codigo=codigo, titulo=titulo, mensaje=mensaje), codigo

    app.register_error_handler(403, lambda e: pagina_error(403, "Acceso restringido", "No tiene permisos para ver este recurso."))
    app.register_error_handler(404, lambda e: pagina_error(404, "Página no encontrada", "El recurso solicitado no existe o fue dado de baja."))
    app.register_error_handler(413, lambda e: pagina_error(413, "Archivo demasiado grande", "Los adjuntos no deben superar los 10 MB por envío."))
    app.register_error_handler(CSRFError, lambda e: pagina_error(400, "Formulario expirado", "Recargue la página e intente nuevamente."))

    @app.errorhandler(500)
    def error_interno(_error):  # pragma: no cover - ruta de contingencia
        db.session.rollback()
        return pagina_error(500, "Error interno", "Ocurrió un problema inesperado. Intente nuevamente en unos minutos.")


def _registrar_comandos(app):
    @app.cli.command("seed")
    def seed_command():
        """Recrea la base de datos con datos ficticios de demostración."""
        from sitrado.demo import poblar_base_datos

        click.echo(f"Base de datos poblada: {poblar_base_datos()}")

    @app.cli.command("alertas")
    def alertas_command():
        """Genera las alertas de plazos por vencer y vencidos (para tareas programadas)."""
        from sitrado.services.notificaciones import generar_alertas_plazo

        click.echo(f"Expedientes con nueva alerta: {generar_alertas_plazo()}")


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(configuracion_base())
    if test_config:
        app.config.update(test_config)
    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    proxies = int(os.environ.get("SITRADO_PROXIES", "0") or 0)
    if proxies:  # detrás de un proxy inverso: IP real del cliente para bitácora y limitador
        from werkzeug.middleware.proxy_fix import ProxyFix

        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxies, x_proto=proxies)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)

    from sitrado.models import Usuario

    @login_manager.user_loader
    def cargar_usuario(identificador):
        uid, _, huella = str(identificador).partition(":")
        if not uid.isdigit():
            return None
        usuario = db.session.get(Usuario, int(uid))
        if not usuario or not usuario.activo or usuario.huella_sesion != huella:
            return None
        return usuario

    from sitrado.blueprints import TODOS
    from sitrado.security import aplicar_cabeceras_seguridad
    from sitrado.services.notificaciones import barrido_alertas_si_corresponde

    for blueprint in TODOS:
        app.register_blueprint(blueprint)

    @app.before_request
    def _antes_de_cada_peticion():
        if request.endpoint and request.endpoint != "static" and current_user.is_authenticated:
            barrido_alertas_si_corresponde()

    app.after_request(aplicar_cabeceras_seguridad)
    _registrar_contexto(app)
    _registrar_errores(app)
    _registrar_comandos(app)

    with app.app_context():
        db.create_all()
    return app
