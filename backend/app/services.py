import re
import secrets
import threading
import time as _time
from datetime import date, datetime, time, timedelta, timezone
from flask import current_app
from sqlalchemy import func, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from app.extensions import db
from app.models import (
    ALLOWED_STATUS_TRANSITIONS,
    Appointment,
    AppointmentSlot,
    AppointmentStatusHistory,
    Doctor,
    DoctorSchedule,
    User,
    utcnow,
)


class BookingError(Exception):
    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# Readable alphabet: no 0/O/1/I/L so IDs are easy to read out over the phone.
_REF_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
_REF_PATTERN = re.compile(r"^CQ-\d{8}-[A-Z0-9]{5,10}$")


def generate_reference_number(appt_date: date) -> str:
    """Return a unique booking reference in the form CQ-YYYYMMDD-XXXXX (server-side only)."""
    date_part = appt_date.strftime("%Y%m%d")
    for _ in range(10):
        suffix = "".join(secrets.choice(_REF_ALPHABET) for _ in range(5))
        ref = f"CQ-{date_part}-{suffix}"
        if not Appointment.query.filter_by(reference_number=ref).first():
            return ref
    # Extremely unlikely: widen the suffix rather than loop forever.
    return f"CQ-{date_part}-" + "".join(secrets.choice(_REF_ALPHABET) for _ in range(8))


def normalize_reference(value: str | None) -> str:
    """Upper-case and strip a user-typed reference; returns '' if it cannot be valid."""
    ref = re.sub(r"\s+", "", (value or "")).upper()
    return ref if _REF_PATTERN.match(ref) else ""


def get_appointment_by_reference(value: str | None) -> Appointment | None:
    ref = normalize_reference(value)
    if not ref:
        return None
    return Appointment.query.filter_by(reference_number=ref).first()


def _digits_tail(value: str | None, n: int = 10) -> str:
    return re.sub(r"\D", "", value or "")[-n:]


def verify_patient_contact(appt: Appointment, contact: str | None) -> bool:
    """Public lookup check: caller must supply the booking's email or phone number."""
    contact = (contact or "").strip()
    if not contact or not appt.patient:
        return False
    if "@" in contact:
        return contact.lower() == (appt.patient.email or "").lower()
    tail = _digits_tail(contact)
    return len(tail) >= 7 and tail == _digits_tail(appt.patient.phone)


def public_tracking_view(appt: Appointment) -> dict:
    """Minimal, non-sensitive appointment details safe to show to a verified anonymous visitor."""
    name_parts = (appt.patient.full_name if appt.patient else "").split()
    masked = name_parts[0] + (f" {name_parts[-1][0]}." if len(name_parts) > 1 else "") if name_parts else "Patient"
    return {
        "reference_number": appt.reference_number,
        "patient_name": masked,
        "doctor_name": appt.doctor.full_name if appt.doctor else None,
        "doctor_specialization": appt.doctor.specialization if appt.doctor else None,
        "doctor_room": appt.doctor.room_number if appt.doctor else None,
        "appointment_date": appt.appointment_date.isoformat(),
        "start_time": appt.start_time.strftime("%H:%M"),
        "display_time": appt.start_time.strftime("%I:%M %p").lstrip("0"),
        "status": appt.status,
        "queue_number": appt.queue_number,
    }


class LookupThrottle:
    """Tiny in-memory limiter for failed public lookups (per client key). Per-process only."""

    def __init__(self, max_failures: int = 8, window_seconds: int = 300):
        self.max_failures = max_failures
        self.window = window_seconds
        self._hits: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def _recent(self, key: str) -> list[float]:
        cutoff = _time.monotonic() - self.window
        hits = [t for t in self._hits.get(key, []) if t > cutoff]
        self._hits[key] = hits
        return hits

    def blocked(self, key: str) -> bool:
        with self._lock:
            return len(self._recent(key)) >= self.max_failures

    def record_failure(self, key: str) -> None:
        with self._lock:
            self._recent(key).append(_time.monotonic())

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


lookup_throttle = LookupThrottle()


def generate_slots_for_doctor(doctor: Doctor, start_date: date, days_ahead: int = 14) -> int:
    """Create non-duplicate appointment slots for a doctor based on active weekly schedules."""
    if not doctor.is_active:
        return 0

    schedules = DoctorSchedule.query.filter_by(doctor_id=doctor.id, is_active=True).all()
    if not schedules:
        return 0

    created_count = 0
    for offset in range(days_ahead + 1):
        target_date = start_date + timedelta(days=offset)
        weekday = target_date.weekday()
        day_schedules = [s for s in schedules if s.day_of_week == weekday]
        for sched in day_schedules:
            duration = max(10, min(120, sched.slot_duration_minutes))
            cursor = datetime.combine(target_date, sched.start_time)
            end_dt = datetime.combine(target_date, sched.end_time)
            while cursor + timedelta(minutes=duration) <= end_dt:
                slot_start = cursor.time()
                slot_end = (cursor + timedelta(minutes=duration)).time()
                exists = AppointmentSlot.query.filter_by(
                    doctor_id=doctor.id,
                    slot_date=target_date,
                    start_time=slot_start,
                ).first()
                if not exists:
                    slot = AppointmentSlot(
                        doctor_id=doctor.id,
                        slot_date=target_date,
                        start_time=slot_start,
                        end_time=slot_end,
                        is_available=True,
                        is_blocked=False,
                    )
                    db.session.add(slot)
                    created_count += 1
                cursor += timedelta(minutes=duration)
    db.session.commit()
    return created_count


def ensure_upcoming_slots(doctor: Doctor, target_date: date) -> None:
    """Ensure slots exist for the requested date if the doctor has a schedule for that weekday."""
    if target_date < date.today():
        return
    existing = AppointmentSlot.query.filter_by(doctor_id=doctor.id, slot_date=target_date).first()
    if existing:
        return
    generate_slots_for_doctor(doctor, target_date, days_ahead=0)


_slot_horizon_state = {"date": None}


def ensure_rolling_slots(days_ahead: int = 14) -> None:
    """Top up upcoming slots for all active doctors at most once per day per process.

    Slots were previously created only at seed time, so a long-running deployment
    (e.g. on Render) would eventually show no availability.
    """
    today = date.today()
    if _slot_horizon_state["date"] == today:
        return
    try:
        for doc in Doctor.query.filter_by(is_active=True).all():
            generate_slots_for_doctor(doc, today, days_ahead=days_ahead)
        _slot_horizon_state["date"] = today
    except SQLAlchemyError:
        db.session.rollback()


def get_available_slots(doctor_id: int, target_date: date) -> list[AppointmentSlot]:
    doctor = db.session.get(Doctor, doctor_id)
    if not doctor or not doctor.is_active:
        return []
    if target_date < date.today():
        return []

    ensure_upcoming_slots(doctor, target_date)

    now = datetime.now()
    slots = (
        AppointmentSlot.query.filter_by(
            doctor_id=doctor_id,
            slot_date=target_date,
            is_available=True,
            is_blocked=False,
        )
        .order_by(AppointmentSlot.start_time.asc())
        .all()
    )

    if target_date == now.date():
        slots = [s for s in slots if s.start_time > now.time()]
    return slots


def book_appointment(
    patient: User,
    doctor_id: int,
    slot_id: int,
    reason: str = "",
) -> Appointment:
    if patient.role != "patient":
        raise BookingError("Only patient accounts can book appointments.", 403)

    doctor = db.session.get(Doctor, doctor_id)
    if not doctor or not doctor.is_active:
        raise BookingError("Selected doctor is unavailable.", 404)

    slot = db.session.get(AppointmentSlot, slot_id)
    if not slot or slot.doctor_id != doctor.id:
        raise BookingError("Selected appointment slot was not found for this doctor.", 404)

    now = datetime.now()
    slot_dt = datetime.combine(slot.slot_date, slot.start_time)
    if slot_dt <= now:
        raise BookingError("Cannot book an appointment slot in the past.", 400)

    if slot.is_blocked:
        raise BookingError("This appointment slot has been blocked by clinic administration.", 409)

    if not slot.is_available:
        raise BookingError("This time slot is already booked. Please choose another time.", 409)

    clean_reason = (reason or "").strip()[:500]

    # A reference collision is astronomically unlikely, but the DB unique constraint is the
    # source of truth, so retry with a fresh reference instead of failing the booking.
    for _attempt in range(5):
        ref = generate_reference_number(slot.slot_date)
        try:
            # Atomic compare-and-set on the slot row so concurrent requests cannot double-book.
            stmt = (
                update(AppointmentSlot)
                .where(
                    AppointmentSlot.id == slot.id,
                    AppointmentSlot.is_available.is_(True),
                    AppointmentSlot.is_blocked.is_(False),
                )
                .values(is_available=False, updated_at=utcnow())
            )
            res = db.session.execute(stmt)
            if res.rowcount != 1:
                db.session.rollback()
                raise BookingError("This time slot was just booked by another patient.", 409)

            appt = Appointment(
                reference_number=ref,
                patient_id=patient.id,
                doctor_id=doctor.id,
                slot_id=slot.id,
                active_slot_id=slot.id,
                appointment_date=slot.slot_date,
                start_time=slot.start_time,
                end_time=slot.end_time,
                reason=clean_reason,
                status="Booked",
            )
            db.session.add(appt)
            db.session.flush()

            db.session.add(
                AppointmentStatusHistory(
                    appointment_id=appt.id,
                    previous_status=None,
                    new_status="Booked",
                    changed_by_user_id=patient.id,
                    note="Appointment booked online.",
                )
            )
            db.session.commit()
            return appt
        except BookingError:
            raise
        except IntegrityError:
            db.session.rollback()
            # The rollback also released our slot claim. If the slot is free again, the
            # conflict was the reference number -> retry; otherwise someone else got the slot.
            fresh = db.session.get(AppointmentSlot, slot_id)
            if fresh is None or not fresh.is_available or fresh.is_blocked:
                raise BookingError("This time slot is already booked. Please select another slot.", 409)
            continue
        except SQLAlchemyError:
            db.session.rollback()
            current_app.logger.exception("Booking failed while saving appointment")
            raise BookingError("We could not save your appointment. Please try again.", 500)

    raise BookingError("We could not generate a unique booking reference. Please try again.", 500)


def _next_queue_number(appt_date: date) -> int:
    max_q = (
        db.session.query(func.max(Appointment.queue_number))
        .filter(Appointment.appointment_date == appt_date)
        .scalar()
    )
    return (max_q or 0) + 1


def transition_appointment_status(
    appointment: Appointment,
    new_status: str,
    actor: User,
    note: str = "",
) -> Appointment:
    current_status = appointment.status
    if new_status == current_status:
        raise BookingError(f"Appointment is already marked as {new_status}.", 400)

    if new_status not in ALLOWED_STATUS_TRANSITIONS.get(current_status, set()):
        raise BookingError(
            f"Cannot transition appointment from '{current_status}' to '{new_status}'.",
            400,
        )

    # Authorization & cancellation rules
    if actor.role == "patient":
        if appointment.patient_id != actor.id:
            raise BookingError("You are not authorized to modify this appointment.", 403)
        if new_status != "Cancelled":
            raise BookingError("Patients can only cancel their own booked appointments.", 403)
        if current_status != "Booked":
            raise BookingError("Only appointments in 'Booked' status can be cancelled online.", 400)

        min_hours = current_app.config.get("CANCELLATION_MIN_HOURS", 2)
        appt_dt = datetime.combine(appointment.appointment_date, appointment.start_time)
        if appt_dt - datetime.now() < timedelta(hours=min_hours):
            raise BookingError(
                f"Appointments must be cancelled at least {min_hours} hours before the scheduled time. Please call reception.",
                400,
            )
    elif actor.role not in ("receptionist", "admin"):
        raise BookingError("Unauthorized role for appointment status change.", 403)

    appointment.status = new_status
    appointment.updated_at = utcnow()

    if new_status == "Checked In" and appointment.queue_number is None:
        appointment.queue_number = _next_queue_number(appointment.appointment_date)
        appointment.checked_in_at = utcnow()
    elif new_status == "Waiting" and appointment.queue_number is None:
        appointment.queue_number = _next_queue_number(appointment.appointment_date)
        if appointment.checked_in_at is None:
            appointment.checked_in_at = utcnow()

    # Release slot when cancelled so another patient can book it
    if new_status == "Cancelled":
        appointment.active_slot_id = None
        if appointment.slot and not appointment.slot.is_blocked:
            appointment.slot.is_available = True
            appointment.slot.updated_at = utcnow()
    elif new_status == "No Show":
        appointment.active_slot_id = None

    history = AppointmentStatusHistory(
        appointment_id=appointment.id,
        previous_status=current_status,
        new_status=new_status,
        changed_by_user_id=actor.id,
        note=(note or f"Status updated to {new_status} by {actor.role}.").strip()[:300],
    )
    db.session.add(history)
    db.session.commit()
    return appointment


def get_clinic_reports() -> dict:
    today = date.today()
    week_start = today - timedelta(days=today.weekday())
    month_start = today.replace(day=1)

    def _counts_since(since_date: date, end_date: date | None = None) -> dict:
        q = Appointment.query.filter(Appointment.appointment_date >= since_date)
        if end_date:
            q = q.filter(Appointment.appointment_date <= end_date)
        rows = q.all()
        total = len(rows)
        completed = sum(1 for r in rows if r.status == "Completed")
        cancelled = sum(1 for r in rows if r.status == "Cancelled")
        no_show = sum(1 for r in rows if r.status == "No Show")
        active = sum(1 for r in rows if r.status in ("Booked", "Checked In", "Waiting", "In Consultation"))
        return {
            "total": total,
            "completed": completed,
            "cancelled": cancelled,
            "no_show": no_show,
            "active": active,
        }

    return {
        "daily": _counts_since(today, today),
        "weekly": _counts_since(week_start, today + timedelta(days=6)),
        "monthly": _counts_since(month_start),
        "totals": {
            "doctors": Doctor.query.filter_by(is_active=True).count(),
            "patients": User.query.filter_by(role="patient").count(),
            "receptionists": User.query.filter_by(role="receptionist").count(),
            "appointments": Appointment.query.count(),
        },
    }


def get_public_stats() -> dict:
    """Real, non-sensitive numbers for the public homepage."""
    doctors = Doctor.query.filter_by(is_active=True).all()
    now = datetime.now()
    horizon = date.today() + timedelta(days=7)
    open_slots = AppointmentSlot.query.filter(
        AppointmentSlot.slot_date >= date.today(),
        AppointmentSlot.slot_date <= horizon,
        AppointmentSlot.is_available.is_(True),
        AppointmentSlot.is_blocked.is_(False),
    ).all()
    open_count = sum(1 for s in open_slots if datetime.combine(s.slot_date, s.start_time) > now)
    return {
        "doctors": len(doctors),
        "specializations": len({d.specialization for d in doctors}),
        "open_slots_week": open_count,
    }


def next_available_slot(doctor_id: int) -> AppointmentSlot | None:
    now = datetime.now()
    candidates = (
        AppointmentSlot.query.filter(
            AppointmentSlot.doctor_id == doctor_id,
            AppointmentSlot.slot_date >= now.date(),
            AppointmentSlot.is_available.is_(True),
            AppointmentSlot.is_blocked.is_(False),
        )
        .order_by(AppointmentSlot.slot_date.asc(), AppointmentSlot.start_time.asc())
        .limit(40)
        .all()
    )
    for s in candidates:
        if datetime.combine(s.slot_date, s.start_time) > now:
            return s
    return None
