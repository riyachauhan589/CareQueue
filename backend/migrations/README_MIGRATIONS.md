# Database migrations

**V2 requires no schema change.** `appointments.reference_number` was already `UNIQUE NOT NULL` and
indexed, so existing databases keep working. Old bookings keep their original 6-character references
(`CQ-YYYYMMDD-XXXXXX`) and remain searchable/trackable; new bookings use `CQ-YYYYMMDD-XXXXX`.

Tables are created with `db.create_all()` (run by `init_db.py`, `run.py` and `wsgi.py`). If you later add
columns, introduce Flask-Migrate/Alembic at that point.
