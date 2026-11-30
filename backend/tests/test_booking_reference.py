"""Booking reference ID, confirmation page, tracking and public-page tests."""
import re
from datetime import date, timedelta

import pytest

from app.extensions import db
from app.models import Appointment, AppointmentSlot, Doctor, User
from app.services import (
    BookingError,
    book_appointment,
    generate_reference_number,
    lookup_throttle,
    normalize_reference,
)
from tests.conftest import extract_csrf_token
from tests.test_carequeue import _login, _logout, _register_patient

REF_RE = re.compile(r"^CQ-\d{8}-[A-Z0-9]{5}$")


@pytest.fixture(autouse=True)
def _reset_throttle():
    lookup_throttle.reset()
    yield
    lookup_throttle.reset()


def _first_slots(app, doctor_id, n=2):
    with app.app_context():
        slots = (
            AppointmentSlot.query.filter_by(doctor_id=doctor_id, is_available=True)
            .order_by(AppointmentSlot.slot_date, AppointmentSlot.start_time)
            .limit(n)
            .all()
        )
        return [s.id for s in slots]


def _book(client, doctor_id, slot_id, reason="checkup", token=None):
    if token is None:
        token = extract_csrf_token(client.get("/patient/dashboard").data)
    return client.post(
        "/patient/book",
        data={"csrf_token": token, "doctor_id": doctor_id, "slot_id": slot_id, "reason": reason},
        follow_redirects=False,
    )


def test_reference_format_and_uniqueness(app):
    with app.app_context():
        refs = {generate_reference_number(date(2026, 11, 30)) for _ in range(300)}
        assert len(refs) == 300
        assert all(REF_RE.match(r) and r.startswith("CQ-20261130-") for r in refs)


def test_normalize_reference():
    assert normalize_reference(" cq-20261130-a8f21 ") == "CQ-20261130-A8F21"
    assert normalize_reference("nonsense") == ""
    assert normalize_reference("CQ-2026-1") == ""
    assert normalize_reference(None) == ""
    # legacy 6-char references stay searchable
    assert normalize_reference("CQ-20261130-A8F21B") == "CQ-20261130-A8F21B"


def test_booking_redirects_to_confirmation_with_saved_ref(app, client, seeded_doctor):
    _register_patient(client)
    slot_ids = _first_slots(app, seeded_doctor)
    resp = _book(client, seeded_doctor, slot_ids[0])
    assert resp.status_code == 302
    assert "/patient/appointments/CQ-" in resp.headers["Location"]
    assert "confirmed=1" in resp.headers["Location"]

    page = client.get(resp.headers["Location"])
    html = page.data.decode()
    assert page.status_code == 200
    assert "BOOKING CONFIRMED!" in html

    with app.app_context():
        appt = Appointment.query.one()
        assert REF_RE.match(appt.reference_number)
        # every value on the confirmation comes from the saved row
        assert appt.reference_number in html
        assert "Alice Johnson" in html
        assert "Dr. Sarah Jenkins" in html
        assert "Cardiology" in html
        assert "$120.00" in html
        assert "Confirmed" in html
        assert appt.doctor_id == seeded_doctor
        assert appt.slot_id == slot_ids[0]
        assert appt.start_time.strftime("%I:%M %p").lstrip("0") in html
    for label in ("Copy Booking ID", "View My Appointment", "Download Appointment Confirmation", "Back to Home"):
        assert label in html


def test_each_booking_gets_unique_id_visible_in_dashboard(app, client, seeded_doctor):
    _register_patient(client)
    s1, s2 = _first_slots(app, seeded_doctor, 2)
    r1 = _book(client, seeded_doctor, s1)
    r2 = _book(client, seeded_doctor, s2)
    ref1 = r1.headers["Location"].split("/")[-1].split("?")[0]
    ref2 = r2.headers["Location"].split("/")[-1].split("?")[0]
    assert ref1 != ref2
    dash = client.get("/patient/dashboard").data.decode()
    assert ref1 in dash and ref2 in dash


def test_double_booking_blocked_and_no_fake_confirmation(app, client, seeded_doctor):
    _register_patient(client, email="a@example.com", name="Alice A")
    slot_id = _first_slots(app, seeded_doctor, 1)[0]
    assert _book(client, seeded_doctor, slot_id).status_code == 302
    _logout(client)

    _register_patient(client, email="b@example.com", name="Bob B", phone="+15550003333")
    resp = _book(client, seeded_doctor, slot_id)
    # failure goes back with an error, never to a confirmation page
    assert resp.status_code == 302
    assert "/patient/appointments/" not in resp.headers["Location"]
    follow = client.get(resp.headers["Location"]).data.decode()
    assert "already booked" in follow or "just booked" in follow
    assert "BOOKING CONFIRMED" not in follow
    with app.app_context():
        assert Appointment.query.count() == 1


def test_failed_save_never_returns_confirmation(app, client, seeded_doctor, monkeypatch):
    _register_patient(client)
    slot_id = _first_slots(app, seeded_doctor, 1)[0]

    from sqlalchemy.exc import OperationalError

    real_commit = db.session.commit

    def boom():
        raise OperationalError("COMMIT", {}, Exception("disk I/O error"))

    token = extract_csrf_token(client.get("/patient/dashboard").data)
    monkeypatch.setattr(db.session, "commit", boom)
    resp = _book(client, seeded_doctor, slot_id, token=token)
    monkeypatch.setattr(db.session, "commit", real_commit)
    assert "/patient/appointments/" not in resp.headers["Location"]
    with app.app_context():
        assert Appointment.query.count() == 0
        # slot is released again, so the patient can retry
        assert db.session.get(AppointmentSlot, slot_id).is_available is True
    # retry now succeeds
    ok = _book(client, seeded_doctor, slot_id)
    assert "/patient/appointments/CQ-" in ok.headers["Location"]


def test_reference_collision_is_retried(app, client, seeded_doctor, monkeypatch):
    _register_patient(client)
    s1, s2 = _first_slots(app, seeded_doctor, 2)
    first = _book(client, seeded_doctor, s1)
    taken = first.headers["Location"].split("/")[-1].split("?")[0]

    import app.services as svc

    calls = {"n": 0}
    real = svc.generate_reference_number

    def fake(d):
        calls["n"] += 1
        # first attempt returns a reference that already exists -> DB unique constraint fires
        return taken if calls["n"] == 1 else real(d)

    monkeypatch.setattr(svc, "generate_reference_number", fake)
    second = _book(client, seeded_doctor, s2)
    ref2 = second.headers["Location"].split("/")[-1].split("?")[0]
    assert ref2 != taken and REF_RE.match(ref2)
    assert calls["n"] == 2
    with app.app_context():
        assert Appointment.query.count() == 2


def test_other_patient_cannot_open_or_download_confirmation(app, client, seeded_doctor):
    _register_patient(client, email="a@example.com", name="Alice A")
    slot_id = _first_slots(app, seeded_doctor, 1)[0]
    loc = _book(client, seeded_doctor, slot_id).headers["Location"]
    ref = loc.split("/")[-1].split("?")[0]
    _logout(client)
    _register_patient(client, email="b@example.com", name="Bob B", phone="+15550003333")
    assert client.get(f"/patient/appointments/{ref}").status_code == 404
    assert client.get(f"/patient/appointments/{ref}/download").status_code == 404
    assert client.get(f"/api/appointments/reference/{ref}").status_code == 404


def test_download_confirmation_is_attachment(app, client, seeded_doctor):
    _register_patient(client)
    slot_id = _first_slots(app, seeded_doctor, 1)[0]
    ref = _book(client, seeded_doctor, slot_id).headers["Location"].split("/")[-1].split("?")[0]
    resp = client.get(f"/patient/appointments/{ref}/download")
    assert resp.status_code == 200
    assert "attachment" in resp.headers["Content-Disposition"]
    assert ref.encode() in resp.data


def test_api_booking_returns_saved_reference(app, client, seeded_doctor):
    _register_patient(client)
    slot_id = _first_slots(app, seeded_doctor, 1)[0]
    token = extract_csrf_token(client.get("/").data)
    resp = client.post(
        "/api/appointments",
        json={"doctor_id": seeded_doctor, "slot_id": slot_id, "reason": "api"},
        headers={"X-CSRFToken": token},
    )
    assert resp.status_code == 201
    body = resp.get_json()
    assert REF_RE.match(body["booking_reference"])
    assert body["appointment"]["reference_number"] == body["booking_reference"]
    with app.app_context():
        assert Appointment.query.filter_by(reference_number=body["booking_reference"]).count() == 1

    # looking it up by reference returns the same record for the owner
    got = client.get(f"/api/appointments/reference/{body['booking_reference']}")
    assert got.status_code == 200 and got.get_json()["appointment"]["doctor_id"] == seeded_doctor


def _make_booking(app, client, seeded_doctor):
    _register_patient(client, email="riya@example.com", name="Riya Chavhan", phone="+91 98765 43210")
    slot_id = _first_slots(app, seeded_doctor, 1)[0]
    ref = _book(client, seeded_doctor, slot_id).headers["Location"].split("/")[-1].split("?")[0]
    _logout(client)
    return ref


def _track(client, reference, contact=""):
    token = extract_csrf_token(client.get("/track").data)
    return client.post("/track", data={"csrf_token": token, "reference": reference, "contact": contact})


def test_public_tracking_requires_matching_contact_and_hides_pii(app, client, seeded_doctor):
    ref = _make_booking(app, client, seeded_doctor)

    ok = _track(client, ref.lower(), "riya@example.com").data.decode()
    assert ref in ok and "Dr. Sarah Jenkins" in ok and "Riya C." in ok
    # sensitive details never leak
    assert "Chavhan" not in ok and "98765" not in ok and "riya@example.com" not in ok.replace('value=""', "")

    by_phone = _track(client, ref, "09876543210").data.decode()
    assert ref in by_phone

    bad = _track(client, ref, "someone@else.com").data.decode()
    assert "could not find" in bad and "Dr. Sarah Jenkins" not in bad
    missing = _track(client, "CQ-20990101-ZZZZZ", "riya@example.com").data.decode()
    assert "could not find" in missing  # same message: no enumeration oracle
    nocontact = _track(client, ref, "").data.decode()
    assert "could not find" in nocontact


def test_tracking_is_throttled_after_repeated_failures(app, client, seeded_doctor):
    ref = _make_booking(app, client, seeded_doctor)
    for _ in range(8):
        _track(client, ref, "wrong@example.com")
    blocked = _track(client, ref, "riya@example.com").data.decode()
    assert "Too many" in blocked


def test_tracking_api_json(app, client, seeded_doctor):
    ref = _make_booking(app, client, seeded_doctor)
    token = extract_csrf_token(client.get("/").data)
    ok = client.post("/api/appointments/track", json={"reference": ref, "contact": "riya@example.com"}, headers={"X-CSRFToken": token})
    assert ok.status_code == 200
    data = ok.get_json()["appointment"]
    assert data["reference_number"] == ref and "patient_email" not in data and "patient_phone" not in data
    bad = client.post("/api/appointments/track", json={"reference": ref, "contact": "x@y.com"}, headers={"X-CSRFToken": token})
    assert bad.status_code == 404


def test_signed_in_owner_can_track_without_contact(app, client, seeded_doctor):
    ref = _make_booking(app, client, seeded_doctor)
    _login(client, "riya@example.com", "Password123")
    html = _track(client, ref, "").data.decode()
    assert ref in html and "Dr. Sarah Jenkins" in html


def test_staff_see_reference_in_dashboards_and_search(app, client, seeded_doctor):
    ref = _make_booking(app, client, seeded_doctor)
    with app.app_context():
        for role, email in (("admin", "adm@example.com"), ("receptionist", "rec@example.com")):
            u = User(full_name=role.title() + " User", email=email, phone="+15550009999", role=role)
            u.set_password("Password123")
            db.session.add(u)
        db.session.commit()

    _login(client, "rec@example.com", "Password123")
    assert ref in client.get("/receptionist/dashboard").data.decode()
    assert ref in client.get(f"/receptionist/dashboard?q={ref}").data.decode()
    api = client.get(f"/api/receptionist/search?q={ref}").get_json()
    assert api["appointments"][0]["reference_number"] == ref
    _logout(client)

    _login(client, "adm@example.com", "Password123")
    admin_html = client.get("/admin/dashboard").data.decode()
    assert "Appointment Management" in admin_html and ref in admin_html
    assert ref in client.get(f"/admin/dashboard?q={ref}").data.decode()
    assert "No appointments match" in client.get("/admin/dashboard?q=NOPE-NOPE").data.decode()


def test_patients_cannot_reach_staff_pages(app, client):
    _register_patient(client)
    assert client.get("/admin/dashboard").status_code == 403
    assert client.get("/receptionist/dashboard").status_code == 403


def test_public_pages_render_with_real_data(app, client, seeded_doctor):
    for path, needle in (
        ("/", "Your Health, Our Priority"),
        ("/about", "About CareQueue"),
        ("/services", "Cardiology"),
        ("/track", "Track your appointment"),
        ("/privacy", "Privacy Policy"),
        ("/terms", "Terms"),
        ("/contact", "Contact"),
        ("/book", "Book an Appointment"),
        ("/login", "Account Access"),
    ):
        r = client.get(path)
        assert r.status_code == 200, path
        assert needle in r.data.decode(), path

    home = client.get("/").data.decode()
    # doctor cards and stats are driven by the database, not hardcoded
    assert "Dr. Sarah Jenkins" in home and 'data-count="1"' in home
    assert "Not currently listed" in home  # Dermatology has no doctor in this DB
    assert "Demonstration content" in home
    stats = client.get("/api/public/stats").get_json()
    assert stats["doctors"] == 1 and stats["specializations"] == 1 and stats["open_slots_week"] >= 1


def test_demo_testimonials_can_be_disabled(tmp_path):
    from app import create_app

    app = create_app("testing", {"SHOW_DEMO_TESTIMONIALS": False, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path/'t.db'}"})
    with app.app_context():
        db.create_all()
        html = app.test_client().get("/").data.decode()
        assert "Demonstration content" not in html
