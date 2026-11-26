from datetime import date, datetime
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from sqlalchemy import or_
from app.extensions import db
from app.models import APPOINTMENT_STATUSES, Appointment, Doctor, User
from app.security import staff_required
from app.services import BookingError, transition_appointment_status

receptionist_bp = Blueprint("receptionist", __name__, url_prefix="/receptionist")


@receptionist_bp.route("/dashboard")
@staff_required
def dashboard():
    today = date.today()
    q_text = (request.args.get("q") or "").strip()
    doctor_id = request.args.get("doctor_id", type=int)
    status_filter = (request.args.get("status") or "").strip()
    date_filter_str = (request.args.get("date") or "").strip()

    query = Appointment.query.join(User, Appointment.patient_id == User.id)

    if q_text:
        like_pat = f"%{q_text}%"
        query = query.filter(
            or_(
                Appointment.reference_number.ilike(like_pat),
                User.full_name.ilike(like_pat),
                User.phone.ilike(like_pat),
            )
        )

    if doctor_id:
        query = query.filter(Appointment.doctor_id == doctor_id)

    if status_filter and status_filter in APPOINTMENT_STATUSES:
        query = query.filter(Appointment.status == status_filter)

    if date_filter_str:
        try:
            parsed_date = datetime.strptime(date_filter_str, "%Y-%m-%d").date()
            query = query.filter(Appointment.appointment_date == parsed_date)
        except ValueError:
            pass

    filtered_appointments = query.order_by(
        Appointment.appointment_date.asc(), Appointment.start_time.asc()
    ).all()

    todays_appointments = (
        Appointment.query.filter_by(appointment_date=today)
        .order_by(Appointment.start_time.asc())
        .all()
    )

    waiting_queue = (
        Appointment.query.filter(
            Appointment.appointment_date == today,
            Appointment.status.in_(["Checked In", "Waiting", "In Consultation"]),
        )
        .order_by(Appointment.queue_number.asc().nullslast(), Appointment.start_time.asc())
        .all()
    )

    completed_appointments = (
        Appointment.query.filter_by(status="Completed")
        .order_by(Appointment.appointment_date.desc(), Appointment.updated_at.desc())
        .limit(50)
        .all()
    )

    doctors = Doctor.query.order_by(Doctor.full_name.asc()).all()

    return render_template(
        "receptionist/dashboard.html",
        today=today,
        todays_appointments=todays_appointments,
        filtered_appointments=filtered_appointments,
        waiting_queue=waiting_queue,
        completed_appointments=completed_appointments,
        doctors=doctors,
        statuses=APPOINTMENT_STATUSES,
        filters={
            "q": q_text,
            "doctor_id": doctor_id,
            "status": status_filter,
            "date": date_filter_str,
        },
    )


@receptionist_bp.route("/appointments/<int:appointment_id>/status", methods=["POST"])
@staff_required
def update_status(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)

    new_status = (request.form.get("status") or "").strip()
    note = (request.form.get("note") or "").strip()
    if new_status not in APPOINTMENT_STATUSES:
        flash("Invalid appointment status.", "danger")
        return redirect(url_for("receptionist.dashboard"))

    try:
        transition_appointment_status(appt, new_status, current_user, note=note)
        flash(f"{appt.reference_number} updated to {new_status}.", "success")
    except BookingError as exc:
        flash(exc.message, "danger")

    return redirect(url_for("receptionist.dashboard"))
