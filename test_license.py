"""
Offline tests for license keys (app/license.py). No server needed.

Usage:  python test_license.py        Exit code: 0 = all passed, 1 = failures.
"""
import base64
import sys
from datetime import date, timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import license as L

FAILS = []
ROOT = Path(__file__).resolve().parent


def check(name, cond, detail=""):
    print(("PASS  " if cond else "FAIL  ") + name + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def rejects(key, fragment, name):
    try:
        L.parse_key(key)
        check(name, False, "key was accepted")
    except L.LicenseError as e:
        check(name, fragment.lower() in str(e).lower(), str(e))


def rejects_forge(key, parse):
    try:
        parse(key.replace("20271231", "99991231", 1))
        return False
    except L.LicenseError:
        return True


def main():
    # Use the real vendor key when present (proves the key shipped in the app matches), else a throwaway pair.
    kf = ROOT / "license_private.key"
    if kf.exists():
        priv = serialization.load_pem_private_key(kf.read_bytes(), password=None)
        pub_b64 = L.PUBLIC_KEY_B64
        check("shipped public key matches the vendor private key",
              base64.b64encode(priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode() == L.PUBLIC_KEY_B64)
    else:
        priv = Ed25519PrivateKey.generate()
        pub_b64 = base64.b64encode(priv.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
        print("NOTE  license_private.key not present: using a throwaway key pair")

    def parse(k):
        return L.parse_key(k, public_key_b64=pub_b64)

    key = L.make_key(priv, "acme", date(2027, 12, 31), "ent")
    lic = parse(key)
    check("round trip: licensee/edition/date", (lic.licensee, lic.edition, lic.expires_on) == ("ACME", "ENT", date(2027, 12, 31)), lic)
    check("edition name", lic.edition_name == "Enterprise")
    check("readable date and licensee are visible in the key", key.startswith("NXO1-ACME-20271231-ENT-"), key[:40])
    check("same input gives same key (deterministic)", key == L.make_key(priv, "ACME", date(2027, 12, 31), "ENT"))

    # forgiving input
    check("accepts lower case + spaces + line breaks", parse(" " + key.lower().replace("-", "-\n", 3) + " ").licensee == "ACME")

    # tampering: the date, licensee and edition are signed
    def swap(k, old, new):
        return k.replace(old, new, 1)
    for label, bad in (("later date", swap(key, "20271231", "20301231")), ("other licensee", swap(key, "ACME", "EVIL")), ("other edition", swap(key, "-ENT-", "-STD-"))):
        try:
            parse(bad); check(f"tamper ({label}) rejected", False)
        except L.LicenseError as e:
            check(f"tamper ({label}) rejected as not genuine", "not genuine" in str(e), str(e))

    # typo detection pinpoints the block
    parts = key.split("-")
    sig_blocks = parts[4:]
    check("21 signature blocks of 6", len(sig_blocks) == 21 and all(len(b) == 6 for b in sig_blocks), len(sig_blocks))

    def with_block(n, new):
        p = list(parts)
        p[3 + n] = new
        return "-".join(p)
    b7 = sig_blocks[6]
    wrong_char = "A" if b7[0] != "A" else "B"
    rejects(with_block(7, wrong_char + b7[1:]), "block 7", "single mistyped character -> reports block 7")
    swapped = b7[1] + b7[0] + b7[2:] if b7[0] != b7[1] and abs(L.ALPHABET.index(b7[0]) - L.ALPHABET.index(b7[1])) != 16 else None
    if swapped:
        rejects(with_block(7, swapped), "block 7", "two swapped neighbouring characters -> reports block 7")
    rejects(with_block(3, "ILOU01"), "block 3", "forbidden letters I/L/O/U -> reports block 3")

    # every possible single-character substitution in a block is caught by the check character
    caught = 0
    total = 0
    blk = sig_blocks[0]
    for pos in range(5):
        for ch in L.ALPHABET:
            if ch == blk[pos]:
                continue
            total += 1
            cand = blk[:pos] + ch + blk[pos + 1:]
            if L._check_char(cand[:5]) != cand[5]:
                caught += 1
    check("all single-character substitutions detected by check character", caught == total, f"{caught}/{total}")

    # structure problems
    rejects("hello world", "not a nexusorchestrator license key", "garbage rejected")
    rejects("", "not a nexusorchestrator license key", "empty rejected")
    rejects("-".join(parts[:-2]), "incomplete", "truncated key rejected")
    rejects(key + "-ABCDE1", "incomplete or has extra", "extra block rejected")
    rejects(swap(key, "20271231", "20271399"), "not a real date", "impossible date rejected")

    # a key signed by someone else's private key is not accepted by our public key
    other = Ed25519PrivateKey.generate()
    forged = L.make_key(other, "ACME", date(2099, 1, 1), "ENT")
    try:
        parse(forged); check("key from a different signer rejected", False)
    except L.LicenseError as e:
        check("key from a different signer rejected", "not genuine" in str(e), str(e))

    try:
        L.make_key(priv, "bad name!", date(2027, 1, 1)); check("make_key rejects bad licensee", False)
    except ValueError:
        check("make_key rejects bad licensee", True)

    # states around the dates
    exp = date(2027, 6, 30)
    lic = L.License("ACME", "ENT", exp)
    cases = [
        (exp - timedelta(days=31), "valid"),
        (exp - timedelta(days=30), "expiring"),
        (exp, "expiring"),
        (exp + timedelta(days=1), "grace"),
        (exp + timedelta(days=L.GRACE_DAYS), "grace"),
        (exp + timedelta(days=L.GRACE_DAYS + 1), "expired"),
    ]
    for today, want in cases:
        st = L.evaluate(lic, today)
        check(f"state on {today} ({(today - exp).days:+d} days) is {want}", st.state == want, st.state)
    check("no license -> 'none'", L.evaluate(None).state == "none")
    check("none and expired block automatic runs; grace/expiring/valid do not",
          L.evaluate(None).blocks_automatic_runs and L.evaluate(lic, exp + timedelta(days=60)).blocks_automatic_runs
          and not L.evaluate(lic, exp + timedelta(days=5)).blocks_automatic_runs and not L.evaluate(lic, exp).blocks_automatic_runs)

    print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nAll license tests passed.")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
