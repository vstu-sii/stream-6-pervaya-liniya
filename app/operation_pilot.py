"""Recognize a small set of search operations before rendering an approved draft."""

import re
from dataclasses import dataclass

from app.triage import DASHBOARD, HISTORY, INCIDENT, OUTSIDE_OR_PRIVATE, SEARCH, SEARCH_RESULT, SOURCE_EXCLUSIONS
from ml.models.draft_details import SINGLE_FIELD
from ml.models.ticket_parameters import F, FIELD, FIELDS, NUMBER, captures, names, parameterized_draft


@dataclass(frozen=True)
class OperationPlan:
    action: str
    source_id: str | None = None
    draft: str | None = None
    reason: str | None = None


FIELD_PAIR_PREFIX = r"\b(?:ограничиться|обойтись)\s+(?:парой|двумя\s+полями)\s+"
FIELD_PAIR = FIELD_PAIR_PREFIX + FIELDS
FIELD_LABEL = r"(?:пол[еяй]|колонк\w*|столбец|столбц\w*|атрибут\w*)"
FIELD_INTRO = rf"\b(?:{FIELD_LABEL}|fields)\s*[:—]?\s+|\b(?:только|лишь)\s+(?:значени\w*\s+)?"
FIELD_TOKEN = rf"[\x60«]?{FIELD}[\x60»]?"
FIELD_COMMAND_GUIDANCE = r"\b(?:какая\s+команда|какую\s+команду|какой\s+командой|чем\s+оставить)\b"
LABELED_FIELDS = (
    rf"(?:{FIELD_INTRO})({FIELD_TOKEN}(?:\s*(?:,\s*(?:и\s+)?|\bи\b\s*)"
    rf"(?:{FIELD_LABEL}\s+)?{FIELD_TOKEN}){{1,15}})(?=\s|$|[.,!?;])"
)
LOW_TO_HIGH = (
    rf"\bот\s+(?:сам\w*\s+)?(?:меньш\w*|(?:маленьк|низк|коротк)\w*\s+значени\w*\s+{FIELD})"
    r"\s+к\s+(?:сам\w*\s+)?(?:больш|высок|долг)\w*\b"
)
HIGH_TO_LOW = (
    rf"\bот\s+(?:сам\w*\s+)?(?:больш\w*|(?:высок|долг)\w*\s+значени\w*\s+{FIELD})"
    r"\s+к\s+(?:сам\w*\s+)?(?:меньш|низк|коротк|маленьк)\w*\b"
)
HISTORY_ACTIONS = {
    "history-filter": r"фильтр\w*|фрагмент\w*|част[ьи]\s+текста|подстрок\w*|по\s+(?:тексту|словам)",
    "history-share": (r"ссылк\w*|поделит\w*|линк\w*|веб[- ]адрес|(?:адрес|url)\s+"
                      r"(?:(?:одного\s+из|этого|выбранного|(?:уже\s+)?выполненного)\s+)?(?:запрос|запуск)\w*"),
}
HISTORY_ACTION_HINT = r"\b(?:по\s+ключев\w*\s+слов\w*|адрес|url)\b"
SEARCH_ACTIONS = {
    "compute": (r"\beval\b|\b(?:вычисл\w*|расч[её]т\w*|присво\w*|помет\w*|раздел\w*|деленн\w*|делить)\b|"
                r"\b(?:нов\w*|дополнительн\w*)\s+(?:поле|колонк\w*)\b|"
                rf"\bполе\s+{FIELD}(?:\s*=|\s*:\s*{FIELD}\s*/)"),
    "fields": (rf"\bfields\b|(?=.*\b{FIELD_LABEL}\b)"
               r".*\b(?:остав\w*|скры\w*|сократ\w*|только|лишь|без\s+прочих)\b|"
               rf"\bдостаточно\s+(?:двух|тр[её]х|четыр[её]х)\s+атрибут\w*\b|"
               rf"\b(?:нужн\w*|остав\w*)\s+(?:только|лишь)\s+{FIELD}\b|" + FIELD_PAIR),
    "sort": (r"\b(?:sort|сортир\w*|отсортир\w*|упорядоч\w*|возрастан\w*|убыван\w*|порядок)\b|"
             + LOW_TO_HIGH + "|" + HIGH_TO_LOW),
}
EXPLICIT = {"fields": r"\bfields\b", "compute": r"\beval\b", "sort": r"\bsort\b"}
SOURCE_FOR = {
    "history-filter": "search-history-actions", "history-share": "search-history-actions",
    "compute": "search-eval", "fields": "search-fields", "sort": "search-sort",
}
REQUIRED = {
    "history-filter": "фрагмент текста запроса",
    "compute": "имя нового поля и нужное выражение или значение",
    "fields": "точные имена полей, которые нужно оставить",
    "sort": "имя поля и направление сортировки",
}
DIAGNOSIS = (r"\b(?:пуст\w*\s+поиск\w*|отключи\w*\s+ли[^.!?]{0,40}\bдоступ\w*|"
             r"доступ\w*\s+(?:пропал|исчез)\w*)\b")
LARGEST_FIRST = r"\b(?:долг|длинн|высок|больш)\w*[^.!?]{0,52}\b(?:наверху|первыми)\b"
SMALLEST_FIRST = r"\b(?:коротк|низк|маленьк)\w*[^.!?]{0,52}\b(?:наверху|первыми)\b"
LITERAL = r"[\w .-]{1,48}"
QUOTED = rf"(?:«({LITERAL})»|\x60({LITERAL})\x60|\"({LITERAL})\")"


def report_missing(action):
    return OperationPlan(action, reason=f"Уточните {REQUIRED[action]}. Затем повторите разбор заявки.")


def field_selection(text):
    listed = captures(LABELED_FIELDS, text)
    fields = ", ".join(re.findall(FIELD, listed[0])) if listed else names(text, FIELD_INTRO)
    if not fields and (pair := captures(FIELD_PAIR, text)):
        names_in_pair = re.findall(FIELD, pair[0])
        if len(names_in_pair) == 2:
            fields = ", ".join(names_in_pair)
    if fields:
        return f"Примените fields с полями {fields}. Указанные поля останутся в выдаче."
    return None


def sort_draft(text):
    field = names(text, r"\b(?:по\s+полю|пол[еяю]|значени\w*|наименьш\w*|наибольш\w*|по)\s+")
    up = re.search(r"\bпо\s+возрастан\w*\b|" + LOW_TO_HIGH + "|" + SMALLEST_FIRST, text, re.I)
    down = re.search(r"\bпо\s+убыван\w*\b|" + HIGH_TO_LOW + "|" + LARGEST_FIRST, text, re.I)
    if field and not re.search(r"[,\s]", field) and bool(up) != bool(down):
        instruction = "по убыванию, с минусом перед именем поля" if down else "по возрастанию"
        return f"Используйте sort по полю {field} {instruction}."
    return None


def computation(text):
    target_context = rf"\b(?:пол(?:ем?|ю)|колонк\w*)\s+[`«]?({FIELD})[`»]?(?=\s|[:,.=]|$)"
    if pair := captures(
        rf"{target_context}[^!?]{{0,42}}?(?<![\w.])[\x60«]?({FIELD})[\x60»]?\s*"
        rf"(?:/\s*|,?\s*(?:делю|разделить|поделить|дел[её]нн\w*)\s+на\s+)({NUMBER})",
        text,
    ):
        target, original, divisor = pair
        divisor = divisor.replace(",", ".")
        if target != original and float(divisor):
            return f"В eval присвойте полю {target} значение {original} / {divisor}."
    if value := captures(
        rf"{target_context}\s*(?:=|строк(?:у|овое\s+значение)|со\s+(?:строкой|значением(?:\s+строки)?))\s*{QUOTED}",
        text,
    ):
        target, *quoted = value
        return f"В eval присвойте полю {target} строку «{next(part for part in quoted if part is not None)}»."
    if value := captures(rf"{target_context}\s*(?:=|со\s+значением)\s*({NUMBER})", text):
        return f"В eval присвойте полю {value[0]} число {value[1].replace(',', '.')}."
    return None


def history_filter(text):
    prefix = r"\b(?:фрагмент\w*|подстрок\w*|содерж\w*|част[ьи]\s+текста|по\s+словам)\s*[:—]?\s+"
    if quoted := captures(prefix + QUOTED, text):
        term = next(part for part in quoted if part is not None)
    else:
        found = captures(prefix + F, text)
        if found:
            term = found[0]
        elif re.search(r"\bпо\s+этому\s+(?:тексту|полю|фрагменту)\b", text, re.I):
            fields = set(re.findall(rf"\bпол(?:е|я|ю)\s+{F}", text, re.I))
            for match in re.findall(rf"\bс\s+текстом\s+{QUOTED}", text, re.I):
                fields.update(part for part in match if part)
            if len(fields) != 1:
                return None
            term = fields.pop()
        else:
            return None
    return f"В нижней части страницы «Поиск» откройте историю и введите «{term}» в поле фильтра."


RENDER = {
    "fields": field_selection, "sort": sort_draft, "compute": computation,
    "history-filter": history_filter,
}


def plan_operation(ticket, current_source):
    text = re.sub(r"\s+", " ", ticket).casefold().replace("ё", "е")
    if re.search(SEARCH + r"|\b(?:индекс|роль)\w*", text) and re.search(DIAGNOSIS, text):
        return OperationPlan("diagnosis", reason="Передайте заявку специалисту для диагностики.")
    if re.search(DASHBOARD + "|" + OUTSIDE_OR_PRIVATE + "|" + INCIDENT, text):
        return None
    field_pair = current_source == "search-limit" and re.search(FIELD_PAIR, text)
    if current_source and current_source not in {*SOURCE_FOR.values(), "search-history"} and not field_pair:
        return None
    if re.search(HISTORY, text):
        if not re.search(SEARCH + r"|\bзапуск\w*", text):
            return None
        candidates = [action for action, pattern in HISTORY_ACTIONS.items() if re.search(rf"\b(?:{pattern})\b", text)]
        if not candidates and current_source == "search-history" and re.search(HISTORY_ACTION_HINT, text):
            return OperationPlan("history-unknown", reason="Уточните действие с запросом в истории поиска.")
        if not candidates or re.search(SOURCE_EXCLUSIONS["search-history-actions"], text):
            return None
    else:
        if not re.search(SEARCH_RESULT, text):
            return None
        explicit = [action for action, pattern in EXPLICIT.items() if re.search(pattern, text)]
        candidates = explicit or [action for action, pattern in SEARCH_ACTIONS.items() if re.search(pattern, text)]
        if not candidates:
            candidates = [action for action in SEARCH_ACTIONS if SOURCE_FOR[action] == current_source]
            if not candidates:
                return None
    if len(candidates) != 1:
        return OperationPlan("ambiguous", reason="Уточните одну операцию для этой заявки.")
    action = candidates[0]
    source = SOURCE_FOR[action]
    if exclusion := SOURCE_EXCLUSIONS.get(source):
        if re.search(exclusion, text):
            return OperationPlan(action, reason="Для этой операции нужен специалист.")
    if action == "history-share":
        return OperationPlan(action, source, "В истории поиска откройте меню нужного запроса и нажмите «Поделиться». "
                                             "Ссылка на этот запрос скопируется.")
    if current_source == source == "search-fields" and SINGLE_FIELD.search(ticket):
        return None  # The existing single-field renderer also checks the generated field name.
    draft = RENDER[action](ticket)
    if draft is None and current_source == source and action in SEARCH_ACTIONS:
        draft = parameterized_draft(ticket, source)
    if draft:
        return OperationPlan(action, source, draft)
    if current_source == source == "search-fields" and re.search(FIELD_COMMAND_GUIDANCE, text):
        return None
    return report_missing(action)
