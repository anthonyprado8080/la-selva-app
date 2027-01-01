"""Modelos de La Selva del Prado: personal, mesas, carta, cuentas, comandas de cocina, caja y negocio."""
from sqlalchemy import inspect, text

from extensions import db, obtener_hora_peru

LARGO_NOMBRE_CUENTA = 40
LARGO_OPERACION = 30
CUENTA_SIN_NOMBRE = 'Cuenta general'
FOTO_PENDIENTE = 'img/marca/foto-pendiente.svg'  # se muestra mientras el producto no tiene foto
FOTO_GENERICA = 'photo-1546069901'  # imagen de internet que antes llevaban los productos sin foto

# Roles del personal (el administrador tiene su propia cuenta).
ROLES_PERSONAL = {
    'mesero': 'Mesero',
    'cajero': 'Cajero',
    'cocina': 'Cocina',
}

# Estados de una comanda (lo que se envía a cocina en cada pedido).
ESTADOS_COMANDA = ('Pendiente', 'En preparación', 'Listo', 'Entregado')

METODOS_PAGO = ('Efectivo', 'Yape/Plin', 'Tarjeta', 'Transferencia')


class Administrador(db.Model):
    """Cuenta de administración. La clave se guarda cifrada (hash), nunca en texto."""
    id = db.Column(db.Integer, primary_key=True)
    usuario = db.Column(db.String(60), unique=True, nullable=False, default='admin')
    password_hash = db.Column(db.String(255), nullable=False)
    clave_actualizada = db.Column(db.DateTime, default=obtener_hora_peru, onupdate=obtener_hora_peru)


class Mesero(db.Model):
    """Persona del equipo: mesero, cajero o cocina (la tabla conserva su nombre histórico)."""
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(60), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    rol = db.Column(db.String(20), nullable=False, default='mesero')
    activo = db.Column(db.Boolean, nullable=False, default=True)
    fecha_creacion = db.Column(db.DateTime, default=obtener_hora_peru)
    ultimo_acceso = db.Column(db.DateTime, nullable=True)

    @property
    def nombre_rol(self):
        return ROLES_PERSONAL.get(self.rol, 'Mesero')


class Mesa(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    numero = db.Column(db.Integer, unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    capacidad = db.Column(db.Integer, nullable=False, default=4)
    ubicacion = db.Column(db.String(50), nullable=False, default='Salón')
    reservada = db.Column(db.Boolean, nullable=False, default=False)
    nota_reserva = db.Column(db.String(80), nullable=True)
    activa = db.Column(db.Boolean, nullable=False, default=True)
    pedidos = db.relationship('Pedido', backref='mesa_asignada', lazy=True)


class Categoria(db.Model):
    """Secciones de la carta, editables desde administración."""
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(50), unique=True, nullable=False)
    titulo = db.Column(db.String(60), nullable=False)
    descripcion = db.Column(db.String(160), nullable=True)
    icono = db.Column(db.String(20), nullable=False, default='utensils')
    es_bebida = db.Column(db.Boolean, nullable=False, default=False)
    orden = db.Column(db.Integer, nullable=False, default=0)
    activa = db.Column(db.Boolean, nullable=False, default=True)


class Plato(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    descripcion = db.Column(db.Text, nullable=True)
    presentacion = db.Column(db.String(40), nullable=True)
    precio = db.Column(db.Float, nullable=False)  # 0: precio pendiente, no se ofrece a los clientes
    categoria = db.Column(db.String(50), nullable=False)
    imagen = db.Column(db.String(300), nullable=True)  # None: la foto se pone después
    disponible = db.Column(db.Boolean, default=True)
    va_a_cocina = db.Column(db.Boolean, nullable=False, default=True)

    @property
    def sin_foto(self):
        return not self.imagen or FOTO_GENERICA in self.imagen

    __table_args__ = (
        db.CheckConstraint('precio >= 0', name='ck_plato_precio'),
    )


class Pedido(db.Model):
    """Una cuenta abierta en una mesa (una por persona o la general de la mesa)."""
    id = db.Column(db.Integer, primary_key=True)
    mesa_id = db.Column(db.Integer, db.ForeignKey('mesa.id'), nullable=False)
    estado = db.Column(db.String(50), default='Pendiente')
    total = db.Column(db.Float, default=0.0)
    fecha_hora = db.Column(db.DateTime, default=obtener_hora_peru)
    fecha_pago = db.Column(db.DateTime, nullable=True)
    metodo_pago = db.Column(db.String(50), nullable=True)
    monto_recibido = db.Column(db.Float, default=0.0)
    vuelto = db.Column(db.Float, default=0.0)
    nombre_cuenta = db.Column(db.String(LARGO_NOMBRE_CUENTA), nullable=True)
    mesero_id = db.Column(db.Integer, db.ForeignKey('mesero.id'), nullable=True)
    cobrado_por = db.Column(db.String(60), nullable=True)
    por_pos = db.Column(db.Boolean, nullable=False, default=False)
    numero_operacion = db.Column(db.String(LARGO_OPERACION), nullable=True)
    detalles = db.relationship('DetallePedido', backref='pedido', lazy=True)
    mesero = db.relationship('Mesero')

    @property
    def etiqueta_cuenta(self):
        return self.nombre_cuenta or CUENTA_SIN_NOMBRE

    @property
    def momento_venta(self):
        return self.fecha_pago or self.fecha_hora

    __table_args__ = (
        db.CheckConstraint("estado IN ('Pendiente', 'Pagado', 'Archivado')", name='ck_pedido_estado'),
        db.CheckConstraint("estado = 'Pendiente' OR monto_recibido >= total", name='ck_pedido_monto'),
    )


class Comanda(db.Model):
    """Cada envío a cocina: agrupa los productos que se pidieron juntos y sigue su preparación."""
    id = db.Column(db.Integer, primary_key=True)
    mesa_id = db.Column(db.Integer, db.ForeignKey('mesa.id'), nullable=False)
    mesero_id = db.Column(db.Integer, db.ForeignKey('mesero.id'), nullable=True)
    origen = db.Column(db.String(20), nullable=False, default='Cliente')
    fecha_hora = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)
    estado = db.Column(db.String(20), nullable=False, default='Pendiente')
    actualizado = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)
    observacion = db.Column(db.String(200), nullable=True)
    mesa = db.relationship('Mesa')
    mesero = db.relationship('Mesero')
    detalles = db.relationship('DetallePedido', backref='comanda', lazy=True)
    historial = db.relationship('HistorialComanda', backref='comanda', lazy=True,
                                order_by='HistorialComanda.fecha')

    @property
    def lineas_cocina(self):
        return [d for d in self.detalles if not d.plato or d.plato.va_a_cocina]


class HistorialComanda(db.Model):
    """Quién movió cada comanda de estado y cuándo (trazabilidad de cocina)."""
    id = db.Column(db.Integer, primary_key=True)
    comanda_id = db.Column(db.Integer, db.ForeignKey('comanda.id'), nullable=False)
    estado_anterior = db.Column(db.String(20), nullable=True)
    estado_nuevo = db.Column(db.String(20), nullable=False)
    usuario = db.Column(db.String(60), nullable=False)
    fecha = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)


class DetallePedido(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    pedido_id = db.Column(db.Integer, db.ForeignKey('pedido.id'), nullable=False)
    plato_id = db.Column(db.Integer, db.ForeignKey('plato.id'), nullable=False)
    comanda_id = db.Column(db.Integer, db.ForeignKey('comanda.id'), nullable=True)
    cantidad = db.Column(db.Integer, nullable=False)
    precio_unitario = db.Column(db.Float, nullable=False)
    hora_pedido = db.Column(db.DateTime, default=obtener_hora_peru)
    nota = db.Column(db.String(80), nullable=True)  # indicación de esa persona: «sin ají»
    plato = db.relationship('Plato')

    __table_args__ = (
        db.CheckConstraint('cantidad > 0', name='ck_detalle_cantidad'),
        db.CheckConstraint('precio_unitario > 0', name='ck_detalle_precio'),
    )


class Anulacion(db.Model):
    """Registro de productos quitados de una cuenta: quién, cuándo, cuánto y por qué."""
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)
    usuario = db.Column(db.String(60), nullable=False)
    mesa_numero = db.Column(db.Integer, nullable=True)
    cuenta = db.Column(db.String(60), nullable=True)
    pedido_id = db.Column(db.Integer, nullable=True)
    producto = db.Column(db.String(100), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False)
    importe = db.Column(db.Float, nullable=False, default=0.0)
    motivo = db.Column(db.String(120), nullable=True)


class CierreCaja(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    fecha_cierre = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)
    cantidad_tickets = db.Column(db.Integer, nullable=False, default=0)
    total_general = db.Column(db.Float, nullable=False, default=0.0)
    total_efectivo = db.Column(db.Float, nullable=False, default=0.0)
    total_yape_plin = db.Column(db.Float, nullable=False, default=0.0)
    total_tarjeta = db.Column(db.Float, nullable=False, default=0.0)
    total_transferencia = db.Column(db.Float, nullable=False, default=0.0)
    cerrado_por = db.Column(db.String(60), nullable=True)
    # Parte de tarjeta y Yape/Plin que pasó por el POS; None en cierres anteriores a este dato.
    total_pos = db.Column(db.Float, nullable=True)


class Ajuste(db.Model):
    """Datos del negocio editables (horario, teléfono, redes, textos de la página «Nosotros»)."""
    clave = db.Column(db.String(40), primary_key=True)
    valor = db.Column(db.Text, nullable=True)


class Reserva(db.Model):
    """Grupo que avisó antes de venir, con lo que va a comer cada persona."""
    id = db.Column(db.Integer, primary_key=True)
    titular = db.Column(db.String(60), nullable=False)
    telefono = db.Column(db.String(20), nullable=True)
    mesa_id = db.Column(db.Integer, db.ForeignKey('mesa.id'), nullable=False)
    fecha_hora = db.Column(db.DateTime, nullable=False)
    nota = db.Column(db.String(120), nullable=True)
    estado = db.Column(db.String(20), nullable=False, default='Reservada')  # Reservada, Atendida, Cancelada
    creado_por = db.Column(db.String(60), nullable=True)
    # Enlaces para elegir sin cuenta: el del grupo y el del organizador, que puede corregir a todos.
    codigo = db.Column(db.String(32), nullable=True)
    codigo_organizador = db.Column(db.String(32), nullable=True)
    abierta = db.Column(db.Boolean, nullable=False, default=True)  # ¿el grupo todavía puede elegir?
    creado = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)
    mesa = db.relationship('Mesa')
    personas = db.relationship('ReservaPersona', backref='reserva', order_by='ReservaPersona.id',
                               cascade='all, delete-orphan')

    @property
    def unidades(self):
        return sum(x.cantidad for p in self.personas for x in p.platos)

    @property
    def total(self):
        return round(sum(x.cantidad * x.plato.precio for p in self.personas for x in p.platos), 2)


class ReservaPersona(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    reserva_id = db.Column(db.Integer, db.ForeignKey('reserva.id'), nullable=False)
    nombre = db.Column(db.String(LARGO_NOMBRE_CUENTA), nullable=False)
    organiza = db.Column(db.Boolean, nullable=False, default=False)
    clave = db.Column(db.String(32), nullable=True)  # la guarda el celular de quien eligió con este nombre
    platos = db.relationship('ReservaPlato', backref='persona', order_by='ReservaPlato.id',
                             cascade='all, delete-orphan')


class ReservaPlato(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    persona_id = db.Column(db.Integer, db.ForeignKey('reserva_persona.id'), nullable=False)
    plato_id = db.Column(db.Integer, db.ForeignKey('plato.id'), nullable=False)
    cantidad = db.Column(db.Integer, nullable=False, default=1)
    nota = db.Column(db.String(80), nullable=True)
    plato = db.relationship('Plato')


class Suscriptor(db.Model):
    """Correo que un visitante dejó en el pie de página para recibir novedades."""
    id = db.Column(db.Integer, primary_key=True)
    correo = db.Column(db.String(120), unique=True, nullable=False)
    fecha = db.Column(db.DateTime, default=obtener_hora_peru, nullable=False)


# ------------------------------------------------------------------ esquema

COLUMNAS_NUEVAS = {
    'pedido': {
        'metodo_pago': 'VARCHAR(50)',
        'monto_recibido': 'FLOAT DEFAULT 0.0',
        'vuelto': 'FLOAT DEFAULT 0.0',
        'nombre_cuenta': f'VARCHAR({LARGO_NOMBRE_CUENTA})',
        'mesero_id': 'INTEGER REFERENCES mesero (id)',
        'fecha_pago': 'DATETIME',
        'cobrado_por': 'VARCHAR(60)',
        'por_pos': 'BOOLEAN NOT NULL DEFAULT 0',
        'numero_operacion': f'VARCHAR({LARGO_OPERACION})',
    },
    'plato': {
        'disponible': 'BOOLEAN DEFAULT 1',
        'presentacion': 'VARCHAR(40)',
        'va_a_cocina': 'BOOLEAN NOT NULL DEFAULT 1',
    },
    'mesero': {
        'rol': "VARCHAR(20) NOT NULL DEFAULT 'mesero'",
        'ultimo_acceso': 'DATETIME',
    },
    'mesa': {
        'capacidad': 'INTEGER NOT NULL DEFAULT 4',
        'ubicacion': "VARCHAR(50) NOT NULL DEFAULT 'Salón'",
        'reservada': 'BOOLEAN NOT NULL DEFAULT 0',
        'nota_reserva': 'VARCHAR(80)',
        'activa': 'BOOLEAN NOT NULL DEFAULT 1',
    },
    'detalle_pedido': {
        'comanda_id': 'INTEGER REFERENCES comanda (id)',
        'nota': 'VARCHAR(80)',
    },
    'reserva': {
        'codigo': 'VARCHAR(32)',
        'codigo_organizador': 'VARCHAR(32)',
        'abierta': 'BOOLEAN NOT NULL DEFAULT 1',
    },
    'reserva_persona': {
        'organiza': 'BOOLEAN NOT NULL DEFAULT 0',
        'clave': 'VARCHAR(32)',
    },
    'cierre_caja': {
        'total_transferencia': 'FLOAT NOT NULL DEFAULT 0.0',
        'cerrado_por': 'VARCHAR(60)',
        'total_pos': 'FLOAT',
    },
}


def actualizar_esquema():
    """Agrega a una base existente las columnas nuevas sin borrar datos."""
    inspector = inspect(db.engine)
    with db.engine.begin() as conexion:
        for tabla, columnas in COLUMNAS_NUEVAS.items():
            existentes = {c['name'] for c in inspector.get_columns(tabla)}
            for nombre, tipo in columnas.items():
                if nombre not in existentes:
                    conexion.execute(text(f'ALTER TABLE {tabla} ADD COLUMN {nombre} {tipo}'))
