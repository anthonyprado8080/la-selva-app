"""Objetos compartidos entre app.py y los módulos (blueprints)."""
from datetime import datetime, timedelta, timezone

from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def obtener_hora_peru():
    """Hora local de Perú (UTC-5, sin horario de verano)."""
    return datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(hours=5)