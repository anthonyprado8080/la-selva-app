"""Pantalla de cocina: comandas en orden de llegada y su avance hasta la mesa.

Pendiente -> En preparación -> Listo -> Entregado
Cocina mueve las dos primeras; el mesero (o caja) confirma la entrega en la mesa.
Cada cambio queda en el historial con quién lo hizo y a qué hora.
"""
from datetime import timedelta

from flask import Blueprint, flash, jsonify, redirect, render_template, request, url_for

from acceso import cocina_requerida, entrega_requerida, nombre_usuario_actual, rol_actual
from extensions import db, obtener_hora_peru
from models import Comanda, HistorialComanda
from seguridad import pagina_anterior_segura

bp = Blueprint('cocina', __name__, url_prefix='/cocina')

ACTIVAS = ('Pendiente', 'En preparación', 'Listo')
SIGUIENTE = {'Pendiente': 'En preparación', 'En preparación': 'Listo', 'Listo': 'Entregado'}
VENTANA_HORAS = 18  # comandas más antiguas ya no se muestran (turnos anteriores)


def registrar_cambio(comanda, nuevo):
    anterior = comanda.estado
    comanda.estado = nuevo
    comanda.actualizado = obtener_hora_peru()
    db.session.add(HistorialComanda(comanda_id=comanda.id, estado_anterior=anterior, estado_nuevo=nuevo,
                                    usuario=nombre_usuario_actual()))


def crear_comanda(mesa_id, detalles, mesero=None, observacion=None):
    """Una comanda por cada envío. Si nada va a cocina (p. ej. entradas a piscina), queda lista para entregar."""
    comanda = Comanda(mesa_id=mesa_id, mesero_id=mesero.id if mesero else None,
                      origen=mesero.nombre if mesero else 'Cliente',
                      observacion=(observacion or '').strip()[:200] or None)
    db.session.add(comanda)
    db.session.flush()
    for detalle in detalles:
        detalle.comanda_id = comanda.id
    va_a_cocina = any(d.plato is None or d.plato.va_a_cocina for d in detalles)
    db.session.add(HistorialComanda(comanda_id=comanda.id, estado_anterior=None, estado_nuevo='Pendiente',
                                    usuario=nombre_usuario_actual()))
    if not va_a_cocina:
        registrar_cambio(comanda, 'Listo')
    return comanda


def comandas_activas():
    desde = obtener_hora_peru() - timedelta(hours=VENTANA_HORAS)
    comandas = (Comanda.query.filter(Comanda.estado.in_(ACTIVAS), Comanda.fecha_hora >= desde)
                .order_by(Comanda.fecha_hora).all())
    return [c for c in comandas if c.detalles]


def comandas_listas():
    """Lo que cocina ya terminó y espera que alguien lo lleve a la mesa."""
    return [c for c in comandas_activas() if c.estado == 'Listo']


def firma_comandas():
    activas = comandas_activas()
    # Incluye el plato, no solo la cantidad: cambiar uno por otro también debe avisar.
    partes = [f'{c.id}{c.estado[0]}' + ','.join(f'{d.plato_id}x{d.cantidad}' for d in c.detalles) for c in activas]
    return '|'.join(partes), activas


@bp.route('/')
@cocina_requerida
def pantalla():
    _, activas = firma_comandas()
    columnas = {estado: [c for c in activas if c.estado == estado] for estado in ACTIVAS}
    desde = obtener_hora_peru() - timedelta(hours=VENTANA_HORAS)
    entregadas = (Comanda.query.filter(Comanda.estado == 'Entregado', Comanda.fecha_hora >= desde)
                  .order_by(Comanda.actualizado.desc()).limit(8).all())
    return render_template('cocina.html', columnas=columnas, entregadas=entregadas, ahora=obtener_hora_peru())


@bp.route('/api/estado')
@entrega_requerida
def api_estado():
    firma, activas = firma_comandas()
    return jsonify({'firma': firma, 'pendientes': sum(c.estado == 'Pendiente' for c in activas),
                    'listas': sum(c.estado == 'Listo' for c in activas)})


@bp.route('/comanda/<int:comanda_id>/avanzar', methods=['POST'])
@entrega_requerida
def avanzar(comanda_id):
    comanda = db.get_or_404(Comanda, comanda_id)
    volver = pagina_anterior_segura(url_for('cocina.pantalla'))
    esperado = request.form.get('desde')
    if comanda.estado != esperado or comanda.estado not in SIGUIENTE:
        flash(f'La comanda de la mesa {comanda.mesa.numero} ya había cambiado a «{comanda.estado}».', 'info')
        return redirect(volver)

    nuevo = SIGUIENTE[comanda.estado]
    rol = rol_actual()
    if nuevo in ('En preparación', 'Listo') and rol not in ('cocina', 'admin'):
        flash('Solo cocina marca el avance de la preparación.', 'error')
        return redirect(volver)
    registrar_cambio(comanda, nuevo)
    db.session.commit()
    mensajes = {'En preparación': f'Mesa {comanda.mesa.numero}: en preparación.',
                'Listo': f'Mesa {comanda.mesa.numero}: listo para llevar. El salón ya fue avisado.',
                'Entregado': f'Pedido de la mesa {comanda.mesa.numero} entregado.'}
    flash(mensajes[nuevo], 'success')
    return redirect(volver)
