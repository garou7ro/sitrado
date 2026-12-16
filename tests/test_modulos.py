"""Pruebas de consulta pública, notificaciones, reportes, administración y alertas."""
from datetime import date, datetime, timedelta

from conftest import crear_expediente, login, logout
from openpyxl import load_workbook
import io

from sitrado.extensions import db
from sitrado.models import Bitacora, Expediente, Feriado, Notificacion, Oficina, TipoProcedimiento, Usuario
from sitrado.services.notificaciones import generar_alertas_plazo
from sitrado.services.reportes import REPORTES, construir_reporte


# --- Consulta ciudadana y verificación -------------------------------------
def test_consulta_publica_por_codigo_y_dni_enmascara_datos(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    texto = client.get(f"/consulta?criterio={exp.codigo.lower()}").get_data(as_text=True)
    assert exp.codigo in texto and "Juan C." in texto and "45****01" in texto
    assert "Juan Ciudadano" not in texto
    assert exp.codigo in client.get("/consulta?criterio=45000001").get_data(as_text=True)
    assert "No se encontraron" in client.get("/consulta?criterio=EXP-2026-99999").get_data(as_text=True)
    assert "Ingrese un código" in client.get("/consulta?criterio=hola").get_data(as_text=True)


def test_verificacion_qr_y_api(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    assert "Cargo de recepción auténtico" in client.get(f"/verificar/{exp.token_verificacion}").get_data(as_text=True)
    assert client.get("/verificar/no-existe").status_code == 404
    datos = client.get(f"/api/v1/expedientes/{exp.codigo}").get_json()
    assert datos["ok"] and datos["data"]["estado"] == "Registrado"
    assert client.get("/api/v1/expedientes/EXP-0000-00000").status_code == 404
    assert client.get("/salud").get_json() == {"estado": "ok"}


def test_paginas_publicas(client):
    for ruta in ("/", "/tupa", "/login", "/registro", "/recuperar", "/consulta"):
        assert client.get(ruta).status_code == 200
    assert client.get("/ruta-inexistente").status_code == 404


def test_documentos_pdf_y_descarga(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    login(client, "ciud@test.pe")
    for ruta in (f"/expedientes/{exp.id}/cargo.pdf", f"/expedientes/{exp.id}/hoja-ruta.pdf?ver=1"):
        r = client.get(ruta)
        assert r.status_code == 200 and r.data.startswith(b"%PDF")
    r = client.get(f"/expedientes/documentos/{exp.documentos[0].id}")
    assert r.status_code == 200 and r.data.startswith(b"%PDF")
    assert client.get("/expedientes/documentos/999").status_code == 404
    assert client.get("/expedientes/999").status_code == 404


def test_vistas_de_detalle_y_bandejas(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    login(client, "mp@test.pe")
    assert "Acciones disponibles" in client.get(f"/expedientes/{exp.id}?nuevo=1").get_data(as_text=True)
    for consulta in ("bandeja=pendientes", "bandeja=observados", "bandeja=cerrados", "plazo=vencido",
                     "plazo=por_vencer", "plazo=en_plazo", "estado=registrado", f"q={exp.solicitante_dni}",
                     f"oficina_id={ids['mpv']}", f"tupa_id={ids['tupa1']}"):
        assert client.get(f"/expedientes/?{consulta}").status_code == 200
    assert exp.codigo in client.get(f"/expedientes/?q={exp.codigo}").get_data(as_text=True)
    logout(client)
    login(client, "serv@test.pe")
    assert client.get("/expedientes/?bandeja=asignados").status_code == 200
    assert client.get("/panel").status_code == 200


# --- Notificaciones y alertas ---------------------------------------------
def test_notificaciones_abrir_y_marcar(client, ids):
    crear_expediente(client, ids["tupa1"])
    login(client, "ciud@test.pe")
    noti = Notificacion.query.filter_by(usuario_id=ids["ciud"]).first()
    assert client.get("/notificaciones?filtro=no_leidas").status_code == 200
    r = client.post(f"/notificaciones/{noti.id}/abrir")
    assert r.status_code == 302 and "/expedientes/" in r.headers["Location"]
    assert db.session.get(Notificacion, noti.id).leida
    r = client.post("/notificaciones/marcar-todas", data={"next": "/panel"}, follow_redirects=True)
    assert "marcada(s) como leída(s)" in r.get_data(as_text=True)
    otra = Notificacion.query.filter(Notificacion.usuario_id != ids["ciud"]).first()
    assert client.post(f"/notificaciones/{otra.id}/abrir").status_code == 404


def test_alertas_de_plazo_se_generan_una_vez_por_nivel(client, ids):
    crear_expediente(client, ids["tupa1"])
    exp = Expediente.query.one()
    exp.fecha_limite = date.today() + timedelta(days=1)
    db.session.commit()
    assert generar_alertas_plazo() == 1
    assert generar_alertas_plazo() == 0
    exp.fecha_limite = date.today() - timedelta(days=1)
    db.session.commit()
    assert generar_alertas_plazo() == 1
    assert Notificacion.query.filter_by(tipo="vencido").count() >= 1
    assert exp.estado_plazo == "vencido" and "Vencido" in exp.estado_plazo_label


def test_estado_plazo_de_expedientes_cerrados(app, ids):
    exp = Expediente(codigo="EXP-2026-00077", solicitante_dni="45000001", solicitante_nombre="Juan",
                     tipo_procedimiento_id=ids["tupa1"], asunto="Prueba de cierre", descripcion="Detalle",
                     oficina_actual_id=ids["gidu"], estado="atendido", fecha_limite=date.today() - timedelta(days=3),
                     fecha_cierre=datetime.now())
    db.session.add(exp)
    db.session.commit()
    assert exp.estado_plazo == "cerrado_fuera_plazo"
    exp.fecha_cierre = datetime.now() - timedelta(days=5)
    assert exp.estado_plazo == "cerrado_en_plazo" and exp.progreso_pct == 90 and exp.dias_atencion > 0


# --- Reportes ---------------------------------------------------------------
def _preparar_datos(client, ids):
    crear_expediente(client, ids["tupa1"])
    crear_expediente(client, ids["tupa2"], email="ciud2@test.pe")
    exp = Expediente.query.first()
    login(client, "mp@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "derivar", "oficina_destino_id": ids["gidu"], "proveido": "Evaluar."})
    logout(client)
    login(client, "jefe@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "asignar", "servidor_id": ids["serv"]})
    logout(client)
    login(client, "serv@test.pe")
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "atender", "proveido": "Certificado emitido."})
    logout(client)


def test_reportes_en_pantalla_y_exportaciones(client, ids):
    _preparar_datos(client, ids)
    login(client, "admin@test.pe")
    hoy = date.today().isoformat()
    for clave in REPORTES:
        r = client.get(f"/reportes/?reporte={clave}&fecha_inicio={hoy}&fecha_fin={hoy}&estado=atendido&modalidad=virtual")
        assert r.status_code == 200
        r_pdf = client.get(f"/reportes/exportar/{clave}/pdf?fecha_inicio={hoy}&oficina_id={ids['gidu']}&tupa_id={ids['tupa1']}")
        assert r_pdf.status_code == 200 and r_pdf.data.startswith(b"%PDF")
        r_xls = client.get(f"/reportes/exportar/{clave}/excel")
        assert r_xls.status_code == 200 and r_xls.data[:2] == b"PK"
    hoja = load_workbook(io.BytesIO(client.get("/reportes/exportar/por_procedimiento/excel").data)).active
    assert hoja["A5"].value == "Código" and hoja["A6"].value in ("TUPA-01", "TUPA-02")
    assert client.get("/reportes/?reporte=inexistente").status_code == 404
    assert client.get("/reportes/exportar/detalle/word").status_code == 404
    assert Bitacora.query.filter_by(accion="EXPORTAR_REPORTE").count() == 2 * len(REPORTES) + 1


def test_construccion_de_reportes(app, client, ids):
    _preparar_datos(client, ids)
    expedientes = Expediente.query.all()
    tiempos = construir_reporte("tiempo_atencion", expedientes)
    assert tiempos and tiempos[0][0] == "TUPA-01" and tiempos[0][3] == 1 and tiempos[0][8] == 100.0
    por_tupa = construir_reporte("por_procedimiento", expedientes)
    assert sum(f[8] for f in por_tupa) == 2
    productividad = construir_reporte("productividad", expedientes)
    assert productividad[0][0] == "Sergio Servidor" and productividad[0][5] == 1
    pendientes = construir_reporte("pendientes_vencidos", expedientes)
    assert {f[0] for f in pendientes} == {"Infraestructura", "Mesa de Partes"}


def test_jefe_solo_reporta_su_oficina(client, ids):
    _preparar_datos(client, ids)
    login(client, "jefe@test.pe")
    texto = client.get(f"/reportes/?reporte=detalle&oficina_id={ids['mpv']}").get_data(as_text=True)
    assert "Infraestructura" in texto or "GIDU" in texto
    assert "Oficina: GIDU" in texto


# --- Administración -----------------------------------------------------------
def test_admin_oficinas_crud_y_baja_logica(client, ids):
    login(client, "admin@test.pe")
    r = client.post("/admin/oficinas", data={"codigo": "of-oaj", "nombre": "Asesoría Jurídica", "sigla": "oaj"}, follow_redirects=True)
    assert "Oficina registrada" in r.get_data(as_text=True)
    oaj = Oficina.query.filter_by(sigla="OAJ").one()
    r = client.post("/admin/oficinas", data={"id": oaj.id, "codigo": "OF-OAJ", "nombre": "Oficina de Asesoría Jurídica", "sigla": "OAJ"}, follow_redirects=True)
    assert "Oficina actualizada" in r.get_data(as_text=True)
    assert "Ya existe otra oficina" in client.post("/admin/oficinas", data={"codigo": "OF-MPV", "nombre": "X", "sigla": "X"}, follow_redirects=True).get_data(as_text=True)
    assert "obligatorios" in client.post("/admin/oficinas", data={"codigo": ""}, follow_redirects=True).get_data(as_text=True)
    assert "dada de baja" in client.post(f"/admin/oficinas/{oaj.id}/estado", follow_redirects=True).get_data(as_text=True)
    assert "activada" in client.post(f"/admin/oficinas/{oaj.id}/estado", follow_redirects=True).get_data(as_text=True)
    assert "no puede darse de baja" in client.post(f"/admin/oficinas/{ids['mpv']}/estado", follow_redirects=True).get_data(as_text=True)
    assert Bitacora.query.filter(Bitacora.accion.in_(["CREAR_OFICINA", "EDITAR_OFICINA", "BAJA_LOGICA_OFICINA"])).count() == 3


def test_oficina_con_pendientes_no_se_da_de_baja(client, ids):
    crear_expediente(client, ids["tupa2"], derivar_directo="1")
    login(client, "mp@test.pe")
    exp = Expediente.query.one()
    client.post(f"/expedientes/{exp.id}/accion", data={"accion": "derivar", "oficina_destino_id": ids["gat"], "proveido": "Atender."})
    logout(client)
    login(client, "admin@test.pe")
    assert "derívelos antes" in client.post(f"/admin/oficinas/{ids['gat']}/estado", follow_redirects=True).get_data(as_text=True)


def test_admin_procedimientos(client, ids):
    login(client, "admin@test.pe")
    base = {"codigo": "TUPA-09", "nombre": "Recurso de reconsideración", "plazo_dias_habiles": "15", "costo_soles": "0",
            "calificacion": "negativo", "requisitos": "Escrito\nNueva prueba", "oficina_destino_id": ids["gidu"]}
    assert "Procedimiento registrado" in client.post("/admin/procedimientos", data=base, follow_redirects=True).get_data(as_text=True)
    tupa = TipoProcedimiento.query.filter_by(codigo="TUPA-09").one()
    assert tupa.requisitos_lista == ["Escrito", "Nueva prueba"] and tupa.calificacion_label.endswith("negativo")
    errores = [({"plazo_dias_habiles": "0"}, "entre 1 y 90"), ({"costo_soles": "abc"}, "monto válido"),
               ({"calificacion": "x"}, "calificación válida"), ({"codigo": "TUPA-01"}, "Ya existe otro"),
               ({"oficina_destino_id": "999"}, "oficina responsable")]
    for cambio, esperado in errores:
        assert esperado in client.post("/admin/procedimientos", data={**base, **cambio}, follow_redirects=True).get_data(as_text=True)
    r = client.post("/admin/procedimientos", data={**base, "id": tupa.id, "plazo_dias_habiles": "20"}, follow_redirects=True)
    assert "Procedimiento actualizado" in r.get_data(as_text=True)
    assert "dado de baja" in client.post(f"/admin/procedimientos/{tupa.id}/estado", follow_redirects=True).get_data(as_text=True)
    assert client.get("/admin/procedimientos").status_code == 200


def test_admin_usuarios(client, ids):
    login(client, "admin@test.pe")
    base = {"dni": "70000099", "nombres": "Nuevo", "apellidos": "Servidor Público", "email": "nuevo@test.pe",
            "telefono": "951000111", "rol": "servidor", "oficina_id": ids["gidu"], "password": "Servidor2026"}
    assert "Usuario creado" in client.post("/admin/usuarios", data=base, follow_redirects=True).get_data(as_text=True)
    nuevo = Usuario.query.filter_by(email="nuevo@test.pe").one()
    assert nuevo.check_password("Servidor2026")
    errores = [({"dni": "1"}, "Verifique DNI"), ({"email": "x"}, "Verifique el correo"), ({"rol": "rey"}, "rol válido"),
               ({"oficina_id": ""}, "requieren una oficina"), ({"email": "admin@test.pe"}, "Ya existe otro"),
               ({"password": "corta"}, "La contraseña debe tener")]
    for cambio, esperado in errores:
        datos = {**base, "dni": "70000098", "email": "otro@test.pe", **cambio}
        assert esperado in client.post("/admin/usuarios", data=datos, follow_redirects=True).get_data(as_text=True), cambio
    r = client.post("/admin/usuarios", data={**base, "id": nuevo.id, "password": "", "rol": "ciudadano"}, follow_redirects=True)
    assert "Usuario actualizado" in r.get_data(as_text=True) and db.session.get(Usuario, nuevo.id).oficina_id is None
    assert "No puede quitarse" in client.post("/admin/usuarios", data={**base, "id": ids["admin"], "dni": "70000001", "email": "admin@test.pe", "rol": "servidor"}, follow_redirects=True).get_data(as_text=True)
    assert "dado de baja" in client.post(f"/admin/usuarios/{nuevo.id}/estado", follow_redirects=True).get_data(as_text=True)
    assert "No puede desactivar su propia cuenta" in client.post(f"/admin/usuarios/{ids['admin']}/estado", follow_redirects=True).get_data(as_text=True)
    assert client.get("/admin/usuarios?rol=servidor&q=Nuevo").status_code == 200


def test_admin_feriados_bitacora_y_correos(client, ids):
    login(client, "admin@test.pe")
    r = client.post("/admin/feriados", data={"fecha": "2027-01-01", "descripcion": "Año Nuevo"}, follow_redirects=True)
    assert "Día inhábil registrado" in r.get_data(as_text=True)
    assert "ya está registrada" in client.post("/admin/feriados", data={"fecha": "2027-01-01", "descripcion": "Duplicado"}, follow_redirects=True).get_data(as_text=True)
    assert "fecha válida" in client.post("/admin/feriados", data={"fecha": "x", "descripcion": ""}, follow_redirects=True).get_data(as_text=True)
    feriado = Feriado.query.filter_by(fecha=date(2027, 1, 1)).one()
    assert "desactivado" in client.post(f"/admin/feriados/{feriado.id}/estado", follow_redirects=True).get_data(as_text=True)
    assert "Año Nuevo" in client.get("/admin/feriados?anio=2027").get_data(as_text=True)
    hoy = date.today().isoformat()
    assert client.get(f"/admin/bitacora?accion=CREAR&usuario=Ana&desde={hoy}&hasta={hoy}").status_code == 200
    r = client.get("/admin/bitacora/exportar")
    assert r.status_code == 200 and r.data[:2] == b"PK"
    client.post("/recuperar", data={"email": "ciud@test.pe"})
    texto = client.get("/admin/correos").get_data(as_text=True)
    assert "Restablecimiento de contraseña" in texto and "oculto por seguridad" in texto and "/restablecer/" not in texto


def test_comandos_cli_seed_y_alertas(app):
    runner = app.test_cli_runner()
    resultado = runner.invoke(args=["seed"])
    assert resultado.exit_code == 0 and "expedientes" in resultado.output
    assert Expediente.query.count() >= 50 and Usuario.query.filter_by(rol="ciudadano").count() >= 5
    assert {e.estado for e in Expediente.query} >= {"registrado", "en_tramite", "atendido", "archivado"}
    resultado = runner.invoke(args=["alertas"])
    assert resultado.exit_code == 0 and "nueva alerta" in resultado.output
