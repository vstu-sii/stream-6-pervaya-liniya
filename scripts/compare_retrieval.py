"""Compare two cached embedding models on the lab 1 examples."""

import argparse
import json
from importlib.metadata import version
from pathlib import Path
from time import perf_counter

from huggingface_hub import snapshot_download
from sentence_transformers import SentenceTransformer


ROOT = Path(__file__).resolve().parents[1]
MODELS = (
    ("sentence-transformers/all-MiniLM-L6-v2", "fa97f6e7cb1a59073dff9e6b13e2715cf7475ac9"),
    ("sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2", "8d6b950845285729817bf8e1af1861502c2fed0c"),
)


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def evaluate(model_id, revision, notes, cases):
    snapshot = Path(snapshot_download(model_id, revision=revision, local_files_only=True))
    model = SentenceTransformer(str(snapshot), device="cpu", local_files_only=True)
    corpus = model.encode([note["text"] for note in notes], normalize_embeddings=True)
    start = perf_counter()
    queries = model.encode([case["input"] for case in cases], normalize_embeddings=True)
    scores = queries @ corpus.T
    batch_ms = round((perf_counter() - start) * 1000)

    rows = []
    for case, case_scores in zip(cases, scores, strict=True):
        best = int(case_scores.argmax())
        note = notes[best]
        rows.append({
            "case": case["id"],
            "expected_source": case["source"],
            "selected_excerpt": note["id"],
            "selected_source": note["source"],
            "similarity": round(float(case_scores[best]), 4),
        })
    answerable = [row for row in rows if row["expected_source"] is not None]
    return {
        "model": model_id,
        "revision": snapshot.name,
        "answerable_hits_at_1": sum(row["selected_source"] == row["expected_source"] for row in answerable),
        "answerable_total": len(answerable),
        "query_batch_ms": batch_ms,
        "cases": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    notes = read_jsonl(ROOT / "data/knowledge/lab1.jsonl")
    cases = read_jsonl(ROOT / "data/golden/lab1.jsonl")
    report = {
        "device": "cpu",
        "sentence_transformers": version("sentence-transformers"),
        "torch": version("torch"),
        "corpus": "data/knowledge/lab1.jsonl",
        "dataset": "data/golden/lab1.jsonl",
        "runs": [evaluate(model_id, revision, notes, cases) for model_id, revision in MODELS],
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    for run in report["runs"]:
        print(f"{run['model']}: {run['answerable_hits_at_1']}/{run['answerable_total']}, {run['query_batch_ms']} ms")


if __name__ == "__main__":
    main()
