from datetime import date, datetime, time, timedelta
from app.extensions import db
from app.models import Appointment, AppointmentSlot, Doctor, User
from tests.conftest import extract_csrf_token


def _register(client, email, name="User One", phone="+15550001111", password="Password123"):
    page = client.get("/register")
    tok = extract_csrf_token(page.data)
    return client.post(
        "/register",
        data={
            "csrf_token": tok,
            "full_name": name,
            "email": email,
            "phone": phone,
            "password": password,
            "confirm_password": password,
        },
        follow_redirects=True,
    )


def _logout(client):
    page = client.get("/")
    tok = extract_csrf_token(page.data)
    return client.post("/logout", data={"csrf_token": tok}, follow_redirects=True)


def test_patient_isolation_cancellation_and_profile_update(app, client, seeded_doctor):
    tomorrow = date.today() + timedelta(days=1)
    with app.app_context():
        slot = AppointmentSlot.query.filter_by(doctor_id=seeded_doctor, slot_date=tomorrow).first()
        slot_id = slot.id

    # Patient A registers & books
    _register(client, "alpha@example.com", name="Alpha User", phone="+15551110001")
    dash = client.get("/patient/dashboard")
    tok = extract_csrf_token(dash.data)
    client.post(
        "/patient/book",
        data={"csrf_token": tok, "doctor_id": seeded_doctor, "slot_id": slot_id, "reason": "Follow-up"},
        follow_redirects=True,
    )

    with app.app_context():
        appt_id = Appointment.query.filter_by(slot_id=slot_id).first().id

    # Patient A updates permitted profile fields
    prof_resp = client.post(
        "/patient/profile",
        data={"csrf_token": tok, "full_name": "Alpha Updated", "phone": "+15551119999"},
        follow_redirects=True,
    )
    assert b"Alpha Updated" in prof_resp.data

    # Patient B cannot view or cancel Patient A's appointment
    _logout(client)
    _register(client, "beta@example.com", name="Beta User", phone="+15552220002")
    dash_b = client.get("/patient/dashboard")
    tok_b = extract_csrf_token(dash_b.data)
    assert b"Alpha Updated" not in dash_b.data
    assert client.post(f"/patient/appointments/{appt_id}/cancel", data={"csrf_token": tok_b}).status_code == 403
    assert client.get(f"/api/appointments/{appt_id}").status_code == 403

    # Patient A cancels own future appointment (>2h away) -> slot becomes available again
    _logout(client)
    login_page = client.get("/login")
    l_tok = extract_csrf_token(login_page.data)
    client.post(
        "/login",
        data={"csrf_token": l_tok, "email": "alpha@example.com", "password": "Password123"},
        follow_redirects=True,
    )
    dash_a = client.get("/patient/dashboard")
    tok_a = extract_csrf_token(dash_a.data)
    cancel_resp = client.post(
        f"/patient/appointments/{appt_id}/cancel",
        data={"csrf_token": tok_a},
        follow_redirects=True,
    )
    assert b"cancelled" in cancel_resp.data

    with app.app_context():
        reopened_slot = db.session.get(AppointmentSlot, slot_id)
        assert reopened_slot.is_available is True
        appt = db.session.get(Appointment, appt_id)
        assert appt.status == "Cancelled"
        assert appt.active_slot_id is None


def test_receptionist_search_noshow_and_admin_doctor_edit(app, client, seeded_doctor):
    tomorrow = date.today() + timedelta(days=1)
    with app.app_context():
        admin = User(
            full_name="Chief Admin",
            email="chief@carequeue.local",
            phone="+15559001000",
            role="admin",
            is_active_account=True,
        )
        admin.set_password("ChiefAdmin123")
        recep = User(
            full_name="Front Desk",
            email="desk@carequeue.local",
            phone="+15559002000",
            role="receptionist",
            is_active_account=True,
        )
        recep.set_password("DeskPass123")
        db.session.add_all([admin, recep])
        db.session.commit()
        slot_id = AppointmentSlot.query.filter_by(doctor_id=seeded_doctor, slot_date=tomorrow).first().id

    # Patient books
    _register(client, "noshow@example.com", name="Mark Missing", phone="+15553339876")
    dash = client.get("/patient/dashboard")
    tok = extract_csrf_token(dash.data)
    client.post(
        "/patient/book",
        data={"csrf_token": tok, "doctor_id": seeded_doctor, "slot_id": slot_id},
        follow_redirects=True,
    )
    with app.app_context():
        appt = Appointment.query.first()
        ref = appt.reference_number
        appt_id = appt.id
    _logout(client)

    # Receptionist searches by reference & marks No Show
    lp = client.get("/login")
    client.post(
        "/login",
        data={"csrf_token": extract_csrf_token(lp.data), "email": "desk@carequeue.local", "password": "DeskPass123"},
        follow_redirects=True,
    )
    search_resp = client.get(f"/receptionist/dashboard?q={ref}")
    assert b"Mark Missing" in search_resp.data

    r_tok = extract_csrf_token(search_resp.data)
    ns_resp = client.post(
        f"/receptionist/appointments/{appt_id}/status",
        data={"csrf_token": r_tok, "status": "No Show"},
        follow_redirects=True,
    )
    assert b"No Show" in ns_resp.data
    _logout(client)

    # Admin edits and toggles doctor
    lp2 = client.get("/login")
    client.post(
        "/login",
        data={"csrf_token": extract_csrf_token(lp2.data), "email": "chief@carequeue.local", "password": "ChiefAdmin123"},
        follow_redirects=True,
    )
    a_dash = client.get("/admin/dashboard")
    a_tok = extract_csrf_token(a_dash.data)
    edit_resp = client.post(
        f"/admin/doctors/{seeded_doctor}/edit",
        data={
            "csrf_token": a_tok,
            "full_name": "Dr. Sarah Jenkins MD",
            "specialization": "Cardiology",
            "room_number": "Suite 209",
            "consultation_fee": "140",
        },
        follow_redirects=True,
    )
    assert b"Dr. Sarah Jenkins MD" in edit_resp.data

    toggle_resp = client.post(
        f"/admin/doctors/{seeded_doctor}/toggle",
        data={"csrf_token": a_tok},
        follow_redirects=True,
    )
    assert b"deactivated" in toggle_resp.data
    with app.app_context():
        assert db.session.get(Doctor, seeded_doctor).is_active is False
