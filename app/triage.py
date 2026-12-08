"""Rank documented support topics. Only a clear match permits generation."""

import re
from unicodedata import normalize


INCIDENT = (
    r"\b(?:почему|причин\w*|сбо(?:й|я|и|ев)\w*|ошибк\w*|отказ\w*|слом\w*|перестал\w*|пада\w*|"
    r"неправильн\w*|завис(?:а\w*|л[аои]?)?|тайм[ -]?аут\w*|time[ -]?out|"
    r"403|401|access\s+denied|security_exception)\b|"
    r"\b(?:не\s+(?:работа|открыва|показыва|отвеча|сохраня|обновля|срабатыва|добавля|вид[нн]|могу|уда[её]тся)\w*|"
    r"не\s+(?:запуска|выполня|заверша|возвраща|вернул|наход|наш[её]л)\w*|"
    r"пуст\w*\s+(?:выдач|результат)\w*|"
    r"ничего\s+(?:не\s+)?(?:показыва|наход)\w*|отсутствии\s+доступа|нет\s+доступа)"
)
OUTSIDE_OR_PRIVATE = (
    r"\b(?:договор\w*|лицензи\w*|счет(?:а|у|ом|е)?|подписк\w*|excel|powerpoint|kibana|"
    r"закрыт\w*\s+(?:источник\w*|учетк\w*|учетн\w*\s+запис\w*)|без\s+выданн\w*\s+учетн\w*|"
    r"кто(?:\s+из\s+сотрудник\w*)?\s+"
    r"(?:поменял|изменил|создал|видит|имеет\s+доступ)\w*)\b"
)
PAST_ACTION = r"\b(?:был\w*\s+выбран\w*|вчера\s+поменял\w*|(?:оператор|коллега)\s+(?:добавил|поставил)\w*)\b"
SECOND_QUESTION = r"\bи\s+(?:одновременно|заодно|еще|как|где|какие\s+права|убрать|скрыть)\b"

DASHBOARD = r"\b(?:дашборд\w*|dashboard\w*|информационн\w*\s+панел\w*)\b"
SEARCH_INTERFACE = (
    r"\b(?:в\s+поиск\w*|(?:в\s+разделе|во?\s+вкладке|на\s+странице)\s+[«\"„“]?поиск\b|"
    r"(?:страниц\w*|результат\w*)\s+поиск\w*|запуск\w*\s+запрос\w*)"
)
SEARCH = r"\b(?:поиск\w*|запрос\w*|выдач\w*|событи\w*|sml|fields|aggs)\b"
TIME = r"\b(?:период\w*|интервал\w*|диапазон\w*|время|временн\w*\s+(?:фильтр|диапазон|интервал)\w*)\b"
SET_TIME = r"\b(?:изменить|сменить|поменять|выбрать|задать|установить|найти|находится|настроить|сузить|расширить|сократить)\b"
RECENT = r"(?:последн(?:ий|ие|их|юю)|прошл(?:ый|ые|ых|ую))"
WINDOW_COUNT = (
    r"(?:[1-9]\d*\s*|(?:один|два|двух|три|трех|четыре|четырех|пять|пяти|шесть|шести|семь|семи|"
    r"восемь|восьми|девять|девяти|десять|десяти|полтора)\s+)"
)
TIME_WINDOW = (
    rf"\b(?:(?:за\s+(?:{RECENT}\s+)?|{RECENT}\s+)"
    rf"(?:сутки|день|недел[юиь]|месяц|{WINDOW_COUNT}(?:минут\w*|мин|час(?:а|ов)?|ч|дня|дней|недел\w*|месяц\w*))"
    r"|сегодня|вчера|позавчера)\b"
)
SEARCH_WINDOW_REQUEST = (
    r"\b(?:выполнить|запустить|прогнать|сделать|найти|искать|поискать|посмотреть|показать|"
    r"вывести|получить|проверить|отобрать|выбрать|задать)\b|"
    r"\A\s*(?:поисковый\s+)?(?:поиск|запрос|события)\s+(?:за\b|последн|сегодня\b|вчера\b|позавчера\b)"
)
SEARCH_RUNTIME = r"\b(?:(?:время|длительност\w*)\s+(?:выполнени|обработк)\w*|дольше|быстрее|ускор\w*)\b"
FIELD = r"\b(?:fields|пол[еяй]\w*|столб(?:ец|ц\w*)|колон\w*)\b"
COLUMN = r"\b(?:fields|столб(?:ец|ц\w*)|колон\w*)\b"
AGGREGATE = r"\b(?:aggs|агрег\w*|сгрупп\w*|группиров\w*|подсчет\w*|посчита\w*)\b"
GROUP_RESULT = r"\b(?:групп\w*|счетчик\w*|вычисленн\w*|агрегат\w*)\b"
FILTER = r"\b(?:фильтр\w*|отфильтр\w*|убрать|оставить|исключить|where)\b"
ROLE = r"\b(?:рол(?:ь|и|ей|ями|ям|ях|ью)|rbac)\b"
PERMISSION = r"\b(?:прав(?:а|о|ом|ами|ах)|разреш\w*|доступ\w*|привилег\w*|позвол\w*)\b"
INDEX = r"\bиндекс\w*\b"
INDEX_TEMPLATE = r"\b(?:шаблон\w*\s+индекс\w*|индексн\w*\s+шаблон\w*|index_template)\b"
CREATE_INDEX = (
    r"\b(?:созд\w*|завед\w*|завод\w*|завести)(?:\s+\w+){0,4}\s+индекс\w*\b|"
    r"\bиндекс\w*(?:\s+\w+){0,3}\s+(?:созд\w*|завод\w*|завести)\b|\bcreate_index\b|\bindices:admin/create\b"
)
READ_INDEX = r"\b(?:чита\w*|чтен\w*|просмотр\w*|просматрива\w*|поиск\w*)\b"
USER = r"\b(?:пользоват\w*|сотрудни\w*|учетн\w*|аккаунт\w*|backend[ -]рол\w*)\b"
USER_ROLE = r"\b(?:назнач\w*|привяз\w*|сопостав\w*|выдат\w*|добав\w*|дать)\b"


# Each topic requires evidence for the requested operation. Extra signals
# distinguish related notes when a ticket mentions the same object twice.
TOPICS = {
    "search-period": ("search", (TIME, SET_TIME, SEARCH_INTERFACE), (r"\bзапрос\w*",)),
    "search-events": (
        "search",
        (r"\b(?:событи|запис)\w*", r"\b(?:раскрыть|развернуть|открыть|посмотреть|увидеть)\b",
         r"\b(?:пол[еяй]\w*|подробност\w*|раскрыть|открыть\s+(?:отдельн\w+\s+)?(?:событи|запис)\w*)",
         SEARCH),
        (r"\b(?:конкретн\w*|отдельн\w*|одн\w*|раскрыть|развернуть)\b", r"\bзначени\w*\s+пол[еяй]"),
    ),
    "search-fields": (
        "search",
        (FIELD, r"\b(?:остав\w*|скры\w*|убра\w*|показ\w*|показыва\w*\s+только|вывести|отобраз\w*|выбрать|ограничить)\b",
         SEARCH + r"|\b(?:столб(?:ец|ц\w*)|колон\w*|результат\w*)\b"),
        (COLUMN, r"\b(?:только|остальны\w*|лишн\w*)\b"),
    ),
    "search-where": ("search", (AGGREGATE, FILTER, SEARCH + "|" + GROUP_RESULT), (GROUP_RESULT, AGGREGATE)),
    "search-sort": (
        "search",
        (r"\b(?:sort|(?:от)?сортир\w*|упорядоч\w*|возрастан\w*|убыван\w*|"
         r"от\s+(?:нов\w*\s+к\s+стар\w*|стар\w*\s+к\s+нов\w*))\b", SEARCH),
        (r"\bsort\b", FIELD),
    ),
    "search-limit": (
        "search",
        (r"\bhead\b|\b(?:первые|огранич\w*|лимит\w*)\b", r"\b(?:строк\w*|результат\w*|событи\w*|выдач\w*|head)\b", SEARCH),
        (r"\bhead\b", r"\bпервые\b"),
    ),
    "search-history": (
        "search",
        (r"\b(?:истори\w*|ранее|повтор\w*|(?:предыдущ|прошл)\w*\s+(?:поисков\w*\s+)?запрос\w*)\b",
         r"\b(?:поиск\w*|запрос\w*)\b",
         r"\b(?:истори\w*|запуст\w*|повтор\w*|выполненн\w*)\b"),
        (r"\bистори\w*\b",),
    ),
    "dashboard-panel": (
        "dashboards",
        (DASHBOARD, r"\b(?:график|визуализац)\w*", r"\b(?:добавить|перенести|разместить|вывести|поместить)\b",
         r"\b(?:поиск|результат|вкладк)\w*"),
        (r"\bвизуализац\w*",),
    ),
    "dashboard-period": ("dashboards", (DASHBOARD, TIME, SET_TIME), (r"\bвременн\w*\s+фильтр",)),
    "dashboard-filter": (
        "dashboards",
        (DASHBOARD, r"\bфильтр\w*", r"\b(?:системн\w*\s+им\w*|токен\w*|подстав\w*|связ\w*|запрос\w*)\b",
         r"\b(?:связать|подставить|подключить|передать|настроить|как\s+сделать)\b"),
        (r"\b(?:токен\w*|системн\w*\s+им\w*)\b", r"\bзапрос\w*"),
    ),
    "dashboard-access": (
        "dashboards",
        (DASHBOARD, PERMISSION,
         r"\b(?:настро\w*|выда\w*|предостав\w*|разреш\w*|дать|откры\w*|чтени\w*|запис\w*|редактир\w*)\b"),
        (ROLE, r"\b(?:чтен|запис|редактир|просмотр)\w*"),
    ),
    "role-index-create": ("access", (INDEX + r"|\bcreate_index\b", CREATE_INDEX, ROLE + "|" + PERMISSION), (ROLE, PERMISSION)),
    "role-index-read": ("access", (INDEX, READ_INDEX, ROLE + "|" + PERMISSION), (ROLE, PERMISSION)),
    "role-assign": ("access", (ROLE, USER, USER_ROLE), (r"\b(?:назнач|привяз|сопостав)\w*",)),
    "role-create": ("access", (ROLE, r"\b(?:создать|создание|добавить|завести)\s+(?:нов\w+\s+)?рол\w*"), ()),
}


def select_source(ticket_text):
    question = normalize("NFKC", ticket_text).casefold().replace("ё", "е")
    if re.search(DASHBOARD, question):
        category = "dashboards"
    elif re.search(ROLE, question) or (re.search(PERMISSION, question) and re.search(INDEX, question)):
        category = "access"
    elif re.search(SEARCH, question):
        category = "search"
    else:
        category = "out_of_scope"

    if any(re.search(pattern, question) for pattern in (INCIDENT, OUTSIDE_OR_PRIVATE, PAST_ACTION)):
        return category, None

    search_context = category != "dashboards" or re.search(SEARCH_INTERFACE, question)
    candidates = []
    for source, (topic_category, required, signals) in TOPICS.items():
        if topic_category == "search" and not search_context:
            continue
        if source in {"role-index-create", "role-index-read"} and re.search(INDEX_TEMPLATE, question):
            continue
        if all(re.search(pattern, question) for pattern in required):
            score = sum(bool(re.search(pattern, question)) for pattern in signals)
            candidates.append((score, source, topic_category))

    candidates.sort(reverse=True)
    if not candidates:
        # A short request for a time window is less specific than a match for an operation such as sorting.
        if (
            category == "search"
            and re.search(TIME_WINDOW, question)
            and re.search(SEARCH_WINDOW_REQUEST, question)
            and not re.search(SECOND_QUESTION + "|" + SEARCH_RUNTIME, question)
        ):
            return category, "search-period"
        return category, None
    score, source, topic_category = candidates[0]
    if len(candidates) > 1 and (candidates[1][0] == score or re.search(SECOND_QUESTION, question)):
        return category, None
    if re.search(r"\bи\s+(?:как|где|какие\s+права)\b", question):
        return category, None
    return topic_category, source
