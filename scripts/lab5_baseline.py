"""Measure source selection and operator-facing drafts on the fixed Lab 5 dataset."""

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from subprocess import check_output
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/evals"))

from lab3 import (
    DATASETS, KNOWLEDGE_PATH, MODEL_ID, TOKEN_LIMIT, BaselineGenerator, TraceLog,
    create_server, gold_draft, measure_mvp, normalized_ticket,
    read_jsonl, score, serve,
)
from lab2_experiment import metrics
from ml.prompts_v2.variants import SYSTEM_PROMPT_FILES, VARIANTS


DATASET = ROOT / "docs/quality/golden-dataset/lab5.jsonl"
PROMPT = "B"
TIMEOUT = 15


def load_cases(dataset=DATASET):
    cases = read_jsonl(dataset)
    previous = [row for path in DATASETS.values() for row in read_jsonl(path)]
    prior_texts = {normalized_ticket(row["input"]) for row in previous if "input" in row}
    ids = {case["id"] for case in cases}
    texts = {normalized_ticket(case["input"]) for case in cases}
    if len(ids) != len(cases) or len(texts) != len(cases) or ids & {row["id"] for row in previous}:
        raise ValueError("Duplicate case identifier or text in the Lab 5 dataset")
    for case in cases:
        if case["split"] == "holdout" and normalized_ticket(case["input"]) in prior_texts:
            raise ValueError(f"{case['id']}: holdout text appeared in an earlier dataset")
        if case["action"] == "draft_reply" and not (case["source"] and case["source_note"] and case["expected"]):
            raise ValueError(f"{case['id']}: answerable case has no source or rubric")
    return cases


def run(port, dataset=DATASET, *, operation_pilot=False):
    cases = load_cases(dataset)
    notes = {note["id"]: note for note in read_jsonl(KNOWLEDGE_PATH)}
    opener = build_opener(ProxyHandler({}))
    endpoint = f"http://127.0.0.1:{port}/v1/chat/completions"
    rows = []
    started = datetime.now(timezone.utc)
    with TemporaryDirectory() as workdir:
        directory = Path(workdir)
        traces = TraceLog(directory / "attempts.jsonl")
        generator = BaselineGenerator(endpoint, MODEL_ID, TIMEOUT, traces,
                                      system_prompt=VARIANTS[PROMPT], approved_text_only=True)
        note = notes["dashboard-period"]
        warmup = gold_draft(generator, {"id": "warmup", "input": "Где сменить период на дашборде?"}, note)
        if warmup["status"] != "ok":
            raise RuntimeError(f"Qwen warm-up failed: {warmup['status']}")
        server = create_server("127.0.0.1", 0, directory / "triage.sqlite3", generator,
                               knowledge_path=KNOWLEDGE_PATH, operation_pilot=operation_pilot)
        with serve(server) as base:
            for case in cases:
                _, selected, operation = server.store.route(case["input"])
                if selected is not None and selected not in notes:
                    raise ValueError(f"{case['id']}: {selected} is absent from the source corpus")
                result = measure_mvp(opener, base, case)
                rows.append({
                    "id": case["id"], "split": case["split"], "group": case["group"],
                    "expected": {key: case[key] for key in ("category", "action", "queue", "source_note")},
                    "expected_note": case["source_note"], "selected_note": selected, "mvp": result,
                    "operation": operation.action if operation else None,
                })
                print(f"{case['id']}: {selected or '-'}, {result['action']} ({result['api_ms']} ms)", flush=True)
            saved_count = len(server.store.list_decisions(None, len(cases)))
            if saved_count != len(cases):
                raise RuntimeError(f"Saved {saved_count} confirmed decisions for {len(cases)} cases")
        attempts = defaultdict(list)
        for event in read_jsonl(traces.path):
            attempts[event["analysis_id"]].append({
                key: event[key] for key in ("attempt", "status", "latency_ms", "input_tokens", "output_tokens")
            })
        for row in rows:
            result = row["mvp"]
            result["attempts"] = attempts[result.pop("analysis_id")]

    groups = {"all": rows}
    for name in ("dev", "holdout", "existing", "gap", "negative"):
        groups[name] = [row for row in rows if name in (row["split"], row["group"])]
    evidence = (
        dataset, KNOWLEDGE_PATH, SYSTEM_PROMPT_FILES[PROMPT],
        ROOT / "app/triage.py", ROOT / "app/store.py", ROOT / "ml/models/baseline.py",
        ROOT / "ml/models/draft_details.py", ROOT / "ml/models/ticket_parameters.py",
        ROOT / "app/operation_pilot.py",
    )
    return {
        "app_commit": check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "started_utc": started.isoformat(),
        "model": MODEL_ID,
        "operation_pilot": operation_pilot,
        "settings": {"prompt": PROMPT, "approved_text_only": True, "cache": False,
                     "timeout_s": TIMEOUT, "max_output_tokens": TOKEN_LIMIT},
        "input_sha256": {path.relative_to(ROOT).as_posix(): sha256(path.read_bytes()).hexdigest()
                         for path in evidence},
        "saved_decisions": saved_count,
        "retrieval": {name: metrics(group, "selected_note") for name, group in groups.items()},
        "pipeline": {
            name: {
                **score(group),
                "draft_with_wrong_source": sum(
                    bool(row["mvp"]["draft"]) and row["mvp"]["source_note"] != row["expected_note"]
                    for row in group
                ),
            }
            for name, group in groups.items()
        },
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=17843, help="loopback llama-server port")
    parser.add_argument("--dataset", type=Path, default=DATASET, help="dataset path inside the repository")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--operation-pilot", action="store_true", help="enable operation and parameter checks")
    args = parser.parse_args()
    result = run(args.port, args.dataset.resolve(), operation_pilot=args.operation_pilot)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
