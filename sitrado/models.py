"""Modelo relacional normalizado (3FN) de SITRADO.

Diez entidades con claves foráneas, restricciones CHECK/UNIQUE y baja lógica
(campo ``activo``). El estado del expediente se controla con una máquina de
estados explícita definida en ``TRANSICIONES_VALIDAS``.
"""
import hashlib
import secrets
from datetime import date, datetime

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from sitrado.config import DIAS_ALERTA_POR_VENCER
from sitrado.extensions import db

ROLES_VALIDOS = (
    ("administrador", "Administrador"),
    ("mesa_partes", "Mesa de Partes"),
    ("jefe_oficina", "Jefe de Oficina"),
    ("servidor", "Servidor Público"),
    ("ciudadano", "Ciudadano"),
)
ROLES_LABELS = dict(ROLES_VALIDOS)
ROLES_INTERNOS = ("administrador", "mesa_partes", "jefe_oficina", "servidor")

ESTADOS_EXPEDIENTE = (
    ("registrado", "Registrado"),
    ("en_tramite", "En trámite"),
    ("observado", "Observado"),
    ("subsanado", "Subsanado"),
    ("atendido", "Atendido"),
    ("archivado", "Archivado"),
    ("anulado", "Anulado"),
)
ESTADOS_LABELS = dict(ESTADOS_EXPEDIENTE)
ESTADOS_ABIERTOS = ("registrado", "en_tramite", "observado", "subsanado")
ESTADOS_CERRADOS = ("atendido", "archivado", "anulado")
ESTADOS_RESUELTOS = ("atendido", "archivado")

TRANSICIONES_VALIDAS = {
    "registrado": {"en_tramite", "observado", "anulado"},
    "en_tramite": {"en_tramite", "observado", "atendido", "anulado"},
    "observado": {"subsanado", "archivado", "anulado"},
    "subsanado": {"en_tramite", "observado", "atendido", "anulado"},
    "atendido": {"archivado"},
    "archivado": set(),
    "anulado": set(),
}

MODALIDADES = (("virtual", "Virtual"), ("presencial", "Presencial"))

CALIFICACIONES_TUPA = (
    ("automatica", "Aprobación automática"),
    ("positivo", "Evaluación previa — silencio positivo"),
    ("negativo", "Evaluación previa — silencio negativo"),
)
CALIFICACIONES_LABELS = dict(CALIFICACIONES_TUPA)

ACCIONES_LABELS = {
    "registro": "Registro",
    "derivacion": "Derivación",
    "asignacion": "Asignación",
    "observacion": "Observación",
    "subsanacion": "Subsanación",
    "atencion": "Atención",
    "archivo": "Archivo",
    "anulacion": "Anulación",
    "edicion": "Edición",
}

TIPOS_DOCUMENTO_LABELS = {
    "solicitud": "Solicitud",
    "informe": "Informe",
    "subsanacion": "Subsanación",
    "respuesta": "Respuesta",
}


def _token_verificacion() -> str:
    return secrets.token_urlsafe(12)


class Oficina(db.Model):
    __tablename__ = "oficinas"

    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(20), unique=True, nullable=False)
    nombre = db.Column(db.String(140), nullable=False)
    sigla = db.Column(db.String(20), unique=True, nullable=False)
    descripcion = db.Column(db.Text, default="", nullable=False)
    activo = db.Column(db.Boolean, default=True, nullable=False)
    creado_en = db.Column(db.DateTime, default=datetime.now, nullable=False)

    usuarios = db.relationship("Usuario", back_populates="oficina", lazy="dynamic")

    def __repr__(self):
        return f"<Oficina {self.codigo}>"


class Usuario(UserMixin, db.Model):
    __tablename__ = "usuarios"
    __table_args__ = (
        db.CheckConstraint(
            "rol IN ('administrador','mesa_partes','jefe_oficina','servidor','ciudadano')",
            name="ck_usuario_rol",
        ),
        db.CheckConstraint("length(dni) = 8", name="ck_usuario_dni"),
        db.CheckConstraint("intentos_fallidos >= 0", name="ck_usuario_intentos"),
    )

    id = db.Column(db.Integer, primary_key=True)
    dni = db.Column(db.String(8), unique=True, nullable=False, index=True)
    nombres = db.Column(db.String(100), nullable=False)
    apellidos = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(140), unique=True, nullable=False, index=True)
    telefono = db.Column(db.String(20), default="", nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    rol = db.Column(db.String(30), nullable=False, default="ciudadano")
    oficina_id = db.Column(
        db.Integer, db.ForeignKey("oficinas.id", ondelete="RESTRICT"), nullable=True
    )
    activo = db.Column(db.Boolean, default=True, nullable=False)
    intentos_fallidos = db.Column(db.Integer, default=0, nullable=False)
    bloqueado_hasta = db.Column(db.DateTime, nullable=True)
    ultimo_acceso = db.Column(db.DateTime, nullable=True)
    creado_en = db.Column(db.DateTime, default=datetime.now, nullable=False)

    oficina = db.relationship("Oficina", back_populates="usuarios")
    notificaciones = db.relationship(
        "Notificacion", back_populates="usuario", lazy="dynamic", cascade="all, delete-orphan"
    )

    @property
    def nombre_completo(self) -> str:
        return f"{self.nombres} {self.apellidos}".strip()

    @property
    def iniciales(self) -> str:
        partes = [self.nombres[:1], self.apellidos[:1]]
        return "".join(p for p in partes if p).upper() or "U"

    @property
    def rol_label(self) -> str:
        return ROLES_LABELS.get(self.rol, self.rol)

    @property
    def es_interno(self) -> bool:
        return self.rol in ROLES_INTERNOS

    @property
    def esta_bloqueado(self) -> bool:
        return bool(self.bloqueado_hasta and self.bloqueado_hasta > datetime.now())

    @property
    def huella_sesion(self) -> str:
        """Huella del hash actual: al cambiar la contraseña se invalidan las sesiones abiertas."""
        return hashlib.sha256(self.password_hash.encode()).hexdigest()[:12]

    def get_id(self) -> str:
        return f"{self.id}:{self.huella_sesion}"

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    def __repr__(self):
        return f"<Usuario {self.dni} ({self.rol})>"


class TipoProcedimiento(db.Model):
    __tablename__ = "tipos_procedimiento"
    __table_args__ = (
        db.CheckConstraint("plazo_dias_habiles BETWEEN 1 AND 90", name="ck_tupa_plazo"),
        db.CheckConstraint("costo_soles >= 0", name="ck_tupa_costo"),
        db.CheckConstraint(
            "calificacion IN ('automatica','positivo','negativo')", name="ck_tupa_calificacion"
        ),
    )

    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(20), unique=True, nullable=False)
    nombre = db.Column(db.String(180), nullable=False)
    descripcion = db.Column(db.Text, default="", nullable=False)
    plazo_dias_habiles = db.Column(db.Integer, nullable=False, default=5)
    costo_soles = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    calificacion = db.Column(db.String(20), nullable=False, default="positivo")
    requisitos = db.Column(db.Text, default="", nullable=False)
    oficina_destino_id = db.Column(
        db.Integer, db.ForeignKey("oficinas.id", ondelete="RESTRICT"), nullable=False
    )
    activo = db.Column(db.Boolean, default=True, nullable=False)

    oficina_destino = db.relationship("Oficina", foreign_keys=[oficina_destino_id])

    @property
    def calificacion_label(self) -> str:
        return CALIFICACIONES_LABELS.get(self.calificacion, self.calificacion)

    @property
    def requisitos_lista(self) -> list:
        return [r.strip(" .") for r in self.requisitos.split(";") if r.strip(" .")]

    def __repr__(self):
        return f"<TipoProcedimiento {self.codigo}>"


class Feriado(db.Model):
    """Días inhábiles (feriados nacionales y regionales) para el cómputo de plazos."""

    __tablename__ = "feriados"

    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.Date, unique=True, nullable=False, index=True)
    descripcion = db.Column(db.String(140), nullable=False)
    activo = db.Column(db.Boolean, default=True, nullable=False)


class Expediente(db.Model):
    __tablename__ = "expedientes"
    __table_args__ = (
        db.CheckConstraint("modalidad IN ('virtual','presencial')", name="ck_exp_modalidad"),
        db.CheckConstraint(
            "estado IN ('registrado','en_tramite','observado','subsanado',"
            "'atendido','archivado','anulado')",
            name="ck_exp_estado",
        ),
        db.CheckConstraint("folios BETWEEN 1 AND 2000", name="ck_exp_folios"),
        db.CheckConstraint("length(solicitante_dni) = 8", name="ck_exp_dni"),
    )

    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(25), unique=True, nullable=False, index=True)
    token_verificacion = db.Column(
        db.String(32), unique=True, nullable=False, default=_token_verificacion
    )
    modalidad = db.Column(db.String(20), nullable=False, default="virtual")
    solicitante_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    solicitante_dni = db.Column(db.String(8), nullable=False, index=True)
    solicitante_nombre = db.Column(db.String(200), nullable=False)
    solicitante_email = db.Column(db.String(140), default="", nullable=False)
    solicitante_telefono = db.Column(db.String(20), default="", nullable=False)
    tipo_procedimiento_id = db.Column(
        db.Integer, db.ForeignKey("tipos_procedimiento.id", ondelete="RESTRICT"), nullable=False
    )
    asunto = db.Column(db.String(240), nullable=False)
    descripcion = db.Column(db.Text, nullable=False)
    folios = db.Column(db.Integer, nullable=False, default=1)
    estado = db.Column(db.String(25), nullable=False, default="registrado", index=True)
    oficina_actual_id = db.Column(
        db.Integer, db.ForeignKey("oficinas.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    servidor_asignado_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    registrado_por_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    fecha_registro = db.Column(db.DateTime, default=datetime.now, nullable=False, index=True)
    fecha_limite = db.Column(db.Date, nullable=False)
    fecha_observacion = db.Column(db.DateTime, nullable=True)
    fecha_cierre = db.Column(db.DateTime, nullable=True)
    respuesta_final = db.Column(db.Text, default="", nullable=False)
    observacion_actual = db.Column(db.Text, default="", nullable=False)
    nivel_alerta = db.Column(db.String(20), default="", nullable=False)
    activo = db.Column(db.Boolean, default=True, nullable=False)

    solicitante = db.relationship("Usuario", foreign_keys=[solicitante_id])
    servidor_asignado = db.relationship("Usuario", foreign_keys=[servidor_asignado_id])
    registrado_por = db.relationship("Usuario", foreign_keys=[registrado_por_id])
    tipo_procedimiento = db.relationship("TipoProcedimiento", foreign_keys=[tipo_procedimiento_id])
    oficina_actual = db.relationship("Oficina", foreign_keys=[oficina_actual_id])
    movimientos = db.relationship(
        "Movimiento",
        back_populates="expediente",
        order_by="Movimiento.fecha_movimiento.asc()",
        cascade="all, delete-orphan",
    )
    documentos = db.relationship(
        "DocumentoAdjunto",
        back_populates="expediente",
        order_by="DocumentoAdjunto.fecha_subida.asc()",
        cascade="all, delete-orphan",
    )

    @property
    def estado_label(self) -> str:
        return ESTADOS_LABELS.get(self.estado, self.estado)

    @property
    def esta_abierto(self) -> bool:
        return self.estado in ESTADOS_ABIERTOS

    @property
    def dias_restantes(self) -> int:
        referencia = self.fecha_cierre.date() if self.fecha_cierre else date.today()
        return (self.fecha_limite - referencia).days

    @property
    def estado_plazo(self) -> str:
        if self.estado in ESTADOS_CERRADOS:
            if self.fecha_cierre and self.fecha_cierre.date() > self.fecha_limite:
                return "cerrado_fuera_plazo"
            return "cerrado_en_plazo"
        delta = (self.fecha_limite - date.today()).days
        if delta < 0:
            return "vencido"
        if delta <= DIAS_ALERTA_POR_VENCER:
            return "por_vencer"
        return "en_plazo"

    @property
    def estado_plazo_label(self) -> str:
        dias = self.dias_restantes
        etiquetas = {
            "vencido": f"Vencido hace {abs(dias)} d",
            "por_vencer": "Vence hoy" if dias == 0 else f"Vence en {dias} d",
            "en_plazo": f"En plazo · {dias} d",
            "cerrado_en_plazo": "Cerrado en plazo",
            "cerrado_fuera_plazo": "Cerrado fuera de plazo",
        }
        return etiquetas[self.estado_plazo]

    @property
    def progreso_pct(self) -> int:
        """Porcentaje de avance del flujo para la barra de progreso."""
        orden = {
            "registrado": 15,
            "en_tramite": 45,
            "observado": 55,
            "subsanado": 70,
            "atendido": 90,
            "archivado": 100,
            "anulado": 100,
        }
        return orden.get(self.estado, 0)

    @property
    def dias_atencion(self) -> float:
        fin = self.fecha_cierre or datetime.now()
        delta = (fin - self.fecha_registro).total_seconds() / 86400.0
        return max(round(delta, 1), 0.1)

    def __repr__(self):
        return f"<Expediente {self.codigo} ({self.estado})>"


class Movimiento(db.Model):
    __tablename__ = "movimientos"

    id = db.Column(db.Integer, primary_key=True)
    expediente_id = db.Column(
        db.Integer, db.ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    oficina_origen_id = db.Column(
        db.Integer, db.ForeignKey("oficinas.id", ondelete="RESTRICT"), nullable=True
    )
    oficina_destino_id = db.Column(
        db.Integer, db.ForeignKey("oficinas.id", ondelete="RESTRICT"), nullable=True
    )
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    accion = db.Column(db.String(30), nullable=False)
    proveido = db.Column(db.Text, default="", nullable=False)
    estado_anterior = db.Column(db.String(25), default="", nullable=False)
    estado_nuevo = db.Column(db.String(25), nullable=False)
    fecha_movimiento = db.Column(db.DateTime, default=datetime.now, nullable=False)

    expediente = db.relationship("Expediente", back_populates="movimientos")
    oficina_origen = db.relationship("Oficina", foreign_keys=[oficina_origen_id])
    oficina_destino = db.relationship("Oficina", foreign_keys=[oficina_destino_id])
    usuario = db.relationship("Usuario", foreign_keys=[usuario_id])
    documentos = db.relationship("DocumentoAdjunto", back_populates="movimiento")

    @property
    def accion_label(self) -> str:
        return ACCIONES_LABELS.get(self.accion, self.accion.capitalize())


class DocumentoAdjunto(db.Model):
    __tablename__ = "documentos_adjuntos"
    __table_args__ = (
        db.CheckConstraint("tamano_bytes >= 0", name="ck_doc_tamano"),
    )

    id = db.Column(db.Integer, primary_key=True)
    expediente_id = db.Column(
        db.Integer, db.ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    movimiento_id = db.Column(
        db.Integer, db.ForeignKey("movimientos.id", ondelete="SET NULL"), nullable=True
    )
    nombre_original = db.Column(db.String(220), nullable=False)
    nombre_archivo = db.Column(db.String(255), unique=True, nullable=False)
    tipo_documento = db.Column(db.String(30), nullable=False, default="solicitud")
    tamano_bytes = db.Column(db.Integer, nullable=False, default=0)
    sha256 = db.Column(db.String(64), default="", nullable=False)
    subido_por_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    fecha_subida = db.Column(db.DateTime, default=datetime.now, nullable=False)

    expediente = db.relationship("Expediente", back_populates="documentos")
    movimiento = db.relationship("Movimiento", back_populates="documentos")
    subido_por = db.relationship("Usuario", foreign_keys=[subido_por_id])

    @property
    def tipo_label(self) -> str:
        return TIPOS_DOCUMENTO_LABELS.get(self.tipo_documento, self.tipo_documento.capitalize())

    @property
    def extension(self) -> str:
        return self.nombre_archivo.rsplit(".", 1)[-1].lower()


class Notificacion(db.Model):
    __tablename__ = "notificaciones"

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    expediente_id = db.Column(
        db.Integer, db.ForeignKey("expedientes.id", ondelete="CASCADE"), nullable=True
    )
    titulo = db.Column(db.String(160), nullable=False)
    mensaje = db.Column(db.Text, nullable=False)
    tipo = db.Column(db.String(20), nullable=False, default="info")
    leida = db.Column(db.Boolean, default=False, nullable=False)
    fecha_creacion = db.Column(db.DateTime, default=datetime.now, nullable=False)

    usuario = db.relationship("Usuario", back_populates="notificaciones")
    expediente = db.relationship("Expediente", foreign_keys=[expediente_id])


class CorreoSimulado(db.Model):
    """Bandeja de salida simulada: sustituye al envío SMTP en el entorno de demostración."""

    __tablename__ = "correos_simulados"

    id = db.Column(db.Integer, primary_key=True)
    destinatario = db.Column(db.String(140), nullable=False, index=True)
    asunto = db.Column(db.String(200), nullable=False)
    cuerpo = db.Column(db.Text, nullable=False)
    enlace = db.Column(db.String(400), default="", nullable=False)
    fecha_envio = db.Column(db.DateTime, default=datetime.now, nullable=False)


class Bitacora(db.Model):
    __tablename__ = "bitacora"

    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(
        db.Integer, db.ForeignKey("usuarios.id", ondelete="SET NULL"), nullable=True
    )
    usuario_nombre = db.Column(db.String(160), nullable=False)
    rol = db.Column(db.String(30), nullable=False)
    accion = db.Column(db.String(60), nullable=False, index=True)
    entidad = db.Column(db.String(50), nullable=False)
    entidad_id = db.Column(db.Integer, nullable=True)
    detalle = db.Column(db.Text, default="", nullable=False)
    ip_origen = db.Column(db.String(50), default="127.0.0.1", nullable=False)
    fecha_hora = db.Column(db.DateTime, default=datetime.now, nullable=False, index=True)
