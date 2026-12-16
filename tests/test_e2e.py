"""Pruebas de extremo a extremo con un navegador real (Playwright + Chromium).

Levantan SITRADO en un hilo con una base de datos temporal poblada con los datos
ficticios y recorren el flujo principal con dos roles distintos. Se omiten
automáticamente si Playwright no está instalado:
    pip install -r requirements-dev.txt && python -m playwright install chromium
"""
import os
import threading

import pytest

playwright_api = pytest.importorskip("playwright.sync_api")
from werkzeug.serving import make_server  # noqa: E402

from sitrado import create_app  # noqa: E402
from sitrado.demo import PASSWORD_DEMO, poblar_base_datos  # noqa: E402

pytestmark = pytest.mark.e2e
PUERTO = 5099
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "mysql+pymysql://sitrado:sitrado@127.0.0.1:3306/sitrado_test?charset=utf8mb4",
)


@pytest.fixture(scope="module")
def servidor(tmp_path_factory):
    carpeta = tmp_path_factory.mktemp("e2e")
    app = create_app({
        "SQLALCHEMY_DATABASE_URI": TEST_DATABASE_URL,
        "UPLOAD_FOLDER": str(carpeta / "uploads"),
    })
    with app.app_context():
        poblar_base_datos()
    http = make_server("127.0.0.1", PUERTO, app, threaded=True)
    hilo = threading.Thread(target=http.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{PUERTO}", carpeta
    http.shutdown()


@pytest.fixture(scope="module")
def navegador():
    with playwright_api.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as exc:  # pragma: no cover - entorno sin navegador
            pytest.skip(f"Chromium no disponible: {exc}")
        yield browser
        browser.close()


def _ingresar(pagina, base, correo):
    pagina.goto(f"{base}/login")
    pagina.fill("#identificador", correo)
    pagina.fill("#password", PASSWORD_DEMO)
    pagina.click("button[type=submit]")
    pagina.wait_for_url(f"{base}/panel")


def test_ciudadano_presenta_solicitud_y_mesa_de_partes_la_deriva(servidor, navegador, tmp_path):
    base, _ = servidor
    adjunto = tmp_path / "solicitud.pdf"
    adjunto.write_bytes(b"%PDF-1.4\n% solicitud de prueba e2e\n")

    pagina = navegador.new_page()
    _ingresar(pagina, base, "ciudadano1@correo.test")
    pagina.click("text=Nueva solicitud")
    pagina.select_option("#tipo_procedimiento_id", label="TUPA-04 — Constancia de no adeudo tributario (predial y arbitrios)")
    assert pagina.is_visible("#fichaTupa")
    pagina.fill("#asunto", "Constancia de no adeudo para prueba de extremo a extremo")
    pagina.fill("#descripcion", "Solicito la constancia para un trámite notarial de compraventa.")
    pagina.set_input_files("input[name=adjuntos]", str(adjunto))
    pagina.click("button[type=submit]")
    pagina.wait_for_selector("text=Solicitud registrada con el código")
    codigo = pagina.inner_text("h1 .codigo")
    assert codigo.startswith("EXP-")
    with pagina.expect_download() as descarga:
        pagina.click(".alert-success >> text=Descargar cargo")
    assert descarga.value.suggested_filename == f"Cargo_{codigo}.pdf"
    pagina.context.clear_cookies()

    _ingresar(pagina, base, "mesapartes@sitrado.test")
    pagina.fill(".topbar-search input", codigo)
    pagina.press(".topbar-search input", "Enter")
    pagina.click(f"a.codigo:text('{codigo}')")
    pagina.select_option("#of-derivar", label="GAT — Gerencia de Administración Tributaria")
    pagina.fill("#prov-derivar", "Para emisión de la constancia solicitada.")
    pagina.click("#acc-derivar button[type=submit]")
    pagina.wait_for_selector("text=Expediente derivado a Gerencia de Administración Tributaria")

    pagina.goto(f"{base}/consulta?criterio={codigo}")
    assert "Gerencia de Administración Tributaria" in pagina.inner_text("main")
    pagina.close()


def test_portada_y_modo_oscuro(servidor, navegador):
    base, _ = servidor
    pagina = navegador.new_page()
    pagina.goto(base)
    assert "sin hacer colas" in pagina.inner_text("h1")
    tema_inicial = pagina.get_attribute("html", "data-bs-theme")
    pagina.click("[data-theme-toggle]")
    assert pagina.get_attribute("html", "data-bs-theme") != tema_inicial
    pagina.close()
