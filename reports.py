from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal

DAILY_LIMIT = 2000
FOOD_LIMIT = 500
DAYS = ("Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс")


def month_offset(month, offset):
    year, index = divmod(month.year * 12 + month.month - 1 + offset, 12)
    return date(year, index + 1, 1)


def report(records, month, today):
    totals = defaultdict(Counter)
    categories = defaultdict(Counter)
    weekdays = Counter()
    last = None
    food = 0
    for row in records:
        day = row["happened"]
        period = day.replace(day=1)
        value = row["amount"]
        totals[period][row["section"]] += value
        if row["section"] != "Повседневные":
            continue
        categories[row["category"]][period] += value
        if period == month:
            weekdays[day.weekday()] += value
            last = max(last or day, day)
            if row["category"].casefold() == "продукты" and day <= today:
                food += value

    history = []
    first = min(totals, default=month)
    for period in sorted(totals, reverse=True):
        sums = totals[period]
        income = sums["Доходы"]
        expense = sum(sums.values()) - income
        delta = income - expense
        history.append(dict(month=period, sums=sums, income=income, expense=expense,
                            delta=delta, rate=100 * delta / income if income else None))

    series = []
    for offset in range(-5, 1):
        period = month_offset(month, offset)
        window = [month_offset(period, n) for n in range(-5, 1)
                  if month_offset(period, n) >= first]
        daily = totals[period]["Повседневные"]
        average = sum((totals[m]["Повседневные"] for m in window), Decimal(0)) / max(len(window), 1)
        series.append(dict(month=period, daily=daily, average=average))
    peak = max([1] + [max(item["daily"], item["average"]) for item in series])
    daily_total = sum(weekdays.values())
    elapsed = max(0, min((today - month).days + 1, monthrange(month.year, month.month)[1]))
    ranking = sorted(categories.items(), key=lambda item: item[1][month], reverse=True)
    return dict(history=history, series=series, peak=peak, ranking=ranking,
                daily_total=daily_total, weekday=list(zip(DAYS, (weekdays[i] for i in range(7)))),
                workdays=sum(weekdays[i] for i in range(5)), weekend=weekdays[5]+weekdays[6],
                daily_limit=DAILY_LIMIT, food_limit=FOOD_LIMIT, food_left=FOOD_LIMIT * elapsed - food,
                last=last, per_day=daily_total / last.day if last else 0,
                all_income=sum(item["income"] for item in history),
                all_cost=sum(item["expense"] for item in history))
