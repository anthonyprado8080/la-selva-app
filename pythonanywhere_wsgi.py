"""Archivo WSGI para PythonAnywhere.

Copia este contenido en el archivo WSGI de tu web app
(pestaña Web > «WSGI configuration file») y cambia TU_USUARIO por tu usuario.
"""
import os
import sys

PROYECTO = '/home/TU_USUARIO/LASELVAWEB'
if PROYECTO not in sys.path:
    sys.path.insert(0, PROYECTO)
os.chdir(PROYECTO)

# Activa el modo producción: cookies solo por HTTPS e IP real del visitante.
os.environ['SELVA_PRODUCCION'] = 'pythonanywhere'

from app import app as application  # noqa: E402
