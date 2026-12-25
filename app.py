import secrets
from datetime import date
from hashlib import sha256
from urllib.parse import urlencode

import psycopg
from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.middleware.trustedhost import TrustedHostMiddleware

from book import LAYOUT, money, read_book, save_book, export_book
from reports import report
from db import ROOT, connect, matches, register

app = FastAPI(title="Семейный бюджет")
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "testserver"])
app.mount("/static", StaticFiles(directory=ROOT / "static"))
pages = Jinja2Templates(directory=ROOT / "templates")
pages.env.filters["rub"] = lambda value: f"{value:,.2f}".replace(",", " ").replace(".", ",")


def database():
    with connect() as db:
        yield db


def digest(token):
    return sha256(token.encode()).hexdigest()


def current(request: Request, db=Depends(database)):
    token = request.cookies.get("sid", "")
    return db.execute("""SELECT m.*,f.invite FROM sessions s JOIN public_members m ON m.id=s.member_id
        JOIN families f ON f.id=m.family_id WHERE s.token_hash=%s AND s.expires>now()""",
                      (digest(token),)).fetchone()


def member(user=Depends(current)):
    if not user:
        raise HTTPException(401, "Войдите в приложение")
    return user


def owner(user=Depends(member)):
    if user["role"] != "owner":
        raise HTTPException(403, "Импорт доступен владельцу семьи")
    return user


def back(**query):
    return RedirectResponse("/?" + urlencode(query), status_code=303)


@app.exception_handler(HTTPException)
@app.exception_handler(RequestValidationError)
@app.exception_handler(ValueError)
@app.exception_handler(psycopg.Error)
async def error(request, exc):
    message = "Проверьте заполнение полей"
    if isinstance(exc, HTTPException):
        message = exc.detail
    elif isinstance(exc, ValueError):
        message = str(exc)
    elif isinstance(exc, psycopg.errors.UniqueViolation):
        message = "Логин занят"
    elif isinstance(exc, psycopg.errors.RaiseException):
        message = exc.diag.message_primary
    elif isinstance(exc, psycopg.Error):
        message = "База данных отклонила операцию"
    return pages.TemplateResponse(request, "error.html", {"message": message},
                                  status_code=getattr(exc, "status_code", 400))


@app.post("/auth")
def auth(action: str = Form(), login: str = Form(), password: str = Form(),
         invite: str = Form(""), db=Depends(database)):
    login = login.strip().lower()
    if not 3 <= len(login) <= 40 or not 8 <= len(password) <= 128 or len(invite) > 64:
        raise ValueError("Логин от 3 до 40 символов, пароль от 8 до 128")
    if action == "register":
        user = register(db, login, password, invite.strip())
    elif action == "login":
        user = db.execute("""SELECT m.id,u.password_hash FROM users u JOIN members m ON m.user_id=u.id
            WHERE u.login=%s""", (login,)).fetchone()
        if not user or not matches(password, user["password_hash"]):
            raise HTTPException(401, "Неверный логин или пароль")
    else:
        raise ValueError("Неизвестное действие")
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires<=now()")
    db.execute("INSERT INTO sessions(member_id,token_hash,expires) VALUES(%s,%s,now()+interval '30 days')",
               (user["id"], digest(token)))
    response = back()
    response.set_cookie("sid", token, max_age=2592000, httponly=True, samesite="strict")
    return response


@app.post("/exit")
def logout(request: Request, db=Depends(database)):
    db.execute("DELETE FROM sessions WHERE token_hash=%s", (digest(request.cookies.get("sid", "")),))
    response = back()
    response.delete_cookie("sid")
    return response


def entry(db, user, key, writing=False):
    row = db.execute("SELECT * FROM journal WHERE family_id=%s AND id=%s",
                     (user["family_id"], key)).fetchone()
    if not row:
        raise HTTPException(404, "Операция не найдена")
    if writing and user["role"] != "owner" and row["member_id"] != user["id"]:
        raise HTTPException(403, "Можно изменять только свои записи")
    return row


@app.get("/")
def home(request: Request, month: str = "", key: int = 0, saved: bool = False,
         added: int | None = None, user=Depends(current), db=Depends(database)):
    if not user:
        return pages.TemplateResponse(request, "login.html")
    family = user["family_id"]
    selected = entry(db, user, key) if key else None
    months = db.execute("SELECT DISTINCT month FROM monthly WHERE family_id=%s ORDER BY month DESC",
                        (family,)).fetchall()
    today = date.today()
    start = parse_month(month) if month else (
        months[0]["month"] if months else today.replace(day=1))
    totals = db.execute("SELECT * FROM monthly WHERE family_id=%s AND month=%s", (family, start)).fetchall()
    amounts = {row["section"]: row["total"] for row in totals}
    income = amounts.get("Доходы", 0)
    cost = sum(amounts.values()) - income
    rows = db.execute("""SELECT * FROM cashflow WHERE family_id=%s AND month=%s
        ORDER BY happened DESC,id DESC""", (family, start)).fetchall()
    return pages.TemplateResponse(request, "index.html", dict(
        user=user, months=months, month=start.isoformat()[:7], rows=rows, selected=selected,
        income=income, cost=cost, amounts=amounts, sections=list(LAYOUT), today=today,
        saved=saved, added=added))


def parse_month(value):
    try:
        start = date.fromisoformat(value + "-01")
        if not 1900 <= start.year <= 9999 or start.isoformat()[:7] != value:
            raise ValueError
        return start
    except ValueError:
        raise ValueError("Выберите месяц начиная с 1900 года") from None


def family_records(db, user):
    return db.execute("""SELECT happened,section,category,amount,note FROM journal
        WHERE family_id=%s ORDER BY happened,id""", (user["family_id"],)).fetchall()


@app.get("/report")
def analytics(request: Request, month: str = "", user=Depends(member), db=Depends(database)):
    records = family_records(db, user)
    latest = records[-1]["happened"] if records else date.today()
    start = parse_month(month) if month else latest.replace(day=1)
    context = report(records, start, date.today())
    context.update(user=user, start=start, month=start.isoformat()[:7])
    return pages.TemplateResponse(request, "report.html", context)


@app.get("/export")
def download(user=Depends(member), db=Depends(database)):
    records = family_records(db, user)
    labels = db.execute("""SELECT s.name AS section,c.name FROM categories c
        JOIN sections s ON c.section_id=s.id WHERE c.family_id=%s""", (user["family_id"],))
    return Response(export_book(records, labels),
                    media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": 'attachment; filename="budget.xlsx"',
                             "Cache-Control": "no-store"})


@app.get("/categories")
def categories(section: str, user=Depends(member), db=Depends(database)):
    if section not in LAYOUT:
        raise ValueError("Выберите раздел")
    return [r["name"] for r in db.execute("""SELECT c.name FROM categories c
        JOIN sections s ON s.id=c.section_id WHERE c.family_id=%s AND s.name=%s ORDER BY c.name""",
                                          (user["family_id"], section))]


@app.post("/save")
def save(happened: date = Form(), section: str = Form(), category: str = Form(),
         amount: str = Form(), note: str = Form(""), key: int = Form(0),
         user=Depends(member), db=Depends(database)):
    if happened.year < 1900 or section not in LAYOUT or not 1 <= len(category.strip()) <= 100 or len(note) > 500:
        raise ValueError("Проверьте раздел, категорию и комментарий")
    fields = (section, category.strip(), happened, money(amount), note)
    if key:
        entry(db, user, key, True)
        db.execute("SELECT change_entry(%s,%s,%s,%s,%s,%s,%s)", (user["id"], key, *fields))
    else:
        db.execute("SELECT add_entry(%s,%s,%s,%s,%s,%s)", (user["id"], *fields))
    return back(month=happened.isoformat()[:7], saved=1)


@app.post("/remove/{key}")
def remove(key: int, user=Depends(member), db=Depends(database)):
    row = entry(db, user, key, True)
    db.execute("SELECT change_entry(%s,%s,NULL,NULL,NULL,NULL,NULL,true)", (user["id"], key))
    return back(month=row["happened"].isoformat()[:7], saved=1)


@app.post("/import")
def upload(file: UploadFile, user=Depends(owner), db=Depends(database)):
    content = file.file.read(5_000_001)
    if len(content) > 5_000_000 or not (file.filename or "").lower().endswith(".xlsx"):
        raise ValueError("Выберите книгу XLSX до 5 МБ")
    try:
        parsed = read_book(content)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("Не удалось прочитать книгу Excel") from exc
    return back(added=save_book(db, user, content, parsed))
