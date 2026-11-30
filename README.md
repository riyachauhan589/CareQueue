# CareQueue Enhanced V2: Clinic Appointment & Queue Management

Flask + SQLAlchemy + Flask-Login + Bootstrap 5 grid, with a new healthcare design system, scroll animations and a
reliable booking reference ID flow. Your existing architecture, database models, roles and routes are preserved.

## What changed in V2

**Booking reference ID (the main fix)**
- Root cause: the ID was generated and saved correctly, but after booking the patient was redirected to the dashboard and only saw it in a short-lived flash message.
- Now a successful booking redirects to a dedicated **Booking Confirmed** page (`/patient/appointments/<ref>?confirmed=1`) showing the ID plus patient, doctor, specialization, date, time, fee and status, all read from the saved row. Buttons: Copy Booking ID, View My Appointment, Download Appointment Confirmation, Back to Home.
- ID format is `CQ-YYYYMMDD-XXXXX` (5 characters from an unambiguous alphabet), generated **server-side only**, stored in the existing `UNIQUE` column. A collision is retried automatically; a failed save rolls back, frees the slot and shows an error, never a confirmation.
- Double booking is still prevented by the atomic slot update plus the unique `active_slot_id` constraint.
- Booking ID appears on the confirmation page, patient dashboard (with copy button and link to details), patient appointment details, receptionist dashboard and search, a new **Appointment Management** panel in the admin console (with search and status update), and `/api` responses (`booking_reference`).
- New **Track Booking** page (`/track`) and `POST /api/appointments/track`. Anonymous visitors must supply the reference **and** the booking email or phone, get a generic error for any mismatch, see only a masked name and non-sensitive details, and are throttled after 8 failed attempts per 5 minutes (per process). Signed-in owners and staff need only the reference.
- Other patients get 404 for references that are not theirs.

**Redesign**: new homepage (hero, real stats, why-choose, about, how it works, dynamic doctors, services, testimonials, CTA, footer), detailed About and Services pages, Privacy and Terms templates, sticky nav with mobile menu and scroll-spy, loader, scroll reveals, counters, carousel, hover effects, `prefers-reduced-motion` support. Animations are pure CSS + IntersectionObserver (no extra libraries).

**Honesty notes**
- Stats are live from the database: doctors, specializations, open slots in the next 7 days. Nothing is invented.
- The Testimonials section has no real feedback feature to draw on, so it shows **clearly labelled demo placeholders**. Hide with `SHOW_DEMO_TESTIMONIALS=false`.
- Dermatology, General and Preventive services show "Not currently listed" until an admin adds a matching doctor. Doctor images are the ones already in your project.
- Privacy/Terms pages are generic templates: have them reviewed before going live.
- Slots are now topped up daily for 14 days so a long-running deployment doesn't run out of availability.

## Run locally

```bash
cd backend
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                   # Windows: copy .env.example .env  (edit SECRET_KEY)
python init_db.py --with-doctors
python run.py                                          # http://127.0.0.1:5000  -> visit /setup-admin once
pytest -v                                              # 23 tests
```

## Deploy on Render

1. Push this folder to GitHub (without `.env`).
2. Create a **PostgreSQL** database on Render and copy its *Internal Database URL*. SQLite files are wiped on every Render deploy, so use Postgres for real data.
3. New **Web Service** from the repo (or use the included `render.yaml` Blueprint):
   - Root directory: `backend`; Build: `pip install -r requirements.txt`; Start: `gunicorn wsgi:app --workers 2 --bind 0.0.0.0:$PORT`
   - Environment: `FLASK_ENV=production`, `SECRET_KEY` (random), `DATABASE_URL` (Postgres URL), `ADMIN_SETUP_TOKEN` (random), `CAREQUEUE_AUTO_SEED_DOCTORS=true` for the first deploy only if you want sample doctors, plus the `CLINIC_*` values.
4. Open `/setup-admin`, enter the token and create the admin. Existing databases need no migration.

## Project layout

`backend/app/`: `services.py` (booking, ID generation, lookup), `routes/` (public, patient, api, admin, receptionist), `content.py` (service copy). `frontend/templates|static`: UI. `backend/tests/`: automated tests.

## Roles

Patients book and see only their own appointments; receptionists and admins manage all appointments; only admins manage doctors, schedules and users. Unchanged from your original.
