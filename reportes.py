"""Reportes de ventas para el administrador: por día, hora, producto, categoría, método de pago y personal,
además de anulaciones y tiempos de cocina, con exportación a CSV.
"""
import csv
import io
from collections import defaultdict
from datetime import date, datetime, timedelta

from flask import Blueprint, Response, render_template, request
from sqlalchemy import func

from acceso import solo_admin
from extensions import db, obtener_hora_peru
from models import METODOS_PAGO, Anulacion, Comanda, HistorialComanda, Pedido

bp = Blueprint('reportes', __name__, url_prefix='/reportes')

MAX_DIAS = 92
DIAS_SEMANA = ['lun', 'mar', 'mié', 'jue', 'vie', 'sáb', 'dom']


def _rango():
    hoy = obtener_hora_peru().date()

    def leer(nombre, por_defecto):
        try:
            return date.fromisoformat(request.args.get(nombre, ''))
        except ValueError:
            return por_defecto

    hasta = min(leer('hasta', hoy), hoy)
    desde = leer('desde', hasta - timedelta(days=6))
    if desde > hasta:
        desde, hasta = hasta, desde
    if (hasta - desde).days >= MAX_DIAS:
        desde = hasta - timedelta(days=MAX_DIAS - 1)
    return desde, hasta


def ventas_en_rango(desde, hasta):
    momento = func.coalesce(Pedido.fecha_pago, Pedido.fecha_hora)
    inicio = datetime.combine(desde, datetime.min.time())
    fin = datetime.combine(hasta + timedelta(days=1), datetime.min.time())
    return (Pedido.query.filter(Pedido.estado.in_(('Pagado', 'Archivado')), momento >= inicio, momento < fin)
            .order_by(momento).all())


def _celda(valor):
    texto = str(valor)
    return "'" + texto if texto[:1] in ('=', '+', '-', '@') else texto


@bp.route('/')
@solo_admin
def index():
    desde, hasta = _rango()
    ventas = ventas_en_rango(desde, hasta)
    total = round(sum(v.total for v in ventas), 2)

    dias = []
    por_dia = defaultdict(lambda: [0.0, 0])
    for v in ventas:
        d = por_dia[v.momento_venta.date()]
        d[0] += v.total
        d[1] += 1
    dia = desde
    while dia <= hasta:
        importe, tickets = por_dia.get(dia, (0.0, 0))
        dias.append({'fecha': dia, 'etiqueta': f"{DIAS_SEMANA[dia.weekday()]} {dia.day:02d}/{dia.month:02d}",
                     'total': round(importe, 2), 'tickets': tickets})
        dia += timedelta(days=1)

    por_hora = defaultdict(float)
    for v in ventas:
        por_hora[v.momento_venta.hour] += v.total
    horas = [{'hora': h, 'total': round(por_hora.get(h, 0.0), 2)} for h in range(8, 24)] if ventas else []

    metodos = {m: 0.0 for m in METODOS_PAGO}
    for v in ventas:
        metodos[v.metodo_pago or 'Efectivo'] = metodos.get(v.metodo_pago or 'Efectivo', 0.0) + v.total

    productos = defaultdict(lambda: {'unidades': 0, 'importe': 0.0, 'categoria': ''})
    categorias = defaultdict(float)
    for v in ventas:
        for d in v.detalles:
            nombre = d.plato.nombre if d.plato else 'Producto retirado'
            p = productos[nombre]
            p['unidades'] += d.cantidad
            p['importe'] += d.cantidad * d.precio_unitario
            p['categoria'] = d.plato.categoria if d.plato else '—'
            categorias[p['categoria']] += d.cantidad * d.precio_unitario
    top = sorted(({'nombre': n, **datos} for n, datos in productos.items()),
                 key=lambda p: (-p['importe'], p['nombre']))[:10]

    personal = defaultdict(lambda: {'tickets': 0, 'total': 0.0})
    for v in ventas:
        quien = v.mesero.nombre.title() if v.mesero else 'Clientes (autoservicio)'
        personal[quien]['tickets'] += 1
        personal[quien]['total'] += v.total
    personal = sorted(({'nombre': n, **d} for n, d in personal.items()), key=lambda x: -x['total'])

    inicio = datetime.combine(desde, datetime.min.time())
    fin = datetime.combine(hasta + timedelta(days=1), datetime.min.time())
    anulaciones = (Anulacion.query.filter(Anulacion.fecha >= inicio, Anulacion.fecha < fin)
                   .order_by(Anulacion.fecha.desc()).all())

    # Tiempo de cocina: desde que llega la comanda hasta que cocina la marca como lista.
    listos = (db.session.query(Comanda.fecha_hora, HistorialComanda.fecha)
              .join(HistorialComanda, HistorialComanda.comanda_id == Comanda.id)
              .filter(HistorialComanda.estado_nuevo == 'Listo', Comanda.fecha_hora >= inicio, Comanda.fecha_hora < fin)
              .all())
    minutos = [(listo - llegada).total_seconds() / 60 for llegada, listo in listos if listo >= llegada]
    tiempo_cocina = round(sum(minutos) / len(minutos)) if minutos else None

    unidades = sum(p['unidades'] for p in productos.values())
    hoy = obtener_hora_peru().date()
    atajos = [(etiqueta, (hoy - timedelta(days=atras)).isoformat(), hasta == hoy and (hasta - desde).days == atras)
              for atras, etiqueta in ((0, 'Hoy'), (6, '7 días'), (29, '30 días'), (89, '90 días'))]
    return render_template(
        'reportes.html', desde=desde, hasta=hasta, ventas=ventas, total=total, unidades=unidades,
        promedio=round(total / len(ventas), 2) if ventas else 0.0, dias=dias, horas=horas,
        maximo_dia=max((d['total'] for d in dias), default=0), maximo_hora=max((h['total'] for h in horas), default=0),
        metodos=metodos, total_pos=round(sum(v.total for v in ventas if v.por_pos), 2), top=top, categorias=sorted(categorias.items(), key=lambda c: -c[1]), personal=personal,
        anulaciones=anulaciones, total_anulado=round(sum(a.importe for a in anulaciones), 2),
        tiempo_cocina=tiempo_cocina, comandas_medidas=len(minutos), hoy=hoy, atajos=atajos)


@bp.route('/ventas.csv')
@solo_admin
def exportar():
    desde, hasta = _rango()
    salida = io.StringIO()
    escritor = csv.writer(salida)
    escritor.writerow(['Ticket', 'Fecha de pago', 'Mesa', 'Cuenta', 'Atendió', 'Cobró', 'Detalle', 'Método de pago',
                       'Total', 'Recibido', 'Vuelto', 'Por POS', 'N° de operación'])
    for v in ventas_en_rango(desde, hasta):
        detalle = ' | '.join(f"{d.cantidad} x {d.plato.nombre if d.plato else 'Producto retirado'}" for d in v.detalles)
        escritor.writerow([f'{v.id:06d}', v.momento_venta.strftime('%d/%m/%Y %H:%M'), v.mesa_asignada.numero,
                           _celda(v.etiqueta_cuenta), _celda(v.mesero.nombre if v.mesero else ''),
                           _celda(v.cobrado_por or ''), _celda(detalle), v.metodo_pago,
                           f'{v.total:.2f}', f'{v.monto_recibido:.2f}', f'{v.vuelto:.2f}',
                           'Sí' if v.por_pos else 'No', _celda(v.numero_operacion or '')])
    nombre = f'ventas-{desde.isoformat()}-a-{hasta.isoformat()}.csv'
    return Response('﻿' + salida.getvalue(), mimetype='text/csv; charset=utf-8',
                    headers={'Content-Disposition': f'attachment; filename={nombre}'})
