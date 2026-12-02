import asyncio
import os
import sys
from pathlib import Path

# Ensure project root is in sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.config import settings
from app.database import init_db, get_db_context
from app.models import Job, JobRun
from app.executor import run_script
from app.scheduler import scheduler_engine, calculate_next_run


async def test_all():
    print("=" * 60)
    print(" Running Job Scheduler Automated Verification Tests")
    print("=" * 60)

    # 1. Database Init Test
    print("[1/5] Testing database schema initialization...")
    init_db()
    print("  -> Database tables initialized successfully.")

    # 2. PowerShell Script Test
    print("\n[2/5] Testing PowerShell script execution...")
    ps_res = await run_script(
        script_type="powershell",
        script_path="sample_powershell.ps1",
        arguments=["-TaskName", "AutomatedTest", "-Environment", "Staging", "-SimulateWorkSeconds", "1"]
    )
    print(f"  -> Exit Code : {ps_res.exit_code}")
    print(f"  -> Status    : {ps_res.status}")
    print(f"  -> Duration  : {ps_res.duration_seconds}s")
    assert ps_res.status == "success", f"PowerShell test failed: {ps_res.stderr} {ps_res.error_message}"
    assert "PowerShell Job Execution Started" in ps_res.stdout
    print("  -> PowerShell execution verified successfully!")

    # 3. Windows Batch Script Test
    print("\n[3/5] Testing Windows Batch (.bat) script execution...")
    bat_res = await run_script(
        script_type="batch",
        script_path="sample_batch.bat",
        arguments=["ParamA", "ParamB"]
    )
    print(f"  -> Exit Code : {bat_res.exit_code}")
    print(f"  -> Status    : {bat_res.status}")
    print(f"  -> Duration  : {bat_res.duration_seconds}s")
    assert bat_res.status == "success", f"Batch test failed: {bat_res.stderr} {bat_res.error_message}"
    assert "Windows Batch (.bat) Job Started" in bat_res.stdout
    print("  -> Batch execution verified successfully!")

    # 4. Python Script Test
    print("\n[4/5] Testing Python script execution...")
    py_res = await run_script(
        script_type="python",
        script_path="sample_python.py",
        arguments=["--dataset", "ebay_items", "--limit", "50"]
    )
    print(f"  -> Exit Code : {py_res.exit_code}")
    print(f"  -> Status    : {py_res.status}")
    print(f"  -> Duration  : {py_res.duration_seconds}s")
    assert py_res.status == "success", f"Python test failed: {py_res.stderr} {py_res.error_message}"
    assert "Python Job Execution Started" in py_res.stdout
    print("  -> Python execution verified successfully!")

    # 5. Full End-to-End Engine & Database Test
    print("\n[5/5] Testing End-to-End Job Creation & Scheduler Trigger in DB...")
    with get_db_context() as db:
        # Clear previous test jobs if any
        db.query(Job).filter(Job.name.in_(["test-ps-job", "test-bat-job", "test-py-job"])).delete(synchronize_session=False)

        job_ps = Job(
            name="test-ps-job",
            description="PowerShell verification job",
            script_type="powershell",
            script_path="sample_powershell.ps1",
            arguments="-TaskName DailySync -Environment Production",
            schedule_type="cron",
            schedule_value="*/15 * * * *",
            is_enabled=True
        )
        job_bat = Job(
            name="test-bat-job",
            description="Batch verification job",
            script_type="batch",
            script_path="sample_batch.bat",
            arguments="arg1 arg2",
            schedule_type="interval",
            schedule_value="60",
            is_enabled=True
        )
        job_py = Job(
            name="test-py-job",
            description="Python verification job",
            script_type="python",
            script_path="sample_python.py",
            arguments="--mode test",
            schedule_type="manual",
            is_enabled=True
        )
        db.add_all([job_ps, job_bat, job_py])
        db.flush()

        ps_id = job_ps.id
        bat_id = job_bat.id
        py_id = job_py.id

    print(f"  -> Created DB Jobs: PS ID={ps_id}, BAT ID={bat_id}, PY ID={py_id}")

    # Trigger jobs through scheduler engine
    await scheduler_engine.execute_job(ps_id, trigger_type="manual")
    await scheduler_engine.execute_job(bat_id, trigger_type="manual")
    await scheduler_engine.execute_job(py_id, trigger_type="manual")

    # Verify execution history recorded in DB
    with get_db_context() as db:
        runs = db.query(JobRun).order_by(JobRun.id.desc()).limit(3).all()
        assert len(runs) >= 3, f"Expected at least 3 runs recorded, found {len(runs)}"
        for run in runs:
            print(f"  -> Recorded Run #{run.id} for Job #{run.job_id}: status={run.status}, exit_code={run.exit_code}, duration={run.duration_seconds}s")
            assert run.status == "success", f"Run {run.id} did not succeed: {run.error_message}"

    print("\n============================================================")
    print(" ALL VERIFICATION TESTS PASSED SUCCESSFULLY! ")
    print("============================================================")


if __name__ == "__main__":
    asyncio.run(test_all())
