"""Punto de entrada WSGI para servidores de producción (gunicorn / waitress)."""
from sitrado import create_app

app = create_app()
