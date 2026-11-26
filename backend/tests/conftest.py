import re
from datetime import date, time, timedelta
import pytest
from app import create_app
from app.extensions import db
from app.models import Doctor, DoctorSchedule, User
from app.services import generate_slots_for_doctor


@pytest.fixture()
def app(tmp_path):
    db_file = tmp_path / "test_carequeue.db"
    application = create_app("testing")
    application.config.update(
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{db_file}",
        WTF_CSRF_ENABLED=True,
        ADMIN_SETUP_TOKEN="",
    )

    with application.app_context():
        db.create_all()
        yield application
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def seeded_doctor(app):
    with app.app_context():
        doc = Doctor(
            full_name="Dr. Sarah Jenkins",
            specialization="Cardiology",
            qualification="MD, FACC",
            room_number="Suite 201",
            consultation_fee=120.00,
            is_active=True,
        )
        db.session.add(doc)
        db.session.flush()
        target_day = date.today() + timedelta(days=1)
        sched = DoctorSchedule(
            doctor_id=doc.id,
            day_of_week=target_day.weekday(),
            start_time=time(9, 0),
            end_time=time(11, 0),
            slot_duration_minutes=30,
            is_active=True,
        )
        db.session.add(sched)
        db.session.commit()
        generate_slots_for_doctor(doc, target_day, days_ahead=1)
        return doc.id


def extract_csrf_token(html_bytes: bytes) -> str:
    html = html_bytes.decode("utf-8", errors="ignore")
    match = re.search(r'<meta\s+name="csrf-token"\s+content="([^"]+)"', html)
    if match:
        return match.group(1)
    match_input = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    return match_input.group(1) if match_input else ""
