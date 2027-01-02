"""Cuentas por persona: reglas compartidas por el salón, la caja y las reservas.

Agregar, quitar y cambiar platos pasa siempre por aquí, para que tres cosas no se olviden nunca:
la cuenta suma lo correcto, cocina se entera y lo quitado queda en el registro de anulaciones.
"""
from acceso import mesero_actual, nombre_usuario_actual
from extensions import db
from models import LARGO_NOMBRE_CUENTA, Anulacion, DetallePedido, Pedido
import cocina

LARGO_NOTA = 80
NUMERO_ABSURDO = 1_000_000  # no es un tope de pedidos: un número así es un error al escribir y rompería la base


def leer_cantidad(valor):
    """Unidades pedidas, sin tope: 1, 100 o 5000. Vacío es 0; None si no es un número válido."""
    valor = (valor or '').strip() or '0'
    if not (valor.isascii() and valor.isdigit()) or len(valor) > 15:
        return None
    return int(valor) if int(valor) < NUMERO_ABSURDO else None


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


def limpiar_nota(texto):
    return ' '.join((texto or '').split())[:LARGO_NOTA] or None


def abrir_cuenta(mesa_id, nombre):
    """La cuenta de esa persona en la mesa; si no existe, la crea."""
    cuenta = buscar_cuenta_por_nombre(mesa_id, nombre)
    if cuenta is None:
        mesero = mesero_actual()
        cuenta = Pedido(mesa_id=mesa_id, total=0.0, estado='Pendiente', nombre_cuenta=nombre,
                        mesero_id=mesero.id if mesero else None)
        db.session.add(cuenta)
        db.session.flush()
    return cuenta


def anotar_platos(cuenta, platos):
    """Agrega [(plato, cantidad, nota)] a la cuenta. Falta enviarlos a cocina con enviar_a_cocina()."""
    nuevos = [DetallePedido(pedido_id=cuenta.id, plato_id=plato.id, plato=plato, cantidad=cantidad,
                            precio_unitario=plato.precio, nota=nota) for plato, cantidad, nota in platos]
    db.session.add_all(nuevos)
    db.session.flush()
    return nuevos


def enviar_a_cocina(mesa_id, detalles, observacion=None):
    comanda = cocina.crear_comanda(mesa_id, detalles, mesero=mesero_actual(), observacion=observacion)
    comanda.origen = nombre_usuario_actual()[:20]
    return comanda


def _sin_empezar(detalle):
    return detalle.comanda is not None and detalle.comanda.estado == 'Pendiente'


def sumar_uno(detalle):
    """Uno más del mismo plato. Si cocina ya empezó el anterior, sale una comanda nueva. True si salió."""
    if _sin_empezar(detalle):
        detalle.cantidad += 1
        return False
    nuevos = anotar_platos(detalle.pedido, [(detalle.plato, 1, detalle.nota)])
    enviar_a_cocina(detalle.pedido.mesa_id, nuevos)
    return True


def quitar_unidades(detalle, unidades, motivo=None):
    """Quita unidades, lo registra como anulación y avisa a cocina si ya lo estaba preparando."""
    pedido = detalle.pedido
    producto = detalle.plato.nombre if detalle.plato else 'Producto'
    db.session.add(Anulacion(usuario=nombre_usuario_actual(), mesa_numero=pedido.mesa_asignada.numero,
                             cuenta=pedido.etiqueta_cuenta, pedido_id=pedido.id, producto=producto,
                             cantidad=unidades, importe=round(unidades * detalle.precio_unitario, 2), motivo=motivo))
    if detalle.comanda is not None and detalle.comanda.estado == 'En preparación':
        aviso = f'ANULADO: {unidades}× {producto} ({pedido.etiqueta_cuenta})'
        previa = detalle.comanda.observacion
        detalle.comanda.observacion = (f'{previa} · {aviso}' if previa else aviso)[-200:]
    if unidades >= detalle.cantidad:
        db.session.delete(detalle)
    else:
        detalle.cantidad -= unidades


def cambiar_plato(detalle, plato, unidades, nota=None):
    """Cambia unidades de un plato por otro. True si salió una comanda nueva a cocina."""
    pedido, comanda, sin_empezar = detalle.pedido, detalle.comanda, _sin_empezar(detalle)
    anterior = detalle.plato.nombre if detalle.plato else 'Producto'
    quitar_unidades(detalle, unidades, motivo=f'Cambio por {plato.nombre}'[:120])
    nuevos = anotar_platos(pedido, [(plato, unidades, nota)])
    if sin_empezar:
        nuevos[0].comanda_id = comanda.id
        return False
    enviar_a_cocina(pedido.mesa_id, nuevos,
                    observacion=f'CAMBIO de {pedido.etiqueta_cuenta}: en lugar de {unidades}× {anterior}')
    return True


def cerrar_cambios(pedido):
    """Después de editar: total al día, y la cuenta que se quedó sin platos desaparece."""
    db.session.flush()
    db.session.expire(pedido, ['detalles'])
    if DetallePedido.query.filter_by(pedido_id=pedido.id).count() == 0:
        db.session.delete(pedido)
    else:
        recalcular_total(pedido)
