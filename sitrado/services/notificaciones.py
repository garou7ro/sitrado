"""Notificaciones internas, correo simulado y barrido de alertas de plazo."""
from datetime import date, datetime, timedelta

from flask import current_app

from sitrado.config import DIAS_ALERTA_POR_VENCER, MINUTOS_ENTRE_BARRIDOS_ALERTAS
from sitrado.extensions import db
from sitrado.models import (
    ESTADOS_ABIERTOS,
    CorreoSimulado,
    Expediente,
    Notificacion,
    Usuario,
)


def crear_notificacion(usuario_id, titulo, mensaje, tipo="info", expediente_id=None):
    if not usuario_id:
        return None
    noti = Notificacion(
        usuario_id=usuario_id,
        expediente_id=expediente_id,
        titulo=titulo[:160],
        mensaje=mensaje,
        tipo=tipo,
    )
    db.session.add(noti)
    return noti


def notificar_oficina(oficina_id, titulo, mensaje, tipo="info", expediente_id=None, excluir_id=None):
    destinatarios = Usuario.query.filter(
        Usuario.oficina_id == oficina_id,
        Usuario.activo.is_(True),
        Usuario.rol.in_(["jefe_oficina", "servidor", "mesa_partes"]),
    ).all()
    for usuario in destinatarios:
        if usuario.id != excluir_id:
            crear_notificacion(usuario.id, titulo, mensaje, tipo=tipo, expediente_id=expediente_id)


def enviar_correo(destinatario: str, asunto: str, cuerpo: str, enlace: str = "") -> CorreoSimulado:
    """Registra el correo en la bandeja de salida simulada (no se usa SMTP real)."""
    correo = CorreoSimulado(
        destinatario=(destinatario or "").lower(),
        asunto=asunto[:200],
        cuerpo=cuerpo,
        enlace=enlace[:400],
    )
    db.session.add(correo)
    return correo


def notificar_solicitante(exp: Expediente, titulo: str, mensaje: str, tipo: str = "info"):
    """Avisa al administrado por notificación interna y por correo (simulado)."""
    if exp.solicitante_id:
        crear_notificacion(exp.solicitante_id, titulo, mensaje, tipo=tipo, expediente_id=exp.id)
    if exp.solicitante_email:
        enviar_correo(
            exp.solicitante_email,
            f"[SITRADO] {titulo}",
            f"Estimado(a) {exp.solicitante_nombre}:\n\n{mensaje}\n\n"
            f"Puede consultar el estado de su trámite con el código {exp.codigo}.",
        )


def generar_alertas_plazo(hoy: date = None) -> int:
    """Crea alertas de 'por vencer' y 'vencido' una sola vez por nivel y expediente.

    Notifica a la oficina donde se encuentra el expediente y al servidor asignado.
    Devuelve la cantidad de expedientes que cambiaron de nivel de alerta.
    """
    hoy = hoy or date.today()
    limite_por_vencer = hoy + timedelta(days=DIAS_ALERTA_POR_VENCER)
    candidatos = Expediente.query.filter(
        Expediente.activo.is_(True),
        Expediente.estado.in_(ESTADOS_ABIERTOS),
        Expediente.fecha_limite <= limite_por_vencer,
    ).all()
    cambios = 0
    for exp in candidatos:
        nivel = "vencido" if exp.fecha_limite < hoy else "por_vencer"
        if exp.nivel_alerta == nivel:
            continue
        exp.nivel_alerta = nivel
        cambios += 1
        fecha_txt = exp.fecha_limite.strftime("%d/%m/%Y")
        if nivel == "vencido":
            titulo = f"Plazo vencido: {exp.codigo}"
            mensaje = f"El expediente {exp.codigo} superó su fecha límite ({fecha_txt})."
        else:
            titulo = f"Plazo por vencer: {exp.codigo}"
            mensaje = f"El expediente {exp.codigo} vence el {fecha_txt}. Priorice su atención."
        notificar_oficina(exp.oficina_actual_id, titulo, mensaje, tipo=nivel, expediente_id=exp.id)
        if exp.servidor_asignado_id and (
            not exp.servidor_asignado or exp.servidor_asignado.oficina_id != exp.oficina_actual_id
        ):
            crear_notificacion(exp.servidor_asignado_id, titulo, mensaje, tipo=nivel, expediente_id=exp.id)
    if cambios:
        db.session.commit()
    return cambios


def barrido_alertas_si_corresponde() -> None:
    """Ejecuta el barrido como máximo una vez cada N minutos por proceso."""
    if not current_app.config.get("SITRADO_ALERTAS_AUTOMATICAS", True):
        return
    ultimo = current_app.extensions.get("sitrado_ultimo_barrido")
    ahora = datetime.now()
    if ultimo and ahora - ultimo < timedelta(minutes=MINUTOS_ENTRE_BARRIDOS_ALERTAS):
        return
    current_app.extensions["sitrado_ultimo_barrido"] = ahora
    generar_alertas_plazo()
