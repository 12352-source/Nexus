"""
NexusOrchestrator license keys.

A key looks like this (the groups at the end are the signature, shown in blocks of 5 + 1 check character):

    NXO1-ACME-20271231-ENT-7K3QM9-4VZ2D1-... (about 18 blocks)

  NXO1       format version
  ACME       licensee short code (A-Z, 0-9; up to 12 characters)
  20271231   the last day the license is valid (readable, but part of what is signed, so it cannot be edited)
  ENT        edition (STD or ENT)
  the rest   an Ed25519 digital signature over "NXO1|ACME|20271231|ENT"

Why it cannot be forged: only the vendor holds the private key (license_private.key, never shipped). This app
contains only the PUBLIC key, which can check a key but cannot make one. Changing the licensee, the date or any
character of the signature makes verification fail.

The check characters are a typing aid, not security: every block ends with one character computed from the
other five, so a mistyped or swapped character is reported as "block 7 has a typo" before the signature is
even checked.
"""
import base64
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Optional

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Public half of the vendor signing key (see scripts/make_license_key.py for the private half's use).
PUBLIC_KEY_B64 = "j/nn2U+V59FoKV2jE0kFWzD1P6mXh0FRcdVKSS2Xc/M="

ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"  # Crockford base32: no I, L, O, U (easy to read aloud)
BLOCK = 5
WEIGHTS = (1, 3, 5, 7, 9)  # odd weights: any single wrong character always changes the check character
VERSION = "NXO1"
EDITIONS = {"STD": "Standard", "ENT": "Enterprise"}

NEVER_EXPIRES = date(9999, 12, 31)  # reserved date: a perpetual license (still signed like any other date)

WARN_DAYS = 30    # banner starts this many days before expiry
GRACE_DAYS = 14   # after expiry, jobs keep starting for this long (red banner), then automatic runs stop


class LicenseError(ValueError):
    """The key is malformed, mistyped or not genuine. The message is safe and meant to be shown to the user."""


@dataclass(frozen=True)
class License:
    licensee: str
    edition: str
    expires_on: date

    @property
    def perpetual(self) -> bool:
        return self.expires_on == NEVER_EXPIRES

    @property
    def edition_name(self) -> str:
        return EDITIONS.get(self.edition, self.edition)


def _check_char(block: str) -> str:
    total = sum(ALPHABET.index(ch) * w for ch, w in zip(block, WEIGHTS))
    return ALPHABET[total % 32]


def _signed_text(licensee: str, expires: str, edition: str) -> bytes:
    return f"{VERSION}|{licensee}|{expires}|{edition}".encode("ascii")


def _b32_encode(data: bytes) -> str:
    bits = "".join(f"{b:08b}" for b in data)
    bits += "0" * (-len(bits) % 5)
    return "".join(ALPHABET[int(bits[i:i + 5], 2)] for i in range(0, len(bits), 5))


def _b32_decode(text: str, nbytes: int) -> bytes:
    bits = "".join(f"{ALPHABET.index(ch):05b}" for ch in text)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, nbytes * 8, 8))


def make_key(private_key, licensee: str, expires_on: date, edition: str = "STD") -> str:
    """Vendor side: build a signed key. `private_key` is an Ed25519PrivateKey."""
    licensee = licensee.strip().upper()
    edition = edition.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{2,12}", licensee):
        raise ValueError("Licensee must be 2-12 letters/digits (no spaces or dashes).")
    if edition not in EDITIONS:
        raise ValueError(f"Edition must be one of {sorted(EDITIONS)}.")
    expires = expires_on.strftime("%Y%m%d")
    sig = private_key.sign(_signed_text(licensee, expires, edition))
    body = _b32_encode(sig)
    blocks = [body[i:i + BLOCK].ljust(BLOCK, "0") for i in range(0, len(body), BLOCK)]
    blocks = [b + _check_char(b) for b in blocks]
    return "-".join([VERSION, licensee, expires, edition] + blocks)


def parse_key(text: str, public_key_b64: str = PUBLIC_KEY_B64) -> License:
    """Verifies a key. Raises LicenseError with a plain-English reason; never returns an unverified license."""
    raw = re.sub(r"[\s]+", "", (text or "")).upper().replace("_", "-")
    parts = [p for p in raw.split("-") if p]
    if len(parts) < 6 or parts[0] != VERSION:
        raise LicenseError("This is not a NexusOrchestrator license key (it should start with NXO1- and have several dash-separated parts).")
    _, licensee, expires, edition, *blocks = parts
    if not re.fullmatch(r"[A-Z0-9]{2,12}", licensee):
        raise LicenseError("The licensee part of the key looks wrong. Re-copy the key exactly as it was issued.")
    if not re.fullmatch(r"\d{8}", expires):
        raise LicenseError("The date part of the key looks wrong. Re-copy the key exactly as it was issued.")
    try:
        expires_on = datetime.strptime(expires, "%Y%m%d").date()
    except ValueError:
        raise LicenseError("The date part of the key is not a real date. Re-copy the key exactly as it was issued.")
    if edition not in EDITIONS:
        raise LicenseError("The edition part of the key looks wrong. Re-copy the key exactly as it was issued.")

    expected_blocks = -(-(-(-64 * 8 // 5)) // BLOCK)  # 64-byte signature = 103 characters = 21 blocks of 5
    if len(blocks) != expected_blocks:
        raise LicenseError(f"The key is incomplete or has extra text: expected {expected_blocks} signature blocks, found {len(blocks)}. Re-copy the whole key.")
    data = ""
    for n, blk in enumerate(blocks, start=1):
        if len(blk) != BLOCK + 1 or any(ch not in ALPHABET for ch in blk):
            raise LicenseError(f"Block {n} of the signature ('{blk}') has a wrong length or an invalid character. Letters I, L, O and U are never used; check for 1/I, 0/O mix-ups.")
        if _check_char(blk[:BLOCK]) != blk[BLOCK]:
            raise LicenseError(f"Block {n} of the signature ('{blk}') has a typo. Compare it with the issued key.")
        data += blk[:BLOCK]
    try:
        sig = _b32_decode(data, 64)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public_key_b64)).verify(sig, _signed_text(licensee, expires, edition))
    except (InvalidSignature, ValueError):
        raise LicenseError("This key is not genuine, or the licensee, date or edition was changed after it was issued.")
    return License(licensee=licensee, edition=edition, expires_on=expires_on)


@dataclass(frozen=True)
class LicenseStatus:
    state: str                      # none | valid | expiring | grace | expired
    license: Optional[License]
    days_left: Optional[int]        # negative once expired
    grace_ends_on: Optional[date]
    message: str

    @property
    def blocks_automatic_runs(self) -> bool:
        """True when licensing should stop NEW automatic runs (only meaningful if enforcement is switched on)."""
        return self.state in ("none", "expired")


def evaluate(lic: Optional[License], today: Optional[date] = None) -> LicenseStatus:
    today = today or date.today()
    if lic is None:
        return LicenseStatus("none", None, None, None, "No license key has been applied. Ask your vendor for a key and apply it under Vault & Access Control, License.")
    if lic.perpetual:
        return LicenseStatus("valid", lic, None, None, f"Licensed to {lic.licensee} ({lic.edition_name}). This license never expires.")
    days_left = (lic.expires_on - today).days
    grace_end = lic.expires_on + timedelta(days=GRACE_DAYS)
    if days_left > WARN_DAYS:
        return LicenseStatus("valid", lic, days_left, grace_end, f"Licensed to {lic.licensee} ({lic.edition_name}) through {lic.expires_on.isoformat()}.")
    if days_left >= 0:
        return LicenseStatus("expiring", lic, days_left, grace_end, f"License expires in {days_left} day(s) on {lic.expires_on.isoformat()}. Apply a renewal key to avoid interruption.")
    if today <= grace_end:
        return LicenseStatus("grace", lic, days_left, grace_end,
                             f"License EXPIRED on {lic.expires_on.isoformat()}. Jobs keep running until {grace_end.isoformat()}; after that, scheduled runs stop. Apply a renewal key now.")
    return LicenseStatus("expired", lic, days_left, grace_end,
                         f"License expired on {lic.expires_on.isoformat()} and the grace period ended {grace_end.isoformat()}. Scheduled runs are stopped until a valid key is applied.")
