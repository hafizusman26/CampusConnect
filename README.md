# CampusConnect

CampusConnect is a responsive lost-and-found system for university campuses.
Students can report belongings, search records, review explainable match
suggestions, confirm matches, and mark items as returned.

## Technology

- HTML and CSS for the responsive interface
- JavaScript for client-side interactions
- Python Flask for the REST API
- SQLite for durable report storage
- Pytest for backend verification

## Features

- Create, edit, and delete lost/found reports
- Server-side and browser-side validation
- Search and category, type, and status filters
- Explainable matching suggestions
- Confirmed and returned item workflows
- Live statistics
- Accessible keyboard navigation
- Responsive mobile layout and styled dialogs
- Floating CampusConnect chatbot with safe local fallback answers
- Optional OpenAI Responses API integration
- Live student dashboard with reports, matches, filters and recovery pipeline
- Student registration, login, secure password hashing and report ownership
- Public/private reports with owner-only editing and matching confirmation
- Validated PNG/JPEG/WebP uploads with perceptual image-assisted matching
- In-app match notifications and optional SMTP email delivery
- Protected administrator dashboard for users, roles, reports and statistics

## Start on Windows

Python 3 must be installed and available as `python`.

```powershell
.\run.ps1
```

Then open <http://127.0.0.1:5000>. Do not open `index.html` directly because
the frontend now communicates with the Flask API.

The signed-in student dashboard is available at <http://127.0.0.1:5000/dashboard>.

## Phase 2 configuration

Copy the values from `.env.example` into environment variables before launching.
Use a long random `CAMPUSCONNECT_SECRET_KEY`. To create the first administrator,
set `CAMPUSCONNECT_ADMIN_EMAIL` to that person's email before they register. The
admin dashboard is then available at <http://127.0.0.1:5000/admin>.

Email is optional. In-app notifications always work; configure the `SMTP_*`
variables only if the campus has an SMTP account.

## Optional AI chatbot

The chatbot works without external services using built-in CampusConnect help
answers. To enable AI responses, set these environment variables before starting:

```powershell
$env:OPENAI_API_KEY="your-api-key"
$env:OPENAI_MODEL="gpt-5.6-terra"
.\run.ps1
```

Never put an API key in `script.js`, `index.html`, Git, or screenshots.

## Manual setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## Run tests

```powershell
.\.venv\Scripts\python.exe -m pytest -q
```

## Matching score

- Same category: 40 points
- Similar item name: 30 points
- Similar location: 20 points
- Dates within seven days: 10 points
- Visually similar uploaded images: up to 20 bonus points (score capped at 100)

A suggestion appears at 50 points or higher. The backend validates matching and
status changes so browser manipulation cannot bypass the workflow rules.

## Project structure

```text
CampusConnect/
├── app.py
├── index.html
├── style.css
├── script.js
├── requirements.txt
├── run.ps1
├── render.yaml
├── tests/
│   └── test_app.py
└── instance/              # generated SQLite database (ignored by Git)
```

## Deployment

`render.yaml` contains a Render service configuration with a persistent disk
for SQLite. Connect the repository to Render and create a Blueprint to deploy
it. For higher traffic, migrate SQLite to managed PostgreSQL.

## Future enhancements

- Managed PostgreSQL for multi-campus scale
- Moderated messaging between item owners
- Cloud object storage and a trained visual-embedding model
