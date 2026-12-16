"""Punto de entrada del servidor de desarrollo de SITRADO.

Variables de entorno opcionales:
  SITRADO_DEBUG=1      activa el modo depuración (solo en desarrollo)
  SITRADO_HOST / SITRADO_PORT   dirección y puerto de escucha (127.0.0.1:5000)
"""
import os

from sitrado import create_app

app = create_app()

if __name__ == "__main__":
    app.run(
        host=os.environ.get("SITRADO_HOST", "127.0.0.1"),
        port=int(os.environ.get("SITRADO_PORT", "5000")),
        debug=os.environ.get("SITRADO_DEBUG", "0") == "1",
    )
