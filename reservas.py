"""Reservas con los platos de cada persona y control de la mesa por nombres.

Antes de llegar, la reserva guarda quién viene y qué va a comer: se corrige libremente y no toca
la caja ni la cocina. Al llegar, cada persona pasa a tener su propia cuenta en la mesa y todo sale
a cocina en una sola comanda. Desde ahí la misma pantalla controla las cuentas reales.

El grupo elige desde su celular entrando a la misma web, en «Mi reserva», con un código corto. Hay dos:
el del grupo, donde cada uno solo toca lo suyo, y el del organizador, que además corrige a cualquiera.
"""
import secrets
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import quote

from flask import Blueprint, abort, flash, jsonify, make_response, redirect, render_template, request, session, url_for

import cuentas
import sitio
from acceso import nombre_usuario_actual, personal_requerido
from extensions import db, obtener_hora_peru
from models import (LARGO_NOMBRE_CUENTA, DetallePedido, Mesa, Pedido, Plato, Reserva, ReservaPersona,
                    ReservaPlato)
from seguridad import limitador

bp = Blueprint('reservas', __name__)

MAX_PERSONAS = 100
MAX_UNIDADES_INVITADO = 20  # tope por persona cuando elige el propio grupo
DIAS_COOKIE = 90
LETRAS_CODIGO = 'ABCDEFGHJKMNPQRSTUVWXYZ23456789'  # sin 0/O ni 1/I/L: se dictan por teléfono
LARGO_CODIGO = 6
MARGEN_MESA = timedelta(hours=2)  # dos reservas más juntas que esto en la misma mesa merecen un aviso


# ------------------------------------------------------------------ consultas

def reservas_vigentes():
    return Reserva.query.filter_by(estado='Reservada').order_by(Reserva.fecha_hora).all()


def reservas_de_hoy():
    """{mesa_id: [reservas]} de hoy (y las atrasadas que nadie cerró), para el salón."""
    fin = obtener_hora_peru().replace(hour=23, minute=59, second=59)
    por_mesa = {}
    for r in reservas_vigentes():
        if r.fecha_hora <= fin:
            por_mesa.setdefault(r.mesa_id, []).append(r)
    return por_mesa


def firma_reservas():
    """Cambia cuando cambia cualquier reserva de hoy: así el salón se actualiza solo."""
    return '/'.join(f'{r.id}@{r.mesa_id}{r.fecha_hora:%H%M}x{r.unidades}p{len(r.personas)}'
                    for lista in reservas_de_hoy().values() for r in lista)


# ------------------------------------------------------------------ lectura de formularios

def _leer_datos(reserva):
    """Titular, teléfono, mesa, fecha y nota. Devuelve el error, o None si todo está bien."""
    titular = ' '.join(request.form.get('titular', '').split())[:60]
    if not titular:
        return 'Escribe el nombre completo de quien organiza.'
    mesa = db.session.get(Mesa, request.form.get('mesa_id', type=int) or 0)
    if mesa is None or not mesa.activa:
        return 'Elige una mesa disponible.'
    try:
        momento = datetime.strptime(f"{request.form.get('fecha')} {request.form.get('hora')}", '%Y-%m-%d %H:%M')
    except ValueError:
        return 'Revisa la fecha y la hora.'
    if momento != reserva.fecha_hora and momento < obtener_hora_peru() - timedelta(hours=1):
        return 'Esa fecha y hora ya pasaron.'
    reserva.titular, reserva.mesa_id, reserva.fecha_hora = titular, mesa.id, momento
    reserva.telefono = ' '.join(request.form.get('telefono', '').split())[:20] or None
    reserva.nota = ' '.join(request.form.get('nota', '').split())[:120] or None
    return None


def _avisar_cruce(reserva):
    for otra in reservas_vigentes():
        if otra.id != reserva.id and otra.mesa_id == reserva.mesa_id \
                and abs(otra.fecha_hora - reserva.fecha_hora) < MARGEN_MESA:
            flash(f'Ojo: esa mesa también está reservada para {otra.titular} a las {otra.fecha_hora:%H:%M}.', 'info')


def _leer_platos():
    """[(plato, cantidad, nota)] marcados en el formulario."""
    nota = cuentas.limpiar_nota(request.form.get('nota'))
    elegidos = []
    for clave, valor in request.form.items():
        if clave.startswith('plato_') and clave[6:].isdecimal() and valor.isdecimal() and 0 < int(valor) <= 99:
            plato = db.session.get(Plato, int(clave[6:]))
            if plato and plato.disponible:
                elegidos.append((plato, int(valor), nota))
    return elegidos


def _leer_cambio(linea):
    """(plato nuevo, unidades, nota) para cambiar una línea; None si no es válido."""
    plato = db.session.get(Plato, request.form.get('plato_id', type=int) or 0)
    unidades = request.form.get('cantidad', type=int) or 0
    if plato is None or not plato.disponible or plato.id == linea.plato_id or not 1 <= unidades <= linea.cantidad:
        return None
    return plato, unidades, cuentas.limpiar_nota(request.form.get('nota'))


# ------------------------------------------------------------------ lista y datos de la reserva

@bp.route('/reservas')
@personal_requerido
def lista():
    ahora = obtener_hora_peru()
    hoy, proximas = [], []
    for r in reservas_vigentes():
        (hoy if r.fecha_hora.date() <= ahora.date() else proximas).append(r)
    return render_template('reservas.html', hoy=hoy, proximas=proximas, ahora=ahora,
                           mesas=Mesa.query.filter_by(activa=True).order_by(Mesa.numero).all())


@bp.route('/reservas/nueva', methods=['POST'])
@personal_requerido
def nueva():
    reserva = Reserva(creado_por=nombre_usuario_actual())
    error = _leer_datos(reserva)
    if error:
        flash(error, 'error')
        return redirect(url_for('reservas.lista'))
    organizador = cuentas.limpiar_nombre_cuenta(reserva.titular)
    reserva.personas.append(ReservaPersona(nombre=organizador, organiza=True))
    vistos = {organizador.casefold()}
    for linea in request.form.get('personas', '').replace(',', '\n').splitlines():
        nombre = cuentas.limpiar_nombre_cuenta(linea)
        if nombre and nombre.casefold() not in vistos and len(vistos) < MAX_PERSONAS:
            vistos.add(nombre.casefold())
            reserva.personas.append(ReservaPersona(nombre=nombre))
    db.session.add(reserva)
    db.session.commit()
    _avisar_cruce(reserva)
    flash('Reserva guardada. Envía el código para que cada persona elija sus platos.', 'success')
    return redirect(url_for('reservas.ver', reserva_id=reserva.id))


def _vigente_o_redirigir(reserva_id):
    """(reserva, None) si se puede editar; si ya se abrió o canceló, (None, a dónde ir)."""
    reserva = db.get_or_404(Reserva, reserva_id)
    if reserva.estado == 'Reservada':
        return reserva, None
    if reserva.estado == 'Atendida':
        flash(f'La reserva de {reserva.titular} ya está en la mesa: aquí tienes sus cuentas.', 'info')
        return None, redirect(url_for('reservas.mesa', mesa_id=reserva.mesa_id))
    flash(f'La reserva de {reserva.titular} fue cancelada.', 'info')
    return None, redirect(url_for('reservas.lista'))


@bp.route('/reservas/<int:reserva_id>/datos', methods=['POST'])
@personal_requerido
def guardar_datos(reserva_id):
    reserva, salida = _vigente_o_redirigir(reserva_id)
    if salida:
        return salida
    error = _leer_datos(reserva)
    if error:
        db.session.rollback()
        flash(error, 'error')
    else:
        db.session.commit()
        _avisar_cruce(reserva)
        flash('Datos de la reserva actualizados.', 'success')
    return redirect(url_for('reservas.ver', reserva_id=reserva_id))


@bp.route('/reservas/<int:reserva_id>/cancelar', methods=['POST'])
@personal_requerido
def cancelar(reserva_id):
    reserva, salida = _vigente_o_redirigir(reserva_id)
    if salida:
        return salida
    reserva.estado = 'Cancelada'
    db.session.commit()
    flash(f'Reserva de {reserva.titular} cancelada.', 'success')
    return redirect(url_for('reservas.lista'))


# ------------------------------------------------------------------ antes de llegar

def _ficha(persona_id, nombre, lineas, **extra):
    return {'id': persona_id, 'nombre': nombre, 'lineas': lineas, **extra,
            'unidades': sum(x['cantidad'] for x in lineas),
            'total': round(sum(x['cantidad'] * x['precio'] for x in lineas), 2)}


def _fichas(reserva):
    return [_ficha(p.id, p.nombre, [
        {'id': x.id, 'nombre': x.plato.nombre, 'imagen': x.plato.imagen, 'cantidad': x.cantidad,
         'precio': x.plato.precio, 'nota': x.nota, 'estado': None if x.plato.disponible else 'Agotado'}
        for x in p.platos], organiza=p.organiza, clave=p.clave) for p in reserva.personas]


def _codigo_nuevo():
    while True:
        codigo = ''.join(secrets.choice(LETRAS_CODIGO) for _ in range(LARGO_CODIGO))
        if not Reserva.query.filter((Reserva.codigo == codigo) | (Reserva.codigo_organizador == codigo)).first():
            return codigo


def _asegurar_codigos(reserva):
    if not reserva.codigo or not reserva.codigo_organizador:
        reserva.codigo = reserva.codigo or _codigo_nuevo()
        reserva.codigo_organizador = reserva.codigo_organizador or _codigo_nuevo()
        db.session.commit()


def _mensajes(reserva):
    """Mensajes de WhatsApp ya escritos: la dirección de la web y el código de la reserva."""
    web = url_for('home', _external=True).rstrip('/')
    negocio = sitio.datos_negocio()['nombre']
    cuando = f'{reserva.fecha_hora:%d/%m} a las {reserva.fecha_hora:%H:%M}'
    para_grupo = (f'Vamos a {negocio} el {cuando}. Entra a {web} , toca «Mi reserva», escribe el código '
                  f'{reserva.codigo} y elige tus platos con tu nombre.')
    para_organizador = (f'Hola, {reserva.titular}. Tu reserva en {negocio} es el {cuando}.\n\n'
                        f'Entra a {web} y toca «Mi reserva».\n'
                        f'Tu código de organizador: {reserva.codigo_organizador} (solo para ti: corrige a todos)\n'
                        f'Código para tu grupo: {reserva.codigo}\n\n'
                        'Cada persona pone su nombre y elige sus platos.')
    numero = ''.join(c for c in reserva.telefono or '' if c.isdigit())
    if len(numero) == 9:
        numero = '51' + numero  # celular peruano escrito sin código de país
    return {'grupo': para_grupo, 'organizador': para_organizador,
            'wa_grupo': 'https://wa.me/?text=' + quote(para_grupo),
            'wa_organizador': f'https://wa.me/{numero}?text=' + quote(para_organizador)}


def _firma(reserva):
    return f'{reserva.estado}{int(bool(reserva.abierta))}' + '|'.join(
        f'{p.id}{p.nombre}:' + ','.join(f'{x.plato_id}x{x.cantidad}{x.nota or ""}' for x in p.platos) for p in reserva.personas)


def _pantalla(personas, **datos):
    resumen = Counter()
    for persona in personas:
        for x in persona['lineas']:
            resumen[x['nombre']] += x['cantidad']
    return render_template('personas.html', personas=personas, resumen=resumen.most_common(),
                           total=round(sum(p['total'] for p in personas), 2), secciones=sitio.carta_por_categoria(),
                           largo_nombre=LARGO_NOMBRE_CUENTA, largo_nota=cuentas.LARGO_NOTA, **datos)


@bp.route('/reservas/<int:reserva_id>')
@personal_requerido
def ver(reserva_id):
    reserva, salida = _vigente_o_redirigir(reserva_id)
    if salida:
        return salida
    _asegurar_codigos(reserva)
    return _pantalla(_fichas(reserva), reserva=reserva, mesa=reserva.mesa, mensajes=_mensajes(reserva),
                     solo_esta_pc=request.host.split(':')[0] in ('localhost', '127.0.0.1'),
                     cuentas_en_mesa=len(cuentas.cuentas_abiertas(reserva.mesa_id)),
                     mesas=Mesa.query.filter_by(activa=True).order_by(Mesa.numero).all(),
                     accion_url=url_for('reservas.editar', reserva_id=reserva.id))


@bp.route('/reservas/<int:reserva_id>/editar', methods=['POST'])
@personal_requerido
def editar(reserva_id):
    reserva, salida = _vigente_o_redirigir(reserva_id)
    if salida:
        return salida
    persona, error, listo = _aplicar(reserva)
    if error:
        db.session.rollback()
        flash(error, 'error')
        return redirect(url_for('reservas.ver', reserva_id=reserva_id))
    db.session.commit()
    if listo:
        flash(listo, 'success')
    return redirect(url_for('reservas.ver', reserva_id=reserva_id, _anchor=f'persona-{persona.id}' if persona else None))


def _buscar(reserva):
    """(persona, línea) a las que apunta el formulario, siempre dentro de esta reserva."""
    persona = next((p for p in reserva.personas if p.id == request.form.get('persona_id', type=int)), None)
    linea = next((x for p in reserva.personas for x in p.platos if x.id == request.form.get('linea_id', type=int)), None)
    return persona, linea


def _aplicar(reserva):
    """Hace el cambio pedido en la reserva: (persona, error, mensaje). Quien llama confirma o descarta."""
    accion = request.form.get('accion')
    persona, linea = _buscar(reserva)
    error, listo = None, None

    if accion in ('persona', 'renombrar'):
        nombre = cuentas.limpiar_nombre_cuenta(request.form.get('nombre'))
        repetida = next((p for p in reserva.personas if nombre and p.nombre.casefold() == nombre.casefold()), None)
        if not nombre:
            error = 'Escribe el nombre de la persona.'
        elif repetida and repetida is not persona:
            error = f'{repetida.nombre} ya está en la reserva. Agrega un apellido para distinguirlos.'
        elif accion == 'renombrar' and persona:
            persona.nombre = nombre
        elif accion == 'persona' and len(reserva.personas) < MAX_PERSONAS:
            persona = ReservaPersona(nombre=nombre)
            reserva.personas.append(persona)
            _sumar_a_reserva(persona, _leer_platos())
            listo = f'{nombre} ya está en la reserva.'
        else:
            error = f'La reserva admite hasta {MAX_PERSONAS} personas.'
    elif accion == 'agregar' and persona:
        platos = _leer_platos()
        if platos:
            _sumar_a_reserva(persona, platos)
            listo = f'Platos agregados a {persona.nombre}.'
        else:
            error = 'Elige al menos un plato.'
    elif accion == 'quitar_persona' and persona:
        listo = f'{persona.nombre} salió de la reserva.'
        reserva.personas.remove(persona)
        persona = None
    elif linea is None:
        error = 'Ese plato ya no está en la reserva.'
    else:
        persona = linea.persona
        if accion == 'sumar':
            linea.cantidad = min(99, linea.cantidad + 1)
        elif accion == 'restar' and linea.cantidad > 1:
            linea.cantidad -= 1
        elif accion in ('restar', 'eliminar'):
            persona.platos.remove(linea)
        elif accion == 'cambiar':
            cambio = _leer_cambio(linea)
            if cambio is None:
                error = 'Elige un plato distinto y una cantidad válida.'
            else:
                anterior = linea.plato.nombre
                if cambio[1] == linea.cantidad:
                    persona.platos.remove(linea)
                else:
                    linea.cantidad -= cambio[1]
                _sumar_a_reserva(persona, [cambio])
                listo = f'{persona.nombre}: {anterior} cambiado por {cambio[0].nombre}.'
    return persona, error, listo


def _sumar_a_reserva(persona, platos):
    """Si ya tenía ese plato con la misma indicación, suma; si no, agrega la línea."""
    for plato, cantidad, nota in platos:
        igual = next((x for x in persona.platos if x.plato_id == plato.id and x.nota == nota), None)
        if igual:
            igual.cantidad = min(99, igual.cantidad + cantidad)
        else:
            persona.platos.append(ReservaPlato(plato_id=plato.id, plato=plato, cantidad=cantidad, nota=nota))


@bp.route('/reservas/<int:reserva_id>/estado')
@personal_requerido
def estado(reserva_id):
    return jsonify({'firma': _firma(db.get_or_404(Reserva, reserva_id))})


@bp.route('/reservas/<int:reserva_id>/elecciones', methods=['POST'])
@personal_requerido
def alternar_elecciones(reserva_id):
    reserva, salida = _vigente_o_redirigir(reserva_id)
    if salida:
        return salida
    reserva.abierta = not reserva.abierta
    db.session.commit()
    flash('El grupo puede elegir otra vez.' if reserva.abierta
          else 'Elecciones cerradas: el grupo ve la lista, pero ya no la cambia.', 'success')
    return redirect(url_for('reservas.ver', reserva_id=reserva.id))


# ------------------------------------------------------------------ «Mi reserva»: el grupo elige sin cuenta

def _buscar_codigo(texto):
    codigo = ''.join(c for c in (texto or '').upper() if c.isalnum())
    if len(codigo) != LARGO_CODIGO:
        return None, codigo
    return Reserva.query.filter((Reserva.codigo == codigo) | (Reserva.codigo_organizador == codigo)).first(), codigo


def _por_codigo(codigo):
    """(reserva, es_organizador), o 404. Quien no entró por «Mi reserva» también cuenta como intento."""
    conocido = codigo in session.get('grupos', [])
    if not conocido and limitador.minutos_bloqueado('grupo'):
        abort(404)
    reserva, limpio = _buscar_codigo(codigo)
    if reserva is None:
        limitador.registrar_fallo('grupo')
        abort(404)
    if not conocido:
        session['grupos'] = (session.get('grupos', []) + [codigo])[-5:]
    return reserva, reserva.codigo_organizador == limpio


@bp.route('/mi-reserva', methods=['GET', 'POST'])
def entrar():
    if request.method == 'POST':
        if (minutos := limitador.minutos_bloqueado('grupo')):
            flash(f'Demasiados códigos equivocados. Espera {minutos} min y vuelve a intentarlo.', 'error')
            return redirect(url_for('reservas.entrar'))
        reserva, codigo = _buscar_codigo(request.form.get('codigo'))
        if reserva is None:
            limitador.registrar_fallo('grupo')
            flash('No encontramos ese código. Revísalo con quien organiza tu grupo.', 'error')
            return redirect(url_for('reservas.entrar'))
        session['grupos'] = ([c for c in session.get('grupos', []) if c != codigo] + [codigo])[-5:]
        return redirect(url_for('reservas.grupo', codigo=codigo))
    return render_template('mi_reserva.html', largo_codigo=LARGO_CODIGO)


def _mis_claves(reserva):
    """Claves de las personas que eligieron desde este celular (una familia puede compartirlo)."""
    return {c for c in request.cookies.get(f'grupo_{reserva.id}', '').split('.') if c}


@bp.route('/grupo/<codigo>')
def grupo(codigo):
    reserva, organizador = _por_codigo(codigo)
    claves = _mis_claves(reserva)
    personas = _fichas(reserva)
    for p in personas:
        p['mia'] = bool(p['clave']) and p['clave'] in claves or (organizador and p['organiza'])
        p['libre'] = not p['clave'] and not p['organiza'] and not p['lineas']
    return render_template('grupo.html', reserva=reserva, organizador=organizador, codigo=codigo,
                           mias=[p for p in personas if p['mia']], personas=personas,
                           puede_elegir=reserva.estado == 'Reservada' and reserva.abierta,
                           eligieron=sum(1 for p in personas if p['lineas']),
                           total=round(sum(p['total'] for p in personas), 2),
                           mensajes=_mensajes(reserva) if organizador else None,
                           secciones=sitio.carta_por_categoria(), largo_nombre=LARGO_NOMBRE_CUENTA,
                           largo_nota=cuentas.LARGO_NOTA, accion_url=url_for('reservas.grupo_editar', codigo=codigo))


@bp.route('/grupo/<codigo>/estado')
def grupo_estado(codigo):
    return jsonify({'firma': _firma(_por_codigo(codigo)[0])})


@bp.route('/grupo/<codigo>/editar', methods=['POST'])
def grupo_editar(codigo):
    reserva, organizador = _por_codigo(codigo)
    volver = url_for('reservas.grupo', codigo=codigo)
    if reserva.estado != 'Reservada' or not reserva.abierta:
        flash('Las elecciones ya se cerraron. Si necesitas un cambio, pídelo al restaurante.', 'error')
        return redirect(volver)

    accion, claves = request.form.get('accion'), _mis_claves(reserva)
    persona, linea = _buscar(reserva)
    # El dueño se decide según lo que la acción toca de verdad, no por el otro dato que venga en el formulario.
    dueno = persona if accion in ('agregar', 'renombrar', 'quitar_persona') else (linea.persona if linea else None)
    if accion != 'persona':
        libre = dueno is not None and not dueno.clave and not dueno.organiza and not dueno.platos
        suya = dueno is not None and bool(dueno.clave) and dueno.clave in claves
        if dueno is None or not (organizador or suya or (libre and accion == 'agregar')):
            flash('Solo puedes cambiar tus propios platos. Para corregir a otra persona, avisa a quien organiza.', 'error')
            return redirect(volver)
        if dueno.organiza and accion == 'quitar_persona':
            flash('Quien organiza no puede salir de la lista. Si se cancela, avisa al restaurante.', 'error')
            return redirect(volver)

    persona, error, listo = _aplicar(reserva)
    if not error and persona is not None and sum(x.cantidad for x in persona.platos) > MAX_UNIDADES_INVITADO:
        error = f'Son demasiados productos para una persona (máximo {MAX_UNIDADES_INVITADO}).'
    if error:
        db.session.rollback()
        flash(error, 'error')
        return redirect(volver)
    # Este celular queda como dueño de quien acaba de elegir; si fue el organizador ayudando, no se lo quita a nadie.
    if persona is not None and not persona.clave and not organizador:
        persona.clave = secrets.token_urlsafe(12)
        claves.add(persona.clave)
    db.session.commit()
    if listo:
        flash(listo, 'success')
    respuesta = make_response(redirect(volver + (f'#persona-{persona.id}' if persona else '')))
    if claves:
        respuesta.set_cookie(f'grupo_{reserva.id}', '.'.join(sorted(claves)), max_age=DIAS_COOKIE * 86400,
                             httponly=True, samesite='Lax', secure=request.is_secure)
    return respuesta


@bp.route('/reservas/<int:reserva_id>/llegaron', methods=['POST'])
@personal_requerido
def llegaron(reserva_id):
    """Abre la mesa: una cuenta por persona y una sola comanda para cocina con todo."""
    reserva, salida = _vigente_o_redirigir(reserva_id)
    if salida:
        return salida
    volver = redirect(url_for('reservas.ver', reserva_id=reserva.id))
    agotados = sorted({x.plato.nombre for p in reserva.personas for x in p.platos if not x.plato.disponible})
    if agotados:
        flash(f'Ya no hay: {", ".join(agotados)}. Cámbialo por otro plato antes de enviar a cocina.', 'error')
        return volver
    if not reserva.unidades:
        flash('Anota al menos un plato antes de abrir la mesa.', 'error')
        return volver
    # Si dos meseros tocan el botón a la vez, solo el primero la abre.
    if not Reserva.query.filter_by(id=reserva.id, estado='Reservada').update({'estado': 'Atendida'}):
        db.session.rollback()
        return redirect(url_for('reservas.mesa', mesa_id=reserva.mesa_id))

    todos, abiertas = [], []
    for persona in reserva.personas:
        if persona.platos:
            cuenta = cuentas.abrir_cuenta(reserva.mesa_id, persona.nombre)
            todos += cuentas.anotar_platos(cuenta, [(x.plato, x.cantidad, x.nota) for x in persona.platos])
            abiertas.append(cuenta)
    nota = f'Reserva {reserva.titular}' + (f': {reserva.nota}' if reserva.nota else '')
    cuentas.enviar_a_cocina(reserva.mesa_id, todos, observacion=nota)
    for cuenta in abiertas:
        cuentas.cerrar_cambios(cuenta)
    db.session.commit()
    sin_platos = [p.nombre for p in reserva.personas if not p.platos]
    flash(f'Mesa {reserva.mesa.numero} abierta con {len(abiertas)} '
          f'{"cuenta" if len(abiertas) == 1 else "cuentas"}. El pedido ya está en cocina.', 'success')
    if sin_platos:
        flash(f'Aún no piden: {", ".join(sin_platos)}. Agrégalos cuando elijan.', 'info')
    return redirect(url_for('reservas.mesa', mesa_id=reserva.mesa_id))


# ------------------------------------------------------------------ ya en la mesa

def _sin_pedir(mesa_id):
    """Quienes vinieron con la última reserva de la mesa y todavía no tienen cuenta."""
    desde = obtener_hora_peru() - timedelta(hours=12)
    ultima = (Reserva.query.filter(Reserva.mesa_id == mesa_id, Reserva.estado == 'Atendida', Reserva.fecha_hora >= desde)
              .order_by(Reserva.fecha_hora.desc()).first())
    if ultima is None:
        return []
    con_cuenta = {(p.nombre_cuenta or '').casefold()
                  for p in Pedido.query.filter(Pedido.mesa_id == mesa_id, Pedido.fecha_hora >= desde)}
    return [p.nombre for p in ultima.personas if p.nombre.casefold() not in con_cuenta]


@bp.route('/mesas/<int:mesa_id>/personas')
@personal_requerido
def mesa(mesa_id):
    la_mesa = db.get_or_404(Mesa, mesa_id)
    personas = [_ficha(c.id, c.etiqueta_cuenta, [
        {'id': d.id, 'nombre': d.plato.nombre if d.plato else 'Producto', 'imagen': d.plato.imagen if d.plato else None, 'cantidad': d.cantidad,
         'precio': d.precio_unitario, 'nota': d.nota, 'estado': d.comanda.estado if d.comanda else None}
        for d in c.detalles]) for c in cuentas.cuentas_abiertas(la_mesa.id)]
    return _pantalla(personas, reserva=None, mesa=la_mesa, sin_pedir=_sin_pedir(la_mesa.id) if personas else [], accion_url=url_for('reservas.editar_mesa', mesa_id=la_mesa.id))


@bp.route('/mesas/<int:mesa_id>/personas/editar', methods=['POST'])
@personal_requerido
def editar_mesa(mesa_id):
    la_mesa = db.get_or_404(Mesa, mesa_id)
    accion = request.form.get('accion')
    cuenta, linea = None, None
    if request.form.get('linea_id'):
        linea = db.session.get(DetallePedido, request.form.get('linea_id', type=int) or 0)
        cuenta = linea.pedido if linea else None
    elif request.form.get('persona_id'):
        cuenta = db.session.get(Pedido, request.form.get('persona_id', type=int) or 0)
    volver = url_for('reservas.mesa', mesa_id=la_mesa.id)
    if accion != 'persona' and (cuenta is None or cuenta.mesa_id != la_mesa.id or cuenta.estado != 'Pendiente'):
        flash('Esa cuenta o ese plato ya no está abierto (quizá ya se cobró o lo cambió otra persona).', 'error')
        return redirect(volver)

    error, listo = None, None
    if accion == 'persona':
        nombre, platos = cuentas.limpiar_nombre_cuenta(request.form.get('nombre')), _leer_platos()
        if not nombre:
            error = 'Escribe el nombre de la persona.'
        elif not platos:
            error = f'Elige qué va a pedir {nombre}: la cuenta se abre con su primer plato.'
        elif cuentas.buscar_cuenta_por_nombre(la_mesa.id, nombre):
            error = f'{nombre} ya tiene cuenta en esta mesa. Usa «Agregar platos» en su tarjeta.'
        else:
            cuenta = cuentas.abrir_cuenta(la_mesa.id, nombre)
            cuentas.enviar_a_cocina(la_mesa.id, cuentas.anotar_platos(cuenta, platos))
            listo = f'{nombre} ya está en la mesa y su pedido en cocina.'
    elif accion == 'renombrar':
        nombre = cuentas.limpiar_nombre_cuenta(request.form.get('nombre'))
        if not nombre:
            error = 'Escribe el nombre de la persona.'
        elif cuentas.buscar_cuenta_por_nombre(la_mesa.id, nombre, excluir=cuenta.id):
            error = f'En esta mesa ya hay otra cuenta a nombre de {nombre}.'
        else:
            cuenta.nombre_cuenta = nombre
    elif accion == 'agregar':
        platos = _leer_platos()
        if platos:
            cuentas.enviar_a_cocina(la_mesa.id, cuentas.anotar_platos(cuenta, platos))
            listo = f'Agregado a {cuenta.etiqueta_cuenta}. Ya está en cocina.'
        else:
            error = 'Elige al menos un plato.'
    elif linea is None:
        error = 'No se reconoció el cambio.'
    elif accion == 'sumar':
        if not linea.plato or not linea.plato.disponible:
            error = 'Ese plato ya no está disponible.'
        elif cuentas.sumar_uno(linea):
            listo = f'1 más de {linea.plato.nombre} para {cuenta.etiqueta_cuenta}: ya está en cocina.'
    elif accion in ('restar', 'eliminar'):
        cuentas.quitar_unidades(linea, 1 if accion == 'restar' else linea.cantidad)
    elif accion == 'cambiar':
        cambio = _leer_cambio(linea)
        if cambio is None:
            error = 'Elige un plato distinto y una cantidad válida.'
        else:
            anterior = linea.plato.nombre if linea.plato else 'Producto'
            cuentas.cambiar_plato(linea, *cambio)
            listo = f'{cuenta.etiqueta_cuenta}: {anterior} cambiado por {cambio[0].nombre}. Cocina ya lo ve.'
    if error:
        db.session.rollback()
        flash(error, 'error')
        return redirect(volver)
    ancla = f'#persona-{cuenta.id}'
    cuentas.cerrar_cambios(cuenta)
    db.session.commit()
    if listo:
        flash(listo, 'success')
    return redirect(volver + ancla)
