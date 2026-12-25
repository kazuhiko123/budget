import hashlib
import hmac
import os
import secrets
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from book import LAYOUT

ROOT = Path(__file__).resolve().parent


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    key = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 600000)
    return salt + "$" + key.hex()


def matches(password, stored):
    return hmac.compare_digest(password_hash(password, stored.split("$")[0]), stored)


def initialize():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(127831)")
        if not db.execute("SELECT to_regclass('public.families') AS present").fetchone()["present"]:
            db.execute((ROOT / "database" / "schema.sql").read_text(encoding="utf-8"))
        for section in LAYOUT:
            db.execute("INSERT INTO sections(name,income) VALUES(%s,%s) ON CONFLICT DO NOTHING",
                       (section, section == "Доходы"))


def register(db, login, password, invite=""):
    if invite:
        family = db.execute("SELECT id FROM families WHERE invite=%s", (invite,)).fetchone()
        if not family:
            raise ValueError("Неверный код семьи")
    else:
        family = db.execute("INSERT INTO families(name,invite) VALUES(%s,%s) RETURNING id",
                            ("Семья " + login, secrets.token_urlsafe(16))).fetchone()
        db.execute("INSERT INTO accounts(family_id,name) VALUES(%s,'Общий')", (family["id"],))
    user = db.execute("INSERT INTO users(login,password_hash) VALUES(%s,%s) RETURNING id",
                      (login, password_hash(password))).fetchone()
    return db.execute("""INSERT INTO members(family_id,user_id,role)
        VALUES(%s,%s,%s) RETURNING *""",
                      (family["id"], user["id"], "member" if invite else "owner")).fetchone()
