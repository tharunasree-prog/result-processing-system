# Result Processing System

A Flask-based student result-processing prototype prepared for Software Engineering Project-Based Learning (PBL).

## Repository contents

- `documentation/` - project report
- `presentation/` - project presentation
- `app.py`, `templates/`, and `static/` - application source code
- `tests/` - automated core-flow tests
- `docs/API.md` - documented HTTP endpoint
- `data/students.txt` - synthetic sample names only; no student records, database, passwords, credentials, or tokens are included

## Features

- Role-based access for administrators, teachers, and students
- Student, subject, mark, and result management
- Result lifecycle: Draft, Submitted, Approved, and Published
- GPA and percentage calculation
- PDF result-sheet generation
- Audit trail, CSRF protection, rate limiting, and secure response headers

## Run locally

Python 3.11 is recommended.

```bash
python -m venv .venv
.venv\\Scripts\\activate
pip install -r requirements.txt
flask --app app init-db
waitress-serve --listen=127.0.0.1:5070 app:app
```

Open `http://127.0.0.1:5070` in a browser. The initializer creates local demonstration credentials in an ignored file. Change the generated credentials before any deployment.

## Test

```bash
pytest -q
```

## Public-repository notice

This repository intentionally excludes all real student data, SQLite databases, credentials, secrets, tokens, and private backups. The included names are synthetic placeholders for local demonstration only.
