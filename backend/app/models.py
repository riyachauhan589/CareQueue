from datetime import datetime, timezone
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash
from app.extensions import db


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


VALID_ROLES = ("patient", "receptionist", "admin")

APPOINTMENT_STATUSES = (
    "Booked",
    "Checked In",
    "Waiting",
    "In Consultation",
    "Completed",
    "Cancelled",
    "No Show",
)

ACTIVE_APPOINTMENT_STATUSES = ("Booked", "Checked In", "Waiting", "In Consultation")

ALLOWED_STATUS_TRANSITIONS = {
    "Booked": {"Checked In", "Waiting", "Cancelled", "No Show"},
    "Checked In": {"Waiting", "In Consultation", "Cancelled", "No Show"},
    "Waiting": {"In Consultation", "Cancelled", "No Show"},
    "In Consultation": {"Completed"},
    "Completed": set(),
    "Cancelled": set(),
    "No Show": set(),
}


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), unique=True, nullable=False, index=True)
    phone = db.Column(db.String(30), nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="patient", index=True)
    is_active_account = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    appointments = db.relationship(
        "Appointment",
        back_populates="patient",
        foreign_keys="Appointment.patient_id",
        lazy="dynamic",
    )

    @property
    def is_active(self) -> bool:
        return self.is_active_account

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password, method="pbkdf2:sha256", salt_length=16)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "phone": self.phone,
            "role": self.role,
            "is_active": self.is_active_account,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class Doctor(db.Model):
    __tablename__ = "doctors"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False, index=True)
    specialization = db.Column(db.String(120), nullable=False, index=True)
    qualification = db.Column(db.String(160), nullable=True)
    bio = db.Column(db.Text, nullable=True)
    room_number = db.Column(db.String(30), nullable=True)
    consultation_fee = db.Column(db.Numeric(10, 2), nullable=False, default=75.00)
    avatar_filename = db.Column(db.String(255), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    schedules = db.relationship(
        "DoctorSchedule",
        back_populates="doctor",
        cascade="all, delete-orphan",
        order_by="DoctorSchedule.day_of_week, DoctorSchedule.start_time",
    )
    slots = db.relationship(
        "AppointmentSlot",
        back_populates="doctor",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    appointments = db.relationship(
        "Appointment",
        back_populates="doctor",
        lazy="dynamic",
    )

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "specialization": self.specialization,
            "qualification": self.qualification,
            "bio": self.bio,
            "room_number": self.room_number,
            "consultation_fee": float(self.consultation_fee) if self.consultation_fee is not None else 0.0,
            "avatar_filename": self.avatar_filename,
            "is_active": self.is_active,
            "schedules": [s.to_dict() for s in self.schedules if s.is_active],
        }


class DoctorSchedule(db.Model):
    __tablename__ = "doctor_schedules"
    __table_args__ = (
        db.UniqueConstraint("doctor_id", "day_of_week", "start_time", "end_time", name="uq_doctor_schedule_window"),
    )

    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False, index=True)
    day_of_week = db.Column(db.Integer, nullable=False, index=True)  # 0=Monday .. 6=Sunday
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    slot_duration_minutes = db.Column(db.Integer, nullable=False, default=20)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    doctor = db.relationship("Doctor", back_populates="schedules")

    DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")

    @property
    def day_name(self) -> str:
        return self.DAY_NAMES[self.day_of_week] if 0 <= self.day_of_week <= 6 else "Unknown"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "doctor_id": self.doctor_id,
            "day_of_week": self.day_of_week,
            "day_name": self.day_name,
            "start_time": self.start_time.strftime("%H:%M"),
            "end_time": self.end_time.strftime("%H:%M"),
            "slot_duration_minutes": self.slot_duration_minutes,
            "is_active": self.is_active,
        }


class AppointmentSlot(db.Model):
    __tablename__ = "appointment_slots"
    __table_args__ = (
        db.UniqueConstraint("doctor_id", "slot_date", "start_time", name="uq_doctor_date_time"),
        db.Index("ix_slot_lookup", "doctor_id", "slot_date", "is_available", "is_blocked"),
    )

    id = db.Column(db.Integer, primary_key=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id", ondelete="CASCADE"), nullable=False, index=True)
    slot_date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    is_available = db.Column(db.Boolean, nullable=False, default=True, index=True)
    is_blocked = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    doctor = db.relationship("Doctor", back_populates="slots")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "doctor_id": self.doctor_id,
            "slot_date": self.slot_date.isoformat(),
            "start_time": self.start_time.strftime("%H:%M"),
            "end_time": self.end_time.strftime("%H:%M"),
            "display_time": f"{self.start_time.strftime('%I:%M %p').lstrip('0')} - {self.end_time.strftime('%I:%M %p').lstrip('0')}",
            "is_available": self.is_available,
            "is_blocked": self.is_blocked,
        }


class Appointment(db.Model):
    __tablename__ = "appointments"
    __table_args__ = (
        db.Index("ix_appt_doctor_date_status", "doctor_id", "appointment_date", "status"),
        db.Index("ix_appt_patient_date", "patient_id", "appointment_date"),
    )

    id = db.Column(db.Integer, primary_key=True)
    reference_number = db.Column(db.String(28), unique=True, nullable=False, index=True)
    patient_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False, index=True)
    doctor_id = db.Column(db.Integer, db.ForeignKey("doctors.id", ondelete="RESTRICT"), nullable=False, index=True)
    slot_id = db.Column(db.Integer, db.ForeignKey("appointment_slots.id", ondelete="RESTRICT"), nullable=False, index=True)

    # Database-enforced active lock: equals slot_id while status is active, NULL once Cancelled/No Show
    active_slot_id = db.Column(db.Integer, unique=True, nullable=True)

    appointment_date = db.Column(db.Date, nullable=False, index=True)
    start_time = db.Column(db.Time, nullable=False)
    end_time = db.Column(db.Time, nullable=False)
    reason = db.Column(db.String(500), nullable=True)
    status = db.Column(db.String(30), nullable=False, default="Booked", index=True)
    queue_number = db.Column(db.Integer, nullable=True)
    checked_in_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)

    patient = db.relationship("User", back_populates="appointments", foreign_keys=[patient_id])
    doctor = db.relationship("Doctor", back_populates="appointments")
    slot = db.relationship("AppointmentSlot")
    history = db.relationship(
        "AppointmentStatusHistory",
        back_populates="appointment",
        cascade="all, delete-orphan",
        order_by="AppointmentStatusHistory.created_at.asc()",
    )

    @property
    def display_time_range(self) -> str:
        return f"{self.start_time.strftime('%I:%M %p').lstrip('0')} - {self.end_time.strftime('%I:%M %p').lstrip('0')}"

    @property
    def is_confirmed(self) -> bool:
        """A saved, non-cancelled booking is 'Confirmed' from the patient's point of view."""
        return self.status not in ("Cancelled", "No Show")

    def to_dict(self, include_history: bool = False) -> dict:
        data = {
            "id": self.id,
            "reference_number": self.reference_number,
            "booking_reference": self.reference_number,
            "patient_id": self.patient_id,
            "patient_name": self.patient.full_name if self.patient else None,
            "patient_phone": self.patient.phone if self.patient else None,
            "patient_email": self.patient.email if self.patient else None,
            "doctor_id": self.doctor_id,
            "doctor_name": self.doctor.full_name if self.doctor else None,
            "doctor_specialization": self.doctor.specialization if self.doctor else None,
            "doctor_room": self.doctor.room_number if self.doctor else None,
            "doctor_qualification": self.doctor.qualification if self.doctor else None,
            "consultation_fee": float(self.doctor.consultation_fee or 0) if self.doctor else None,
            "slot_id": self.slot_id,
            "appointment_date": self.appointment_date.isoformat(),
            "start_time": self.start_time.strftime("%H:%M"),
            "end_time": self.end_time.strftime("%H:%M"),
            "display_time": f"{self.start_time.strftime('%I:%M %p').lstrip('0')} - {self.end_time.strftime('%I:%M %p').lstrip('0')}",
            "reason": self.reason or "",
            "status": self.status,
            "queue_number": self.queue_number,
            "checked_in_at": self.checked_in_at.isoformat() if self.checked_in_at else None,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }
        if include_history:
            data["history"] = [h.to_dict() for h in self.history]
        return data


class AppointmentStatusHistory(db.Model):
    __tablename__ = "appointment_status_history"

    id = db.Column(db.Integer, primary_key=True)
    appointment_id = db.Column(db.Integer, db.ForeignKey("appointments.id", ondelete="CASCADE"), nullable=False, index=True)
    previous_status = db.Column(db.String(30), nullable=True)
    new_status = db.Column(db.String(30), nullable=False)
    changed_by_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    note = db.Column(db.String(300), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)

    appointment = db.relationship("Appointment", back_populates="history")
    changed_by = db.relationship("User")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "appointment_id": self.appointment_id,
            "previous_status": self.previous_status,
            "new_status": self.new_status,
            "changed_by_user_id": self.changed_by_user_id,
            "changed_by_name": self.changed_by.full_name if self.changed_by else "System",
            "note": self.note or "",
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class ContactInquiry(db.Model):
    __tablename__ = "contact_inquiries"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(180), nullable=False)
    phone = db.Column(db.String(30), nullable=True)
    subject = db.Column(db.String(160), nullable=False)
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
