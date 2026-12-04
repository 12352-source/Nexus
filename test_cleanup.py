"""
Shared cleanup helpers for the HTTP-based test scripts (battery_tests.py, test_new_features.py,
test_enterprise_features.py).

The tests create jobs, customers, credentials, users and API keys on the server under test. If a run
fails or is interrupted, those records used to be left behind (interval jobs would even keep firing).
Each script now calls sweep() when it starts (clears leftovers from earlier crashed runs) and again in a
`finally` block when it ends. Only records whose NAME matches the exact test patterns below are deleted.
"""
import re
from typing import Iterable, Optional, Pattern, Tuple

import httpx

# (api path, name field, compiled name pattern) per resource type
JOB_NAME_PATTERNS = {
    "battery": re.compile(r"^Battery .+ \d{10,}$"),
    "new_features": re.compile(r"^(Every 15 Minutes Sync|Hourly Maintenance|Incoming CSV Processor) \d{10,}$"),
    "enterprise": re.compile(
        r"^(software1-remote-prompt-job-|internal-ftp-poll-|serial-q-job-\d+-|multi-q-job-\d+-|daily-catchup-|poll-skiplog-)\d{10,}$"
    ),
}
ENTERPRISE_CUSTOMER = re.compile(r"^Software 1 Customer \d{10,}$")
ENTERPRISE_CREDENTIAL = re.compile(r"^(TEST_DOMAIN_SVC_|FTP_PARTNER_)\d{10,}$")
ENTERPRISE_USER = re.compile(r"^t_(viewer|operator)_\d{10,}$")
ENTERPRISE_APIKEY = re.compile(r"^AD_Rotator_\d{10,}$")


def _delete_matching(client: httpx.Client, base_url: str, path: str, name_key: str, pattern: Pattern) -> int:
    try:
        r = client.get(f"{base_url}{path}")
        if r.status_code != 200 or not isinstance(r.json(), list):
            return 0
        removed = 0
        for item in r.json():
            if pattern.match(str(item.get(name_key, ""))):
                if client.delete(f"{base_url}{path}/{item['id']}").status_code in (200, 204):
                    removed += 1
        return removed
    except Exception:
        return 0


def sweep(base_url: str, kinds: Iterable[str], quiet: bool = False) -> int:
    """
    Delete leftover test records. `kinds` is any of 'battery', 'new_features', 'enterprise'.
    Safe to call when the server is down (returns 0). Returns the number of records deleted.
    """
    total = 0
    try:
        with httpx.Client(timeout=10.0) as c:
            for kind in kinds:
                total += _delete_matching(c, base_url, "/api/jobs", "name", JOB_NAME_PATTERNS[kind])
            if "enterprise" in kinds:
                # Jobs first (customers/credentials may be referenced by them)
                total += _delete_matching(c, base_url, "/api/customers", "name", ENTERPRISE_CUSTOMER)
                total += _delete_matching(c, base_url, "/api/credentials", "name", ENTERPRISE_CREDENTIAL)
                total += _delete_matching(c, base_url, "/api/auth/users", "username", ENTERPRISE_USER)
                total += _delete_matching(c, base_url, "/api/auth/api-keys", "name", ENTERPRISE_APIKEY)
    except Exception:
        pass
    if total and not quiet:
        print(f"[cleanup] removed {total} leftover test record(s)")
    return total
