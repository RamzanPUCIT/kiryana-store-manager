"""End-to-end API tests on a throwaway database (LLM in mock mode, no network)."""

import os
import time

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("KIRYANA_DB", str(tmp_path / "test.db"))
    monkeypatch.setenv("RECEIPTS_DIR", str(tmp_path / "receipts"))
    monkeypatch.setenv("REPORTS_DIR", str(tmp_path / "reports"))
    monkeypatch.setenv("JWT_SECRET", "test-secret-that-is-long-enough-for-hs256")
    monkeypatch.setenv("OWNER_USERNAME", "owner")
    monkeypatch.setenv("OWNER_PASSWORD", "pass1234")
    monkeypatch.setenv("DISABLE_SCHEDULER", "1")
    monkeypatch.setenv("LLM_MODE", "mock")
    import seed
    from app.main import app

    seed.main()
    with TestClient(app) as c:
        token = c.post("/auth/login", json={"username": "owner", "password": "pass1234"}).json()["access_token"]
        c.headers["Authorization"] = f"Bearer {token}"
        yield c


def test_auth_guards_every_shop_route(client):
    anon = TestClient(client.app)
    assert anon.get("/health").status_code == 200
    assert anon.get("/products").status_code == 401
    assert anon.get("/products", headers={"Authorization": "Bearer nope"}).json() == {"error": "Invalid or expired token"}
    assert anon.post("/auth/login", json={"username": "owner", "password": "wrong"}).status_code == 401


def test_product_crud_and_validation(client):
    r = client.post("/products", json={"name": "Biscuits", "urdu_name": "بسکٹ", "price": 50, "stock": 20, "min_stock": 5})
    assert r.status_code == 201
    pid = r.json()["id"]
    assert client.put(f"/products/{pid}", json={"name": "Biscuits", "price": 55, "stock": 20}).json()["price"] == 55
    assert client.post("/products", json={"name": "", "price": -1}).status_code == 400
    assert client.get("/products/9999").status_code == 404
    assert client.delete(f"/products/{pid}").status_code == 204


def test_cash_sale_reduces_stock_and_renders_receipt(client):
    before = client.get("/products/1").json()["stock"]
    r = client.post("/sales", json={"items": [{"product_id": 1, "qty": 2}, {"product_id": 10, "qty": 3}]})
    assert r.status_code == 201
    sale = r.json()
    assert sale["total"] == 2 * 160 + 3 * 120
    assert client.get("/products/1").json()["stock"] == before - 2
    receipt = client.get(sale["receipt_url"])  # TestClient runs background tasks before returning
    assert receipt.status_code == 200 and receipt.headers["content-type"] == "application/pdf"
    assert receipt.content[:4] == b"%PDF"


def test_oversell_is_rejected_and_nothing_changes(client):
    stock = client.get("/products/8").json()["stock"]  # milk: 3 in stock
    r = client.post("/sales", json={"items": [{"product_id": 1, "qty": 1}, {"product_id": 8, "qty": 5}]})
    assert r.status_code == 409 and r.json()["available"] == stock
    assert client.get("/products/8").json()["stock"] == stock
    assert client.get("/products/1").json()["stock"] == 48  # the whole sale rolled back


def test_udhaar_khata(client):
    assert client.post("/sales", json={"items": [{"product_id": 2, "qty": 1}], "payment": "udhaar"}).status_code == 400
    cid = client.post("/customers", json={"name": "Test Customer"}).json()["id"]
    client.post("/sales", json={"items": [{"product_id": 2, "qty": 5}], "payment": "udhaar", "customer_id": cid})
    assert client.get(f"/customers/{cid}/khata").json()["balance"] == 600
    assert client.post(f"/customers/{cid}/payments", json={"amount": 700}).status_code == 400  # more than owed
    assert client.post(f"/customers/{cid}/payments", json={"amount": 250}).json()["balance"] == 350
    kinds = [e["kind"] for e in client.get(f"/customers/{cid}/khata").json()["entries"]]
    assert kinds == ["sale", "payment"]


def test_daily_report_is_cached_until_data_changes(client):
    client.post("/sales", json={"items": [{"product_id": 3, "qty": 1}]})
    first = client.get("/reports/daily")
    assert first.status_code == 200 and first.headers["X-Cache"] == "MISS" and first.content[:4] == b"%PDF"
    assert client.get("/reports/daily").headers["X-Cache"] == "HIT"
    client.post("/sales", json={"items": [{"product_id": 3, "qty": 1}]})
    assert client.get("/reports/daily").headers["X-Cache"] == "MISS"
    s = client.get("/reports/daily/summary").json()
    assert s["sales"] == 2 and s["total"] == 1120
    assert any(i["name"].startswith("Banaspati") for i in s["low_stock"])
    assert client.get("/reports/daily?day=02-12-2026").status_code == 400


def test_nightly_cron_job_writes_report_and_log(client):
    from app import reports

    reports.nightly_report()
    job = client.get("/reports/jobs").json()[0]
    assert job["job"] == "nightly-report" and job["status"] == "done"


def test_ai_order_entry_matches_catalog_and_logs_cost(client):
    r = client.post("/ai/parse-order", json={"text": "2 kilo cheeni, do surf, ek desi ghee, 1 jalebi"})
    assert r.status_code == 200
    body = r.json()
    got = {i["name"]: i["qty"] for i in body["items"]}
    assert got == {"Sugar (cheeni)": 2, "Surf 1kg": 2, "Banaspati ghee 1kg": 1}
    assert body["unmatched"] == ["jalebi"]
    assert body["total"] == 2 * 160 + 2 * 450 + 590
    assert client.get("/ai/usage").json()["totals"]["calls"] == 1
    assert client.post("/ai/parse-order", json={"text": "x" * 600}).status_code == 400
