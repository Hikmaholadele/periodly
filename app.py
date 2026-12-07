import calendar
import os
import secrets
from datetime import date, timedelta
from functools import wraps
from hmac import compare_digest

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from flask_sqlalchemy import SQLAlchemy
from dotenv import load_dotenv
from sqlalchemy import inspect, text
from werkzeug.security import check_password_hash, generate_password_hash


app = Flask(__name__)

load_dotenv()
environment = os.environ.get("APP_ENV", os.environ.get("FLASK_ENV", "production")).lower()
secret_key = os.environ.get("SECRET_KEY")
if not secret_key:
    if environment not in {"development", "dev", "testing", "test"}:
        raise RuntimeError("SECRET_KEY must be set for non-development environments")
    secret_key = "development-only-change-me"

app.config.update(
    SECRET_KEY=secret_key,
    SQLALCHEMY_TRACK_MODIFICATIONS=False,
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=environment not in {"development", "dev", "testing", "test"},
    PERMANENT_SESSION_LIFETIME=timedelta(days=14),
)

database_url = os.environ.get("DATABASE_URL")
if not database_url:
    database_path = os.environ.get("DATABASE")
    if database_path:
        if database_path.startswith("sqlite"):
            database_url = database_path
        else:
            database_url = f"sqlite:///{os.path.abspath(database_path)}"
    else:
        database_url = "sqlite:///" + os.path.abspath(
            os.path.join(os.path.dirname(__file__), "periods.db")
        )

if database_url.startswith("postgres://"):
    database_url = database_url.replace("postgres://", "postgresql://", 1)
app.config["SQLALCHEMY_DATABASE_URI"] = database_url

db = SQLAlchemy(app)

FLOW_LEVELS = ["spotting", "light", "medium", "heavy"]
SYMPTOMS = [
    "cramps",
    "headache",
    "headaches",
    "bloating",
    "fatigue",
    "mood swings",
    "mood changes",
    "tender breasts",
    "breast tenderness",
    "acne",
    "backache",
    "other",
]
DEFAULT_CYCLE_LENGTH = 28
DEFAULT_PERIOD_LENGTH = 5


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    periods = db.relationship("Period", back_populates="user", cascade="all, delete-orphan")


class Period(db.Model):
    __tablename__ = "periods"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date)
    flow = db.Column(db.String(20), nullable=False)
    symptoms = db.Column(db.Text)
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())

    user = db.relationship("User", back_populates="periods")


class UserSettings(db.Model):
    __tablename__ = "user_settings"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True)
    average_cycle_length = db.Column(db.Integer, default=28)
    average_period_length = db.Column(db.Integer, default=5)
    updated_at = db.Column(db.DateTime, nullable=False, server_default=db.func.current_timestamp())


def init_db():
    db.create_all()

    # SQLite and older local databases may predate the notes field.
    inspector = inspect(db.engine)
    if "periods" in inspector.get_table_names():
        period_columns = {column["name"] for column in inspector.get_columns("periods")}
        if "notes" not in period_columns:
            if db.engine.dialect.name == "sqlite":
                db.session.execute(text("ALTER TABLE periods ADD COLUMN notes TEXT"))
                db.session.commit()
            elif db.engine.dialect.name == "postgresql":
                db.session.execute(text("ALTER TABLE periods ADD COLUMN IF NOT EXISTS notes TEXT"))
                db.session.commit()


with app.app_context():
    init_db()


@app.before_request
def csrf_protect():
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)

    if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
        token = request.form.get("csrf_token", "")
        if not token or not compare_digest(token, session["csrf_token"]):
            flash("Your session expired or could not be verified. Please try again.", "error")
            return redirect(request.referrer or url_for("landing"))


@app.context_processor
def inject_csrf_token():
    return {"csrf_token": session.get("csrf_token", "")}


def login_required(view):
    @wraps(view)
    def wrapped_view(**kwargs):
        if "user_id" not in session:
            flash("Please sign in to continue.", "error")
            return redirect(url_for("signin"))
        user = db.session.get(User, session["user_id"])
        if user is None:
            session.clear()
            flash("Please sign in again.", "error")
            return redirect(url_for("signin"))
        return view(**kwargs)

    return wrapped_view


def get_current_user():
    user_id = session.get("user_id")
    return db.session.get(User, user_id) if user_id else None


def calculate_cycle_length(previous_period, current_period):
    if not previous_period or not current_period:
        return None

    previous_start = previous_period["start_date"] if isinstance(previous_period, dict) else previous_period.start_date
    current_start = current_period["start_date"] if isinstance(current_period, dict) else current_period.start_date
    if isinstance(previous_start, str):
        previous_start = date.fromisoformat(previous_start)
    if isinstance(current_start, str):
        current_start = date.fromisoformat(current_start)
    return (current_start - previous_start).days


def calculate_average_cycle(periods):
    if len(periods) < 2:
        return DEFAULT_CYCLE_LENGTH

    ordered = sorted(periods, key=lambda period: period["start_date"] if isinstance(period, dict) else period.start_date)
    lengths = []
    for previous, current in zip(ordered, ordered[1:]):
        length = calculate_cycle_length(previous, current)
        if length and 15 <= length <= 60:
            lengths.append(length)
    return round(sum(lengths) / len(lengths)) if lengths else DEFAULT_CYCLE_LENGTH


def calculate_estimated_cycle(periods):
    ordered = sorted(
        periods,
        key=lambda period: period["start_date"] if isinstance(period, dict) else period.start_date,
    )
    lengths = []
    for previous, current in zip(ordered, ordered[1:]):
        length = calculate_cycle_length(previous, current)
        if length and 15 <= length <= 60:
            lengths.append(length)
    return round(sum(lengths) / len(lengths)) if lengths else None


def calculate_period_length(period):
    if not period:
        return None
    start = period["start_date"] if isinstance(period, dict) else period.start_date
    end = period["end_date"] if isinstance(period, dict) else period.end_date
    if isinstance(start, str):
        start = date.fromisoformat(start)
    if isinstance(end, str):
        end = date.fromisoformat(end)
    if not end:
        return None
    return (end - start).days + 1


def calculate_average_period_length(periods):
    lengths = [
        length
        for length in (calculate_period_length(period) for period in periods)
        if length and 1 <= length <= 15
    ]
    return round(sum(lengths) / len(lengths)) if lengths else None


def predict_next_period(last_period, average_cycle_length):
    if not last_period or not average_cycle_length:
        return None
    start = last_period["start_date"] if isinstance(last_period, dict) else last_period.start_date
    if isinstance(start, str):
        start = date.fromisoformat(start)
    return start + timedelta(days=average_cycle_length)


def calculate_cycle_day(last_period):
    if not last_period:
        return None
    start = last_period["start_date"] if isinstance(last_period, dict) else last_period.start_date
    if isinstance(start, str):
        start = date.fromisoformat(start)
    if date.today() < start:
        return None
    return (date.today() - start).days + 1


def parse_period_dates(start_value, end_value):
    if not start_value:
        return None, None, "Please select the first day of your period."
    try:
        start = date.fromisoformat(start_value)
        end = date.fromisoformat(end_value) if end_value else None
    except ValueError:
        return None, None, "Please enter valid dates."
    if start > date.today():
        return None, None, "The start date cannot be in the future."
    if end:
        if end > date.today():
            return None, None, "The end date cannot be in the future."
        if end < start:
            return None, None, "The end date cannot be before the start date."
    return start, end, None


def validate_period_overlap(user_id, start, end, excluded_id=None):
    new_end = end or date.max
    query = Period.query.filter_by(user_id=user_id)
    if excluded_id:
        query = query.filter(Period.id != excluded_id)
    for existing in query.all():
        existing_end = existing.end_date or date.today()
        if start <= existing_end and existing.start_date <= new_end:
            return "This period overlaps or duplicates another record. Please review your dates."
    return None


@app.get("/health")
def health():
    return {"status": "ok"}, 200


@app.route("/")
def landing():
    if session.get("user_id"):
        return redirect(url_for("dashboard"))
    return render_template("landing.html")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if not name or len(name) > 120:
            flash("Please enter a name between 1 and 120 characters.", "error")
            return render_template("register.html")
        if not email or "@" not in email or len(email) > 255:
            flash("Please enter a valid email address.", "error")
            return render_template("register.html")
        if len(password) < 8 or len(password) > 128:
            flash("Password must be between 8 and 128 characters.", "error")
            return render_template("register.html")
        if password != confirm_password:
            flash("Passwords do not match.", "error")
            return render_template("register.html")
        if User.query.filter_by(email=email).first():
            flash("An account with this email already exists.", "error")
            return render_template("register.html")

        user = User(name=name, email=email, password_hash=generate_password_hash(password))
        db.session.add(user)
        db.session.flush()
        db.session.add(UserSettings(user_id=user.id))
        db.session.commit()

        session.clear()
        session["user_id"] = user.id
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        flash("Your account has been created successfully!", "success")
        return redirect(url_for("dashboard"))
    return render_template("register.html")


@app.route("/signin", methods=["GET", "POST"])
def signin():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        if not email or not password:
            flash("Please enter your email and password.", "error")
            return render_template("signin.html")
        user = User.query.filter_by(email=email).first()
        if user is None or not check_password_hash(user.password_hash, password):
            flash("Incorrect email or password.", "error")
            return render_template("signin.html")
        session.clear()
        session["user_id"] = user.id
        session["csrf_token"] = secrets.token_urlsafe(32)
        session.permanent = True
        flash(f"Welcome back, {user.name}!", "success")
        return redirect(url_for("dashboard"))
    return render_template("signin.html")


@app.post("/logout")
@login_required
def logout():
    session.clear()
    flash("You have been signed out.", "success")
    return redirect(url_for("landing"))


@app.route("/dashboard")
@login_required
def dashboard():
    user = get_current_user()
    periods = Period.query.filter_by(user_id=user.id).order_by(Period.start_date.desc(), Period.id.desc()).all()

    average_cycle_length = calculate_estimated_cycle(periods)
    average_period_length = calculate_average_period_length(periods)
    last_period = periods[0] if periods else None
    next_period = predict_next_period(last_period, average_cycle_length)
    cycle_day = calculate_cycle_day(last_period)

    days_until_next_period = (next_period - date.today()).days if next_period else None
    ovulation_date = next_period - timedelta(days=14) if next_period else None
    fertile_start = ovulation_date - timedelta(days=5) if ovulation_date else None
    fertile_end = ovulation_date if ovulation_date else None

    today = date.today()
    month_calendar = calendar.monthcalendar(today.year, today.month)
    period_dates = set()
    fertile_dates = set()
    for period in periods:
        end = period.end_date or period.start_date
        current = period.start_date
        while current <= end:
            if current.year == today.year and current.month == today.month:
                period_dates.add(current.day)
            current += timedelta(days=1)
    if fertile_start and fertile_end:
        current = fertile_start
        while current <= fertile_end:
            if current.year == today.year and current.month == today.month:
                fertile_dates.add(current.day)
            current += timedelta(days=1)
    ovulation_day = ovulation_date.day if ovulation_date and ovulation_date.year == today.year and ovulation_date.month == today.month else None

    return render_template(
        "dashboard.html",
        user=user,
        periods=periods,
        last_period=last_period,
        next_period=next_period,
        cycle_day=cycle_day,
        average_cycle_length=average_cycle_length,
        average_period_length=average_period_length,
        days_until_next_period=days_until_next_period,
        ovulation_date=ovulation_date,
        fertile_start=fertile_start,
        fertile_end=fertile_end,
        month_calendar=month_calendar,
        current_month_name=calendar.month_name[today.month],
        current_year=today.year,
        current_day=today.day,
        recent_periods=periods[:3],
        period_dates=period_dates,
        fertile_dates=fertile_dates,
        ovulation_day=ovulation_day,
    )


@app.route("/log-period", methods=["GET", "POST"])
@login_required
def log_period():
    if request.method == "POST":
        start, end, error = parse_period_dates(
            request.form.get("start_date", "").strip(),
            request.form.get("end_date", "").strip(),
        )
        if error:
            flash(error, "error")
            return render_template("log_period.html", flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)

        flow = request.form.get("flow", "").strip().lower()
        selected_symptoms = request.form.getlist("symptoms")
        notes = request.form.get("notes", "").strip()
        if flow not in FLOW_LEVELS:
            flash("Please select your flow level.", "error")
            return render_template("log_period.html", flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)
        if any(symptom not in SYMPTOMS for symptom in selected_symptoms):
            flash("Please select valid symptoms.", "error")
            return render_template("log_period.html", flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)
        if len(notes) > 1000:
            flash("Personal notes must be 1000 characters or fewer.", "error")
            return render_template("log_period.html", flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)

        overlap_error = validate_period_overlap(session["user_id"], start, end)
        if overlap_error:
            flash(overlap_error, "error")
            return render_template("log_period.html", flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)

        period = Period(
            user_id=session["user_id"],
            start_date=start,
            end_date=end,
            flow=flow,
            symptoms=", ".join(selected_symptoms),
            notes=notes or None,
        )
        db.session.add(period)
        db.session.commit()
        flash("Your period has been logged successfully.", "success")
        return redirect(url_for("dashboard"))

    return render_template("log_period.html", flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)


@app.route("/history")
@login_required
def history():
    user = get_current_user()
    periods = Period.query.filter_by(user_id=user.id).order_by(Period.start_date.desc(), Period.id.desc()).all()
    return render_template(
        "history.html",
        user=user,
        history_periods=periods,
        average_cycle_length=calculate_estimated_cycle(periods),
        average_period_length=calculate_average_period_length(periods),
    )


@app.route("/history/<int:period_id>/edit", methods=["GET", "POST"])
@login_required
def edit_period(period_id):
    period = Period.query.filter_by(id=period_id, user_id=session["user_id"]).first()
    if period is None:
        flash("Period record not found.", "error")
        return redirect(url_for("history"))

    if request.method == "POST":
        start, end, error = parse_period_dates(
            request.form.get("start_date", "").strip(),
            request.form.get("end_date", "").strip(),
        )
        if error:
            flash(error, "error")
        else:
            flow = request.form.get("flow", "").strip().lower()
            selected_symptoms = request.form.getlist("symptoms")
            notes = request.form.get("notes", "").strip()
            if flow not in FLOW_LEVELS:
                flash("Please select a valid flow level.", "error")
            elif any(symptom not in SYMPTOMS for symptom in selected_symptoms):
                flash("Please select valid symptoms.", "error")
            elif len(notes) > 1000:
                flash("Personal notes must be 1000 characters or fewer.", "error")
            else:
                overlap_error = validate_period_overlap(session["user_id"], start, end, period.id)
                if overlap_error:
                    flash(overlap_error, "error")
                else:
                    period.start_date = start
                    period.end_date = end
                    period.flow = flow
                    period.symptoms = ", ".join(selected_symptoms)
                    period.notes = notes or None
                    db.session.commit()
                    flash("Period record updated successfully.", "success")
                    return redirect(url_for("history"))
    return render_template("edit_period.html", period=period, flow_levels=FLOW_LEVELS, symptoms=SYMPTOMS)


@app.post("/history/<int:period_id>/delete")
@login_required
def delete_period(period_id):
    period = Period.query.filter_by(id=period_id, user_id=session["user_id"]).first()
    if period is None:
        flash("Period record not found.", "error")
    else:
        db.session.delete(period)
        db.session.commit()
        flash("Period record deleted.", "success")
    return redirect(url_for("history"))


@app.errorhandler(404)
def not_found(error):
    return render_template("404.html"), 404


@app.errorhandler(500)
def server_error(error):
    db.session.rollback()
    app.logger.exception("Unhandled server error")
    return render_template("500.html"), 500


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "5000")), debug=environment == "development")
