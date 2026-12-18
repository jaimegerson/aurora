# Ficheiro de arranque para cPanel (Setup Python App / Passenger).
import os
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')
from config.wsgi import application  # noqa: E402,F401
