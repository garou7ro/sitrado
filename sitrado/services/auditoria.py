"""Bitácora de auditoría: quién hizo qué, sobre qué entidad, cuándo y desde dónde."""
from datetime import datetime

from flask import has_request_context, request
from flask_login import current_user

from sitrado.extensions import db
from sitrado.models import Bitacora


def registrar_bitacora(accion: str, entidad: str, entidad_id=None, detalle: str = "", usuario=None):
    """Agrega un registro a la sesión actual (lo confirma el commit del llamador)."""
    autor = usuario
    if autor is None and has_request_context() and current_user and current_user.is_authenticated:
        autor = current_user
    ip = (request.remote_addr or "127.0.0.1") if has_request_context() else "127.0.0.1"
    registro = Bitacora(
        usuario_id=autor.id if autor else None,
        usuario_nombre=autor.nombre_completo if autor else "Sistema / Público",
        rol=autor.rol if autor else "publico",
        accion=accion,
        entidad=entidad,
        entidad_id=entidad_id,
        detalle=(detalle or "")[:1000],
        ip_origen=ip[:50],
        fecha_hora=datetime.now(),
    )
    db.session.add(registro)
    return registro
