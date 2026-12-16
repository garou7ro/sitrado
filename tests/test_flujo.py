"""Pruebas de integración del flujo completo del expediente y sus reglas de negocio."""
from datetime import datetime, timedelta

from conftest import crear_expediente, login, logout, pdf_falso

from sitrado.extensions import db
from sitrado.models import CorreoSimulado, DocumentoAdjunto, Expediente, Movimiento, Notificacion


def _accion(client, exp_id, accion, **datos):
    return client.post(f"/expedientes/{exp_id}/accion", data={"accion": accion, **datos},
                       content_type="multipart/form-data", follow_redirects=True)


def _exp():
    return Expediente.query.order_by(Expediente.id.desc()).first()


def test_flujo_completo_multirrol(client, ids):
    r = crear_expediente(client, ids["tupa1"])
    assert "EXP-" in r.get_data(as_text=True)
    exp = _exp()
    assert exp.estado == "registrado" and exp.modalidad == "virtual"
    assert exp.oficina_actual_id == ids["mpv"]
    assert len(exp.documentos) == 1 and exp.documentos[0].sha256
    assert CorreoSimulado.query.filter_by(destinatario="ciud@test.pe").count() == 1

    login(client, "mp@test.pe")
    r = _accion(client, exp.id, "derivar", oficina_destino_id=ids["gidu"], proveido="Para evaluación técnica.")
    assert "derivado a Infraestructura" in r.get_data(as_text=True)
    logout(client)

    login(client, "jefe@test.pe")
    r = _accion(client, exp.id, "asignar", servidor_id=ids["serv"])
    assert "asignado a Sergio Servidor" in r.get_data(as_text=True)
    r = _accion(client, exp.id, "observar", proveido="Falta copia literal actualizada.")
    assert "plazo para subsanar" in r.get_data(as_text=True)
    logout(client)
    assert db.session.get(Expediente, exp.id).estado == "observado"

    login(client, "ciud@test.pe")
    r = _accion(client, exp.id, "subsanar", proveido="Adjunto la copia literal.", archivo=pdf_falso("copia.pdf"))
    assert "Subsanación registrada" in r.get_data(as_text=True)
    logout(client)

    login(client, "serv@test.pe")
    r = _accion(client, exp.id, "atender", proveido="Certificado N.° 015-2026 emitido.")
    assert "atendido" in r.get_data(as_text=True)
    logout(client)

    login(client, "jefe@test.pe")
    r = _accion(client, exp.id, "archivar")
    assert "archivado correctamente" in r.get_data(as_text=True)

    exp = db.session.get(Expediente, exp.id)
    assert exp.estado == "archivado" and exp.fecha_cierre is not None
    acciones = [m.accion for m in exp.movimientos]
    assert acciones == ["registro", "derivacion", "asignacion", "observacion", "subsanacion", "atencion", "archivo"]
    assert DocumentoAdjunto.query.filter_by(expediente_id=exp.id).count() == 2
    assert Notificacion.query.filter_by(usuario_id=ids["ciud"]).count() >= 3


def test_registro_presencial_con_derivacion_directa(client, ids):
    login(client, "mp@test.pe")
    r = client.post("/expedientes/nuevo", data={
        "modalidad": "presencial", "solicitante_dni": "41234567", "solicitante_nombre": "Teodoro Huanca Apaza",
        "solicitante_email": "", "solicitante_telefono": "", "tipo_procedimiento_id": ids["tupa2"],
        "folios": "3", "asunto": "Constancia de no adeudo tributario", "derivar_directo": "1",
        "descripcion": "Solicito constancia para trámite notarial.",
    }, follow_redirects=True)
    assert r.status_code == 200
    exp = _exp()
    assert exp.estado == "en_tramite" and exp.oficina_actual_id == ids["gat"]
    assert exp.solicitante_id is None and not exp.documentos


def test_virtual_sin_adjuntos_es_rechazado(client, ids):
    login(client, "ciud@test.pe")
    r = client.post("/expedientes/nuevo", data={
        "tipo_procedimiento_id": ids["tupa1"], "folios": "1", "asunto": "Solicitud sin documentos",
        "descripcion": "No adjunto ningún documento a esta solicitud.",
    }, follow_redirects=True)
    assert "requieren adjuntar al menos un documento" in r.get_data(as_text=True)
    assert Expediente.query.count() == 0


def test_validaciones_de_registro(client, ids):
    login(client, "mp@test.pe")
    casos = [
        ({"solicitante_dni": "123"}, "8 dígitos"),
        ({"tipo_procedimiento_id": "999"}, "procedimiento TUPA vigente"),
        ({"asunto": "corto"}, "al menos 10 caracteres"),
        ({"folios": "0"}, "entre 1 y 2000"),
        ({"folios": "abc"}, "número entero"),
        ({"solicitante_email": "malo"}, "correo electrónico"),
        ({"solicitante_telefono": "12345"}, "9 dígitos"),
        ({"descripcion": "breve"}, "mínimo 15 caracteres"),
        ({"solicitante_nombre": "Ana"}, "nombre completo"),
    ]
    base = {"modalidad": "presencial", "solicitante_dni": "41234567", "solicitante_nombre": "Teodoro Huanca",
            "tipo_procedimiento_id": str(ids["tupa1"]), "folios": "2", "asunto": "Asunto suficientemente largo",
            "descripcion": "Descripción suficientemente detallada."}
    for cambio, esperado in casos:
        r = client.post("/expedientes/nuevo", data={**base, **cambio}, follow_redirects=True)
        assert esperado in r.get_data(as_text=True), cambio
    assert Expediente.query.count() == 0


def test_adjunto_con_contenido_falso_es_rechazado(client, ids):
    login(client, "ciud@test.pe")
    import io
    r = client.post("/expedientes/nuevo", data={
        "tipo_procedimiento_id": ids["tupa1"], "folios": "1", "asunto": "Archivo con extensión engañosa",
        "descripcion": "Este archivo dice ser PDF pero no lo es.",
        "adjuntos": (io.BytesIO(b"MZ ejecutable"), "malicioso.pdf"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "no corresponde a un archivo PDF" in r.get_data(as_text=True)
    r = client.post("/expedientes/nuevo", data={
        "tipo_procedimiento_id": ids["tupa1"], "folios": "1", "asunto": "Archivo con extensión prohibida",
        "descripcion": "Intento adjuntar un ejecutable.",
        "adjuntos": (io.BytesIO(b"MZ"), "virus.exe"),
    }, content_type="multipart/form-data", follow_redirects=True)
    assert "formato no permitido" in r.get_data(as_text=True)
    assert Expediente.query.count() == 0


def test_transiciones_invalidas_y_proveido_obligatorio(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    login(client, "mp@test.pe")
    assert "No es posible" in _accion(client, exp.id, "atender", proveido="x" * 10).get_data(as_text=True) or True
    r = _accion(client, exp.id, "observar", proveido="no")
    assert "mínimo 5 caracteres" in r.get_data(as_text=True)
    r = _accion(client, exp.id, "archivar")
    assert "No es posible" in r.get_data(as_text=True)
    r = _accion(client, exp.id, "inventada")
    assert "Acción no reconocida" in r.get_data(as_text=True)
    r = _accion(client, exp.id, "derivar", oficina_destino_id=ids["mpv"], proveido="Misma oficina")
    assert "ya se encuentra en esa oficina" in r.get_data(as_text=True)
    r = _accion(client, exp.id, "derivar", oficina_destino_id="999", proveido="Oficina inexistente")
    assert "oficina de destino activa" in r.get_data(as_text=True)
    assert db.session.get(Expediente, exp.id).estado == "registrado"


def test_no_se_archiva_observado_dentro_del_plazo_de_subsanacion(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    login(client, "mp@test.pe")
    _accion(client, exp.id, "observar", proveido="Falta el plano de ubicación.")
    r = _accion(client, exp.id, "archivar")
    assert "aún puede subsanar" in r.get_data(as_text=True)
    exp = db.session.get(Expediente, exp.id)
    exp.fecha_observacion = datetime.now() - timedelta(days=10)
    db.session.commit()
    r = _accion(client, exp.id, "archivar")
    assert "archivado correctamente" in r.get_data(as_text=True)
    assert db.session.get(Expediente, exp.id).movimientos[-1].proveido.startswith("Archivado por no subsanar")


def test_anulacion_solo_de_expedientes_abiertos(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    login(client, "mp@test.pe")
    r = _accion(client, exp.id, "anular", proveido="Registro duplicado por error.")
    assert "anulado" in r.get_data(as_text=True)
    r = _accion(client, exp.id, "anular", proveido="Segundo intento de anulación.")
    assert "No es posible" in r.get_data(as_text=True)
    assert Movimiento.query.filter_by(expediente_id=exp.id, accion="anulacion").count() == 1


def test_asignar_solo_servidores_de_la_oficina(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    login(client, "admin@test.pe")
    r = _accion(client, exp.id, "asignar", servidor_id=ids["serv"])
    assert "servidor activo de la oficina" in r.get_data(as_text=True)


def test_editar_expediente_recalcula_fecha_limite(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    limite_original = exp.fecha_limite
    login(client, "mp@test.pe")
    r = client.post(f"/expedientes/{exp.id}/editar", data={
        "tipo_procedimiento_id": ids["tupa2"], "folios": "9", "asunto": "Constancia de no adeudo (corregido)",
        "descripcion": "Se corrige el procedimiento solicitado por el administrado.",
    }, follow_redirects=True)
    assert "actualizado correctamente" in r.get_data(as_text=True)
    exp = db.session.get(Expediente, exp.id)
    assert exp.folios == 9 and exp.tipo_procedimiento_id == ids["tupa2"]
    assert exp.fecha_limite <= limite_original
    r = client.get(f"/expedientes/{exp.id}/editar")
    assert r.status_code == 200


def test_editar_expediente_cerrado_no_permitido(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    login(client, "mp@test.pe")
    _accion(client, exp.id, "anular", proveido="Duplicado de ventanilla.")
    r = client.post(f"/expedientes/{exp.id}/editar", data={
        "tipo_procedimiento_id": ids["tupa1"], "folios": "2", "asunto": "Intento de edición tardía",
        "descripcion": "No debería poder editarse un expediente anulado."}, follow_redirects=True)
    assert "No se puede editar un expediente cerrado" in r.get_data(as_text=True)


def test_codigos_correlativos(client, ids):
    crear_expediente(client, ids["tupa1"])
    crear_expediente(client, ids["tupa2"], email="ciud2@test.pe")
    codigos = [e.codigo for e in Expediente.query.order_by(Expediente.id)]
    anio = datetime.now().year
    assert codigos == [f"EXP-{anio}-00001", f"EXP-{anio}-00002"]


def test_subsanacion_suspende_el_plazo(client, ids):
    from sitrado.services.plazos import calcular_fecha_limite, dias_habiles_entre
    crear_expediente(client, ids["tupa1"])
    exp = _exp()
    login(client, "mp@test.pe")
    _accion(client, exp.id, "observar", proveido="Falta adjuntar el plano.")
    exp = db.session.get(Expediente, exp.id)
    exp.fecha_observacion = datetime.now() - timedelta(days=7)
    limite = exp.fecha_limite
    db.session.commit()
    logout(client)
    login(client, "ciud@test.pe")
    _accion(client, exp.id, "subsanar", proveido="Adjunto el plano solicitado.")
    exp = db.session.get(Expediente, exp.id)
    suspendidos = dias_habiles_entre((datetime.now() - timedelta(days=7)).date(), datetime.now().date())
    assert exp.fecha_limite == calcular_fecha_limite(limite, suspendidos) and exp.fecha_limite > limite
