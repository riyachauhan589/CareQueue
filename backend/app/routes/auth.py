import secrets
from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from app.extensions import db
from app.models import User
from app.security import is_safe_redirect_url, is_valid_email, is_valid_phone, validate_password_strength

auth_bp = Blueprint("auth", __name__)


def _redirect_for_role(role: str):
    if role == "admin":
        return redirect(url_for("admin.dashboard"))
    if role == "receptionist":
        return redirect(url_for("receptionist.dashboard"))
    return redirect(url_for("patient.dashboard"))


@auth_bp.route("/auth")
@auth_bp.route("/login", methods=["GET", "POST"])
def login_page():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user.role)

    active_tab = request.args.get("tab", "login")
    if active_tab not in ("login", "register"):
        active_tab = "login"

    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""
        next_url = request.form.get("next") or request.args.get("next")

        user = User.query.filter_by(email=email).first()
        if not user or not user.check_password(password):
            flash("Invalid email address or password.", "danger")
            return render_template("auth/auth.html", active_tab="login", next_url=next_url), 401

        if not user.is_active_account:
            flash("This account has been deactivated. Please contact clinic administration.", "danger")
            return render_template("auth/auth.html", active_tab="login", next_url=next_url), 403

        login_user(user, remember=bool(request.form.get("remember")))
        flash(f"Welcome back, {user.full_name}.", "success")

        if is_safe_redirect_url(next_url):
            return redirect(next_url)
        return _redirect_for_role(user.role)

    return render_template("auth/auth.html", active_tab=active_tab, next_url=request.args.get("next", ""))


@auth_bp.route("/register", methods=["GET", "POST"])
def register_page():
    if current_user.is_authenticated:
        return _redirect_for_role(current_user.role)

    if request.method == "GET":
        return render_template("auth/auth.html", active_tab="register", next_url=request.args.get("next", ""))

    full_name = (request.form.get("full_name") or "").strip()
    email = (request.form.get("email") or "").strip().lower()
    phone = (request.form.get("phone") or "").strip()
    password = request.form.get("password") or ""
    confirm_password = request.form.get("confirm_password") or ""
    next_url = request.form.get("next") or ""

    if len(full_name) < 2 or len(full_name) > 120:
        flash("Full name must be between 2 and 120 characters.", "danger")
        return render_template("auth/auth.html", active_tab="register", next_url=next_url), 400

    if not is_valid_email(email):
        flash("Please enter a valid email address.", "danger")
        return render_template("auth/auth.html", active_tab="register", next_url=next_url), 400

    if not is_valid_phone(phone):
        flash("Please enter a valid phone number (7 to 15 digits).", "danger")
        return render_template("auth/auth.html", active_tab="register", next_url=next_url), 400

    ok_pw, msg_pw = validate_password_strength(password)
    if not ok_pw:
        flash(msg_pw, "danger")
        return render_template("auth/auth.html", active_tab="register", next_url=next_url), 400

    if password != confirm_password:
        flash("Passwords do not match.", "danger")
        return render_template("auth/auth.html", active_tab="register", next_url=next_url), 400

    if User.query.filter_by(email=email).first():
        flash("An account with this email already exists. Please sign in.", "warning")
        return render_template("auth/auth.html", active_tab="login", next_url=next_url), 409

    # Public registration is strictly limited to Patient accounts.
    patient = User(
        full_name=full_name,
        email=email,
        phone=phone,
        role="patient",
        is_active_account=True,
    )
    patient.set_password(password)
    db.session.add(patient)
    db.session.commit()

    login_user(patient)
    flash("Patient account created. Welcome to CareQueue.", "success")
    if is_safe_redirect_url(next_url):
        return redirect(next_url)
    return redirect(url_for("patient.dashboard"))


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("public.home"))


@auth_bp.route("/setup-admin", methods=["GET", "POST"])
def setup_admin():
    # Permanently locked once any Admin account exists.
    if User.query.filter_by(role="admin").first():
        flash("Administrator setup is already complete. Please sign in.", "info")
        return redirect(url_for("auth.login_page"))

    configured_token = current_app.config.get("ADMIN_SETUP_TOKEN", "")

    if request.method == "POST":
        if configured_token:
            supplied_token = (request.form.get("setup_token") or "").strip()
            if not supplied_token or not secrets.compare_digest(supplied_token, configured_token):
                flash("Invalid administrator setup token.", "danger")
                return render_template("auth/setup_admin.html", requires_token=True), 403

        full_name = (request.form.get("full_name") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        phone = (request.form.get("phone") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirm_password") or ""

        if len(full_name) < 2:
            flash("Please enter the administrator's full name.", "danger")
            return render_template("auth/setup_admin.html", requires_token=bool(configured_token)), 400
        if not is_valid_email(email):
            flash("Please enter a valid email address.", "danger")
            return render_template("auth/setup_admin.html", requires_token=bool(configured_token)), 400
        if not is_valid_phone(phone):
            flash("Please enter a valid phone number.", "danger")
            return render_template("auth/setup_admin.html", requires_token=bool(configured_token)), 400
        ok_pw, msg_pw = validate_password_strength(password)
        if not ok_pw:
            flash(msg_pw, "danger")
            return render_template("auth/setup_admin.html", requires_token=bool(configured_token)), 400
        if password != confirm_password:
            flash("Passwords do not match.", "danger")
            return render_template("auth/setup_admin.html", requires_token=bool(configured_token)), 400
        if User.query.filter_by(email=email).first():
            flash("That email is already registered.", "danger")
            return render_template("auth/setup_admin.html", requires_token=bool(configured_token)), 409

        admin = User(
            full_name=full_name,
            email=email,
            phone=phone,
            role="admin",
            is_active_account=True,
        )
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()

        login_user(admin)
        flash("Initial Administrator account created and activated.", "success")
        return redirect(url_for("admin.dashboard"))

    return render_template("auth/setup_admin.html", requires_token=bool(configured_token))
