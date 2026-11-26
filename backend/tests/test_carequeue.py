from datetime import date, time, timedelta
from app import create_app
from app.extensions import db
from app.models import Appointment, AppointmentSlot, AppointmentStatusHistory, Doctor, User
from tests.conftest import extract_csrf_token


def _register_patient(client, email="alice@example.com", name="Alice Johnson", phone="+15550102030", password="Password123"):
    page = client.get("/register")
    token = extract_csrf_token(page.data)
    return client.post(
        "/register",
        data={
            "csrf_token": token,
            "full_name": name,
            "email": email,
            "phone": phone,
            "password": password,
            "confirm_password": password,
        },
        follow_redirects=True,
    )


def _login(client, email, password):
    page = client.get("/login")
    token = extract_csrf_token(page.data)
    return client.post(
        "/login",
        data={"csrf_token": token, "email": email, "password": password},
        follow_redirects=True,
    )


def _logout(client):
    page = client.get("/")
    token = extract_csrf_token(page.data)
    return client.post("/logout", data={"csrf_token": token}, follow_redirects=True)


def test_patient_registration_login_logout_and_invalid_login(app, client):
    # 1. Public registration creates patient account
    resp = _register_patient(client)
    assert resp.status_code == 200
    assert b"Patient Portal" in resp.data

    with app.app_context():
        user = User.query.filter_by(email="alice@example.com").first()
        assert user is not None
        assert user.role == "patient"
        assert user.password_hash != "Password123"

    # 2. Logout works
    out_resp = _logout(client)
    assert out_resp.status_code == 200
    assert b"signed out" in out_resp.data

    # 3. Invalid login is rejected
    bad_login = _login(client, "alice@example.com", "WrongPass99")
    assert bad_login.status_code == 401
    assert b"Invalid email address or password" in bad_login.data

    # 4. Valid login works
    good_login = _login(client, "alice@example.com", "Password123")
    assert good_login.status_code == 200
    assert b"Patient Portal" in good_login.data


def test_doctor_list_and_booking_prevents_duplicates_and_past_slots(app, client, seeded_doctor):
    # Doctor list loads from DB on home and API
    home_resp = client.get("/")
    assert home_resp.status_code == 200
    assert b"Dr. Sarah Jenkins" in home_resp.data

    api_docs = client.get("/api/doctors")
    assert api_docs.status_code == 200
    assert api_docs.get_json()["doctors"][0]["full_name"] == "Dr. Sarah Jenkins"

    tomorrow = date.today() + timedelta(days=1)
    with app.app_context():
        slot = AppointmentSlot.query.filter_by(doctor_id=seeded_doctor, slot_date=tomorrow).first()
        assert slot is not None
        slot_id = slot.id

        # Create a past slot to ensure past booking is rejected
        yesterday = date.today() - timedelta(days=1)
        past_slot = AppointmentSlot(
            doctor_id=seeded_doctor,
            slot_date=yesterday,
            start_time=time(9, 0),
            end_time=time(9, 30),
            is_available=True,
            is_blocked=False,
        )
        db.session.add(past_slot)
        db.session.commit()
        past_slot_id = past_slot.id

    # Patient 1 registers and books slot
    _register_patient(client, email="p1@example.com", name="Patient One", phone="+15551112222")
    dash = client.get("/patient/dashboard")
    csrf_tok = extract_csrf_token(dash.data)

    book_resp = client.post(
        "/patient/book",
        data={
            "csrf_token": csrf_tok,
            "doctor_id": seeded_doctor,
            "slot_id": slot_id,
            "reason": "Annual cardiac checkup",
        },
        follow_redirects=True,
    )
    assert book_resp.status_code == 200
    assert b"CQ-" in book_resp.data

    with app.app_context():
        appt = Appointment.query.filter_by(slot_id=slot_id).first()
        assert appt is not None
        assert appt.reference_number.startswith("CQ-")
        assert appt.status == "Booked"
        assert len(appt.history) == 1
        assert appt.history[0].new_status == "Booked"

    # Past slot booking must be rejected
    past_resp = client.post(
        "/patient/book",
        data={
            "csrf_token": csrf_tok,
            "doctor_id": seeded_doctor,
            "slot_id": past_slot_id,
            "reason": "Past test",
        },
        follow_redirects=True,
    )
    assert b"Cannot book an appointment slot in the past" in past_resp.data

    # Patient 2 attempts duplicate booking of the same slot -> rejected
    _logout(client)
    _register_patient(client, email="p2@example.com", name="Patient Two", phone="+15553334444")
    dash2 = client.get("/patient/dashboard")
    csrf2 = extract_csrf_token(dash2.data)
    dup_resp = client.post(
        "/patient/book",
        data={
            "csrf_token": csrf2,
            "doctor_id": seeded_doctor,
            "slot_id": slot_id,
            "reason": "Duplicate attempt",
        },
        follow_redirects=True,
    )
    assert b"already booked" in dup_resp.data


def test_rbac_receptionist_workflow_admin_crud_and_persistence(tmp_path):
    db_file = tmp_path / "persist_test.db"
    db_uri = f"sqlite:///{db_file}"
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": db_uri})

    with app.app_context():
        db.create_all()

    client = app.test_client()

    # 1. Secure one-time Initial Admin Setup
    setup_page = client.get("/setup-admin")
    assert setup_page.status_code == 200
    tok = extract_csrf_token(setup_page.data)
    setup_resp = client.post(
        "/setup-admin",
        data={
            "csrf_token": tok,
            "full_name": "Clinic Admin",
            "email": "admin@carequeue.local",
            "phone": "+15559990000",
            "password": "AdminPass123",
            "confirm_password": "AdminPass123",
        },
        follow_redirects=True,
    )
    assert setup_resp.status_code == 200
    assert b"Clinic Administration Console" in setup_resp.data

    # Setup endpoint must lock after initial admin exists
    locked = client.get("/setup-admin", follow_redirects=False)
    assert locked.status_code == 302

    # 2. Admin adds doctor, schedule, and creates a receptionist
    admin_dash = client.get("/admin/dashboard")
    admin_tok = extract_csrf_token(admin_dash.data)

    doc_resp = client.post(
        "/admin/doctors/add",
        data={
            "csrf_token": admin_tok,
            "full_name": "Dr. David Chen",
            "specialization": "Internal Medicine",
            "room_number": "Suite 104",
            "consultation_fee": "85",
        },
        follow_redirects=True,
    )
    assert b"Dr. David Chen" in doc_resp.data

    with app.app_context():
        doc = Doctor.query.filter_by(full_name="Dr. David Chen").first()
        assert doc is not None
        doc_id = doc.id

    today = date.today()
    sched_resp = client.post(
        "/admin/schedules/add",
        data={
            "csrf_token": admin_tok,
            "doctor_id": doc_id,
            "day_of_week": (today + timedelta(days=1)).weekday(),
            "start_time": "09:00",
            "end_time": "11:00",
            "slot_duration_minutes": "30",
        },
        follow_redirects=True,
    )
    assert b"Schedule saved" in sched_resp.data

    staff_resp = client.post(
        "/admin/staff/create",
        data={
            "csrf_token": admin_tok,
            "full_name": "Rita Desk",
            "role": "receptionist",
            "email": "rita@carequeue.local",
            "phone": "+15557778888",
            "password": "Reception123",
        },
        follow_redirects=True,
    )
    assert b"Receptionist account created" in staff_resp.data
    _logout(client)

    # 3. Patient registers and books appointment
    _register_patient(client, email="pat@example.com", name="Sam Patient", phone="+15554445555")
    # Unauthorized role access: patient cannot open receptionist or admin dashboards
    assert client.get("/receptionist/dashboard").status_code == 403
    assert client.get("/admin/dashboard").status_code == 403

    with app.app_context():
        slot = AppointmentSlot.query.filter_by(doctor_id=doc_id, is_available=True).first()
        assert slot is not None
        slot_id = slot.id

    p_dash = client.get("/patient/dashboard")
    p_tok = extract_csrf_token(p_dash.data)
    client.post(
        "/patient/book",
        data={"csrf_token": p_tok, "doctor_id": doc_id, "slot_id": slot_id, "reason": "Checkup"},
        follow_redirects=True,
    )
    _logout(client)

    # 4. Receptionist logs in, is blocked from Admin, checks in patient and transitions workflow
    _login(client, "rita@carequeue.local", "Reception123")
    assert client.get("/admin/dashboard").status_code == 403

    r_dash = client.get("/receptionist/dashboard")
    assert r_dash.status_code == 200
    assert b"Sam Patient" in r_dash.data
    r_tok = extract_csrf_token(r_dash.data)

    with app.app_context():
        appt_id = Appointment.query.first().id

    for next_status in ("Checked In", "Waiting", "In Consultation", "Completed"):
        st_resp = client.post(
            f"/receptionist/appointments/{appt_id}/status",
            data={"csrf_token": r_tok, "status": next_status},
            follow_redirects=True,
        )
        assert st_resp.status_code == 200
        assert next_status.encode() in st_resp.data

    with app.app_context():
        histories = AppointmentStatusHistory.query.filter_by(appointment_id=appt_id).order_by(
            AppointmentStatusHistory.id.asc()
        ).all()
        assert [h.new_status for h in histories] == [
            "Booked",
            "Checked In",
            "Waiting",
            "In Consultation",
            "Completed",
        ]

    # 5. Data persists after restarting a fresh Flask app instance against the same SQLite DB
    restarted_app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": db_uri})
    with restarted_app.app_context():
        persisted_appt = Appointment.query.first()
        assert persisted_appt is not None
        assert persisted_appt.status == "Completed"
        assert persisted_appt.queue_number == 1
        assert len(persisted_appt.history) == 5
