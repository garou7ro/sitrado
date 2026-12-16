"""Recrea la base de datos con datos ficticios de demostración.

Uso:  python seed.py        (equivale a:  flask --app run seed)
"""
from sitrado import create_app
from sitrado.demo import poblar_base_datos

if __name__ == "__main__":
    app = create_app()
    with app.app_context():
        print(f"Base de datos SITRADO poblada: {poblar_base_datos()}")
