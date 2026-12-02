import asyncio
import fnmatch
import os
import re
import shutil
import time
from datetime import datetime, timezone
import logging
from pathlib import Path
from typing import Optional, Set, Dict, Tuple
from croniter import croniter

from app.config import settings
from app.database import get_db_context
from app.models import Job, JobRun
from app.executor import run_script

logger = logging.getLogger("scheduler.engine")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_interval_to_seconds(val: Optional[str]) -> Optional[int]:
    """
    Parses intervals like '15m', '2h', '30s', '1d', '300' into integer seconds.
    """
    if not val:
        return None
    val_str = str(val).strip().lower()

    # Plain integer
    if val_str.isdigit():
        return int(val_str)

    # Regex parse value and unit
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


def calculate_next_run(schedule_type: str, schedule_value: Optional[str], from_time: Optional[datetime] = None) -> Optional[datetime]:
    """Calculate the next execution timestamp based on schedule type and value."""
    if not schedule_value or schedule_type in ("manual", "file_watch"):
        return None

    base_time = from_time or utcnow()

    try:
        if schedule_type == "interval":
            seconds = parse_interval_to_seconds(schedule_value)
            if not seconds:
                return None
            return datetime.fromtimestamp(base_time.timestamp() + seconds, tz=timezone.utc)
        elif schedule_type == "cron":
            cron = croniter(schedule_value, base_time)
            next_ts = cron.get_next(float)
            return datetime.fromtimestamp(next_ts, tz=timezone.utc)
    except Exception as e:
        logger.error(f"Failed to calculate next run for type '{schedule_type}' value '{schedule_value}': {e}")
        return None
    return None


def is_file_ready(file_path: Path) -> bool:
    """Verifies that a file is finished writing and not locked by another process."""
    if not file_path.exists():
        return False
    try:
        initial_size = file_path.stat().st_size
        time.sleep(0.3)
        if file_path.stat().st_size != initial_size:
            return False
        # Try opening in append mode to check if write lock exists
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
        self._running_jobs: Set[int] = set() # Set of currently executing job IDs
        # Cache of (job_id, file_path) -> file_mtime to prevent reprocessing if action="none"
        self._processed_files: Dict[Tuple[int, str], float] = {}

    @property
    def is_running(self) -> bool:
        return self._running

    def start(self):
        if self._running:
            return
        self._running = True
        self._loop_task = asyncio.create_task(self._scheduler_loop())
        self._file_watcher_task = asyncio.create_task(self._file_watcher_loop())
        logger.info("Job scheduler background loops (Cron/Interval & File Watcher) started.")

    async def stop(self):
        if not self._running:
            return
        self._running = False
        for task in (self._loop_task, self._file_watcher_task):
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        logger.info("Job scheduler stopped.")

    async def _scheduler_loop(self):
        """Main periodic loop that scans for jobs ready to execute based on cron or interval."""
        while self._running:
            try:
                await self._check_and_run_due_jobs()
            except Exception as e:
                logger.error(f"Error in scheduler tick: {e}", exc_info=True)

            await asyncio.sleep(settings.SCHEDULER_CHECK_INTERVAL_SECONDS)

    async def _check_and_run_due_jobs(self):
        now = utcnow()
        jobs_to_run = []

        with get_db_context() as db:
            due_jobs = db.query(Job).filter(
                Job.is_enabled == True,
                Job.schedule_type.in_(["cron", "interval"]),
                Job.next_run_at != None,
                Job.next_run_at <= now
            ).all()

            for job in due_jobs:
                if job.id not in self._running_jobs:
                    jobs_to_run.append(job.id)
                    job.next_run_at = calculate_next_run(job.schedule_type, job.schedule_value, now)

            uninitialized = db.query(Job).filter(
                Job.is_enabled == True,
                Job.schedule_type.in_(["cron", "interval"]),
                Job.next_run_at == None
            ).all()

            for job in uninitialized:
                job.next_run_at = calculate_next_run(job.schedule_type, job.schedule_value, now)

        for job_id in jobs_to_run:
            asyncio.create_task(self.execute_job(job_id, trigger_type="scheduled"))

    async def _file_watcher_loop(self):
        """Scans watched directories for enabled jobs and triggers when new files arrive."""
        while self._running:
            try:
                await self._check_file_triggers()
            except Exception as e:
                logger.error(f"Error in file watcher tick: {e}", exc_info=True)

            await asyncio.sleep(2) # Check every 2 seconds for responsive file arrival detection

    async def _check_file_triggers(self):
        with get_db_context() as db:
            # Query enabled jobs with watch_folder set
            watch_jobs = db.query(Job).filter(
                Job.is_enabled == True,
                Job.watch_folder != None,
                Job.watch_folder != ""
            ).all()

            for job in watch_jobs:
                folder = Path(job.watch_folder)
                if not folder.exists() or not folder.is_dir():
                    continue

                pattern = job.watch_pattern or "*.*"
                try:
                    for entry in folder.iterdir():
                        if entry.is_file() and fnmatch.fnmatch(entry.name, pattern):
                            file_str = str(entry.resolve())
                            mtime = entry.stat().st_mtime
                            cache_key = (job.id, file_str)

                            # Check if already processed
                            if cache_key in self._processed_files and self._processed_files[cache_key] == mtime:
                                continue

                            # Check if file is ready
                            if not is_file_ready(entry):
                                continue

                            # Mark file as tracked
                            self._processed_files[cache_key] = mtime
                            logger.info(f"File Trigger detected for Job {job.id} ('{job.name}'): {entry.name}")

                            # Trigger execution with file path
                            asyncio.create_task(
                                self.execute_job(
                                    job.id,
                                    trigger_type="file_watch",
                                    triggered_file=file_str
                                )
                            )
                except Exception as scan_err:
                    logger.debug(f"Error scanning folder {folder}: {scan_err}")

    async def execute_job(
        self,
        job_id: int,
        trigger_type: str = "manual",
        triggered_file: Optional[str] = None
    ) -> Optional[JobRun]:
        """Executes a single job, records execution log, and handles post-actions (e.g. archive)."""
        if job_id in self._running_jobs:
            logger.warning(f"Job {job_id} is already currently running. Skipping concurrent trigger.")
            return None

        self._running_jobs.add(job_id)
        run_record_id: Optional[int] = None
        watch_action = "none"
        archive_dir: Optional[str] = None

        try:
            # Step 1: Create initial JobRun record in DB
            with get_db_context() as db:
                job = db.query(Job).filter(Job.id == job_id).first()
                if not job:
                    logger.error(f"Job {job_id} not found.")
                    return None

                run_record = JobRun(
                    job_id=job.id,
                    trigger_type=trigger_type,
                    triggered_file=triggered_file,
                    status="running",
                    started_at=utcnow()
                )
                db.add(run_record)
                db.flush()
                run_record_id = run_record.id

                job.last_status = "running"
                job.last_run_at = run_record.started_at

                script_type = job.script_type
                script_path = job.script_path
                script_content = job.script_content
                arguments = job.get_arguments_list()
                working_dir = job.working_dir
                env_vars = job.get_environment_dict()
                timeout = job.timeout_seconds
                max_retries = job.max_retries
                retry_delay = job.retry_delay_seconds
                watch_action = (job.watch_action or "none").lower()
                archive_dir = job.archive_folder

            # If triggered by a file, inject file details into environment and arguments
            if triggered_file:
                env_vars["TRIGGER_FILE_PATH"] = triggered_file
                env_vars["TRIGGER_FILE_NAME"] = os.path.basename(triggered_file)
                # If {file} placeholder is present in arguments, replace it; else append file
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

            logger.info(f"Starting execution of job {job_id} (run_id={run_record_id}, trigger={trigger_type})")

            # Step 2: Execute the script
            result = await run_script(
                script_type=script_type,
                script_path=script_path,
                script_content=script_content,
                arguments=arguments,
                working_dir=working_dir,
                env_vars=env_vars,
                timeout_seconds=timeout
            )

            # Step 3: Update JobRun record with output and status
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

                if target_job:
                    target_job.last_status = result.status
                    if not target_job.next_run_at and target_job.is_enabled and target_job.schedule_type in ("cron", "interval"):
                        target_job.next_run_at = calculate_next_run(target_job.schedule_type, target_job.schedule_value)

            logger.info(f"Finished job {job_id} (status={result.status}, duration={result.duration_seconds}s)")

            # Step 4: Post-execution file actions (Archive or Delete)
            if triggered_file and result.status == "success" and os.path.exists(triggered_file):
                try:
                    src_file = Path(triggered_file)
                    if watch_action == "archive" and archive_dir:
                        dest_folder = Path(archive_dir)
                        dest_folder.mkdir(parents=True, exist_ok=True)
                        dest_path = dest_folder / src_file.name
                        # Handle collision if same filename exists in archive
                        if dest_path.exists():
                            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
                            dest_path = dest_folder / f"{src_file.stem}_{timestamp}{src_file.suffix}"
                        shutil.move(str(src_file), str(dest_path))
                        logger.info(f"Archived triggered file to: {dest_path}")
                    elif watch_action == "delete":
                        src_file.unlink()
                        logger.info(f"Deleted triggered file: {src_file}")
                except Exception as post_err:
                    logger.error(f"Failed to perform post-action '{watch_action}' on file {triggered_file}: {post_err}")

            # Step 5: Handle retry logic if failed and retries configured
            if result.status == "failed" and max_retries > 0 and trigger_type != "retry":
                logger.info(f"Job {job_id} failed. Scheduling retry in {retry_delay} seconds...")
                asyncio.create_task(self._delayed_retry(job_id, retry_delay, triggered_file))

        except Exception as e:
            logger.error(f"Unexpected error executing job {job_id}: {e}", exc_info=True)
            if run_record_id:
                with get_db_context() as db:
                    rec = db.query(JobRun).filter(JobRun.id == run_record_id).first()
                    if rec:
                        rec.status = "failed"
                        rec.finished_at = utcnow()
                        rec.error_message = str(e)
        finally:
            self._running_jobs.discard(job_id)

    async def _delayed_retry(self, job_id: int, delay_seconds: int, triggered_file: Optional[str] = None):
        await asyncio.sleep(delay_seconds)
        await self.execute_job(job_id, trigger_type="retry", triggered_file=triggered_file)


# Global singleton instance
scheduler_engine = JobSchedulerEngine()
