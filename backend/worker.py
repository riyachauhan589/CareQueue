import os
import sys

from workers import env, wsgi

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Read the secret from Cloudflare's environment binding.
# Set it before importing the Flask application.
os.environ["SECRET_KEY"] = env.SECRET_KEY
os.environ["DATABASE_URL"] = env.DATABASE_URL

os.environ["CLOUDFLARE_WORKER"] = "true"
from app import create_app

app = create_app("production")

Default = wsgi.entrypoint(app)
