"""Cara pública del negocio y datos editables: carta para ver desde casa, página «Nosotros»,
categorías de la carta y ajustes del local (horario, contacto, redes, datos de la boleta).
"""
import csv
import io
import re
from datetime import timedelta

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from acceso import solo_admin
from extensions import db, obtener_hora_peru
from models import Ajuste, Categoria, Plato, Suscriptor
from seguridad import pagina_anterior_segura

bp = Blueprint('sitio', __name__)

# (clave, etiqueta, ayuda, valor inicial, multilínea)
CAMPOS_NEGOCIO = [
    ('nombre', 'Nombre comercial', '', 'La Selva del Prado', False),
    ('eslogan', 'Lema', 'Se muestra bajo el nombre.', 'Restaurante & recreo campestre', False),
    ('ciudad', 'Ciudad', '', 'Tingo María · Huánuco, Perú', False),
    ('direccion', 'Dirección', 'Ej. Carretera Central km 3, frente al grifo.', '', False),
    ('maps_url', 'Enlace de Google Maps', 'Pega el enlace «Compartir» del lugar.', '', False),
    ('horario', 'Horario de atención', 'Ej. Martes a domingo · 9:00 a. m. a 6:00 p. m.', '', False),
    ('telefono', 'Teléfono', '', '', False),
    ('whatsapp', 'WhatsApp', 'Solo números, con código de país. Ej. 51987654321', '', False),
    ('correo', 'Correo electrónico', '', '', False),
    ('facebook', 'Facebook', 'Enlace completo a la página.', '', False),
    ('instagram', 'Instagram', 'Enlace completo al perfil.', '', False),
    ('tiktok', 'TikTok', 'Enlace completo al perfil.', '', False),
    ('quienes_somos', 'Quiénes somos', 'Texto de presentación de la página «Nosotros».',
     'Somos un restaurante y recreo campestre en Tingo María. Cocinamos los sabores de la Amazonía peruana '
     'con insumos de la región y te recibimos en un ambiente natural para compartir en familia.', True),
    ('mision', 'Misión', '', 'Brindar una experiencia gastronómica amazónica auténtica, con atención cálida y '
     'un espacio campestre para descansar y disfrutar.', True),
    ('vision', 'Visión', '', 'Ser el recreo turístico de referencia de la región por la calidad de su cocina, '
     'su servicio y su cuidado del entorno natural.', True),
    ('valores', 'Valores', 'Uno por línea.', 'Hospitalidad\nSabor regional\nCalidad en cada plato\nRespeto por la naturaleza', True),
    ('ruc', 'RUC', 'Aparece en la boleta.', '', False),
    ('razon_social', 'Razón social', 'Aparece en la boleta.', '', False),
    ('mensaje_boleta', 'Mensaje al pie de la boleta', '', '¡Gracias por visitarnos! Te esperamos pronto.', False),
]
VALORES_INICIALES = {clave: inicial for clave, _, _, inicial, _ in CAMPOS_NEGOCIO}

CATEGORIAS_INICIALES = [
    # nombre, título, descripción, icono, es_bebida
    ('Comida', 'Platos de fondo', 'Recetas amazónicas y criollas, preparadas al momento.', 'utensils', False),
    ('Bebida', 'Bebidas y refrescos', 'Jugos y refrescos de frutas de la selva, bien helados.', 'cup', True),
    ('Tragos', 'Tragos y cócteles', 'Coctelería con frutas de la región.', 'glass', True),
    ('Golosinas', 'Golosinas y snacks', 'Algo para picar mientras disfrutas.', 'candy', False),
    ('Piscina', 'Piscina', 'Entradas y servicios del área de piscina.', 'waves', False),
]
ICONOS_CATEGORIA = ['utensils', 'cup', 'glass', 'candy', 'waves', 'flame', 'chef-hat', 'leaf', 'star', 'store', 'tag']


def datos_negocio():
    guardados = {a.clave: a.valor for a in Ajuste.query.all()}
    return {clave: (guardados.get(clave) if guardados.get(clave) is not None else inicial)
            for clave, inicial in VALORES_INICIALES.items()}


def categorias_activas():
    return Categoria.query.filter_by(activa=True).order_by(Categoria.orden, Categoria.id).all()


def todas_las_categorias():
    return Categoria.query.order_by(Categoria.orden, Categoria.id).all()


def carta_por_categoria(solo_disponibles=True):
    """[(categoría, [platos])] en el orden de la carta, sin secciones vacías."""
    consulta = Plato.query.filter_by(disponible=True) if solo_disponibles else Plato.query
    platos = consulta.order_by(Plato.nombre).all()
    secciones = []
    for cat in categorias_activas():
        lista = [p for p in platos if p.categoria == cat.nombre]
        if lista:
            secciones.append((cat, lista))
    return secciones


def sembrar_datos_base():
    """Primera vez: categorías de la carta (más las que ya usen los platos existentes)."""
    if Categoria.query.first() is None:
        for orden, (nombre, titulo, descripcion, icono, es_bebida) in enumerate(CATEGORIAS_INICIALES, start=1):
            db.session.add(Categoria(nombre=nombre, titulo=titulo, descripcion=descripcion, icono=icono,
                                     es_bebida=es_bebida, orden=orden))
        conocidas = {c[0] for c in CATEGORIAS_INICIALES}
        extra = {nombre for (nombre,) in db.session.query(Plato.categoria).distinct()} - conocidas
        for orden, nombre in enumerate(sorted(extra), start=len(CATEGORIAS_INICIALES) + 1):
            db.session.add(Categoria(nombre=nombre, titulo=nombre, orden=orden))
        db.session.commit()


# ------------------------------------------------------------------ páginas públicas

@bp.route('/menu')
def menu_publico():
    return render_template('menu_publico.html', secciones=carta_por_categoria())


# Platos que representan la casa: van primero en la portada y en «Nosotros».
PLATOS_ESTRELLA = ['Tacacho con cecina', 'Ceviche de paiche', 'Patarashca de pescado', 'Jarra de camu camu',
                   'Juane de gallina', 'Plato selvático', 'Camu camu sour', 'Lomo saltado']


def platos_destacados(cantidad):
    """Productos disponibles con foto de la casa, empezando por los platos estrella."""
    con_foto = Plato.query.filter(Plato.disponible.is_(True), Plato.imagen.like('img/%')).order_by(Plato.id).all()
    orden = {nombre: i for i, nombre in enumerate(PLATOS_ESTRELLA)}
    return sorted(con_foto, key=lambda p: orden.get(p.nombre, len(orden)))[:cantidad]


# Portada: fotos grandes de static/img/portada y los platos que las acompañan.
VITRINA = [('piqueo-selvatico.jpg', 'Piqueo selvático'), ('pescado-frito-selvatico.jpg', 'Pescado frito selvático'),
           ('tacacho-con-chorizo.jpg', 'Tacacho con chorizo'), ('chicharron-de-pescado.jpg', 'Chicharrón de pescado')]
PRIMEROS = ['Tacacho con cecina', 'Juane de gallina', 'Patarashca de pescado', 'Ceviche de paiche']
REFRESCOS = [('camu', 'Jarra de camu camu'), ('cocona', 'Jarra de cocona'), ('maracuya', 'Jarra de maracuyá'),
             ('chicha', 'Jarra de chicha morada'), ('limon', 'Jarra de limonada')]


def datos_portada():
    """Contenido de la página de inicio. Solo aparecen productos disponibles, con su precio actual."""
    secciones = carta_por_categoria()
    platos = [p for _, lista in secciones for p in lista]
    por_nombre = {p.nombre: p for p in platos}
    return {
        'secciones': secciones,
        'vitrina': [(foto, por_nombre[n]) for foto, n in VITRINA if n in por_nombre],
        'primeros': [por_nombre[n] for n in PRIMEROS if n in por_nombre],
        'refrescos': [(fruta, por_nombre[n]) for fruta, n in REFRESCOS if n in por_nombre],
        'compartir': [p for p in platos if 'compartir' in (p.presentacion or '').lower()
                      or 'personas' in (p.presentacion or '').lower()],
    }


@bp.route('/nosotros')
def nosotros():
    destacados = platos_destacados(6)
    return render_template('nosotros.html', destacados=destacados)


# ------------------------------------------------------------------ administración

@bp.route('/admin/negocio', methods=['POST'])
@solo_admin
def guardar_negocio():
    for clave, _, _, _, multilinea in CAMPOS_NEGOCIO:
        if clave not in request.form:
            continue
        valor = request.form.get(clave, '').strip()
        valor = valor[:2000] if multilinea else ' '.join(valor.split())[:200]
        if clave in ('maps_url', 'facebook', 'instagram', 'tiktok') and valor and not valor.startswith('https://'):
            flash(f'El enlace de {clave.replace("_url", "").title()} debe empezar con https://', 'error')
            return redirect(url_for('admin_dashboard') + '#negocio')
        if clave == 'whatsapp':
            valor = ''.join(c for c in valor if c.isdigit())
        ajuste = db.session.get(Ajuste, clave) or Ajuste(clave=clave)
        ajuste.valor = valor
        db.session.add(ajuste)
    db.session.commit()
    flash('Datos del negocio guardados. Ya se ven en la web y en las boletas.', 'success')
    return redirect(url_for('admin_dashboard') + '#negocio')


# ------------------------------------------------------------------ suscriptores

# Empieza por letra o número: así tampoco puede colarse una fórmula en el CSV.
CORREO_VALIDO = re.compile(r'[a-z0-9][a-z0-9._%+-]*@[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}')
MAX_SUSCRIPCIONES_HORA = 60  # freno general: en el local todos comparten la misma IP


@bp.route('/suscribirse', methods=['POST'])
def suscribirse():
    volver = redirect(pagina_anterior_segura(url_for('home')).split('#')[0] + '#novedades')
    correo = request.form.get('correo', '').strip().lower()
    if request.form.get('sitio_web'):  # casilla oculta: solo la llenan los robots
        return volver
    if len(correo) > 120 or not CORREO_VALIDO.fullmatch(correo):
        flash('Revisa el correo: debe verse como nombre@gmail.com', 'novedades-error')
        return volver
    if request.form.get('acepto') != '1':
        flash('Marca la casilla para aceptar que te escribamos.', 'novedades-error')
        return volver
    hace_una_hora = obtener_hora_peru() - timedelta(hours=1)
    if Suscriptor.query.filter(Suscriptor.fecha > hace_una_hora).count() >= MAX_SUSCRIPCIONES_HORA:
        flash('No pudimos registrarte ahora. Inténtalo más tarde.', 'novedades-error')
        return volver
    try:
        db.session.add(Suscriptor(correo=correo))
        db.session.commit()
    except IntegrityError:  # ya estaba: se responde igual para no revelar quién está en la lista
        db.session.rollback()
    flash('¡Listo! Tu correo quedó registrado.', 'novedades-ok')
    return volver


@bp.route('/admin/suscriptores.csv')
@solo_admin
def exportar_suscriptores():
    salida = io.StringIO()
    hoja = csv.writer(salida)
    hoja.writerow(['Correo', 'Fecha de registro'])
    for s in Suscriptor.query.order_by(Suscriptor.fecha.desc()):
        hoja.writerow([s.correo, s.fecha.strftime('%d/%m/%Y %H:%M')])
    return Response('\ufeff' + salida.getvalue(), mimetype='text/csv',
                    headers={'Content-Disposition': 'attachment; filename=suscriptores.csv'})


@bp.route('/admin/suscriptor/eliminar/<int:suscriptor_id>', methods=['POST'])
@solo_admin
def eliminar_suscriptor(suscriptor_id):
    suscriptor = db.get_or_404(Suscriptor, suscriptor_id)
    db.session.delete(suscriptor)
    db.session.commit()
    flash('Correo eliminado de la lista.', 'success')
    return redirect(url_for('admin_dashboard') + '#negocio')


def _leer_categoria(cat):
    titulo = ' '.join(request.form.get('titulo', '').split())[:60]
    if not titulo:
        return 'Escribe el nombre que verán los clientes.'
    cat.titulo = titulo
    cat.descripcion = ' '.join(request.form.get('descripcion', '').split())[:160] or None
    icono = request.form.get('icono', 'utensils')
    cat.icono = icono if icono in ICONOS_CATEGORIA else 'utensils'
    cat.es_bebida = request.form.get('es_bebida') == '1'
    cat.orden = max(0, min(99, request.form.get('orden', type=int) or 0))
    return None


@bp.route('/admin/categoria/agregar', methods=['POST'])
@solo_admin
def agregar_categoria():
    titulo = ' '.join(request.form.get('titulo', '').split())[:50]
    if any(c.nombre.casefold() == titulo.casefold() or c.titulo.casefold() == titulo.casefold()
           for c in Categoria.query.all()):
        flash(f'Ya existe la categoría «{titulo}».', 'error')
        return redirect(url_for('admin_dashboard') + '#carta')
    cat = Categoria(nombre=titulo, orden=Categoria.query.count() + 1)
    error = _leer_categoria(cat)
    if error:
        flash(error, 'error')
    else:
        db.session.add(cat)
        db.session.commit()
        flash(f'Categoría «{cat.titulo}» creada.', 'success')
    return redirect(url_for('admin_dashboard') + '#carta')


@bp.route('/admin/categoria/<int:id>/editar', methods=['POST'])
@solo_admin
def editar_categoria(id):
    cat = db.get_or_404(Categoria, id)
    error = _leer_categoria(cat)
    if error:
        db.session.rollback()
        flash(error, 'error')
    else:
        db.session.commit()
        flash(f'Categoría «{cat.titulo}» actualizada.', 'success')
    return redirect(url_for('admin_dashboard') + '#carta')


@bp.route('/admin/categoria/<int:id>/toggle', methods=['POST'])
@solo_admin
def toggle_categoria(id):
    cat = db.get_or_404(Categoria, id)
    cat.activa = not cat.activa
    db.session.commit()
    flash(f'«{cat.titulo}» {"vuelve a mostrarse" if cat.activa else "ya no se muestra"} en la carta.', 'success')
    return redirect(url_for('admin_dashboard') + '#carta')


@bp.route('/admin/categoria/<int:id>/eliminar', methods=['POST'])
@solo_admin
def eliminar_categoria(id):
    cat = db.get_or_404(Categoria, id)
    if Plato.query.filter_by(categoria=cat.nombre).count():
        flash(f'«{cat.titulo}» todavía tiene productos. Muévelos a otra categoría u ocúltala.', 'error')
    else:
        db.session.delete(cat)
        db.session.commit()
        flash(f'Categoría «{cat.titulo}» eliminada.', 'success')
    return redirect(url_for('admin_dashboard') + '#carta')
