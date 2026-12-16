"""Carga de datos ficticios de demostración (ningún dato corresponde a personas reales).

Genera oficinas, procedimientos TUPA, feriados nacionales 2026-2027, usuarios de
los cinco roles y ~60 expedientes distribuidos en los últimos 90 días con un
historial de movimientos, adjuntos, notificaciones y bitácora coherentes.
"""
import hashlib
import io
import os
import random
import uuid
from datetime import date, datetime, timedelta

from flask import current_app
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

from sitrado.extensions import db
from sitrado.models import (
    Bitacora,
    DocumentoAdjunto,
    Expediente,
    Feriado,
    Movimiento,
    Oficina,
    TipoProcedimiento,
    Usuario,
)
from sitrado.services.notificaciones import crear_notificacion, generar_alertas_plazo
from sitrado.services.plazos import calcular_fecha_limite

PASSWORD_DEMO = "Sitrado2026*"
SEMILLA = 2026

OFICINAS = [
    ("OF-MPV", "Mesa de Partes y Atención al Ciudadano", "MPV", "Recepción, registro, orientación y entrega de cargos."),
    ("OF-GM", "Gerencia Municipal", "GM", "Dirección administrativa y acceso a la información pública."),
    ("OF-GIDU", "Gerencia de Infraestructura y Desarrollo Urbano", "GIDU", "Licencias de edificación, catastro y obras."),
    ("OF-GAT", "Gerencia de Administración Tributaria", "GAT", "Impuesto predial, arbitrios y constancias."),
    ("OF-SGDE", "Subgerencia de Desarrollo Económico y Licencias", "SGDE", "Licencias de funcionamiento y comercio."),
    ("OF-ORC", "Oficina de Registro Civil", "ORC", "Actas de nacimiento, matrimonio y defunción."),
    ("OF-OAJ", "Oficina de Asesoría Jurídica", "OAJ", "Opinión legal y recursos administrativos."),
]

TUPA = [
    ("TUPA-01", "Licencia de funcionamiento para establecimientos de riesgo bajo o medio", 4, "145.50", "positivo",
     "Formato de declaración jurada; Copia de DNI del representante; Croquis de ubicación; Pago del derecho de trámite", "SGDE"),
    ("TUPA-02", "Licencia de edificación — Modalidad A (vivienda unifamiliar)", 10, "280.00", "automatica",
     "Formulario Único de Edificación (FUE); Copia literal de dominio; Plano de ubicación y arquitectura; Pago del derecho", "GIDU"),
    ("TUPA-03", "Certificado de parámetros urbanísticos y edificatorios", 5, "68.00", "positivo",
     "Solicitud simple; Plano de ubicación del predio; Pago del derecho de trámite", "GIDU"),
    ("TUPA-04", "Constancia de no adeudo tributario (predial y arbitrios)", 3, "24.00", "automatica",
     "Solicitud simple; Copia de DNI del contribuyente; Pago del derecho de trámite", "GAT"),
    ("TUPA-05", "Fraccionamiento de deuda tributaria municipal", 7, "0.00", "positivo",
     "Solicitud de fraccionamiento; Copia de DNI; Pago de la cuota inicial", "GAT"),
    ("TUPA-06", "Copia certificada de acta de nacimiento, matrimonio o defunción", 2, "18.50", "automatica",
     "Datos del titular del acta; Copia de DNI del solicitante; Pago del derecho de trámite", "ORC"),
    ("TUPA-07", "Certificado de numeración municipal de predio", 5, "52.00", "positivo",
     "Solicitud simple; Copia literal o título de propiedad; Croquis de ubicación; Pago del derecho", "GIDU"),
    ("TUPA-08", "Acceso a la información pública (Ley N.° 27806)", 10, "0.00", "negativo",
     "Formulario de solicitud de acceso a la información; Indicación del medio de entrega", "GM"),
    ("TUPA-09", "Recurso administrativo de reconsideración", 15, "0.00", "negativo",
     "Escrito fundamentado firmado; Nueva prueba que sustente el recurso", "OAJ"),
    ("TUPA-10", "Autorización temporal de uso de la vía pública", 4, "42.00", "positivo",
     "Solicitud simple; Croquis del área a ocupar; Plan de seguridad y señalización; Pago del derecho", "SGDE"),
]

FERIADOS = {
    2026: [("01-01", "Año Nuevo"), ("04-02", "Jueves Santo"), ("04-03", "Viernes Santo"),
           ("05-01", "Día del Trabajo"), ("06-07", "Batalla de Arica y Día de la Bandera"),
           ("06-29", "San Pedro y San Pablo"), ("07-23", "Día de la Fuerza Aérea del Perú"),
           ("07-28", "Fiestas Patrias"), ("07-29", "Fiestas Patrias"), ("08-06", "Batalla de Junín"),
           ("08-30", "Santa Rosa de Lima"), ("10-08", "Combate de Angamos"), ("11-01", "Día de Todos los Santos"),
           ("12-08", "Inmaculada Concepción"), ("12-09", "Batalla de Ayacucho"), ("12-25", "Navidad")],
    2027: [("01-01", "Año Nuevo"), ("03-25", "Jueves Santo"), ("03-26", "Viernes Santo"),
           ("05-01", "Día del Trabajo"), ("06-07", "Batalla de Arica y Día de la Bandera"),
           ("06-29", "San Pedro y San Pablo"), ("07-23", "Día de la Fuerza Aérea del Perú"),
           ("07-28", "Fiestas Patrias"), ("07-29", "Fiestas Patrias"), ("08-06", "Batalla de Junín"),
           ("08-30", "Santa Rosa de Lima"), ("10-08", "Combate de Angamos"), ("11-01", "Día de Todos los Santos"),
           ("12-08", "Inmaculada Concepción"), ("12-09", "Batalla de Ayacucho"), ("12-25", "Navidad")],
}

# (dni, nombres, apellidos, correo, celular, rol, sigla de oficina)
USUARIOS = [
    ("70100001", "Carlos Alberto", "Quispe Mendoza", "admin@sitrado.test", "951100001", "administrador", "GM"),
    ("70100002", "Marisol", "Condori Mamani", "mesapartes@sitrado.test", "951100002", "mesa_partes", "MPV"),
    ("70100010", "Nilda Rocío", "Pacompía Arpasi", "mesapartes2@sitrado.test", "951100010", "mesa_partes", "MPV"),
    ("70100003", "Jorge Luis", "Apaza Flores", "jefe.gidu@sitrado.test", "951100003", "jefe_oficina", "GIDU"),
    ("70100004", "Rosa Elena", "Choquehuanca Díaz", "jefe.gat@sitrado.test", "951100004", "jefe_oficina", "GAT"),
    ("70100005", "Héctor Raúl", "Ticona Paredes", "jefe.sgde@sitrado.test", "951100005", "jefe_oficina", "SGDE"),
    ("70100006", "Patricia", "Ramos Ccama", "jefe.orc@sitrado.test", "951100006", "jefe_oficina", "ORC"),
    ("70100011", "Wilber Ángel", "Mamani Larico", "jefe.oaj@sitrado.test", "951100011", "jefe_oficina", "OAJ"),
    ("70100012", "Gladys", "Huanca Sucasaire", "jefe.gm@sitrado.test", "951100012", "jefe_oficina", "GM"),
    ("70100007", "Edwin Marco", "Pari Calcina", "servidor.gidu@sitrado.test", "951100007", "servidor", "GIDU"),
    ("70100013", "Yaneth", "Cruz Machaca", "servidor2.gidu@sitrado.test", "951100013", "servidor", "GIDU"),
    ("70100008", "Lucía Beatriz", "Vargas Huanca", "servidor.gat@sitrado.test", "951100008", "servidor", "GAT"),
    ("70100009", "Diego Armando", "Calsín Luque", "servidor.sgde@sitrado.test", "951100009", "servidor", "SGDE"),
    ("70100014", "Fredy", "Coaquira Ccallo", "servidor.oaj@sitrado.test", "951100014", "servidor", "OAJ"),
    ("45123678", "Elena Sofía", "Cárdenas Vilca", "ciudadano1@correo.test", "951200001", "ciudadano", None),
    ("46234789", "Mateo Andrés", "Yucra Cutipa", "ciudadano2@correo.test", "951200002", "ciudadano", None),
    ("47345890", "Valeria Milagros", "Lipa Coaquira", "ciudadano3@correo.test", "951200003", "ciudadano", None),
    ("48456901", "Rubén Darío", "Chambi Quispe", "ciudadano4@correo.test", "951200004", "ciudadano", None),
    ("49567012", "Karina Lizbeth", "Ayamamani Ticona", "ciudadano5@correo.test", "951200005", "ciudadano", None),
]

# Solicitantes presenciales sin cuenta en el sistema.
SOLICITANTES_SIN_CUENTA = [
    ("41020304", "Teodoro Huanca Apaza"), ("42030405", "Felicitas Mamani Choque"),
    ("43040506", "Asunta Ccori Pilco"), ("44050607", "Víctor Hugo Laura Condori"),
    ("40102030", "Comercial Los Andes E.I.R.L. (rep. Juan Pari)"),
]

ASUNTOS = {
    "TUPA-01": ["Licencia de funcionamiento para bodega en Jr. Los Incas", "Licencia para restaurante turístico en Av. Circunvalación",
                "Licencia para librería y bazar escolar", "Licencia para taller de mecánica ligera"],
    "TUPA-02": ["Licencia de edificación de vivienda unifamiliar Mz. C Lt. 12", "Ampliación de segundo nivel de vivienda"],
    "TUPA-03": ["Parámetros urbanísticos de lote comercial en Av. Independencia", "Parámetros para predio en Urb. La Capilla"],
    "TUPA-04": ["Constancia de no adeudo para trámite notarial", "Constancia de no adeudo de arbitrios 2026"],
    "TUPA-05": ["Fraccionamiento de impuesto predial 2025-2026", "Fraccionamiento de arbitrios de limpieza pública"],
    "TUPA-06": ["Copia certificada de acta de nacimiento", "Copia certificada de acta de matrimonio civil"],
    "TUPA-07": ["Certificado de numeración de predio en pasaje Túpac Amaru", "Numeración municipal de vivienda en Jr. Lampa"],
    "TUPA-08": ["Acceso a copia de ordenanza de zonificación", "Información sobre ejecución presupuestal de obras 2026"],
    "TUPA-09": ["Reconsideración contra multa administrativa N.° 0231", "Reconsideración contra denegatoria de licencia"],
    "TUPA-10": ["Autorización para feria artesanal dominical", "Uso temporal de vía para módulo informativo"],
}

OBSERVACIONES = [
    "Falta adjuntar copia literal de dominio con antigüedad no mayor a 30 días.",
    "El croquis de ubicación es ilegible; presentar uno con referencias claras.",
    "Se requiere la firma del profesional colegiado en la memoria descriptiva.",
    "Adjuntar el comprobante de pago del derecho de trámite.",
]


def _pdf_demo(titulo: str, subtitulo: str) -> bytes:
    """Documento de solicitud con formato de escrito dirigido a la entidad."""
    buffer = io.BytesIO()
    hoja = canvas.Canvas(buffer, pagesize=A4)
    hoja.setTitle(titulo)
    hoja.setFont("Helvetica-Bold", 13)
    hoja.drawCentredString(297, 770, "SOLICITUD")
    hoja.setFont("Helvetica", 11)
    hoja.drawString(72, 730, "SEÑOR ALCALDE DE LA MUNICIPALIDAD DISTRITAL DE SAN MIGUEL")
    hoja.drawString(72, 700, f"Asunto: {titulo[:80]}")
    hoja.drawString(72, 682, f"Referencia: {subtitulo[:80]}")
    texto = hoja.beginText(72, 645)
    texto.setLeading(16)
    for linea in ("Me dirijo a usted para solicitar la atención del procedimiento indicado,",
                  "para lo cual adjunto los requisitos establecidos en el TUPA vigente.",
                  "", "Por lo expuesto, ruego a usted acceder a mi solicitud.", "", "Atentamente,"):
        texto.textLine(linea)
    hoja.drawText(texto)
    hoja.line(72, 470, 260, 470)
    hoja.drawString(72, 455, "Firma del administrado")
    hoja.showPage()
    hoja.save()
    return buffer.getvalue()


def _guardar_adjunto(exp, mov, usuario, tipo, titulo, fecha):
    contenido = _pdf_demo(titulo, f"Expediente {exp.codigo}")
    nombre = f"{uuid.uuid4().hex}.pdf"
    with open(os.path.join(current_app.config["UPLOAD_FOLDER"], nombre), "wb") as fh:
        fh.write(contenido)
    db.session.add(DocumentoAdjunto(
        expediente_id=exp.id, movimiento_id=mov.id, nombre_original=f"{tipo.capitalize()}_{exp.codigo}.pdf",
        nombre_archivo=nombre, tipo_documento=tipo, tamano_bytes=len(contenido),
        sha256=hashlib.sha256(contenido).hexdigest(), subido_por_id=usuario.id if usuario else None,
        fecha_subida=fecha,
    ))


class _Simulador:
    """Reproduce el ciclo de vida de cada expediente con marcas de tiempo coherentes."""

    def __init__(self, rnd, oficinas, usuarios, feriados):
        self.rnd, self.of, self.us, self.feriados = rnd, oficinas, usuarios, feriados
        self.ahora = datetime.now().replace(second=0, microsecond=0)

    def _hora_laboral(self, base: datetime, horas: float) -> datetime:
        momento = (base + timedelta(hours=horas)).replace(second=0, microsecond=0)
        while momento.weekday() >= 5 or momento.date() in self.feriados:
            momento += timedelta(days=1)
        if momento.hour < 8:
            momento = momento.replace(hour=8 + self.rnd.randint(0, 2))
        elif momento.hour >= 17:
            momento = (momento + timedelta(days=1)).replace(hour=8 + self.rnd.randint(0, 3))
        return min(momento, self.ahora - timedelta(minutes=5))

    def mover(self, exp, usuario, accion, proveido, anterior, fecha, destino=None, origen=None):
        mov = Movimiento(
            expediente_id=exp.id, oficina_origen_id=(origen or exp.oficina_actual).id,
            oficina_destino_id=(destino or exp.oficina_actual).id, usuario_id=usuario.id, accion=accion,
            proveido=proveido, estado_anterior=anterior, estado_nuevo=exp.estado, fecha_movimiento=fecha,
        )
        db.session.add(mov)
        db.session.flush()
        db.session.add(Bitacora(
            usuario_id=usuario.id, usuario_nombre=usuario.nombre_completo, rol=usuario.rol,
            accion=f"{accion.upper()}_EXPEDIENTE" if accion != "registro" else "CREAR_EXPEDIENTE",
            entidad="Expediente", entidad_id=exp.id, detalle=f"{exp.codigo}: {proveido[:90]}",
            ip_origen=f"192.168.10.{20 + usuario.id}", fecha_hora=fecha,
        ))
        return mov

    def servidor_de(self, sigla):
        candidatos = [u for u in self.us.values() if u.rol == "servidor" and u.oficina and u.oficina.sigla == sigla]
        return self.rnd.choice(candidatos) if candidatos else self.jefe_de(sigla)

    def jefe_de(self, sigla):
        return next(u for u in self.us.values() if u.rol == "jefe_oficina" and u.oficina.sigla == sigla)


def _crear_catalogos():
    oficinas = {}
    for codigo, nombre, sigla, descripcion in OFICINAS:
        oficinas[sigla] = Oficina(codigo=codigo, nombre=nombre, sigla=sigla, descripcion=descripcion, activo=True)
        db.session.add(oficinas[sigla])
    db.session.flush()
    tupas = {}
    for codigo, nombre, plazo, costo, calif, requisitos, sigla in TUPA:
        tupas[codigo] = TipoProcedimiento(
            codigo=codigo, nombre=nombre, plazo_dias_habiles=plazo, costo_soles=costo, calificacion=calif,
            requisitos=requisitos, oficina_destino_id=oficinas[sigla].id, activo=True,
            descripcion=f"Procedimiento a cargo de {oficinas[sigla].nombre}.",
        )
        db.session.add(tupas[codigo])
    for anio, fechas in FERIADOS.items():
        for mes_dia, descripcion in fechas:
            db.session.add(Feriado(fecha=date.fromisoformat(f"{anio}-{mes_dia}"), descripcion=descripcion, activo=True))
    usuarios = {}
    for dni, nombres, apellidos, email, cel, rol, sigla in USUARIOS:
        usuario = Usuario(dni=dni, nombres=nombres, apellidos=apellidos, email=email, telefono=cel, rol=rol,
                          oficina_id=oficinas[sigla].id if sigla else None, activo=True,
                          creado_en=datetime.now() - timedelta(days=120))
        usuario.set_password(PASSWORD_DEMO)
        db.session.add(usuario)
        usuarios[email] = usuario
    db.session.flush()
    return oficinas, tupas, usuarios


def _estado_objetivo(rnd, dias_atras: int) -> str:
    if dias_atras <= 1:
        return rnd.choice(["registrado", "registrado", "en_tramite"])
    if dias_atras <= 12:
        return rnd.choices(["en_tramite", "observado", "subsanado", "atendido", "archivado"], [45, 14, 10, 21, 10])[0]
    return rnd.choices(["en_tramite", "observado", "atendido", "archivado", "anulado"], [9, 5, 40, 43, 3])[0]


def _simular_expediente(sim, exp, tupa, objetivo, registrador, ciudadano):
    rnd, mesa, destino = sim.rnd, sim.of["MPV"], tupa.oficina_destino
    t = exp.fecha_registro
    registro = sim.mover(exp, registrador, "registro", f"Ingreso por modalidad {exp.modalidad}. {tupa.codigo}: "
                         f"{tupa.plazo_dias_habiles} días hábiles.", "", t, destino=mesa, origen=mesa)
    if exp.modalidad == "virtual":
        _guardar_adjunto(exp, registro, registrador, "solicitud", f"Solicitud — {exp.asunto}", t)
    if objetivo == "registrado":
        return
    if objetivo == "anulado":
        exp.estado, exp.fecha_cierre = "anulado", sim._hora_laboral(t, 2)
        sim.mover(exp, sim.us["mesapartes@sitrado.test"], "anulacion",
                  "Anulado por duplicidad del ingreso presencial.", "registrado", exp.fecha_cierre)
        return
    t = sim._hora_laboral(t, rnd.uniform(1, 20))
    exp.estado, exp.oficina_actual = "en_tramite", destino
    sim.mover(exp, sim.us["mesapartes@sitrado.test"], "derivacion",
              f"Derivar a {destino.sigla} para evaluación y atención conforme al TUPA.", "registrado", t,
              destino=destino, origen=mesa)
    t = sim._hora_laboral(t, rnd.uniform(2, 22))
    servidor = sim.servidor_de(destino.sigla)
    exp.servidor_asignado = servidor
    sim.mover(exp, sim.jefe_de(destino.sigla), "asignacion",
              f"Asignado a {servidor.nombre_completo} para evaluación técnica.", "en_tramite", t)
    if tupa.codigo in ("TUPA-02", "TUPA-09") and rnd.random() < 0.6 and destino.sigla != "OAJ":
        t = sim._hora_laboral(t, rnd.uniform(6, 30))
        exp.oficina_actual, exp.servidor_asignado = sim.of["OAJ"], None
        sim.mover(exp, sim.jefe_de(destino.sigla), "derivacion", "Solicito opinión legal previa a la resolución.",
                  "en_tramite", t, destino=sim.of["OAJ"], origen=destino)
        t = sim._hora_laboral(t, rnd.uniform(10, 40))
        exp.oficina_actual, exp.servidor_asignado = destino, servidor
        sim.mover(exp, sim.jefe_de("OAJ"), "derivacion", "Opinión legal favorable. Se devuelve para continuar.",
                  "en_tramite", t, destino=destino, origen=sim.of["OAJ"])
    if objetivo in ("observado", "subsanado") or (objetivo in ("atendido", "archivado") and rnd.random() < 0.25):
        t = sim._hora_laboral(t, rnd.uniform(4, 30))
        observacion = rnd.choice(OBSERVACIONES)
        exp.estado, exp.observacion_actual, exp.fecha_observacion = "observado", observacion, t
        sim.mover(exp, servidor, "observacion", observacion, "en_tramite", t)
        if objetivo == "observado":
            return
        t = sim._hora_laboral(t, rnd.uniform(8, 40))
        exp.estado, exp.observacion_actual, exp.fecha_observacion = "subsanado", "", None
        mov = sim.mover(exp, ciudadano or sim.us["mesapartes@sitrado.test"], "subsanacion",
                        "Se adjunta la documentación solicitada.", "observado", t)
        _guardar_adjunto(exp, mov, ciudadano, "subsanacion", "Documento de subsanación", t)
        if objetivo == "subsanado":
            return
    if objetivo == "en_tramite":
        return
    factor = rnd.choice([0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0, 1.3])
    cierre = sim._hora_laboral(exp.fecha_registro, 24 * max(1, tupa.plazo_dias_habiles * factor) * 1.35)
    t = max(cierre, sim._hora_laboral(t, 3))
    anterior = exp.estado
    respuesta = f"Se atendió lo solicitado. Documento de respuesta N.° {rnd.randint(100, 899)}-2026-{exp.oficina_actual.sigla}."
    exp.estado, exp.respuesta_final, exp.fecha_cierre = "atendido", respuesta, t
    mov = sim.mover(exp, servidor, "atencion", respuesta, anterior, t)
    _guardar_adjunto(exp, mov, servidor, "respuesta", "Documento de respuesta", t)
    if objetivo == "archivado":
        t2 = sim._hora_laboral(t, rnd.uniform(3, 30))
        exp.estado = "archivado"
        sim.mover(exp, sim.jefe_de(exp.oficina_actual.sigla), "archivo",
                  "Expediente concluido y remitido al archivo central.", "atendido", t2)


def poblar_base_datos() -> str:
    rnd = random.Random(SEMILLA)
    db.drop_all()
    db.create_all()
    carpeta = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(carpeta, exist_ok=True)
    for nombre in os.listdir(carpeta):
        if nombre.endswith((".pdf", ".png", ".jpg", ".jpeg", ".docx")):
            os.remove(os.path.join(carpeta, nombre))

    oficinas, tupas, usuarios = _crear_catalogos()
    feriados = {f.fecha for f in Feriado.query.all()}
    sim = _Simulador(rnd, oficinas, usuarios, feriados)
    ciudadanos = [u for u in usuarios.values() if u.rol == "ciudadano"]
    mesa = [usuarios["mesapartes@sitrado.test"], usuarios["mesapartes2@sitrado.test"]]
    dias = sorted([rnd.randint(1, 88) for _ in range(57)] + [0, 2, 4, 6, 9], reverse=True)

    for correlativo, dias_atras in enumerate(dias, 1):
        tupa = rnd.choices(list(tupas.values()), [14, 6, 9, 16, 7, 12, 8, 6, 4, 8])[0]
        virtual = rnd.random() < 0.62
        registro = sim._hora_laboral(sim.ahora - timedelta(days=dias_atras), -rnd.uniform(0, 6))
        if virtual or rnd.random() < 0.5:
            ciudadano = rnd.choice(ciudadanos)
            datos = (ciudadano.id, ciudadano.dni, ciudadano.nombre_completo, ciudadano.email, ciudadano.telefono)
        else:
            ciudadano = None
            dni, nombre = rnd.choice(SOLICITANTES_SIN_CUENTA)
            datos = (None, dni, nombre, "", "")
        exp = Expediente(
            codigo=f"EXP-{registro.year}-{correlativo:05d}", modalidad="virtual" if virtual else "presencial",
            solicitante_id=datos[0], solicitante_dni=datos[1], solicitante_nombre=datos[2],
            solicitante_email=datos[3], solicitante_telefono=datos[4], tipo_procedimiento_id=tupa.id,
            asunto=rnd.choice(ASUNTOS[tupa.codigo]),
            descripcion=f"El administrado solicita la atención del procedimiento {tupa.codigo} y adjunta los "
                        f"requisitos exigidos: {tupa.requisitos.lower()}.",
            folios=rnd.randint(2, 24), estado="registrado", oficina_actual_id=oficinas["MPV"].id,
            registrado_por_id=(ciudadano.id if virtual and ciudadano else rnd.choice(mesa).id),
            fecha_registro=registro, fecha_limite=calcular_fecha_limite(registro.date(), tupa.plazo_dias_habiles, feriados),
        )
        db.session.add(exp)
        db.session.flush()
        registrador = ciudadano if (virtual and ciudadano) else db.session.get(Usuario, exp.registrado_por_id)
        _simular_expediente(sim, exp, tupa, _estado_objetivo(rnd, dias_atras), registrador, ciudadano)
        if exp.estado == "observado" and exp.solicitante_id:
            crear_notificacion(exp.solicitante_id, f"Expediente {exp.codigo} observado",
                               f"Requiere subsanación: {exp.observacion_actual}", tipo="alerta", expediente_id=exp.id)
        if exp.estado in ("atendido", "archivado") and exp.solicitante_id and dias_atras < 20:
            crear_notificacion(exp.solicitante_id, f"Expediente {exp.codigo} atendido", exp.respuesta_final,
                               tipo="exito", expediente_id=exp.id)

    db.session.add(Bitacora(
        usuario_id=usuarios["admin@sitrado.test"].id, usuario_nombre=usuarios["admin@sitrado.test"].nombre_completo,
        rol="administrador", accion="CARGA_INICIAL_DATOS", entidad="Sistema",
        detalle=f"Carga inicial: {len(OFICINAS)} oficinas, {len(TUPA)} TUPA, {len(USUARIOS)} usuarios, {len(dias)} expedientes.",
        ip_origen="127.0.0.1", fecha_hora=datetime.now() - timedelta(days=90),
    ))
    db.session.commit()
    alertas = generar_alertas_plazo()
    db.session.commit()
    return (f"{len(OFICINAS)} oficinas, {len(TUPA)} procedimientos TUPA, {Feriado.query.count()} feriados, "
            f"{len(USUARIOS)} usuarios, {len(dias)} expedientes, {Movimiento.query.count()} movimientos, "
            f"{alertas} alertas de plazo")

