"""Measure article selection separately from model generation."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.server import KNOWLEDGE_PATH
from app.triage import select_source
from lab2_experiment import load_inputs, metrics


DATASET = ROOT / "docs/quality/golden-dataset/lab3-v3.jsonl"


def run():
    cases, workflows, notes = load_inputs(KNOWLEDGE_PATH, DATASET)
    rows = []
    for case in cases:
        if case["action"] == "invalid_input":
            continue
        _, selected_note = select_source(case["input"])
        if selected_note is not None and selected_note not in notes:
            raise ValueError(f"{case['id']}: selected note {selected_note!r} is missing from the corpus")
        rows.append({
            "id": case["id"],
            "split": case["split"],
            "expected_note": case["source_note"],
            "selected_note": selected_note,
        })

    return {
        "dataset": DATASET.relative_to(ROOT).as_posix(),
        "corpus": KNOWLEDGE_PATH.relative_to(ROOT).as_posix(),
        "cases": len(rows),
        "excluded_invalid_input": sum(case["action"] == "invalid_input" for case in cases),
        "excluded_workflows": len(workflows),
        "summary": {
            split: metrics([row for row in rows if row["split"] == split], "selected_note")
            for split in ("dev", "test", "holdout")
        },
        "overall": metrics(rows, "selected_note"),
        "results": rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Measured article selection on {report['cases']} tickets. Results: {args.output}")


if __name__ == "__main__":
    main()
