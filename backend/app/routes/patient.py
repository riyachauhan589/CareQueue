from datetime import date, datetime
from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user
from app.extensions import db
from app.models import ACTIVE_APPOINTMENT_STATUSES, Appointment, Doctor
from app.security import is_valid_phone, patient_required, validate_password_strength
from app.services import (
    BookingError,
    book_appointment,
    ensure_rolling_slots,
    get_appointment_by_reference,
    get_available_slots,
    transition_appointment_status,
)

patient_bp = Blueprint("patient", __name__, url_prefix="/patient")


@patient_bp.route("/dashboard")
@patient_required
def dashboard():
    today = date.today()
    ensure_rolling_slots()
    all_appts = (
        Appointment.query.filter_by(patient_id=current_user.id)
        .order_by(Appointment.appointment_date.desc(), Appointment.start_time.desc())
        .all()
    )
    upcoming = [
        a for a in all_appts if a.status in ACTIVE_APPOINTMENT_STATUSES and a.appointment_date >= today
    ]
    upcoming.sort(key=lambda a: (a.appointment_date, a.start_time))
    history = [a for a in all_appts if a not in upcoming]

    doctors = Doctor.query.filter_by(is_active=True).order_by(Doctor.full_name.asc()).all()
    selected_doctor_id = request.args.get("doctor_id", type=int) or (doctors[0].id if doctors else None)
    date_str = request.args.get("date") or today.isoformat()
    try:
        selected_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        selected_date = today
    if selected_date < today:
        selected_date = today

    slots = get_available_slots(selected_doctor_id, selected_date) if selected_doctor_id else []

    latest_active = upcoming[0] if upcoming else None

    return render_template(
        "patient/dashboard.html",
        upcoming=upcoming,
        history=history,
        latest_active=latest_active,
        doctors=doctors,
        selected_doctor_id=selected_doctor_id,
        selected_date=selected_date.isoformat(),
        min_date=today.isoformat(),
        slots=slots,
    )


@patient_bp.route("/book", methods=["POST"])
@patient_required
def book():
    doctor_id = request.form.get("doctor_id", type=int)
    slot_id = request.form.get("slot_id", type=int)
    reason = request.form.get("reason", "")

    if not doctor_id or not slot_id:
        flash("Please choose a doctor and an available time slot.", "danger")
        return redirect(url_for("patient.dashboard"))

    try:
        appt = book_appointment(current_user, doctor_id=doctor_id, slot_id=slot_id, reason=reason)
    except BookingError as exc:
        flash(exc.message, "danger")
        return redirect(request.referrer if _is_local_referrer() else url_for("patient.dashboard"))

    # Only reached after the appointment and its reference were committed to the database.
    return redirect(url_for("patient.appointment_detail", reference=appt.reference_number, confirmed=1))


def _is_local_referrer() -> bool:
    ref = request.referrer or ""
    return ref.startswith(request.host_url)


def _own_appointment_or_404(reference: str) -> Appointment:
    appt = get_appointment_by_reference(reference)
    # 404 (not 403) so reference IDs of other patients cannot be probed.
    if not appt or appt.patient_id != current_user.id:
        abort(404)
    return appt


@patient_bp.route("/appointments/<reference>")
@patient_required
def appointment_detail(reference: str):
    appt = _own_appointment_or_404(reference)
    just_booked = bool(request.args.get("confirmed")) and appt.status == "Booked"
    return render_template("patient/appointment.html", appt=appt, just_booked=just_booked)


@patient_bp.route("/appointments/<reference>/download")
@patient_required
def appointment_download(reference: str):
    appt = _own_appointment_or_404(reference)
    html = render_template("patient/confirmation_download.html", appt=appt)
    return Response(
        html,
        mimetype="text/html",
        headers={"Content-Disposition": f'attachment; filename="CareQueue-{appt.reference_number}.html"'},
    )


@patient_bp.route("/appointments/<int:appointment_id>/cancel", methods=["POST"])
@patient_required
def cancel(appointment_id: int):
    appt = db.session.get(Appointment, appointment_id)
    if not appt:
        abort(404)
    if appt.patient_id != current_user.id:
        abort(403)

    reason = (request.form.get("note") or "Cancelled by patient via dashboard.").strip()
    try:
        transition_appointment_status(appt, "Cancelled", current_user, note=reason)
        flash(f"Appointment {appt.reference_number} has been cancelled.", "info")
    except BookingError as exc:
        flash(exc.message, "danger")

    return redirect(url_for("patient.dashboard"))


@patient_bp.route("/profile", methods=["POST"])
@patient_required
def update_profile():
    full_name = (request.form.get("full_name") or "").strip()
    phone = (request.form.get("phone") or "").strip()
    current_password = request.form.get("current_password") or ""
    new_password = request.form.get("new_password") or ""

    if len(full_name) < 2 or len(full_name) > 120:
        flash("Full name must be between 2 and 120 characters.", "danger")
        return redirect(url_for("patient.dashboard"))

    if not is_valid_phone(phone):
        flash("Please enter a valid phone number.", "danger")
        return redirect(url_for("patient.dashboard"))

    current_user.full_name = full_name
    current_user.phone = phone

    if new_password:
        if not current_user.check_password(current_password):
            flash("Current password is incorrect.", "danger")
            return redirect(url_for("patient.dashboard"))
        ok_pw, msg_pw = validate_password_strength(new_password)
        if not ok_pw:
            flash(msg_pw, "danger")
            return redirect(url_for("patient.dashboard"))
        current_user.set_password(new_password)

    db.session.commit()
    flash("Your profile details have been updated.", "success")
    return redirect(url_for("patient.dashboard"))
