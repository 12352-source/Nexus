import asyncio
import fnmatch
import json
import os
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
import logging
from pathlib import Path
from typing import Optional, Set, Dict, Tuple, List, Any
from croniter import croniter

from app.config import settings
from app.database import get_db_context
from app.models import (
    Job, JobRun, Customer, BatchQueue, HolidayCalendar,
    Credential, GlobalVariable, SystemState
)
from app.executor import run_script, RunAsAccount
from app.security import vault_crypto

logger = logging.getLogger("scheduler.engine")

DAY_NAME_TO_WEEKDAY = {
    "mon": 0, "monday": 0, "0": 0,
    "tue": 1, "tues": 1, "tuesday": 1, "1": 1,
    "wed": 2, "wednesday": 2, "2": 2,
    "thu": 3, "thur": 3, "thurs": 3, "thursday": 3, "3": 3,
    "fri": 4, "friday": 4, "4": 4,
    "sat": 5, "saturday": 5, "5": 5,
    "sun": 6, "sunday": 6, "6": 6,
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_allowed_weekdays(allowed_days: Optional[str]) -> Optional[Set[int]]:
    """
    Parses strings like 'mon,tue,wed,thu,fri', 'm-f', 'weekdays', '1,3,5' into Python weekday ints (0=Mon..6=Sun).
    Returns None if all 7 days are allowed.
    """
    if not allowed_days or not allowed_days.strip():
        return None
    raw = allowed_days.strip().lower()
    if raw in ("all", "*", "everyday", "daily"):
        return None
    if raw in ("m-f", "mon-fri", "weekdays"):
        return {0, 1, 2, 3, 4}
    if raw in ("weekends", "sat-sun"):
        return {5, 6}

    days: Set[int] = set()
    for part in re.split(r"[,\s;]+", raw):
        part = part.strip()
        if not part:
            continue
        if part in DAY_NAME_TO_WEEKDAY:
            days.add(DAY_NAME_TO_WEEKDAY[part])
    return days if days else None


def is_date_holiday(local_dt: datetime, holiday_entries: List[Tuple[str, str]]) -> Tuple[bool, Optional[str]]:
    """Checks whether local_dt matches an exact 'YYYY-MM-DD' or recurring '*-MM-DD' holiday."""
    if not holiday_entries:
        return False, None
    exact_str = local_dt.strftime("%Y-%m-%d")
    annual_str = f"*-{local_dt.strftime('%m-%d')}"
    for pattern, h_name in holiday_entries:
        if pattern == exact_str or pattern == annual_str:
            return True, h_name
    return False, None


def is_day_permitted(
    dt_utc: datetime,
    allowed_weekdays: Optional[Set[int]],
    holiday_entries: List[Tuple[str, str]],
    holiday_behavior: str = "skip",
) -> bool:
    local_dt = ensure_utc(dt_utc).astimezone()
    if allowed_weekdays is not None and local_dt.weekday() not in allowed_weekdays:
        return False
    if holiday_entries and (holiday_behavior or "skip").lower() != "ignore":
        is_hol, _ = is_date_holiday(local_dt, holiday_entries)
        if is_hol:
            return False
    return True


def parse_interval_to_seconds(val: Optional[str]) -> Optional[int]:
    """Parses intervals like '15m', '2h', '30s', '1d', '300' into integer seconds."""
    if not val:
        return None
    val_str = str(val).strip().lower()
    if val_str.isdigit():
        return int(val_str)

    match = re.match(r"^(\d+)\s*([a-z]+)$", val_str)
    if not match:
        try:
            return int(float(val_str))
        except ValueError:
            return None

    num = int(match.group(1))
    unit = match.group(2)
    if unit in ("s", "sec", "secs", "second", "seconds"):
        return num
    elif unit in ("m", "min", "mins", "minute", "minutes"):
        return num * 60
    elif unit in ("h", "hr", "hrs", "hour", "hours"):
        return num * 3600
    elif unit in ("d", "day", "days"):
        return num * 86400
    return None


def get_holiday_entries_for_job(db, job: Job) -> List[Tuple[str, str]]:
    cal_id = job.holiday_calendar_id
    if not cal_id and job.customer_id:
        cust = db.query(Customer).filter(Customer.id == job.customer_id).first()
        if cust and cust.default_holiday_calendar_id:
            cal_id = cust.default_holiday_calendar_id
    if not cal_id:
        return []
    cal = db.query(HolidayCalendar).filter(HolidayCalendar.id == cal_id).first()
    if not cal or not cal.dates:
        return []
    return [(d.date_str.strip(), d.name) for d in cal.dates]


def calculate_next_run(
    schedule_type: str,
    schedule_value: Optional[str],
    from_time: Optional[datetime] = None,
    allowed_days: Optional[str] = None,
    holiday_entries: Optional[List[Tuple[str, str]]] = None,
    holiday_behavior: str = "skip",
) -> Optional[datetime]:
    """
    Calculates next execution timestamp (UTC) respecting:
      - Intervals ('15m', '2h', '300s')
      - Daily HH:MM schedules ('08:30', '17:00')
      - Cron expressions ('0 8 * * 1-5')
      - Allowed days of the week (e.g. M-F or specific weekdays)
      - Optional Holiday Calendars ('skip', 'next_business_day', or 'ignore')
    """
    if not schedule_value or schedule_type in ("manual", "file_watch"):
        return None

    base_utc = ensure_utc(from_time) or utcnow()
    local_tz = datetime.now().astimezone().tzinfo
    base_local = base_utc.astimezone(local_tz)
    allowed_wd = parse_allowed_weekdays(allowed_days)
    hols = holiday_entries or []
    h_behavior = (holiday_behavior or "skip").lower()

    try:
        if schedule_type == "interval":
            seconds = parse_interval_to_seconds(schedule_value)
            if not seconds or seconds <= 0:
                return None
            candidate = base_utc + timedelta(seconds=seconds)
            # Advance past disallowed weekdays or holidays
            for _ in range(400):
                if is_day_permitted(candidate, allowed_wd, hols, h_behavior):
                    return candidate
                cand_local = candidate.astimezone(local_tz)
                next_midnight_local = (cand_local + timedelta(days=1)).replace(
                    hour=0, minute=0, second=0, microsecond=0
                )
                candidate = next_midnight_local.astimezone(timezone.utc)
            return candidate

        elif schedule_type == "daily":
            parts = schedule_value.strip().split(":")
            hour = int(parts[0])
            minute = int(parts[1]) if len(parts) > 1 else 0
            cand_local = base_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
            if cand_local <= base_local:
                cand_local += timedelta(days=1)

            for _ in range(400):
                cand_utc = cand_local.astimezone(timezone.utc)
                if is_day_permitted(cand_utc, allowed_wd, hols, h_behavior):
                    return cand_utc
                cand_local += timedelta(days=1)
            return cand_local.astimezone(timezone.utc)

        elif schedule_type == "cron":
            cron = croniter(schedule_value, base_local)
            for _ in range(500):
                next_local = cron.get_next(datetime)
                if next_local.tzinfo is None:
                    next_local = next_local.replace(tzinfo=local_tz)
                next_utc = next_local.astimezone(timezone.utc)

                if allowed_wd is not None and next_local.weekday() not in allowed_wd:
                    continue

                if hols and h_behavior != "ignore":
                    is_hol, _ = is_date_holiday(next_local, hols)
                    if is_hol:
                        if h_behavior == "next_business_day":
                            # Defer this holiday run to the same HH:MM on the next valid business day
                            deferred_local = next_local + timedelta(days=1)
                            for _ in range(30):
                                def_utc = deferred_local.astimezone(timezone.utc)
                                if is_day_permitted(def_utc, allowed_wd, hols, "skip"):
                                    return def_utc
                                deferred_local += timedelta(days=1)
                        # If 'skip', continue loop to next regular cron match
                        continue

                return next_utc

    except Exception as e:
        logger.error(f"Failed to calculate next run for type '{schedule_type}' value '{schedule_value}': {e}")
        return None
    return None


def calculate_job_next_run(db, job: Job, from_time: Optional[datetime] = None) -> Optional[datetime]:
    hols = get_holiday_entries_for_job(db, job)
    return calculate_next_run(
        schedule_type=job.schedule_type,
        schedule_value=job.schedule_value,
        from_time=from_time,
        allowed_days=job.allowed_days,
        holiday_entries=hols,
        holiday_behavior=job.holiday_behavior or "skip",
    )


def substitute_variables(text: Optional[str], variables: Dict[str, str]) -> Optional[str]:
    if not text or not variables:
        return text

    def _replacer(match):
        key = match.group(1).strip()
        return str(variables.get(key, match.group(0)))

    return re.sub(r"\{\{\s*([A-Za-z0-9_.:-]+)\s*\}\}", _replacer, text)


def resolve_job_log_retention(job: Job, cust: Optional[Customer] = None) -> Tuple[int, int, str]:
    """
    Resolves (effective_days, effective_max_runs, source) using Job -> Client -> System inheritance.
    A value of 0 means unlimited for that dimension; None inherits from the next tier.
    """
    if job.log_retention_days is not None:
        eff_days = max(0, int(job.log_retention_days))
    elif cust is not None and cust.default_log_retention_days is not None:
        eff_days = max(0, int(cust.default_log_retention_days))
    else:
        eff_days = max(0, int(settings.LOG_RETENTION_DAYS))

    if job.log_retention_max_runs is not None:
        eff_max_runs = max(0, int(job.log_retention_max_runs))
    elif cust is not None and cust.default_log_retention_max_runs is not None:
        eff_max_runs = max(0, int(cust.default_log_retention_max_runs))
    else:
        eff_max_runs = max(0, int(settings.LOG_RETENTION_MAX_RUNS_PER_JOB))

    if job.log_retention_days is not None or job.log_retention_max_runs is not None:
        source = "job"
    elif cust is not None and (cust.default_log_retention_days is not None or cust.default_log_retention_max_runs is not None):
        source = "client"
    else:
        source = "system"

    return eff_days, eff_max_runs, source


def prune_job_runs(db, job_id: Optional[int] = None) -> Dict[str, int]:
    """
    Prunes finished JobRun logs (never active 'running' or 'queued' runs) according to each job's
    resolved log_retention_max_runs (iteration cap) and log_retention_days (age cap).
    """
    now = utcnow()
    deleted_by_count = 0
    deleted_by_age = 0

    if job_id is not None:
        target_job = db.query(Job).filter(Job.id == job_id).first()
        jobs = [target_job] if target_job else []
    else:
        jobs = db.query(Job).all()

    if not jobs:
        return {"deleted_total": 0, "deleted_by_count": 0, "deleted_by_age": 0, "jobs_evaluated": 0}

    cust_ids = {j.customer_id for j in jobs if j.customer_id}
    cust_map = (
        {c.id: c for c in db.query(Customer).filter(Customer.id.in_(cust_ids)).all()}
        if cust_ids
        else {}
    )

    for job in jobs:
        cust = cust_map.get(job.customer_id) if job.customer_id else None
        eff_days, eff_max_runs, _ = resolve_job_log_retention(job, cust)
        if eff_days <= 0 and eff_max_runs <= 0:
            continue

        rows = (
            db.query(JobRun.id, JobRun.finished_at, JobRun.started_at, JobRun.queued_at)
            .filter(JobRun.job_id == job.id, JobRun.status.notin_(["running", "queued"]))
            .order_by(JobRun.id.desc())
            .all()
        )
        if not rows:
            continue

        count_ids: List[int] = []
        age_ids: List[int] = []
        cutoff = (now - timedelta(days=eff_days)) if eff_days > 0 else None

        for idx, (r_id, fin_dt, st_dt, q_dt) in enumerate(rows):
            if eff_max_runs > 0 and idx >= eff_max_runs:
                count_ids.append(r_id)
                continue
            if cutoff is not None:
                ref_dt = ensure_utc(fin_dt or st_dt or q_dt)
                if ref_dt is not None and ref_dt < cutoff:
                    age_ids.append(r_id)

        for id_list, kind in ((count_ids, "count"), (age_ids, "age")):
            for i in range(0, len(id_list), 500):
                chunk = id_list[i : i + 500]
                removed = (
                    db.query(JobRun)
                    .filter(JobRun.id.in_(chunk))
                    .delete(synchronize_session=False)
                )
                if kind == "count":
                    deleted_by_count += removed
                else:
                    deleted_by_age += removed

    return {
        "deleted_total": deleted_by_count + deleted_by_age,
        "deleted_by_count": deleted_by_count,
        "deleted_by_age": deleted_by_age,
        "jobs_evaluated": len(jobs),
    }


def is_file_ready(file_path: Path) -> bool:
    """Verifies that a file is finished writing and not locked by another process."""
    if not file_path.exists():
        return False
    try:
        initial_size = file_path.stat().st_size
        time.sleep(0.25)
        if file_path.stat().st_size != initial_size:
            return False
        with open(file_path, "rb"):
            pass
        return True
    except Exception:
        return False


class JobSchedulerEngine:
    def __init__(self):
        self._running: bool = False
        self._loop_task: Optional[asyncio.Task] = None
        self._file_watcher_task: Optional[asyncio.Task] = None
        self._queue_dispatcher_task: Optional[asyncio.Task] = None

        self._running_jobs: Set[int] = set()
        # Track active running JobRun IDs per queue_id (0 = unqueued default)
        self._active_runs_by_queue: Dict[int, Set[int]] = {}
        self._processed_files: Dict[Tuple[int, str], float] = {}
        self._queue_wakeup: Optional[asyncio.Event] = None

    @property
    def is_running(self) -> bool:
        return self._running

    def get_queue_stats(self, queue_id: int) -> Tuple[int, int]:
        """Returns (active_running_count, waiting_queued_count) for a BatchQueue."""
        running_cnt = len(self._active_runs_by_queue.get(queue_id, set()))
        with get_db_context() as db:
            q = db.query(BatchQueue).filter(BatchQueue.id == queue_id).first()
            if not q:
                return running_cnt, 0
            waiting_cnt = db.query(JobRun).filter(
                JobRun.status == "queued",
                JobRun.queue_name == q.name
            ).count()
        return running_cnt, waiting_cnt

    def start(self):
        if self._running:
            return
        self._running = True
        self._queue_wakeup = asyncio.Event()
        self._loop_task = asyncio.create_task(self._scheduler_loop())
        self._file_watcher_task = asyncio.create_task(self._file_watcher_loop())
        self._queue_dispatcher_task = asyncio.create_task(self._queue_dispatcher_loop())
        logger.info("NexusOrchestrator loops (Schedule, File Watcher, Batch Queue Dispatcher, Downtime Monitor) started.")

    async def stop(self):
        if not self._running:
            return
        self._running = False
        if self._queue_wakeup:
            self._queue_wakeup.set()
        for task in (self._loop_task, self._file_watcher_task, self._queue_dispatcher_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        logger.info("NexusOrchestrator stopped.")

    def _record_heartbeat(self, db, now: datetime) -> Optional[datetime]:
        hb = db.query(SystemState).filter(SystemState.key == "last_heartbeat_at").first()
        prev_dt: Optional[datetime] = None
        if hb and hb.value:
            try:
                prev_dt = ensure_utc(datetime.fromisoformat(hb.value))
            except Exception:
                prev_dt = None
        if not hb:
            hb = SystemState(key="last_heartbeat_at", value=now.isoformat())
            db.add(hb)
        else:
            hb.value = now.isoformat()
        return prev_dt

    async def check_and_recover_missed_jobs(self) -> Dict[str, int]:
        """
        Detects jobs that missed their scheduled execution while the server was down or offline,
        applying each job's misfire_policy ('run_once_immediately', 'run_within_grace', 'skip_and_log').
        """
        now = utcnow()
        recovered_runs = 0
        logged_missed = 0
        runs_to_enqueue: List[Tuple[int, str]] = []
        threshold = timedelta(seconds=settings.MISFIRE_THRESHOLD_SECONDS)

        with get_db_context() as db:
            prev_hb = self._record_heartbeat(db, now)
            overdue_cutoff = now - threshold

            overdue_jobs = db.query(Job).filter(
                Job.is_enabled == True,
                Job.schedule_type.in_(["cron", "interval", "daily"]),
                Job.next_run_at != None
            ).all()

            for job in overdue_jobs:
                next_dt = ensure_utc(job.next_run_at)
                if not next_dt or next_dt > overdue_cutoff:
                    continue

                # Skip if customer folder is paused
                if job.customer_id:
                    cust = db.query(Customer).filter(Customer.id == job.customer_id).first()
                    if cust and cust.is_paused:
                        continue

                overdue_seconds = (now - next_dt).total_seconds()
                policy = (job.misfire_policy or "run_once_immediately").lower()

                should_execute_recovery = False
                if policy == "run_once_immediately":
                    should_execute_recovery = True
                elif policy == "run_within_grace":
                    grace = job.misfire_grace_seconds or 14400
                    should_execute_recovery = overdue_seconds <= grace
                elif policy == "skip_and_log":
                    should_execute_recovery = False
                else:
                    should_execute_recovery = True

                # Advance next_run_at to future so we only recover/log ONCE even if multiple cycles were missed
                job.next_run_at = calculate_job_next_run(db, job, from_time=now)

                if should_execute_recovery:
                    recovered_runs += 1
                    runs_to_enqueue.append((job.id, "misfire_recovery"))
                    logger.warning(
                        f"Downtime Misfire Recovery: Job #{job.id} ('{job.name}') missed run at {next_dt.isoformat()} "
                        f"({int(overdue_seconds)}s late). Enqueueing immediate catch-up execution."
                    )
                else:
                    logged_missed += 1
                    missed_rec = JobRun(
                        job_id=job.id,
                        trigger_type="missed_downtime",
                        status="missed",
                        queued_at=now,
                        started_at=now,
                        finished_at=now,
                        duration_seconds=0.0,
                        exit_code=None,
                        error_message=(
                            f"Missed scheduled execution at {next_dt.isoformat()} ({int(overdue_seconds)}s overdue; "
                            f"policy='{policy}', last_heartbeat='{prev_hb.isoformat() if prev_hb else 'unknown'}')."
                        )
                    )
                    db.add(missed_rec)
                    job.last_status = "missed"
                    logger.warning(
                        f"Downtime Missed Run Logged: Job #{job.id} ('{job.name}') skipped per policy '{policy}'."
                    )

        for jid, trig in runs_to_enqueue:
            await self.enqueue_job(jid, trigger_type=trig)

        return {"recovered": recovered_runs, "missed_logged": logged_missed}

    async def _scheduler_loop(self):
        """Startup misfire recovery followed by periodic schedule checks."""
        try:
            # Clean up any stale 'running' records from an unclean server crash/power loss
            with get_db_context() as db:
                crashed_runs = db.query(JobRun).filter(JobRun.status == "running").all()
                for cr in crashed_runs:
                    cr.status = "failed"
                    cr.finished_at = utcnow()
                    cr.error_message = "Server stopped or restarted unexpectedly while job was executing."
                prune_job_runs(db)
            await self.check_and_recover_missed_jobs()
        except Exception as startup_err:
            logger.error(f"Error during startup misfire recovery check: {startup_err}", exc_info=True)

        last_prune_mono = time.monotonic()
        while self._running:
            try:
                await self._check_and_run_due_jobs()
                if time.monotonic() - last_prune_mono >= 900:
                    with get_db_context() as db:
                        prune_summary = prune_job_runs(db)
                        if prune_summary["deleted_total"] > 0:
                            logger.info(
                                f"Periodic log retention sweep pruned {prune_summary['deleted_total']} old/excess run log(s)."
                            )
                    last_prune_mono = time.monotonic()
            except Exception as e:
                logger.error(f"Error in scheduler tick: {e}", exc_info=True)

            await asyncio.sleep(settings.SCHEDULER_CHECK_INTERVAL_SECONDS)

    async def _check_and_run_due_jobs(self):
        now = utcnow()
        jobs_to_enqueue: List[Tuple[int, str]] = []

        with get_db_context() as db:
            self._record_heartbeat(db, now)

            # Initialize unscheduled jobs
            uninitialized = db.query(Job).filter(
                Job.is_enabled == True,
                Job.schedule_type.in_(["cron", "interval", "daily"]),
                Job.next_run_at == None
            ).all()
            for job in uninitialized:
                job.next_run_at = calculate_job_next_run(db, job, from_time=now)

            # Check due jobs
            candidates = db.query(Job).filter(
                Job.is_enabled == True,
                Job.schedule_type.in_(["cron", "interval", "daily"]),
                Job.next_run_at != None
            ).all()

            overdue_threshold = now - timedelta(seconds=max(settings.MISFIRE_THRESHOLD_SECONDS, 60))

            for job in candidates:
                next_dt = ensure_utc(job.next_run_at)
                if not next_dt or next_dt > now:
                    continue

                # Check if customer folder is paused
                if job.customer_id:
                    cust = db.query(Customer).filter(Customer.id == job.customer_id).first()
                    if cust and cust.is_paused:
                        continue

                # If severely overdue (e.g. host slept or DB restored), route through misfire policy
                if next_dt < overdue_threshold:
                    policy = (job.misfire_policy or "run_once_immediately").lower()
                    overdue_secs = (now - next_dt).total_seconds()
                    job.next_run_at = calculate_job_next_run(db, job, from_time=now)
                    if policy == "skip_and_log" or (policy == "run_within_grace" and overdue_secs > (job.misfire_grace_seconds or 14400)):
                        db.add(JobRun(
                            job_id=job.id,
                            trigger_type="missed_downtime",
                            status="missed",
                            queued_at=now,
                            started_at=now,
                            finished_at=now,
                            duration_seconds=0.0,
                            error_message=f"Missed scheduled execution at {next_dt.isoformat()} ({int(overdue_secs)}s late; policy={policy})."
                        ))
                        job.last_status = "missed"
                        continue
                    jobs_to_enqueue.append((job.id, "misfire_recovery"))
                    continue

                # Double-check holiday / allowed day at dispatch moment
                hols = get_holiday_entries_for_job(db, job)
                allowed_wd = parse_allowed_weekdays(job.allowed_days)
                if not is_day_permitted(now, allowed_wd, hols, job.holiday_behavior or "skip"):
                    job.next_run_at = calculate_job_next_run(db, job, from_time=now)
                    continue

                job.next_run_at = calculate_job_next_run(db, job, from_time=now)
                jobs_to_enqueue.append((job.id, "scheduled"))

        for job_id, trig in jobs_to_enqueue:
            await self.enqueue_job(job_id, trigger_type=trig)

    async def _file_watcher_loop(self):
        """Scans watched directories (including inherited Customer default_watch_folder) for incoming files."""
        while self._running:
            try:
                await self._check_file_triggers()
            except Exception as e:
                logger.error(f"Error in file watcher tick: {e}", exc_info=True)
            await asyncio.sleep(2)

    async def _check_file_triggers(self):
        now = utcnow()
        to_trigger: List[Tuple[int, str]] = []

        with get_db_context() as db:
            enabled_jobs = db.query(Job).filter(Job.is_enabled == True).all()

            for job in enabled_jobs:
                cust: Optional[Customer] = None
                if job.customer_id:
                    cust = db.query(Customer).filter(Customer.id == job.customer_id).first()
                    if cust and cust.is_paused:
                        continue

                effective_watch = job.watch_folder
                if not effective_watch and job.schedule_type == "file_watch" and cust:
                    effective_watch = cust.default_watch_folder
                if not effective_watch:
                    continue

                # Respect allowed_days and holiday calendar if configured on the file trigger job
                hols = get_holiday_entries_for_job(db, job)
                allowed_wd = parse_allowed_weekdays(job.allowed_days)
                if not is_day_permitted(now, allowed_wd, hols, job.holiday_behavior or "skip"):
                    continue

                folder = Path(effective_watch)
                if not folder.exists() or not folder.is_dir():
                    continue

                pattern = job.watch_pattern or "*.*"
                try:
                    for entry in folder.iterdir():
                        if entry.is_file() and fnmatch.fnmatch(entry.name, pattern):
                            file_str = str(entry.resolve())
                            mtime = entry.stat().st_mtime
                            cache_key = (job.id, file_str)

                            if cache_key in self._processed_files and self._processed_files[cache_key] == mtime:
                                continue
                            if not is_file_ready(entry):
                                continue

                            self._processed_files[cache_key] = mtime
                            logger.info(f"File Trigger detected for Job {job.id} ('{job.name}'): {entry.name}")
                            to_trigger.append((job.id, file_str))
                except Exception as scan_err:
                    logger.debug(f"Error scanning folder {folder}: {scan_err}")

        for job_id, f_str in to_trigger:
            await self.enqueue_job(job_id, trigger_type="file_watch", triggered_file=f_str)

    async def enqueue_job(
        self,
        job_id: int,
        trigger_type: str = "manual",
        triggered_file: Optional[str] = None,
        runtime_params: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        """
        Places a job execution into its assigned BatchQueue (Single-Thread FIFO or Multi-Thread Parallel)
        and notifies the queue dispatcher.
        """
        run_id: Optional[int] = None
        with get_db_context() as db:
            job = db.query(Job).filter(Job.id == job_id).first()
            if not job:
                logger.error(f"Job {job_id} not found.")
                return None

            cust = db.query(Customer).filter(Customer.id == job.customer_id).first() if job.customer_id else None
            effective_q_id = job.queue_id or (cust.default_queue_id if cust else None)
            queue: Optional[BatchQueue] = None
            if effective_q_id:
                queue = db.query(BatchQueue).filter(BatchQueue.id == effective_q_id).first()
            if not queue:
                queue = db.query(BatchQueue).filter(BatchQueue.name == "Default-MultiThread").first()

            q_name = queue.name if queue else "Default-MultiThread"

            run_record = JobRun(
                job_id=job.id,
                trigger_type=trigger_type,
                triggered_file=triggered_file,
                status="queued",
                queue_name=q_name,
                runtime_params=json.dumps(runtime_params) if runtime_params else None,
                queued_at=utcnow(),
            )
            db.add(run_record)
            db.flush()
            run_id = run_record.id
            if job.last_status not in ("running",):
                job.last_status = "queued"

        if self._queue_wakeup:
            self._queue_wakeup.set()
        return run_id

    async def execute_job(
        self,
        job_id: int,
        trigger_type: str = "manual",
        triggered_file: Optional[str] = None,
        runtime_params: Optional[Dict[str, Any]] = None,
    ) -> Optional[int]:
        """Backward-compatible entry point that enqueues the job through the BatchQueue dispatcher."""
        return await self.enqueue_job(
            job_id=job_id,
            trigger_type=trigger_type,
            triggered_file=triggered_file,
            runtime_params=runtime_params,
        )

    async def _queue_dispatcher_loop(self):
        """
        Continuously dispatches queued JobRuns in FIFO order while strictly enforcing each
        BatchQueue's max_concurrency (1 = Single-Thread Serial, N = Multi-Thread Concurrent)
        and global MAX_CONCURRENT_JOBS.
        """
        while self._running:
            try:
                await self._dispatch_queued_runs()
            except Exception as e:
                logger.error(f"Error in batch queue dispatcher: {e}", exc_info=True)

            if self._queue_wakeup:
                self._queue_wakeup.clear()
                try:
                    await asyncio.wait_for(self._queue_wakeup.wait(), timeout=0.5)
                except asyncio.TimeoutError:
                    pass
            else:
                await asyncio.sleep(0.5)

    async def _dispatch_queued_runs(self):
        total_active = sum(len(s) for s in self._active_runs_by_queue.values())
        if total_active >= settings.MAX_CONCURRENT_JOBS:
            return

        runs_to_launch: List[Tuple[int, int, int]] = []  # (run_id, job_id, queue_id)

        with get_db_context() as db:
            queues = {q.name: q for q in db.query(BatchQueue).all()}
            queued_runs = db.query(JobRun).filter(JobRun.status == "queued").order_by(JobRun.id.asc()).all()

            for run_rec in queued_runs:
                if total_active >= settings.MAX_CONCURRENT_JOBS:
                    break

                # Prevent the exact same job definition from colliding with an already-running instance of itself
                if run_rec.job_id in self._running_jobs:
                    continue

                q_obj = queues.get(run_rec.queue_name or "")
                q_id = q_obj.id if q_obj else 0
                max_conc = q_obj.max_concurrency if q_obj else settings.MAX_CONCURRENT_JOBS
                is_q_paused = q_obj.is_paused if q_obj else False

                if is_q_paused:
                    continue

                active_in_q = self._active_runs_by_queue.setdefault(q_id, set())
                if len(active_in_q) >= max_conc:
                    # Queue is full (e.g., Single-Thread queue already running 1 job); wait in FIFO order!
                    continue

                # Claim slot immediately before launching task
                self._running_jobs.add(run_rec.job_id)
                active_in_q.add(run_rec.id)
                total_active += 1

                run_rec.status = "running"
                run_rec.started_at = utcnow()
                job = db.query(Job).filter(Job.id == run_rec.job_id).first()
                if job:
                    job.last_status = "running"
                    job.last_run_at = run_rec.started_at

                runs_to_launch.append((run_rec.id, run_rec.job_id, q_id))

        for r_id, j_id, q_id in runs_to_launch:
            asyncio.create_task(self._run_claimed_job(r_id, j_id, q_id))

    async def _run_claimed_job(self, run_record_id: int, job_id: int, queue_id: int):
        """Executes a claimed JobRun with full Customer inheritance, Variables, Prompt Params, and Vault Credentials."""
        watch_action = "none"
        archive_dir: Optional[str] = None
        triggered_file: Optional[str] = None
        trigger_type = "manual"
        max_retries = 0
        retry_delay = 10
        runtime_params_dict: Dict[str, Any] = {}

        try:
            with get_db_context() as db:
                run_rec = db.query(JobRun).filter(JobRun.id == run_record_id).first()
                job = db.query(Job).filter(Job.id == job_id).first()
                if not run_rec or not job:
                    return

                trigger_type = run_rec.trigger_type
                triggered_file = run_rec.triggered_file
                if run_rec.runtime_params:
                    try:
                        runtime_params_dict = json.loads(run_rec.runtime_params)
                    except Exception:
                        runtime_params_dict = {}

                cust = db.query(Customer).filter(Customer.id == job.customer_id).first() if job.customer_id else None

                # 1. Resolve Customer-Level Defaults (Paths, Server Names, Domain Permissions)
                effective_script_folder = cust.default_script_folder if cust else None
                effective_working_dir = job.working_dir or (cust.default_working_dir if cust else None)
                effective_exec_mode = job.execution_mode or (cust.default_execution_mode if cust else "local") or "local"
                effective_server = job.target_server or (cust.default_target_server if cust else None)
                effective_run_as_id = job.run_as_credential_id or (cust.default_run_as_credential_id if cust else None)
                watch_action = (job.watch_action or "none").lower()
                archive_dir = job.archive_folder or (cust.default_archive_folder if cust else None)

                # 2. Build Unified Variable Context (Global Vars -> Customer Vars -> Job Env -> Schema Defaults -> Runtime Prompts)
                variables: Dict[str, str] = {}
                for gv in db.query(GlobalVariable).all():
                    variables[gv.key] = gv.value

                if cust:
                    variables["CUSTOMER_NAME"] = cust.name
                    variables["CUSTOMER_CODE"] = cust.code
                    if cust.default_target_server:
                        variables["CUSTOMER_SERVER"] = cust.default_target_server
                    if cust.default_script_folder:
                        variables["CUSTOMER_SCRIPT_FOLDER"] = cust.default_script_folder
                    for k, v in cust.get_variables_dict().items():
                        variables[str(k)] = str(v)

                if effective_server:
                    variables["TARGET_SERVER"] = effective_server

                for k, v in job.get_environment_dict().items():
                    variables[str(k)] = str(v)

                # Apply default values from Job's Prompt Parameters Schema
                resolved_prompts: Dict[str, str] = {}
                for p_def in job.get_parameters_schema_list():
                    p_name = p_def.get("name")
                    if p_name and p_def.get("default") is not None:
                        resolved_prompts[p_name] = str(p_def["default"])
                        variables[p_name] = str(p_def["default"])

                # Override with interactive Runtime Prompt Parameters supplied by user
                for k, v in runtime_params_dict.items():
                    resolved_prompts[str(k)] = str(v)
                    variables[str(k)] = str(v)

                if resolved_prompts and not run_rec.runtime_params:
                    run_rec.runtime_params = json.dumps(resolved_prompts)

                # 3. Decrypt Domain Run-As & Attached Vault Credentials in memory
                secrets_to_redact: List[str] = []
                env_vars: Dict[str, str] = {k: str(v) for k, v in variables.items()}
                for pk, pv in resolved_prompts.items():
                    env_vars[f"PARAM_{pk}"] = pv

                run_as_account: Optional[RunAsAccount] = None
                if effective_run_as_id:
                    ra_cred = db.query(Credential).filter(Credential.id == effective_run_as_id).first()
                    if ra_cred:
                        dec_pw = vault_crypto.decrypt_secret(ra_cred.encrypted_secret) or ""
                        extra_meta = vault_crypto.decrypt_json(ra_cred.encrypted_extra)
                        if dec_pw:
                            secrets_to_redact.append(dec_pw)
                        run_as_account = RunAsAccount(
                            domain=ra_cred.domain,
                            username=ra_cred.username or ra_cred.name,
                            password=dec_pw,
                            simulate_only=bool(extra_meta.get("simulate_only", False)),
                        )

                attached_ids = set(job.get_credential_ids_list())
                if effective_run_as_id:
                    attached_ids.add(effective_run_as_id)

                for cid in attached_ids:
                    cred = db.query(Credential).filter(Credential.id == cid).first()
                    if not cred:
                        continue
                    dec_secret = vault_crypto.decrypt_secret(cred.encrypted_secret) or ""
                    dec_extra = vault_crypto.decrypt_json(cred.encrypted_extra)
                    if dec_secret:
                        secrets_to_redact.append(dec_secret)

                    safe_key = re.sub(r"[^A-Z0-9_]", "_", cred.name.upper())
                    env_vars[f"NEXUS_CRED_{safe_key}_USERNAME"] = cred.username or ""
                    env_vars[f"NEXUS_CRED_{safe_key}_SECRET"] = dec_secret
                    env_vars[f"NEXUS_CRED_{safe_key}_PASSWORD"] = dec_secret
                    if cred.domain:
                        env_vars[f"NEXUS_CRED_{safe_key}_DOMAIN"] = cred.domain
                    if cred.host:
                        env_vars[f"NEXUS_CRED_{safe_key}_HOST"] = cred.host
                    if cred.port:
                        env_vars[f"NEXUS_CRED_{safe_key}_PORT"] = str(cred.port)
                    for ek, ev in dec_extra.items():
                        ek_upper = re.sub(r"[^A-Z0-9_]", "_", str(ek).upper())
                        env_vars[f"NEXUS_CRED_{safe_key}_{ek_upper}"] = str(ev)

                    # Support {{CRED:CredName:secret}} / {{CRED:CredName:username}} / {{CRED:CredName:host}}
                    variables[f"CRED:{cred.name}:secret"] = dec_secret
                    variables[f"CRED:{cred.name}:password"] = dec_secret
                    variables[f"CRED:{cred.name}:username"] = cred.username or ""
                    variables[f"CRED:{cred.name}:domain"] = cred.domain or ""
                    variables[f"CRED:{cred.name}:host"] = cred.host or ""

                # 4. Substitute Variables into Script Path, Arguments, Working Dir & Inline Code
                script_type = job.script_type
                raw_script_path = substitute_variables(job.script_path, variables)
                raw_script_content = substitute_variables(job.script_content, variables)
                sub_args_str = substitute_variables(job.arguments, variables)
                arguments = job.get_arguments_list(sub_args_str)
                effective_working_dir = substitute_variables(effective_working_dir, variables)
                effective_server = substitute_variables(effective_server, variables)
                archive_dir = substitute_variables(archive_dir, variables)

                timeout = job.timeout_seconds
                max_retries = job.max_retries
                retry_delay = job.retry_delay_seconds

            # 5. Inject Triggered File details if File Arrival Trigger
            if triggered_file:
                env_vars["TRIGGER_FILE_PATH"] = triggered_file
                env_vars["TRIGGER_FILE_NAME"] = os.path.basename(triggered_file)
                has_placeholder = False
                new_args = []
                for a in arguments:
                    if "{file}" in a:
                        new_args.append(a.replace("{file}", triggered_file))
                        has_placeholder = True
                    else:
                        new_args.append(a)
                if not has_placeholder:
                    new_args.append(triggered_file)
                arguments = new_args

            logger.info(f"Dispatching job {job_id} (run_id={run_record_id}, queue_id={queue_id}, trigger={trigger_type})")

            # 6. Execute locally or remotely
            result = await run_script(
                script_type=script_type,
                script_path=raw_script_path,
                script_content=raw_script_content,
                arguments=arguments,
                working_dir=effective_working_dir,
                env_vars=env_vars,
                timeout_seconds=timeout,
                execution_mode=effective_exec_mode,
                target_server=effective_server,
                run_as=run_as_account,
                customer_script_folder=effective_script_folder,
                secrets_to_redact=secrets_to_redact,
            )

            # 7. Persist Run Outcome
            with get_db_context() as db:
                run_rec = db.query(JobRun).filter(JobRun.id == run_record_id).first()
                target_job = db.query(Job).filter(Job.id == job_id).first()

                if run_rec:
                    run_rec.status = result.status
                    run_rec.finished_at = result.finished_at
                    run_rec.duration_seconds = result.duration_seconds
                    run_rec.exit_code = result.exit_code
                    run_rec.stdout = result.stdout
                    run_rec.stderr = result.stderr
                    run_rec.error_message = result.error_message
                    run_rec.executed_on_server = result.executed_on_server
                    run_rec.executed_as_user = result.executed_as_user

                if target_job:
                    target_job.last_status = result.status
                    if not target_job.next_run_at and target_job.is_enabled and target_job.schedule_type in ("cron", "interval", "daily"):
                        target_job.next_run_at = calculate_job_next_run(db, target_job)

            logger.info(f"Completed job {job_id} (run_id={run_record_id}, status={result.status}, duration={result.duration_seconds}s)")

            # 8. Post-Execution File Archiving / Deletion
            if triggered_file and result.status == "success" and os.path.exists(triggered_file):
                try:
                    src_file = Path(triggered_file)
                    if watch_action == "archive" and archive_dir:
                        dest_folder = Path(archive_dir)
                        dest_folder.mkdir(parents=True, exist_ok=True)
                        dest_path = dest_folder / src_file.name
                        if dest_path.exists():
                            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                            dest_path = dest_folder / f"{src_file.stem}_{timestamp}{src_file.suffix}"
                        shutil.move(str(src_file), str(dest_path))
                        logger.info(f"Archived triggered file to: {dest_path}")
                    elif watch_action == "delete":
                        src_file.unlink()
                        logger.info(f"Deleted triggered file: {src_file}")
                except Exception as post_err:
                    logger.error(f"Failed post-action '{watch_action}' on file {triggered_file}: {post_err}")

            # 9. Retry on failure if configured; otherwise dispatch Error Alert Email (Job -> Client fallback)
            will_retry = result.status == "failed" and max_retries > 0 and trigger_type != "retry"
            if will_retry:
                logger.info(f"Job {job_id} failed. Scheduling retry in {retry_delay} seconds...")
                asyncio.create_task(self._delayed_retry(job_id, retry_delay, triggered_file, runtime_params_dict))

            if result.status in ("failed", "timeout") and (not will_retry or settings.SMTP_ALERT_ON_EACH_RETRY):
                try:
                    from app.notifications import notify_job_error_async
                    await notify_job_error_async(job_id, run_record_id)
                except Exception as notify_err:
                    logger.error(f"Error notification hook failed for job {job_id}: {notify_err}")

        except Exception as e:
            logger.error(f"Unexpected error executing job {job_id} (run {run_record_id}): {e}", exc_info=True)
            with get_db_context() as db:
                rec = db.query(JobRun).filter(JobRun.id == run_record_id).first()
                t_job = db.query(Job).filter(Job.id == job_id).first()
                if rec:
                    rec.status = "failed"
                    rec.finished_at = utcnow()
                    rec.error_message = str(e)
                if t_job:
                    t_job.last_status = "failed"
            try:
                from app.notifications import notify_job_error_async
                await notify_job_error_async(job_id, run_record_id)
            except Exception as notify_err:
                logger.error(f"Error notification hook failed after exception for job {job_id}: {notify_err}")

        # 10. Enforce per-job / client / system log retention immediately so frequent file-mover logs never pile up
        try:
            with get_db_context() as db:
                prune_job_runs(db, job_id=job_id)
        except Exception as prune_err:
            logger.debug(f"Post-run log retention check warning for job {job_id}: {prune_err}")
        finally:
            self._running_jobs.discard(job_id)
            if queue_id in self._active_runs_by_queue:
                self._active_runs_by_queue[queue_id].discard(run_record_id)
            if self._queue_wakeup:
                self._queue_wakeup.set()

    async def _delayed_retry(
        self,
        job_id: int,
        delay_seconds: int,
        triggered_file: Optional[str] = None,
        runtime_params: Optional[Dict[str, Any]] = None,
    ):
        await asyncio.sleep(delay_seconds)
        await self.enqueue_job(
            job_id,
            trigger_type="retry",
            triggered_file=triggered_file,
            runtime_params=runtime_params,
        )


scheduler_engine = JobSchedulerEngine()
