from datetime import date, timedelta
from hashlib import sha256
import secrets
from db import connect, initialize, register
from book import LAYOUT
from reports import month_offset


def seed():
    with connect() as db:
        db.execute("SELECT pg_advisory_xact_lock(908701)")
        if db.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            return
        labels = ["Продукты", "Транспорт", "Кафе", "Аптека", "Связь",
                  "Мебель", "Техника", "Отдых", "Спорт", "Подарки",
                  "Аренда", "Вода", "Свет", "Ремонт", "Интернет",
                  "Зарплата", "Премия", "Подработка", "Проценты", "Возврат"]
        today = date.today()
        for number in range(1, 11):
            owner = register(db, f"demo{number}", "Budget2026")
            family = owner["family_id"]
            invite = db.execute("SELECT invite FROM families WHERE id=%s", (family,)).fetchone()["invite"]
            other = register(db, f"guest{number}", "Budget2026", invite)
            # Пример истёкшего сеанса и партии ранее загруженных расходов.
            db.execute("""INSERT INTO sessions(member_id,token_hash,expires)
                VALUES(%s,%s,now()-interval '1 day')""", (owner["id"], secrets.token_hex(32)))
            digest = sha256(f"demo-{number}-{today}".encode()).hexdigest()
            batch = db.execute("""INSERT INTO imports(member_id,digest)
                VALUES(%s,%s) RETURNING id""", (owner["id"], digest)).fetchone()
            plan = db.execute("""INSERT INTO budgets(family_id,starts,ends)
                VALUES(%s,%s,%s) RETURNING id""", (family, today, today+timedelta(days=29))).fetchone()
            tag = db.execute("""INSERT INTO tags(family_id,name,color)
                VALUES(%s,'Общие','#206453') RETURNING id""", (family,)).fetchone()
            for i, label in enumerate(labels):
                section = list(LAYOUT)[i // 5]
                actor = other if i % 2 else owner
                amount = [190, 2500, 3300, 10000][i // 5] + i*31 + number
                day = month_offset(today.replace(day=1), i % 5 - 4)
                if i == 0:
                    day = month_offset(day, -1)
                day = day.replace(day=min(today.day, 5 + i) if day.month == today.month else 5 + i)
                source = (batch["id"], f"{digest}-{i}") if actor == owner else (None, None)
                key = db.execute("SELECT add_entry(%s,%s,%s,%s,%s,%s,%s,%s) AS id",
                                 (actor["id"], section, label, day, amount, "Пример", *source)).fetchone()["id"]
                db.execute("INSERT INTO entry_tags VALUES(%s,%s)", (key, tag["id"]))
                if i < 15:
                    db.execute("""INSERT INTO limits_by_category(budget_id,category_id,ceiling)
                        SELECT %s,category_id,%s FROM entries WHERE id=%s""", (plan["id"], amount*3, key))
                if i == 10:
                    db.execute("""INSERT INTO recurring(account_id,category_id,next_date,amount)
                        SELECT account_id,category_id,%s,amount FROM entries WHERE id=%s""",
                               (today+timedelta(days=21), key))
                    db.execute("SELECT change_entry(%s,%s,%s,%s,%s,%s,%s)",
                               (owner["id"], key, section, label, day, amount, "Оплачено"))


if __name__ == "__main__":
    initialize()
    seed()
