"""AWS Lambda entry point (API Gateway HTTP API, payload format 2.0)."""
import base64
import json
import logging
import os

import adapters
import service
import store as store_mod
import stripe_verify

log = logging.getLogger("licensing")
log.setLevel(logging.INFO)

_deps = None


def _build_deps():
    return {
        "store": store_mod.DynamoStore(os.environ["TABLE_NAME"]),
        "signer": adapters.SecretsManagerSigner(os.environ["SIGNING_SECRET_ARN"]),
        "mailer": adapters.SesMailer(os.environ["SENDER_EMAIL"], bcc=os.environ.get("BCC_EMAIL") or None),
        "alert": adapters.SnsAlert(os.environ["ALERT_TOPIC_ARN"]),
        "webhook_secrets": adapters.load_webhook_secrets(os.environ["STRIPE_WEBHOOK_SECRET_ARN"]),
    }


def _resp(status: int, body: dict):
    return {"statusCode": status, "headers": {"Content-Type": "application/json"}, "body": json.dumps(body)}


def process_webhook(raw_body: bytes, signature_header: str, deps: dict) -> dict:
    """Pure function used by the Lambda and by tests. Returns an API response dict."""
    try:
        stripe_verify.verify(raw_body, signature_header, deps["webhook_secrets"])
    except stripe_verify.SignatureError as e:
        log.warning("Rejected webhook: %s", e)
        return _resp(400, {"error": "invalid signature"})
    try:
        evt = json.loads(raw_body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return _resp(400, {"error": "invalid json"})
    try:
        out = service.handle_event(evt, store=deps["store"], signer=deps["signer"], mailer=deps["mailer"], alert=deps["alert"])
        log.info("event %s -> %s", evt.get("id"), out.get("result"))
        return _resp(200, out)
    except Exception as e:  # temporary failure: tell Stripe to retry, and tell staff
        log.exception("Failed processing event %s", evt.get("id"))
        deps["alert"]("Licensing: failed to process a payment event",
                      f"Stripe event {evt.get('id')} failed with {type(e).__name__}. Stripe will retry automatically. "
                      "If this keeps happening, issue the key by hand (Phase 1 runbook) and check the logs.")
        return _resp(500, {"error": "processing failed; will be retried"})


def lambda_handler(event, context):
    global _deps
    method = ((event.get("requestContext") or {}).get("http") or {}).get("method", "")
    path = event.get("rawPath", "")
    if method == "GET" and path.endswith("/health"):
        return _resp(200, {"ok": True})
    if method == "POST" and path.endswith("/webhook/stripe"):
        if _deps is None:
            _deps = _build_deps()
        body = event.get("body") or ""
        raw = base64.b64decode(body) if event.get("isBase64Encoded") else body.encode("utf-8")
        headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
        return process_webhook(raw, headers.get("stripe-signature", ""), _deps)
    return _resp(404, {"error": "not found"})
