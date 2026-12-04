import time
import os
import shutil
import tempfile
import httpx

import test_cleanup

BASE_URL = "http://localhost:8080"
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
# Throwaway watch/archive folders (never touch the repo's temp_incoming / temp_archive)
_TMP_ROOT = tempfile.mkdtemp(prefix="nexus_newfeat_")
INCOMING_DIR = os.path.join(_TMP_ROOT, "incoming")
ARCHIVE_DIR = os.path.join(_TMP_ROOT, "archive")
CREATED_JOB_IDS = []


def _track(resp):
    """Remember created jobs so they can be deleted afterwards (interval jobs would otherwise keep firing)."""
    try:
        CREATED_JOB_IDS.append(resp.json()["id"])
    except Exception:
        pass
    return resp

def main():
    print("=== Testing Job Scheduler: Interval & File Arrival Triggers ===")
    
    # 1. Health check
    r = httpx.get(f"{BASE_URL}/health")
    assert r.status_code == 200, f"Health check failed: {r.text}"
    print("[PASS] Server health check OK")
    
    # 2. Test Interval Parsing & Job Creation (Every X Minutes / Hours)
    print("\n--- Testing 'Every X Minutes / Hours' Interval Scheduling ---")
    interval_job_payload = {
        "name": f"Every 15 Minutes Sync {int(time.time())}",
        "description": "Runs sync every 15 minutes",
        "script_type": "powershell",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_powershell.ps1"),
        "arguments": "-Environment Production",
        "schedule_type": "interval",
        "schedule_value": "15m",
        "timeout_seconds": 60,
        "is_active": True
    }
    r = _track(httpx.post(f"{BASE_URL}/api/jobs", json=interval_job_payload))
    assert r.status_code == 201, f"Failed to create interval job: {r.text}"
    job_data = r.json()
    job_id = job_data["id"]
    next_run = job_data["next_run_at"]
    print(f"[PASS] Created Interval Job #{job_id}: schedule_value='{job_data.get('schedule_value')}', next_run_at='{next_run}'")
    assert next_run is not None, "next_run_at should not be None for 15m interval!"
    
    # Also test Hours
    hourly_job_payload = {
        "name": f"Hourly Maintenance {int(time.time())}",
        "script_type": "python",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_python.py"),
        "schedule_type": "interval",
        "schedule_value": "2h",
        "is_active": True
    }
    r = _track(httpx.post(f"{BASE_URL}/api/jobs", json=hourly_job_payload))
    assert r.status_code == 201
    print(f"[PASS] Created Hourly Interval Job (Every 2 Hours): schedule_value='{r.json().get('schedule_value')}', next_run_at='{r.json().get('next_run_at')}'")
    assert r.json().get("next_run_at") is not None, "next_run_at should not be None for 2h interval!"

    # 3. Test File Arrival Trigger
    print("\n--- Testing 'File Arrival Trigger' ---")
    os.makedirs(INCOMING_DIR, exist_ok=True)
    os.makedirs(ARCHIVE_DIR, exist_ok=True)
    
    file_trigger_job_payload = {
        "name": f"Incoming CSV Processor {int(time.time())}",
        "description": "Triggered whenever a .csv arrives in watch folder",
        "script_type": "powershell",
        "script_path": os.path.join(BASE_DIR, "scripts", "sample_file_processor.ps1"),
        "schedule_type": "file_watch",
        "watch_folder": INCOMING_DIR,
        "watch_pattern": "*.csv",
        "watch_action": "archive",
        "archive_folder": ARCHIVE_DIR,
        "is_active": True
    }
    r = _track(httpx.post(f"{BASE_URL}/api/jobs", json=file_trigger_job_payload))
    assert r.status_code == 201, f"Failed to create file trigger job: {r.text}"
    watch_job = r.json()
    watch_job_id = watch_job["id"]
    print(f"[PASS] Created File Trigger Job #{watch_job_id}: watching '{INCOMING_DIR}' for '*.csv', action='archive'")

    # Drop a file into INCOMING_DIR
    test_file_path = os.path.join(INCOMING_DIR, "customers_20261202.csv")
    with open(test_file_path, "w") as f:
        f.write("id,customer_name,amount\n1,Acme Corp,12500.00\n2,Globex,8400.50\n")
    print(f"[INFO] Dropped test file: {test_file_path}")

    print("[INFO] Waiting for file watcher loop to detect and process file (~6-8s)...")
    time.sleep(8)

    # Check runs
    r = httpx.get(f"{BASE_URL}/api/runs?job_id={watch_job_id}")
    assert r.status_code == 200
    runs = r.json()
    assert len(runs) > 0, "No runs logged for file trigger job!"
    last_run = runs[0]
    print(f"[PASS] Run #{last_run['id']} status: {last_run['status']} (Exit Code: {last_run['exit_code']}, Duration: {last_run['duration_seconds']}s)")
    print(f"[PASS] Triggered File captured: {last_run.get('triggered_file')}")
    
    # Check stdout/stderr
    run_detail = httpx.get(f"{BASE_URL}/api/runs/{last_run['id']}").json()
    print("\n--- Script Output Sample ---")
    stdout_lines = run_detail.get('stdout', '').strip().split('\n')
    for line in stdout_lines[:10]:
        print(f"  > {line}")

    # Check file was archived
    archived_files = os.listdir(ARCHIVE_DIR)
    print(f"\n[PASS] Archive Folder contents: {archived_files}")
    assert any("customers_20261202" in f for f in archived_files), f"File was not moved to archive: {archived_files}"
    assert not os.path.exists(test_file_path), "Original file still in incoming folder!"
    print("[PASS] File successfully removed from incoming and moved to archive folder!")

    print("\n=== ALL INTERVAL & FILE TRIGGER TESTS PASSED! ===")

if __name__ == "__main__":
    test_cleanup.sweep(BASE_URL, ["new_features"])  # leftovers from an earlier crashed run
    try:
        main()
    finally:
        for _jid in CREATED_JOB_IDS:
            try:
                httpx.delete(f"{BASE_URL}/api/jobs/{_jid}")
            except Exception:
                pass
        test_cleanup.sweep(BASE_URL, ["new_features"])
        shutil.rmtree(_TMP_ROOT, ignore_errors=True)
