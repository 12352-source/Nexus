"""Verifies Stripe webhook signatures (HMAC-SHA256 over "<timestamp>.<raw body>"), no Stripe library needed."""
import hashlib
import hmac
import time
from typing import Iterable, Optional


class SignatureError(Exception):
    """The webhook call is not provably from Stripe. The message is safe to log (it never contains secrets)."""


def verify(payload: bytes, header: str, secrets: Iterable[str], tolerance: int = 300, now: Optional[float] = None) -> None:
    """Raises SignatureError unless `header` carries a valid signature for `payload` made with one of `secrets`.

    Several secrets are accepted so a webhook secret can be rotated without downtime.
    `tolerance` is how many seconds old a signature may be (replay protection).
    """
    if not header:
        raise SignatureError("Missing Stripe-Signature header.")
    items = [p.split("=", 1) for p in header.split(",") if "=" in p]
    stamps = [v for k, v in items if k.strip() == "t"]
    sigs = [v.strip() for k, v in items if k.strip() == "v1"]
    if not stamps or not sigs:
        raise SignatureError("Malformed Stripe-Signature header.")
    try:
        ts = int(stamps[0])
    except ValueError:
        raise SignatureError("Malformed Stripe-Signature timestamp.")
    current = time.time() if now is None else now
    if abs(current - ts) > tolerance:
        raise SignatureError("Signature timestamp is outside the allowed window (possible replay).")
    secrets = [s for s in secrets if s]
    if not secrets:
        raise SignatureError("No webhook secret is configured.")
    signed = f"{stamps[0]}.".encode("ascii") + payload
    for secret in secrets:
        expected = hmac.new(secret.encode("utf-8"), signed, hashlib.sha256).hexdigest()
        if any(hmac.compare_digest(expected, s) for s in sigs):
            return
    raise SignatureError("Signature does not match.")
