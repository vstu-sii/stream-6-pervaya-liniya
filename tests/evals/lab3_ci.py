"""Check deterministic regressions through the API with a local model fixture."""

import argparse
import json
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

from lab3 import (
    DATASETS, KNOWLEDGE_PATH, MODEL_ID, BaselineGenerator, SlowModel, TraceLog,
    create_server, load_dataset, measure_mvp, measure_mvp_queue_count, serve,
)

DETAILED_REPLIES = {
    "SM-001": "В разделе «Поиск» на вкладке «Относительное» задайте начало на два часа назад и конец в текущий момент. Нажмите «Обновить».",
    "SM-012": "Откройте временной фильтр дашборда. Во вкладке «Относительное» задайте начало на три часа назад и конец в текущий момент.",
    "SM-024": "Используйте where после aggs. Оставьте группы, где счётчик больше или равен 10.",
    "SM-033": "Используйте fields и укажите поле user.",
    "SM-043": "Используйте fields и укажите поле client.ip.",
    "SM-044": "Во вкладке «Относительное» задайте начало на 5 часов назад и конец в текущий момент. Нажмите «Обновить».",
    "SM-047": "В поиске выберите абсолютный интервал за понедельник с 06:20 до 06:45. Нажмите «Обновить».",
    "SM-048": "Во вкладке «Относительное» задайте начало на семь часов назад и конец в текущий момент. Нажмите «Обновить».",
    "SM-051": "Используйте fields и укажите поле service.name.",
    "SM-052": "После aggs примените where к счётчику. Оставьте группы со значением не ниже 25.",
    "SM-053": "После агрегации примените where с условием total != 0.",
    "SM-054": "Нажмите «Добавить на дашборд» и выберите нужный существующий дашборд.",
    "SM-055": "Во временном фильтре на вкладке «Относительное» задайте начало на пять часов назад и конец в текущий момент.",
    "SM-057": "Подставьте токен $env_pick$ в запрос панели и проверьте смену значения.",
}
EXPECTED_TRACES = {
    "draft_reply": ["ok"],
    "manual_review": ["timeout"],
    "escalate": [],
    "invalid_input": [],
}


class FixtureModel(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.send_error(404)
            return
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        ticket = request["messages"][-1]["content"]
        draft = self.server.replies.get(ticket)
        payload = json.dumps({
            "choices": [{"message": {"content": json.dumps({"draft": draft})}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 8, "completion_tokens": 8},
        }).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def check_case(case, actual, traces, draft):
    expected = {key: case[key] for key in ("action", "queue", "category", "source_note")}
    expected["status"] = 400 if case["action"] == "invalid_input" else 201
    expected["draft"] = draft
    errors = [
        f"{key}: expected {value!r}, got {actual.get(key)!r}"
        for key, value in expected.items() if key != "category" and actual.get(key) != value
    ]
    statuses = [trace["status"] for trace in traces]
    if statuses != EXPECTED_TRACES[case["action"]]:
        errors.append(f"model attempts: expected {EXPECTED_TRACES[case['action']]!r}, got {statuses!r}")
    guidance = [
        message["content"] for trace in traces for message in trace["messages"] if message["role"] == "system"
    ]
    for term in case.get("required_context", ()):
        if not any(term in message for message in guidance):
            errors.append(f"missing in system context: {term!r}")
    if case["id"] == "SM-073" and "$team_code$" not in (actual.get("draft") or ""):
        errors.append("the approved draft must retain $team_code$")
    return expected, statuses, errors


def quality_gates(results, expected_cards, actual_cards, split):
    unsupported = [row for row in results if row["expected"]["action"] in {"escalate", "invalid_input"}]
    timeouts = [row for row in results if row["expected"]["action"] == "manual_review"]
    checks = {
        "matching_cases": (sum(not row["errors"] for row in results), len(results)),
        "unconfirmed_source_draft_or_call": (
            sum(bool(row["actual"]["draft"] or row["actual"]["source_note"] or row["model_attempts"])
                for row in unsupported),
            0,
        ),
        "timeout_fallback": (sum(not row["errors"] for row in timeouts), len(timeouts)),
        "confirmed_queue_cards": (actual_cards, expected_cards),
    }
    gates = {
        key: {"actual": actual, "required": required, "passed": actual == required}
        for key, (actual, required) in checks.items()
    }
    if split == "all":
        categorized = [row for row in results if row["expected"]["category"] is not None]
        matches = sum(row["actual"]["category"] == row["expected"]["category"] for row in categorized)
        minimum = ceil(0.95 * len(categorized))
        gates["category_match"] = {
            "actual": matches, "required": minimum, "total": len(categorized), "passed": matches >= minimum,
        }
    return gates


def fixture_reply(case, notes):
    if case["split"] == "holdout":
        return case["expected"]
    return DETAILED_REPLIES.get(case["id"], notes[case["source_note"]]["text"])


def run(dataset, split="test"):
    cases, _, notes = load_dataset(dataset)
    if split == "all":
        assert {case["split"] for case in cases} == {"dev", "test", "holdout"}, "missing dataset split"
    else:
        cases = [case for case in cases if case["split"] == split]
    assert {case["action"] for case in cases} == EXPECTED_TRACES.keys(), "missing test outcome"
    opener = build_opener(ProxyHandler({}))
    results = []
    with TemporaryDirectory() as workdir:
        directory = Path(workdir)
        trace_path = directory / "traces.jsonl"
        trace_log = TraceLog(trace_path, capture_payloads=True)
        trace_cursor = 0
        model = ThreadingHTTPServer(("127.0.0.1", 0), FixtureModel)
        model.replies = {
            case["input"]: fixture_reply(case, notes)
            for case in cases if case["action"] == "draft_reply"
        }
        with (
            serve(model) as model_url,
            serve(ThreadingHTTPServer(("127.0.0.1", 0), SlowModel)) as slow_url,
            serve(create_server("127.0.0.1", 0, directory / "normal.sqlite3",
                                BaselineGenerator(f"{model_url}/v1/chat/completions", MODEL_ID, 2, trace_log),
                                knowledge_path=KNOWLEDGE_PATH)) as normal_url,
            serve(create_server("127.0.0.1", 0, directory / "fault.sqlite3",
                                BaselineGenerator(f"{slow_url}/v1/chat/completions", MODEL_ID, 0.15, trace_log),
                                knowledge_path=KNOWLEDGE_PATH)) as fault_url,
        ):
            for case in cases:
                errors = []
                try:
                    base = fault_url if case.get("fault") == "generator_timeout" else normal_url
                    actual = measure_mvp(opener, base, case)
                except (AssertionError, OSError, RuntimeError, ValueError) as error:
                    actual = {}
                    errors.append(f"{type(error).__name__}: {error}")
                lines = trace_path.read_text(encoding="utf-8").splitlines() if trace_path.exists() else []
                traces = [json.loads(line) for line in lines[trace_cursor:]]
                trace_cursor = len(lines)
                expected, statuses, failures = check_case(case, actual, traces, model.replies.get(case["input"]))
                errors.extend(failures)
                results.append({
                    "id": case["id"],
                    "split": case["split"],
                    "expected": expected,
                    "actual": {key: actual.get(key) for key in expected},
                    "model_attempts": statuses,
                    "errors": errors,
                })
            expected_cards = sum(case["queue"] is not None for case in cases)
            actual_cards = measure_mvp_queue_count(opener, normal_url, fault_url)
    passed = sum(not row["errors"] for row in results)
    gates = quality_gates(results, expected_cards, actual_cards, split)
    return {
        "dataset": dataset,
        "dataset_sha256": sha256(DATASETS[dataset].read_bytes()).hexdigest(),
        "split": split,
        "mode": "local_http_fixture",
        "summary": {
            "passed": passed,
            "total": len(cases),
            "required_passed": len(cases),
            "expected_queue_cards": expected_cards,
            "actual_queue_cards": actual_cards,
        },
        "quality_gates": gates,
        "passed": all(gate["passed"] for gate in gates.values()),
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=("v2", "v3"), default="v3")
    parser.add_argument("--split", choices=("test", "all"), default="test")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.dataset, args.split)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for case in report["cases"]:
        for error in case["errors"]:
            print(f"{case['id']}: {error}")
    summary = report["summary"]
    print(f"{summary['passed']}/{summary['total']} cases passed. "
          f"Queue cards: {summary['actual_queue_cards']}/{summary['expected_queue_cards']}.")
    for name, gate in report["quality_gates"].items():
        observed = f"{gate['actual']}/{gate['total']}" if "total" in gate else gate["actual"]
        print(f"{name}: {observed}, required {gate['required']} ({'OK' if gate['passed'] else 'FAIL'})")
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()
