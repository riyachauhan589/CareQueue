import os
import secrets
from datetime import timedelta
from dotenv import load_dotenv

basedir = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(basedir, ".env"))


def _default_sqlite_uri():
    if os.environ.get("CLOUDFLARE_WORKER") == "true":
        raise RuntimeError(
            "DATABASE_URL must be configured for Cloudflare Workers."
        )

    instance_dir = os.path.join(basedir, "instance")
    os.makedirs(instance_dir, exist_ok=True)
    return f"sqlite:///{os.path.join(instance_dir, 'carequeue.db')}"

def _database_uri() -> str:
    url = os.environ.get("DATABASE_URL")
    if not url:
        return _default_sqlite_uri()
    # Render/Heroku style URLs use "postgres://", which SQLAlchemy 2 rejects.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = {
        "pool_pre_ping": True,
    }

    # Session & CSRF security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = os.environ.get("SESSION_COOKIE_SAMESITE", "Lax")
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "False").lower() == "true"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_DURATION = timedelta(days=7)
    PERMANENT_SESSION_LIFETIME = timedelta(hours=12)
    WTF_CSRF_ENABLED = True
    WTF_CSRF_TIME_LIMIT = 3600

    # Admin initial bootstrap token (optional in dev; recommended in production)
    ADMIN_SETUP_TOKEN = os.environ.get("ADMIN_SETUP_TOKEN", "").strip()

    # Clinic metadata
    CLINIC_NAME = os.environ.get("CLINIC_NAME", "CareQueue Medical Clinic")
    CLINIC_PHONE = os.environ.get("CLINIC_PHONE", "+1 (555) 234-8910")
    CLINIC_EMAIL = os.environ.get("CLINIC_EMAIL", "care@carequeue.local")
    CLINIC_ADDRESS = os.environ.get("CLINIC_ADDRESS", "420 Oakridge Medical Plaza, Suite 200")

    # Homepage testimonials: no patient-review feature exists yet, so the section shows clearly
    # labelled demonstration cards. Set to "false" to hide the section entirely.
    SHOW_DEMO_TESTIMONIALS = os.environ.get("SHOW_DEMO_TESTIMONIALS", "true").lower() == "true"

    # Cancellation policy: minimum hours before appointment start time
    CANCELLATION_MIN_HOURS = int(os.environ.get("CANCELLATION_MIN_HOURS", "2"))


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class TestingConfig(BaseConfig):
    TESTING = True
    WTF_CSRF_ENABLED = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    ADMIN_SETUP_TOKEN = ""


class ProductionConfig(BaseConfig):
    DEBUG = False
    SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "True").lower() == "true"


config_map = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}
