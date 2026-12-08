"""Run both system prompts through the MVP, with paired cases and a real Qwen."""

import argparse
import json
import sys
from collections import Counter, defaultdict
from contextlib import ExitStack
from datetime import datetime, timezone
from hashlib import sha256
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests/evals"))

from lab3 import (
    DATASETS, KNOWLEDGE_PATH, MODEL_ID, TOKEN_LIMIT, BaselineGenerator, SlowModel, TraceLog,
    create_server, gold_draft, load_dataset, measure_mvp, measure_mvp_queue_count, score, serve, timing,
)
from ml.prompts_v2.variants import (
    COMPACT_SYSTEM_PROMPT, REQUIRED_DETAILS_FILE, REQUIRED_DETAILS_PROMPT,
    SML_DRAFT_FILE, SML_DRAFT_PROMPT, SYSTEM_PROMPT_FILES, VARIANTS,
)


EXPERIMENT_PROMPTS = VARIANTS | {"B-compact": COMPACT_SYSTEM_PROMPT, "B-cache": VARIANTS["B"]}
EXPERIMENT_PROMPT_FILES = SYSTEM_PROMPT_FILES | {"B-cache": SYSTEM_PROMPT_FILES["B"]}


def prompt_version(path, text):
    return {
        "version": path.stem,
        "file": path.relative_to(ROOT).as_posix(),
        "text_sha256": sha256(text.encode("utf-8")).hexdigest(),
    }


def tokens_for(attempts):
    keys = ("input_tokens", "output_tokens")
    if not attempts or any(attempt[key] is None for attempt in attempts for key in keys):
        return None
    return {key: sum(attempt[key] for attempt in attempts) for key in keys}


def run(endpoint, timeout, runtime, *, variant_names=("A", "B"), approved_text_only=False):
    prompts = {name: EXPERIMENT_PROMPTS[name] for name in variant_names}
    repetitions = 2 if "B-cache" in prompts else 1
    dataset, _, notes = load_dataset("v3")
    cases = [case for case in dataset if case["split"] == "holdout"]
    warmup = next(case for case in dataset if case["id"] == "SM-006")
    opener = build_opener(ProxyHandler({}))
    with TemporaryDirectory() as workdir, ExitStack() as stack:
        directory = Path(workdir)
        trace_path = directory / "attempts.jsonl"
        traces = TraceLog(trace_path, capture_payloads=True)
        slow = stack.enter_context(serve(ThreadingHTTPServer(("127.0.0.1", 0), SlowModel)))
        urls = {}
        caches = {}
        for variant, prompt in prompts.items():
            generator = BaselineGenerator(endpoint, MODEL_ID, timeout, traces, system_prompt=prompt,
                                          approved_text_only=approved_text_only,
                                          cache_approved_drafts=variant == "B-cache")
            fault = BaselineGenerator(f"{slow}/v1/chat/completions", MODEL_ID, 0.15, traces, system_prompt=prompt,
                                      approved_text_only=approved_text_only,
                                      cache_approved_drafts=variant == "B-cache")
            caches[variant] = (generator.approved_cache, fault.approved_cache)
            urls[variant] = tuple(
                stack.enter_context(serve(create_server(
                    "127.0.0.1", 0, directory / f"{variant}-{mode}.sqlite3", model, knowledge_path=KNOWLEDGE_PATH,
                )))
                for mode, model in (("normal", generator), ("fault", fault))
            )
        warmup_status = gold_draft(
            BaselineGenerator(endpoint, MODEL_ID, timeout, traces), warmup, notes[warmup["source_note"]],
        )["status"]
        print(f"Warmup SM-006: {warmup_status}", flush=True)
        pairs = []
        for index, case in enumerate(cases):
            fault = case.get("fault") == "generator_timeout"
            for repetition in range(repetitions):
                order = variant_names if (index + repetition) % 2 == 0 else tuple(reversed(variant_names))
                results = {}
                for variant in order:
                    cache = caches[variant][fault]
                    hits = cache.hits if cache is not None else 0
                    result = measure_mvp(opener, urls[variant][fault], case)
                    if repetitions > 1:
                        result["cache_hit"] = cache is not None and cache.hits > hits
                    results[variant] = result
                    print(f"{case['id']} pass {repetition + 1} {variant}: "
                          f"{result['action']} ({result['api_ms']} ms)", flush=True)
                pairs.append({
                    "id": case["id"], "pass": repetition + 1, "order": list(order), "input": case["input"],
                    "expected_answer": case["expected"], "simulated_timeout": fault,
                    "expected": {key: case[key] for key in ("category", "action", "queue", "source_note", "source")},
                    "results": results,
                })
        attempts = defaultdict(list)
        model_drafts = {}
        for line in trace_path.read_text(encoding="utf-8").splitlines():
            event = json.loads(line)
            analysis_id = event.pop("analysis_id")
            event.pop("messages")
            if event["status"] == "ok" or analysis_id.startswith("gold:"):
                response = event.pop("response")
                if approved_text_only and event["status"] == "ok" and not analysis_id.startswith("gold:"):
                    model_drafts[analysis_id] = json.loads(response)["draft"]
            attempts[analysis_id].append(event)
        for pair in pairs:
            for result in pair["results"].values():
                result["attempts"] = attempts[result.get("analysis_id")]
                if result.get("cache_hit"):
                    assert not result["attempts"] and result["action"] == "draft_reply"
                    result["tokens"] = {"input_tokens": 0, "output_tokens": 0}
                else:
                    result["tokens"] = tokens_for(result["attempts"])
                if approved_text_only:
                    result["model_draft"] = model_drafts.get(result.get("analysis_id"))
        for variant, bases in urls.items():
            saved_cards = measure_mvp_queue_count(opener, *bases)
            assert saved_cards == sum(pair["results"][variant]["queue"] is not None for pair in pairs)

    answerable = [pair for pair in pairs if pair["expected"]["action"] == "draft_reply"]
    comparable = [pair for pair in answerable if all(row["tokens"] is not None for row in pair["results"].values())]
    summaries = {}
    for variant in prompts:
        route_scores = score([{"expected": pair["expected"], "mvp": pair["results"][variant]} for pair in pairs])
        model_statuses = Counter(attempt["status"] for pair in answerable for attempt in pair["results"][variant]["attempts"])
        summaries[variant] = {
            **{key: value for key, value in route_scores.items() if not key.startswith("gold_source_")},
            "answerable_api_timing": timing(pair["results"][variant]["api_ms"] for pair in answerable),
            "answerable_model_statuses": dict(model_statuses),
            "paired_tokens": {
                key: sum(pair["results"][variant]["tokens"][key] for pair in comparable)
                for key in ("input_tokens", "output_tokens")
            },
        }
    inputs = (DATASETS["v3"], KNOWLEDGE_PATH, ROOT / "app/triage.py", ROOT / "app/store.py",
              ROOT / "ml/tools/approved_knowledge.py", ROOT / "ml/models/draft_details.py",
              ROOT / "ml/models/baseline.py", ROOT / "ml/prompts_v2/variants.py", Path(__file__).resolve())
    if repetitions > 1:
        inputs += (ROOT / "ml/models/draft_cache.py",)
    return {
        "dataset": "v3", "split": "holdout", "mode": "paired_live_qwen",
        "model": MODEL_ID, "runtime": runtime,
        "settings": {"temperature": 0, "max_output_tokens": TOKEN_LIMIT, "timeout_seconds": timeout,
                     "cache_prompt": False, "approved_text_only": approved_text_only,
                     "repetitions_per_variant": repetitions},
        "warmup": {"id": warmup["id"], "status": warmup_status},
        "variants": prompts,
        "prompt_versions": {
            "system": {name: prompt_version(EXPERIMENT_PROMPT_FILES[name], prompt) for name, prompt in prompts.items()},
            "supplements": {
                "sml": prompt_version(SML_DRAFT_FILE, SML_DRAFT_PROMPT),
                "required_details": prompt_version(REQUIRED_DETAILS_FILE, REQUIRED_DETAILS_PROMPT),
            },
        },
        "finished_utc": datetime.now(timezone.utc).isoformat(),
        "input_sha256": {path.relative_to(ROOT).as_posix(): sha256(path.read_bytes()).hexdigest() for path in inputs},
        "paired_token_case_ids": [pair["id"] for pair in comparable],
        "summaries": summaries, "cases": pairs,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    parser.add_argument("--timeout", type=float, default=15)
    parser.add_argument("--runtime", required=True)
    parser.add_argument("--variants", nargs=2, choices=EXPERIMENT_PROMPTS, default=("A", "B"))
    parser.add_argument("--approved-text-only", action="store_true", help="use the staging draft policy")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.variants[0] == args.variants[1]:
        parser.error("--variants requires two different prompts")
    if "B-cache" in args.variants and (set(args.variants) != {"B", "B-cache"} or not args.approved_text_only):
        parser.error("B-cache must be compared with B using --approved-text-only")
    report = run(args.endpoint, args.timeout, args.runtime, variant_names=args.variants,
                 approved_text_only=args.approved_text_only)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
