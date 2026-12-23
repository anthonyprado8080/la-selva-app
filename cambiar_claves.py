"""Cambia de una vez las claves de TODOS: administrador, meseros y mesas.

Uso:  python cambiar_claves.py

Genera claves aleatorias seguras, guarda en la base de datos solo su hash y escribe
las claves en texto en CLAVES_NUEVAS.txt (ignorado por git) para que las anotes.
Después de anotarlas en un lugar seguro, BORRA ese archivo.

Las sesiones abiertas de administradores y meseros se cierran solas, porque su clave cambió.
"""
import os

from werkzeug.security import generate_password_hash

from app import app
from extensions import db, obtener_hora_peru
from models import Administrador, Mesa, Mesero
from seguridad import generar_clave

ARCHIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'CLAVES_NUEVAS.txt')


def main():
    lineas = []
    with app.app_context():
        admin = Administrador.query.order_by(Administrador.id).first()
        if admin is None:
            admin = Administrador(usuario='admin', password_hash='')
            db.session.add(admin)
        clave = generar_clave('admin')
        admin.password_hash = generate_password_hash(clave)
        lineas += ['ADMINISTRACIÓN (Caja y gestión)', f'  Clave: {clave}', '']

        lineas.append('MESEROS (nombre -> clave)')
        for mesero in Mesero.query.order_by(Mesero.nombre).all():
            clave = generar_clave('mesero')
            mesero.password_hash = generate_password_hash(clave)
            estado = '' if mesero.activo else '   (inactivo)'
            lineas.append(f'  {mesero.nombre:<20} {clave}{estado}')
        lineas.append('')

        lineas.append('MESAS (para imprimir en la tarjeta de cada mesa)')
        for mesa in Mesa.query.order_by(Mesa.numero).all():
            clave = generar_clave('mesa')
            mesa.password_hash = generate_password_hash(clave)
            lineas.append(f'  Mesa {mesa.numero:<4} {clave}')

        db.session.commit()

    encabezado = [
        'LA SELVA DEL PRADO - CLAVES NUEVAS',
        f'Generadas: {obtener_hora_peru():%d/%m/%Y %H:%M} (hora de Perú)',
        'Anótalas en un lugar seguro y BORRA este archivo. No lo subas a git ni lo compartas.',
        '-' * 60, '',
    ]
    with open(ARCHIVO, 'w', encoding='utf-8') as archivo:
        archivo.write('\n'.join(encabezado + lineas) + '\n')
    print(f'Listo: se cambiaron todas las claves. Están en {ARCHIVO}')


if __name__ == '__main__':
    main()
