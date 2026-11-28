"""Roles de acceso de La Selva del Prado.

* Cliente        -> entra a una mesa con su clave: ve la carta, pide a su nombre y gira la ruleta.
* Mesero         -> entra con su nombre y clave: atiende cualquier mesa, toma pedidos,
                    corrige cuentas abiertas y las separa por persona. No cobra ni administra.
* Administrador  -> todo lo anterior, más caja, cobros, boletas, carta, mesas, meseros y ruleta.

Las rutas se protegen con los decoradores de este módulo. Si alguien con otro
rol intenta entrar, ve la página «Acceso restringido» (HTTP 403) que explica
qué puede hacer su rol, en lugar de un error genérico.
"""
from functools import wraps

from flask import redirect, render_template, session, url_for

from extensions import db
from models import Mesero

NOMBRES_ROL = {'admin': 'Administrador', 'mesero': 'Mesero', 'cliente': 'Cliente'}

# Lo que muestra la pantalla de inicio y la página de acceso restringido
PERMISOS = {
    'cliente': {
        'puede': ['Ver la carta de su mesa', 'Pedir a su propio nombre', 'Girar la Ruleta de la Suerte'],
        'no_puede': ['Cobrar ni ver boletas', 'Entrar al panel de meseros', 'Entrar a Administración'],
    },
    'mesero': {
        'puede': ['Atender cualquier mesa sin su clave', 'Tomar pedidos y corregir cantidades',
                  'Separar la cuenta de una mesa por persona'],
        'no_puede': ['Cobrar ni emitir boletas', 'Cambiar la carta o los precios', 'Entrar a Administración'],
    },
    'admin': {
        'puede': ['Todo lo que hace el mesero', 'Cobrar e imprimir boletas', 'Gestionar carta, mesas, meseros y ruleta',
                  'Ver la caja y hacer el cierre del día'],
        'no_puede': [],
    },
}


def mesero_actual():
    """El mesero con sesión abierta, o None. Si el admin lo desactivó, su sesión deja de valer."""
    mesero_id = session.get('mesero_id')
    if not mesero_id:
        return None
    mesero = db.session.get(Mesero, mesero_id)
    if mesero is None or not mesero.activo:
        # También se cierra la mesa que abrió: la abrió sin clave gracias a su rol de mesero
        for clave in ('mesero_id', 'mesero_nombre', 'mesa_id', 'mesa_numero', 'cuenta_id'):
            session.pop(clave, None)
        return None
    return mesero


def rol_actual():
    """El rol con más permisos de la sesión: admin > mesero > cliente."""
    if session.get('admin_logged_in'):
        return 'admin'
    if session.get('mesero_id'):
        return 'mesero'
    if session.get('mesa_id'):
        return 'cliente'
    return None


def es_personal():
    return bool(session.get('admin_logged_in')) or mesero_actual() is not None


def acceso_denegado(seccion, quien_puede):
    rol = rol_actual()
    return render_template('acceso_denegado.html', rol=rol, nombre_rol=NOMBRES_ROL.get(rol, ''),
                           permisos=PERMISOS.get(rol), seccion=seccion, quien_puede=quien_puede), 403


def solo_admin(vista):
    """Caja, cobros, carta, mesas, meseros y ruleta: solo el administrador."""
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if session.get('admin_logged_in'):
            return vista(*args, **kwargs)
        if rol_actual() is None:
            return redirect(url_for('admin_login'))
        return acceso_denegado('Administración', 'el administrador')
    return envoltura


def personal_requerido(vista):
    """Panel de meseros y edición de cuentas abiertas: meseros y administrador."""
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if es_personal():
            return vista(*args, **kwargs)
        if rol_actual() is None:
            return redirect(url_for('login_mesero'))
        return acceso_denegado('el panel de meseros', 'los meseros y el administrador')
    return envoltura
