"""Render documented instructions with constrained parameters from the ticket."""

import re


FIELD = r"@?[A-Za-z_][A-Za-z_0-9]{0,39}(?:\.[A-Za-z_][A-Za-z_0-9]{0,39}){0,6}"
NAME = r"[A-Za-z_0-9][A-Za-z_0-9.-]{0,62}[A-Za-z_0-9]|[A-Za-z_0-9]"
END = r"(?:[.]?(?=\s|$|[,!?;»]))"
F = rf"[\x60«]?({FIELD})[\x60»]?{END}"
N = rf"[\x60«]?({NAME})[\x60»]?{END}"
FIELDS = rf"((?:[\x60«]?{FIELD}[\x60»]?)(?:\s*(?:,\s*(?:и\s+)?|\bи\b)\s*(?:[\x60«]?{FIELD}[\x60»]?)){{1,15}}){END}"
NUMBER = r"-?\d{1,9}(?:[.,]\d{1,6})?(?![\w]|[.,]\d|\s*[-+*/])"
INDEX_NAME = r'[\x60«]?([A-Za-z0-9_*?][A-Za-z0-9_.?*-]{0,62}?)[\x60»]?(?=[.,]?(?:\s|$|[!?]))'
DASHBOARD_LABEL = r'\bдашборд\w*\s+[«"]([\w .()\-]{1,65})[»"]'
CLOCK = r"(?:[01]?\d|2[0-3]):[0-5]\d"
CALENDAR_DAY = (r"\b(?:0?[1-9]|[12]\d|3[01])\s+(?:января|февраля|марта|апреля|мая|июня|"
                r"июля|августа|сентября|октября|ноября|декабря)\b")
COLUMN_LIST = r"\b(?:колон(?:к\w*|ок)\s*[:,]?\s+(?:должны\s+идти\s+как\s+|[-—–]\s*)?|таблиц\w*\s+из\s+)"
SMALL_NUMBERS = {
    "один": "1", "одного": "1", "два": "2", "двух": "2", "три": "3", "трех": "3",
    "четыре": "4", "четырех": "4", "пять": "5", "пяти": "5", "шесть": "6",
    "шести": "6", "семь": "7", "семи": "7", "восемь": "8", "восьми": "8",
    "девять": "9", "девяти": "9", "десять": "10", "десяти": "10",
    "двое": "2", "трое": "3", "четверо": "4",
}
COUNT = r"\b(?:[1-9]\d{0,5}|" + "|".join(SMALL_NUMBERS) + r")\b"
RECENT_COUNT = rf"\b(?:за\s+(?:(?:последн|прошедш)\w*\s+)?|(?:последн|прошедш)\w*\s+)({COUNT})\s+"
EACH_GROUP = r"\b(?:по|на|для)\s+кажд\w*(?:\s+(?:пол|зон|групп|узл|сервис|регион|подразделен)\w*)?\s+"


def captures(pattern, text):
    match = re.search(pattern, text, re.I)
    return match.groups() if match else ()


def names(text, introducer):
    introducer = f"(?:{introducer})"
    if found := captures(introducer + FIELDS, text):
        return ", ".join(re.findall(FIELD, found[0]))
    if found := captures(introducer + F, text):
        return found[0]
    return ""


def window(text, source):
    tail = (" Затем нажмите «Обновить»." if source == "search-period"
            else " Изменятся панели, которые используют этот фильтр.")
    place = ("В верхнем фильтре времени раздела «Поиск»" if source == "search-period"
             else "Во временном фильтре в левом верхнем углу дашборда")
    if found := captures(rf"\bс\s+({CALENDAR_DAY}\s+{CLOCK})\s+до\s+({CALENDAR_DAY}\s+{CLOCK})(?![\d:])", text):
        return f"{place} задайте абсолютный интервал с {found[0]} до {found[1]}. Примените интервал.{tail}"
    if found := captures(RECENT_COUNT + r"минут\w*\b", text):
        value = SMALL_NUMBERS.get(found[0], found[0])
        return f"{place} задайте относительное начало на {value} мин назад и конец в текущий момент.{tail}"
    if re.search(r"\b(?:за|последн\w*|прошедш\w*)\s+полтора\s+часа\b", text, re.I):
        return f"{place} задайте относительное начало на 90 мин назад и конец в текущий момент.{tail}"
    if found := captures(RECENT_COUNT + r"суток\b", text):
        hours = 24 * int(SMALL_NUMBERS.get(found[0], found[0]))
        return f"{place} задайте относительное начало на {hours} ч назад и конец в текущий момент.{tail}"
    if re.search(r"\bс\s+начала\s+(?:текущ|эт)\w*\s+недели\s+до\s+(?:настоящ|текущ)\w*\s+момента\b", text, re.I):
        return f"{place} задайте интервал с начала текущей недели до текущего момента.{tail}"
    for pattern, label in ((r"\b(?:за|на)\s+позавчера\b", "календарный день позавчера"),
                           (r"\b(?:за|на)\s+вчера\b|\bвчерашн\w*\s+день\b", "вчерашний день"),
                           (r"\b(?:за|на)\s+сегодня\b|\bтекущ\w*\s+день\b", "текущий день"),
                           (r"\b(?:прошл|предыдущ)\w*\s+недел\w*\b", "предыдущую неделю"),
                           (r"\b(?:прошл|предыдущ)\w*\s+календарн\w*\s+месяц\w*\b", "прошлый календарный месяц")):
        if re.search(pattern, text, re.I):
            return f"{place} выберите {label}.{tail}"
    return None


def comparison(text):
    operators = {
        "выше": (">", "<="), "больше": (">", "<="), "ниже": ("<", ">="), "меньше": ("<", ">="),
        "не выше": ("<=", ">"), "не больше": ("<=", ">"), "не ниже": (">=", "<"), "не меньше": (">=", "<"),
        ">": (">", "<="), ">=": (">=", "<"), "<": ("<", ">="), "<=": ("<=", ">"),
    }
    found = re.search(
        rf"\b(?:где|поле|вычисленн\w*)\s+{F}\s*(>=|<=|>|<|(?:не\s+)?(?:выше|ниже|больше|меньше))\s*({NUMBER})",
        text, re.I,
    )
    if not found:
        return None
    name, operator, value = found.groups()
    clause = re.split(r"[!?]|\.(?=\s|$)", text[:found.start()])[-1]
    actions = re.findall(r"\b(?:исключ\w*|убира\w*|убрать|отброс\w*|отбрасыва\w*|удал\w*|отсе(?:чь|ка\w*)|"
                         r"остав(?:ить|лю|ляем|ляю|ьте)|сохран(?:ить|ю|яю|яем|ите))\b", clause, re.I)
    exclude = bool(actions and not actions[-1].lower().startswith(("остав", "сохран")))
    chosen = operators[" ".join(operator.lower().split())][exclude]
    return name, chosen, value.replace(",", ".")


def eval_draft(text):
    literal = r"[A-Za-z0-9_. -]{1,48}"
    if found := captures(rf'\b(?:полем?|колонк\w*|метк\w*)\s+{F}\s*(?:=\s*|со\s+строкой\s+)(?:"({literal})"|«({literal})»)', text):
        name, quoted, quoted_ru = found
        value = quoted if quoted is not None else quoted_ru
        return f"Используйте eval и присвойте новому полю {name} строку «{value}». Проверьте поле в результатах."
    if found := captures(rf"\b(?:поле|колонк\w*|метк\w*)\s+{F}\s+с\s+текстом\s+{N}", text):
        name, value = found
        return f"Используйте eval и присвойте новому полю {name} строку «{value}». Проверьте поле в результатах."
    if found := captures(rf"\b(?:поле|колонк\w*)\s+{F}\s*,?\s*(?:=\s*|равн\w*\s+числу\s+|со\s+значением\s+)({NUMBER})", text):
        name, value = found
        return f"Используйте eval и присвойте полю {name} число {value.replace(',', '.')}. Проверьте поле в результатах."
    if found := captures(rf"\bполе\s+{F}\s+из\s+суммы\s+{F}\s+и\s+{F}", text):
        return f"Используйте eval. Присвойте полю {found[0]} сумму полей {found[1]} и {found[2]}."
    if found := captures(
        rf"\bполе\s+{F}\s+(?:из\s+{F}\s+делени\w*\s+на|"
        rf"со\s+значением\s+частного\s*:\s*(?:\w+\s+)?из\s+{F}\s+поделить\s+на)\s+({NUMBER})", text
    ):
        target, source_field, quotient_field, divisor = found
        divisor = divisor.replace(",", ".")
        if float(divisor):
            return f"В eval присвойте полю {target} значение {source_field or quotient_field} / {divisor}."
    if re.search(r"\bиз миллисекунд в секунды\b|\bпереведя миллисекунды в секунды\b", text, re.I):
        if found := captures(rf"\bполе\s+{F}\s+из\s+{F}", text):
            return f"Используйте eval. Присвойте полю {found[0]} значение {found[1]}, делённое на 1000."
    return None


def rename_draft(text):
    explicit_pair = rf"(?:поле\s+)?{F}\s+в\s+{F}"
    pair_list = re.search(
        rf"\bпереименовать\s+({explicit_pair}(?:\s*(?:,\s*(?:и\s+)?|\bи\s+){explicit_pair}){{0,15}})",
        text, re.I,
    )
    if pair_list:
        pairs = re.findall(explicit_pair, pair_list[1], re.I)
        pair = ", ".join(f"{old} AS {new}" for old, new in pairs)
    elif found := captures(rf"\bимена\s+{F}\s+и\s+{F}\s+на\s+{F}\s+и\s+{F}", text):
        pair = f"{found[0]} AS {found[2]}, {found[1]} AS {found[3]}"
    elif found := captures(
        rf"{F}\s+(?:хочу|нужно|надо)\s+(?:назвать|показывать\s+как)\s+{F}"
        rf"(?:,\s*а\s+{F}\s+(?:[-—–]|как)\s+{F})?", text
    ):
        old, new, second_old, second_new = found
        pair = f"{old} AS {new}"
        if second_old and second_new:
            pair += f", {second_old} AS {second_new}"
    elif found := captures(rf"\bполе\s+{F}\s+вместо\s+{F}", text):
        new, old = found
        pair = f"{old} AS {new}"
    elif found := captures(
        rf"(?:\bполе\s+{F}\s+должно\s+(?:называться|стать)\s+{F}|"
        rf"\bвместо\s+{F}\s+нужно\s+(?:название|имя)\s+{F})", text
    ):
        old, new = (value for value in found if value is not None)
        pair = f"{old} AS {new}"
    else:
        return None
    return f"Используйте rename. Укажите исходное и новое имя через AS: {pair}."


def timechart_draft(text):
    timefield = captures(
        rf"\b(?:(?:временн\w*\s+(?:поле|колонка)|поле времени)\s+называется|"
        rf"(?:дата|метка\s+времени)\s+в\s+поле|по\s+(?:метке(?:\s+времени)?|(?:своей\s+)?дате))\s+{F}",
        text,
    )
    span = None
    if found := captures(rf"\b(?:с\s+шагом|каждые|через)\s+({COUNT})\s+(час\w*|минут\w*|день|дня|дней)\b", text):
        count, unit = found
        span = SMALL_NUMBERS.get(count, count) + {"ч": "h", "м": "m", "д": "d"}[unit[0].lower()]
    elif re.search(r"\bпо\s+дням\b", text, re.I):
        span = "1d"
    elif re.search(r"\bза\s+получасов\w*\s+интервал\w*\b", text, re.I):
        span = "30m"
    elif re.search(r"\b(?:с\s+шагом\s+(?:в\s+)?|кажд\w*\s+)четверть\s+часа\b", text, re.I):
        span = "15m"
    if not span and not timefield:
        return None
    group = names(text, EACH_GROUP + r"|\bотдельн\w*\s+сери\w*\s+для\s+")
    options = []
    if span:
        options.append(f"задайте span={span}")
    if timefield:
        options.append(f"укажите timefield={timefield[0]} для временной метки")
    if re.search(r"\b(?:числ\w*|количеств\w*|посчитать|подсчитать)\s+(?:событи\w*|вход\w*)", text, re.I):
        options.append("используйте count для числа событий")
    if group:
        options.append(f"добавьте группировку by по полю {group}")
    return f"В timechart {', '.join(options)}."


def sml(text, source):
    if source == "search-events" and (field := captures(rf"\bзначени\w*\s+(?:поля\s+)?{F}", text)):
        return ("В списке событий под гистограммой раскройте нужную запись. "
                f"Найдите поле {field[0]} среди полей раскрытой записи.")
    if source == "search-fields":
        chosen = names(text, r"\b(?:пол[еяй]|идентификатор(?:ом)?)\s*[:,]?\s+|\bинтересу\w*\s+только\s+|" + COLUMN_LIST)
        if not chosen:
            chosen = names(text, r"\bнужн\w*\s+")
        if chosen:
            return f"Используйте fields и перечислите через запятую поля: {chosen}. В выдаче останутся указанные поля."
    if source == "search-sort":
        chosen = names(text, r"\b(?:по\s+полю|поле|значени\w*|по\s+(?:убывани|возрастани)\w*\s+поле)\s+")
        down = re.search(r"\bпо\s+убывани\w*|\bот\s+большего\s+к\s+меньшему\b|"
                         rf"\bсам\w*\s+больш\w*\s+значени\w*\s+{FIELD}\s+(?:наверху|сверху|в\s+начале)\b|"
                         r"\bсам\w*\s+больш\w*[^.!?]{0,45}\bначал\w*", text, re.I)
        up = re.search(r"\bпо\s+возрастани\w*|\bот\s+а\s+до\s+я\b|\bот\s+самых\s+маленьких\b|"
                       rf"\bсам\w*\s+маленьк\w*\s+значени\w*\s+{FIELD}\s+(?:надо\s+показать\s+)?перв\w*\b|"
                       r"\bот\s+меньшего\s+к\s+большему\b", text, re.I)
        if chosen and bool(up) != bool(down):
            order = ("по убыванию, поставив минус перед именем поля" if down else "по возрастанию")
            return f"Используйте sort по полю {chosen} {order}."
    if source == "search-limit":
        found = captures(rf"\b(?:перв\w*|до|оставить)\s+({COUNT})\s+(?:строк\w*|результат\w*|событи\w*)\b", text)
        if not found:
            found = captures(rf"\bперв\w*\s+({COUNT})(?=[?!.]|$)", text)
        if found:
            value = SMALL_NUMBERS.get(found[0].lower(), found[0])
            return f"Используйте head и укажите {value} как количество первых строк результата."
    if source == "search-eval":
        return eval_draft(text)
    if source == "search-rename":
        return rename_draft(text)
    if source == "search-dedup":
        chosen = names(text, r"\b(?:по\s+(?:(?:полю|паре(?:\s+из)?)\s+)?|сочетани\w*\s+|повторяющ\w*\s+|совпал\w*\s+(?:и\s+)?)")
        if chosen:
            return f"Используйте dedup по указанным полям: {chosen}. Останутся уникальные записи по их значениям."
    if source == "search-table":
        chosen = names(text, COLUMN_LIST)
        if not chosen:
            ordered = re.search(
                rf"\b(?:сначала|в\s+перв\w*\s+столбц\w*\s+должен\s+быть)\s+"
                rf"({F}(?:\s*[,;]\s*(?:затем|потом|после\s+него|последн\w*)\s+(?:[-—–]\s+)?{F}){{1,15}})",
                text, re.I,
            )
            if ordered:
                chosen = ", ".join(re.findall(FIELD, ordered[1]))
        if chosen:
            return f"Используйте table и перечислите колонки: {chosen}."
        if found := captures(rf"\b(?:начинающ\w*\s+на|с\s+префиксом)\s+[\x60«]?({FIELD})\.[\x60»]?{END}", text):
            return f"Используйте table с маской {found[0]}.*. Так в таблицу войдут поля с этим префиксом."
    if source == "search-stats":
        grouping = names(text, EACH_GROUP + r"|\b(?:по\s+полю|в\s+разрезе)\s+")
        if grouping and re.search(r"\bчисло\s+(?:всех\s+)?событи\w*", text, re.I):
            return f"Используйте stats с count без аргумента и группировкой по {grouping} через by."
        for pattern, function in ((r"средн\w*\s+значени\w*", "avg"), (r"(?:максимум|максимальн\w*\s+величин\w*)", "max"),
                                  (r"(?:уникальн\w*|(?:разн|различн)\w*\s+значени\w*)", "dc")):
            if found := captures(rf"\b{pattern}\s+{F}", text):
                suffix = f" Для группировки по {grouping} используйте by." if grouping else ""
                return f"Используйте stats с функцией {function} по полю {found[0]}.{suffix}"
    if source == "search-timechart":
        return timechart_draft(text)
    return None


def heatmap_draft(text):
    instructions = []
    field = captures(rf"\bпо\s+полю\s+{F}", text)
    if not field:
        field = captures(rf"{F}\s+зада[её]т\s+цвет\b", text)
    if field:
        instructions.append(f"В параметре «Поле» выберите {field[0]}.")
    color_forms = {
        "синий": ("синий", "синяя", "синим", "синего"),
        "красный": ("красный", "красная", "красным", "красного"),
        "зелёный": ("зеленый", "зеленая", "зеленым", "зеленого"),
        "жёлтый": ("желтый", "желтая", "желтым", "желтого"),
        "белый": ("белый", "белая", "белым", "белого"),
        "чёрный": ("черный", "черная", "черным", "черного"),
    }
    colors = {form: name for name, forms in color_forms.items() for form in forms}
    color = "|".join(colors)
    normalized = text.lower().replace("ё", "е")
    if re.search(r"\b(?:диапазон|интервал|границ)\w*", text, re.I):
        intervals = re.finditer(
            rf"\b(?:(?:границ\w*|до)\s+({NUMBER})\s+({color})\b|({color})\s+до\s+({NUMBER}))",
            normalized,
        )
        interval_steps = []
        for interval in intervals:
            boundary, fill, leading_color, trailing_boundary = interval.groups()
            threshold = (boundary or trailing_boundary).replace(",", ".")
            interval_steps.append(f"{threshold} — {colors[fill or leading_color]}")
        if interval_steps:
            instructions.append(f"Выберите «Интервалы». Через «Добавить значение» задайте верхние границы и цвета: {'; '.join(interval_steps)}.")
        else:
            instructions.append("Выберите «Интервалы» и нажмите «Добавить значение» для каждого диапазона. "
                                "Укажите верхнюю границу и цвет диапазона.")
    else:
        palette = []
        for limit in (r"(?:минимума?|нижн\w*\s+(?:значени|кра)\w*)", r"(?:максимума?|верхн\w*(?:\s+(?:значени|кра)\w*)?)"):
            shade = captures(rf"\b({color})\s+для\s+{limit}\b", normalized)
            if not shade:
                shade = captures(
                    rf"\b{limit}\b\s*(?:(?:должен|должно|нужен|нужно|будет|быть|цвет)\s+){{0,3}}"
                    rf"(?:[-—–:]\s*)?\b({color})\b",
                    normalized,
                )
            palette.append(shade[0] if shade else None)
        if all(palette):
            low, high = (colors[shade] for shade in palette)
            instructions.append(f"Выберите «Минимум-Максимум». Цвет минимума — {low}, максимума — {high}.")
    if instructions:
        return "В настройках тепловой карты откройте «Цветовая схема». " + " ".join(instructions)
    return None


def dashboard(text, source):
    if source == "dashboard-filter":
        found = captures(rf"\b(?:(?:системн|техническ|служебн)\w*\s+им(?:я|енем)|фильтр)\s*(?::|—)?\s+{F}", text)
        if found:
            token = "$" + found[0] + "$"
            return (f"Подставьте токен {token} в запрос визуализации. Смените опцию фильтра "
                    "и проверьте, что панель использует выбранное значение.")
    if source == "dashboard-panel" and (label := captures(rf"\bсуществующ\w*\s+{DASHBOARD_LABEL}", text)):
        return ("Во вкладке «Визуализация» нажмите «Добавить на дашборд». "
                f"В диалоге выберите существующий дашборд «{label[0]}» и заполните остальные поля.")
    if source == "column-orientation":
        if re.search(r"\b(?:отключить|убрать)\s+вертикальн\w*|"
                     r"\b(?:хочу|нужн\w*|вернуть|сделать)\b[^.!?]{0,20}\bгоризонтальн\w*", text, re.I):
            return "В настройках столбчатой диаграммы откройте «Главная» и отключите «Вертикальное расположение»."
        rising = re.search(r"\b(?:колонк|столбц)\w*\s+(?:росл\w*|раст\w*|шл\w*|ид\w*)\s+вверх\b", text, re.I)
        if rising or (re.search(r"\bвертикальн\w*", text, re.I) and not re.search(r"\bгоризонтальн\w*", text, re.I)):
            return "В настройках столбчатой диаграммы откройте «Главная» и включите «Вертикальное расположение»."
    if source == "column-legend":
        place = "В настройках столбчатой диаграммы откройте вкладку «Легенда»."
        if re.search(r"\b(?:убрать|отключить|скрыть)\b", text, re.I):
            return f"{place} Отключите «Отображать легенду»."
        for pattern, label in ((r"\b(?:справа|с\s+правой\s+стороны)\b", "Справа"),
                               (r"\b(?:слева|с\s+левой\s+стороны)\b", "Слева"),
                               (r"\b(?:внизу|вниз|снизу)\b", "Снизу"), (r"\bсверху\b", "Сверху")):
            if re.search(pattern, text, re.I):
                return f"{place} В параметре «Расположение легенды» выберите «{label}»."
        if re.search(r"\b(?:включить|показать)\b", text, re.I):
            return f"{place} Включите «Отображать легенду»."
    if source == "heatmap-color":
        return heatmap_draft(text)
    return None


def access(text, source):
    role = captures(rf"\bрол(?:ь|и|ью|ю)\s+{N}", text)
    if source == "dashboard-access":
        label = captures(DASHBOARD_LABEL, text)
        target = f"дашборда «{label[0]}»" if label else "нужного дашборда"
        place = f"В списке дашбордов откройте меню {target} и выберите «Разрешения»."
        read = re.search(r"\b(?:чтени|просмотр)\w*|\bтолько\s+смотреть\b", text, re.I)
        edit = re.search(r"\b(?:редактир|запис)\w*", text, re.I)
        audience = f"роли {role[0]}" if role else "нужной роли"
        if read and not edit:
            return f"{place} Назначьте {audience} только «Чтение» и сохраните изменения."
        if edit and not read:
            return f"{place} Назначьте {audience} «Запись» и сохраните изменения."
    if source in {"role-index-read", "role-index-create"}:
        index = captures(rf"\bиндекс\w*\s+(?:с\s+(?:маской|именем)\s+)?{INDEX_NAME}", text)
        prefix = captures(rf"\bиндекс\w*\s+с\s+префиксом\s+{INDEX_NAME}", text)
        if index or role or prefix:
            selected = f"роль {role[0]}" if role else "нужную роль"
            target = index[0] if index else "имя или маску нужных индексов"
            if prefix:
                target = prefix[0] if prefix[0].endswith("*") else f"{prefix[0]}*"
            permission = ("выберите группу read для чтения" if source == "role-index-read"
                          else "добавьте отдельное разрешение indices:admin/create")
            return (f"Откройте {selected} в настройках безопасности. В разрешениях индексов "
                    f"укажите {target}, {permission} и сохраните роль.")
    if source == "role-assign" and role:
        if re.search(r"\bbackend[- ]рол\w*", text, re.I):
            backend_role = captures(rf"\bbackend[- ]рол\w*\s+{N}", text)
            member = f"backend-роль {backend_role[0]}" if backend_role else "backend-роль"
        elif re.search(r"\bвнутренн\w*\s+пользоват\w*", text, re.I):
            username = captures(rf"\bвнутренн\w*\s+пользоват\w*\s+{N}", text)
            member = f"внутреннего пользователя {username[0]}" if username else "внутреннего пользователя"
        else:
            return None
        return (f"Откройте роль {role[0]} в настройках безопасности. На вкладке «Назначенные пользователи» "
                f"нажмите «Назначить пользователей», выберите {member} и сохраните изменения.")
    if source == "role-create" and role:
        return ("В «Параметрах системы» откройте «Настройки безопасности» и «Роли». Нажмите «Создать роль», "
                f"задайте имя {role[0]}, укажите нужные разрешения и сохраните.")
    return None


def parameterized_draft(text, source):
    if source in {"search-period", "dashboard-period"}:
        return window(text, source)
    return sml(text, source) or dashboard(text, source) or access(text, source)
