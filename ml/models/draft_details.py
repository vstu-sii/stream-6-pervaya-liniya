"""Ground explicit ticket details in the chosen article and check the draft."""

import re
from dataclasses import dataclass

from ml.models.ticket_parameters import CALENDAR_DAY, CLOCK, comparison, parameterized_draft


FIELD_NAME = r"(?a:[a-z_]\w*(?:\.[a-z_]\w*)*)"
SINGLE_FIELD = re.compile(
    r"\bоставить\s+(?:в\s+(?:выдаче|результатах)\s+)?(?:только\s+)?(?:поле|столбец|колонку)\s+"
    rf"(?P<quote>`?)({FIELD_NAME})(?P=quote)"
    r"(?=\s*(?:$|[.?!](?:\s|$)|и\s+(?:убрать|скрыть)\s+остальные\s+(?:поля|столбцы)\b))",
    re.I,
)
HOURS = (
    ("один", "одного"), ("два", "двух"), ("три", "трех"), ("четыре", "четырех"),
    ("пять", "пяти"), ("шесть", "шести"), ("семь", "семи"), ("восемь", "восьми"),
    ("девять", "девяти"), ("десять", "десяти"),
)
HOUR_VALUES = {form: number for number, forms in enumerate(HOURS, 1) for form in forms}
HOUR_VALUE_PATTERN = r"[1-9]\d*|" + "|".join(HOUR_VALUES)
RELATIVE = re.compile(rf"\bпоследн(?:ие|их)\s+({HOUR_VALUE_PATTERN})\s+час(?:а|ов)?\b")
SEARCH_RELATIVE = re.compile(
    rf"\b(?:за\s+(?:последн(?:ие|их)\s+)?|последн(?:ие|их)\s+)"
    rf"(?:сутки|({HOUR_VALUE_PATTERN})\s*(?:час(?:а|ов)?|ч))\b"
)
ABSOLUTE = re.compile(rf"\bс\s+({CLOCK})\s+до\s+({CLOCK})\b")
CALENDAR_DATE = re.compile(CALENDAR_DAY)
DAY = re.compile(r"\b(?:понедельник|вторник|сред|четверг|пятниц|суббот|воскресень)\w*\b")
TIME_PLACE = {
    "search-period": "В верхней части раздела «Поиск» откройте поле интервала.",
    "dashboard-period": "Откройте временной фильтр в левом верхнем углу дашборда.",
}
ZERO_EXCLUSION = re.compile(
    r"\b(?:исключить|убрать|отбросить|скрыть)\s+.{0,50}(?:\bнулев\w*|\bноль\b|\b0\b)"
)
THRESHOLD = re.compile(r"\b(?:не ниже|не меньше|не менее|меньше)\s+(\d+|десяти)\b")
NAMED_FIELD = re.compile(rf"\bполе\s+(?:называется\s+)?`?({FIELD_NAME})\b", re.I)
FILTER_NAME = re.compile(rf"\bсистемно[еи]\s+имя\s*(?::|—)?\s+`?({FIELD_NAME})\b", re.I)
EXISTING_DASHBOARD = re.compile(r"\b(?:существующ\w*|уже\s+созданн\w*|готов\w*)\s+дашборд")
ROW_LIMIT = re.compile(r"\b(?:первые|до|оставить)\s+(\d+)\s+(?:строк\w*|результат\w*|событи\w*)\b")


@dataclass(frozen=True)
class DraftDetails:
    excerpt: str
    required: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()

    def accepts(self, draft):
        normalized = draft.replace("ё", "е").replace("Ё", "Е")
        return all(re.search(pattern, normalized, re.I) for pattern in self.required) and not any(
            re.search(pattern, normalized, re.I) for pattern in self.forbidden
        )


def exact_name(name):
    return rf"(?<![\w.])(?-i:{re.escape(name)})(?!\w|\.\w)"


def time_details(ticket, source_id):
    refresh = " Нажмите «Обновить»." if source_id == "search-period" else ""
    refresh_check = (r"\bобновить\b",) if refresh else ()
    place = TIME_PLACE[source_id]
    absolute = ABSOLUTE.search(ticket)
    relative = RELATIVE.search(ticket)
    hours = relative[1] if relative else None
    if hours is None and absolute is None and source_id == "search-period":
        if window := SEARCH_RELATIVE.search(ticket):
            hours = window[1] or "24"
    if hours is not None:
        number = HOUR_VALUES.get(hours) or int(hours)
        forms = HOURS[number - 1] if number <= len(HOURS) else (str(number),)
        unit = "час" if number % 10 == 1 and number % 100 != 11 else (
            "часа" if number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14) else "часов"
        )
        return DraftDetails(
            f"{place} На вкладке «Относительное» вручную задайте начало на "
            f"{hours if hours.isdigit() else forms[0]} {unit} назад. "
            f"Конец — текущий момент.{refresh}",
            (r"\bотносительн", rf"\b(?:{number}|{'|'.join(forms)})\s+час\w*\s+назад\b",
             r"\bтекущ\w*\s+(?:момент|время)\b", *refresh_check),
        )
    if absolute:
        start, end = absolute.groups()
        day = DAY.search(ticket)
        if date := CALENDAR_DATE.search(ticket):
            date_text = f" за {date[0]}"
            date_check = (re.escape(date[0]),)
        else:
            date_text = f" за нужную дату ({day[0]})" if day else " за нужную дату"
            date_check = (re.escape(day[0][:-1]),) if day else ()
        return DraftDetails(
            f"{place} Выберите абсолютный интервал{date_text} с {start} до {end}.{refresh}",
            (r"\bабсолютн", rf"\b{re.escape(start)}\s*(?:до|[–—-])\s*{re.escape(end)}\b",
             *date_check, *refresh_check),
        )
    return None


def where_details(ticket, original):
    if ZERO_EXCLUSION.search(ticket):
        field = NAMED_FIELD.search(original)
        name = field[1] if field else "вычисленное поле счётчика"
        name_check = (exact_name(name),) if field else ()
        return DraftDetails(
            f"Используйте команду where после агрегации. Укажите {name} и условие «не равно 0», "
            "чтобы исключить нулевые значения.",
            (r"\bwhere\b", *name_check, r"(?:!=\s*0|\bне\s+рав\w*\s+(?:0|нулю))\b"),
            (r"(?<!!)=(?!=)\s*0\b|\b(?:больше\s+или\s+рав\w*|не\s+меньше)\s+(?:0|нуля)\b",),
        )
    if threshold := THRESHOLD.search(ticket):
        # A lower bound follows “not below N” or an instruction to remove rows below N.
        if threshold[0].startswith("не") or re.search(r"\b(?:убрать|исключить|отбросить)\b", ticket):
            number = "10" if threshold[1] == "десяти" else threshold[1]
            return DraftDetails(
                f"Используйте команду where после агрегации. Оставьте группы, где вычисленный "
                f"счётчик больше или равен {number}.",
                (r"\bwhere\b", rf"(?:>=|больше\s+или\s+рав\w*|не\s+(?:ниже|меньше|менее))\s*{number}\b"),
                (rf"(?:<=|(?<![<>!=])>)\s*{number}\b",),
            )
    return None


def draft_details(ticket, source_id, excerpt, *, prefer_documented=False):
    if source_id == "search-where" and (predicate := comparison(ticket)):
        name, operator, value = predicate
        configured = f"После агрегации примените where. Оставьте группы, где {name} {operator} {value}."
        if prefer_documented:
            return DraftDetails(configured)
        field = exact_name(name)
        number = rf"{re.escape(value)}(?!\w|[.,]\d)"
        wrong = "|".join(re.escape(other) for other in (">=", "<=", ">", "<", "==", "!=") if other != operator)
        return DraftDetails(configured, (r"\bwhere\b", rf"{field}\s*{re.escape(operator)}\s*{number}"),
                            (rf"{field}\s*(?:{wrong})\s*{number}",))
    if prefer_documented and (configured := parameterized_draft(ticket, source_id)):
        return DraftDetails(configured)
    normalized = ticket.casefold().replace("ё", "е")
    if source_id in TIME_PLACE:
        details = time_details(normalized, source_id)
        if details and prefer_documented and source_id == "dashboard-period":
            return DraftDetails(
                f"{details.excerpt} Изменятся панели, которые используют этот фильтр.",
                details.required, details.forbidden,
            )
        return details or DraftDetails(excerpt)
    if source_id == "search-events":
        return DraftDetails(
            excerpt, (r"\b(?:откр|раскр|разверн)\w*", r"\bпол[еяй]"),
            (r"\bкоманд\w*|\b(?:type|event_type)\b",),
        )
    if source_id == "search-fields" and (field := SINGLE_FIELD.search(ticket)):
        name = field[2]
        return DraftDetails(
            f"Используйте команду fields и укажите после неё поле {name}. В выдаче останется это поле.",
            (r"\bfields\b", exact_name(name)),
        )
    if source_id == "search-where":
        return where_details(normalized, ticket) or DraftDetails(excerpt)
    if source_id == "search-limit" and (limit := ROW_LIMIT.search(normalized)):
        count = limit[1]
        return DraftDetails(
            f"Используйте команду head и укажите {count} как количество первых строк результата.",
            (r"\bhead\b", rf"\b{count}\b"),
        )
    if source_id == "dashboard-panel" and EXISTING_DASHBOARD.search(normalized):
        return DraftDetails(
            "Во вкладке «Визуализация» нажмите «Добавить на дашборд». В диалоге выберите "
            "нужный существующий дашборд и заполните остальные поля.",
            (r"\bдобавить на дашборд\b", r"\b(?:выб[еир]|укаж)\w*(?:\s+\w+){0,4}\s+дашборд\w*"),
        )
    if source_id == "dashboard-filter" and (name := FILTER_NAME.search(ticket)):
        token = f"${name[1]}$"
        return DraftDetails(
            f"Подставьте токен {token} в запрос визуализации. Смените опцию фильтра "
            "и проверьте, что панель использует выбранное значение.",
            (rf"(?-i:{re.escape(token)})", r"\b(?:провер|убеди)\w*"),
        )
    return DraftDetails(excerpt)
