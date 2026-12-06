from flask import Flask, Response, jsonify, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
import base64
import csv
import io
import json
import math
import mimetypes
import os
import uuid

from acceso import PERMISOS, NOMBRES_ROL, mesero_actual, personal_requerido, rol_actual, solo_admin
from extensions import db, obtener_hora_peru
from models import (CUENTA_SIN_NOMBRE, LARGO_NOMBRE_CUENTA, CierreCaja, DetallePedido, Mesa, Mesero,
                    Pedido, Plato, actualizar_esquema)

# ==========================================
# 1. CONFIGURACIÓN INICIAL
# ==========================================
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', 'super_secreta_selva_2026')
ADMIN_PASSWORD = os.environ.get('ADMIN_PASSWORD', 'admin')

basedir = os.path.abspath(os.path.dirname(__file__))
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(basedir, 'instance', 'database.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(basedir, 'static', 'uploads')

db.init_app(app)

# ==========================================
# 2. UTILIDADES
# ==========================================
METODOS_PAGO = ('Yape/Plin', 'Efectivo', 'Tarjeta')
EXTENSIONES_IMAGEN = ('.jpg', '.jpeg', '.png', '.webp')


@app.context_processor
def datos_de_sesion():
    """Disponibles en todas las plantillas: quién está usando la página."""
    rol = rol_actual()
    return {'rol': rol, 'nombre_rol': NOMBRES_ROL.get(rol, ''), 'mesero_nombre': session.get('mesero_nombre')}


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


def leer_importe(texto):
    """Convierte el texto de un formulario a soles con 2 decimales; None si no es un número válido."""
    try:
        valor = float(str(texto).strip().replace(',', '.'))
    except (TypeError, ValueError):
        return None
    return round(valor, 2) if math.isfinite(valor) else None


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


def recalcular_total(pedido):
    """El total no se digita: siempre es la suma de cantidad x precio de su detalle."""
    lineas = DetallePedido.query.filter_by(pedido_id=pedido.id).all()
    pedido.total = round(sum(d.cantidad * d.precio_unitario for d in lineas), 2)
    return pedido.total


def cuentas_abiertas(mesa_id):
    """Cuentas por cobrar de una mesa: una por persona, en el orden en que se abrieron."""
    return Pedido.query.filter_by(mesa_id=mesa_id, estado='Pendiente').order_by(Pedido.id).all()


def limpiar_nombre_cuenta(texto):
    """'  ana   maría ' -> 'ana maría'. Vacío -> None (la cuenta general de la mesa)."""
    nombre = ' '.join((texto or '').split())[:LARGO_NOMBRE_CUENTA]
    return nombre or None


def buscar_cuenta_por_nombre(mesa_id, nombre, excluir=None):
    """Cuenta abierta de la mesa con ese nombre (sin distinguir mayúsculas)."""
    buscado = (nombre or '').casefold()
    for cuenta in cuentas_abiertas(mesa_id):
        if cuenta.id != excluir and (cuenta.nombre_cuenta or '').casefold() == buscado:
            return cuenta
    return None


def destino_panel():
    """A dónde volver después de editar una cuenta: el panel desde el que se hizo el cambio."""
    volver = request.values.get('volver', '')
    if volver == 'admin' and session.get('admin_logged_in'):
        return url_for('admin_dashboard')
    if volver == 'carta' and 'mesa_id' in session:
        return url_for('ver_carta')
    return url_for('panel_mesero')


# ==========================================
# 3. INICIO Y RUTAS DEL CLIENTE
# ==========================================
@app.route('/')
def home():
    return render_template('welcome.html', permisos=PERMISOS)


@app.route('/login-mesa', methods=['GET', 'POST'])
def login_mesa():
    if request.method == 'POST':
        numero_mesa = request.form.get('numero_mesa', type=int)
        password = request.form.get('password', '')
        mesa = Mesa.query.filter_by(numero=numero_mesa).first() if numero_mesa is not None else None

        if mesa and check_password_hash(mesa.password_hash, password):
            session['mesa_id'] = mesa.id
            session['mesa_numero'] = mesa.numero
            session.pop('cuenta_id', None)
            return redirect(url_for('ver_carta'))
        flash('Número de mesa o contraseña incorrectos.', 'error')
        return redirect(url_for('login_mesa'))

    mesas_disponibles = Mesa.query.order_by(Mesa.numero).all()
    return render_template('login_mesa.html', mesas=mesas_disponibles)


@app.route('/carta')
def ver_carta():
    if 'mesa_id' not in session:
        return redirect(url_for('login_mesa'))

    mesa_id = session['mesa_id']
    cuentas = cuentas_abiertas(mesa_id)
    sugerida = next((c.id for c in cuentas if c.id == session.get('cuenta_id')), None)
    if sugerida is None and len(cuentas) == 1:
        sugerida = cuentas[0].id

    platos_comida = Plato.query.filter_by(categoria='Comida', disponible=True).all()
    platos_bebida = Plato.query.filter_by(categoria='Bebida', disponible=True).all()
    platos_golosinas = Plato.query.filter_by(categoria='Golosinas', disponible=True).all()
    platos_piscina = Plato.query.filter_by(categoria='Piscina', disponible=True).all()

    # «Más pedido»: los 3 productos con más unidades vendidas (mínimo 3), según los pedidos reales.
    unidades = db.func.sum(DetallePedido.cantidad)
    mas_vendidos = (db.session.query(DetallePedido.plato_id, unidades)
                    .group_by(DetallePedido.plato_id).order_by(unidades.desc()).limit(3).all())
    populares = {plato_id for plato_id, total in mas_vendidos if (total or 0) >= 3}

    return render_template('index.html',
                           populares=populares,
                           mesa_numero=session.get('mesa_numero'),
                           comidas=platos_comida,
                           bebidas=platos_bebida,
                           golosinas=platos_golosinas,
                           piscina=platos_piscina,
                           mesas=Mesa.query.order_by(Mesa.numero).all(),
                           cuentas=cuentas,
                           cuenta_sugerida=sugerida,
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
        try:
            id_plato = int(clave.split('_', 1)[1])
            cantidad = int(valor or 0)
        except ValueError:
            continue
        if cantidad <= 0:
            continue
        plato_db = db.session.get(Plato, id_plato)
        if plato_db and plato_db.disponible:
            platos_pedidos.append({
                'plato': plato_db,
                'plato_id': id_plato,
                'cantidad': cantidad,
                'precio_unitario': plato_db.precio,
            })

    if not platos_pedidos:
        flash('Debes seleccionar al menos un producto.', 'error')
        return redirect(url_for('ver_carta'))

    eleccion = request.form.get('cuenta', 'nueva')
    if eleccion == 'nueva':
        nombre = limpiar_nombre_cuenta(request.form.get('nombre_cuenta'))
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

    for item in platos_pedidos:
        detalle = DetallePedido(
            pedido_id=pedido_actual.id,
            plato_id=item['plato_id'],
            plato=item['plato'],
            cantidad=item['cantidad'],
            precio_unitario=item['precio_unitario'],
        )
        db.session.add(detalle)
    db.session.flush()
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
    """Sale de la mesa. Un mesero conserva su sesión y vuelve a su panel."""
    for clave in ('mesa_id', 'mesa_numero', 'cuenta_id', 'cuenta_enviada'):
        session.pop(clave, None)
    if mesero_actual():
        return redirect(url_for('panel_mesero'))
    return redirect(url_for('login_mesa'))


# ==========================================
# 4. RUTAS DEL MESERO Y SINCRONIZACIÓN EN VIVO
# ==========================================
@app.route('/api/salon/estado')
@personal_requerido
def api_estado_salon():
    """Huella ligera del estado actual del salón para sincronizar paneles sin recargar innecesariamente."""
    abiertos = Pedido.query.filter_by(estado='Pendiente').all()
    items = sum(sum(d.cantidad for d in p.detalles) for p in abiertos)
    total = round(sum(p.total for p in abiertos), 2)
    ultimo_id = max((p.id for p in abiertos), default=0)
    firma = f"{len(abiertos)}:{items}:{total:.2f}:{ultimo_id}"
    return jsonify({'firma': firma, 'cuentas': len(abiertos), 'items': items, 'total': total})


@app.route('/mesero/login', methods=['GET', 'POST'])
def login_mesero():
    if request.method == 'POST':
        mesero = Mesero.query.filter_by(id=request.form.get('mesero_id', type=int), activo=True).first()
        if mesero and check_password_hash(mesero.password_hash, request.form.get('password', '')):
            session['mesero_id'] = mesero.id
            session['mesero_nombre'] = mesero.nombre
            return redirect(url_for('panel_mesero'))
        flash('Mesero o clave incorrectos.', 'error')
        return redirect(url_for('login_mesero'))
    meseros = Mesero.query.filter_by(activo=True).order_by(Mesero.nombre).all()
    return render_template('login_mesero.html', meseros=meseros)


@app.route('/mesero')
@personal_requerido
def panel_mesero():
    mesas = Mesa.query.order_by(Mesa.numero).all()
    cuentas = {mesa.id: cuentas_abiertas(mesa.id) for mesa in mesas}
    return render_template('mesero.html', mesas=mesas, cuentas=cuentas, permisos=PERMISOS['mesero'],
                           largo_nombre=LARGO_NOMBRE_CUENTA)


@app.route('/mesero/mesa/<int:mesa_id>')
@personal_requerido
def atender_mesa(mesa_id):
    mesa = db.get_or_404(Mesa, mesa_id)
    session['mesa_id'] = mesa.id
    session['mesa_numero'] = mesa.numero
    session.pop('cuenta_id', None)
    return redirect(url_for('ver_carta'))


@app.route('/mesero/logout')
def logout_mesero():
    for clave in ('mesero_id', 'mesero_nombre', 'mesa_id', 'mesa_numero', 'cuenta_id'):
        session.pop(clave, None)
    return redirect(url_for('home'))


# ==========================================
# 5. CUENTAS SEPARADAS (mesero y administrador)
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


# ==========================================
# 6. RUTAS DE ADMINISTRACIÓN
# ==========================================
@app.route('/admin-login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        password = request.form.get('password', '').strip()
        pedido = request.args.get('pedido', type=int)
        if password == ADMIN_PASSWORD:
            session['admin_logged_in'] = True
            return redirect(url_for('admin_dashboard', pedido=pedido))
        flash('Contraseña incorrecta.', 'error')
        return redirect(url_for('admin_login', pedido=pedido))
    return render_template('login_admin.html', pedido=request.args.get('pedido', type=int))


@app.route('/admin')
@solo_admin
def admin_dashboard():
    todas_mesas = Mesa.query.order_by(Mesa.numero).all()
    todos_platos = Plato.query.all()
    pedidos_pagados = Pedido.query.filter_by(estado='Pagado').order_by(Pedido.fecha_hora.desc()).all()
    ganancias_hoy = round(sum(pedido.total for pedido in pedidos_pagados), 2)
    desglose_turno = {
        'Efectivo': round(sum(p.total for p in pedidos_pagados if p.metodo_pago == 'Efectivo'), 2),
        'Yape/Plin': round(sum(p.total for p in pedidos_pagados if p.metodo_pago == 'Yape/Plin'), 2),
        'Tarjeta': round(sum(p.total for p in pedidos_pagados if p.metodo_pago == 'Tarjeta'), 2),
    }
    cierres = CierreCaja.query.order_by(CierreCaja.fecha_cierre.desc()).limit(30).all()

    return render_template('admin.html', mesas=todas_mesas, platos=todos_platos, ganancias=ganancias_hoy,
                           pedidos_pagados=pedidos_pagados, desglose_turno=desglose_turno, cierres=cierres,
                           cuentas={mesa.id: cuentas_abiertas(mesa.id) for mesa in todas_mesas},
                           meseros=Mesero.query.order_by(Mesero.activo.desc(), Mesero.nombre).all())


@app.route('/admin/exportar-csv')
@solo_admin
def exportar_csv():
    def celda(valor):
        texto = str(valor)
        return "'" + texto if texto[:1] in ('=', '+', '-', '@') else texto

    salida = io.StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(['Ticket', 'Fecha', 'Mesa', 'Cuenta', 'Mesero', 'Detalle', 'Metodo de pago', 'Total', 'Recibido', 'Vuelto'])
    for pedido in Pedido.query.filter_by(estado='Pagado').order_by(Pedido.fecha_hora).all():
        detalle = ' | '.join(f"{d.cantidad} x {d.plato.nombre if d.plato else 'Producto eliminado'}" for d in pedido.detalles)
        escritor.writerow([f'{pedido.id:06d}', pedido.fecha_hora.strftime('%d/%m/%Y %H:%M'), pedido.mesa_asignada.numero,
                           celda(pedido.etiqueta_cuenta), celda(pedido.mesero.nombre if pedido.mesero else ''), celda(detalle),
                           pedido.metodo_pago, f'{pedido.total:.2f}', f'{pedido.monto_recibido:.2f}', f'{pedido.vuelto:.2f}'])

    nombre = f"ventas-selva-del-prado-{obtener_hora_peru().strftime('%Y-%m-%d')}.csv"
    return Response('\ufeff' + salida.getvalue(), mimetype='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename={nombre}'})


@app.route('/admin/copia-seguridad')
@solo_admin
def copia_seguridad():
    def imagen_base64(imagen):
        ruta = os.path.join(app.config['UPLOAD_FOLDER'], os.path.basename(imagen or ''))
        if not imagen or imagen.startswith('http') or not os.path.isfile(ruta):
            return None
        tipo = mimetypes.guess_type(ruta)[0] or 'application/octet-stream'
        with open(ruta, 'rb') as archivo:
            return f'data:{tipo};base64,' + base64.b64encode(archivo.read()).decode('ascii')

    catalogo = [{'id': p.id, 'nombre': p.nombre, 'descripcion': p.descripcion, 'precio': p.precio, 'categoria': p.categoria,
                 'disponible': p.disponible, 'imagen': p.imagen, 'imagen_base64': imagen_base64(p.imagen)} for p in Plato.query.all()]
    fecha = obtener_hora_peru()
    copia = {'exportado': fecha.isoformat(timespec='seconds'), 'platos': catalogo}
    return Response(json.dumps(copia, ensure_ascii=False, indent=2), mimetype='application/json',
                    headers={'Content-Disposition': f"attachment; filename=menu-selva-del-prado-{fecha.strftime('%Y-%m-%d')}.json"})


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
        detalle.cantidad += 1
    elif accion == 'restar' and detalle.cantidad > 1:
        detalle.cantidad -= 1
    elif accion in ('restar', 'eliminar'):
        db.session.delete(detalle)
    else:
        return redirect(volver)
    db.session.flush()
    db.session.expire(pedido, ['detalles'])

    if DetallePedido.query.filter_by(pedido_id=pedido.id).count() == 0:
        db.session.delete(pedido)
    else:
        recalcular_total(pedido)

    db.session.commit()
    return redirect(volver)


@app.route('/admin/cobrar/<int:pedido_id>', methods=['POST'])
@solo_admin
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

    pedido.estado = 'Pagado'
    pedido.metodo_pago = metodo
    pedido.monto_recibido = recibido
    pedido.vuelto = round(recibido - total, 2)
    db.session.commit()
    return redirect(url_for('ver_boleta', pedido_id=pedido.id))


@app.route('/admin/boleta/<int:pedido_id>')
@solo_admin
def ver_boleta(pedido_id):
    pedido = db.get_or_404(Pedido, pedido_id)
    return render_template('boleta.html', pedido=pedido)


@app.route('/admin/limpiar-caja', methods=['POST'])
@solo_admin
def limpiar_caja():
    pedidos_pagados = Pedido.query.filter_by(estado='Pagado').all()
    if not pedidos_pagados:
        flash('No hay ventas cobradas en este turno para realizar un cierre.', 'error')
        return redirect(url_for('admin_dashboard'))

    total_general = round(sum(p.total for p in pedidos_pagados), 2)
    total_efectivo = round(sum(p.total for p in pedidos_pagados if p.metodo_pago == 'Efectivo'), 2)
    total_yape_plin = round(sum(p.total for p in pedidos_pagados if p.metodo_pago == 'Yape/Plin'), 2)
    total_tarjeta = round(sum(p.total for p in pedidos_pagados if p.metodo_pago == 'Tarjeta'), 2)

    cierre = CierreCaja(
        cantidad_tickets=len(pedidos_pagados),
        total_general=total_general,
        total_efectivo=total_efectivo,
        total_yape_plin=total_yape_plin,
        total_tarjeta=total_tarjeta,
    )
    db.session.add(cierre)

    for p in pedidos_pagados:
        p.estado = 'Archivado'
    db.session.commit()
    flash(f'Cierre registrado por S/ {total_general:.2f} ({len(pedidos_pagados)} tickets). Caja reiniciada a S/ 0.00.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mesa/agregar', methods=['POST'])
@solo_admin
def agregar_mesa():
    numero = request.form.get('numero', type=int)
    password_personalizada = request.form.get('password', '').strip()
    if numero is None or numero <= 0:
        flash('El número de mesa debe ser un entero positivo.', 'error')
        return redirect(url_for('admin_dashboard'))
    if not password_personalizada:
        flash('Escribe una contraseña para la mesa.', 'error')
        return redirect(url_for('admin_dashboard'))
    if Mesa.query.filter_by(numero=numero).first():
        flash(f'La mesa {numero} ya existe.', 'error')
        return redirect(url_for('admin_dashboard'))

    nueva_mesa = Mesa(numero=numero, password_hash=generate_password_hash(password_personalizada))
    db.session.add(nueva_mesa)
    db.session.commit()
    flash(f'Mesa {numero} agregada.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mesa/cambiar-clave/<int:id>', methods=['POST'])
@solo_admin
def cambiar_clave_mesa(id):
    mesa = db.session.get(Mesa, id)
    nueva_clave = request.form.get('nueva_clave', '').strip()
    if mesa and nueva_clave:
        mesa.password_hash = generate_password_hash(nueva_clave)
        db.session.commit()
        flash(f'Clave de la Mesa {mesa.numero} actualizada.', 'success')
    elif mesa:
        flash('La clave de la mesa no puede estar vacía.', 'error')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/plato/agregar', methods=['POST'])
@solo_admin
def agregar_plato():
    nombre = ' '.join((request.form.get('nombre') or '').split())
    descripcion = (request.form.get('descripcion') or '').strip()
    precio = leer_importe(request.form.get('precio'))
    categoria = (request.form.get('categoria') or '').strip()

    if not nombre or not categoria:
        flash('El nombre y la categoría del producto son obligatorios.', 'error')
        return redirect(url_for('admin_dashboard'))
    if precio is None or precio <= 0:
        flash('El precio debe ser un número mayor que 0.', 'error')
        return redirect(url_for('admin_dashboard'))

    nombre_imagen, error_img = guardar_imagen_subida(request.files.get('imagen'))
    if error_img:
        flash(error_img, 'error')
        return redirect(url_for('admin_dashboard'))
    if not nombre_imagen:
        nombre_imagen = 'https://images.unsplash.com/photo-1546069901-ba9599a7e63c?auto=format&fit=crop&w=300&q=80'

    nuevo_plato = Plato(nombre=nombre, descripcion=descripcion, precio=precio, categoria=categoria, imagen=nombre_imagen)
    db.session.add(nuevo_plato)
    db.session.commit()
    flash(f'{nombre} agregado a la carta.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/plato/editar/<int:id>', methods=['POST'])
@solo_admin
def editar_plato(id):
    destino = url_for('ver_carta') if request.form.get('volver') == 'carta' and 'mesa_id' in session else url_for('admin_dashboard')
    plato = db.session.get(Plato, id)
    if not plato:
        return redirect(destino)

    if 'nombre' in request.form:
        nombre = ' '.join(request.form['nombre'].split())
        if not nombre:
            flash('El nombre del producto no puede estar vacío.', 'error')
            return redirect(destino)
        plato.nombre = nombre
    if 'descripcion' in request.form:
        plato.descripcion = request.form['descripcion'].strip()
    if 'categoria' in request.form:
        categoria = request.form['categoria'].strip()
        if not categoria:
            flash('La categoría no puede estar vacía.', 'error')
            return redirect(destino)
        plato.categoria = categoria
    if 'precio' in request.form:
        precio = leer_importe(request.form['precio'])
        if precio is None or precio <= 0:
            db.session.rollback()
            flash('Error: El precio debe ser un número mayor que 0.', 'error')
            return redirect(destino)
        plato.precio = precio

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
        if precio is None or precio <= 0:
            flash('Error: El precio debe ser un número mayor que 0.', 'error')
        else:
            plato.precio = precio
            db.session.commit()
            flash(f'Precio de {plato.nombre} actualizado a S/ {plato.precio:.2f}', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/plato/toggle/<int:id>', methods=['POST'])
@solo_admin
def toggle_plato(id):
    plato = db.session.get(Plato, id)
    if plato:
        plato.disponible = not plato.disponible
        db.session.commit()
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/plato/eliminar/<int:id>', methods=['POST'])
@solo_admin
def eliminar_plato(id):
    plato = db.session.get(Plato, id)
    if plato:
        if DetallePedido.query.filter_by(plato_id=plato.id).first():
            plato.disponible = False
            flash(f'{plato.nombre} tiene ventas registradas: se retiró de la carta en lugar de borrarse.', 'success')
        else:
            db.session.delete(plato)
            flash(f'{plato.nombre} eliminado.', 'success')
        db.session.commit()
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mesero/agregar', methods=['POST'])
@solo_admin
def agregar_mesero():
    nombre = ' '.join(request.form.get('nombre', '').split())
    clave = request.form.get('password', '')
    if not nombre or len(nombre) > 60:
        flash('Escribe el nombre del mesero (hasta 60 caracteres).', 'error')
    elif len(clave) < 4:
        flash('La clave del mesero debe tener al menos 4 caracteres.', 'error')
    elif any(m.nombre.casefold() == nombre.casefold() for m in Mesero.query.all()):
        flash(f'Ya existe un mesero llamado {nombre}.', 'error')
    else:
        db.session.add(Mesero(nombre=nombre, password_hash=generate_password_hash(clave)))
        db.session.commit()
        flash(f'Mesero {nombre} registrado: ya puede ingresar desde el inicio con su clave.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mesero/<int:id>/clave', methods=['POST'])
@solo_admin
def cambiar_clave_mesero(id):
    mesero = db.get_or_404(Mesero, id)
    clave = request.form.get('nueva_clave', '')
    if len(clave) < 4:
        flash('La clave del mesero debe tener al menos 4 caracteres.', 'error')
    else:
        mesero.password_hash = generate_password_hash(clave)
        db.session.commit()
        flash(f'Clave de {mesero.nombre} actualizada.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/mesero/<int:id>/toggle', methods=['POST'])
@solo_admin
def toggle_mesero(id):
    mesero = db.get_or_404(Mesero, id)
    mesero.activo = not mesero.activo
    db.session.commit()
    flash(f'{mesero.nombre} {"puede ingresar de nuevo" if mesero.activo else "ya no puede ingresar"}.', 'success')
    return redirect(url_for('admin_dashboard'))


@app.route('/admin/logout')
def admin_logout():
    session.pop('admin_logged_in', None)
    return redirect(url_for('admin_login'))


# ==========================================
# 7. INICIALIZACIÓN
# ==========================================
with app.app_context():
    os.makedirs(os.path.join(basedir, 'instance'), exist_ok=True)
    os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

    db.create_all()
    actualizar_esquema()

if __name__ == '__main__':
    app.run(debug=True)