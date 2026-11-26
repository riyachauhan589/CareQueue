# CareQueue — Smart Clinic Management System

CareQueue is a full-stack clinic appointment and waiting queue management application organized into separate **`frontend/`** and **`backend/`** folders, built with **Python 3**, **Flask**, **Flask-SQLAlchemy**, **Flask-Login**, **Flask-WTF (CSRF protection)**, **SQLite** (PostgreSQL/MySQL migration ready), and **Bootstrap 5**.

## Project Structure

```text
CareQueue/
├── frontend/
│   ├── templates/
│   │   ├── base.html
│   │   ├── index.html, about.html, services.html, contact.html, book.html
│   │   ├── auth/              # Combined Login/Register tabs & one-time /setup-admin
│   │   ├── patient/           # Patient Portal
│   │   ├── receptionist/      # Receptionist Desk
│   │   ├── admin/             # Admin Console
│   │   └── errors/            # 403, 404, 500
│   └── static/
│       ├── css/carequeue.css
│       ├── js/carequeue.js
│       └── images/
└── backend/
    ├── app/
    │   ├── __init__.py        # Flask factory wired to ../frontend/templates & ../frontend/static
    │   ├── extensions.py
    │   ├── models.py
    │   ├── security.py
    │   ├── services.py
    │   └── routes/
    │       ├── public.py, auth.py, patient.py, receptionist.py, admin.py, api.py
    ├── migrations/README_MIGRATIONS.md
    ├── tests/
    │   ├── conftest.py
    │   ├── test_carequeue.py
    │   └── test_edge_cases.py
    ├── config.py
    ├── init_db.py
    ├── run.py
    ├── requirements.txt
    └── .env.example
```

## Local Setup (Windows / VS Code)

1. **Extract `CareQueue_Full_Application.zip`** and open the `CareQueue` folder in VS Code.
2. **Navigate to the `backend` folder** in the VS Code terminal (`Ctrl + ~`):
   ```powershell
   cd backend
   ```
3. **Create and activate a virtual environment**:
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   ```
   *(On macOS/Linux: `python3 -m venv .venv && source .venv/bin/activate`)*
4. **Install dependencies**:
   ```powershell
   pip install -r requirements.txt
   ```
5. **Configure environment variables**:
   ```powershell
   copy .env.example .env
   ```
   Update `SECRET_KEY` (and optionally `ADMIN_SETUP_TOKEN`) in `.env`.
6. **Initialize the SQLite database & clinic doctors**:
   ```powershell
   python init_db.py --with-doctors
   ```
   *(Stored at `backend/instance/carequeue.db`. Zero fake patient or appointment records are seeded.)*
7. **Start the application**:
   ```powershell
   python run.py
   ```
   Open **`http://127.0.0.1:5000`** in your browser and visit **`/setup-admin`** (or run `flask --app run init-admin`) to initialize the first Administrator account.

## Running Automated Tests

From inside `CareQueue/backend/`:

```powershell
pytest -v
```

## Troubleshooting

- **Execution Policy on Windows PowerShell**: If `.venv\Scripts\Activate.ps1` is blocked, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.
- **Port 5000 in use**: Set `PORT=5050` in `backend/.env` and run `python run.py`.
