# Periodly

Periodly is a Flask menstrual cycle tracker for securely logging period history, symptoms and personal notes. It provides clearly labeled estimates for cycle length, period duration, the next period, ovulation and the fertile window.

> Periodly is a personal tracking tool. Predictions are estimates, not guaranteed dates, and are not suitable for contraception or medical diagnosis.

## Features

- Registration, sign-in, sign-out and password hashing
- Session authentication with CSRF protection
- Per-user period history and protected edit/delete routes
- Period dates, flow level, symptoms and personal notes
- Duplicate and overlapping period validation
- Estimated cycle and period averages
- Dashboard, monthly calendar and recent history
- Responsive UI and health-check endpoint
- SQLite locally and PostgreSQL in production

## Technology

- Python and Flask
- Flask-SQLAlchemy
- SQLite or PostgreSQL
- Werkzeug password hashing
- Gunicorn
- HTML, CSS and vanilla JavaScript

## Project structure

```text
app.py                 Flask application, models and routes
templates/             Jinja templates
static/css/style.css   Shared responsive design system
static/js/app.js       Navigation and browser interactions
tests/                 Automated pytest suite
requirements.txt       Python dependencies
.env.example           Example environment variables
Procfile               Production startup command
```

## Local installation

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
flask --app app run --debug
```

Open `http://127.0.0.1:5000`.

Set a secret explicitly when starting a shell that does not load `.env`:

```bash
export SECRET_KEY="$(python3 -c 'import secrets; print(secrets.token_hex(32))')"
export DATABASE_URL="sqlite:///periods.db"
python3 app.py
```

## Environment variables

| Variable | Required | Description |
| --- | --- | --- |
| `SECRET_KEY` | Production | Random string used to protect sessions and CSRF tokens |
| `DATABASE_URL` | Recommended | SQLAlchemy database URL |
| `APP_ENV` | Optional | Set to `production` outside development |
| `PORT` | Hosting | Port supplied by the WSGI host |

PostgreSQL example:

```text
DATABASE_URL=postgresql://USER:PASSWORD@HOST:5432/periodly
APP_ENV=production
SECRET_KEY=<long-random-value>
```

Heroku-style `postgres://` URLs are normalized to `postgresql://`.

## Testing

```bash
pytest -q
```

The suite uses a temporary SQLite database and covers authentication, protected routes, period CRUD, overlap prevention, calculations and user isolation.

## Production deployment

Periodly is suitable for conventional Python hosts such as Render, Railway or a VM. Use persistent managed PostgreSQL rather than SQLite on ephemeral storage.

Start command:

```bash
gunicorn --bind 0.0.0.0:$PORT app:app
```

Before deployment:

1. Set `APP_ENV=production`.
2. Set a strong `SECRET_KEY`.
3. Set `DATABASE_URL` to persistent PostgreSQL.
4. Terminate TLS at the host and keep session cookies secure.
5. Deploy with the `Procfile` command.
6. Verify `/health`.
