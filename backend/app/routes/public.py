from datetime import date, datetime
from flask import Blueprint, flash, redirect, render_template, request, url_for
from app.extensions import db
from app.models import ContactInquiry, Doctor
from app.security import is_valid_email, is_valid_phone
from app.services import get_available_slots

public_bp = Blueprint("public", __name__)


@public_bp.route("/")
def home():
    doctors = Doctor.query.filter_by(is_active=True).order_by(Doctor.id.asc()).all()
    specializations = sorted({d.specialization for d in doctors})
    return render_template("index.html", doctors=doctors, specializations=specializations)


@public_bp.route("/about")
def about():
    doctors_count = Doctor.query.filter_by(is_active=True).count()
    return render_template("about.html", doctors_count=doctors_count)


@public_bp.route("/services")
def services():
    doctors = Doctor.query.filter_by(is_active=True).order_by(Doctor.specialization.asc(), Doctor.full_name.asc()).all()
    specializations = {}
    for doc in doctors:
        specializations.setdefault(doc.specialization, []).append(doc)
    return render_template("services.html", specializations=specializations, doctors=doctors)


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
