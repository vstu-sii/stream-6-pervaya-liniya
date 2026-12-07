"""Run the lab 3 MVP and Qwen with gold sources on the selected dataset."""

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from contextlib import contextmanager
from datetime import datetime, timezone
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter, sleep
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from app.server import ANALYSES_PATH, DECISIONS_PATH, KNOWLEDGE_PATH, create_server
from lab2_experiment import DATASET, load_inputs, read_jsonl
from ml.models.baseline import DEFAULT_URL, MODEL_ID, TOKEN_LIMIT, BaselineGenerator, GenerationError
from ml.tracing.jsonl import TraceLog

DATASETS = {"v1": DATASET, "v2": DATASET.with_name("lab3.jsonl"), "v3": DATASET.with_name("lab3-v3.jsonl")}


def normalized_ticket(value):
    return " ".join(re.findall(r"\w+", value.casefold().replace("ё", "е")))


def load_dataset(version):
    cases, workflows, notes = load_inputs(KNOWLEDGE_PATH, DATASETS[version])
    if version != "v1":
        historical_versions = ("v1", "v2") if version == "v3" else ("v1",)
        previous = [row for old in historical_versions for row in read_jsonl(DATASETS[old])]
        previous_ids = {row["id"] for row in previous}
        previous_inputs = {normalized_ticket(row["input"]) for row in previous if "input" in row}
        holdout = [row for row in cases if row["split"] == "holdout"]
        public_inputs = {normalized_ticket(row["input"]) for row in cases if row["split"] != "holdout"}
        fresh_inputs = {normalized_ticket(row["input"]) for row in holdout}
        assert any(row["action"] == "draft_reply" for row in holdout), "holdout needs answerable cases"
        assert len(fresh_inputs) == len(holdout), "duplicate holdout text"
        assert not fresh_inputs & (previous_inputs | public_inputs), "holdout text already used"
        assert not previous_ids & {row["id"] for row in holdout}, "previously evaluated case in holdout"
    for case in cases:
        if "required_context" not in case:
            continue
        terms = case["required_context"]
        assert case["split"] == "test" and case["action"] == "draft_reply", case["id"]
        assert isinstance(terms, list) and terms and all(
            isinstance(term, str) and term.strip() for term in terms
        ), case["id"]
    return cases, workflows, notes


class SlowModel(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        sleep(0.5)


@contextmanager
def serve(server):
    with server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}"
        finally:
            server.shutdown()
            worker.join()


def exchange(opener, base, path, method="GET", data=None):
    body = json.dumps(data).encode("utf-8") if data is not None else None
    request = Request(base + path, data=body, method=method, headers={"Content-Type": "application/json"})
    try:
        response = opener.open(request, timeout=30)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def measure_mvp(opener, base, case):
    started = perf_counter()
    status, analysis = exchange(opener, base, ANALYSES_PATH, "POST", {"ticket_text": case["input"]})
    duration = round((perf_counter() - started) * 1000)
    row = {"status": status, "api_ms": duration, "attempts": []}
    if status == 400:
        return {**row, "action": analysis["code"], "queue": None, "category": None, "source_note": None}
    if status != 201:
        raise RuntimeError(f"{case['id']}: unexpected analysis HTTP {status}: {analysis}")
    decision_path = f"{ANALYSES_PATH}/{analysis['id']}/decision"
    assert exchange(opener, base, decision_path)[0] == 404, case["id"]
    note = analysis.get("draft") or "Проверить заявку и записать следующий шаг."
    decision_status, card = exchange(opener, base, decision_path, "PUT", {"note": note})
    assert decision_status == 201 and card["ticket_text"] == case["input"].strip(), case["id"]
    assert card["note"] == note and card.get("source") == analysis.get("source"), case["id"]
    return {
        **row,
        "analysis_id": analysis["id"],
        "action": analysis["outcome"],
        "queue": card["queue"],
        "category": analysis["category"],
        "source_note": analysis.get("source", {}).get("id"),
        "draft": analysis.get("draft"),
        "reason": analysis["reason"],
    }


def gold_draft(generator, case, note):
    analysis_id = f"gold:{case['id']}"
    try:
        draft = generator.draft(analysis_id, case["input"], note["id"], note["text"])
    except GenerationError as error:
        return {"analysis_id": analysis_id, "status": error.status, "draft": None}
    return {"analysis_id": analysis_id, "status": "ok", "draft": draft}


def timing(values):
    ordered = sorted(values)
    if not ordered:
        return None
    return {"n": len(ordered), "median_ms": median(ordered), "p95_ms": ordered[math.ceil(0.95 * len(ordered)) - 1]}


def token_range(attempts, key):
    values = [attempt[key] for attempt in attempts if attempt[key] is not None]
    return {"min": min(values), "max": max(values)} if values else None


def score(rows):
    valid = [row for row in rows if row["expected"]["queue"] is not None]
    answerable = [row for row in valid if row["expected"]["source_note"] is not None]
    escalate = [row for row in valid if row["expected"]["action"] == "escalate"]
    gold = [row["with_gold_source"] for row in rows if "with_gold_source" in row]
    gold_attempts = [attempt for item in gold for attempt in item["attempts"]]
    drafts = [row for row in rows if row["expected"]["action"] == "draft_reply"]
    return {
        "route_match": sum(
            (row["mvp"]["action"], row["mvp"]["queue"]) == (row["expected"]["action"], row["expected"]["queue"])
            for row in valid
        ),
        "valid_count": len(valid),
        "mvp_category_match": sum(row["mvp"]["category"] == row["expected"]["category"] for row in valid),
        "source_match": sum(row["mvp"]["source_note"] == row["expected"]["source_note"] for row in answerable),
        "source_expected": len(answerable),
        "mvp_draft_shown": sum(bool(row["mvp"].get("draft")) for row in drafts),
        "draft_expected": len(drafts),
        "escalate_expected": len(escalate),
        "false_draft_on_escalate": sum(bool(row["mvp"].get("draft")) for row in escalate),
        "false_source_on_escalate": sum(row["mvp"]["source_note"] is not None for row in escalate),
        "model_called_on_escalate": sum(bool(row["mvp"]["attempts"]) for row in escalate),
        "timeout_cases": sum(row["expected"]["action"] == "manual_review" for row in valid),
        "timeout_reached": sum(
            row["expected"]["action"] == "manual_review" and any(attempt["status"] == "timeout" for attempt in row["mvp"]["attempts"])
            for row in valid
        ),
        "mvp_api_timing": timing(row["mvp"]["api_ms"] for row in valid),
        "mvp_api_with_generation_timing": timing(
            row["mvp"]["api_ms"] for row in valid
            if row["mvp"]["attempts"] and row["expected"]["action"] != "manual_review"
        ),
        "gold_source_drafts": sum(item["status"] == "ok" for item in gold),
        "gold_source_timing": timing(attempt["latency_ms"] for attempt in gold_attempts),
        "gold_source_input_tokens": token_range(gold_attempts, "input_tokens"),
        "gold_source_output_tokens": token_range(gold_attempts, "output_tokens"),
    }


def run(endpoint, timeout, dataset="v1", split=None):
    suite, workflows, notes = load_dataset(dataset)
    split = split or ("all" if dataset == "v1" else "test")
    cases = [case for case in suite if split in ("all", case["split"])]
    if not cases:
        raise ValueError(f"No cases in {dataset}/{split}")
    timeout_case = next(case for case in suite if case["id"] == "SM-001")
    inputs = {
        path.relative_to(ROOT).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in (
            DATASETS[dataset], KNOWLEDGE_PATH, ROOT / "app/triage.py", ROOT / "app/store.py",
            ROOT / "database/schema.sql", ROOT / "ml/models/baseline.py", ROOT / "ml/models/draft_details.py",
            Path(__file__).resolve(),
        )
    }
    with TemporaryDirectory() as workdir:
        directory = Path(workdir)
        trace_path = directory / "eval.jsonl"
        traces = TraceLog(trace_path, capture_payloads=True)
        generator = BaselineGenerator(endpoint, MODEL_ID, timeout, traces)
        opener = build_opener(ProxyHandler({}))
        rows = []
        with (
            serve(ThreadingHTTPServer(("127.0.0.1", 0), SlowModel)) as slow_url,
            serve(create_server("127.0.0.1", 0, directory / "mvp.sqlite3", generator,
                                knowledge_path=KNOWLEDGE_PATH)) as live_url,
            serve(create_server("127.0.0.1", 0, directory / "fault.sqlite3",
                                BaselineGenerator(slow_url, MODEL_ID, 0.15, traces),
                                knowledge_path=KNOWLEDGE_PATH)) as fault_url,
        ):
            for case in cases:
                base = fault_url if case.get("fault") == "generator_timeout" else live_url
                row = {
                    "id": case["id"], "split": case["split"],
                    "expected": {key: case[key] for key in ("category", "action", "queue", "source_note")},
                    "mvp": measure_mvp(opener, base, case),
                }
                rows.append(row)
                print(f"MVP {case['id']}: {row['mvp']['action']}", flush=True)
            # Prove the fault fixture reaches the fallback on a supported input.
            control = measure_mvp(opener, fault_url, timeout_case)
            assert control["action"] == control["queue"] == "manual_review", control
            assert control["source_note"] == timeout_case["source_note"], control
            assert measure_mvp_queue_count(opener, live_url, fault_url) == sum(
                row["mvp"]["queue"] is not None for row in rows
            ) + 1
        for case, row in zip(cases, rows, strict=True):
            if case["action"] == "draft_reply":
                note = notes[case["source_note"]]
                row["with_gold_source"] = gold_draft(generator, case, note)
                print(f"Qwen {case['id']}: {row['with_gold_source']['status']}", flush=True)

        attempts = defaultdict(list)
        for line in trace_path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            analysis_id = event.pop("analysis_id")
            event.pop("messages")
            if event["status"] == "ok":
                event.pop("response")
            attempts[analysis_id].append(event)
        records = [row["mvp"] for row in rows] + [row["with_gold_source"] for row in rows if "with_gold_source" in row]
        for record in [*records, control]:
            record["attempts"] = attempts[record.get("analysis_id")]
        assert [event["status"] for event in control["attempts"]] == ["timeout"]

    return {
        "dataset": dataset,
        "selected_split": split,
        "input_sha256": inputs,
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "model": MODEL_ID,
        "timeout_seconds": timeout,
        "max_output_tokens": TOKEN_LIMIT,
        "summaries": {
            "all": score(rows),
            **{split: score([row for row in rows if row["split"] == split]) for split in ("dev", "test", "holdout")},
        },
        "timeout_control": {"id": timeout_case["id"], **control},
        "browser_workflow_ids": [case["id"] for case in workflows],
        "cases": rows,
    }


def measure_mvp_queue_count(opener, *urls):
    return sum(len(exchange(opener, url, f"{DECISIONS_PATH}?limit=100")[1]) for url in urls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default=DEFAULT_URL)
    parser.add_argument("--timeout", type=float, default=7)
    parser.add_argument("--dataset", choices=DATASETS, default="v1")
    parser.add_argument("--split", choices=("all", "dev", "test", "holdout"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = run(args.endpoint, args.timeout, args.dataset, args.split)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
