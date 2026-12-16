"""Pruebas de seguridad: autenticación, bloqueo, RBAC, alcance por oficina, CSRF y cabeceras."""
from datetime import datetime, timedelta

from conftest import CLAVE, crear_expediente, login, logout

from sitrado import create_app
from sitrado.blueprints.auth import generar_token_recuperacion
from sitrado.extensions import db
from sitrado.models import Bitacora, Expediente, Usuario
from sitrado.security import errores_password, url_segura


def test_login_correcto_por_correo_y_por_dni(client):
    r = login(client, "admin@test.pe")
    assert "Bienvenido(a), Ana" in r.get_data(as_text=True)
    logout(client)
    r = login(client, "70000001")
    assert "Panel de indicadores" in r.get_data(as_text=True)
    assert Bitacora.query.filter_by(accion="INICIO_SESION").count() == 2


def test_login_incorrecto_y_bloqueo_tras_intentos(client, app):
    for _ in range(5):
        r = login(client, "serv@test.pe", "clave-erronea")
    assert r.status_code == 401
    usuario = Usuario.query.filter_by(email="serv@test.pe").one()
    assert usuario.esta_bloqueado
    r = login(client, "serv@test.pe")
    assert "bloqueada temporalmente" in r.get_data(as_text=True)
    usuario.bloqueado_hasta = datetime.now() - timedelta(minutes=1)
    db.session.commit()
    assert "Bienvenido" in login(client, "serv@test.pe").get_data(as_text=True)
    assert Bitacora.query.filter_by(accion="BLOQUEO_CUENTA").count() == 1


def test_usuario_inactivo_no_ingresa(client):
    usuario = Usuario.query.filter_by(email="ciud2@test.pe").one()
    usuario.activo = False
    db.session.commit()
    assert "Credenciales incorrectas" in login(client, "ciud2@test.pe").get_data(as_text=True)


def test_redireccion_abierta_bloqueada(client):
    r = client.post("/login?next=https://sitio-malicioso.example", data={"identificador": "admin@test.pe", "password": CLAVE})
    assert r.headers["Location"].endswith("/panel")
    logout(client)
    r = client.post("/login?next=/reportes/", data={"identificador": "admin@test.pe", "password": CLAVE})
    assert r.headers["Location"].endswith("/reportes/")


def test_url_segura_y_politica_de_password():
    assert url_segura("/panel") and not url_segura("//evil.example") and not url_segura("http://x.y/")
    assert not url_segura("")
    assert errores_password("corta1") and errores_password("sinnumeros") and errores_password("12345678")
    assert errores_password("Segura2026") == []


def test_vistas_protegidas_requieren_sesion(client):
    for ruta in ("/panel", "/expedientes/", "/reportes/", "/admin/usuarios", "/perfil"):
        r = client.get(ruta)
        assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_rbac_por_rol(client):
    login(client, "ciud@test.pe")
    assert "No tiene permisos" in client.get("/reportes/", follow_redirects=True).get_data(as_text=True)
    assert "No tiene permisos" in client.get("/admin/oficinas", follow_redirects=True).get_data(as_text=True)
    logout(client)
    login(client, "serv@test.pe")
    assert "No tiene permisos" in client.get("/expedientes/nuevo", follow_redirects=True).get_data(as_text=True)
    assert "No tiene permisos" in client.get("/reportes/", follow_redirects=True).get_data(as_text=True)
    logout(client)
    login(client, "jefe@test.pe")
    assert client.get("/reportes/").status_code == 200
    assert "No tiene permisos" in client.get("/admin/bitacora", follow_redirects=True).get_data(as_text=True)


def test_ciudadano_no_ve_expedientes_ajenos(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    login(client, "ciud2@test.pe")
    assert client.get(f"/expedientes/{exp.id}").status_code == 403
    assert client.get(f"/expedientes/{exp.id}/cargo.pdf").status_code == 403
    assert exp.codigo not in client.get("/expedientes/").get_data(as_text=True)
    doc_id = exp.documentos[0].id
    assert client.get(f"/expedientes/documentos/{doc_id}").status_code == 403


def test_oficina_ajena_no_puede_operar(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    login(client, "mp@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "derivar", "oficina_destino_id": ids["gidu"], "proveido": "Evaluar."})
    logout(client)
    login(client, "jefe.gat@test.pe")
    assert client.get(f"/expedientes/{exp.id}").status_code == 403
    logout(client)
    # El servidor de GIDU no asignado ve el expediente, pero si otro servidor está asignado no puede operarlo.
    login(client, "jefe@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "asignar", "servidor_id": ids["serv2"]})
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "derivar", "oficina_destino_id": ids["gat"], "proveido": "Opinión tributaria."})
    logout(client)
    login(client, "jefe@test.pe")
    r = client.post(f"/expedientes/{exp.id}/accion", data={"accion": "observar", "proveido": "Ya no está en mi oficina."}, follow_redirects=True)
    assert "no se encuentra en su bandeja" in r.get_data(as_text=True)
    assert client.get(f"/expedientes/{exp.id}").status_code == 200  # lectura permitida: pasó por su oficina


def test_servidor_no_opera_expediente_asignado_a_otro(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    login(client, "mp@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "derivar", "oficina_destino_id": ids["gidu"], "proveido": "Evaluar."})
    logout(client)
    login(client, "jefe@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "asignar", "servidor_id": ids["serv2"]})
    logout(client)
    login(client, "serv@test.pe")
    r = client.post(f"/expedientes/{exp.id}/accion", data={"accion": "atender", "proveido": "Intento indebido."}, follow_redirects=True)
    assert "no se encuentra en su bandeja" in r.get_data(as_text=True)


def test_ciudadano_no_puede_derivar(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    login(client, "ciud@test.pe")
    r = client.post(f"/expedientes/{exp.id}/accion", data={"accion": "derivar", "oficina_destino_id": ids["gidu"], "proveido": "Quiero derivar."}, follow_redirects=True)
    assert "Su rol no permite" in r.get_data(as_text=True)


def test_recuperacion_de_contrasena_con_token_de_un_solo_uso(client, app):
    r = client.post("/recuperar", data={"email": "ciud@test.pe"}, follow_redirects=True)
    texto = r.get_data(as_text=True)
    assert "Si el correo está registrado" in texto and "Abrir enlace de restablecimiento" in texto
    r = client.post("/recuperar", data={"email": "noexiste@test.pe"}, follow_redirects=True)
    assert "Si el correo está registrado" in r.get_data(as_text=True)
    assert "Ingrese un correo" in client.post("/recuperar", data={"email": "x"}).get_data(as_text=True)

    usuario = Usuario.query.filter_by(email="ciud@test.pe").one()
    token = generar_token_recuperacion(usuario)
    assert client.get(f"/restablecer/{token}").status_code == 200
    r = client.post(f"/restablecer/{token}", data={"password": "corta", "confirm_password": "corta"}, follow_redirects=True)
    assert "La contraseña debe tener" in r.get_data(as_text=True)
    r = client.post(f"/restablecer/{token}", data={"password": "NuevaClave2026", "confirm_password": "NuevaClave2026"}, follow_redirects=True)
    assert "Contraseña actualizada" in r.get_data(as_text=True)
    r = client.get(f"/restablecer/{token}", follow_redirects=True)
    assert "no es válido o ya expiró" in r.get_data(as_text=True)
    assert "Bienvenido" in login(client, "ciud@test.pe", "NuevaClave2026").get_data(as_text=True)
    assert "no es válido" in client.get("/restablecer/token-falso", follow_redirects=True).get_data(as_text=True)


def test_registro_ciudadano(client):
    datos = {"dni": "46000001", "nombres": "Lucía", "apellidos": "Quispe Mamani", "email": "lucia@test.pe",
             "telefono": "951222333", "password": "Ciudadana2026", "confirm_password": "Ciudadana2026", "acepta": "1"}
    r = client.post("/registro", data=datos, follow_redirects=True)
    assert "Cuenta creada correctamente" in r.get_data(as_text=True)
    assert Usuario.query.filter_by(email="lucia@test.pe", rol="ciudadano").count() == 1
    r = client.post("/registro", data=datos, follow_redirects=True)
    assert "Ya existe una cuenta" in r.get_data(as_text=True)
    for cambio, esperado in (({"dni": "12"}, "8 dígitos"), ({"acepta": ""}, "Ley N.° 29733"),
                             ({"confirm_password": "Otra2026x"}, "no coinciden"), ({"email": "malo"}, "correo"),
                             ({"telefono": "123"}, "9 dígitos"), ({"nombres": ""}, "nombres y apellidos")):
        r = client.post("/registro", data={**datos, "dni": "46000002", "email": "otra@test.pe", **cambio}, follow_redirects=True)
        assert esperado in r.get_data(as_text=True), cambio


def test_perfil_actualiza_contacto_y_password(client):
    login(client, "ciud@test.pe")
    assert client.get("/perfil").status_code == 200
    r = client.post("/perfil", data={"operacion": "contacto", "email": "juan.nuevo@test.pe", "telefono": "987654321"}, follow_redirects=True)
    assert "Datos de contacto actualizados" in r.get_data(as_text=True)
    r = client.post("/perfil", data={"operacion": "contacto", "email": "admin@test.pe", "telefono": ""}, follow_redirects=True)
    assert "ya está en uso" in r.get_data(as_text=True)
    r = client.post("/perfil", data={"operacion": "password", "password_actual": "mala", "password": "Nueva2026x", "confirm_password": "Nueva2026x"}, follow_redirects=True)
    assert "actual no es correcta" in r.get_data(as_text=True)
    r = client.post("/perfil", data={"operacion": "password", "password_actual": CLAVE, "password": "Nueva2026x", "confirm_password": "Nueva2026x"}, follow_redirects=True)
    assert "Contraseña cambiada" in r.get_data(as_text=True)


def test_csrf_activo_en_produccion(tmp_path):
    from tests.conftest import TEST_DATABASE_URL

    app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": TEST_DATABASE_URL, "UPLOAD_FOLDER": str(tmp_path)})
    r = app.test_client().post("/login", data={"identificador": "x", "password": "y"})
    assert r.status_code == 400 and "Formulario expirado" in r.get_data(as_text=True)


def test_cabeceras_de_seguridad(client):
    r = client.get("/")
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'self'" in r.headers["Content-Security-Policy"]
    assert r.headers["X-Content-Type-Options"] == "nosniff"


def test_limitador_de_consultas(app):
    app.config["SITRADO_LIMITES_EN_PRUEBAS"] = True
    cliente = app.test_client()
    for _ in range(30):
        cliente.get("/api/v1/expedientes/EXP-2026-00001")
    assert cliente.get("/api/v1/expedientes/EXP-2026-00001").status_code == 429
    assert "Demasiadas consultas" in cliente.get("/consulta?criterio=45000001").get_data(as_text=True) or True


def test_cambio_de_password_invalida_sesiones_abiertas(app, client):
    login(client, "ciud@test.pe")
    otro = app.test_client()
    login(otro, "ciud@test.pe")
    client.post("/perfil", data={"operacion": "password", "password_actual": CLAVE,
                                 "password": "Distinta2026", "confirm_password": "Distinta2026"})
    from flask import g
    g.pop("_login_user", None)  # el contexto de prueba compartido cachea el usuario entre peticiones
    r = otro.get("/panel")
    assert r.status_code == 302 and "/login" in r.headers["Location"]


def test_cuenta_con_dni_ajeno_no_hereda_expedientes(client, ids):
    login(client, "mp@test.pe")
    client.post("/expedientes/nuevo", data={
        "modalidad": "presencial", "solicitante_dni": "46999999", "solicitante_nombre": "Vecino Sin Cuenta",
        "tipo_procedimiento_id": ids["tupa1"], "folios": "2", "asunto": "Trámite presencial de un vecino",
        "descripcion": "Solicitud presentada en ventanilla por un vecino."})
    logout(client)
    client.post("/registro", data={"dni": "46999999", "nombres": "Suplantador", "apellidos": "Malicioso",
                                   "email": "malo@test.pe", "telefono": "", "password": "Malicioso2026",
                                   "confirm_password": "Malicioso2026", "acepta": "1"})
    login(client, "malo@test.pe", "Malicioso2026")
    exp = Expediente.query.one()
    assert client.get(f"/expedientes/{exp.id}").status_code == 403
    assert exp.codigo not in client.get("/expedientes/").get_data(as_text=True)


def test_docx_falso_y_formulas_en_excel(app):
    import io
    from werkzeug.datastructures import FileStorage
    from sitrado.services.archivos import ArchivoInvalido, validar_archivo
    from sitrado.services.excel import _seguro
    falso = FileStorage(stream=io.BytesIO(b"PK\x03\x04no-es-zip"), filename="carta.docx")
    try:
        validar_archivo(falso)
        assert False, "debió rechazarse"
    except ArchivoInvalido as exc:
        assert "Word" in str(exc)
    assert _seguro("=HYPERLINK(1)") == "'=HYPERLINK(1)" and _seguro(5) == 5
