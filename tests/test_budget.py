from datetime import date
from decimal import Decimal
from secrets import token_hex

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import app
from book import money
from db import connect, matches, password_hash
from book import export_book, read_book
from reports import report


def test_comma():
    assert money("13,59") == Decimal("13.59")


def test_precision():
    with pytest.raises(ValueError):
        money("1.234")


def test_zero():
    with pytest.raises(ValueError):
        money("0")


def test_negative():
    with pytest.raises(ValueError):
        money("-1")


def test_nan():
    with pytest.raises(ValueError):
        money("NaN")


def test_password():
    stored = password_hash("example123")
    assert matches("example123", stored)
    assert not matches("example124", stored)


def test_six_months():
    rows = [dict(happened=date(2026, m, 2), amount=Decimal(m * 100),
                 section="Повседневные", category="Продукты") for m in range(1, 8)]
    result = report(rows, date(2026, 7, 1), date(2026, 7, 3))
    assert result["series"][-1]["average"] == 450
    assert result["per_day"] == 350
    assert result["food_left"] == 800
    assert result["history"][0]["rate"] is None


def test_excel_roundtrip():
    item = dict(happened=date.today(), section="Доходы", category="Премия",
                amount=Decimal("10.55"), note="=1+1")
    rows, _ = read_book(export_book([item, item], []))
    assert len(rows) == 2 and rows[0][-1] != rows[1][-1]
    assert rows[0][3:5] == (Decimal("10.55"), "=1+1")


def new_client(code=""):
    client = TestClient(app)
    login = token_hex(8)
    response = client.post("/auth", data=dict(action="register", login=login,
                                               password="example123", invite=code))
    assert response.status_code == 200, response.text
    return client, login


def test_journal():
    client, login = new_client()
    fields = dict(section="Повседневные", category="Продукты", amount="12,25",
                  happened=date.today().isoformat(), note="Рынок")
    assert "Рынок" in client.post("/save", data=fields).text
    assert client.get("/report").status_code == 200
    exported = client.get("/export").content
    imported = client.post("/import", files={"file": ("sample.xlsx", exported)})
    assert "added=0" in str(imported.url)
    with connect() as db:
        row = db.execute("""SELECT j.id,f.invite FROM journal j JOIN families f ON f.id=j.family_id
            WHERE j.login=%s""", (login,)).fetchone()
    key = row["id"]
    guest, _ = new_client(row["invite"])
    assert guest.post(f"/remove/{key}").status_code == 403
    outsider, _ = new_client()
    assert outsider.get(f"/?key={key}").status_code == 404
    assert client.get(f"/?key={key}").status_code == 200
    assert "Магазин" in client.post("/save", data=dict(fields, key=key, note="Магазин")).text
    assert "Магазин" not in client.post(f"/remove/{key}").text
    with connect() as db:
        assert db.execute("SELECT count(*) AS n FROM history WHERE entry_id=%s", (key,)).fetchone()["n"] == 2
        with pytest.raises(psycopg.errors.RaiseException):
            db.execute("UPDATE entries SET amount=8 WHERE id=%s", (key,))
        db.rollback()
