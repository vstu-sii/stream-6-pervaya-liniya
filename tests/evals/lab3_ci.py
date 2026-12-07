"""Check deterministic regressions through the API with a local model fixture."""

import argparse
import json
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

from lab3 import (
    DATASETS, KNOWLEDGE_PATH, MODEL_ID, BaselineGenerator, SlowModel, TraceLog,
    create_server, load_dataset, measure_mvp, measure_mvp_queue_count, serve,
)

DETAILED_REPLIES = {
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
    expected = {key: case[key] for key in ("action", "queue", "source_note")}
    expected["status"] = 400 if case["action"] == "invalid_input" else 201
    expected["draft"] = draft
    errors = [
        f"{key}: expected {value!r}, got {actual.get(key)!r}"
        for key, value in expected.items() if actual.get(key) != value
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
    return expected, statuses, errors


def run(dataset):
    cases, _, notes = load_dataset(dataset)
    cases = [case for case in cases if case["split"] == "test"]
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
            case["input"]: DETAILED_REPLIES.get(case["id"], notes[case["source_note"]]["text"])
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
                    "expected": expected,
                    "actual": {key: actual.get(key) for key in expected},
                    "model_attempts": statuses,
                    "errors": errors,
                })
            expected_cards = sum(case["queue"] is not None for case in cases)
            actual_cards = measure_mvp_queue_count(opener, normal_url, fault_url)
    passed = sum(not row["errors"] for row in results)
    return {
        "dataset": dataset,
        "dataset_sha256": sha256(DATASETS[dataset].read_bytes()).hexdigest(),
        "split": "test",
        "mode": "local_http_fixture",
        "summary": {
            "passed": passed,
            "total": len(cases),
            "required_passed": len(cases),
            "expected_queue_cards": expected_cards,
            "actual_queue_cards": actual_cards,
        },
        "passed": passed == len(cases) and expected_cards == actual_cards,
        "cases": results,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", choices=("v2", "v3"), default="v3")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run(args.dataset)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for case in report["cases"]:
        for error in case["errors"]:
            print(f"{case['id']}: {error}")
    summary = report["summary"]
    print(f"{summary['passed']}/{summary['total']} cases passed. "
          f"Queue cards: {summary['actual_queue_cards']}/{summary['expected_queue_cards']}.")
    raise SystemExit(0 if report["passed"] else 1)
