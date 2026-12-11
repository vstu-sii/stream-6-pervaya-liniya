"""Find the first load limit on a loopback-only Lab 5 staging instance.

The staging profile should reject the ninth analysis without Qwen and the
second overlapping Qwen analysis. The sequential Qwen limit depends on actual
token use after each reservation is reconciled.
"""

import argparse
import base64
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic

from lab5_staging_reliability import ANALYSES, DECISIONS, ESCALATE, QWEN, pause_until, request


WINDOW = 62
PROFILES = ("without_qwen", "overlapping_qwen", "sequential_qwen")


def write_report(path, report):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def requests_without_qwen(analyze):
    rows = []
    for rungs in (1, 4, 8, 9, 10):
        while len(rows) < rungs:
            rows.append(analyze(ESCALATE))
    return rows


def overlapping_requests_with_qwen(analyze):
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(analyze, QWEN)
        try:
            first.result(timeout=0.25)
        except FutureTimeout:
            # Start the second request while the first still holds its token reservation.
            second = pool.submit(analyze, QWEN)
            second_row = second.result()
            return [first.result(), second_row]
        raise RuntimeError("The first Qwen request finished before the overlap test.")


def sequential_requests_with_qwen(analyze):
    rows = []
    for _ in range(8):
        rows.append(analyze(QWEN))
        if rows[-1]["status"] != 201:
            break
    return rows


def read_traces(compose):
    result = subprocess.check_output(
        compose + ["exec", "-T", "app", "sh", "-c",
                   "if test -f /srv/data/llm-traces.jsonl; then cat /srv/data/llm-traces.jsonl; fi"],
        text=True,
        encoding="utf-8",
    )
    trace_keys = ("attempt", "status", "input_tokens", "output_tokens", "latency_ms")
    by_analysis = {}
    for line in result.splitlines():
        event = json.loads(line)
        by_analysis.setdefault(event["analysis_id"], []).append(
            {key: event[key] for key in trace_keys}
        )
    return by_analysis


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--password-file", type=Path, default=Path(".local/staging-operator-password.txt"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--compose", nargs=argparse.REMAINDER, required=True,
                        help="command prefix for the isolated staging Compose project")
    args = parser.parse_args()
    if not args.compose:
        parser.error("--compose must include the Compose command")

    password = args.password_file.read_text(encoding="utf-8").strip()
    auth = base64.b64encode(f"operator:{password}".encode("ascii")).decode("ascii")
    started = monotonic()

    def call(path, **kwargs):
        return request(args.port, auth, path, **kwargs)

    def analyze(ticket):
        request_started = monotonic()
        row, body, ended = call(ANALYSES, method="POST", body={"ticket_text": ticket})
        row["start_ms"] = round((request_started - started) * 1000, 1)
        row["end_ms"] = round((ended - started) * 1000, 1)
        if row["status"] == 201:
            row["_analysis_id"] = body["id"]
        return row

    status, original_cards, _ = call(DECISIONS)
    if status["status"] != 200 or not original_cards:
        raise RuntimeError("Start an isolated staging with at least one saved test card.")
    report = {"started_utc": datetime.now(timezone.utc).isoformat(),
              "initial_cards": len(original_cards), "profiles": {}}
    print("Waiting for a fresh quota window.", flush=True)
    pause_until(monotonic() + WINDOW)

    for profile in PROFILES:
        start = monotonic()
        if profile == "without_qwen":
            rows = requests_without_qwen(analyze)
            info = {"rungs": [1, 4, 8, 9, 10], "requests": rows}
        elif profile == "overlapping_qwen":
            rows = overlapping_requests_with_qwen(analyze)
            info = {"rungs": [1, 2], "requests": rows,
                    "without_qwen_afterwards": analyze(ESCALATE)}
        else:
            rows = sequential_requests_with_qwen(analyze)
            info = {"rungs": list(range(1, len(rows) + 1)), "requests": rows,
                    "without_qwen_afterwards": analyze(ESCALATE)}

        info["queue_read"] = call(DECISIONS)[0]
        info["health"] = call("/health")[0]
        accepted = rows + ([info["without_qwen_afterwards"]] if "without_qwen_afterwards" in info else [])
        if any("_analysis_id" in row for row in accepted):
            traces = read_traces(args.compose)
            for row in accepted:
                row["model_attempts"] = traces.get(row.pop("_analysis_id", None), [])
        report["profiles"][profile] = info
        write_report(args.output, report)
        print(profile, [(row["status"], row.get("code")) for row in rows], flush=True)
        pause_until(start + WINDOW)

    recovery = analyze(QWEN)
    if "_analysis_id" in recovery:
        recovery["model_attempts"] = read_traces(args.compose).get(recovery.pop("_analysis_id"), [])
    status, current_cards, _ = call(DECISIONS)
    report["recovery"] = recovery
    report["cards_preserved"] = status["status"] == 200 and current_cards == original_cards
    report["final_cards"] = len(current_cards) if status["status"] == 200 else None
    report["finished_utc"] = datetime.now(timezone.utc).isoformat()
    write_report(args.output, report)
    print("Recovery", recovery["status"], "cards preserved", report["cards_preserved"], flush=True)


if __name__ == "__main__":
    main()
