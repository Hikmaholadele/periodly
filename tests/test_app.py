import os
import tempfile

import pytest


db_file = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
db_file.close()
os.environ["DATABASE_URL"] = "sqlite:///" + db_file.name
os.environ["APP_ENV"] = "testing"
os.environ["SECRET_KEY"] = "test-secret-key"

from app import app as flask_app
from app import calculate_average_cycle, calculate_cycle_length, calculate_period_length, db


@pytest.fixture
def client():
    flask_app.config.update(TESTING=True)
    with flask_app.app_context():
        db.drop_all()
        db.create_all()
    with flask_app.test_client() as test_client:
        yield test_client


def register(client, name="Amina", email="amina@example.com", password="password123"):
    client.get("/register")
    with client.session_transaction() as state:
        token = state["csrf_token"]
    return client.post(
        "/register",
        data={
            "csrf_token": token,
            "name": name,
            "email": email,
            "password": password,
            "confirm_password": password,
        },
        follow_redirects=False,
    )


def login(client, email="amina@example.com", password="password123"):
    client.get("/signin")
    with client.session_transaction() as state:
        token = state["csrf_token"]
    return client.post(
        "/signin",
        data={"csrf_token": token, "email": email, "password": password},
        follow_redirects=False,
    )


def post_period(client, start="2025-01-01", end="2025-01-05", flow="medium", symptoms=None):
    client.get("/log-period")
    with client.session_transaction() as state:
        token = state["csrf_token"]
    data = {
        "csrf_token": token,
        "start_date": start,
        "end_date": end,
        "flow": flow,
        "notes": "Test notes",
    }
    if symptoms:
        data["symptoms"] = symptoms
    return client.post("/log-period", data=data)


def test_health_endpoint(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.get_json()["status"] == "ok"


def test_registration_login_duplicate(client):
    response = register(client)
    assert response.status_code == 302
    assert "/dashboard" in response.location

    duplicate = register(client)
    assert duplicate.status_code == 200
    assert b"already exists" in duplicate.data


def test_invalid_login_and_protected_routes(client):
    response = login(client)
    assert response.status_code == 200
    assert b"Incorrect email" in response.data
    assert client.get("/dashboard").status_code == 302
    assert "/signin" in client.get("/dashboard").location


def test_period_crud_and_notes(client):
    register(client)
    response = post_period(client, symptoms=["cramps", "fatigue"])
    assert response.status_code == 302

    history = client.get("/history")
    assert history.status_code == 200
    assert b"2025" in history.data
    assert b"Test notes" in history.data

    with flask_app.app_context():
        from app import Period
        period_id = Period.query.first().id

    with client.session_transaction() as state:
        token = state["csrf_token"]
    edit = client.post(
        f"/history/{period_id}/edit",
        data={
            "csrf_token": token,
            "start_date": "2025-01-02",
            "end_date": "2025-01-06",
            "flow": "heavy",
            "symptoms": ["bloating"],
            "notes": "Updated",
        },
    )
    assert edit.status_code == 302

    delete = client.post(
        f"/history/{period_id}/delete",
        data={"csrf_token": token},
    )
    assert delete.status_code == 302
    assert client.get("/history").status_code == 200


def test_duplicate_overlap_and_future_validation(client):
    register(client)
    assert post_period(client).status_code == 302
    duplicate = post_period(client)
    assert b"overlaps" in duplicate.data
    assert post_period(client, "2030-01-01", "2030-01-05").status_code == 200


def test_csrf_and_logout(client):
    register(client)
    response = client.post("/log-period", data={"start_date": "2025-01-01"})
    assert response.status_code == 302
    with client.session_transaction() as state:
        token = state["csrf_token"]
    logout_response = client.post("/logout", data={"csrf_token": token})
    assert logout_response.status_code == 302
    assert logout_response.location.endswith("/")


def test_single_period_dashboard_has_insufficient_history(client):
    register(client)
    post_period(client)
    response = client.get("/dashboard")
    assert response.status_code == 200
    assert b"Not enough data" in response.data
    assert b"Next" not in response.data


def test_user_data_isolation(client):
    register(client)
    post_period(client)
    with client.session_transaction() as state:
        state.clear()
        state["csrf_token"] = "second-user-token"

    register(client, name="Zara", email="zara@example.com")
    history = client.get("/history")
    assert b"January 01, 2025" not in history.data


def test_cycle_calculations():
    class Period:
        def __init__(self, start, end=None):
            import datetime
            self.start_date = datetime.date.fromisoformat(start)
            self.end_date = datetime.date.fromisoformat(end) if end else None

    periods = [
        Period("2025-03-01", "2025-03-05"),
        Period("2025-02-01", "2025-02-05"),
        Period("2025-01-04", "2025-01-08"),
    ]
    assert calculate_cycle_length(periods[1], periods[0]) == 28
    assert calculate_average_cycle(periods) == 28
    assert calculate_period_length(periods[0]) == 5


def test_unauthorized_edit_and_delete_are_blocked(client):
    register(client)
    post_period(client)
    with flask_app.app_context():
        from app import Period
        period_id = Period.query.first().id

    with client.session_transaction() as state:
        state.clear()
        state["csrf_token"] = "other-session"
    register(client, name="Zara", email="zara@example.com")
    response = client.get(f"/history/{period_id}/edit")
    assert response.status_code == 302

    with client.session_transaction() as state:
        token = state["csrf_token"]
    delete = client.post(
        f"/history/{period_id}/delete",
        data={"csrf_token": token},
    )
    assert delete.status_code == 302


def test_notes_without_symptoms_are_visible(client):
    register(client)
    with client.session_transaction() as state:
        token = state["csrf_token"]
    response = client.post(
        "/log-period",
        data={
            "csrf_token": token,
            "start_date": "2025-01-01",
            "end_date": "2025-01-05",
            "flow": "light",
            "notes": "A private note",
        },
    )
    assert response.status_code == 302
    history = client.get("/history")
    assert b"A private note" in history.data
