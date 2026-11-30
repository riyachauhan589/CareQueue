from datetime import date, datetime
from flask import Blueprint, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user
from app.content import DEMO_TESTIMONIALS, SERVICES, match_service_doctors, unmatched_specializations
from app.extensions import db
from app.models import Appointment, ContactInquiry, Doctor
from app.security import is_valid_email, is_valid_phone
from app.services import (
    ensure_rolling_slots,
    get_appointment_by_reference,
    get_available_slots,
    get_public_stats,
    lookup_throttle,
    next_available_slot,
    public_tracking_view,
    verify_patient_contact,
)

public_bp = Blueprint("public", __name__)


def _active_doctors():
    return Doctor.query.filter_by(is_active=True).order_by(Doctor.full_name.asc()).all()


def _doctor_cards(doctors):
    cards = []
    for d in doctors:
        nxt = next_available_slot(d.id)
        days = sorted({s.day_of_week for s in d.schedules if s.is_active})
        cards.append(
            {
                "doctor": d,
                "next_slot": nxt,
                "days": [d.schedules[0].DAY_NAMES[i][:3] for i in days] if d.schedules else [],
            }
        )
    return cards


@public_bp.route("/")
def home():
    ensure_rolling_slots()
    doctors = _active_doctors()
    return render_template(
        "index.html",
        doctors=doctors,
        doctor_cards=_doctor_cards(doctors),
        stats=get_public_stats(),
        services=match_service_doctors(doctors),
        show_demo_testimonials=current_app.config.get("SHOW_DEMO_TESTIMONIALS", True),
        demo_testimonials=DEMO_TESTIMONIALS,
    )


@public_bp.route("/about")
def about():
    return render_template("about.html", stats=get_public_stats())


@public_bp.route("/services")
def services():
    doctors = _active_doctors()
    return render_template(
        "services.html",
        services=match_service_doctors(doctors),
        other_specializations=unmatched_specializations(doctors),
    )


@public_bp.route("/track", methods=["GET", "POST"])
def track():
    """Look up an appointment by booking reference.

    Signed-in owners and staff only need the reference. Anyone else must also give the email or
    phone number used for the booking, and only a minimal non-sensitive view is returned.
    """
    reference = ""
    result = None
    error = None
    if request.method == "POST":
        reference = (request.form.get("reference") or "").strip()
        contact = (request.form.get("contact") or "").strip()
        key = request.headers.get("X-Forwarded-For", request.remote_addr or "unknown").split(",")[0].strip()
        generic_error = "We could not find a booking matching those details. Please check and try again."

        if lookup_throttle.blocked(key):
            error = "Too many unsuccessful attempts. Please wait a few minutes and try again."
        else:
            appt = get_appointment_by_reference(reference)
            allowed = False
            full_access = False
            if appt:
                if current_user.is_authenticated and (
                    current_user.role in ("receptionist", "admin") or appt.patient_id == current_user.id
                ):
                    allowed = full_access = True
                elif verify_patient_contact(appt, contact):
                    allowed = True
            if allowed:
                result = public_tracking_view(appt)
                result["full_access"] = full_access
                result["history"] = [
                    {"status": h.new_status, "at": h.created_at} for h in appt.history
                ]
            else:
                lookup_throttle.record_failure(key)
                error = generic_error
    return render_template("track.html", reference=reference, result=result, error=error)


@public_bp.route("/privacy")
def privacy():
    return render_template("legal.html", kind="privacy", cancel_hours=current_app.config.get("CANCELLATION_MIN_HOURS", 2))


@public_bp.route("/terms")
def terms():
    return render_template("legal.html", kind="terms", cancel_hours=current_app.config.get("CANCELLATION_MIN_HOURS", 2))


@public_bp.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        subject = (request.form.get("subject") or "").strip()
        message = (request.form.get("message") or "").strip()

        if len(full_name) < 2:
            flash("Please provide your full name.", "danger")
        elif not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
        elif phone and not is_valid_phone(phone):
            flash("Please enter a valid phone number.", "danger")
        elif len(subject) < 3:
            flash("Please include a short subject for your inquiry.", "danger")
        elif len(message) < 10:
            flash("Please enter a message of at least 10 characters.", "danger")
        else:
            inquiry = ContactInquiry(
                full_name=full_name[:120],
                email=email[:180],
                phone=phone[:30] if phone else None,
                subject=subject[:160],
                message=message[:2000],
            )
            db.session.add(inquiry)
            db.session.commit()
            flash("Thank you. Your inquiry has been received by our clinic desk.", "success")
            return redirect(url_for("public.contact"))

    return render_template("contact.html")


@public_bp.route("/book")
def book_page():
    ensure_rolling_slots()
    doctors = Doctor.query.filter_by(is_active=True).order_by(Doctor.full_name.asc()).all()
    selected_doctor_id = request.args.get("doctor_id", type=int)
    if not selected_doctor_id and doctors:
        selected_doctor_id = doctors[0].id

    date_str = request.args.get("date") or date.today().isoformat()
    try:
        selected_date = datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError:
        selected_date = date.today()

    if selected_date < date.today():
        selected_date = date.today()

    slots = []
    selected_doctor = None
    if selected_doctor_id:
        selected_doctor = db.session.get(Doctor, selected_doctor_id)
        if selected_doctor and selected_doctor.is_active:
            slots = get_available_slots(selected_doctor.id, selected_date)

    return render_template(
        "book.html",
        doctors=doctors,
        selected_doctor=selected_doctor,
        selected_date=selected_date.isoformat(),
        min_date=date.today().isoformat(),
        slots=slots,
    )
