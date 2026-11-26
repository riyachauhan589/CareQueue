# Database Schema & Migration Guide

CareQueue uses **SQLAlchemy ORM** (`app/models.py`) so the application works out of the box with **SQLite** and can migrate cleanly to **PostgreSQL** or **MySQL** by changing `DATABASE_URL` in `.env`.

## Tables

1. `users` — Patients, Receptionists, and Administrators (`role` indexed, `email` unique).
2. `doctors` — Clinic physicians, specializations, rooms, fees, active status.
3. `doctor_schedules` — Weekly recurring consultation windows (`UniqueConstraint` on doctor, weekday, start/end).
4. `appointment_slots` — Concrete bookable date/time slots (`UniqueConstraint` on doctor, date, start_time).
5. `appointments` — Booked visits with unique `reference_number` and `active_slot_id` unique lock preventing double bookings.
6. `appointment_status_history` — Immutable audit trail of every status transition (`Booked` -> `Checked In` -> `Waiting` -> `In Consultation` -> `Completed`, plus `Cancelled` / `No Show`).
7. `contact_inquiries` — Public contact form submissions.

## Migrating to PostgreSQL or MySQL

1. Install the appropriate driver (`psycopg2-binary` for PostgreSQL or `pymysql` for MySQL).
2. Update `DATABASE_URL` in `.env`:
   - PostgreSQL: `DATABASE_URL=postgresql+psycopg2://user:pass@host:5432/carequeue`
   - MySQL: `DATABASE_URL=mysql+pymysql://user:pass@host:3306/carequeue`
3. Run `python init_db.py --with-doctors` (or integrate Flask-Migrate / Alembic with `flask db init && flask db migrate && flask db upgrade`).
