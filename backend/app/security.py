import re
from functools import wraps
from urllib.parse import urlparse
from flask import abort, flash, jsonify, redirect, request, url_for
from flask_login import current_user

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
PHONE_REGEX = re.compile(r"^\+?[0-9\s\-().]{7,20}$")


def is_valid_email(value: str) -> bool:
    return bool(value and len(value) <= 180 and EMAIL_REGEX.match(value.strip()))


def is_valid_phone(value: str) -> bool:
    if not value:
        return False
    cleaned = value.strip()
    digits = re.sub(r"\D", "", cleaned)
    return bool(PHONE_REGEX.match(cleaned) and 7 <= len(digits) <= 15)


def validate_password_strength(password: str) -> tuple[bool, str]:
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password must be 128 characters or fewer."
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        return False, "Password must include at least one letter and one number."
    return True, ""


def is_safe_redirect_url(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return not parsed.scheme and not parsed.netloc and target.startswith("/")


def _wants_json() -> bool:
    if request.path.startswith("/api/"):
        return True
    best = request.accept_mimetypes.best_match(["application/json", "text/html"])
    return best == "application/json" and request.accept_mimetypes[best] > request.accept_mimetypes["text/html"]


def role_required(*roles: str):
    def decorator(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not current_user.is_authenticated:
                if _wants_json():
                    return jsonify({"error": "Authentication required."}), 401
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("auth.login_page", next=request.path))

            if not current_user.is_active_account:
                if _wants_json():
                    return jsonify({"error": "Account is deactivated."}), 403
                abort(403)

            if current_user.role not in roles:
                if _wants_json():
                    return jsonify({"error": "Insufficient permissions for this action."}), 403
                abort(403)

            return fn(*args, **kwargs)

        return wrapper

    return decorator


def patient_required(fn):
    return role_required("patient")(fn)


def receptionist_required(fn):
    return role_required("receptionist")(fn)


def admin_required(fn):
    return role_required("admin")(fn)


def staff_required(fn):
    return role_required("receptionist", "admin")(fn)
