"""
VENDOR TOOL - issues a NexusOrchestrator license key. Do NOT ship this file's private key to customers.

    python scripts/make_license_key.py --licensee ACME --expires 2027-12-31 --edition ENT
    python scripts/make_license_key.py --licensee ACME --expires never --edition ENT     (perpetual license)
    python scripts/make_license_key.py --licensee ACME --expires 2027-12-31 --verify     (also re-checks the key)

The private key is read from license_private.key in the project folder (or --key-file). It is git-ignored and
excluded by prepare_server_copy.ps1. BACK IT UP somewhere safe (password manager / secrets vault): if it is lost
you can no longer issue keys that existing installs accept. If it is ever leaked, generate a new pair, replace
PUBLIC_KEY_B64 in app/license.py, and ship a new build plus new keys to every customer.
"""
import argparse
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cryptography.hazmat.primitives import serialization  # noqa: E402

from app import license as L  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="Issue a NexusOrchestrator license key")
    ap.add_argument("--licensee", required=True, help="Customer short code, 2-12 letters/digits, e.g. ACME")
    ap.add_argument("--expires", required=True, help="Last valid day, YYYY-MM-DD, or the word never for a perpetual license")
    ap.add_argument("--edition", default="STD", choices=sorted(L.EDITIONS), help="STD or ENT")
    ap.add_argument("--key-file", default=str(ROOT / "license_private.key"))
    ap.add_argument("--verify", action="store_true", help="Verify the issued key with the public key built into the app")
    a = ap.parse_args()

    kf = Path(a.key_file)
    if not kf.exists():
        print(f"Private key not found: {kf}", file=sys.stderr)
        return 2
    private = serialization.load_pem_private_key(kf.read_bytes(), password=None)
    expires = L.NEVER_EXPIRES if a.expires.strip().lower() == "never" else datetime.strptime(a.expires, "%Y-%m-%d").date()
    key = L.make_key(private, a.licensee, expires, a.edition)
    print(key)
    if a.verify:
        lic = L.parse_key(key)
        print(f"\nVerified: {lic.licensee} / {lic.edition_name} / valid through {'never (perpetual)' if lic.perpetual else lic.expires_on}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
