"""Almacenamiento seguro de adjuntos: extensión permitida + firma binaria (magic bytes)."""
import hashlib
import os
import uuid
import zipfile

from flask import current_app
from werkzeug.utils import secure_filename

# Firmas binarias esperadas para cada extensión permitida.
FIRMAS = {
    "pdf": (b"%PDF",),
    "png": (b"\x89PNG\r\n\x1a\n",),
    "jpg": (b"\xff\xd8\xff",),
    "jpeg": (b"\xff\xd8\xff",),
    "docx": (b"PK\x03\x04",),
}


class ArchivoInvalido(ValueError):
    """El archivo no cumple las reglas de tipo o contenido."""


def extension_de(nombre: str) -> str:
    return nombre.rsplit(".", 1)[1].lower() if "." in nombre else ""


def validar_archivo(file_storage) -> str:
    """Valida extensión y contenido; devuelve la extensión normalizada."""
    nombre = file_storage.filename or ""
    ext = extension_de(nombre)
    permitidas = current_app.config.get("ALLOWED_EXTENSIONS", {"pdf"})
    if ext not in permitidas:
        raise ArchivoInvalido(
            f"'{nombre}': formato no permitido (use {', '.join(sorted(permitidas)).upper()})."
        )
    cabecera = file_storage.stream.read(8)
    file_storage.stream.seek(0)
    if not any(cabecera.startswith(firma) for firma in FIRMAS.get(ext, ())):
        raise ArchivoInvalido(f"'{nombre}': el contenido no corresponde a un archivo {ext.upper()}.")
    if ext == "docx" and not _es_docx(file_storage):
        raise ArchivoInvalido(f"'{nombre}': no es un documento Word (.docx) válido.")
    return ext


def _es_docx(file_storage) -> bool:
    try:
        with zipfile.ZipFile(file_storage.stream) as paquete:
            valido = "[Content_Types].xml" in paquete.namelist() and any(
                n.startswith("word/") for n in paquete.namelist())
    except zipfile.BadZipFile:
        valido = False
    file_storage.stream.seek(0)
    return valido


def guardar_archivo(file_storage) -> dict:
    """Guarda el archivo con nombre aleatorio y devuelve sus metadatos."""
    ext = validar_archivo(file_storage)
    carpeta = current_app.config["UPLOAD_FOLDER"]
    os.makedirs(carpeta, exist_ok=True)
    nombre_unico = f"{uuid.uuid4().hex}.{ext}"
    destino = os.path.join(carpeta, nombre_unico)
    file_storage.save(destino)
    digest = hashlib.sha256()
    with open(destino, "rb") as fh:
        for bloque in iter(lambda: fh.read(65536), b""):
            digest.update(bloque)
    nombre_visible = secure_filename(file_storage.filename) or f"documento.{ext}"
    return {
        "nombre_original": nombre_visible[:220],
        "nombre_archivo": nombre_unico,
        "tamano_bytes": os.path.getsize(destino),
        "sha256": digest.hexdigest(),
    }
