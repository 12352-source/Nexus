#!/usr/bin/env python
"""
Lists jobs whose schedule is invalid or can never fire.

Uses the same validator as the API (app.schemas.validate_schedule), and also flags enabled
cron/interval/daily jobs that have no next_run_at. The database is opened READ-ONLY; nothing is changed.

Usage:
    python scripts/check_job_schedules.py                      # ./scheduler.db in the project folder
    python scripts/check_job_schedules.py path\\to\\scheduler.db
    python scripts/check_job_schedules.py --all                # list every job, not just problems

Exit code: 0 = no problems, 1 = problems found, 2 = database could not be read.
SQLite only. For PostgreSQL, point a copy of the data at SQLite or run the equivalent query yourself.
"""
import argparse
import os
import sqlite3
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))
# Importing app.* loads app.config, which would otherwise generate a signing-key file as a side effect.
os.environ.setdefault("AUTH_SECRET_KEY", "readonly-schedule-check-not-a-real-key")

from app.schemas import validate_schedule  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="List jobs with invalid or non-firing schedules (read-only).")
    ap.add_argument("database", nargs="?", default=str(PROJECT_DIR / "scheduler.db"), help="Path to a SQLite scheduler.db")
    ap.add_argument("--all", action="store_true", help="Show every job, not only problem jobs")
    args = ap.parse_args()

    db_path = Path(args.database)
    if not db_path.is_file():
        print(f"Database not found: {db_path}", file=sys.stderr)
        return 2

    try:
        con = sqlite3.connect(f"file:{db_path.resolve().as_posix()}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        rows = con.execute(
            "SELECT id, name, schedule_type, schedule_value, is_enabled, next_run_at FROM jobs ORDER BY id"
        ).fetchall()
    except sqlite3.Error as exc:
        print(f"Could not read jobs from {db_path}: {exc}", file=sys.stderr)
        return 2

    problems = 0
    for r in rows:
        err = validate_schedule(r["schedule_type"], r["schedule_value"])
        enabled = bool(r["is_enabled"])
        dead = enabled and r["schedule_type"] in ("cron", "interval", "daily") and not r["next_run_at"]
        verdict = err or ("valid, but enabled with no next_run_at (will never fire)" if dead else None)
        if verdict:
            problems += 1
        if verdict or args.all:
            flag = "BAD" if verdict else "ok "
            print(
                f"[{flag}] #{r['id']} {r['name']!r} type={r['schedule_type']} "
                f"value={r['schedule_value']!r} enabled={enabled} next_run_at={r['next_run_at']}"
            )
            if verdict:
                print(f"        -> {verdict}")

    print(f"\n{len(rows)} job(s) checked, {problems} with problems ({db_path}).")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
