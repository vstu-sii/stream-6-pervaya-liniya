"""Check the course checklist and initial dataset with the standard library."""

import json
import re
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
CRITERIA_COUNTS = (13, 15, 14, 19, 15, 14, 14)
CRITERION_ROW = re.compile(r"^\| (\d+\.\d{2}) \|", re.MULTILINE)
REQUIRED_FIELDS = {"id", "input", "category", "queue", "action", "source", "expected"}
CATEGORIES = {"search", "dashboards", "out_of_scope"}
QUEUES_BY_ACTION = {"draft_reply": "first_line", "escalate": "specialist"}


def check_criteria():
    checklist = (ROOT / "course/criteria.md").read_text(encoding="utf-8")
    actual = CRITERION_ROW.findall(checklist)
    expected = [
        f"{lab}.{number:02d}"
        for lab, count in enumerate(CRITERIA_COUNTS, start=1)
        for number in range(1, count + 1)
    ]
    if actual != expected:
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        raise ValueError(f"Карта: пропуски {missing}, лишние строки {extra}. Проверьте порядок и дубли.")
    return len(actual)


def check_dataset():
    path = ROOT / "data/golden/lab1.jsonl"
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    if len(cases) < 10:
        raise ValueError("Для первой лабораторной нужно хотя бы 10 примеров")

    seen_ids = set()
    for number, case in enumerate(cases, start=1):
        if not isinstance(case, dict) or set(case) != REQUIRED_FIELDS:
            raise ValueError(f"Строка {number}: поля не соответствуют плану набора")
        if any(
            not isinstance(case[key], str) or not case[key].strip()
            for key in REQUIRED_FIELDS - {"source"}
        ):
            raise ValueError(f"Строка {number}: обязательные текстовые поля должны быть заполнены")
        if not re.fullmatch(r"SM-\d{3}", case["id"]) or case["id"] in seen_ids:
            raise ValueError(f"Строка {number}: идентификатор некорректен или повторяется")
        seen_ids.add(case["id"])
        if case["category"] not in CATEGORIES:
            raise ValueError(f"Строка {number}: неизвестная категория")
        if QUEUES_BY_ACTION.get(case["action"]) != case["queue"]:
            raise ValueError(f"Строка {number}: действие не соответствует очереди")

        source = case["source"]
        if case["action"] == "draft_reply":
            link = urlsplit(source) if isinstance(source, str) else None
            if link is None or link.scheme != "https" or link.netloc != "docs.smartmonitor.ru":
                raise ValueError(f"Строка {number}: черновику ответа нужна публичная ссылка Smart Monitor")
        elif source is not None:
            raise ValueError(f"Строка {number}: у передачи специалисту источник должен быть null")

    if {case["action"] for case in cases} != set(QUEUES_BY_ACTION):
        raise ValueError("В наборе должны быть и черновики ответа, и передачи специалисту")
    return len(cases)


if __name__ == "__main__":
    print(f"Карта критериев: {check_criteria()} строк")
    print(f"Эталонный набор: {check_dataset()} заявок")
