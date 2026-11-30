import os
import click
from flask import Flask, jsonify, render_template, request
from config import config_map
from app.extensions import csrf, db, login_manager
from app.models import Doctor, DoctorSchedule, User
from app.security import is_valid_email, is_valid_phone, validate_password_strength
from app.services import generate_slots_for_doctor
from datetime import date, datetime, time

_BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
_FRONTEND_DIR = os.path.abspath(os.path.join(_BACKEND_DIR, "..", "frontend"))


def create_app(config_name: str = "development", config_overrides: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder=os.path.join(_FRONTEND_DIR, "templates"),
        static_folder=os.path.join(_FRONTEND_DIR, "static"),
    )
    cfg = config_map.get(config_name, config_map["development"])
    app.config.from_object(cfg)
    if config_overrides:
        app.config.update(config_overrides)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @login_manager.unauthorized_handler
    def handle_unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication required."}), 401
        from flask import flash, redirect, url_for

        flash("Please sign in to access that page.", "warning")
        return redirect(url_for("auth.login_page", next=request.path))

    # Register blueprints
    from app.routes.public import public_bp
    from app.routes.auth import auth_bp
    from app.routes.patient import patient_bp
    from app.routes.receptionist import receptionist_bp
    from app.routes.admin import admin_bp
    from app.routes.api import api_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(patient_bp)
    app.register_blueprint(receptionist_bp)
    app.register_blueprint(admin_bp)
    app.register_blueprint(api_bp)

    @app.context_processor
    def inject_clinic_context():
        has_admin = False
        try:
            has_admin = User.query.filter_by(role="admin").first() is not None
        except Exception:
            has_admin = False
        return {
            "clinic_name": app.config.get("CLINIC_NAME", "CareQueue Medical Clinic"),
            "clinic_phone": app.config.get("CLINIC_PHONE", "+1 (555) 234-8910"),
            "clinic_email": app.config.get("CLINIC_EMAIL", "care@carequeue.local"),
            "clinic_address": app.config.get("CLINIC_ADDRESS", "420 Oakridge Medical Plaza, Suite 200"),
            "has_admin_account": has_admin,
            "now_year": datetime.now().year,
        }

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.errorhandler(403)
    def forbidden_error(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Access forbidden."}), 403
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(err):
        if request.path.startswith("/api/"):
            return jsonify({"error": "Resource not found."}), 404
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def internal_error(err):
        db.session.rollback()
        if request.path.startswith("/api/"):
            return jsonify({"error": "An unexpected server error occurred."}), 500
        return render_template("errors/500.html"), 500

    # CLI commands
    @app.cli.command("init-db")
    def init_db_cmd():
        """Create all database tables."""
        db.create_all()
        click.echo("Database tables initialized successfully.")

    @app.cli.command("seed-doctors")
    def seed_doctors_cmd():
        """Seed initial clinic doctors and weekly consultation schedules (no patient or appointment records)."""
        db.create_all()
        seeded = seed_clinic_doctors()
        click.echo(f"Clinic doctors ready ({seeded} new doctors added).")

    @app.cli.command("init-admin")
    @click.option("--name", prompt="Admin Full Name")
    @click.option("--email", prompt="Admin Email")
    @click.option("--phone", prompt="Admin Phone")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def init_admin_cmd(name: str, email: str, phone: str, password: str):
        """Securely create the initial Administrator account."""
        db.create_all()
        if User.query.filter_by(role="admin").first():
            raise click.ClickException("An Administrator account already exists.")
        if not is_valid_email(email):
            raise click.ClickException("Invalid email address.")
        if not is_valid_phone(phone):
            raise click.ClickException("Invalid phone number.")
        ok, msg = validate_password_strength(password)
        if not ok:
            raise click.ClickException(msg)

        admin = User(
            full_name=name.strip(),
            email=email.strip().lower(),
            phone=phone.strip(),
            role="admin",
            is_active_account=True,
        )
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        click.echo(f"Administrator account created for {admin.email}.")

    return app


def seed_clinic_doctors() -> int:
    """Populate clinic doctors and weekly schedules when doctors table is empty. Never seeds patients or appointments."""
    if Doctor.query.count() > 0:
        return 0

    sample_doctors = [
        {
            "full_name": "Dr. Sarah Jenkins",
            "specialization": "Cardiology",
            "qualification": "MD, FACC · Senior Consultant Cardiologist",
            "bio": "Specializes in preventive cardiology, hypertension care, and diagnostic outpatient cardiac assessments.",
            "room_number": "Suite 201",
            "consultation_fee": 120.00,
            "avatar_filename": "doctor_cardiology.jpg",
            "days": [0, 1, 2, 3, 4],
            "start": time(9, 0),
            "end": time(13, 0),
            "duration": 20,
        },
        {
            "full_name": "Dr. David Chen",
            "specialization": "Internal Medicine",
            "qualification": "MD · Board-Certified Primary Care Physician",
            "bio": "Focused on comprehensive adult medicine, chronic care coordination, and preventive health screenings.",
            "room_number": "Suite 104",
            "consultation_fee": 85.00,
            "avatar_filename": "doctor_pediatrics.jpg",
            "days": [0, 1, 2, 3, 4, 5],
            "start": time(9, 30),
            "end": time(16, 30),
            "duration": 20,
        },
        {
            "full_name": "Dr. Amelia Reed",
            "specialization": "Orthopedic Surgery",
            "qualification": "MD · Musculoskeletal & Sports Medicine",
            "bio": "Provides non-surgical joint management, injury evaluations, and post-rehabilitation outpatient follow-ups.",
            "room_number": "Suite 305",
            "consultation_fee": 135.00,
            "avatar_filename": "doctor_orthopedics.jpg",
            "days": [1, 2, 3, 4, 5],
            "start": time(10, 0),
            "end": time(15, 0),
            "duration": 30,
        },
    ]

    added = 0
    for item in sample_doctors:
        doc = Doctor(
            full_name=item["full_name"],
            specialization=item["specialization"],
            qualification=item["qualification"],
            bio=item["bio"],
            room_number=item["room_number"],
            consultation_fee=item["consultation_fee"],
            avatar_filename=item["avatar_filename"],
            is_active=True,
        )
        db.session.add(doc)
        db.session.flush()
        for day_idx in item["days"]:
            sched = DoctorSchedule(
                doctor_id=doc.id,
                day_of_week=day_idx,
                start_time=item["start"],
                end_time=item["end"],
                slot_duration_minutes=item["duration"],
                is_active=True,
            )
            db.session.add(sched)
        db.session.commit()
        generate_slots_for_doctor(doc, date.today(), days_ahead=14)
        added += 1

    return added
