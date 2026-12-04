import time
import os
import httpx
import tempfile

BASE_URL = "http://localhost:8080"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def run_battery():
    print("======================================================================")
    print("            COMPREHENSIVE JOB SCHEDULER TEST BATTERY                 ")
    print("======================================================================")
    passed = 0
    total = 0

    def check(name, condition, details=""):
        nonlocal passed, total
        total += 1
        if condition:
            passed += 1
            print(f"[PASS] {total:02d}. {name} {details}")
        else:
            print(f"[FAIL] {total:02d}. {name} - FAILED! {details}")
            assert False, f"Test failed: {name} - {details}"

    def wait_for_run(job_id, max_wait=15):
        for _ in range(max_wait):
            time.sleep(1)
            r = httpx.get(f"{BASE_URL}/api/runs?job_id={job_id}")
            runs = r.json()
            if runs and runs[0]["status"] in ("success", "failed", "timeout"):
                return httpx.get(f"{BASE_URL}/api/runs/{runs[0]['id']}").json()
        return None

    # ----------------------------------------------------
    # TEST 1: Health & System Status Endpoints
    # ----------------------------------------------------
    r = httpx.get(f"{BASE_URL}/health")
    check("System Health API Check", r.status_code == 200, f"Status: {r.json().get('status')}")

    r = httpx.get(f"{BASE_URL}/api/status")
    status_data = r.json()
    check("System Metrics API Check", r.status_code == 200 and "active_jobs_count" in status_data, f"Total jobs: {status_data.get('total_jobs_count')}, Active: {status_data.get('active_jobs_count')}, DB: {status_data.get('database_type')}")

    # ----------------------------------------------------
    # TEST 2: PowerShell Execution (.ps1) with Arguments & Env Vars
    # ----------------------------------------------------
    ps1_payload = {
        "name": f"Battery PS1 Test {int(time.time()*1000)}",
        "description": "Verifies powershell execution with params",
        "script_type": "powershell",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_powershell.ps1"),
        "arguments": "-Environment Production -Iterations 2",
        "environment_vars": '{"CUSTOM_KEY": "BatteryTestValue"}',
        "schedule_type": "manual",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=ps1_payload)
    check("Create PowerShell Job", r.status_code == 201)
    ps1_id = r.json()["id"]

    # Trigger Run
    r = httpx.post(f"{BASE_URL}/api/jobs/{ps1_id}/run")
    check("Trigger PowerShell Job ('Run Now')", r.status_code == 200)

    run_data = wait_for_run(ps1_id)
    check("PowerShell Job Completed Successfully", run_data and run_data["status"] == "success", f"Exit: {run_data['exit_code']}, Time: {run_data['duration_seconds']}s")
    check("PowerShell Output Captured", "Production" in run_data["stdout"] and "completed successfully" in run_data["stdout"].lower())

    # ----------------------------------------------------
    # TEST 3: Windows Batch Execution (.bat)
    # ----------------------------------------------------
    bat_payload = {
        "name": f"Battery Batch Test {int(time.time()*1000)}",
        "description": "Verifies cmd.exe .bat script execution",
        "script_type": "batch",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_batch.bat"),
        "arguments": "DevMode",
        "schedule_type": "manual",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=bat_payload)
    check("Create Batch Job", r.status_code == 201)
    bat_id = r.json()["id"]

    r = httpx.post(f"{BASE_URL}/api/jobs/{bat_id}/run")
    check("Trigger Batch Job ('Run Now')", r.status_code == 200)

    run_data = wait_for_run(bat_id)
    check("Batch Job Completed Successfully", run_data and run_data["status"] == "success", f"Exit: {run_data['exit_code']}, Time: {run_data['duration_seconds']}s")
    check("Batch Stdout Captured", "completed successfully" in run_data["stdout"].lower())

    # ----------------------------------------------------
    # TEST 4: Python Execution (.py)
    # ----------------------------------------------------
    py_payload = {
        "name": f"Battery Python Test {int(time.time()*1000)}",
        "description": "Verifies python interpreter execution",
        "script_type": "python",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_python.py"),
        "arguments": "--task battery --items 3",
        "schedule_type": "manual",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=py_payload)
    check("Create Python Job", r.status_code == 201)
    py_id = r.json()["id"]

    r = httpx.post(f"{BASE_URL}/api/jobs/{py_id}/run")
    check("Trigger Python Job ('Run Now')", r.status_code == 200)

    run_data = wait_for_run(py_id)
    check("Python Job Completed Successfully", run_data and run_data["status"] == "success", f"Exit: {run_data['exit_code']}, Time: {run_data['duration_seconds']}s")
    check("Python Stdout Captured", "records_processed" in run_data["stdout"])

    # ----------------------------------------------------
    # TEST 5: Inline Script Execution (No external file needed)
    # ----------------------------------------------------
    inline_payload = {
        "name": f"Battery Inline Python {int(time.time()*1000)}",
        "description": "Executes inline script directly stored in DB",
        "script_type": "python",
        "script_content": "import sys\nprint('INLINE_EXECUTION_VERIFIED')\nprint(f'Python version: {sys.version.split()[0]}')\n",
        "schedule_type": "manual",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=inline_payload)
    check("Create Inline Python Job", r.status_code == 201)
    inline_id = r.json()["id"]

    r = httpx.post(f"{BASE_URL}/api/jobs/{inline_id}/run")
    run_data = wait_for_run(inline_id)
    check("Inline Script Execution", run_data and "INLINE_EXECUTION_VERIFIED" in run_data["stdout"])

    # ----------------------------------------------------
    # TEST 6: Failure & Error Handling (Non-zero exit code + stderr capture)
    # ----------------------------------------------------
    fail_payload = {
        "name": f"Battery Error Handling Test {int(time.time()*1000)}",
        "description": "Verifies that script errors are trapped, logged, and exit codes tracked",
        "script_type": "powershell",
        "script_content": "Write-Error 'Intentional simulated failure for test'; exit 42",
        "schedule_type": "manual",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=fail_payload)
    fail_id = r.json()["id"]
    r = httpx.post(f"{BASE_URL}/api/jobs/{fail_id}/run")

    fail_run = wait_for_run(fail_id)
    check("Failure Trapping (Status = 'failed')", fail_run and fail_run["status"] == "failed")
    check("Exit Code Accuracy (Captured code 42)", fail_run["exit_code"] == 42, f"Code: {fail_run['exit_code']}")
    check("Stderr Captured", "Intentional simulated failure" in (fail_run["stderr"] or fail_run["stdout"]))

    # ----------------------------------------------------
    # TEST 7: Execution Timeout Enforcement
    # ----------------------------------------------------
    timeout_payload = {
        "name": f"Battery Timeout Test {int(time.time()*1000)}",
        "description": "Verifies execution timeout terminates runaway processes",
        "script_type": "powershell",
        "script_content": "Start-Sleep -Seconds 30; Write-Output 'Should not reach here'",
        "timeout_seconds": 3,  # Short 3 second timeout
        "schedule_type": "manual",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=timeout_payload)
    timeout_id = r.json()["id"]
    r = httpx.post(f"{BASE_URL}/api/jobs/{timeout_id}/run")

    timeout_run = wait_for_run(timeout_id, max_wait=15)
    check("Timeout Enforcement (Marked as 'timeout')", timeout_run and timeout_run["status"] == "timeout")
    check("Timeout Error Logged", "timed out" in (timeout_run.get("error_message") or "").lower())

    # ----------------------------------------------------
    # TEST 8: Interval Scheduling Calculations (Minutes & Hours)
    # ----------------------------------------------------
    mins_payload = {
        "name": f"Battery Interval 30m {int(time.time()*1000)}",
        "script_type": "python",
        "script_content": "print('interval')",
        "schedule_type": "interval",
        "schedule_value": "30m",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=mins_payload)
    check("30-Minute Interval Calculated", r.json()["next_run_at"] is not None)

    hours_payload = {
        "name": f"Battery Interval 6h {int(time.time()*1000)}",
        "script_type": "python",
        "script_content": "print('interval')",
        "schedule_type": "interval",
        "schedule_value": "6h",
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=hours_payload)
    check("6-Hour Interval Calculated", r.json()["next_run_at"] is not None)

    # ----------------------------------------------------
    # TEST 9: File Arrival Trigger with Auto-Archive
    # ----------------------------------------------------
    watch_dir = os.path.join(tempfile.gettempdir(), f"watch_{int(time.time())}")
    archive_dir = os.path.join(tempfile.gettempdir(), f"archive_{int(time.time())}")
    os.makedirs(watch_dir, exist_ok=True)
    os.makedirs(archive_dir, exist_ok=True)

    file_payload = {
        "name": f"Battery File Watcher {int(time.time()*1000)}",
        "script_type": "powershell",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_file_processor.ps1"),
        "schedule_type": "file_watch",
        "watch_folder": watch_dir,
        "watch_pattern": "*.csv",
        "watch_action": "archive",
        "archive_folder": archive_dir,
        "is_enabled": True
    }
    r = httpx.post(f"{BASE_URL}/api/jobs", json=file_payload)
    watch_job_id = r.json()["id"]

    # Drop trigger file
    test_file = os.path.join(watch_dir, "test_data.csv")
    with open(test_file, "w") as f:
        f.write("colA,colB\n123,456\n")

    # Wait for loop to pick it up (polls every 5s)
    found = False
    for _ in range(12):
        time.sleep(1)
        r = httpx.get(f"{BASE_URL}/api/runs?job_id={watch_job_id}")
        if r.json():
            found = True
            break
    check("File Arrival Detected & Triggered Script", found)
    time.sleep(1)
    archived = os.listdir(archive_dir)
    check("Processed File Moved to Archive Folder", "test_data.csv" in archived)

    # ----------------------------------------------------
    # TEST 10: CRUD Operations (Update & Delete)
    # ----------------------------------------------------
    update_payload = {"description": "Updated Description", "is_enabled": False}
    r = httpx.put(f"{BASE_URL}/api/jobs/{ps1_id}", json=update_payload)
    check("Update Job Details & Toggle Disabled", r.status_code == 200 and r.json()["is_enabled"] is False)

    r = httpx.delete(f"{BASE_URL}/api/jobs/{ps1_id}")
    check("Delete Job from Database", r.status_code in (200, 204), f"HTTP Status: {r.status_code}")

    # Confirm deletion
    r = httpx.get(f"{BASE_URL}/api/jobs/{ps1_id}")
    check("Confirm Deleted Job is 404", r.status_code == 404)

    # ----------------------------------------------------
    # Clean up temp folders
    # ----------------------------------------------------
    import shutil
    shutil.rmtree(watch_dir, ignore_errors=True)
    shutil.rmtree(archive_dir, ignore_errors=True)

    print("======================================================================")
    print(f"       BATTERY SUMMARY: {passed}/{total} TESTS PASSED (100% SUCCESS)  ")
    print("======================================================================")

def cleanup_battery_jobs():
    """Delete every job this battery created (all are named 'Battery ...'), even if a check failed midway."""
    try:
        for j in httpx.get(f"{BASE_URL}/api/jobs").json():
            if str(j.get("name", "")).startswith("Battery "):
                httpx.delete(f"{BASE_URL}/api/jobs/{j['id']}")
    except Exception as exc:
        print(f"[WARN] Battery job cleanup skipped: {exc}")


if __name__ == "__main__":
    try:
        run_battery()
    finally:
        cleanup_battery_jobs()
