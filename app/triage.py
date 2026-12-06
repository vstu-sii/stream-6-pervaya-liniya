"""Match one supported help topic before allowing draft generation."""

import re


UNCONFIRMED_CONTEXT = re.compile(
    r"\b(?:почему|причин\w*|сбо(?:й|я|и|ев)\w*|ошибк\w*|отказ\w*|слом\w*|перестал\w*|"
    r"неправильн\w*|договор\w*|лицензи\w*|счет(?:а|у|ом|е)?|подписк\w*|клиент\w*|"
    r"учетн\w*|доступ\w*|права|403|кто)\b|"
    r"\bне\s+(?:работа|открыва|показыва|отвеча|сохраня|обновля|срабатыва)\w*"
)
HOW_TO = re.compile(r"\b(?:где|как|какой|какая|каким|каком|какую|чем|подскажите)\b")
DASHBOARD = r"\bдашборд\w*"
SEARCH_INTERFACE = r"\b(?:в\s+поиск\w*|страниц\w*\s+поиск\w*|результат\w*\s+поиск\w*|запуск\w*\s+запрос\w*)"
SEARCH_CONTEXT = r"\b(?:поиск\w*|запрос\w*|выдач\w*|событи\w*|sml|fields|aggs)\b"
TIME_RANGE = r"\b(?:период|интервал|диапазон|временн\w*\s+(?:фильтр|диапазон|интервал)|изменить\s+время)\w*"
SET_TIME = r"\b(?:изменить|сменить|поменять|выбрать|задать|установить|найти|находится|настроить|сузить|расширить|сократить)\b"

SOURCE_RULES = {
    "search-period": (TIME_RANGE, SET_TIME, SEARCH_INTERFACE),
    "search-events": (
        r"\b(?:событи|запис)\w*", r"\b(?:раскрыть|открыть|посмотреть|увидеть)\b",
        r"\b(?:пол[еяй]\w*|подробност\w*|раскрыть|открыть\s+(?:отдельн\w+\s+)?(?:событи|запис)\w*)",
        SEARCH_CONTEXT,
    ),
    "search-fields": (
        r"\b(?:fields|пол[еяй]\w*|столбц\w*)", r"\b(?:оставить|скрыть|убрать|показыва\w*\s+только)\b",
        SEARCH_CONTEXT,
    ),
    "search-where": (
        r"\b(?:aggs|агрег\w*|сгрупп\w*|подсчет\w*|посчита\w*)\b",
        r"\b(?:фильтровать|отфильтровать|убрать|оставить|исключить)\b", SEARCH_CONTEXT,
    ),
    "dashboard-panel": (
        DASHBOARD, r"\b(?:график|визуализац)\w*", r"\b(?:добавить|перенести|разместить|вывести|поместить)\b",
        r"\b(?:поиск|результат|вкладк)\w*",
    ),
    "dashboard-period": (DASHBOARD, TIME_RANGE, SET_TIME),
    "dashboard-filter": (
        DASHBOARD, r"\bфильтр\w*", r"\b(?:системн\w*\s+им\w*|токен\w*|подстав\w*|связ\w*)\b",
        r"\b(?:связать|подставить|подключить|передать|настроить|как\s+сделать)\b",
    ),
}
COMPILED_RULES = {
    source: tuple(re.compile(pattern) for pattern in patterns) for source, patterns in SOURCE_RULES.items()
}


def select_source(ticket_text):
    question = ticket_text.casefold().replace("ё", "е")
    if "дашборд" in question:
        category = "dashboards"
    elif re.search(r"поиск|запрос|событи", question):
        category = "search"
    else:
        category = "out_of_scope"

    if UNCONFIRMED_CONTEXT.search(question) or not HOW_TO.search(question):
        return category, None

    search_context = category != "dashboards" or re.search(SEARCH_INTERFACE, question)
    candidates = [
        source for source, patterns in COMPILED_RULES.items()
        if (search_context or not source.startswith("search-")) and all(pattern.search(question) for pattern in patterns)
    ]
    if len(candidates) != 1:
        return category, None
    source = candidates[0]
    return ("search" if source.startswith("search-") else "dashboards"), source
