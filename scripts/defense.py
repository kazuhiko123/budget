from db import ROOT, connect


def demonstrate():
    sql = (ROOT / "database" / "demo.sql").read_text(encoding="utf-8")
    count_sql = "SELECT count(*) AS total FROM journal"
    with connect() as db:
        db.autocommit = True  # BEGIN и ROLLBACK находятся в самом demo.sql.
        before = db.execute(count_sql).fetchone()["total"]
        notices = []
        db.add_notice_handler(lambda diag: notices.append(diag.message_primary))
        history = []
        cursor = db.execute(sql)
        while True:
            if cursor.description and cursor.description[0].name == "entry_id":
                history = cursor.fetchall()
            if not cursor.nextset():
                break
        if cursor.statusmessage != "ROLLBACK":
            raise RuntimeError("Проверьте завершающую команду в demo.sql")
        after = db.execute(count_sql).fetchone()["total"]

    if len(history) != 2 or before != after:
        raise RuntimeError("Проверка количества событий или записей журнала не прошла")
    print("\nPostgreSQL  /  database/demo.sql")
    print("История покупки до отката, по времени события")
    # В SQL события отсортированы от последнего к первому.
    for row in reversed(history):
        state = "удаление" if row["deleted_at"] else "правка"
        print(f"  №{row['entry_id']}  {state}: {row['old_amount']} → {row['new_amount']}"
              f"    deleted_at = {row['deleted_at'] or 'NULL'}")
    print("\nСообщения PostgreSQL")
    for message in notices:
        print("  " + message)
    print(f"\nЖурнал: до проверки {before}  |  после ROLLBACK {after}\n", flush=True)
