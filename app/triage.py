"""Rank documented support topics. Only a clear match permits generation."""

import re
from unicodedata import normalize


INCIDENT = (
    r"\b(?:почему|причин\w*|сбо(?:й|я|и|ев)\w*|ошибк\w*|отказ\w*|слом\w*|перестал\w*|пада\w*|"
    r"неправильн\w*|поврежден\w*|периодически\s+исчеза\w*|завис(?:а\w*|л[аои]?)?|тайм[ -]?аут\w*|time[ -]?out|"
    r"403|401|access\s+denied|security_exception)\b|"
    r"\b(?:данн|событи|запис|результат)\w*\s+(?:пропал|исчезл)\w*\b|"
    r"\b(?:не\s+(?:работа|открыва|показыва|отвеча|сохраня|обновля|срабатыва|добавля|вид[нн]|могу|уда[её]тся)\w*|"
    r"не\s+(?:запуска|выполня|заверша|возвраща|вернул|наход|наш[её]л)\w*|"
    r"пуст\w*\s+(?:выдач|результат)\w*|"
    r"ничего\s+(?:не\s+)?(?:показыва|наход)\w*|отсутствии\s+доступа|нет\s+доступа)"
)
ERROR_IN_RESULTS = (
    r"\b(?:запрос|поиск)\s+(?:вернул|нашел|показал)\w*\s+ошибк\w*"
    r"(?=[^.!?]{0,40}\b(?:среди|в\s+списке)\s+событи\w*\b)"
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
    r"\b(?:(?:в|перед|при)\s+поиск\w*|(?:в\s+разделе|во?\s+вкладке|на\s+странице)\s+[«\"„“]?поиск\b|"
    r"(?:страниц\w*|результат\w*)\s+поиск\w*|поисков\w*\s+страниц\w*|запуск\w*\s+запрос\w*)"
)
SEARCH = r"\b(?:поиск\w*|запрос\w*|выдач\w*|событи\w*|sml|fields|aggs)\b"
TIME = r"\b(?:период\w*|интервал\w*|диапазон\w*|время|временн\w*\s+(?:фильтр|диапазон|интервал)\w*)\b"
SET_TIME = (
    r"\b(?:изменить|сменить|поменять|переключить|выбрать|зада(?:ть|ет)|установить|"
    r"найти|находится|настроить|сузить|расширить|сократить|выставить|поставить|менять|меняется)\b"
)
RECENT = r"(?:последн(?:ий|ие|их|юю)|прошл(?:ый|ые|ых|ую)|прошедш(?:ий|ие|их|ую)|предыдущ(?:ий|ие|их|ую))"
WINDOW_COUNT = (
    r"(?:[1-9]\d*\s*|(?:один|два|двух|три|трех|четыре|четырех|пять|пяти|шесть|шести|семь|семи|"
    r"восемь|восьми|девять|девяти|десять|десяти|полтора|двое|трое|четверо)\s+)"
)
TIME_WINDOW = (
    rf"\b(?:(?:за\s+(?:{RECENT}\s+)?|{RECENT}\s+)"
    rf"(?:(?:календарн\w*\s+)?(?:сутки|день|недел[юиь]|месяц)"
    rf"|{WINDOW_COUNT}(?:суток|минут\w*|мин|час(?:а|ов)?|ч|дня|дней|недел\w*|месяц\w*))"
    r"|с\s+начала\s+(?:(?:текущ|эт)\w*\s+)?(?:дня|недели|месяца|года)"
    r"|сегодня|вчера|позавчера)\b"
)
OPTIONAL_DATE = (r"(?:\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|"
                 r"сентября|октября|ноября|декабря)\s+)?")
CLOCK_RANGE = rf"\b{OPTIONAL_DATE}\d{{1,2}}:\d{{2}}\s*(?:до|[-–—])\s*{OPTIONAL_DATE}\d{{1,2}}:\d{{2}}\b"
SEARCH_WINDOW_REQUEST = (
    r"\b(?:выполнить|запустить|прогнать|пересчитать|сделать|найти|искать|поискать|посмотреть|показать|"
    r"вывести|получить|проверить|отобрать|выбрать|задать)\b|"
    r"\A\s*(?:поисковый\s+)?(?:поиск|запрос|события)\s+(?:за\b|последн|сегодня\b|вчера\b|позавчера\b)"
)
SEARCH_RUNTIME = r"\b(?:(?:время|длительност\w*)\s+(?:выполнени|обработк)\w*|дольше|быстрее|ускор\w*)\b"
DASHBOARD_WINDOW_REQUEST = SET_TIME + rf"|(?s:\A(?=.*{TIME_WINDOW}).*\b(?:посмотреть|показать|отобразить|распространить)\b)"
FIELD = r"\b(?:fields|пол[еяй]\w*|столб(?:ец|ц\w*)|колон\w*)\b"
COLUMN = r"\b(?:fields|столб(?:ец|ц\w*)|колон\w*)\b"
AGGREGATE = r"\b(?:aggs|агрег\w*|сгрупп\w*|группиров\w*|подсчет\w*|посчита\w*)\b"
GROUP_RESULT = r"\b(?:групп\w*|счетчик\w*|вычисленн\w*|агрегат\w*)\b"
FILTER = r"\b(?:фильтр\w*|отфильтр\w*|убр(?:ать|ал\w*)|убира\w*|остав(?:ить|ля\w*)|исключить|отобрать|отсе(?:чь|ка\w*)|where)\b"
ROLE = r"\b(?:рол(?:ь|и|ей|ями|ям|ях|ью)|rbac)\b"
PERMISSION = r"\b(?:прав(?:а|о|ом|ами|ах)|разреш\w*|доступ\w*|привилег\w*|позвол\w*)\b"
FOLLOWUP = {
    "role-create": (r"\bи\s+(?:как|где)\s+(?:там\s+|для\s+нее\s+|в\s+ней\s+)?"
                    r"(?:зада\w*|настро\w*|выбра\w*)\s+(?:ей\s+|ее\s+)?(?:разрешения|права)\s*[?.!]?\s*$"),
    "dashboard-filter": r"\bи\s+как\s+проверить\s+связь\s*[?.!]?\s*$",
    "search-history-actions": (r"\bв\s+избранно\w*\s+и\s+где\s+(?:потом\s+)?(?:его|их)\s+"
                               r"(?:посмотреть|смотреть|найти)\s*[?.!]?\s*$"),
}
FILTER_TOKEN = r"\b(?:(?:системн|техническ|служебн)\w*\s+им\w*|токен\w*)\b"
DASHBOARD_READ = r"\b(?:чтени\w*|только\s+просмотр\w*)\b"
INDEX = r"\bиндекс\w*\b"
INDEX_TEMPLATE = r"\b(?:шаблон\w*\s+индекс\w*|индексн\w*\s+шаблон\w*|index_template)\b"
CREATE_INDEX = (
    r"\b(?:созд\w*|завед\w*|завод\w*|завести)(?:\s+\w+){0,4}\s+индекс\w*\b|"
    r"\bиндекс\w*(?:\s+\w+){0,3}\s+(?:созд\w*|завод\w*|завести)\b|\bcreate_index\b|\bindices:admin/create\b"
)
READ_INDEX = r"\b(?:чита\w*|чтен\w*|просмотр\w*|просматрива\w*|поиск\w*)\b"
USER = r"\b(?:пользоват\w*|сотрудни\w*|учетн\w*|аккаунт\w*|backend[ -]рол\w*)\b"
USER_ROLE = r"\b(?:назнач\w*|привяз\w*|сопостав\w*|выдат\w*|добав\w*|дать)\b"
SEARCH_RESULT = SEARCH + r"|\b(?:результат\w*|конвейер\w*)\b"
COLUMN_CHART = r"\b(?:столбчат\w*|column\s+chart)\b|(?=.*\bдиаграмм\w*)(?=.*\bстолбц\w*)"
HISTORY = r"\bистори\w*\b"
HISTORY_NAVIGATION = (
    r"\A\s*(?:где|как)\s+(?:можно\s+)?(?:открыть|найти|посмотреть)\s+историю"
    r"(?:\s+(?:поиска|(?:поисковых\s+)?запросов))?[.!?]*\s*\Z"
)
FIRST_RESULTS = r"\bперв(?:ые|ых)\b"
HEATMAP = r"\b(?:heatmap|теплов\w*\s+карт\w*)\b"
LEGEND = r"\bлегенд\w*"
LEGEND_POSITION = r"\b(?:слева|справа|снизу|вниз|под\s+график\w*)\b"
LEGEND_ACTION = (
    r"\b(?:перенести|переместить|расположить|поменять|изменить|скрыть|убрать|показать|включить|отключить)"
    r"(?:\s+\w+){0,2}\s+легенд\w*|"
    rf"{LEGEND}[^.!?]{{0,40}}{LEGEND_POSITION}"
)
HISTORY_ORDER = (
    r"\b(?:отсортир\w*|сортир\w*|упорядоч\w*)\b[^.!?]{0,65}"
    r"\b(?:таблиц\w*\s+истори\w*|(?:по\s+)?дат[еуы]\s+запуска)\b|"
    r"\bтаблиц\w*\s+истори\w*[^.!?]{0,40}\b(?:по\s+дат[еуы]|от\s+нов\w*\s+к\s+стар\w*)\b"
)
LOCAL_TIME_FILTER = r"\b(?:timetoken|(?:локальн|независим|собственн)\w*\s+временн\w*\s+фильтр\w*)\b"
SLIDING_STATS = r"\bскользящ\w*\s+(?:средн|сумм|окн)\w*"
SLIDING_STATS_REQUEST = rf"\b(?:нужн\w*|посчитать|рассчитать|вычислить|получить)\b[^.!?]{{0,45}}{SLIDING_STATS}"
INDEX_SCOPE = (
    r"\b(?:dls|fls|анонимизац\w*|хешировани\w*)\b|"
    r"\b(?:безопасност\w*|доступ\w*|ограничени\w*|фильтр\w*)\s+на\s+уровне\s+(?:документ|пол[еяй])\w*|"
    r"\b(?:только|лишь)\s+(?:для\s+)?(?:отдельн\w+\s+)?(?:документ|пол[еяй])\w*\b"
)
TECH_NAME = r"@?[a-z_][a-z_0-9]*(?:\.[a-z_][a-z_0-9]*)*"
TABLE_COLUMN_ORDER = (
    rf"\bпорядок\b[^.!?]{{0,35}}\bтаблиц\w*\b[^!?]{{0,50}}\b"
    rf"сначала\s+{TECH_NAME}\s*,\s*(?:затем|потом)\s+{TECH_NAME}\b"
)
EARLIER_QUERY = (
    r"\b(?:ранее|предыдущ\w*|прошл\w*|прежн\w*|стар\w*)\b[^.!?]{0,30}\b(?:поиск|запрос)\w*|"
    r"\bзапрос\w*\b[^.!?]{0,45}\bназад\b|"
    r"\b(?:список|перечень)\s+(?:(?:уже|ранее)\s+)?выполненн\w*\s+(?:поисков\w*\s+)?запрос\w*\b|"
    r"\bзапрос\w*\b[^.!?]{0,40}\bуже\s+отработал\w*\b"
)


# A documented operation takes precedence over a generic note about the same
# screen or data. Ambiguous operations still use the same fallback as other topics.
OPERATION_TOPICS = {
    "role-create": ("access", (ROLE, r"\b(?:создать|создание|добавить|завести)\s+(?:(?:нов\w+|с\s+нуля)\s+)?рол\w*"), ()),
    "column-orientation": (
        "dashboards", (COLUMN_CHART, r"\b(?:ориентац|вертикальн|горизонтальн|направлени|повернут)\w*|"
                       r"\b(?:колонк|столбц)\w*\s+(?:шл|ид|росл|раст)\w*\s+вверх\b"), (),
    ),
    "heatmap-color": (
        "dashboards",
        (HEATMAP, r"\b(?:цвет|раскрас|окрас|окраш|палитр|порог)\w*"), (),
    ),
    "column-legend": (
        "dashboards", (COLUMN_CHART, LEGEND + rf"|\bподпис\w*\s+серий\b[^.!?]{{0,50}}{LEGEND_POSITION}"), (),
    ),
    "search-eval": (
        "search",
        (SEARCH_RESULT,
         r"\beval\b|\bнов\w*\s+(?:поле|колонк\w*|метк\w*)\b|"
         r"\b(?:добавить|добавьте|добавля\w*|создать|вычислить|получить|приписать|нужн\w*)\b"
         r"(?:\s+[\w.-]+){0,7}\s+(?:поле|колонк[ау]|метк[ау])\b|"
         r"\bпомети\w*\s+(?:\w+\s+){0,4}полем\b",
         r"\b(?:eval|значени\w*|текст\w*|строк\w*|числ\w*|вычисл\w*|из\s+суммы)\b|="),
        (r"\beval\b",),
    ),
    "search-rename": (
        "search",
        (r"\brename\b|\bпереимен\w*|\b(?:меня|поменя|измен|замени|смени)\w*\s+(?:(?:именно|оба)\s+)?им(?:я|ен\w*)\b|"
         rf"\b{TECH_NAME}[»\x60]?\s+(?:хочу|нужно|надо)\s+назвать\s+[«\x60]?{TECH_NAME}\b",
         SEARCH_RESULT + r"|\b(?:поле|полей|rename|результирующ\w*\s+таблиц\w*)\b"), (r"\brename\b",),
    ),
    "search-dedup": (
        "search",
        (r"\bdedup\b|\b(?:дубл|дедуплиц|повторяющ|неповторяющ)\w*|"
         r"\bповтор(?:ы|ов|ам|ами|ах)\b|\bуникальн\w*\s+сочетан\w*",
         SEARCH_RESULT + r"|\bdedup\b"), (r"\bdedup\b",),
    ),
    "search-table": (
        "search",
        (SEARCH_RESULT + r"|\btable\b",
         r"\btable\b|\b(?:сформирова|сдела|построи|получи|собира)\w*.{0,30}\bтаблиц\w*|"
         r"\bтаблиц\w*.{0,50}\b(?:колон\w*|пол[еяй]\w*|как\s+получить)\b|" + TABLE_COLUMN_ORDER,
         r"\b(?:table|колон\w*|пол[еяй]\w*|таблиц\w*\s+из)\b|" + TABLE_COLUMN_ORDER), (r"\btable\b",),
    ),
    "search-stats": (
        "search",
        (r"\bstats\b|\b(?:статистик|статистическ)\w*|\b(?:числ[оауе]|количеств\w*)\s+(?:уникальн|разн|различн)\w*|"
         r"\b(?:средн|максимум|минимум|посчитат|посчита|подсчитат)\w*.{0,70}\b(?:отдельно|(?:по|на)\s+кажд\w*)\b",
         r"\b(?:stats|средн\w*|максимум|минимум|максимальн\w*|минимальн\w*|посчита\w*|подсчита\w*|сколько|числ[оауе]|количеств\w*)\b"),
        (r"\bstats\b",),
    ),
    "search-timechart": (
        "search",
        (r"\btimechart\b|\b(?:график|ряд)\w*.{0,65}\b(?:событи|вход)\w*.{0,35}\b(?:по\s+дням|с\s+шагом|каждые|по\s+часам)\b",),
        (r"\btimechart\b",),
    ),
    "search-history-actions": (
        "search",
        (HISTORY, r"\b(?:поиск|запрос|поисков)\w*",
         r"\b(?:избранн|подели|ссылк|подстав|отфильтров)\w*|\bвернуть\s+(?:содержимое|текст)\b|"
         r"\bперенест\w*\s+(?:(?:его|ее)\s+)?текст(?:\s+запрос\w*)?\s+в\s+(?:текущ\w*\s+)?строк\w*"), (),
    ),
}


# Each topic requires evidence for the requested operation. Extra signals
# distinguish related notes when a ticket mentions the same object twice.
TOPICS = {
    "search-period": ("search", (TIME + "|" + CLOCK_RANGE, SET_TIME, SEARCH_INTERFACE), (r"\bзапрос\w*",)),
    "search-events": (
        "search",
        (r"\b(?:событи|запис)\w*", r"\b(?:раскры(?:ть|ва\w*)|развернуть|открыть|посмотреть|глянуть|увидеть)\b",
         r"\b(?:пол[еяй]\w*|подробност\w*|раскрыть|открыть\s+(?:отдельн\w+\s+)?(?:событи|запис)\w*)|"
         rf"\bзначени\w*\s+[«\x60]?{TECH_NAME}\b",
         SEARCH),
        (r"\b(?:конкретн\w*|отдельн\w*|одн\w*|раскрыть|развернуть)\b", r"\bзначени\w*\s+пол[еяй]"),
    ),
    "search-fields": (
        "search",
        (FIELD, r"\b(?:остав\w*|скры\w*|спрятать|убра\w*|показ\w*|показыва\w*\s+только|вывести|отобраз\w*|выбрать|ограничить)\b|"
         r"\bсократ\w*[^.!?]{0,40}\bдо\s+одн\w*\s+(?:столбц|колонк|пол)\w*|"
         r"\bостальн\w*\s+(?:пол[еяй]|колонк\w*)\s+выводить\s+не\s+надо\b",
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
        (FIRST_RESULTS + r"|\b(?:head|огранич\w*|лимит\w*)\b",
         r"\b(?:строк\w*|результат\w*|событи\w*|выдач\w*|head)\b", SEARCH),
        (r"\bhead\b", FIRST_RESULTS),
    ),
    "search-history": (
        "search",
        (HISTORY + "|" + EARLIER_QUERY, SEARCH + "|" + HISTORY_NAVIGATION,
         r"\b(?:истори\w*|запуст\w*|повтор\w*|выполненн\w*|отработал\w*|воспользова\w*|"
         r"вернуть\w*|снова|искать)\b"),
        (HISTORY,),
    ),
    "dashboard-panel": (
        "dashboards",
        (DASHBOARD, r"\b(?:график|визуализац|диаграмм)\w*",
         r"\b(?:добавить|перенести|разместить|вывести|поме(?:сти|ща)\w*)\b|"
         r"\bсохранить\b[^.!?]{0,35}\bпанел\w*\b",
         r"\b(?:поиск|результат|вкладк)\w*|\bпосле\s+запрос\w*|\bв\s+[«\"]?визуализаци\w*"),
        (r"\bвизуализац\w*",),
    ),
    "dashboard-period": ("dashboards", (DASHBOARD, TIME + "|" + TIME_WINDOW, DASHBOARD_WINDOW_REQUEST),
                         (r"\bвременн\w*\s+фильтр",)),
    "dashboard-filter": (
        "dashboards",
        (DASHBOARD, r"\b(?:фильтр|селектор)\w*", FILTER_TOKEN + r"|\b(?:подстав\w*|связ\w*|запрос\w*)\b",
         r"\b(?:связать|подставить|подключить|передать|записать|вставить|настроить|как\s+сделать)\b|"
         r"\bчто\s+(?:должно\s+|будет\s+)?стоять\s+в\s+запросе\b"),
        (FILTER_TOKEN, r"\bзапрос\w*"),
    ),
    "dashboard-access": (
        "dashboards",
        (DASHBOARD, PERMISSION + "|" + DASHBOARD_READ,
         r"\b(?:настро\w*|выда\w*|выбрать|предостав\w*|разреш\w*|дать|откры\w*|включ\w*|чтени\w*|запис\w*|редактир\w*)\b"),
        (ROLE, r"\b(?:чтен|запис|редактир|просмотр)\w*"),
    ),
    "role-index-create": ("access", (INDEX + r"|\bcreate_index\b", CREATE_INDEX, ROLE + "|" + PERMISSION), (ROLE, PERMISSION)),
    "role-index-read": ("access", (INDEX, READ_INDEX, ROLE + "|" + PERMISSION), (ROLE, PERMISSION)),
    "role-assign": ("access", (ROLE, USER, USER_ROLE), (r"\b(?:назнач|привяз|сопостав)\w*",)),
    **OPERATION_TOPICS,
}


# A matching object can still be the context for an undocumented operation.
# In those cases the related article would only answer part of the request.
SOURCE_EXCLUSIONS = {
    "search-events": (
        r"\bmvexpand\b|\bразверну\w*\s+(?:массив|многозначн|мультизначн)\w*|"
        r"(?s:\A(?=.*\b(?:массив|многозначн|мультизначн)\w*\b).*"
        r"\b(?:событи|строк)\w*\s+(?:для|на)\s+кажд\w*)"
    ),
    "search-stats": (
        r"\b(?:eventstats|streamstats)\b|" + SLIDING_STATS + "|"
        r"\bне\s+(?:сворачива\w*|схлопыва\w*)\s+(?:событи|строк|результат)\w*|"
        r"\bсохран\w*\s+(?:все\s+)?исходн\w*\s+(?:событи|строк)\w*"
    ),
    "search-timechart": r"\btimeaggs\b|\bвместо\s+[\x60«]?timechart\b|\bна\s+стороне\s+хранилищ\w*\b",
    "search-fields": (
        rf"\bfields\s+-\s*(?:[«'\x60\"]?{TECH_NAME}\b|\*)|"
        rf"\b(?:исключить|скрыть|убрать)\s+только\s+(?:(?:пол[еяй]|колонк\w*)\s+)?[«\x60]?{TECH_NAME}\b|"
        r"\bостав\w*\s+все\s+(?:поля\s+)?кроме\b|"
        r"\bостальн\w*\s+(?:поля|колонки|столбцы)\s+(?:остав|сохран)\w*"
    ),
    "heatmap-color": LEGEND_ACTION,
    "column-legend": r"\b(?:обрез|укорот|сократ)\w*\s+(?:длинн\w*\s+)?(?:текст|подпис)\w*",
    "column-orientation": (
        r"\b(?:нужн\w*|добавить|включить|показать|настроить)\s+(?:\w+\s+){0,2}"
        r"(?:ползун\w*|обзорн\w*\s+шкал\w*|шкал\w*\s+предварительн\w*\s+просмотр\w*)\b"
    ),
    "dashboard-filter": (
        LOCAL_TIME_FILTER + r"|\b(?:настроить|добавить|включить|создать|изменить|задать)\s+(?:\w+\s+){0,2}"
        r"динамическ\w*\s+(?:опци|значени)\w*|"
        r"\b(?:брать|получать|строить|сформировать|заполнять|обновлять)\s+(?:\w+\s+){0,2}"
        r"(?:список|вариант\w*)\s+значени\w*[^.!?]{0,40}\b(?:из|по)\s+(?:\w+\s+){0,3}запрос\w*\b"
    ),
    "dashboard-period": LOCAL_TIME_FILTER,
    "search-sort": (
        rf"(?s:\A(?=.*{FIRST_RESULTS}).*\bпосле\s+(?:сортировк\w*|sort)\b)|"
        rf"(?s:\A(?=.*{HISTORY}).*(?:{HISTORY_ORDER}))"
    ),
    "search-history": HISTORY_ORDER,
    "search-history-actions": HISTORY_ORDER,
    "role-index-create": INDEX_TEMPLATE + "|" + INDEX_SCOPE,
    "role-index-read": INDEX_TEMPLATE + "|" + INDEX_SCOPE,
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

    # An error record returned in the event list does not mean the query failed.
    incident_text = re.sub(ERROR_IN_RESULTS, "", question)
    if re.search(INCIDENT, incident_text) or any(
        re.search(pattern, question) for pattern in (OUTSIDE_OR_PRIVATE, PAST_ACTION, SLIDING_STATS_REQUEST)
    ):
        return category, None

    search_context = category != "dashboards" or re.search(SEARCH_INTERFACE, question)
    candidates = []
    for source, (topic_category, required, signals) in TOPICS.items():
        if topic_category == "search" and not search_context:
            continue
        exclusion = SOURCE_EXCLUSIONS.get(source)
        if exclusion and re.search(exclusion, question):
            continue
        if all(re.search(pattern, question) for pattern in required):
            score = (source in OPERATION_TOPICS, sum(bool(re.search(pattern, question)) for pattern in signals))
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
    followup = FOLLOWUP.get(source)
    separate_questions = re.sub(followup, "", question) if followup else question
    if len(candidates) > 1 and (candidates[1][0] == score or re.search(SECOND_QUESTION, separate_questions)):
        return category, None
    if re.search(r"\bи\s+(?:как|где|какие\s+права)\b", separate_questions):
        return category, None
    return topic_category, source
