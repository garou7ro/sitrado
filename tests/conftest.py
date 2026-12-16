"""Fixtures compartidas: aplicación aislada sobre MySQL con datos mínimos de prueba."""
import io
import os
from datetime import date

import pytest

from sitrado import create_app
from sitrado.extensions import db
from sitrado.models import Feriado, Oficina, TipoProcedimiento, Usuario

CLAVE = "Clave2026segura"
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "mysql+pymysql://sitrado:sitrado@127.0.0.1:3306/sitrado_test?charset=utf8mb4",
)


@pytest.fixture
def app(tmp_path):
    aplicacion = create_app({
        "TESTING": True,
        "WTF_CSRF_ENABLED": False,
        "SQLALCHEMY_DATABASE_URI": TEST_DATABASE_URL,
        "UPLOAD_FOLDER": str(tmp_path / "uploads"),
        "SITRADO_ALERTAS_AUTOMATICAS": False,
        "SERVER_NAME": "localhost",
    })
    with aplicacion.app_context():
        db.drop_all()
        db.create_all()
        _poblar_minimo()
        yield aplicacion
        db.session.remove()
        db.drop_all()
        db.engine.dispose()


def _poblar_minimo():
    mpv = Oficina(codigo="OF-MPV", nombre="Mesa de Partes", sigla="MPV", activo=True)
    gidu = Oficina(codigo="OF-GIDU", nombre="Infraestructura", sigla="GIDU", activo=True)
    gat = Oficina(codigo="OF-GAT", nombre="Administración Tributaria", sigla="GAT", activo=True)
    db.session.add_all([mpv, gidu, gat])
    db.session.flush()
    db.session.add_all([
        TipoProcedimiento(codigo="TUPA-01", nombre="Certificado de parámetros", plazo_dias_habiles=5,
                          costo_soles=68, requisitos="Solicitud; Plano", oficina_destino_id=gidu.id),
        TipoProcedimiento(codigo="TUPA-02", nombre="Constancia de no adeudo", plazo_dias_habiles=3,
                          costo_soles=24, calificacion="automatica", oficina_destino_id=gat.id),
        Feriado(fecha=date(2026, 12, 25), descripcion="Navidad"),
    ])
    usuarios = [
        ("70000001", "Ana", "Admin", "admin@test.pe", "administrador", mpv.id),
        ("70000002", "Mario", "Mesa", "mp@test.pe", "mesa_partes", mpv.id),
        ("70000003", "Julia", "Jefa", "jefe@test.pe", "jefe_oficina", gidu.id),
        ("70000004", "Sergio", "Servidor", "serv@test.pe", "servidor", gidu.id),
        ("70000005", "Gina", "Jefa Tributaria", "jefe.gat@test.pe", "jefe_oficina", gat.id),
        ("70000006", "Saúl", "Otro Servidor", "serv2@test.pe", "servidor", gidu.id),
        ("45000001", "Juan", "Ciudadano", "ciud@test.pe", "ciudadano", None),
        ("45000002", "Rosa", "Vecina", "ciud2@test.pe", "ciudadano", None),
    ]
    for dni, nombres, apellidos, email, rol, oficina_id in usuarios:
        usuario = Usuario(dni=dni, nombres=nombres, apellidos=apellidos, email=email, rol=rol,
                          oficina_id=oficina_id, telefono="951000000")
        usuario.set_password(CLAVE)
        db.session.add(usuario)
    db.session.commit()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def ids(app):
    """Identificadores útiles para las pruebas."""
    def uid(email):
        return Usuario.query.filter_by(email=email).one().id

    return {
        "mpv": Oficina.query.filter_by(sigla="MPV").one().id,
        "gidu": Oficina.query.filter_by(sigla="GIDU").one().id,
        "gat": Oficina.query.filter_by(sigla="GAT").one().id,
        "tupa1": TipoProcedimiento.query.filter_by(codigo="TUPA-01").one().id,
        "tupa2": TipoProcedimiento.query.filter_by(codigo="TUPA-02").one().id,
        **{clave: uid(email) for clave, email in {
            "admin": "admin@test.pe", "mp": "mp@test.pe", "jefe": "jefe@test.pe", "serv": "serv@test.pe",
            "jefe_gat": "jefe.gat@test.pe", "serv2": "serv2@test.pe", "ciud": "ciud@test.pe", "ciud2": "ciud2@test.pe",
        }.items()},
    }


def login(client, email, password=CLAVE):
    return client.post("/login", data={"identificador": email, "password": password}, follow_redirects=True)


def logout(client):
    return client.post("/logout", follow_redirects=True)


def pdf_falso(nombre="solicitud.pdf"):
    return (io.BytesIO(b"%PDF-1.4\n% documento de prueba\n"), nombre)


def crear_expediente(client, tupa_id, email="ciud@test.pe", **extra):
    """Registra un expediente virtual como ciudadano y devuelve la respuesta."""
    login(client, email)
    datos = {
        "tipo_procedimiento_id": str(tupa_id),
        "folios": "4",
        "asunto": "Certificado de parámetros para vivienda",
        "descripcion": "Solicito el certificado para construir mi vivienda familiar.",
        "adjuntos": pdf_falso(),
    }
    datos.update(extra)
    respuesta = client.post("/expedientes/nuevo", data=datos, content_type="multipart/form-data", follow_redirects=True)
    logout(client)
    return respuesta
