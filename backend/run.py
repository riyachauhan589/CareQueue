import os
from app import create_app, seed_clinic_doctors
from app.extensions import db

env_name = os.environ.get("FLASK_ENV", "development")
app = create_app(env_name)

with app.app_context():
    db.create_all()
    if os.environ.get("CAREQUEUE_AUTO_SEED_DOCTORS", "true").lower() == "true":
        seed_clinic_doctors()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    host = os.environ.get("HOST", "127.0.0.1")
    debug = app.config.get("DEBUG", True)
    app.run(host=host, port=port, debug=debug)
