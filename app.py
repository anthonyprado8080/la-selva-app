"""La Selva del Prado — sistema web del restaurante y recreo campestre.

Carta digital por mesa, salón para meseros, pantalla de cocina, caja con boletas y cierres,
reportes de ventas y página pública del negocio. Hecho con Flask + SQLite.
"""
import base64
import json
import math
import mimetypes
import os
import re
import uuid
from datetime import timedelta

from flask import Flask, Response, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.exceptions import RequestEntityTooLarge
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

import cocina
import reportes
import reservas
import sitio
from acceso import (INICIO_ROL, NOMBRES_ROL, PERMISOS, admin_activo, caja_requerida, cerrar_sesion_admin,
                    cerrar_sesion_personal, iniciar_sesion_admin, iniciar_sesion_personal, mesero_actual,
                    nombre_usuario_actual, personal_actual, personal_requerido, rol_actual, solo_admin)
from cuentas import (NUMERO_ABSURDO, buscar_cuenta_por_nombre, cerrar_cambios, cuentas_abiertas, leer_cantidad, limpiar_nombre_cuenta, quitar_unidades,
                     recalcular_total, sumar_uno)
from extensions import db, obtener_hora_peru
from models import (CUENTA_SIN_NOMBRE, FOTO_GENERICA, FOTO_PENDIENTE, LARGO_NOMBRE_CUENTA, LARGO_OPERACION, METODOS_PAGO,
                    ROLES_PERSONAL, Administrador, Anulacion, Categoria, CierreCaja, Comanda, DetallePedido, Mesa, Mesero, Pedido,
                    Plato, ReservaPlato, actualizar_esquema)
from seguridad import (CAMPO_CSRF, cabeceras_seguras, cargar_secret_key, csrf_valido, generar_clave, limitador,
                       pagina_anterior_segura, token_csrf, validar_clave)

# ==========================================
# 1. CONFIGURACIÓN
# ==========================================
app = Flask(__name__)
basedir = os.path.abspath(os.path.dirname(__file__))

# Dónde corre: 'pythonanywhere' (lo define el archivo WSGI), 'render' o vacío (tu computadora).
PROVEEDOR = os.environ.get('SELVA_PRODUCCION', '').strip().lower() or ('render' if os.environ.get('RENDER') else '')
EN_PRODUCCION = bool(PROVEEDOR)


class IpRealDelProxy:
    """Detrás de PythonAnywhere o Render, la IP y el protocolo reales llegan en cabeceras del proxy."""

    def __init__(self, wsgi_app):
        self.wsgi_app = wsgi_app

    def __call__(self, environ, start_response):
        ip_real = environ.get('HTTP_X_REAL_IP') or environ.get('HTTP_X_FORWARDED_FOR', '').split(',')[-1].strip()
        if ip_real:
            environ['REMOTE_ADDR'] = ip_real
        if environ.get('HTTP_X_FORWARDED_PROTO') in ('http', 'https'):
            environ['wsgi.url_scheme'] = environ['HTTP_X_FORWARDED_PROTO']
        return self.wsgi_app(environ, start_response)


if EN_PRODUCCION:
    app.wsgi_app = IpRealDelProxy(app.wsgi_app)

app.secret_key = cargar_secret_key(os.path.join(basedir, 'instance'))
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,          # el JavaScript de la página no puede leer la cookie
    SESSION_COOKIE_SAMESITE='Lax',         # otros sitios no pueden enviar formularios con tu sesión
    SESSION_COOKIE_SECURE=EN_PRODUCCION,   # en producción la cookie solo viaja por HTTPS
    PERMANENT_SESSION_LIFETIME=timedelta(hours=12),  # una sesión robada caduca sola al terminar el turno
    MAX_CONTENT_LENGTH=10 * 1024 * 1024,   # fotos de hasta 10 MB
    SQLALCHEMY_DATABASE_URI='sqlite:///' + os.path.join(basedir, 'instance', 'database.db'),
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    UPLOAD_FOLDER=os.path.join(basedir, 'static', 'uploads'),
)

db.init_app(app)
app.register_blueprint(cocina.bp)
app.register_blueprint(reportes.bp)
app.register_blueprint(reservas.bp)
app.register_blueprint(sitio.bp)

EXTENSIONES_IMAGEN = ('.jpg', '.jpeg', '.png', '.webp')


# ==========================================
# 2. PETICIONES, PLANTILLAS Y UTILIDADES
# ==========================================
@app.before_request
def proteger_formularios():
    """Todo formulario POST debe traer el token CSRF de la sesión."""
    session.permanent = True
    if not csrf_valido():
        flash('La página había expirado. Vuelve a intentarlo.', 'error')
        return redirect(pagina_anterior_segura(url_for('home')))


@app.url_defaults
def version_de_estaticos(endpoint, valores):
    """Estilos y scripts llevan su fecha en la dirección: al publicar un cambio, ningún celular usa el archivo viejo."""
    if endpoint == 'static' and valores.get('filename', '').endswith(('.css', '.js')):
        try:
            valores['v'] = int(os.path.getmtime(os.path.join(app.static_folder, valores['filename'])))
        except OSError:
            pass


app.after_request(cabeceras_seguras)
app.jinja_env.globals['csrf_token'] = token_csrf
app.jinja_env.globals['CAMPO_CSRF'] = CAMPO_CSRF


@app.context_processor
def datos_de_sesion():
    """Disponibles en todas las plantillas: quién usa la página y los datos del negocio."""
    rol = rol_actual()
    if 'negocio' not in g:
        g.negocio = sitio.datos_negocio()
    return {'rol': rol, 'nombre_rol': NOMBRES_ROL.get(rol, ''), 'mesero_nombre': session.get('mesero_nombre'),
            'negocio': g.negocio, 'inicio_rol': url_for(INICIO_ROL[rol]) if rol in INICIO_ROL else None,
            'metodos_pago': METODOS_PAGO, 'roles_personal': ROLES_PERSONAL}


@app.template_filter('soles')
def formato_soles(valor):
    """12.5 -> 'S/ 12.50'. Un único formato de moneda para toda la interfaz."""
    try:
        return f"S/ {float(valor or 0):,.2f}"
    except (TypeError, ValueError):
        return 'S/ 0.00'


@app.template_filter('inicial')
def inicial(texto):
    """Primera letra en mayúscula para los avatares ('ana' -> 'A')."""
    texto = (texto or '').strip()
    return texto[:1].upper() if texto else '·'


@app.template_filter('foto')
def foto_url(imagen):
    """Ruta pública de la foto de un producto: enlace externo, foto de la carta o foto subida."""
    if not imagen or FOTO_GENERICA in imagen:
        imagen = FOTO_PENDIENTE
    if imagen.startswith(('http://', 'https://')):
        return imagen
    if imagen.startswith('img/'):
        return url_for('static', filename=imagen)
    return url_for('static', filename='uploads/' + imagen)


@app.template_filter('minutos_desde')
def minutos_desde(momento):
    if not momento:
        return 0
    return max(0, int((obtener_hora_peru() - momento).total_seconds() // 60))


def leer_importe(texto):
    """Convierte el texto de un formulario a soles con 2 decimales; None si no es un número válido."""
    try:
        valor = float(str(texto).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None
    return round(valor, 2) if math.isfinite(valor) else None


def parece_numero_de_tarjeta(texto):
    """13 a 19 dígitos que cumplen el algoritmo de Luhn: una tarjeta, no un número de operación."""
    digitos = re.sub(r'[\s-]', '', texto)
    if not re.fullmatch(r'[0-9]{13,19}', digitos):
        return False
    suma = 0
    for i, d in enumerate(reversed(digitos)):
        n = int(d) * (2 if i % 2 else 1)
        suma += n - 9 if n > 9 else n
    return suma % 10 == 0


def guardar_imagen_subida(imagen_file):
    """Valida y guarda una imagen subida. Devuelve (nombre_archivo, error)."""
    if not imagen_file or imagen_file.filename == '':
        return None, None
    filename = secure_filename(imagen_file.filename)
    ext = os.path.splitext(filename)[1].lower()
    if ext not in EXTENSIONES_IMAGEN:
        return None, 'La foto debe ser JPG, PNG o WEBP.'
    unique_filename = f"{uuid.uuid4().hex[:8]}_{filename or 'plato' + ext}"
    imagen_file.save(os.path.join(app.config['UPLOAD_FOLDER'], unique_filename))
    return unique_filename, None


def mesas_en_servicio():
    return Mesa.query.filter_by(activa=True).order_by(Mesa.numero).all()


def destino_panel():
    """A dónde volver después de editar una cuenta: el panel desde el que se hizo el cambio."""
    volver = request.values.get('volver', '')
    if volver == 'admin' and rol_actual() in ('admin', 'cajero'):
        return url_for('admin_dashboard')
    if volver == 'carta' and 'mesa_id' in session:
        return url_for('ver_carta')
    return url_for('panel_mesero')


def volver_a(ancla):
    return redirect(url_for('admin_dashboard') + '#' + ancla)


# ==========================================
# 3. PÁGINAS PÚBLICAS Y CLIENTE
# ==========================================
@app.route('/')
def home():
    return render_template('welcome.html', **sitio.datos_portada())


@app.route('/login-mesa', methods=['GET', 'POST'])
def login_mesa():
    """El cliente entra en dos pasos: primero su nombre, luego su mesa."""
    al_paso_mesa = url_for('login_mesa', paso='mesa')
    if request.method == 'POST' and 'numero_mesa' not in request.form:
        nombre = limpiar_nombre_cuenta(request.form.get('nombre'))
        if not nombre:
            flash('Escribe tu nombre para continuar.', 'error')
            return redirect(url_for('login_mesa'))
        if nombre.islower():
            nombre = nombre.title()
        if nombre != session.get('cliente_nombre'):
            session.pop('cuenta_id', None)  # otra persona: que no siga pidiendo en la cuenta anterior
        session['cliente_nombre'] = nombre
        return redirect(al_paso_mesa)

    if request.method == 'POST':
        if not session.get('cliente_nombre'):
            flash('Primero escribe tu nombre.', 'error')
            return redirect(url_for('login_mesa'))
        if (minutos := limitador.minutos_bloqueado('mesa')):
            flash(f'Demasiados intentos fallidos. Espera {minutos} min o pídele ayuda a tu mesero.', 'error')
            return redirect(al_paso_mesa)
        numero_mesa = request.form.get('numero_mesa', type=int)
        password = request.form.get('password', '')
        mesa = Mesa.query.filter_by(numero=numero_mesa, activa=True).first() if numero_mesa is not None else None

        if mesa and check_password_hash(mesa.password_hash, password):
            limitador.registrar_exito('mesa')
            session['mesa_id'] = mesa.id
            session['mesa_numero'] = mesa.numero
            session.pop('cuenta_id', None)
            return redirect(url_for('ver_carta'))
        limitador.registrar_fallo('mesa')
        flash('Esa clave no corresponde a la mesa que elegiste. Revisa las dos.', 'error')
        return redirect(url_for('login_mesa', paso='mesa', mesa=numero_mesa))

    nombre = session.get('cliente_nombre')
    return render_template('login_mesa.html', mesas=mesas_en_servicio(), nombre=nombre, largo_nombre=LARGO_NOMBRE_CUENTA,
                           paso=2 if nombre and request.args.get('paso') == 'mesa' else 1,
                           elegida=request.args.get('mesa', type=int))


def nombre_del_cliente():
    """Nombre que escribió al entrar; None si quien pide es del personal."""
    return session.get('cliente_nombre') if rol_actual() == 'cliente' else None


@app.route('/carta')
def ver_carta():
    if 'mesa_id' not in session:
        return redirect(url_for('login_mesa'))
    if rol_actual() == 'cocina':
        return redirect(url_for('cocina.pantalla'))

    mesa_id = session['mesa_id']
    cuentas = cuentas_abiertas(mesa_id)
    cliente = nombre_del_cliente()
    propia = buscar_cuenta_por_nombre(mesa_id, cliente) if cliente else None
    if cliente:
        sugerida = propia.id if propia else None  # quien entró con su nombre pide en su cuenta, no en la de otro
    else:
        sugerida = next((c.id for c in cuentas if c.id == session.get('cuenta_id')), None)
        if sugerida is None and len(cuentas) == 1:
            sugerida = cuentas[0].id

    # «Más pedido»: los 3 productos con más unidades vendidas (mínimo 3), según los pedidos reales.
    unidades = db.func.sum(DetallePedido.cantidad)
    mas_vendidos = (db.session.query(DetallePedido.plato_id, unidades)
                    .group_by(DetallePedido.plato_id).order_by(unidades.desc()).limit(3).all())
    populares = {plato_id for plato_id, total in mas_vendidos if (total or 0) >= 3}

    desde = obtener_hora_peru() - timedelta(hours=cocina.VENTANA_HORAS)
    seguimiento = (Comanda.query.filter(Comanda.mesa_id == mesa_id, Comanda.fecha_hora >= desde,
                                        Comanda.estado != 'Entregado')
                   .order_by(Comanda.fecha_hora.desc()).all())

    return render_template('index.html',
                           populares=populares,
                           mesa_numero=session.get('mesa_numero'),
                           secciones=sitio.carta_por_categoria(),
                           cuentas=cuentas,
                           cuenta_sugerida=sugerida,
                           cliente=cliente,
                           propia=propia,
                           seguimiento=[c for c in seguimiento if c.detalles],
                           total_mesa=round(sum(c.total for c in cuentas), 2),
                           largo_nombre=LARGO_NOMBRE_CUENTA)


@app.route('/enviar-pedido', methods=['POST'])
def enviar_pedido():
    if 'mesa_id' not in session:
        return redirect(url_for('login_mesa'))

    mesa_id = session['mesa_id']
    platos_pedidos = []

    for clave, valor in request.form.items():
        if not clave.startswith('plato_'):
            continue
        id_plato, cantidad = leer_cantidad(clave.split('_', 1)[1]), leer_cantidad(valor)
        if cantidad is None:
            flash('Una de las cantidades no es un número válido. Revisa tu pedido y envíalo otra vez.', 'error')
            return redirect(url_for('ver_carta'))
        if not cantidad or not id_plato:
            continue
        plato_db = db.session.get(Plato, id_plato)
        if plato_db and plato_db.disponible:
            platos_pedidos.append((plato_db, cantidad))

    if not platos_pedidos:
        flash('Debes seleccionar al menos un producto.', 'error')
        return redirect(url_for('ver_carta'))

    eleccion = request.form.get('cuenta', 'nueva')
    if eleccion in ('nueva', 'propia'):
        escrito = request.form.get('nombre_cuenta') if eleccion == 'nueva' else None
        nombre = limpiar_nombre_cuenta(escrito) or nombre_del_cliente()
        pedido_actual = buscar_cuenta_por_nombre(mesa_id, nombre)
        if not pedido_actual:
            pedido_actual = Pedido(mesa_id=mesa_id, total=0.0, estado='Pendiente', nombre_cuenta=nombre)
            db.session.add(pedido_actual)
            db.session.flush()
    else:
        try:
            pedido_actual = db.session.get(Pedido, int(eleccion))
        except ValueError:
            pedido_actual = None
        if not pedido_actual or pedido_actual.mesa_id != mesa_id or pedido_actual.estado != 'Pendiente':
            flash('Esa cuenta ya no está abierta (quizá ya se cobró). Elige otra o crea una nueva.', 'error')
            return redirect(url_for('ver_carta'))

    mesero = mesero_actual()
    if mesero and pedido_actual.mesero_id is None:
        pedido_actual.mesero_id = mesero.id

    nuevos = []
    for plato, cantidad in platos_pedidos:
        detalle = DetallePedido(pedido_id=pedido_actual.id, plato_id=plato.id, plato=plato,
                                cantidad=cantidad, precio_unitario=plato.precio)
        db.session.add(detalle)
        nuevos.append(detalle)
    db.session.flush()
    cocina.crear_comanda(mesa_id, nuevos, mesero=mesero, observacion=request.form.get('observacion'))
    db.session.expire(pedido_actual, ['detalles'])
    recalcular_total(pedido_actual)

    session['cuenta_id'] = pedido_actual.id
    session['cuenta_enviada'] = pedido_actual.etiqueta_cuenta
    db.session.commit()
    return redirect(url_for('gracias'))


@app.route('/gracias')
def gracias():
    if 'mesa_id' not in session:
        return redirect(url_for('login_mesa'))
    return render_template('gracias.html', mesa_numero=session.get('mesa_numero'),
                           cuenta_enviada=session.pop('cuenta_enviada', None))


@app.route('/logout')
def logout():
    """Sale de la mesa. El personal conserva su sesión y vuelve a su panel."""
    for clave in ('mesa_id', 'mesa_numero', 'cuenta_id', 'cuenta_enviada', 'cliente_nombre'):
        session.pop(clave, None)
    if rol_actual() in INICIO_ROL:
        return redirect(url_for(INICIO_ROL[rol_actual()]))
    return redirect(url_for('login_mesa'))


# ==========================================
# 4. PERSONAL: INGRESO, SALÓN Y SINCRONIZACIÓN
# ==========================================
@app.route('/api/salon/estado')
@personal_requerido
def api_estado_salon():
    """Huella ligera del salón (cuentas y comandas) para sincronizar paneles sin recargar de más."""
    abiertos = Pedido.query.filter_by(estado='Pendiente').all()
    items = sum(sum(d.cantidad for d in p.detalles) for p in abiertos)
    total = round(sum(p.total for p in abiertos), 2)
    ultimo_id = max((p.id for p in abiertos), default=0)
    firma_cocina, activas = cocina.firma_comandas()
    marcadas = ''.join(str(m.id) for m in Mesa.query.filter_by(reservada=True).all())
    firma = f"{len(abiertos)}:{items}:{total:.2f}:{ultimo_id}:{firma_cocina}:{marcadas}:{reservas.firma_reservas()}"
    return jsonify({'firma': firma, 'cuentas': len(abiertos), 'items': items, 'total': total,
                    'listas': sum(c.estado == 'Listo' for c in activas)})


@app.route('/mesero/login', methods=['GET', 'POST'])
def login_mesero():
    """Ingreso del personal (meseros, caja y cocina). Cada uno llega a su panel."""
    if request.method == 'POST':
        if (minutos := limitador.minutos_bloqueado('mesero')):
            flash(f'Demasiados intentos fallidos. Espera {minutos} min o pide al administrador que revise tu clave.', 'error')
            return redirect(url_for('login_mesero'))
        persona = Mesero.query.filter_by(id=request.form.get('mesero_id', type=int), activo=True).first()
        if persona and check_password_hash(persona.password_hash, request.form.get('password', '')):
            limitador.registrar_exito('mesero')
            iniciar_sesion_personal(persona)
            return redirect(url_for(INICIO_ROL.get(persona.rol, 'panel_mesero')))
        limitador.registrar_fallo('mesero')
        flash('Nombre o clave incorrectos.', 'error')
        return redirect(url_for('login_mesero'))
    equipo = Mesero.query.filter_by(activo=True).order_by(Mesero.nombre).all()
    return render_template('login_mesero.html', meseros=equipo)


@app.route('/mesero')
@personal_requerido
def panel_mesero():
    mesas = mesas_en_servicio()
    cuentas = {mesa.id: cuentas_abiertas(mesa.id) for mesa in mesas}
    return render_template('mesero.html', mesas=mesas, cuentas=cuentas, permisos=PERMISOS['mesero'],
                           largo_nombre=LARGO_NOMBRE_CUENTA, listas=cocina.comandas_listas(),
                           reservas_hoy=reservas.reservas_de_hoy())


@app.route('/mesero/mesa/<int:mesa_id>')
@personal_requerido
def atender_mesa(mesa_id):
    mesa = db.get_or_404(Mesa, mesa_id)
    session['mesa_id'] = mesa.id
    session['mesa_numero'] = mesa.numero
    session.pop('cuenta_id', None)
    return redirect(url_for('ver_carta'))


@app.route('/mesas/<int:mesa_id>/reserva', methods=['POST'])
@personal_requerido
def reservar_mesa(mesa_id):
    mesa = db.get_or_404(Mesa, mesa_id)
    if mesa.reservada:
        mesa.reservada, mesa.nota_reserva = False, None
        flash(f'Mesa {mesa.numero} liberada.', 'success')
    else:
        mesa.reservada = True
        mesa.nota_reserva = ' '.join(request.form.get('nota', '').split())[:80] or None
        flash(f'Mesa {mesa.numero} reservada{": " + mesa.nota_reserva if mesa.nota_reserva else ""}.', 'success')
    db.session.commit()
    return redirect(destino_panel())


@app.route('/mesero/logout')
def logout_mesero():
    cerrar_sesion_personal()
    return redirect(url_for('home'))


# ==========================================
# 5. CUENTAS: SEPARAR, RENOMBRAR Y CORREGIR
# ==========================================
@app.route('/cuentas/<int:pedido_id>/separar', methods=['GET', 'POST'])
@personal_requerido
def separar_cuenta(pedido_id):
    origen = db.get_or_404(Pedido, pedido_id)
    volver = destino_panel()
    if origen.estado != 'Pendiente':
        flash(f'La cuenta {origen.etiqueta_cuenta} ya fue cobrada y no se puede separar.', 'error')
        return redirect(volver)
    otras = [c for c in cuentas_abiertas(origen.mesa_id) if c.id != origen.id]
    esta_pagina = url_for('separar_cuenta', pedido_id=origen.id, volver=request.values.get('volver', ''))
    if request.method == 'GET':
        return render_template('separar.html', origen=origen, otras=otras, volver=volver,
                               volver_clave=request.values.get('volver', ''), largo_nombre=LARGO_NOMBRE_CUENTA)

    eleccion = request.form.get('destino', 'nueva')
    destino, nombre_nuevo = None, None
    if eleccion == 'nueva':
        nombre_nuevo = limpiar_nombre_cuenta(request.form.get('nombre_nuevo'))
        if not nombre_nuevo:
            flash('Escribe el nombre de la persona para la nueva cuenta.', 'error')
            return redirect(esta_pagina)
        if buscar_cuenta_por_nombre(origen.mesa_id, nombre_nuevo):
            flash(f'En esta mesa ya hay una cuenta a nombre de {nombre_nuevo}: elígela en «Cuenta existente».', 'error')
            return redirect(esta_pagina)
    else:
        destino = next((c for c in otras if str(c.id) == eleccion), None)
        if destino is None:
            flash('Esa cuenta ya no está abierta. Elige otra.', 'error')
            return redirect(esta_pagina)

    movimientos = []
    for detalle in origen.detalles:
        try:
            unidades = int(request.form.get(f'mover_{detalle.id}', 0) or 0)
        except ValueError:
            unidades = -1
        if not 0 <= unidades <= detalle.cantidad:
            flash('Las cantidades a mover deben estar entre 0 y lo que se pidió.', 'error')
            return redirect(esta_pagina)
        if unidades:
            movimientos.append((detalle, unidades))
    if not movimientos:
        flash('Indica cuántas unidades pasan a la otra cuenta.', 'error')
        return redirect(esta_pagina)

    if destino is None:
        mesero = mesero_actual()
        destino = Pedido(mesa_id=origen.mesa_id, estado='Pendiente', total=0.0, nombre_cuenta=nombre_nuevo,
                         mesero_id=mesero.id if mesero else origen.mesero_id)
        db.session.add(destino)
        db.session.flush()

    total_unidades = 0
    for detalle, unidades in movimientos:
        total_unidades += unidades
        if unidades == detalle.cantidad:
            detalle.pedido_id = destino.id
        else:
            detalle.cantidad -= unidades
            db.session.add(DetallePedido(
                pedido_id=destino.id,
                plato_id=detalle.plato_id,
                plato=detalle.plato,
                comanda_id=detalle.comanda_id,
                nota=detalle.nota,
                cantidad=unidades,
                precio_unitario=detalle.precio_unitario,
                hora_pedido=detalle.hora_pedido,
            ))
    db.session.flush()
    for cuenta in (origen, destino):
        db.session.expire(cuenta, ['detalles'])

    nombre_origen = origen.etiqueta_cuenta
    if DetallePedido.query.filter_by(pedido_id=origen.id).count() == 0:
        db.session.delete(origen)
    else:
        recalcular_total(origen)
    recalcular_total(destino)
    db.session.commit()
    flash(f'Se {"pasó" if total_unidades == 1 else "pasaron"} {total_unidades} '
          f'{"producto" if total_unidades == 1 else "productos"} de {nombre_origen} a {destino.etiqueta_cuenta}.', 'success')
    return redirect(volver)


@app.route('/cuentas/<int:pedido_id>/renombrar', methods=['POST'])
@personal_requerido
def renombrar_cuenta(pedido_id):
    cuenta = db.get_or_404(Pedido, pedido_id)
    volver = destino_panel()
    if cuenta.estado != 'Pendiente':
        flash('Esa cuenta ya fue cobrada y no se puede renombrar.', 'error')
        return redirect(volver)
    nombre = limpiar_nombre_cuenta(request.form.get('nombre'))
    if buscar_cuenta_por_nombre(cuenta.mesa_id, nombre, excluir=cuenta.id):
        flash(f'En esta mesa ya hay otra cuenta llamada «{nombre or CUENTA_SIN_NOMBRE}».', 'error')
    else:
        cuenta.nombre_cuenta = nombre
        db.session.commit()
        flash(f'La cuenta ahora se llama «{cuenta.etiqueta_cuenta}».', 'success')
    return redirect(volver)


@app.route('/admin/pedido/editar-detalle/<int:detalle_id>', methods=['POST'])
@personal_requerido
def editar_detalle(detalle_id):
    accion = request.form.get('accion')
    volver = destino_panel()
    detalle = db.session.get(DetallePedido, detalle_id)
    if not detalle:
        return redirect(volver)

    pedido = db.session.get(Pedido, detalle.pedido_id)
    if pedido.estado != 'Pendiente':
        flash(f'El ticket {pedido.id:06d} ya fue cobrado y no se puede modificar.', 'error')
        return redirect(volver)

    if accion == 'sumar':
        if request.form.get('volver') == 'admin':
            detalle.cantidad += 1  # en caja se corrige la cuenta: no es un pedido nuevo para cocina
        elif not detalle.plato or not detalle.plato.disponible:
            flash('Ese plato ya no está disponible.', 'error')
            return redirect(volver)
        elif sumar_uno(detalle):
            flash(f'1 más de {detalle.plato.nombre} para {pedido.etiqueta_cuenta}: ya está en cocina.', 'success')
    elif accion in ('restar', 'eliminar'):
        # Toda anulación queda registrada para el reporte: quién, cuándo, qué y por qué.
        quitar_unidades(detalle, 1 if accion == 'restar' else detalle.cantidad,
                        motivo=' '.join(request.form.get('motivo', '').split())[:120] or None)
    else:
        return redirect(volver)
    cerrar_cambios(pedido)

    db.session.commit()
    return redirect(volver)


@app.route('/admin/pedido/<int:pedido_id>/borrar', methods=['POST'])
@caja_requerida
def borrar_pedido(pedido_id):
    """Borra una cuenta por cobrar con todos sus platos. Cada plato queda en el registro de anulaciones."""
    volver = destino_panel()
    pedido = db.session.get(Pedido, pedido_id)
    if not pedido:
        flash('Ese pedido ya no existe.', 'info')
        return redirect(volver)
    if pedido.estado != 'Pendiente':
        flash(f'El ticket {pedido.id:06d} ya fue cobrado y no se puede borrar.', 'error')
        return redirect(volver)
    mostrado = leer_importe(request.form.get('total_mostrado'))
    if mostrado is None or abs(mostrado - pedido.total) >= 0.01:
        flash(f'El pedido cambió: ahora suma S/ {pedido.total:.2f}. Revísalo antes de borrarlo.', 'error')
        return redirect(volver)

    etiqueta, mesa = pedido.etiqueta_cuenta, pedido.mesa_asignada.numero
    preparando = any(d.comanda and d.comanda.estado != 'Pendiente' and (not d.plato or d.plato.va_a_cocina)
                     for d in pedido.detalles)
    for detalle in list(pedido.detalles):
        quitar_unidades(detalle, detalle.cantidad, motivo='Pedido completo borrado')
    cerrar_cambios(pedido)
    db.session.commit()
    flash(f'Se borró todo el pedido de {etiqueta} (mesa {mesa}).'
          + (' Avisa a cocina: ya lo había empezado.' if preparando else ''), 'success')
    return redirect(volver)


# ==========================================
# 6. CAJA (cajero y administrador)
# ==========================================
@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        pedido = request.args.get('pedido', type=int)
        if (minutos := limitador.minutos_bloqueado('admin')):
            flash(f'Demasiados intentos fallidos. Por seguridad, espera {minutos} min antes de volver a intentar.', 'error')
            return redirect(url_for('admin_login', pedido=pedido))
        password = request.form.get('password', '')
        admin = Administrador.query.order_by(Administrador.id).first()
        if admin and check_password_hash(admin.password_hash, password):
            limitador.registrar_exito('admin')
            iniciar_sesion_admin(admin)
            return redirect(url_for('admin_dashboard', pedido=pedido))
        limitador.registrar_fallo('admin')
        flash('Contraseña incorrecta.', 'error')
        return redirect(url_for('admin_login', pedido=pedido))
    return render_template('login_admin.html', pedido=request.args.get('pedido', type=int))


def desglose_por_metodo(pedidos):
    return {m: round(sum(p.total for p in pedidos if (p.metodo_pago or 'Efectivo') == m), 2) for m in METODOS_PAGO}


def total_por_pos(pedidos):
    """Lo cobrado con el POS (tarjetas y Yape/Plin por POS), para comparar con CulqiPanel."""
    return round(sum(p.total for p in pedidos if p.por_pos), 2)


def error_pago_pos(pedido, total, numero):
    """Motivo por el que no se puede registrar un pago hecho con el POS, o None si está en orden."""
    mostrado = leer_importe(request.form.get('total_mostrado'))
    if mostrado is None or abs(mostrado - total) >= 0.01:
        anterior = f' (antes S/ {mostrado:.2f})' if mostrado is not None else ''
        return (f'La cuenta cambió mientras cobrabas: ahora es S/ {total:.2f}{anterior}. '
                'Revisa el monto que cobraste en el POS antes de registrar el pago.')
    if request.form.get('pos_aprobado') != '1':
        return 'Confirma que el POS muestra el pago como aprobado antes de registrarlo.'
    if parece_numero_de_tarjeta(numero):
        return 'Eso parece un número de tarjeta. Por seguridad no se guarda: escribe el número de operación del voucher.'
    if not re.fullmatch(rf'[A-Za-z0-9_-]{{3,{LARGO_OPERACION}}}', numero):
        return 'Escribe el número de operación que sale en el voucher del POS (solo letras, números y guiones).'
    repetido = Pedido.query.filter(Pedido.estado == 'Pagado', Pedido.por_pos.is_(True), Pedido.id != pedido.id,
                                   db.func.lower(Pedido.numero_operacion) == numero.lower()).first()
    if repetido:
        return f'La operación {numero} ya se registró en el ticket {repetido.id:06d} de este turno. Revisa el voucher.'
    return None


@app.route('/admin')
@caja_requerida
def admin_dashboard():
    todas_mesas = Mesa.query.order_by(Mesa.numero).all()
    pedidos_pagados = (Pedido.query.filter_by(estado='Pagado')
                       .order_by(db.func.coalesce(Pedido.fecha_pago, Pedido.fecha_hora).desc()).all())
    ganancias_hoy = round(sum(pedido.total for pedido in pedidos_pagados), 2)
    datos = dict(mesas=todas_mesas, ganancias=ganancias_hoy, pedidos_pagados=pedidos_pagados,
                 desglose_turno=desglose_por_metodo(pedidos_pagados), total_pos=total_por_pos(pedidos_pagados),
                 largo_operacion=LARGO_OPERACION,
                 cierres=CierreCaja.query.order_by(CierreCaja.fecha_cierre.desc()).limit(30).all(),
                 cuentas={mesa.id: cuentas_abiertas(mesa.id) for mesa in todas_mesas},
                 platos=Plato.query.all())
    if rol_actual() == 'admin':
        datos.update(
            categorias=sitio.todas_las_categorias(), iconos_categoria=sitio.ICONOS_CATEGORIA,
            meseros=Mesero.query.order_by(Mesero.activo.desc(), Mesero.rol, Mesero.nombre).all(),
            campos_negocio=sitio.CAMPOS_NEGOCIO,
            suscriptores=sitio.Suscriptor.query.order_by(sitio.Suscriptor.fecha.desc()).all(),
            anulaciones=Anulacion.query.order_by(Anulacion.fecha.desc()).limit(15).all())
    return render_template('admin.html', **datos)


@app.route('/admin/exportar-csv')
@caja_requerida
def exportar_csv():
    """Ventas cobradas del turno actual (las de otras fechas están en Reportes)."""
    hoy = obtener_hora_peru().date()
    return redirect(url_for('reportes.exportar', desde=(hoy - timedelta(days=1)).isoformat(), hasta=hoy.isoformat()))


@app.route('/admin/copia-seguridad')
@solo_admin
def copia_seguridad():
    def imagen_base64(imagen):
        if not imagen or imagen.startswith('http'):
            return None
        carpeta = os.path.join(basedir, 'static') if imagen.startswith('img/') else app.config['UPLOAD_FOLDER']
        ruta = os.path.join(carpeta, imagen if imagen.startswith('img/') else os.path.basename(imagen))
        if not os.path.isfile(ruta):
            return None
        tipo = mimetypes.guess_type(ruta)[0] or 'application/octet-stream'
        with open(ruta, 'rb') as archivo:
            return f'data:{tipo};base64,' + base64.b64encode(archivo.read()).decode('ascii')

    catalogo = [{'id': p.id, 'nombre': p.nombre, 'descripcion': p.descripcion, 'presentacion': p.presentacion,
                 'precio': p.precio, 'categoria': p.categoria, 'disponible': p.disponible, 'imagen': p.imagen,
                 'imagen_base64': imagen_base64(p.imagen)} for p in Plato.query.all()]
    categorias = [{'nombre': c.nombre, 'titulo': c.titulo, 'descripcion': c.descripcion, 'orden': c.orden}
                  for c in sitio.todas_las_categorias()]
    fecha = obtener_hora_peru()
    copia = {'exportado': fecha.isoformat(timespec='seconds'), 'categorias': categorias, 'platos': catalogo}
    return Response(json.dumps(copia, ensure_ascii=False, indent=2), mimetype='application/json',
                    headers={'Content-Disposition': f"attachment; filename=carta-selva-del-prado-{fecha.strftime('%Y-%m-%d')}.json"})


@app.route('/admin/cobrar/<int:pedido_id>', methods=['POST'])
@caja_requerida
def cobrar_pedido(pedido_id):
    pedido = db.session.get(Pedido, pedido_id)
    if not pedido:
        return redirect(url_for('admin_dashboard'))

    if pedido.estado != 'Pendiente':
        return redirect(url_for('ver_boleta', pedido_id=pedido.id))

    volver = url_for('admin_dashboard', pedido=pedido.id)
    metodo = request.form.get('metodo_pago', 'Efectivo')
    if metodo not in METODOS_PAGO:
        flash('Método de pago no válido.', 'error')
        return redirect(volver)

    total = recalcular_total(pedido)
    texto_recibido = request.form.get('monto_recibido', '').strip()
    if metodo == 'Efectivo' and texto_recibido:
        recibido = leer_importe(texto_recibido)
        if recibido is None:
            flash('El monto recibido no es un número válido.', 'error')
            return redirect(volver)
        if recibido < total:
            flash(f'El monto recibido (S/ {recibido:.2f}) no cubre el total (S/ {total:.2f}).', 'error')
            return redirect(volver)
    else:
        recibido = total

    # La tarjeta siempre pasa por el POS; Yape/Plin puede ir al POS o directo al celular del negocio.
    por_pos = metodo == 'Tarjeta' or (metodo == 'Yape/Plin' and request.form.get('canal_yape') == 'pos')
    numero_operacion = request.form.get('numero_operacion', '').strip() if por_pos else None
    if por_pos:
        error = error_pago_pos(pedido, total, numero_operacion)
        if error:
            db.session.commit()  # conserva el total recalculado para que la caja muestre el monto vigente
            flash(error, 'error')
            return redirect(volver)

    pedido.estado = 'Pagado'
    pedido.metodo_pago = metodo
    pedido.por_pos = por_pos
    pedido.numero_operacion = numero_operacion
    pedido.monto_recibido = recibido
    pedido.vuelto = round(recibido - total, 2)
    pedido.fecha_pago = obtener_hora_peru()
    pedido.cobrado_por = nombre_usuario_actual()
    db.session.commit()
    return redirect(url_for('ver_boleta', pedido_id=pedido.id))


@app.route('/admin/boleta/<int:pedido_id>')
@caja_requerida
def ver_boleta(pedido_id):
    pedido = db.get_or_404(Pedido, pedido_id)
    return render_template('boleta.html', pedido=pedido)


@app.route('/admin/limpiar-caja', methods=['POST'])
@caja_requerida
def limpiar_caja():
    pedidos_pagados = Pedido.query.filter_by(estado='Pagado').all()
    if not pedidos_pagados:
        flash('No hay ventas cobradas en este turno para realizar un cierre.', 'error')
        return volver_a('ventas')

    desglose = desglose_por_metodo(pedidos_pagados)
    total_general = round(sum(p.total for p in pedidos_pagados), 2)
    db.session.add(CierreCaja(
        cantidad_tickets=len(pedidos_pagados),
        total_general=total_general,
        total_efectivo=desglose['Efectivo'],
        total_yape_plin=desglose['Yape/Plin'],
        total_tarjeta=desglose['Tarjeta'],
        total_transferencia=desglose['Transferencia'],
        total_pos=total_por_pos(pedidos_pagados),
        cerrado_por=nombre_usuario_actual(),
    ))
    for p in pedidos_pagados:
        p.estado = 'Archivado'
    db.session.commit()
    flash(f'Cierre registrado por S/ {total_general:.2f} ({len(pedidos_pagados)} tickets). Caja reiniciada a S/ 0.00.', 'success')
    return volver_a('cierres')


# ==========================================
# 7. ADMINISTRACIÓN: MESAS
# ==========================================
def _leer_datos_mesa(mesa):
    capacidad = request.form.get('capacidad', type=int)
    if capacidad is None or not 1 <= capacidad < NUMERO_ABSURDO:
        return 'Escribe para cuántas personas es la mesa (1 o más).'
    mesa.capacidad = capacidad
    mesa.ubicacion = ' '.join(request.form.get('ubicacion', '').split())[:50] or 'Salón'
    return None


@app.route('/admin/mesa/agregar', methods=['POST'])
@solo_admin
def agregar_mesa():
    numero = request.form.get('numero', type=int)
    password_personalizada = request.form.get('password', '').strip()
    if numero is None or not 0 < numero < NUMERO_ABSURDO:
        flash('El número de mesa debe ser un entero mayor que 0.', 'error')
        return volver_a('mesas')
    if (error := validar_clave(password_personalizada, 'mesa')):
        flash(f'Clave de la mesa no válida: {error}', 'error')
        return volver_a('mesas')
    if Mesa.query.filter_by(numero=numero).first():
        flash(f'La mesa {numero} ya existe.', 'error')
        return volver_a('mesas')

    nueva_mesa = Mesa(numero=numero, password_hash=generate_password_hash(password_personalizada))
    if (error := _leer_datos_mesa(nueva_mesa)):
        flash(error, 'error')
        return volver_a('mesas')
    db.session.add(nueva_mesa)
    db.session.commit()
    flash(f'Mesa {numero} agregada.', 'success')
    return volver_a('mesas')


@app.route('/admin/mesa/<int:id>/editar', methods=['POST'])
@solo_admin
def editar_mesa(id):
    mesa = db.get_or_404(Mesa, id)
    if (error := _leer_datos_mesa(mesa)):
        db.session.rollback()
        flash(error, 'error')
    else:
        db.session.commit()
        flash(f'Mesa {mesa.numero} actualizada.', 'success')
    return volver_a('mesas')


@app.route('/admin/mesa/<int:id>/toggle', methods=['POST'])
@solo_admin
def toggle_mesa(id):
    mesa = db.get_or_404(Mesa, id)
    if mesa.activa and cuentas_abiertas(mesa.id):
        flash(f'La mesa {mesa.numero} tiene cuentas por cobrar. Cóbralas antes de retirarla.', 'error')
        return volver_a('mesas')
    mesa.activa = not mesa.activa
    db.session.commit()
    flash(f'Mesa {mesa.numero} {"vuelve al servicio" if mesa.activa else "fuera de servicio"}.', 'success')
    return volver_a('mesas')


@app.route('/admin/mesa/cambiar-clave/<int:id>', methods=['POST'])
@solo_admin
def cambiar_clave_mesa(id):
    mesa = db.session.get(Mesa, id)
    nueva_clave = request.form.get('nueva_clave', '').strip()
    error = validar_clave(nueva_clave, 'mesa')
    if mesa and not error:
        mesa.password_hash = generate_password_hash(nueva_clave)
        db.session.commit()
        flash(f'Clave de la Mesa {mesa.numero} actualizada.', 'success')
    elif mesa:
        flash(f'Clave de la mesa no válida: {error}', 'error')
    return volver_a('mesas')


# ==========================================
# 8. ADMINISTRACIÓN: CARTA
# ==========================================
def _categoria_valida(nombre):
    return Categoria.query.filter_by(nombre=nombre).first() is not None


def fijar_precio(plato, precio):
    """Con precio 0 el producto queda oculto (nadie lo pide gratis); al ponerle precio, sale a la carta."""
    if precio == 0:
        plato.disponible = False
    elif plato.precio == 0:
        plato.disponible = True
    plato.precio = precio


@app.route('/admin/plato/agregar', methods=['POST'])
@solo_admin
def agregar_plato():
    nombre = ' '.join((request.form.get('nombre') or '').split())[:100]
    descripcion = (request.form.get('descripcion') or '').strip()[:500]
    presentacion = ' '.join((request.form.get('presentacion') or '').split())[:40] or None
    precio = leer_importe(request.form.get('precio'))
    categoria = (request.form.get('categoria') or '').strip()

    if not nombre or not _categoria_valida(categoria):
        flash('El nombre y la categoría del producto son obligatorios.', 'error')
        return volver_a('carta')
    if precio is None or not 0 <= precio < 10000:
        flash('El precio debe ser un número. Deja 0 si todavía no lo tienes.', 'error')
        return volver_a('carta')

    nombre_imagen, error_img = guardar_imagen_subida(request.files.get('imagen'))
    if error_img:
        flash(error_img, 'error')
        return volver_a('carta')

    db.session.add(Plato(nombre=nombre, descripcion=descripcion, presentacion=presentacion, precio=precio,
                         categoria=categoria, imagen=nombre_imagen, disponible=precio > 0,
                         va_a_cocina=request.form.get('va_a_cocina') == '1'))
    db.session.commit()
    flash(f'{nombre} agregado a la carta.' + ('' if precio else ' Los clientes lo verán cuando le pongas precio.')
          + ('' if nombre_imagen else ' Puedes ponerle la foto cuando quieras.'), 'success')
    return volver_a('carta')


@app.route('/admin/plato/editar/<int:id>', methods=['POST'])
@solo_admin
def editar_plato(id):
    destino = url_for('ver_carta') if request.form.get('volver') == 'carta' and 'mesa_id' in session \
        else url_for('admin_dashboard') + '#carta'
    plato = db.session.get(Plato, id)
    if not plato:
        return redirect(destino)

    if 'nombre' in request.form:
        nombre = ' '.join(request.form['nombre'].split())[:100]
        if not nombre:
            flash('El nombre del producto no puede estar vacío.', 'error')
            return redirect(destino)
        plato.nombre = nombre
    if 'descripcion' in request.form:
        plato.descripcion = request.form['descripcion'].strip()[:500]
    if 'presentacion' in request.form:
        plato.presentacion = ' '.join(request.form['presentacion'].split())[:40] or None
    if 'categoria' in request.form:
        categoria = request.form['categoria'].strip()
        if not _categoria_valida(categoria):
            db.session.rollback()
            flash('Elige una categoría de la lista.', 'error')
            return redirect(destino)
        plato.categoria = categoria
    if 'precio' in request.form:
        precio = leer_importe(request.form['precio'])
        if precio is None or not 0 <= precio < 10000:
            db.session.rollback()
            flash('El precio debe ser un número. Deja 0 si todavía no lo tienes.', 'error')
            return redirect(destino)
        fijar_precio(plato, precio)
    if 'categoria' in request.form:  # el formulario completo de edición incluye la casilla de cocina
        plato.va_a_cocina = request.form.get('va_a_cocina') == '1'

    nombre_imagen, error_img = guardar_imagen_subida(request.files.get('imagen'))
    if error_img:
        db.session.rollback()
        flash(error_img, 'error')
        return redirect(destino)
    if nombre_imagen:
        plato.imagen = nombre_imagen

    db.session.commit()
    flash(f'{plato.nombre} actualizado.', 'success')
    return redirect(destino)


@app.route('/admin/plato/editar-precio/<int:id>', methods=['POST'])
@solo_admin
def editar_precio_plato(id):
    plato = db.session.get(Plato, id)
    nuevo_precio = request.form.get('nuevo_precio')
    if plato and nuevo_precio:
        precio = leer_importe(nuevo_precio)
        if precio is None or not 0 <= precio < 10000:
            flash('El precio debe ser un número. Deja 0 si todavía no lo tienes.', 'error')
        else:
            fijar_precio(plato, precio)
            db.session.commit()
            flash(f'Precio de {plato.nombre} actualizado a S/ {plato.precio:.2f}', 'success')
    return volver_a('carta')


@app.route('/admin/plato/toggle/<int:id>', methods=['POST'])
@solo_admin
def toggle_plato(id):
    plato = db.session.get(Plato, id)
    if plato and plato.precio == 0:
        flash(f'Ponle precio a {plato.nombre} para mostrarlo en la carta.', 'error')
    elif plato:
        plato.disponible = not plato.disponible
        db.session.commit()
    return volver_a('carta')


@app.route('/admin/plato/eliminar/<int:id>', methods=['POST'])
@solo_admin
def eliminar_plato(id):
    plato = db.session.get(Plato, id)
    if plato:
        if (DetallePedido.query.filter_by(plato_id=plato.id).first()
                or ReservaPlato.query.filter_by(plato_id=plato.id).first()):
            plato.disponible = False
            flash(f'{plato.nombre} tiene ventas o reservas registradas: se retiró de la carta en lugar de borrarse.', 'success')
        else:
            db.session.delete(plato)
            flash(f'{plato.nombre} eliminado.', 'success')
        db.session.commit()
    return volver_a('carta')


# ==========================================
# 9. ADMINISTRACIÓN: EQUIPO Y CLAVES
# ==========================================
@app.route('/admin/mesero/agregar', methods=['POST'])
@solo_admin
def agregar_mesero():
    nombre = ' '.join(request.form.get('nombre', '').split())
    clave = request.form.get('password', '')
    rol = request.form.get('rol', 'mesero')
    if not nombre or len(nombre) > 60:
        flash('Escribe el nombre de la persona (hasta 60 caracteres).', 'error')
    elif rol not in ROLES_PERSONAL:
        flash('Elige un rol válido.', 'error')
    elif (error := validar_clave(clave, 'mesero', nombre)):
        flash(f'Clave no válida: {error}', 'error')
    elif any(m.nombre.casefold() == nombre.casefold() for m in Mesero.query.all()):
        flash(f'Ya existe alguien llamado {nombre} en el equipo.', 'error')
    else:
        db.session.add(Mesero(nombre=nombre, rol=rol, password_hash=generate_password_hash(clave)))
        db.session.commit()
        flash(f'{nombre} se unió al equipo como {ROLES_PERSONAL[rol].lower()}. Ya puede ingresar con su clave.', 'success')
    return volver_a('equipo')


@app.route('/admin/mesero/<int:id>/rol', methods=['POST'])
@solo_admin
def cambiar_rol_mesero(id):
    persona = db.get_or_404(Mesero, id)
    rol = request.form.get('rol')
    if rol in ROLES_PERSONAL and rol != persona.rol:
        persona.rol = rol
        db.session.commit()
        flash(f'{persona.nombre} ahora es {ROLES_PERSONAL[rol].lower()}.', 'success')
    return volver_a('equipo')


@app.route('/admin/mesero/<int:id>/clave', methods=['POST'])
@solo_admin
def cambiar_clave_mesero(id):
    persona = db.get_or_404(Mesero, id)
    clave = request.form.get('nueva_clave', '')
    if (error := validar_clave(clave, 'mesero', persona.nombre)):
        flash(f'Clave no válida: {error}', 'error')
    else:
        persona.password_hash = generate_password_hash(clave)
        db.session.commit()
        flash(f'Clave de {persona.nombre} actualizada. Su sesión abierta se cerró.', 'success')
    return volver_a('equipo')


@app.route('/admin/mesero/<int:id>/toggle', methods=['POST'])
@solo_admin
def toggle_mesero(id):
    persona = db.get_or_404(Mesero, id)
    persona.activo = not persona.activo
    db.session.commit()
    flash(f'{persona.nombre} {"puede ingresar de nuevo" if persona.activo else "ya no puede ingresar"}.', 'success')
    return volver_a('equipo')


@app.route('/admin/cambiar-mi-clave', methods=['POST'])
@solo_admin
def cambiar_clave_admin():
    admin = db.session.get(Administrador, session['admin_id'])
    actual = request.form.get('clave_actual', '')
    nueva = request.form.get('clave_nueva', '')
    if not check_password_hash(admin.password_hash, actual):
        flash('La clave actual no es correcta.', 'error')
    elif nueva != request.form.get('clave_repetida', ''):
        flash('La nueva clave y su confirmación no coinciden.', 'error')
    elif nueva == actual:
        flash('La nueva clave debe ser distinta de la actual.', 'error')
    elif (error := validar_clave(nueva, 'admin')):
        flash(f'Clave de administración no válida: {error}', 'error')
    else:
        admin.password_hash = generate_password_hash(nueva)
        db.session.commit()
        iniciar_sesion_admin(admin)  # esta sesión sigue; cualquier otra sesión de admin queda cerrada
        flash('Clave de administración actualizada. Las demás sesiones de administración se cerraron.', 'success')
    return volver_a('equipo')


@app.route('/admin/logout')
def admin_logout():
    cerrar_sesion_admin()
    return redirect(url_for('admin_login'))


# ==========================================
# 10. ERRORES
# ==========================================
@app.errorhandler(404)
def no_encontrado(_error):
    return render_template('error.html', codigo=404, titulo='No encontramos esta página',
                           mensaje='Puede que el enlace esté mal escrito o que la página ya no exista.'), 404


@app.errorhandler(RequestEntityTooLarge)
def archivo_grande(_error):
    flash('La foto pesa demasiado. El máximo es 10 MB.', 'error')
    return redirect(pagina_anterior_segura(url_for('home')))


@app.errorhandler(500)
def error_interno(_error):
    db.session.rollback()
    return render_template('error.html', codigo=500, titulo='Algo salió mal',
                           mensaje='Tuvimos un problema al procesar tu solicitud. Inténtalo de nuevo en un momento.'), 500


# ==========================================
# 11. INICIALIZACIÓN
# ==========================================
with app.app_context():
    os.makedirs(os.path.join(basedir, 'instance'), exist_ok=True)
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    db.create_all()
    actualizar_esquema()
    sitio.sembrar_datos_base()

    if Administrador.query.first() is None:
        # Primera vez: la clave sale de ADMIN_PASSWORD (si es segura) o se genera una al azar.
        clave_inicial = os.environ.get('ADMIN_PASSWORD', '')
        if validar_clave(clave_inicial, 'admin'):
            clave_inicial = generar_clave('admin')
            print('=' * 60)
            print(' Cuenta de administración creada. Clave inicial:')
            print(f'   {clave_inicial}')
            print(' Guárdala y cámbiala desde Administración > Equipo.')
            print('=' * 60)
        db.session.add(Administrador(usuario='admin', password_hash=generate_password_hash(clave_inicial)))
        db.session.commit()

if __name__ == '__main__':
    app.run(debug=os.environ.get('FLASK_DEBUG') == '1')
