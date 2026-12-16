"""Máquina de estados del expediente y reglas de negocio del trámite documentario.

Cada acción declara qué roles la pueden ejecutar, desde qué estados y hacia
qué estado lleva el expediente. Las vistas solo traducen formularios HTTP a
llamadas de este módulo, de modo que las reglas se prueban de forma aislada.
"""
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Dict, FrozenSet, List, Optional

from sqlalchemy import func

from sitrado.config import PLAZO_SUBSANACION_DIAS_HABILES
from sitrado.extensions import db
from sitrado.models import (
    ESTADOS_ABIERTOS,
    TRANSICIONES_VALIDAS,
    DocumentoAdjunto,
    Expediente,
    Movimiento,
    Oficina,
    TipoProcedimiento,
    Usuario,
)
from sitrado.security import puede_operar_expediente, validar_dni, validar_email, validar_telefono
from sitrado.services.archivos import ArchivoInvalido, guardar_archivo, validar_archivo
from sitrado.services.auditoria import registrar_bitacora
from sitrado.services.notificaciones import (
    crear_notificacion,
    notificar_oficina,
    notificar_solicitante,
)
from sitrado.services.plazos import calcular_fecha_limite, dias_habiles_entre

CODIGO_MESA_PARTES = "OF-MPV"
MAX_ADJUNTOS = 5


class ErrorFlujo(Exception):
    """Violación de una regla de negocio; el mensaje se muestra al usuario."""


@dataclass(frozen=True)
class DefinicionAccion:
    clave: str
    etiqueta: str
    roles: FrozenSet[str]
    desde: FrozenSet[str]
    hacia: Optional[str]
    requiere_proveido: bool = True
    icono: str = "bi-arrow-right"
    estilo: str = "primary"
    tipo_adjunto: Optional[str] = None
    descripcion: str = ""
    campos: tuple = field(default_factory=tuple)


ACCIONES: Dict[str, DefinicionAccion] = {
    "derivar": DefinicionAccion(
        "derivar", "Derivar", frozenset({"administrador", "mesa_partes", "jefe_oficina"}),
        frozenset({"registrado", "en_tramite", "subsanado"}), "en_tramite",
        icono="bi-send", estilo="primary", tipo_adjunto="informe",
        descripcion="Envía el expediente a otra oficina con un proveído.", campos=("oficina",),
    ),
    "asignar": DefinicionAccion(
        "asignar", "Asignar servidor", frozenset({"administrador", "jefe_oficina"}),
        frozenset({"registrado", "en_tramite", "subsanado"}), None, requiere_proveido=False,
        icono="bi-person-check", estilo="info",
        descripcion="Designa al servidor responsable de la atención técnica.", campos=("servidor",),
    ),
    "observar": DefinicionAccion(
        "observar", "Observar", frozenset({"administrador", "mesa_partes", "jefe_oficina", "servidor"}),
        frozenset({"registrado", "en_tramite", "subsanado"}), "observado",
        icono="bi-exclamation-triangle", estilo="warning",
        descripcion=f"Solicita subsanación al administrado ({PLAZO_SUBSANACION_DIAS_HABILES} días hábiles).",
    ),
    "subsanar": DefinicionAccion(
        "subsanar", "Subsanar", frozenset({"ciudadano", "mesa_partes", "administrador"}),
        frozenset({"observado"}), "subsanado", icono="bi-arrow-repeat", estilo="secondary",
        tipo_adjunto="subsanacion", descripcion="Levanta la observación adjuntando lo solicitado (se admite mientras no se archive).",
    ),
    "atender": DefinicionAccion(
        "atender", "Atender", frozenset({"administrador", "jefe_oficina", "servidor"}),
        frozenset({"en_tramite", "subsanado"}), "atendido", icono="bi-check2-circle",
        estilo="success", tipo_adjunto="respuesta",
        descripcion="Emite la respuesta o resolución final al administrado.",
    ),
    "archivar": DefinicionAccion(
        "archivar", "Archivar", frozenset({"administrador", "jefe_oficina", "mesa_partes"}),
        frozenset({"atendido", "observado"}), "archivado", requiere_proveido=False,
        icono="bi-archive", estilo="dark",
        descripcion="Cierra el expediente y lo remite al archivo central.",
    ),
    "anular": DefinicionAccion(
        "anular", "Anular", frozenset({"administrador", "mesa_partes"}),
        frozenset(ESTADOS_ABIERTOS), "anulado", icono="bi-x-octagon", estilo="danger",
        descripcion="Baja lógica del expediente indicando el motivo.",
    ),
}

# Consistencia: toda acción con estado destino debe estar permitida por la máquina de estados.
for _acc in ACCIONES.values():
    for _origen in _acc.desde:
        assert _acc.hacia is None or _acc.hacia in TRANSICIONES_VALIDAS[_origen], (_acc.clave, _origen)


# ---------------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------------
def generar_codigo_expediente(anio: Optional[int] = None) -> str:
    anio = anio or datetime.now().year
    prefijo = f"EXP-{anio}-"
    ultimo = db.session.query(func.max(Expediente.codigo)).filter(
        Expediente.codigo.like(f"{prefijo}%")
    ).scalar()
    correlativo = int(ultimo.rsplit("-", 1)[1]) + 1 if ultimo else 1
    return f"{prefijo}{correlativo:05d}"


def oficina_mesa_partes() -> Optional[Oficina]:
    return Oficina.query.filter_by(codigo=CODIGO_MESA_PARTES, activo=True).first()


def _archivos_validos(archivos) -> list:
    presentes = [f for f in (archivos or []) if f and f.filename]
    if len(presentes) > MAX_ADJUNTOS:
        raise ErrorFlujo(f"Puede adjuntar como máximo {MAX_ADJUNTOS} archivos por operación.")
    for archivo in presentes:
        try:
            validar_archivo(archivo)
        except ArchivoInvalido as exc:
            raise ErrorFlujo(str(exc)) from exc
    return presentes


def _guardar_adjuntos(exp, mov, archivos, tipo_documento, usuario) -> int:
    for archivo in archivos:
        meta = guardar_archivo(archivo)
        db.session.add(
            DocumentoAdjunto(
                expediente_id=exp.id,
                movimiento_id=mov.id,
                tipo_documento=tipo_documento,
                subido_por_id=usuario.id,
                **meta,
            )
        )
    return len(archivos)


def _nuevo_movimiento(exp, usuario, accion, proveido, estado_anterior, destino_id=None, origen_id=None):
    mov = Movimiento(
        expediente_id=exp.id,
        oficina_origen_id=origen_id or exp.oficina_actual_id,
        oficina_destino_id=destino_id or exp.oficina_actual_id,
        usuario_id=usuario.id,
        accion=accion,
        proveido=proveido,
        estado_anterior=estado_anterior,
        estado_nuevo=exp.estado,
        fecha_movimiento=datetime.now(),
    )
    db.session.add(mov)
    db.session.flush()
    return mov


# ---------------------------------------------------------------------------
# Registro de expedientes (mesa de partes virtual y presencial)
# ---------------------------------------------------------------------------
def _datos_solicitante(usuario: Usuario, datos: dict) -> dict:
    if usuario.rol == "ciudadano":
        return {
            "modalidad": "virtual",
            "solicitante_id": usuario.id,
            "solicitante_dni": usuario.dni,
            "solicitante_nombre": usuario.nombre_completo,
            "solicitante_email": usuario.email,
            "solicitante_telefono": usuario.telefono,
        }
    dni = (datos.get("solicitante_dni") or "").strip()
    email = (datos.get("solicitante_email") or "").strip().lower()
    telefono = (datos.get("solicitante_telefono") or "").strip()
    nombre = " ".join((datos.get("solicitante_nombre") or "").split())
    if not validar_dni(dni):
        raise ErrorFlujo("El DNI del solicitante debe tener exactamente 8 dígitos numéricos.")
    if len(nombre) < 5:
        raise ErrorFlujo("Ingrese el nombre completo del solicitante.")
    if email and not validar_email(email):
        raise ErrorFlujo("El correo electrónico del solicitante no tiene un formato válido.")
    if not validar_telefono(telefono):
        raise ErrorFlujo("El celular debe tener 9 dígitos y empezar con 9.")
    modalidad = datos.get("modalidad") if datos.get("modalidad") in ("virtual", "presencial") else "presencial"
    cuenta = Usuario.query.filter_by(dni=dni, rol="ciudadano").first()
    return {
        "modalidad": modalidad,
        "solicitante_id": cuenta.id if cuenta else None,
        "solicitante_dni": dni,
        "solicitante_nombre": nombre,
        "solicitante_email": email,
        "solicitante_telefono": telefono,
    }


def _validar_contenido(datos: dict, tupa_actual_id: Optional[int] = None) -> tuple:
    tupa_id = datos.get("tipo_procedimiento_id")
    tupa = db.session.get(TipoProcedimiento, int(tupa_id)) if str(tupa_id or "").isdigit() else None
    if not tupa or (not tupa.activo and tupa.id != tupa_actual_id):
        raise ErrorFlujo("Seleccione un procedimiento TUPA vigente.")
    asunto = " ".join((datos.get("asunto") or "").split())
    descripcion = (datos.get("descripcion") or "").strip()
    if len(asunto) < 10:
        raise ErrorFlujo("El asunto debe describir el trámite en al menos 10 caracteres.")
    if len(asunto) > 240:
        raise ErrorFlujo("El asunto no debe superar los 240 caracteres.")
    if len(descripcion) < 15:
        raise ErrorFlujo("Detalle la solicitud en la descripción (mínimo 15 caracteres).")
    try:
        folios = int(datos.get("folios") or 1)
    except (TypeError, ValueError) as exc:
        raise ErrorFlujo("El número de folios debe ser un número entero.") from exc
    if not 1 <= folios <= 2000:
        raise ErrorFlujo("El número de folios debe estar entre 1 y 2000.")
    return tupa, asunto, descripcion, folios


def registrar_expediente(usuario: Usuario, datos: dict, archivos=None) -> Expediente:
    if usuario.rol not in ("administrador", "mesa_partes", "ciudadano"):
        raise ErrorFlujo("Su rol no permite registrar expedientes.")
    tupa, asunto, descripcion, folios = _validar_contenido(datos)
    solicitante = _datos_solicitante(usuario, datos)
    adjuntos = _archivos_validos(archivos)
    if solicitante["modalidad"] == "virtual" and not adjuntos:
        raise ErrorFlujo("Las solicitudes virtuales requieren adjuntar al menos un documento.")

    mesa = oficina_mesa_partes()
    derivar_directo = usuario.rol in ("administrador", "mesa_partes") and bool(datos.get("derivar_directo"))
    oficina_inicial = tupa.oficina_destino if (derivar_directo or not mesa) else mesa
    estado_inicial = "en_tramite" if oficina_inicial.id != (mesa.id if mesa else None) else "registrado"
    ahora = datetime.now()

    exp = Expediente(
        codigo=generar_codigo_expediente(ahora.year),
        tipo_procedimiento_id=tupa.id,
        asunto=asunto,
        descripcion=descripcion,
        folios=folios,
        estado=estado_inicial,
        oficina_actual_id=oficina_inicial.id,
        registrado_por_id=usuario.id,
        fecha_registro=ahora,
        fecha_limite=calcular_fecha_limite(ahora.date(), tupa.plazo_dias_habiles),
        **solicitante,
    )
    db.session.add(exp)
    db.session.flush()

    proveido = (
        f"Ingreso por modalidad {exp.modalidad}. {tupa.codigo}: {tupa.plazo_dias_habiles} días hábiles."
        + (f" Derivado directamente a {oficina_inicial.sigla}." if derivar_directo else "")
    )
    mov = _nuevo_movimiento(
        exp, usuario, "registro", proveido, "", destino_id=oficina_inicial.id,
        origen_id=mesa.id if mesa else oficina_inicial.id,
    )
    _guardar_adjuntos(exp, mov, adjuntos, "solicitud", usuario)

    limite_txt = exp.fecha_limite.strftime("%d/%m/%Y")
    notificar_oficina(
        oficina_inicial.id, f"Nuevo expediente {exp.codigo}",
        f"{exp.asunto}. Fecha límite: {limite_txt}.", tipo="info",
        expediente_id=exp.id, excluir_id=usuario.id,
    )
    notificar_solicitante(
        exp, f"Expediente {exp.codigo} registrado",
        f"Su solicitud «{exp.asunto}» fue registrada. Fecha límite de atención: {limite_txt}.",
        tipo="exito",
    )
    registrar_bitacora("CREAR_EXPEDIENTE", "Expediente", exp.id, f"{exp.codigo} ({exp.modalidad}, {tupa.codigo})")
    db.session.commit()
    return exp


def editar_expediente(exp: Expediente, usuario: Usuario, datos: dict) -> Expediente:
    if usuario.rol not in ("administrador", "mesa_partes"):
        raise ErrorFlujo("Solo Mesa de Partes o el Administrador pueden editar expedientes.")
    if not exp.esta_abierto:
        raise ErrorFlujo("No se puede editar un expediente cerrado.")
    tupa, asunto, descripcion, folios = _validar_contenido(datos, exp.tipo_procedimiento_id)
    cambios = []
    if tupa.id != exp.tipo_procedimiento_id:
        cambios.append(f"TUPA {exp.tipo_procedimiento.codigo}→{tupa.codigo}")
        exp.tipo_procedimiento_id = tupa.id
        exp.fecha_limite = calcular_fecha_limite(exp.fecha_registro.date(), tupa.plazo_dias_habiles)
        exp.nivel_alerta = ""
    if asunto != exp.asunto:
        cambios.append("asunto")
    if descripcion != exp.descripcion:
        cambios.append("descripción")
    if folios != exp.folios:
        cambios.append(f"folios {exp.folios}→{folios}")
    exp.asunto, exp.descripcion, exp.folios = asunto, descripcion, folios
    registrar_bitacora(
        "EDITAR_EXPEDIENTE", "Expediente", exp.id,
        f"{exp.codigo}: {', '.join(cambios) if cambios else 'sin cambios'}",
    )
    db.session.commit()
    return exp


# ---------------------------------------------------------------------------
# Acciones del flujo
# ---------------------------------------------------------------------------
def acciones_disponibles(exp: Expediente, usuario: Usuario) -> List[DefinicionAccion]:
    if not exp.activo or not puede_operar_expediente(exp, usuario):
        return []
    return [
        acc for acc in ACCIONES.values()
        if usuario.rol in acc.roles and exp.estado in acc.desde
    ]


def fecha_limite_subsanacion(exp: Expediente) -> Optional[date]:
    if exp.estado != "observado" or not exp.fecha_observacion:
        return None
    return calcular_fecha_limite(exp.fecha_observacion.date(), PLAZO_SUBSANACION_DIAS_HABILES)


def _accion_derivar(exp, usuario, datos, archivos):
    destino_id = datos.get("oficina_destino_id")
    destino = db.session.get(Oficina, int(destino_id)) if str(destino_id or "").isdigit() else None
    if not destino or not destino.activo:
        raise ErrorFlujo("Seleccione una oficina de destino activa.")
    if destino.id == exp.oficina_actual_id:
        raise ErrorFlujo("El expediente ya se encuentra en esa oficina.")
    origen_id, anterior = exp.oficina_actual_id, exp.estado
    exp.oficina_actual_id, exp.servidor_asignado_id, exp.estado = destino.id, None, "en_tramite"
    exp.nivel_alerta = ""  # la nueva oficina debe recibir sus propias alertas de plazo
    mov = _nuevo_movimiento(exp, usuario, "derivacion", datos["proveido"], anterior,
                            destino_id=destino.id, origen_id=origen_id)
    _guardar_adjuntos(exp, mov, archivos, "informe", usuario)
    notificar_oficina(destino.id, f"Expediente derivado: {exp.codigo}",
                      f"Proveído: {datos['proveido']}", expediente_id=exp.id, excluir_id=usuario.id)
    registrar_bitacora("DERIVAR_EXPEDIENTE", "Expediente", exp.id, f"{exp.codigo} → {destino.sigla}")
    return f"Expediente derivado a {destino.nombre}."


def _accion_asignar(exp, usuario, datos, archivos):
    serv_id = datos.get("servidor_id")
    serv = db.session.get(Usuario, int(serv_id)) if str(serv_id or "").isdigit() else None
    if (not serv or not serv.activo or serv.rol not in ("servidor", "jefe_oficina")
            or serv.oficina_id != exp.oficina_actual_id):
        raise ErrorFlujo("Seleccione un servidor activo de la oficina donde está el expediente.")
    anterior = exp.estado
    exp.servidor_asignado_id = serv.id
    if exp.estado == "registrado":
        exp.estado = "en_tramite"
    proveido = datos["proveido"] or f"Asignado a {serv.nombre_completo} para atención técnica."
    _nuevo_movimiento(exp, usuario, "asignacion", proveido, anterior)
    crear_notificacion(serv.id, f"Expediente asignado: {exp.codigo}",
                       f"Se le asignó el expediente {exp.codigo}: {exp.asunto}.", expediente_id=exp.id)
    registrar_bitacora("ASIGNAR_SERVIDOR", "Expediente", exp.id, f"{exp.codigo} → {serv.nombre_completo}")
    return f"Expediente asignado a {serv.nombre_completo}."


def _accion_observar(exp, usuario, datos, archivos):
    anterior = exp.estado
    exp.estado, exp.observacion_actual, exp.fecha_observacion = "observado", datos["proveido"], datetime.now()
    _nuevo_movimiento(exp, usuario, "observacion", datos["proveido"], anterior)
    plazo = fecha_limite_subsanacion(exp).strftime("%d/%m/%Y")
    notificar_solicitante(exp, f"Expediente {exp.codigo} observado",
                          f"Se requiere subsanación hasta el {plazo}: {datos['proveido']}", tipo="alerta")
    registrar_bitacora("OBSERVAR_EXPEDIENTE", "Expediente", exp.id, f"{exp.codigo}: {datos['proveido'][:120]}")
    return f"Observación registrada. El administrado tiene plazo para subsanar hasta el {plazo}."


def _accion_subsanar(exp, usuario, datos, archivos):
    anterior = exp.estado
    # El plazo de atención se suspende mientras el expediente está observado (Ley N.° 27444).
    if exp.fecha_observacion:
        suspendidos = dias_habiles_entre(exp.fecha_observacion.date(), date.today())
        if suspendidos:
            exp.fecha_limite = calcular_fecha_limite(exp.fecha_limite, suspendidos)
            exp.nivel_alerta = ""
    exp.estado, exp.observacion_actual, exp.fecha_observacion = "subsanado", "", None
    mov = _nuevo_movimiento(exp, usuario, "subsanacion", datos["proveido"], anterior)
    _guardar_adjuntos(exp, mov, archivos, "subsanacion", usuario)
    notificar_oficina(exp.oficina_actual_id, f"Subsanación recibida: {exp.codigo}",
                      f"Sustento: {datos['proveido']}", expediente_id=exp.id, excluir_id=usuario.id)
    if exp.servidor_asignado_id:
        crear_notificacion(exp.servidor_asignado_id, f"Subsanación recibida: {exp.codigo}",
                           datos["proveido"], expediente_id=exp.id)
    registrar_bitacora("SUBSANAR_EXPEDIENTE", "Expediente", exp.id, exp.codigo)
    return "Subsanación registrada. La oficina continuará con la evaluación."


def _accion_atender(exp, usuario, datos, archivos):
    anterior = exp.estado
    exp.estado, exp.respuesta_final, exp.fecha_cierre = "atendido", datos["proveido"], datetime.now()
    mov = _nuevo_movimiento(exp, usuario, "atencion", datos["proveido"], anterior)
    _guardar_adjuntos(exp, mov, archivos, "respuesta", usuario)
    notificar_solicitante(exp, f"Expediente {exp.codigo} atendido",
                          f"Respuesta emitida: {datos['proveido']}", tipo="exito")
    registrar_bitacora("ATENDER_EXPEDIENTE", "Expediente", exp.id, exp.codigo)
    return "Expediente atendido: la respuesta fue notificada al administrado."


def _accion_archivar(exp, usuario, datos, archivos):
    if exp.estado == "observado":
        limite = fecha_limite_subsanacion(exp)
        if limite and date.today() <= limite:
            raise ErrorFlujo(
                f"El administrado aún puede subsanar hasta el {limite.strftime('%d/%m/%Y')}; "
                "no se puede archivar antes de ese plazo."
            )
    anterior = exp.estado
    exp.estado = "archivado"
    exp.fecha_cierre = exp.fecha_cierre or datetime.now()
    proveido = datos["proveido"] or (
        "Archivado por no subsanar dentro del plazo." if anterior == "observado"
        else "Expediente concluido y remitido al archivo central."
    )
    _nuevo_movimiento(exp, usuario, "archivo", proveido, anterior)
    if anterior == "observado":
        notificar_solicitante(exp, f"Expediente {exp.codigo} archivado", proveido, tipo="alerta")
    registrar_bitacora("ARCHIVAR_EXPEDIENTE", "Expediente", exp.id, exp.codigo)
    return "Expediente archivado correctamente."


def _accion_anular(exp, usuario, datos, archivos):
    anterior = exp.estado
    exp.estado, exp.fecha_cierre = "anulado", datetime.now()
    _nuevo_movimiento(exp, usuario, "anulacion", datos["proveido"], anterior)
    notificar_solicitante(exp, f"Expediente {exp.codigo} anulado", f"Motivo: {datos['proveido']}", tipo="alerta")
    registrar_bitacora("ANULAR_EXPEDIENTE", "Expediente", exp.id, f"{exp.codigo}: {datos['proveido'][:120]}")
    return "Expediente anulado (baja lógica registrada en el historial)."


_MANEJADORES: Dict[str, Callable] = {
    "derivar": _accion_derivar,
    "asignar": _accion_asignar,
    "observar": _accion_observar,
    "subsanar": _accion_subsanar,
    "atender": _accion_atender,
    "archivar": _accion_archivar,
    "anular": _accion_anular,
}


def ejecutar_accion(exp: Expediente, usuario: Usuario, clave: str, datos: dict, archivos=None) -> str:
    """Valida y ejecuta una acción del flujo; devuelve el mensaje de confirmación."""
    definicion = ACCIONES.get(clave)
    if definicion is None:
        raise ErrorFlujo("Acción no reconocida.")
    if not exp.activo:
        raise ErrorFlujo("El expediente no está disponible.")
    if usuario.rol not in definicion.roles:
        raise ErrorFlujo(f"Su rol no permite la acción «{definicion.etiqueta}».")
    if not puede_operar_expediente(exp, usuario):
        raise ErrorFlujo("El expediente no se encuentra en su bandeja; no puede operarlo.")
    if exp.estado not in definicion.desde:
        raise ErrorFlujo(
            f"No es posible «{definicion.etiqueta.lower()}» un expediente en estado {exp.estado_label}."
        )
    proveido = " ".join((datos.get("proveido") or "").split())
    if definicion.requiere_proveido and len(proveido) < 5:
        raise ErrorFlujo("Ingrese el proveído o sustento de la acción (mínimo 5 caracteres).")
    adjuntos = _archivos_validos(archivos) if definicion.tipo_adjunto else []
    mensaje = _MANEJADORES[clave](exp, usuario, {**datos, "proveido": proveido}, adjuntos)
    db.session.commit()
    return mensaje
