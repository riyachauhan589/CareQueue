import argparse
import os
from app import create_app, seed_clinic_doctors
from app.extensions import db


def main():
    parser = argparse.ArgumentParser(description="Initialize CareQueue database schema.")
    parser.add_argument(
        "--with-doctors",
        action="store_true",
        help="Populate initial clinic physicians and weekly consultation schedules (no fake patients or appointments).",
    )
    args = parser.parse_args()

    app = create_app(os.environ.get("FLASK_ENV", "development"))
    with app.app_context():
        db.create_all()
        print("CareQueue database schema initialized.")
        if args.with_doctors:
            added = seed_clinic_doctors()
            print(f"Clinic doctors ready ({added} new doctors added).")


if __name__ == "__main__":
    main()
