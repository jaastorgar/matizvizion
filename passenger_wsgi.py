"""
passenger_wsgi.py — Punto de entrada para Phusion Passenger en cPanel (BanaHosting).
Este archivo es detectado automáticamente por "Setup Python App" en cPanel.
"""
import os
import sys

# 1. Directorio raíz del proyecto Matizvisión
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
if CURRENT_DIR not in sys.path:
    sys.path.insert(0, CURRENT_DIR)

# 2. Módulo de configuración de Django
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'matiz_vision.settings')

# 3. Instancia WSGI para el servidor web (LiteSpeed / Passenger)
from django.core.wsgi import get_wsgi_application
application = get_wsgi_application()
