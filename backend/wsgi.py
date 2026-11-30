"""Production entry point: `gunicorn wsgi:app` (run from the backend/ folder)."""
import os

from app import create_app, seed_clinic_doctors
from app.extensions import db

app = create_app(os.environ.get("FLASK_ENV", "production"))

with app.app_context():
    db.create_all()  # no-op for existing tables; the reference_number unique constraint already exists
    if os.environ.get("CAREQUEUE_AUTO_SEED_DOCTORS", "false").lower() == "true":
        seed_clinic_doctors()
