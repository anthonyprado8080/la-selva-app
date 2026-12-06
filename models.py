"""Modelos principales de La Selva del Prado (mesas, meseros, carta, pedidos y cierres)."""
from sqlalchemy import inspect, text

from extensions import db, obtener_hora_peru

LARGO_NOMBRE_CUENTA = 40
CUENTA_SIN_NOMBRE = 'Cuenta general'


class Mesero(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(60), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    activo = db.Column(db.Boolean, nullable=False, default=True)
    fecha_creacion = db.Column(db.DateTime, default=obtener_hora_peru)


class Mesa(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    numero = db.Column(db.Integer, unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    pedidos = db.relationship('Pedido', backref='mesa_asignada', lazy=True)


class Plato(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.Text, nullable=True)
    precio = db.Column(db.Float, nullable=False)
    categoria = db.Column(db.String(50), nullable=False)
    imagen = db.Column(db.String(300), default='https://images.unsplash.com/photo-1546069901-ba9599a7e63c?auto=format&fit=crop&w=300&q=80')
    disponible = db.Column(db.Boolean, default=True)

    __table_args__ = (
        db.CheckConstraint('precio > 0', name='ck_plato_precio'),
    )


class Pedido(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    mesa_id = db.Column(db.Integer, db.ForeignKey('mesa.id'), nullable=False)
    estado = db.Column(db.String(50), default='Pendiente')
    total = db.Column(db.Float, default=0.0)
    fecha_hora = db.Column(db.DateTime, default=obtener_hora_peru)
    metodo_pago = db.Column(db.String(50), nullable=True)
    monto_recibido = db.Column(db.Float, default=0.0)
    vuelto = db.Column(db.Float, default=0.0)
    nombre_cuenta = db.Column(db.String(LARGO_NOMBRE_CUENTA), nullable=True)
    mesero_id = db.Column(db.Integer, db.ForeignKey('mesero.id'), nullable=True)
    detalles = db.relationship('DetallePedido', backref='pedido', lazy=True)
    mesero = db.relationship('Mesero')

    @property
    def etiqueta_cuenta(self):
        return self.nombre_cuenta or CUENTA_SIN_NOMBRE

    __table_args__ = (
        db.CheckConstraint("estado IN ('Pendiente', 'Pagado', 'Archivado')", name='ck_pedido_estado'),
        db.CheckConstraint("estado = 'Pendiente' OR monto_recibido >= total", name='ck_pedido_monto'),
    )


class DetallePedido(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    pedido_id = db.Column(db.Integer, db.ForeignKey('pedido.id'), nullable=False)
    plato_id = db.Column(db.Integer, db.ForeignKey('plato.id'), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False)
    precio_unitario = db.Column(db.Float, nullable=False)
    hora_pedido = db.Column(db.DateTime, default=obtener_hora_peru)
    plato = db.relationship('Plato')

    __table_args__ = (
        db.CheckConstraint('cantidad > 0', name='ck_detalle_cantidad'),
        db.CheckConstraint('precio_unitario > 0', name='ck_detalle_precio'),
    )


class CierreCaja(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    fecha_cierre = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)
    cantidad_tickets = db.Column(db.Integer, nullable=False, default=0)
    total_general = db.Column(db.Float, nullable=False, default=0.0)
    total_efectivo = db.Column(db.Float, nullable=False, default=0.0)
    total_yape_plin = db.Column(db.Float, nullable=False, default=0.0)
    total_tarjeta = db.Column(db.Float, nullable=False, default=0.0)


def actualizar_esquema():
    """Agrega a una base existente las columnas nuevas sin borrar datos."""
    inspector = inspect(db.engine)
    columnas_pedido = {c['name'] for c in inspector.get_columns('pedido')}
    nuevas_pedido = {
        'metodo_pago': 'VARCHAR(50)',
        'monto_recibido': 'FLOAT DEFAULT 0.0',
        'vuelto': 'FLOAT DEFAULT 0.0',
        'nombre_cuenta': f'VARCHAR({LARGO_NOMBRE_CUENTA})',
        'mesero_id': 'INTEGER REFERENCES mesero (id)',
    }
    columnas_plato = {c['name'] for c in inspector.get_columns('plato')}

    with db.engine.begin() as conexion:
        for nombre, tipo in nuevas_pedido.items():
            if nombre not in columnas_pedido:
                conexion.execute(text(f'ALTER TABLE pedido ADD COLUMN {nombre} {tipo}'))
        if 'disponible' not in columnas_plato:
            conexion.execute(text('ALTER TABLE plato ADD COLUMN disponible BOOLEAN DEFAULT 1'))