"""Sample availability and latency on the loopback staging instance."""

import argparse
import base64
import json
import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import partial
from http.client import HTTPException
from pathlib import Path
from statistics import median
from time import monotonic

from lab5_staging_reliability import ANALYSES, DECISIONS, QWEN, pause_until, request


def observe(label, call, path, offsets, started, expected_status, matches, **kwargs):
    results = []
    for offset in offsets:
        pause_until(started + offset)
        sampled_utc = datetime.now(timezone.utc).isoformat()
        sent = monotonic()
        try:
            response, body, _ = call(path, **kwargs)
            available = response["status"] == expected_status and matches(body)
        except (OSError, HTTPException, ValueError) as error:
            response = {"status": None, "ms": round((monotonic() - sent) * 1000, 1),
                        "error": type(error).__name__}
            available = False
        results.append({"offset_s": offset, "sent_s": round(sent - started, 3),
                        "sampled_utc": sampled_utc, "available": available, **response})
        if offset % 60 == 0:
            print(label, f"t={offset}s", available, response["status"], response["ms"], flush=True)
    return results


def summarize(samples):
    times = sorted(row["ms"] for row in samples if row["available"])
    result = {
        "available": len(times),
        "samples": len(samples),
        "availability_percent": round(100 * len(times) / len(samples), 3),
    }
    if times:
        result.update(
            min_ms=times[0],
            median_ms=median(times),
            p95_ms=times[math.ceil(0.95 * len(times)) - 1],
            max_ms=times[-1],
        )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--duration-seconds", type=int, default=360)
    parser.add_argument("--password-file", type=Path, default=Path(".local/staging-operator-password.txt"))
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.duration_seconds < 60 or args.duration_seconds % 60:
        parser.error("--duration-seconds must be a positive multiple of 60")

    password = args.password_file.read_text(encoding="utf-8").strip()
    auth = base64.b64encode(f"operator:{password}".encode("ascii")).decode("ascii")
    call = partial(request, args.port, auth)
    _, original_cards, _ = call(DECISIONS)
    if not isinstance(original_cards, list):
        raise RuntimeError("The authenticated staging queue is unavailable before the run.")

    started_utc = datetime.now(timezone.utc)
    started = monotonic()
    regular = range(0, args.duration_seconds + 1, 10)
    analysis = range(0, args.duration_seconds, 60)
    with ThreadPoolExecutor(max_workers=3) as pool:
        processes = {
            "health": pool.submit(observe, "health", call, "/health", regular, started,
                                  200, lambda body: body == {"status": "ok"}),
            "queue": pool.submit(observe, "queue", call, DECISIONS, regular, started,
                                 200, lambda body: isinstance(body, list)),
            "qwen": pool.submit(observe, "qwen", call, ANALYSES, analysis, started,
                                201, lambda body: isinstance(body, dict)
                                and body.get("outcome") == "draft_reply"
                                and (body.get("source") or {}).get("id") == "dashboard-period",
                                method="POST", body={"ticket_text": QWEN}),
        }
        probes = {label: process.result() for label, process in processes.items()}
    finished_utc = datetime.now(timezone.utc)
    status, final_cards, _ = call(DECISIONS)
    report = {
        "started_utc": started_utc.isoformat(),
        "finished_utc": finished_utc.isoformat(),
        "target_duration_s": args.duration_seconds,
        "interval_s": {"health": 10, "queue": 10, "qwen": 60},
        "summary": {label: summarize(samples) for label, samples in probes.items()},
        "cards_preserved": status["status"] == 200 and final_cards == original_cards,
        "saved_cards_before": len(original_cards),
        "saved_cards_after": len(final_cards) if status["status"] == 200 else None,
        "probes": probes,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["summary"], ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
