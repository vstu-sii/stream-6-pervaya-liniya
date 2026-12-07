"""Reproduce the lab 2 retrieval and controlled-context generation experiments."""

import argparse
import json
import math
import re
from functools import partial
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, build_opener

from evaluate_generation import ROOT, TOKEN_LIMIT, generate_via_server, read_jsonl, transformers_runner


DATASET = ROOT / "docs/quality/golden-dataset/lab2.jsonl"
CORPUS = ROOT / "data/knowledge/lab1.jsonl"
FAMILIES = {
    "search-period": (r"период|интервал|диапазон", r"поиск|запрос"),
    "search-events": (r"событи|запис", r"раскр|откр|значени.*пол|посмотреть.*пол"),
    "search-fields": (r"\bfields\b|пол[еяй]|столбц", r"остав|скры|лишн|показыв.*только"),
    "search-where": (r"\baggs\b|агрег|групп", r"\bwhere\b|фильтр|исключ|убрать"),
    "dashboard-panel": (r"визуализ|график", r"добав|перенес|перенос|размест", r"дашборд|панел"),
    "dashboard-period": (r"дашборд|панел", r"период|интервал|временн.*фильтр"),
    "dashboard-filter": (r"фильтр", r"системн.*имя|токен|подстав|параметр", r"панел|визуализ|дашборд"),
}
INCIDENT = re.compile(
    r"почему|сломал|перестал|не открыв|не отвеч|пустую? выдач|сбо[йя]|"
    r"\b403\b|ошибк|лицензи|договор|счет|подписк|права|какие.*собира|"
    r"кто.*поменял|какой фильтр.*поменял|что.*настроено неправильно"
)


def load_inputs(corpus=CORPUS, dataset=DATASET):
    rows = read_jsonl(dataset)
    cases = [row for row in rows if row["split"] != "workflow"]
    workflows = [row for row in rows if row["split"] == "workflow"]
    if dataset == DATASET:
        assert 30 <= len(rows) <= 50
    assert len({row["id"] for row in rows}) == len(rows), "duplicate case id"
    notes = {note["id"]: note for note in read_jsonl(corpus)}
    by_action = {
        "draft_reply": ("UC-01", "first_line", True),
        "escalate": ("UC-02", "specialist", False),
        "manual_review": ("UC-03", "manual_review", True),
        "invalid_input": ("UC-01", None, False),
    }
    queries = set()
    for case in cases:
        case_id = case["id"]
        query = " ".join(case["input"].casefold().split())
        uc, queue, needs_source = by_action[case["action"]]
        assert query not in queries, case_id
        assert case["uc"] == uc and case["queue"] == queue, case_id
        assert bool(query) == (case["action"] != "invalid_input"), case_id
        assert bool(case["source_note"]) == needs_source, case_id
        note = notes[case["source_note"]] if needs_source else None
        assert case["source"] == (note["source"] if note else None), case_id
        assert case.get("fault") == ("generator_timeout" if uc == "UC-03" else None), case_id
        assert case["split"] in {"dev", "test", "holdout"} and case["expected"].strip(), case_id
        assert case["category"] in {"search", "dashboards", "out_of_scope", None}, case_id
        queries.add(query)
    by_id = {case["id"]: case for case in cases}
    for workflow in workflows:
        case_id = workflow["id"]
        assert workflow["uc"] in {"UC-01", "UC-02", "UC-03"}, case_id
        assert workflow["edge_case"].strip() and workflow["expected"].strip() and workflow["steps"], case_id
        for step in workflow["steps"]:
            action = step["action"]
            state = step["expected"]
            assert action in {"analyze", "edit", "confirm", "discard"}, case_id
            if action in {"analyze", "edit"}:
                assert step["ticket"] in by_id, case_id
            assert isinstance(state["result_visible"], bool) and isinstance(state["saved_cards"], list), case_id
            for card in state["saved_cards"]:
                queue = by_id[card["ticket"]]["queue"]
                assert queue is not None and card["queue"] == queue, case_id
    return cases, workflows, notes


def supported_notes(question):
    question = question.casefold().replace("ё", "е")
    if INCIDENT.search(question):
        return []
    candidates = []
    for note_id, patterns in FAMILIES.items():
        if note_id == "search-period" and "дашборд" in question:
            continue
        if all(re.search(pattern, question) for pattern in patterns):
            candidates.append(note_id)
    return candidates


def metrics(rows, field):
    positives = [row for row in rows if row["expected_note"] is not None]
    negatives = [row for row in rows if row["expected_note"] is None]
    return {
        "exact_source": sum(row[field] == row["expected_note"] for row in positives),
        "answerable": len(positives),
        "wrong_source": sum(row[field] not in {None, row["expected_note"]} for row in positives),
        "abstained_on_answerable": sum(row[field] is None for row in positives),
        "false_accept": sum(row[field] is not None for row in negatives),
        "unanswerable": len(negatives),
    }


def retrieval(cases, notes):
    import torch
    from compare_retrieval import MODELS, SentenceTransformer, snapshot_download

    torch.set_num_threads(4)
    query_rows = [case for case in cases if case["split"] in {"dev", "test"} and case["action"] != "invalid_input"]
    runs = []
    for model_id, revision in MODELS:
        snapshot = snapshot_download(model_id, revision=revision, local_files_only=True)
        model = SentenceTransformer(snapshot, device="cpu", local_files_only=True)
        corpus = model.encode([note["text"] for note in notes.values()], normalize_embeddings=True)
        start = perf_counter()
        encoded = model.encode([case["input"] for case in query_rows], normalize_embeddings=True)
        matrix = encoded @ corpus.T
        batch_ms = round((perf_counter() - start) * 1000)
        ids = list(notes)
        rows = []
        for case, scores in zip(query_rows, matrix, strict=True):
            index = int(scores.argmax())
            candidates = supported_notes(case["input"])
            rows.append({
                "case": case["id"],
                "split": case["split"],
                "expected_note": case["source_note"],
                "top_note": ids[index],
                "score": round(float(scores[index]), 6),
                "rule_candidates": candidates,
                "confirmed_note": candidates[0] if len(candidates) == 1 else None,
            })

        dev = [row for row in rows if row["split"] == "dev"]
        # A score equal to a rejected score must also be rejected.
        bad_scores = [row["score"] for row in dev if row["top_note"] != row["expected_note"]]
        cutoff = max(bad_scores, default=-1)
        for row in rows:
            row["threshold_note"] = row["top_note"] if row["score"] > cutoff else None

        variants = ("top_note", "threshold_note", "confirmed_note")
        summaries = {
            split: {variant: metrics([row for row in rows if row["split"] == split], variant) for variant in variants}
            for split in ("dev", "test")
        }
        runs.append({
            "model": model_id,
            "revision": revision,
            "query_batch_ms": batch_ms,
            "strict_cutoff_fitted_on_dev": cutoff,
            "metrics": summaries,
            "cases": rows,
        })
    return {"torch": version("torch"), "sentence_transformers": version("sentence-transformers"), "runs": runs}


def generation(args, cases, notes):
    if args.model_path:
        runner, metadata = transformers_runner(args.model_path)
    else:
        url = urlsplit(args.server_url)
        if (url.scheme, url.hostname) != ("http", "127.0.0.1") or not all((args.model_id, args.revision, args.runtime)):
            raise ValueError("Provide a loopback server and its model ID, revision and runtime.")
        runner = partial(
            generate_via_server, url=args.server_url, model_id=args.model_id,
            opener=build_opener(ProxyHandler({})),
        )
        metadata = {"model": args.model_id, "revision": args.revision, "runtime": args.runtime}
    runner("Вопрос для прогрева.", None, limit=1)
    rows = []
    for case in cases:
        if (case["split"], case["action"]) != ("test", "draft_reply"):
            continue
        note = notes[case["source_note"]]
        result = runner(case["input"], note)
        rows.append({"case": case["id"], "supplied_note": note["id"], **result})
        print(f"{case['id']}: {result['generation_ms']} ms", flush=True)
    latencies = sorted(row["generation_ms"] for row in rows)
    return {
        **metadata, "device": "cpu", "cpu_threads": 4, "max_new_tokens": TOKEN_LIMIT,
        "median_ms": median(latencies), "p95_ms": latencies[math.ceil(0.95 * len(latencies)) - 1],
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("validate")
    retrieval_parser = commands.add_parser("retrieval")
    generation_parser = commands.add_parser("generation")
    for command in (retrieval_parser, generation_parser):
        command.add_argument("--output", required=True, type=Path)
    backend = generation_parser.add_mutually_exclusive_group(required=True)
    backend.add_argument("--model-path", type=Path)
    backend.add_argument("--server-url")
    for name in ("model-id", "revision", "runtime"):
        generation_parser.add_argument(f"--{name}")
    args = parser.parse_args()
    cases, workflows, notes = load_inputs()
    if args.command == "validate":
        print(f"{len(cases)} model cases, {len(workflows)} workflow cases, {len(notes)} knowledge excerpts")
        return
    report = retrieval(cases, notes) if args.command == "retrieval" else generation(args, cases, notes)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
