"""اختبارات الـ API على قاعدة PostgreSQL مخصصة للاختبار.

تحذير: تحذف الاختبارات كل الجداول، لذلك يجب أن يحتوي اسم القاعدة على "test".
التشغيل:
    TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/expense_test pytest
"""

import os
import sys
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

URL = os.getenv("TEST_DATABASE_URL", "")
if not URL or "test" not in (make_url(URL).database or ""):
    pytest.skip("TEST_DATABASE_URL غير مضبوط على قاعدة اختبار", allow_module_level=True)

os.environ["DATABASE_URL"] = URL
os.environ["SECRET_KEY"] = "test-secret-key-that-is-long-enough-123456"
os.environ["SEED_DEMO"] = "true"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from fastapi.testclient import TestClient  # noqa: E402

from database import Base, engine  # noqa: E402
from main import app, today  # noqa: E402


@pytest.fixture()
def client():
    Base.metadata.drop_all(engine)
    with TestClient(app) as test_client:
        yield test_client


def register(client, email):
    response = client.post(
        "/auth/register", json={"name": "Test User", "email": email, "password": "Passw0rd!"}
    )
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def new_category(client, headers, name, kind="expense", limit=None):
    response = client.post(
        "/categories",
        headers=headers,
        json={"name": name, "type": kind, "monthly_limit": limit},
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


def add(client, headers, category_id, amount, day=None):
    return client.post(
        "/transactions",
        headers=headers,
        json={
            "category_id": category_id,
            "amount": amount,
            "occurred_at": day or today().isoformat(),
        },
    )


def test_demo_login_and_seed(client):
    response = client.post(
        "/auth/login", json={"email": "demo@example.com", "password": "Demo@12345"}
    )
    assert response.status_code == 200
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    summary = client.get("/analytics/summary", headers=headers).json()
    assert summary["total_income"] == 9750
    statuses = {c["name"]: c["status"] for c in summary["categories"]}
    assert statuses["الطعام"] == "warning"
    assert statuses["الفواتير"] == "exceeded"


def test_auth_errors(client):
    register(client, "a@example.com")
    duplicate = client.post(
        "/auth/register",
        json={"name": "Again", "email": "A@example.com", "password": "Passw0rd!"},
    )
    assert duplicate.status_code == 409
    wrong = client.post("/auth/login", json={"email": "a@example.com", "password": "nope"})
    assert wrong.status_code == 401
    assert client.get("/categories").status_code == 401
    assert client.get("/categories", headers={"Authorization": "Bearer x"}).status_code == 401


@pytest.mark.parametrize(
    "amount,percentage,status",
    [
        ("80.00", 80.0, "ok"),
        ("80.01", 80.01, "warning"),
        ("100.00", 100.0, "warning"),
        ("100.01", 100.01, "exceeded"),
    ],
)
def test_alert_boundaries(client, amount, percentage, status):
    headers = register(client, "a@example.com")
    category = new_category(client, headers, "Boundary", limit=100)
    assert add(client, headers, category, amount).status_code == 201
    summary = client.get("/analytics/summary", headers=headers).json()
    usage = next(c for c in summary["categories"] if c["category_id"] == category)
    assert (usage["percentage"], usage["status"]) == (percentage, status)


@pytest.mark.parametrize("amount", [0, -5, "1.001", "abc", None, "NaN", "Infinity"])
def test_invalid_amounts(client, amount):
    headers = register(client, "a@example.com")
    category = new_category(client, headers, "X")
    assert add(client, headers, category, amount).status_code == 422


def test_users_are_isolated(client):
    first = register(client, "a@example.com")
    second = register(client, "b@example.com")
    category = new_category(client, first, "Private")
    transaction = add(client, first, category, 10).json()["id"]
    body = {"category_id": category, "amount": 1, "occurred_at": today().isoformat()}

    assert add(client, second, category, 5).status_code == 404
    assert client.get(f"/transactions/{transaction}", headers=second).status_code == 404
    assert client.put(f"/transactions/{transaction}", headers=second, json=body).status_code == 404
    assert client.delete(f"/transactions/{transaction}", headers=second).status_code == 404
    assert client.delete(f"/categories/{category}", headers=second).status_code == 404
    assert client.get("/transactions", headers=second).json()["total"] == 0


def test_filters_totals_and_crud(client):
    headers = register(client, "a@example.com")
    food = new_category(client, headers, "Food", limit=500)
    pay = new_category(client, headers, "Pay", "income")
    first = add(client, headers, food, "10.10", "2026-01-05").json()["id"]
    add(client, headers, food, "20.20", "2026-02-05")
    add(client, headers, pay, 100, "2026-02-10")

    def listing(**params):
        return client.get("/transactions", headers=headers, params=params).json()

    assert listing()["expense_total"] == 30.3
    assert listing(type="income")["total"] == 1
    assert listing(category_id=food)["total"] == 2
    assert listing(date_from="2026-02-01", date_to="2026-02-05")["total"] == 1
    page = listing(limit=1)
    assert (len(page["items"]), page["total"]) == (1, 3)
    january = client.get("/analytics/summary?month=2026-01", headers=headers).json()
    assert january["total_expense"] == 10.1

    assert client.delete(f"/categories/{food}", headers=headers).status_code == 409
    change_type = client.put(
        f"/categories/{food}", headers=headers, json={"name": "Food", "type": "income"}
    )
    assert change_type.status_code == 409
    updated = client.put(
        f"/transactions/{first}",
        headers=headers,
        json={"category_id": pay, "amount": 7, "occurred_at": "2026-01-05"},
    )
    assert updated.status_code == 200
    assert updated.json()["category"]["type"] == "income"
    assert client.delete(f"/transactions/{first}", headers=headers).status_code == 204


def test_category_rules_and_cors(client):
    headers = register(client, "a@example.com")
    income_limit = client.post(
        "/categories",
        headers=headers,
        json={"name": "Y", "type": "income", "monthly_limit": 5},
    )
    assert income_limit.status_code == 422
    new_category(client, headers, "Dup")
    duplicate = client.post(
        "/categories", headers=headers, json={"name": "Dup", "type": "expense"}
    )
    assert duplicate.status_code == 409
    preflight = client.options(
        "/transactions",
        headers={
            "Origin": "http://localhost:8080",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert preflight.headers["access-control-allow-origin"] == "http://localhost:8080"
