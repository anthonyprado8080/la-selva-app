"""Roles de acceso de La Selva del Prado.

* Cliente        -> entra a una mesa con su clave: ve la carta y pide a su nombre.
* Mesero         -> atiende cualquier mesa, toma pedidos, corrige y separa cuentas, entrega lo que sale de cocina.
* Cocina         -> ve las comandas que llegan y marca cuándo empiezan y cuándo están listas.
* Cajero         -> cobra, emite boletas y cierra la caja del turno. También ve el salón.
* Administrador  -> todo lo anterior, más carta, mesas, equipo, reportes y datos del negocio.

Las rutas se protegen con los decoradores de este módulo. Si alguien con otro
rol intenta entrar, ve la página «Acceso restringido» (HTTP 403) que explica
qué puede hacer su rol, en lugar de un error genérico.
"""
from functools import wraps

from flask import g, redirect, render_template, session, url_for

from extensions import db, obtener_hora_peru
from models import Administrador, Mesero
from seguridad import huella

NOMBRES_ROL = {'admin': 'Administrador', 'cajero': 'Cajero', 'mesero': 'Mesero', 'cocina': 'Cocina',
               'cliente': 'Cliente'}

PERMISOS = {
    'cliente': {
        'puede': ['Ver la carta de su mesa', 'Pedir a su propio nombre', 'Ver lo que lleva su cuenta'],
        'no_puede': ['Cobrar ni ver boletas', 'Entrar al salón o a cocina', 'Entrar a Administración'],
    },
    'mesero': {
        'puede': ['Atender cualquier mesa sin su clave', 'Tomar pedidos y corregir cantidades',
                  'Separar la cuenta de una mesa por persona', 'Registrar reservas con los platos de cada persona',
                  'Entregar lo que cocina marca como listo'],
        'no_puede': ['Cobrar ni emitir boletas', 'Cambiar la carta o los precios', 'Entrar a Administración'],
    },
    'cocina': {
        'puede': ['Ver las comandas en el orden en que llegan', 'Marcar cuándo empieza cada preparación',
                  'Avisar al salón cuando un pedido está listo'],
        'no_puede': ['Tomar pedidos ni cobrar', 'Cambiar la carta', 'Entrar a Administración'],
    },
    'cajero': {
        'puede': ['Cobrar en efectivo, Yape/Plin, tarjeta o transferencia', 'Emitir e imprimir boletas',
                  'Cerrar la caja del turno', 'Ver el salón y separar cuentas'],
        'no_puede': ['Cambiar la carta o los precios', 'Gestionar mesas y equipo', 'Ver los reportes'],
    },
    'admin': {
        'puede': ['Todo lo que hacen mesero, cocina y caja', 'Gestionar carta, categorías, mesas y equipo',
                  'Ver reportes de ventas y anulaciones', 'Editar los datos del negocio'],
        'no_puede': [],
    },
}

# Página de inicio de cada rol después de ingresar.
INICIO_ROL = {'admin': 'admin_dashboard', 'cajero': 'admin_dashboard', 'mesero': 'panel_mesero',
              'cocina': 'cocina.pantalla'}

CLAVES_SESION_PERSONAL = ('mesero_id', 'mesero_nombre', 'mesero_huella', 'mesa_id', 'mesa_numero', 'cuenta_id',
                          'cliente_nombre')


# ------------------------------------------------------------------ administración

def iniciar_sesion_admin(admin):
    session['admin_id'] = admin.id
    session['admin_huella'] = huella(admin.password_hash)
    g.pop('_admin_ok', None)


def cerrar_sesion_admin():
    for clave in ('admin_id', 'admin_huella', 'admin_logged_in'):
        session.pop(clave, None)
    g.pop('_admin_ok', None)


def admin_activo():
    """True si la sesión es de administración y la clave no cambió desde que se ingresó."""
    if '_admin_ok' in g:
        return g._admin_ok
    admin_id = session.get('admin_id')
    ok = False
    if admin_id:
        admin = db.session.get(Administrador, admin_id)
        ok = admin is not None and session.get('admin_huella') == huella(admin.password_hash)
        if not ok:
            cerrar_sesion_admin()
    else:
        session.pop('admin_logged_in', None)  # sesiones del sistema anterior: ya no valen
    g._admin_ok = ok
    return ok


# ------------------------------------------------------------------ personal

def iniciar_sesion_personal(persona):
    for clave in CLAVES_SESION_PERSONAL:
        session.pop(clave, None)
    session['mesero_id'] = persona.id
    session['mesero_nombre'] = persona.nombre
    session['mesero_huella'] = huella(persona.password_hash)
    persona.ultimo_acceso = obtener_hora_peru()
    db.session.commit()
    g.pop('_personal', None)


def cerrar_sesion_personal():
    for clave in CLAVES_SESION_PERSONAL:
        session.pop(clave, None)
    g.pop('_personal', None)


def personal_actual():
    """La persona del equipo con sesión abierta, o None. Si la desactivaron o le cambiaron la clave, su sesión deja de valer."""
    if '_personal' in g:
        return g._personal
    persona = None
    persona_id = session.get('mesero_id')
    if persona_id:
        persona = db.session.get(Mesero, persona_id)
        if persona is None or not persona.activo or session.get('mesero_huella') != huella(persona.password_hash):
            cerrar_sesion_personal()
            persona = None
    g._personal = persona
    return persona


# Nombre histórico: quien toma pedidos en el salón.
mesero_actual = personal_actual


def rol_actual():
    """El rol con más permisos de la sesión: admin > personal (cajero, mesero, cocina) > cliente."""
    if admin_activo():
        return 'admin'
    persona = personal_actual()
    if persona is not None:
        return persona.rol if persona.rol in NOMBRES_ROL else 'mesero'
    if session.get('mesa_id'):
        return 'cliente'
    return None


def nombre_usuario_actual():
    """Cómo queda registrado quien hace una acción (historiales, anulaciones, cobros)."""
    if admin_activo():
        return 'Administración'
    persona = personal_actual()
    if persona is not None:
        return persona.nombre
    return f"Cliente · Mesa {session.get('mesa_numero')}" if session.get('mesa_id') else 'Sistema'


def es_personal():
    return rol_actual() in ('admin', 'cajero', 'mesero', 'cocina')


def acceso_denegado(seccion, quien_puede):
    rol = rol_actual()
    return render_template('acceso_denegado.html', rol=rol, nombre_rol=NOMBRES_ROL.get(rol, ''),
                           permisos=PERMISOS.get(rol), seccion=seccion, quien_puede=quien_puede,
                           inicio=url_for(INICIO_ROL[rol]) if rol in INICIO_ROL else None), 403


def requiere_rol(*roles, seccion, quien_puede, login='login_mesero'):
    """Decorador: solo deja pasar a los roles indicados."""
    def decorador(vista):
        @wraps(vista)
        def envoltura(*args, **kwargs):
            rol = rol_actual()
            if rol in roles:
                return vista(*args, **kwargs)
            if rol in (None, 'cliente'):
                return redirect(url_for(login))
            return acceso_denegado(seccion, quien_puede)
        return envoltura
    return decorador


solo_admin = requiere_rol('admin', seccion='Administración', quien_puede='el administrador', login='admin_login')
caja_requerida = requiere_rol('admin', 'cajero', seccion='la caja', quien_puede='el cajero y el administrador')
personal_requerido = requiere_rol('admin', 'cajero', 'mesero', seccion='el salón',
                                  quien_puede='los meseros, la caja y el administrador')
cocina_requerida = requiere_rol('admin', 'cocina', seccion='la pantalla de cocina',
                                quien_puede='el personal de cocina y el administrador')
entrega_requerida = requiere_rol('admin', 'cajero', 'mesero', 'cocina', seccion='las comandas',
                                 quien_puede='el personal en turno')
