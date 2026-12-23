"""Seguridad de La Selva del Prado.

* Clave secreta de la sesión: nunca escrita en el código.
* Política de contraseñas por rol y generador de contraseñas seguras.
* Bloqueo temporal tras varios intentos fallidos de ingreso (fuerza bruta).
* Protección CSRF: cada formulario POST lleva un token que solo conoce la sesión.
* Cabeceras HTTP de seguridad.
"""
import hashlib
import hmac
import os
import secrets
import string
import threading
import time

from flask import request, session

# ------------------------------------------------------------------ clave secreta


def cargar_secret_key(carpeta_instance):
    """SECRET_KEY del entorno; si no hay, una aleatoria guardada en instance/secret_key (fuera de git)."""
    clave = os.environ.get('SECRET_KEY')
    if clave:
        return clave
    ruta = os.path.join(carpeta_instance, 'secret_key')
    os.makedirs(carpeta_instance, exist_ok=True)
    if os.path.exists(ruta):
        with open(ruta, encoding='utf-8') as archivo:
            guardada = archivo.read().strip()
        if guardada:
            return guardada
    nueva = secrets.token_hex(32)
    with open(ruta, 'w', encoding='utf-8') as archivo:
        archivo.write(nueva)
    return nueva


# ------------------------------------------------------------------ contraseñas

# Ninguna clave pasa de 6 caracteres; administración y personal usan exactamente 6.
# Al ser cortas, dependen del bloqueo por intentos fallidos (LimitadorIntentos): no lo quites.
LARGO_MINIMO = {'admin': 6, 'mesero': 6, 'mesa': 4}
LARGO_MAXIMO = 6

CLAVES_PROHIBIDAS = {
    'admin', 'administrador', 'password', 'contraseña', 'contrasena', 'clave', 'qwerty', 'qwerty123',
    '123456', '1234567', '12345678', '123456789', '1234567890', 'abc123', 'abcd1234', '111111', '000000',
    'selva', 'laselva', 'selvadelprado', 'laselvadelprado', 'prado', 'mesero', 'mesero1', 'mesa',
    'selva1', 'selva2', 'selva3', 'selva4', 'selva5', 'admin123', 'admin1234', 'password1', 'iloveyou',
}

# Sin caracteres que se confunden al leerlos en una tarjeta (0/O, 1/l/I).
_LETRAS = 'abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ'
_DIGITOS = '23456789'
_SIMBOLOS = '-_.!@#$%*'


def validar_clave(clave, rol, nombre=None):
    """Devuelve el motivo por el que la clave no sirve, o None si es aceptable."""
    minimo = LARGO_MINIMO[rol]
    if not minimo <= len(clave) <= LARGO_MAXIMO:
        largo = f'{minimo}' if minimo == LARGO_MAXIMO else f'entre {minimo} y {LARGO_MAXIMO}'
        return f'La clave debe tener {largo} caracteres.'
    if clave != clave.strip():
        return 'La clave no puede empezar ni terminar con espacios.'
    if rol == 'mesa':
        return _validar_clave_mesa(clave.casefold())
    if not any(c.isalpha() for c in clave) or not any(c.isdigit() for c in clave):
        return 'La clave debe combinar letras y números.'
    if rol == 'admin' and all(c.isalnum() or c.isspace() for c in clave):
        return 'La clave de administración debe llevar al menos un símbolo, como # o $.'
    simple = clave.casefold()
    if simple in CLAVES_PROHIBIDAS or simple.rstrip(string.digits) in CLAVES_PROHIBIDAS:
        return 'Esa clave es demasiado común. Elige otra.'
    if nombre and nombre.casefold().replace(' ', '') in simple.replace(' ', ''):
        return 'La clave no puede contener el nombre.'
    if len(set(clave)) < 4:
        return 'La clave repite demasiados caracteres.'
    return None


def _validar_clave_mesa(simple):
    """Solo letras o solo números sirven; se rechaza lo que cualquiera probaría primero (1111, 1234, selva1)."""
    seguidas = string.digits + '0', string.digits[::-1], string.ascii_lowercase
    if len(set(simple)) == 1 or simple in CLAVES_PROHIBIDAS or any(simple in s for s in seguidas):
        return 'Esa clave es demasiado fácil de adivinar (como 1234 o 1111). Elige otra.'
    return None


def generar_clave(rol):
    """Contraseña aleatoria que cumple la política del rol (la de mesa, solo números)."""
    largo = {'admin': 6, 'mesero': 6, 'mesa': 5}[rol]
    alfabeto = _DIGITOS if rol == 'mesa' else _LETRAS + _DIGITOS + (_SIMBOLOS if rol == 'admin' else '')
    while True:
        clave = ''.join(secrets.choice(alfabeto) for _ in range(largo))
        if validar_clave(clave, rol) is None:
            return clave


def huella(password_hash):
    """Resumen corto del hash guardado: si la clave cambia, las sesiones abiertas dejan de valer."""
    return hashlib.sha256((password_hash or '').encode()).hexdigest()[:16]


# ------------------------------------------------------------------ intentos de ingreso

MAX_INTENTOS = 5
VENTANA_SEGUNDOS = 15 * 60
BLOQUEO_SEGUNDOS = 15 * 60


class LimitadorIntentos:
    """Cuenta fallos por (formulario, IP). Tras MAX_INTENTOS en la ventana, bloquea un rato."""

    def __init__(self):
        self._fallos = {}
        self._bloqueos = {}
        self._candado = threading.Lock()

    @staticmethod
    def _llave(ambito):
        # remote_addr ya viene corregido por ProxyFix cuando la app corre detrás de Render.
        return f'{ambito}|{request.remote_addr or ""}'

    def minutos_bloqueado(self, ambito):
        """Minutos que faltan para poder reintentar (0 si no está bloqueado)."""
        llave = self._llave(ambito)
        with self._candado:
            hasta = self._bloqueos.get(llave, 0)
            restante = hasta - time.time()
            if restante <= 0:
                self._bloqueos.pop(llave, None)
                return 0
            return max(1, round(restante / 60))

    def registrar_fallo(self, ambito):
        llave = self._llave(ambito)
        ahora = time.time()
        with self._candado:
            recientes = [t for t in self._fallos.get(llave, []) if ahora - t < VENTANA_SEGUNDOS]
            recientes.append(ahora)
            if len(recientes) >= MAX_INTENTOS:
                self._bloqueos[llave] = ahora + BLOQUEO_SEGUNDOS
                recientes = []
            self._fallos[llave] = recientes

    def registrar_exito(self, ambito):
        with self._candado:
            self._fallos.pop(self._llave(ambito), None)


limitador = LimitadorIntentos()


# ------------------------------------------------------------------ CSRF

CAMPO_CSRF = 'csrf_token'


def token_csrf():
    token = session.get(CAMPO_CSRF)
    if not token:
        token = secrets.token_urlsafe(32)
        session[CAMPO_CSRF] = token
    return token


def csrf_valido():
    """False si es un POST/PUT/PATCH/DELETE que no trae el token de la sesión."""
    if request.method in ('GET', 'HEAD', 'OPTIONS'):
        return True
    esperado = session.get(CAMPO_CSRF)
    recibido = request.form.get(CAMPO_CSRF) or request.headers.get('X-CSRFToken', '')
    return bool(esperado and recibido and hmac.compare_digest(esperado, recibido))


def pagina_anterior_segura(por_defecto):
    """La página desde la que se envió el formulario, solo si es de este mismo sitio."""
    anterior = request.referrer or ''
    return anterior if anterior.startswith(request.host_url) else por_defecto


# ------------------------------------------------------------------ cabeceras


def cabeceras_seguras(respuesta):
    respuesta.headers.setdefault('X-Content-Type-Options', 'nosniff')
    respuesta.headers.setdefault('X-Frame-Options', 'DENY')
    respuesta.headers.setdefault('Referrer-Policy', 'same-origin')
    respuesta.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=()')
    if request.is_secure:
        respuesta.headers.setdefault('Strict-Transport-Security', 'max-age=31536000')
    return respuesta
