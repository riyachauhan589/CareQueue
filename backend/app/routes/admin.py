from datetime import date, datetime
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_
from app.extensions import db
from app.models import (
    APPOINTMENT_STATUSES,
    Appointment,
    AppointmentSlot,
    AppointmentStatusHistory,
    Doctor,
    DoctorSchedule,
    User,
    VALID_ROLES,
)
from app.security import admin_required, is_valid_email, is_valid_phone, validate_password_strength
from app.services import BookingError, generate_slots_for_doctor, get_clinic_reports, transition_appointment_status

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@admin_required
def dashboard():
    reports = get_clinic_reports()
    doctors = Doctor.query.order_by(Doctor.is_active.desc(), Doctor.full_name.asc()).all()
    staff_users = (
        User.query.filter(User.role.in_(["receptionist", "admin"]))
        .order_by(User.role.asc(), User.full_name.asc())
        .all()
    )
    patients = User.query.filter_by(role="patient").order_by(User.created_at.desc()).all()
    appt_q = (request.args.get("q") or "").strip()
    appt_query = Appointment.query.join(User, Appointment.patient_id == User.id)
    if appt_q:
        like_pat = f"%{appt_q}%"
        appt_query = appt_query.filter(
            or_(
                Appointment.reference_number.ilike(like_pat),
                User.full_name.ilike(like_pat),
                User.phone.ilike(like_pat),
            )
        )
    appointments = (
        appt_query.order_by(Appointment.appointment_date.desc(), Appointment.start_time.desc())
        .limit(100)
        .all()
    )
    history_logs = (
        AppointmentStatusHistory.query.order_by(AppointmentStatusHistory.created_at.desc())
        .limit(60)
        .all()
    )
    upcoming_slots = (
        AppointmentSlot.query.filter(AppointmentSlot.slot_date >= date.today())
        .order_by(AppointmentSlot.slot_date.asc(), AppointmentSlot.start_time.asc())
        .limit(80)
        .all()
    )

    return render_template(
        "admin/dashboard.html",
        reports=reports,
        doctors=doctors,
        staff_users=staff_users,
        patients=patients,
        appointments=appointments,
        appt_q=appt_q,
        history_logs=history_logs,
        upcoming_slots=upcoming_slots,
        statuses=APPOINTMENT_STATUSES,
        valid_roles=VALID_ROLES,
        day_names=DoctorSchedule.DAY_NAMES,
    )


@admin_bp.route("/doctors/add", methods=["POST"])
@admin_required
def add_doctor():
    full_name = (request.form.get("full_name") or "").strip()
    specialization = (request.form.get("specialization") or "").strip()
    qualification = (request.form.get("qualification") or "").strip()
    room_number = (request.form.get("room_number") or "").strip()
    bio = (request.form.get("bio") or "").strip()
    fee_raw = request.form.get("consultation_fee", "85")

    if len(full_name) < 2 or len(specialization) < 2:
        flash("Doctor name and specialization are required.", "danger")
        return redirect(url_for("admin.dashboard"))

    try:
        fee = max(0.0, float(fee_raw))
    except ValueError:
        fee = 85.0

    doc = Doctor(
        full_name=full_name[:120],
        specialization=specialization[:120],
        qualification=qualification[:160] or None,
        room_number=room_number[:30] or None,
        bio=bio[:1000] or None,
        consultation_fee=fee,
        is_active=True,
    )
    db.session.add(doc)
    db.session.commit()
    flash(f"{doc.full_name} ({doc.specialization}) added.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/doctors/<int:doctor_id>/edit", methods=["POST"])
@admin_required
def edit_doctor(doctor_id: int):
    doc = db.session.get(Doctor, doctor_id)
    if not doc:
        abort(404)

    full_name = (request.form.get("full_name") or "").strip()
    specialization = (request.form.get("specialization") or "").strip()
    qualification = (request.form.get("qualification") or "").strip()
    room_number = (request.form.get("room_number") or "").strip()
    bio = (request.form.get("bio") or "").strip()
    fee_raw = request.form.get("consultation_fee", str(doc.consultation_fee))

    if len(full_name) < 2 or len(specialization) < 2:
        flash("Doctor name and specialization cannot be empty.", "danger")
        return redirect(url_for("admin.dashboard"))

    try:
        fee = max(0.0, float(fee_raw))
    except ValueError:
        fee = float(doc.consultation_fee or 0)

    doc.full_name = full_name[:120]
    doc.specialization = specialization[:120]
    doc.qualification = qualification[:160] or None
    doc.room_number = room_number[:30] or None
    doc.bio = bio[:1000] or None
    doc.consultation_fee = fee
    db.session.commit()
    flash(f"Updated profile for {doc.full_name}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/doctors/<int:doctor_id>/toggle", methods=["POST"])
@admin_required
def toggle_doctor(doctor_id: int):
    doc = db.session.get(Doctor, doctor_id)
    if not doc:
        abort(404)
    doc.is_active = not doc.is_active
    db.session.commit()
    state = "activated" if doc.is_active else "deactivated"
    flash(f"{doc.full_name} has been {state}.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/schedules/add", methods=["POST"])
@admin_required
def add_schedule():
    doctor_id = request.form.get("doctor_id", type=int)
    day_of_week = request.form.get("day_of_week", type=int)
    start_str = (request.form.get("start_time") or "").strip()
    end_str = (request.form.get("end_time") or "").strip()
    duration = request.form.get("slot_duration_minutes", type=int) or 20

    doc = db.session.get(Doctor, doctor_id) if doctor_id else None
    if not doc:
        flash("Selected doctor was not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    if day_of_week is None or not (0 <= day_of_week <= 6):
        flash("Invalid day of week.", "danger")
        return redirect(url_for("admin.dashboard"))

    try:
        start_t = datetime.strptime(start_str, "%H:%M").time()
        end_t = datetime.strptime(end_str, "%H:%M").time()
    except ValueError:
        flash("Please provide valid start and end times (HH:MM).", "danger")
        return redirect(url_for("admin.dashboard"))

    if end_t <= start_t:
        flash("End time must be after start time.", "danger")
        return redirect(url_for("admin.dashboard"))

    existing = DoctorSchedule.query.filter_by(
        doctor_id=doc.id, day_of_week=day_of_week, start_time=start_t, end_time=end_t
    ).first()
    if existing:
        existing.is_active = True
        existing.slot_duration_minutes = max(10, min(120, duration))
    else:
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

    created_slots = generate_slots_for_doctor(doc, date.today(), days_ahead=14)
    flash(f"Schedule saved for {doc.full_name} ({created_slots} slots generated).", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/schedules/<int:schedule_id>/delete", methods=["POST"])
@admin_required
def delete_schedule(schedule_id: int):
    sched = db.session.get(DoctorSchedule, schedule_id)
    if not sched:
        abort(404)
    db.session.delete(sched)
    db.session.commit()
    flash("Schedule window removed.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/slots/generate", methods=["POST"])
@admin_required
def generate_slots():
    doctor_id = request.form.get("doctor_id", type=int)
    days_ahead = request.form.get("days_ahead", type=int) or 14
    doc = db.session.get(Doctor, doctor_id) if doctor_id else None
    if not doc:
        flash("Doctor not found.", "danger")
        return redirect(url_for("admin.dashboard"))

    created = generate_slots_for_doctor(doc, date.today(), days_ahead=max(1, min(60, days_ahead)))
    flash(f"Generated {created} new appointment slots for {doc.full_name}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/slots/<int:slot_id>/toggle-block", methods=["POST"])
@admin_required
def toggle_slot_block(slot_id: int):
    slot = db.session.get(AppointmentSlot, slot_id)
    if not slot:
        abort(404)
    if not slot.is_available and not slot.is_blocked:
        flash("Cannot block an already booked slot.", "danger")
        return redirect(url_for("admin.dashboard"))

    slot.is_blocked = not slot.is_blocked
    slot.is_available = not slot.is_blocked
    db.session.commit()
    flash("Appointment slot availability updated.", "info")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/staff/create", methods=["POST"])
@admin_required
def create_staff():
    full_name = (request.form.get("full_name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    phone = (request.form.get("phone") or "").strip()
    role = (request.form.get("role") or "receptionist").strip()
    password = request.form.get("password") or ""

    if role not in ("receptionist", "admin"):
        flash("Staff role must be Receptionist or Admin.", "danger")
        return redirect(url_for("admin.dashboard"))
    if len(full_name) < 2:
        flash("Full name is required.", "danger")
        return redirect(url_for("admin.dashboard"))
    if not is_valid_email(email):
        flash("Invalid email address.", "danger")
        return redirect(url_for("admin.dashboard"))
    if not is_valid_phone(phone):
        flash("Invalid phone number.", "danger")
        return redirect(url_for("admin.dashboard"))
    ok_pw, msg_pw = validate_password_strength(password)
    if not ok_pw:
        flash(msg_pw, "danger")
        return redirect(url_for("admin.dashboard"))
    if User.query.filter_by(email=email).first():
        flash("An account with this email already exists.", "warning")
        return redirect(url_for("admin.dashboard"))

    staff = User(
        full_name=full_name[:120],
        email=email[:180],
        phone=phone[:30],
        role=role,
        is_active_account=True,
    )
    staff.set_password(password)
    db.session.add(staff)
    db.session.commit()
    flash(f"{role.title()} account created for {staff.email}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/users/<int:user_id>/update", methods=["POST"])
@admin_required
def update_user_role(user_id: int):
    target_user = db.session.get(User, user_id)
    if not target_user:
        abort(404)

    new_role = (request.form.get("role") or target_user.role).strip()
    is_active = request.form.get("is_active") == "1"

    if new_role not in VALID_ROLES:
        flash("Invalid role specified.", "danger")
        return redirect(url_for("admin.dashboard"))

    if target_user.id == current_user.id and (new_role != "admin" or not is_active):
        flash("You cannot demote or deactivate your own active Admin session.", "danger")
        return redirect(url_for("admin.dashboard"))

    target_user.role = new_role
    target_user.is_active_account = is_active
    db.session.commit()
    flash(f"Updated permissions for {target_user.full_name}.", "success")
    return redirect(url_for("admin.dashboard"))


@admin_bp.route("/appointments/<int:appointment_id>/status", methods=["POST"])
@admin_required
def update_appointment_status(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)
    new_status = (request.form.get("status") or "").strip()
    note = (request.form.get("note") or "").strip()
    try:
        transition_appointment_status(appt, new_status, current_user, note=note)
        flash(f"Appointment {appt.reference_number} updated to {new_status}.", "success")
    except BookingError as exc:
        flash(exc.message, "danger")
    return redirect(url_for("admin.dashboard"))
