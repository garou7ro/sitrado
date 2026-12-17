# SITRADO — Sistema Web de Trámite Documentario y Mesa de Partes Virtual

[![Pruebas](https://img.shields.io/badge/pruebas-59%20aprobadas-16a34a)](#pruebas-automatizadas)
[![Cobertura](https://img.shields.io/badge/cobertura-97%25-16a34a)](#pruebas-automatizadas)
![Python](https://img.shields.io/badge/python-3.10%2B-123a6b)
![Flask](https://img.shields.io/badge/flask-3.x-123a6b)

Sistema web para la gestión integral del trámite documentario de una municipalidad distrital de la región Puno:
mesa de partes virtual y presencial, derivaciones con proveído, control de plazos del TUPA en días hábiles,
alertas, consulta ciudadana, reportes y bitácora de auditoría.

> Proyecto 5 — Trabajo final de **Gestión de Proyectos (070182)**, Escuela Profesional de Ingeniería de Software y
> Sistemas, Universidad Nacional de Juliaca, semestre 2026-2. El script de carga (`seed.py`) genera únicamente datos de
> prueba; ningún dato corresponde a personas reales.

- **Repositorio:** <https://github.com/garou7ro/sitrado>
- **Video de demostración (1 min 54 s):** [Video_Demostracion_SITRADO.mp4](Video_Demostracion_SITRADO.mp4)

---

## Funcionalidades

| Módulo | Descripción |
|---|---|
| Mesa de partes virtual y presencial | Registro con adjuntos (PDF, PNG, JPG, DOCX) validados por extensión **y** firma binaria, huella SHA-256 |
| Numeración y cargo | Código `EXP-AAAA-NNNNN` y **cargo de recepción en PDF con código QR** de verificación pública |
| Plazos TUPA | Fecha límite en **días hábiles** excluyendo fines de semana y feriados administrables; suspensión del plazo durante la subsanación (Ley N.° 27444) |
| Flujo del expediente | Máquina de estados: `registrado → en trámite → observado ⇄ subsanado → atendido → archivado` (o `anulado`) |
| Derivación y asignación | Entre oficinas con proveído, asignación a servidores e **historial completo** + hoja de ruta en PDF |
| Alertas y notificaciones | Plazos por vencer y vencidos, observaciones y respuestas; notificación interna y por correo |
| Consulta ciudadana | Por código o DNI, sin iniciar sesión, con **datos personales enmascarados** (Ley N.° 29733); API JSON |
| Panel de indicadores | KPI por rol, semáforo de plazos, tendencia de 30 días, carga por oficina |
| Reportes | 5 reportes con filtros (fechas, oficina, TUPA, estado, modalidad) exportables a **PDF y Excel** (con gráfico) |
| Administración | Oficinas, procedimientos TUPA, usuarios y roles, días inhábiles — con **baja lógica** |
| Auditoría | Bitácora de quién hizo qué, cuándo y desde qué IP; exportable a Excel |

### Roles

| Rol | Alcance |
|---|---|
| Administrador | Toda la entidad, configuración y auditoría |
| Mesa de Partes | Registro presencial, derivación, observación, archivo y anulación |
| Jefe de Oficina | Expedientes de su oficina: asignar, observar, atender, archivar, reportes de su oficina |
| Servidor público | Expedientes de su oficina sin asignar o asignados a él: observar y atender |
| Ciudadano | Sus propios trámites: presentar, subsanar, descargar cargo y consultar |

## Requisitos

- Python **3.10 o superior** (probado con 3.10, 3.12 y 3.13)
- **MySQL 8.0 o superior** (servidor local o contenedor Docker)
- Navegador moderno (Chrome, Firefox, Edge o Safari)
- No requiere internet: Bootstrap, iconos y Chart.js se sirven localmente desde `sitrado/static/vendor/`.

## Instalación y ejecución local

**Base de datos MySQL (una sola vez)**

```sql
CREATE DATABASE sitrado CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE DATABASE sitrado_test CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER 'sitrado'@'localhost' IDENTIFIED BY 'sitrado';
CREATE USER 'sitrado'@'127.0.0.1' IDENTIFIED BY 'sitrado';
GRANT ALL PRIVILEGES ON sitrado.* TO 'sitrado'@'localhost', 'sitrado'@'127.0.0.1';
GRANT ALL PRIVILEGES ON sitrado_test.* TO 'sitrado'@'localhost', 'sitrado'@'127.0.0.1';
FLUSH PRIVILEGES;
```

**Linux / macOS**

```bash
git clone https://github.com/garou7ro/sitrado.git
cd sitrado
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # ajuste DATABASE_URL si usa credenciales distintas
python seed.py          # crea las tablas en MySQL y carga los datos de prueba
python run.py
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/garou7ro/sitrado.git
cd sitrado
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
python seed.py
python run.py
```

Abrir **http://127.0.0.1:5000**.

### Cuentas de prueba

Todas usan la contraseña **`Sitrado2026*`**. En la pantalla de ingreso, el recuadro *Acceso rápido por perfil*
completa las credenciales con un clic.

| Rol | Correo | DNI |
|---|---|---|
| Administrador | `admin@sitrado.test` | 70100001 |
| Mesa de Partes | `mesapartes@sitrado.test` | 70100002 |
| Jefe de Oficina (GIDU) | `jefe.gidu@sitrado.test` | 70100003 |
| Servidor público (GIDU) | `servidor.gidu@sitrado.test` | 70100007 |
| Ciudadano | `ciudadano1@correo.test` | 45123678 |

> Los datos de prueba se generan con fechas relativas al día en que se ejecuta `seed.py`; vuelva a ejecutarlo antes de
> una demostración para que el semáforo de plazos refleje la fecha actual.

### Variables de entorno

Copie `.env.example` como `.env` y ajuste: `DATABASE_URL` (cadena de conexión MySQL `mysql+pymysql://usuario:clave@host:3306/sitrado?charset=utf8mb4`),
`TEST_DATABASE_URL` (esquema MySQL para `pytest`), `SITRADO_SECRET_KEY`, `SITRADO_MODO_DEMO`
(muestra el enlace de recuperación en pantalla cuando no hay SMTP y habilita el acceso rápido; use `0` en producción),
`SITRADO_COOKIE_SECURE`, `SITRADO_PROXIES` y `SITRADO_DEBUG`.

### Comandos de consola

```bash
flask --app run seed       # recrea la base de datos de prueba
flask --app run alertas    # genera alertas de plazo (para una tarea programada diaria)
```

## Pruebas automatizadas

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium     # solo para las pruebas de extremo a extremo
pytest --cov=sitrado --cov-report=term-missing
```

59 pruebas (unitarias, integración, seguridad y E2E con Chromium) · **cobertura 97 %**. La integración continua
(`.github/workflows/ci.yml`) ejecuta la suite en Python 3.10 y 3.12 y exige un mínimo de 80 %.

## Arquitectura

```text
01_Software/
├── run.py · wsgi.py · seed.py          # servidor de desarrollo, WSGI y carga de datos
├── sitrado/
│   ├── __init__.py                    # fábrica de la app, errores, cabeceras, CLI
│   ├── config.py · extensions.py      # configuración y extensiones (SQLAlchemy, Login, CSRF)
│   ├── models.py                      # 10 tablas normalizadas con FK y CHECK
│   ├── security.py                    # RBAC, alcance por oficina, CSP, limitador
│   ├── demo.py                        # generador de datos de prueba
│   ├── blueprints/                    # public · auth · panel · expedientes · reportes · admin
│   ├── services/                      # workflow · plazos · notificaciones · auditoría · reportes · pdf · excel · archivos
│   ├── templates/                     # Jinja2 (layouts, macros y vistas por módulo)
│   └── static/                        # css, js (sin scripts en línea) y librerías locales
├── tests/                             # pytest + Playwright (sobre MySQL)
└── Dockerfile · docker-compose.yml · .github/workflows/ci.yml
```

## Seguridad

Contraseñas con hash (Werkzeug) · control de acceso por rol **y por oficina** · CSRF global · Content-Security-Policy
sin scripts en línea · bloqueo tras 5 intentos fallidos · sesiones invalidadas al cambiar la contraseña · recuperación con
enlace firmado de un solo uso · validación de adjuntos por firma binaria · protección contra inyección de fórmulas en Excel
· limitación de frecuencia en la consulta pública · bitácora de auditoría.

## Despliegue con Docker Compose (opcional)

```bash
docker compose up -d --build
docker compose exec web python seed.py   # carga inicial de datos de demostración
```

Detrás de un proxy inverso con HTTPS defina `SITRADO_COOKIE_SECURE=1` y `SITRADO_PROXIES=1`.

## Librerías de terceros

| Librería | Licencia | Uso |
|---|---|---|
| Flask, Werkzeug, Jinja2, itsdangerous | BSD-3-Clause | Framework web, utilidades WSGI, plantillas, tokens firmados |
| Flask-SQLAlchemy / SQLAlchemy | BSD-3-Clause / MIT | ORM y persistencia |
| PyMySQL, cryptography | MIT / Apache-2.0 | Conector MySQL 8 para Python y autenticación segura |
| Flask-Login | MIT | Sesiones de usuario |
| Flask-WTF | BSD-3-Clause | Protección CSRF |
| ReportLab | BSD | PDF (cargo, hoja de ruta, reportes) |
| qrcode, Pillow | BSD / HPND | Código QR de verificación |
| OpenPyXL | MIT | Exportación a Excel con gráfico |
| Bootstrap 5.3, Bootstrap Icons 1.11 | MIT | Interfaz adaptable e iconografía |
| Chart.js 4.4 | MIT | Gráficos del panel y reportes |
| pytest, pytest-cov, Playwright | MIT / Apache-2.0 | Pruebas automatizadas |
| Gunicorn / Waitress | MIT / ZPL | Servidor WSGI de producción |

Declaración de uso de IA: se utilizó Claude (Anthropic) como asistente de revisión, refactorización y pruebas; el
equipo revisó y validó todo el código (ver el Informe del proyecto, sección 11.5).
