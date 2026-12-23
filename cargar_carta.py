"""Carga la carta base de La Selva del Prado (platos, bebidas y tragos con sus fotos).

Uso:  python cargar_carta.py

Solo agrega los productos que todavía no existen (compara por nombre), así que se puede
ejecutar varias veces sin duplicar nada. Los precios son un punto de partida: ajústalos
desde Administración > Carta.
"""
from app import app
from extensions import db
from models import Plato

# (archivo en static/img/carta, nombre, categoría, precio, presentación, descripción, va a cocina)
CARTA = [
    ('arroz-chaufa-de-pollo.jpg', 'Arroz chaufa de pollo', 'Comida', 18.0, None,
     'Arroz salteado al wok con pollo, huevo y cebollita china.', True),
    ('arroz-chaufa-de-cecina.jpg', 'Arroz chaufa de cecina', 'Comida', 22.0, None,
     'Chaufa regional con cecina, chorizo y plátano maduro.', True),
    ('arroz-chaufa-de-mariscos.jpg', 'Arroz chaufa de mariscos', 'Comida', 28.0, None,
     'Arroz al wok con langostinos, calamar y verduras.', True),
    ('alitas-bbq.jpg', 'Alitas BBQ', 'Comida', 22.0, '8 unidades',
     'Alitas glaseadas en salsa barbacoa con ensalada y cremas.', True),
    ('saltado-de-cecina.jpg', 'Saltado de cecina', 'Comida', 25.0, None,
     'Cecina salteada con cebolla, tomate y ají, acompañada de patacones.', True),
    ('lomo-saltado.jpg', 'Lomo saltado', 'Comida', 30.0, None,
     'Trozos de lomo salteados al wok con papas fritas y arroz.', True),
    ('saltado-de-langostinos.jpg', 'Saltado de langostinos', 'Comida', 32.0, None,
     'Langostinos salteados al wok con papas fritas y arroz.', True),
    ('pechuga-a-la-plancha.jpg', 'Pechuga a la plancha', 'Comida', 22.0, None,
     'Pechuga de pollo a la parrilla con papas fritas y ensalada fresca.', True),
    ('ceviche-de-paiche.jpg', 'Ceviche de paiche', 'Comida', 32.0, None,
     'Paiche fresco en limón con cebolla, ají charapita y chifles.', True),
    ('ceviche-mixto.jpg', 'Ceviche mixto', 'Comida', 35.0, None,
     'Pescado, langostinos y calamar en leche de tigre, con chifles.', True),
    ('plato-selvatico.jpg', 'Plato selvático', 'Comida', 35.0, None,
     'Tacacho, cecina, chorizo regional, yuca frita y plátano maduro.', True),
    ('tacacho-con-cecina.jpg', 'Tacacho con cecina', 'Comida', 25.0, None,
     'Plátano verde asado y majado con manteca, cecina ahumada y sarsa criolla.', True),
    ('tacacho-con-chorizo.jpg', 'Tacacho con chorizo', 'Comida', 23.0, None,
     'Tacacho tradicional con chorizo regional y sarsa criolla.', True),
    ('tacacho-mixto.jpg', 'Tacacho mixto', 'Comida', 28.0, None,
     'Tacacho con cecina y chorizo regional, acompañado de sarsa criolla.', True),
    ('patarashca-de-pescado.jpg', 'Patarashca de pescado', 'Comida', 30.0, None,
     'Pescado de río sazonado con sacha culantro y asado en hoja de bijao.', True),
    ('timbuche-de-pescado.jpg', 'Timbuche de pescado', 'Comida', 24.0, None,
     'Caldo concentrado de pescado de río con sacha culantro.', True),
    ('pescado-frito-selvatico.jpg', 'Pescado frito selvático', 'Comida', 28.0, None,
     'Pescado de río frito con patacones, ensalada y limón.', True),
    ('parrillada-regional.jpg', 'Parrillada regional', 'Comida', 38.0, 'Para 2 personas',
     'Cecina, chorizo y carnes a la parrilla con patacones y limón.', True),
    ('piqueo-selvatico.jpg', 'Piqueo selvático', 'Comida', 30.0, 'Para compartir',
     'Chorizo, yuca frita, bolitas de plátano, cecina y cremas de la casa.', True),
    ('chicharron-de-pescado.jpg', 'Chicharrón de pescado', 'Comida', 26.0, None,
     'Trozos de pescado crocante con sarsa criolla y limón.', True),
    ('juane-de-gallina.jpg', 'Juane de gallina', 'Comida', 20.0, None,
     'Arroz sazonado con gallina, huevo y aceituna, envuelto en hoja de bijao.', True),
    ('cuy-frito.jpg', 'Cuy frito', 'Comida', 40.0, None,
     'Cuy dorado acompañado de papas sancochadas y ají de la casa.', True),
    ('parrillada-de-la-casa.jpg', 'Parrillada de la casa', 'Comida', 45.0, 'Para compartir',
     'Selección de carnes y pescado asados al carbón con plátano.', True),
    ('jarra-de-camu-camu.jpg', 'Jarra de camu camu', 'Bebida', 12.0, '1 litro',
     'Refresco natural de camu camu, fuente de vitamina C.', True),
    ('jarra-de-camu-camu-familiar.jpg', 'Jarra de camu camu familiar', 'Bebida', 20.0, '2 litros',
     'Refresco natural de camu camu para toda la mesa.', True),
    ('limonada.jpg', 'Limonada', 'Bebida', 5.0, 'Vaso',
     'Limonada fresca preparada al momento.', True),
    ('limonada-frozen.jpg', 'Limonada frozen', 'Bebida', 15.0, '1 litro',
     'Limonada frapeada, bien helada.', True),
    ('jarra-de-cocona.jpg', 'Jarra de cocona', 'Bebida', 10.0, '1 litro',
     'Refresco natural de cocona, la fruta ácida de la selva.', True),
    ('jarra-de-chicha-morada.jpg', 'Jarra de chicha morada', 'Bebida', 10.0, '1 litro',
     'Maíz morado hervido con piña, canela y clavo.', True),
    ('jarra-de-maracuya.jpg', 'Jarra de maracuyá', 'Bebida', 10.0, '1 litro',
     'Refresco natural de maracuyá.', True),
    ('jarra-de-limonada.jpg', 'Jarra de limonada', 'Bebida', 12.0, '1 litro',
     'Limonada fresca para compartir.', True),
    ('coca-cola-personal.jpg', 'Coca-Cola personal', 'Bebida', 3.5, '400 ml',
     'Gaseosa helada.', False),
    ('agua-cielo.jpg', 'Agua Cielo', 'Bebida', 2.5, '625 ml',
     'Agua de mesa sin gas.', False),
    ('camu-camu-sour.jpg', 'Camu camu sour', 'Tragos', 18.0, None,
     'Pisco, camu camu, limón y clara de huevo.', True),
    ('arcoiris-selvatico.jpg', 'Arcoíris selvático', 'Tragos', 20.0, None,
     'Cóctel de capas con frutas tropicales.', True),
    ('chilcano-de-jengibre.jpg', 'Chilcano de jengibre', 'Tragos', 16.0, None,
     'Pisco, ginger ale, limón y jengibre.', True),
    ('coctel-de-algarrobina.jpg', 'Cóctel de algarrobina', 'Tragos', 18.0, None,
     'Pisco, algarrobina, leche evaporada y canela.', True),
    ('coronarita.jpg', 'Coronarita', 'Tragos', 25.0, None,
     'Margarita frozen con una Coronita invertida.', True),
    ('pina-colada.jpg', 'Piña colada', 'Tragos', 18.0, None,
     'Ron, crema de coco y piña.', True),
    ('mojito.jpg', 'Mojito', 'Tragos', 16.0, None,
     'Ron blanco, hierbabuena, limón y soda.', True),
    ('frozen-de-mango.jpg', 'Frozen de mango', 'Tragos', 16.0, None,
     'Mango frapeado con un toque de ron.', True),
    ('coronita.jpg', 'Cerveza Coronita', 'Tragos', 8.0, '355 ml',
     'Cerveza helada con limón.', False),
]


def main():
    agregados = 0
    with app.app_context():
        existentes = {p.nombre.casefold() for p in Plato.query.all()}
        for archivo, nombre, categoria, precio, presentacion, descripcion, va_a_cocina in CARTA:
            if nombre.casefold() in existentes:
                continue
            db.session.add(Plato(nombre=nombre, categoria=categoria, precio=precio, presentacion=presentacion,
                                 descripcion=descripcion, imagen=f'img/carta/{archivo}', va_a_cocina=va_a_cocina,
                                 disponible=True))
            agregados += 1
        db.session.commit()
    print(f'Carta lista: {agregados} productos nuevos.')


if __name__ == '__main__':
    main()
