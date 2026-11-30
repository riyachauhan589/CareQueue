from datetime import date, datetime
from flask import Blueprint, jsonify, request
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import or_
from app.extensions import db
from app.models import APPOINTMENT_STATUSES, Appointment, Doctor, DoctorSchedule, User
from app.security import (
    admin_required,
    is_valid_email,
    is_valid_phone,
    patient_required,
    staff_required,
    validate_password_strength,
)
from app.services import (
    BookingError,
    book_appointment,
    generate_slots_for_doctor,
    get_appointment_by_reference,
    get_available_slots,
    get_clinic_reports,
    get_public_stats,
    lookup_throttle,
    public_tracking_view,
    transition_appointment_status,
    verify_patient_contact,
)

api_bp = Blueprint("api", __name__, url_prefix="/api")


def _json_body() -> dict:
    return request.get_json(silent=True) or {}


# --- Authentication APIs ---


@api_bp.route("/auth/register", methods=["POST"])
def api_register():
    data = _json_body()
    full_name = (data.get("full_name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    phone = (data.get("phone") or "").strip()
    password = data.get("password") or ""
    confirm_password = data.get("confirm_password") or password

    if len(full_name) < 2:
        return jsonify({"error": "Full name is required."}), 400
    if not is_valid_email(email):
        return jsonify({"error": "Valid email is required."}), 400
    if not is_valid_phone(phone):
        return jsonify({"error": "Valid phone number is required."}), 400
    ok_pw, msg_pw = validate_password_strength(password)
    if not ok_pw:
        return jsonify({"error": msg_pw}), 400
    if password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email already registered."}), 409

    user = User(full_name=full_name, email=email, phone=phone, role="patient", is_active_account=True)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    login_user(user)
    return jsonify({"user": user.to_dict()}), 201


@api_bp.route("/auth/login", methods=["POST"])
def api_login():
    data = _json_body()
    email = (data.get("email") or "").strip().lower()
    password = data.get("password") or ""

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Invalid credentials."}), 401
    if not user.is_active_account:
        return jsonify({"error": "Account is deactivated."}), 403

    login_user(user)
    return jsonify({"user": user.to_dict()}), 200


@api_bp.route("/auth/logout", methods=["POST"])
@login_required
def api_logout():
    logout_user()
    return jsonify({"message": "Signed out."}), 200


@api_bp.route("/auth/me", methods=["GET"])
def api_me():
    if not current_user.is_authenticated:
        return jsonify({"authenticated": False, "user": None}), 200
    return jsonify({"authenticated": True, "user": current_user.to_dict()}), 200


# --- Doctor APIs ---


@api_bp.route("/doctors", methods=["GET"])
def api_list_doctors():
    doctors = Doctor.query.filter_by(is_active=True).order_by(Doctor.full_name.asc()).all()
    return jsonify({"doctors": [d.to_dict() for d in doctors]}), 200


@api_bp.route("/doctors/<int:doctor_id>", methods=["GET"])
def api_doctor_detail(doctor_id: int):
    doc = db.session.get(Doctor, doctor_id)
    if not doc or not doc.is_active:
        return jsonify({"error": "Doctor not found."}), 404
    return jsonify({"doctor": doc.to_dict()}), 200


@api_bp.route("/doctors/<int:doctor_id>/availability", methods=["GET"])
def api_doctor_availability(doctor_id: int):
    date_str = request.args.get("date") or date.today().isoformat()
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD."}), 400

    doc = db.session.get(Doctor, doctor_id)
    if not doc or not doc.is_active:
        return jsonify({"error": "Doctor not found."}), 404

    slots = get_available_slots(doctor_id, target_date)
    return jsonify({
        "doctor_id": doctor_id,
        "date": target_date.isoformat(),
        "slots": [s.to_dict() for s in slots],
    }), 200


# --- Appointment APIs ---


@api_bp.route("/appointments/slots", methods=["GET"])
def api_check_slots():
    doctor_id = request.args.get("doctor_id", type=int)
    date_str = request.args.get("date") or date.today().isoformat()
    if not doctor_id:
        return jsonify({"error": "doctor_id is required."}), 400
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "Invalid date format. Use YYYY-MM-DD."}), 400

    slots = get_available_slots(doctor_id, target_date)
    return jsonify({"slots": [s.to_dict() for s in slots]}), 200


@api_bp.route("/appointments", methods=["GET"])
@login_required
def api_list_appointments():
    if current_user.role == "patient":
        appts = (
            Appointment.query.filter_by(patient_id=current_user.id)
            .order_by(Appointment.appointment_date.desc(), Appointment.start_time.desc())
            .all()
        )
    else:
        appts = (
            Appointment.query.order_by(Appointment.appointment_date.desc(), Appointment.start_time.desc())
            .limit(200)
            .all()
        )
    return jsonify({"appointments": [a.to_dict(include_history=True) for a in appts]}), 200


@api_bp.route("/appointments", methods=["POST"])
@patient_required
def api_create_appointment():
    data = _json_body()
    doctor_id = data.get("doctor_id")
    slot_id = data.get("slot_id")
    reason = data.get("reason", "")

    try:
        doctor_id = int(doctor_id)
        slot_id = int(slot_id)
    except (TypeError, ValueError):
        return jsonify({"error": "Valid doctor_id and slot_id are required."}), 400

    try:
        appt = book_appointment(current_user, doctor_id=doctor_id, slot_id=slot_id, reason=reason)
        payload = appt.to_dict(include_history=True)
        return jsonify({"appointment": payload, "booking_reference": appt.reference_number}), 201
    except BookingError as exc:
        return jsonify({"error": exc.message}), exc.status_code


@api_bp.route("/appointments/reference/<reference>", methods=["GET"])
@login_required
def api_get_appointment_by_reference(reference: str):
    appt = get_appointment_by_reference(reference)
    # Same 404 for "missing" and "someone else's" so references cannot be probed.
    if not appt or (current_user.role == "patient" and appt.patient_id != current_user.id):
        return jsonify({"error": "Appointment not found."}), 404
    return jsonify({"appointment": appt.to_dict(include_history=True)}), 200


@api_bp.route("/appointments/track", methods=["POST"])
def api_track_appointment():
    """Public lookup: reference + the booking's email or phone. Returns a minimal, non-sensitive view."""
    data = _json_body()
    key = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
    if lookup_throttle.blocked(key):
        return jsonify({"error": "Too many unsuccessful attempts. Please try again later."}), 429
    appt = get_appointment_by_reference(data.get("reference"))
    if not appt or not verify_patient_contact(appt, data.get("contact")):
        lookup_throttle.record_failure(key)
        return jsonify({"error": "No booking matches those details."}), 404
    return jsonify({"appointment": public_tracking_view(appt)}), 200


@api_bp.route("/public/stats", methods=["GET"])
def api_public_stats():
    return jsonify(get_public_stats()), 200


@api_bp.route("/appointments/<int:appointment_id>", methods=["GET"])
@login_required
def api_get_appointment(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        return jsonify({"error": "Appointment not found."}), 404
    if current_user.role == "patient" and appt.patient_id != current_user.id:
        return jsonify({"error": "Forbidden."}), 403
    return jsonify({"appointment": appt.to_dict(include_history=True)}), 200


@api_bp.route("/appointments/<int:appointment_id>/cancel", methods=["POST"])
@login_required
def api_cancel_appointment(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        return jsonify({"error": "Appointment not found."}), 404
    data = _json_body()
    note = data.get("note", "Cancelled via API.")
    try:
        updated = transition_appointment_status(appt, "Cancelled", current_user, note=note)
        return jsonify({"appointment": updated.to_dict(include_history=True)}), 200
    except BookingError as exc:
        return jsonify({"error": exc.message}), exc.status_code


@api_bp.route("/appointments/<int:appointment_id>/status", methods=["PATCH", "POST"])
@staff_required
def api_update_status(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        return jsonify({"error": "Appointment not found."}), 404
    data = _json_body()
    new_status = (data.get("status") or "").strip()
    note = (data.get("note") or "").strip()
    if new_status not in APPOINTMENT_STATUSES:
        return jsonify({"error": "Invalid appointment status."}), 400
    try:
        updated = transition_appointment_status(appt, new_status, current_user, note=note)
        return jsonify({"appointment": updated.to_dict(include_history=True)}), 200
    except BookingError as exc:
        return jsonify({"error": exc.message}), exc.status_code


# --- Receptionist APIs ---


@api_bp.route("/receptionist/daily", methods=["GET"])
@staff_required
def api_receptionist_daily():
    date_str = request.args.get("date") or date.today().isoformat()
    try:
        target_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        return jsonify({"error": "Invalid date format."}), 400

    appts = (
        Appointment.query.filter_by(appointment_date=target_date)
        .order_by(Appointment.start_time.asc())
        .all()
    )
    return jsonify({"date": target_date.isoformat(), "appointments": [a.to_dict() for a in appts]}), 200


@api_bp.route("/receptionist/search", methods=["GET"])
@staff_required
def api_receptionist_search():
    q = (request.args.get("q") or "").strip()
    if not q:
        return jsonify({"appointments": []}), 200
    pat = f"%{q}%"
    appts = (
        Appointment.query.join(User, Appointment.patient_id == User.id)
        .filter(
            or_(
                Appointment.reference_number.ilike(pat),
                User.full_name.ilike(pat),
                User.phone.ilike(pat),
            )
        )
        .order_by(Appointment.appointment_date.desc(), Appointment.start_time.asc())
        .limit(50)
        .all()
    )
    return jsonify({"appointments": [a.to_dict() for a in appts]}), 200


@api_bp.route("/receptionist/check-in/<int:appointment_id>", methods=["POST"])
@staff_required
def api_receptionist_checkin(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        return jsonify({"error": "Appointment not found."}), 404
    try:
        updated = transition_appointment_status(appt, "Checked In", current_user, note="Checked in at reception.")
        return jsonify({"appointment": updated.to_dict(include_history=True)}), 200
    except BookingError as exc:
        return jsonify({"error": exc.message}), exc.status_code


@api_bp.route("/receptionist/queue", methods=["GET"])
@staff_required
def api_receptionist_queue():
    today = date.today()
    queue = (
        Appointment.query.filter(
            Appointment.appointment_date == today,
            Appointment.status.in_(["Checked In", "Waiting", "In Consultation"]),
        )
        .order_by(Appointment.queue_number.asc().nullslast(), Appointment.start_time.asc())
        .all()
    )
    return jsonify({"queue": [a.to_dict() for a in queue]}), 200


# --- Admin APIs ---


@api_bp.route("/admin/stats", methods=["GET"])
@admin_required
def api_admin_stats():
    return jsonify({"reports": get_clinic_reports()}), 200


@api_bp.route("/admin/doctors", methods=["GET", "POST"])
@admin_required
def api_admin_doctors():
    if request.method == "GET":
        docs = Doctor.query.order_by(Doctor.full_name.asc()).all()
        return jsonify({"doctors": [d.to_dict() for d in docs]}), 200

    data = _json_body()
    full_name = (data.get("full_name") or "").strip()
    specialization = (data.get("specialization") or "").strip()
    if len(full_name) < 2 or len(specialization) < 2:
        return jsonify({"error": "full_name and specialization are required."}), 400

    doc = Doctor(
        full_name=full_name[:120],
        specialization=specialization[:120],
        qualification=(data.get("qualification") or "").strip()[:160] or None,
        room_number=(data.get("room_number") or "").strip()[:30] or None,
        bio=(data.get("bio") or "").strip()[:1000] or None,
        consultation_fee=float(data.get("consultation_fee") or 85.0),
        is_active=True,
    )
    db.session.add(doc)
    db.session.commit()
    return jsonify({"doctor": doc.to_dict()}), 201


@api_bp.route("/admin/schedules", methods=["POST"])
@admin_required
def api_admin_add_schedule():
    data = _json_body()
    try:
        doctor_id = int(data.get("doctor_id"))
        day_of_week = int(data.get("day_of_week"))
        start_t = datetime.strptime(data.get("start_time", ""), "%H:%M").time()
        end_t = datetime.strptime(data.get("end_time", ""), "%H:%M").time()
        duration = int(data.get("slot_duration_minutes", 20))
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid schedule parameters."}), 400

    doc = db.session.get(Doctor, doctor_id)
    if not doc:
        return jsonify({"error": "Doctor not found."}), 404
    if not (0 <= day_of_week <= 6) or end_t <= start_t:
        return jsonify({"error": "Invalid schedule day or time window."}), 400

    sched = DoctorSchedule(
        doctor_id=doc.id,
        day_of_week=day_of_week,
        start_time=start_t,
        end_time=end_t,
        slot_duration_minutes=max(10, min(120, duration)),
        is_active=True,
    )
    db.session.add(sched)
    db.session.commit()
    slots_created = generate_slots_for_doctor(doc, date.today(), days_ahead=14)
    return jsonify({"schedule": sched.to_dict(), "slots_created": slots_created}), 201


@api_bp.route("/admin/staff", methods=["POST"])
@admin_required
def api_admin_create_staff():
    data = _json_body()
    full_name = (data.get("full_name") or "").strip()
    email = (data.get("email") or "").strip().lower()
    phone = (data.get("phone") or "").strip()
    role = (data.get("role") or "receptionist").strip()
    password = data.get("password") or ""

    if role not in ("receptionist", "admin"):
        return jsonify({"error": "Role must be receptionist or admin."}), 400
    if len(full_name) < 2 or not is_valid_email(email) or not is_valid_phone(phone):
        return jsonify({"error": "Valid full_name, email, and phone are required."}), 400
    ok_pw, msg_pw = validate_password_strength(password)
    if not ok_pw:
        return jsonify({"error": msg_pw}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Email already exists."}), 409

    staff = User(full_name=full_name, email=email, phone=phone, role=role, is_active_account=True)
    staff.set_password(password)
    db.session.add(staff)
    db.session.commit()
    return jsonify({"user": staff.to_dict()}), 201
