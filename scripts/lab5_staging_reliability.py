"""Exercise the local staging limits and temporarily lock its SQLite database."""

import argparse
import base64
import json
import platform
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from time import monotonic, sleep
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4


ANALYSES = "/api/v1/analyses"
DECISIONS = "/api/v1/decisions?limit=100"
QWEN = "Открываю дашборд и вижу данные за сутки. Где поменять период для его панелей?"
FIELDS = "Как в поисковой выдаче оставить только поля Gateway.Zone и trace.actor?"
HISTORY = "Где в истории поиска скопировать ссылку на выполненный запрос?"
ESCALATE = ("Со вчерашнего вечера поиск по нашему источнику ничего не показывает. "
            "Что именно сломалось? Запроса и времени у меня под рукой нет.")
REFERENCE = "Где в разделе «Поиск» посмотреть историю ранее выполненных запросов?"
NORMAL = (
    (QWEN, "draft_reply"), (ESCALATE, "escalate"), (FIELDS, "draft_reply"),
    (REFERENCE, "draft_reply"), (HISTORY, "draft_reply"), (ESCALATE, "escalate"),
)
CADENCE = 20
LOCK_SECONDS = 12


def request(port, auth, path, *, method="GET", body=None):
    headers = {"Authorization": f"Basic {auth}"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    req = Request(f"http://127.0.0.1:{port}{path}", data=data, method=method, headers=headers)
    opener = build_opener(ProxyHandler({}))
    start = monotonic()
    try:
        response = opener.open(req, timeout=22)
    except HTTPError as error:
        response = error
    with response:
        result = json.load(response)
        end = monotonic()
        info = {"status": response.code, "ms": round(1000 * (end - start), 1)}
        if retry := response.headers.get("Retry-After"):
            info["retry_after_s"] = int(retry)
        if isinstance(result, dict):
            for key in ("code", "outcome"):
                if key in result:
                    info[key] = result[key]
    return info, result, end


def pause_until(target):
    while (remaining := target - monotonic()) > 0:
        sleep(min(remaining, 20))


def show(label, rows):
    print(label, json.dumps(rows, ensure_ascii=False), flush=True)


def ordinary_profile(analyze):
    ordinary = []
    start = monotonic()
    for i, (ticket, outcome) in enumerate(NORMAL):
        pause_until(start + i * CADENCE)
        row, _, ended = analyze(ticket, f"обычный-{i + 1}")
        ordinary.append(row)
        assert (row["status"], row.get("outcome")) == (201, outcome), row
        show(f"Обычный темп {i + 1}/{len(NORMAL)}", row)
    print("Обычный профиль завершён. Ждём окончания его окна лимитов.", flush=True)
    return {"ordinary": ordinary, "ordinary_median_ms": median(row["ms"] for row in ordinary),
            "ordinary_runner": platform.system()}, ended


def burst_profile(call, analyze, run_id):
    def burst(pool, ticket, prefix, count):
        tasks = [pool.submit(analyze, ticket, f"{prefix}-{i + 1}") for i in range(count)]
        return [task.result() for task in tasks]

    burst_started = monotonic()
    with ThreadPoolExecutor(max_workers=8) as pool:
        expensive = burst(pool, QWEN, "всплеск-модель", 4)
        cheap = burst(pool, ESCALATE, "всплеск-очередь", 8)
    rows = [item[0] for item in expensive + cheap]
    accepted = [row for row in rows if row["status"] == 201]
    token_denials = [row for row in rows if row.get("code") == "token_budget_exhausted"]
    rate_denials = [row for row in rows if row.get("code") == "request_rate_limited"]
    assert (len(accepted), len(token_denials), len(rate_denials)) == (5, 3, 4), rows
    assert all(row["status"] == 429 and row["retry_after_s"] > 0 for row in token_denials + rate_denials)
    show("Всплеск", rows)
    read, _, _ = call(DECISIONS)
    assert read["status"] == 200
    reset = max(end + row["retry_after_s"] for row, _, end in expensive + cheap if row["status"] == 429)
    pause_until(reset + 0.25)
    resumed, _, recovered = analyze(QWEN, f"после-всплеска-{run_id}")
    assert (resumed["status"], resumed.get("outcome")) == (201, "draft_reply"), resumed
    show("Первый запрос после окна лимитов", resumed)
    return {"burst": rows, "burst_runner": platform.system(), "burst_queue_read": read, "limit_recovery": resumed,
            "burst_start_to_recovered_s": round(recovered - burst_started, 2),
            "first_429_to_recovered_s": round(
                recovered - min(end for row, _, end in expensive + cheap if row["status"] == 429), 2)}


def lock_database(compose, call, analyze, cards, run_id):
    lock_code = f"""
import sqlite3
import time
with sqlite3.connect('/srv/data/triage.sqlite3', timeout=2, isolation_level=None) as db:
    journal = db.execute('PRAGMA journal_mode').fetchone()[0]
    if journal != 'delete':
        raise RuntimeError(f'Expected the staging delete journal, got {{journal}}')
    db.execute('BEGIN EXCLUSIVE')
    try:
        print('locked', flush=True)
        time.sleep({LOCK_SECONDS})
    finally:
        db.execute('ROLLBACK')
"""
    card = cards[0]
    card_path = f"{ANALYSES}/{card['analysis_id']}/decision"
    suffix = f"sqlite-{run_id}"
    with subprocess.Popen(compose + ["exec", "-T", "app", "python", "-u", "-"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8") as lock:
        lock.stdin.write(lock_code)
        lock.stdin.close()
        assert lock.stdout.readline().strip() == "locked"
        blocked_at = monotonic()
        with ThreadPoolExecutor(max_workers=5) as pool:
            tasks = {
                "health": pool.submit(call, "/health"),
                "queue": pool.submit(call, DECISIONS),
                "existing_card": pool.submit(call, card_path),
                "analyze": pool.submit(analyze, QWEN, suffix),
                "confirm_same_note": pool.submit(call, card_path, method="PUT", body={"note": card["note"]}),
            }
            during = {name: task.result()[0] for name, task in tasks.items()}
        assert lock.wait(timeout=LOCK_SECONDS + 4) == 0
    show("При блокировке SQLite", during)
    assert during["health"]["status"] == 200
    assert all((row["status"], row.get("code")) == (503, "storage_unavailable")
               for name, row in during.items() if name != "health"), during

    after_lock = monotonic()
    q, restored, end = call(DECISIONS)
    key = lambda item: item["analysis_id"]
    assert q["status"] == 200 and sorted(cards, key=key) == sorted(restored, key=key)
    check_code = """import sqlite3,sys
with sqlite3.connect('file:/srv/data/triage.sqlite3?mode=ro', uri=True) as db:
    print(db.execute('PRAGMA quick_check').fetchone()[0])
    print(len(db.execute('PRAGMA foreign_key_check').fetchall()))
    print(db.execute('SELECT count(*) FROM analyses WHERE ticket_text LIKE ?', (f'%{sys.argv[1]}%',)).fetchone()[0])
"""
    db_checks = subprocess.check_output(compose + ["exec", "-T", "app", "python", "-", suffix],
                                       input=check_code, text=True, encoding="utf-8").splitlines()
    assert db_checks == ["ok", "0", "0"], db_checks
    retry, _, _ = analyze(QWEN, suffix)
    assert (retry["status"], retry.get("outcome")) == (201, "draft_reply"), retry
    confirmation, confirmed, _ = call(card_path, method="PUT", body={"note": card["note"]})
    assert confirmation["status"] == 200 and confirmed == card
    for old in cards:
        path = f"{ANALYSES}/{old['analysis_id']}/decision"
        row, current, _ = call(path)
        assert row["status"] == 200 and current == old
    return {"lock_s": round(after_lock - blocked_at, 2), "during": during, "queue_after": q,
            "first_success_after_release_ms": round((end - after_lock) * 1000, 1),
            "retry_analysis": retry, "repeat_confirmation": confirmation, "cards_preserved": len(cards),
            "quick_check": db_checks[0], "foreign_key_violations": int(db_checks[1]),
            "rows_from_denied_write": int(db_checks[2])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--password-file", type=Path, default=Path(".local/staging-operator-password.txt"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--resume", choices=("burst", "sqlite"),
                        help="resume from an existing report after any active limits have expired")
    parser.add_argument("--compose", nargs=argparse.REMAINDER, required=True,
                        help="command prefix for the isolated staging Compose project")
    args = parser.parse_args()
    if not args.compose:
        parser.error("--compose must include the Compose command")
    password = args.password_file.read_text(encoding="utf-8").strip()
    auth = base64.b64encode(f"operator:{password}".encode("ascii")).decode("ascii")
    run_id = uuid4().hex[:8]

    def call(path, **kwargs):
        return request(args.port, auth, path, **kwargs)

    def analyze(ticket, label):
        result, body, end = call(ANALYSES, method="POST",
                                 body={"ticket_text": f"{ticket} Учебная заявка {run_id}-{label}."})
        return {"case": label, **result}, body, end

    status, cards, _ = call(DECISIONS)
    assert status["status"] == 200 and cards
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.resume:
        evidence = json.loads(args.output.read_text(encoding="utf-8"))
        assert evidence["port"] == args.port
    else:
        started = datetime.now(timezone.utc).isoformat()
        ordinary, ended = ordinary_profile(analyze)
        evidence = {"started_utc": started, "port": args.port, "normal_cadence_s": CADENCE, "load": ordinary}
        args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pause_until(ended + 61)
    if args.resume != "sqlite":
        evidence["load"].update(burst_profile(call, analyze, run_id))
        args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    evidence["sqlite"] = lock_database(args.compose, call, analyze, cards, run_id)
    args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    show("Восстановление SQLite", evidence["sqlite"])


if __name__ == "__main__":
    main()
