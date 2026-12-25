from collections import Counter
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

# Дата, категория, сумма, примечание, столбец справочника (нумерация с нуля).
LAYOUT = {
    "Повседневные": (0, 1, 2, 3, 1),
    "Крупные": (0, 2, 3, 1, 6),
    "Квартира": (0, 2, 3, 1, 4),
    "Доходы": (1, 2, 3, None, 8),
}


def money(value, excel=False):
    try:
        number = Decimal(str(value).replace(",", ".").strip())
        if not number.is_finite() or not 0 < number < 10**14:
            raise ValueError
        rounded = number.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        if not 0 < rounded < 10**14 or (not excel and number != rounded):
            raise ValueError
        return rounded
    except (InvalidOperation, ValueError):
        raise ValueError("Введите положительную сумму с точностью до копеек") from None


def read_book(content):
    with ZipFile(BytesIO(content)) as archive:
        if sum(item.file_size for item in archive.infolist()) > 40_000_000:
            raise ValueError("Слишком большой объём распакованных данных")
    book = load_workbook(BytesIO(content), data_only=True, read_only=True, keep_links=False)
    records, labels = [], set()
    seen = Counter()
    try:
        for section, (day, category, amount, note, ref) in LAYOUT.items():
            if section not in book.sheetnames:
                raise ValueError("Нет листа «" + section + "»")
            if "Справочники" in book.sheetnames:
                for row in book["Справочники"].iter_rows(min_row=2, max_col=9, values_only=True):
                    if row[ref] and str(row[ref]).strip():
                        labels.add((section, str(row[ref]).strip()))
            sheet = book[section]
            if (sheet.max_row or 0) > 50000:
                raise ValueError("Слишком много строк")
            income_note = section == "Доходы" and sheet["E1"].value == "Комментарий"
            for n, row in enumerate(sheet.iter_rows(min_row=2, max_col=5, values_only=True), 2):
                if n > 50000:
                    raise ValueError("Слишком много строк")
                at, label, value = row[day], row[category], row[amount]
                memo = str(row[note] or "").strip() if note is not None else ""
                if income_note:
                    memo = str(row[4] or "").strip()
                if at is None and label is None and value is None and not memo:
                    continue
                if isinstance(at, datetime):
                    at = at.date()
                label = str(label or "").strip()
                if not isinstance(at, date) or at.year < 1900 or not 1 <= len(label) <= 100 or len(memo) > 500:
                    raise ValueError(f"{section}, строка {n}. Проверьте дату, категорию и описание")
                try:
                    price = money(value, excel=True)
                except ValueError as exc:
                    raise ValueError(f"{section}, строка {n}. {exc}") from exc
                fields = (section, label, at, price, memo)
                digest = sha256(repr(fields).encode()).hexdigest()
                seen[digest] += 1
                records.append((*fields, f"{digest}-{seen[digest]}"))
        if not records:
            raise ValueError("Операции не найдены")
        return records, labels
    finally:
        book.close()


def save_book(db, member, content, parsed):
    records, labels = parsed
    actor = member["id"]
    batch = db.execute("""INSERT INTO imports(member_id,digest) VALUES(%s,%s)
        ON CONFLICT DO NOTHING RETURNING id""", (actor, sha256(content).hexdigest())).fetchone()
    if not batch:
        return 0
    for section, label in sorted(labels):
        db.execute("""INSERT INTO categories(family_id,section_id,name)
            SELECT %s,id,%s FROM sections WHERE name=%s ON CONFLICT DO NOTHING""",
                   (member["family_id"], label, section))
    # Вручную внесённые записи ещё не имеют ключа импорта.
    existing = Counter(tuple(row.values()) for row in db.execute(
        """SELECT section,category,happened,amount,note FROM journal WHERE family_id=%s""",
        (member["family_id"],)))
    added = 0
    for *fields, key in records:
        identity = tuple(fields)
        if existing[identity]:
            existing[identity] -= 1
            continue
        result = db.execute("SELECT add_entry(%s,%s,%s,%s,%s,%s,%s,%s) AS id",
                            (actor, *fields, batch["id"], key)).fetchone()
        added += result["id"] is not None
    return added


def export_book(records, labels):
    workbook = Workbook()
    workbook.remove(workbook.active)
    headers = {
        "Повседневные": ["Дата", "Категория", "Стоимость", "Комментарий", "DW", "MMYY"],
        "Крупные": ["Дата", "Трата", "Категория", "Стоимость", "MMYY"],
        "Квартира": ["Дата", "Трата", "Категория", "Стоимость", "MMYY"],
        "Доходы": ["MMYY", "Дата", "Статья", "Сумма", "Комментарий"],
    }
    for section, columns in headers.items():
        sheet = workbook.create_sheet(section)
        sheet.append(columns)
    next_row = Counter()
    for item in records:
        section = item["section"]
        sheet = workbook[section]
        day, category, amount, note, _ = LAYOUT[section]
        when = item["happened"]
        values = [None] * len(headers[section])
        values[day] = when
        values[category] = item["category"]
        values[amount] = item["amount"]
        values[note if note is not None else 4] = item["note"]
        month = headers[section].index("MMYY")
        values[month] = when.replace(day=1)
        if section == "Повседневные":
            values[4] = when.isoweekday() % 7 + 1
        sheet.append(values)
        next_row[section] += 1
        sheet.cell(next_row[section] + 1, amount + 1).number_format = '#,##0.00'
        sheet.cell(next_row[section] + 1, month + 1).number_format = 'mm.yyyy'

    refs = workbook.create_sheet("Справочники")
    choices = {section: set() for section in LAYOUT}
    for label in labels:
        choices[label["section"]].add(label["name"])
    for section, names in choices.items():
        column = LAYOUT[section][-1] + 1
        refs.cell(1, column, section)
        for index, name in enumerate(sorted(names), 2):
            refs.cell(index, column, name)
    for sheet in workbook:
        sheet.freeze_panes = "A2"
        if sheet != refs:
            sheet.auto_filter.ref = sheet.dimensions
        for cell in sheet[1]:
            sheet.column_dimensions[get_column_letter(cell.column)].width = (
                36 if cell.value in ("Комментарий", "Трата", "Категория", "Статья") or sheet == refs else 16)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="12634F")
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                if isinstance(cell.value, str):
                    cell.data_type = "s"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
