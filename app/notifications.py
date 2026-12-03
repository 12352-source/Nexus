import asyncio
from datetime import datetime
from email.message import EmailMessage
import html
import logging
import re
import smtplib
import ssl
from typing import Any, Dict, List, Optional, Tuple

from app.config import settings
from app.database import get_db_context
from app.models import AuditLog, Credential, Customer, Job, JobRun
from app.security import vault_crypto

logger = logging.getLogger("scheduler.notifications")


def parse_email_addresses(raw: Optional[str]) -> List[str]:
    """Splits comma- or semicolon-delimited email strings into a deduplicated list."""
    if not raw:
        return []
    seen = set()
    result: List[str] = []
    for part in re.split(r"[,;]+", raw):
        addr = part.strip()
        if addr and "@" in addr and addr.lower() not in seen:
            seen.add(addr.lower())
            result.append(addr)
    return result


def resolve_alert_recipients(
    job_alert_email: Optional[str],
    customer_alert_email: Optional[str],
    fallback_email: Optional[str] = None,
) -> Tuple[List[str], Optional[str]]:
    """
    Resolves error notification recipients with strict Job -> Client -> System Fallback precedence:
      1. Job's alert_email (if configured)
      2. Client / Customer Folder's alert_email (if job's alert_email is blank)
      3. Optional system-wide SMTP_FALLBACK_TO (if neither job nor client has an address)
    Returns (recipient_list, source_label).
    """
    job_addrs = parse_email_addresses(job_alert_email)
    if job_addrs:
        return job_addrs, "job"

    cust_addrs = parse_email_addresses(customer_alert_email)
    if cust_addrs:
        return cust_addrs, "client"

    fb_addrs = parse_email_addresses(fallback_email if fallback_email is not None else settings.SMTP_FALLBACK_TO)
    if fb_addrs:
        return fb_addrs, "system_fallback"

    return [], None


def is_smtp_ready(db=None) -> bool:
    """Checks whether SMTP delivery is configured either via .env or an 'SMTP_RELAY' Vault credential."""
    if not settings.SMTP_ENABLED:
        return False
    if settings.SMTP_HOST:
        return True
    if db is not None:
        cred_name = settings.SMTP_CREDENTIAL_NAME or "SMTP_RELAY"
        cred = db.query(Credential).filter(Credential.name == cred_name).first()
        if cred and cred.host:
            return True
    return False


def _load_smtp_runtime_config(db) -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "enabled": settings.SMTP_ENABLED,
        "host": settings.SMTP_HOST,
        "port": settings.SMTP_PORT,
        "from_addr": settings.SMTP_FROM,
        "username": settings.SMTP_USERNAME,
        "password": settings.SMTP_PASSWORD,
        "use_tls": settings.SMTP_USE_TLS,
        "use_ssl": settings.SMTP_USE_SSL,
        "verify_cert": settings.SMTP_VERIFY_CERT,
        "timeout": settings.SMTP_TIMEOUT_SECONDS,
    }

    cred_name = settings.SMTP_CREDENTIAL_NAME or "SMTP_RELAY"
    cred = db.query(Credential).filter(Credential.name == cred_name).first()
    if cred:
        dec_pw = vault_crypto.decrypt_secret(cred.encrypted_secret) or ""
        extra = vault_crypto.decrypt_json(cred.encrypted_extra)
        if cred.host and not cfg["host"]:
            cfg["host"] = cred.host
        if cred.port and cfg["port"] == 25:
            cfg["port"] = cred.port
        if cred.username:
            cfg["username"] = cred.username
        if dec_pw:
            cfg["password"] = dec_pw
        if extra.get("from_addr"):
            cfg["from_addr"] = str(extra["from_addr"])
        if "use_tls" in extra:
            cfg["use_tls"] = bool(extra["use_tls"])
        if "use_ssl" in extra:
            cfg["use_ssl"] = bool(extra["use_ssl"])

    return cfg


def _build_error_email_message(
    *,
    from_addr: str,
    recipients: List[str],
    source: str,
    job_name: str,
    script_type: str,
    customer_name: str,
    customer_code: str,
    run_id: Optional[int],
    trigger_type: str,
    status: str,
    exit_code: Optional[int],
    server: str,
    queue_name: str,
    started_at: Optional[datetime],
    finished_at: Optional[datetime],
    duration_seconds: Optional[float],
    error_message: Optional[str],
    stderr: Optional[str],
    stdout: Optional[str],
    is_test: bool = False,
) -> EmailMessage:
    status_upper = "TEST ALERT" if is_test else (status or "FAILED").upper()
    run_tag = f"Run #{run_id}" if run_id is not None else "Test Notification"
    subject = f"[{settings.APP_NAME} {status_upper}] [{customer_code}] Job '{job_name}' ({run_tag})"

    source_desc = {
        "job": "Job-Level Alert Email (Override)",
        "client": f"Client-Level Fallback Email ({customer_code})",
        "system_fallback": "System Default Fallback Email",
    }.get(source, source or "Configured Address")

    started_str = started_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z") if started_at else "-"
    finished_str = finished_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z") if finished_at else "-"
    dur_str = f"{duration_seconds:.2f}s" if duration_seconds is not None else "-"
    exit_str = str(exit_code) if exit_code is not None else "-"
    stderr_tail = (stderr or "").strip()[-4000:] or "(No stderr output)"
    stdout_tail = (stdout or "").strip()[-2000:] or "(No stdout output)"
    diag_line = (error_message or "").strip() or ("Simulated test alert email." if is_test else "Job exited with an error status.")
    dash_line = f"\nDashboard URL : {settings.DASHBOARD_BASE_URL}" if settings.DASHBOARD_BASE_URL else ""

    plain_body = (
        f"{settings.APP_NAME} — Job Error Notification\n"
        f"{'=' * 64}\n"
        f"Status        : {status_upper}\n"
        f"Client        : {customer_name} [{customer_code}]\n"
        f"Job Name      : {job_name} ({script_type})\n"
        f"Alert Routing : {', '.join(recipients)} ({source_desc})\n"
        f"Run / Trigger : {run_tag} ({trigger_type})\n"
        f"Target Server : {server} | Queue: {queue_name}\n"
        f"Started At    : {started_str}\n"
        f"Finished At   : {finished_str} (Duration: {dur_str})\n"
        f"Exit Code     : {exit_str}\n"
        f"Diagnostic    : {diag_line}"
        f"{dash_line}\n\n"
        f"--- Standard Error (stderr - Secrets Redacted) ---\n{stderr_tail}\n\n"
        f"--- Standard Output Tail (stdout - Secrets Redacted) ---\n{stdout_tail}\n"
    )

    dash_html = (
        f'<p style="margin-top:14px;"><a href="{html.escape(settings.DASHBOARD_BASE_URL)}" '
        f'style="background:#4f46e5;color:#ffffff;padding:8px 14px;border-radius:6px;text-decoration:none;font-weight:600;">'
        f"Open {html.escape(settings.APP_NAME)} Dashboard</a></p>"
        if settings.DASHBOARD_BASE_URL
        else ""
    )

    html_body = f"""<!DOCTYPE html>
<html>
<body style="font-family:Segoe UI,Arial,sans-serif;background:#f8fafc;color:#0f172a;padding:18px;">
  <div style="max-width:700px;margin:0 auto;background:#ffffff;border:1px solid #e2e8f0;border-radius:10px;overflow:hidden;">
    <div style="background:#991b1b;color:#ffffff;padding:14px 20px;">
      <div style="font-size:12px;opacity:0.9;text-transform:uppercase;letter-spacing:0.6px;">{html.escape(settings.APP_NAME)} Alert</div>
      <h2 style="margin:4px 0 0 0;font-size:18px;">[{html.escape(customer_code)}] {html.escape(job_name)} &mdash; {html.escape(status_upper)}</h2>
    </div>
    <div style="padding:18px 20px;font-size:13px;line-height:1.5;">
      <table style="width:100%;border-collapse:collapse;margin-bottom:14px;">
        <tr><td style="padding:5px 8px;color:#64748b;width:150px;">Client Folder</td><td style="padding:5px 8px;font-weight:600;">{html.escape(customer_name)} (<code>{html.escape(customer_code)}</code>)</td></tr>
        <tr><td style="padding:5px 8px;color:#64748b;">Alert Recipient(s)</td><td style="padding:5px 8px;"><code>{html.escape(', '.join(recipients))}</code> <span style="color:#64748b;">&mdash; {html.escape(source_desc)}</span></td></tr>
        <tr><td style="padding:5px 8px;color:#64748b;">Run &amp; Trigger</td><td style="padding:5px 8px;">{html.escape(run_tag)} ({html.escape(trigger_type)})</td></tr>
        <tr><td style="padding:5px 8px;color:#64748b;">Server &amp; Queue</td><td style="padding:5px 8px;"><code>{html.escape(server)}</code> &bull; {html.escape(queue_name)}</td></tr>
        <tr><td style="padding:5px 8px;color:#64748b;">Started / Finished</td><td style="padding:5px 8px;">{html.escape(started_str)} &rarr; {html.escape(finished_str)} ({html.escape(dur_str)})</td></tr>
        <tr><td style="padding:5px 8px;color:#64748b;">Exit Code</td><td style="padding:5px 8px;font-weight:700;color:#b91c1c;">{html.escape(exit_str)}</td></tr>
        <tr><td style="padding:5px 8px;color:#64748b;">Diagnostic</td><td style="padding:5px 8px;color:#991b1b;font-weight:600;">{html.escape(diag_line)}</td></tr>
      </table>
      <div style="font-weight:600;margin:10px 0 4px 0;color:#991b1b;">Standard Error (stderr):</div>
      <pre style="background:#0f172a;color:#fda4af;padding:12px;border-radius:8px;overflow-x:auto;font-size:12px;white-space:pre-wrap;">{html.escape(stderr_tail)}</pre>
      <div style="font-weight:600;margin:12px 0 4px 0;color:#334155;">Standard Output Tail (stdout):</div>
      <pre style="background:#0f172a;color:#86efac;padding:12px;border-radius:8px;overflow-x:auto;font-size:12px;white-space:pre-wrap;">{html.escape(stdout_tail)}</pre>
      {dash_html}
    </div>
  </div>
</body>
</html>"""

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_addr
    msg["To"] = ", ".join(recipients)
    msg.set_content(plain_body)
    msg.add_alternative(html_body, subtype="html")
    return msg


def _send_smtp_sync(msg: EmailMessage, smtp_cfg: Dict[str, Any]) -> None:
    host = smtp_cfg["host"]
    port = int(smtp_cfg["port"])
    timeout = int(smtp_cfg["timeout"])
    username = smtp_cfg.get("username") or ""
    password = smtp_cfg.get("password") or ""
    use_ssl = bool(smtp_cfg.get("use_ssl"))
    use_tls = bool(smtp_cfg.get("use_tls"))
    verify_cert = bool(smtp_cfg.get("verify_cert"))

    tls_ctx = ssl.create_default_context()
    if not verify_cert:
        tls_ctx.check_hostname = False
        tls_ctx.verify_mode = ssl.CERT_NONE

    if use_ssl:
        with smtplib.SMTP_SSL(host=host, port=port, timeout=timeout, context=tls_ctx) as server:
            if username:
                server.login(username, password)
            server.send_message(msg)
    else:
        with smtplib.SMTP(host=host, port=port, timeout=timeout) as server:
            server.ehlo()
            if use_tls:
                server.starttls(context=tls_ctx)
                server.ehlo()
            if username:
                server.login(username, password)
            server.send_message(msg)


def _record_notification_audit(action: str, target_name: str, details: str) -> None:
    try:
        with get_db_context() as db:
            db.add(
                AuditLog(
                    actor="system-notifier",
                    actor_role="system",
                    action=action,
                    target_type="notification",
                    target_name=target_name,
                    details=details,
                )
            )
    except Exception as exc:
        logger.debug(f"Could not write notification audit entry: {exc}")


async def notify_job_error_async(job_id: int, run_record_id: int) -> Dict[str, Any]:
    """
    Loads the failed/timed-out JobRun + Job + Customer, resolves recipient(s) using
    Job -> Client fallback precedence, and dispatches an SMTP alert email asynchronously.
    """
    with get_db_context() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        run_rec = db.query(JobRun).filter(JobRun.id == run_record_id).first()
        if not job or not run_rec:
            return {"sent": False, "skipped": True, "reason": "job_or_run_missing", "recipients": [], "source": None}

        cust = db.query(Customer).filter(Customer.id == job.customer_id).first() if job.customer_id else None
        cust_name = cust.name if cust else "Generic / Internal Support"
        cust_code = cust.code if cust else "GENERIC"
        cust_email = cust.alert_email if cust else None

        recipients, source = resolve_alert_recipients(job.alert_email, cust_email)
        if not recipients:
            return {"sent": False, "skipped": True, "reason": "no_recipient_configured", "recipients": [], "source": None}

        smtp_cfg = _load_smtp_runtime_config(db)
        msg = _build_error_email_message(
            from_addr=smtp_cfg["from_addr"],
            recipients=recipients,
            source=source or "job",
            job_name=job.name,
            script_type=job.script_type,
            customer_name=cust_name,
            customer_code=cust_code,
            run_id=run_rec.id,
            trigger_type=run_rec.trigger_type,
            status=run_rec.status,
            exit_code=run_rec.exit_code,
            server=run_rec.executed_on_server or job.target_server or (cust.default_target_server if cust else None) or "localhost",
            queue_name=run_rec.queue_name or "Default-MultiThread",
            started_at=run_rec.started_at,
            finished_at=run_rec.finished_at,
            duration_seconds=run_rec.duration_seconds,
            error_message=run_rec.error_message,
            stderr=run_rec.stderr,
            stdout=run_rec.stdout,
            is_test=False,
        )
        job_name = job.name

    if not smtp_cfg["enabled"] or not smtp_cfg["host"]:
        detail = f"Resolved {source}-level alert recipient(s) {', '.join(recipients)} for run #{run_record_id}, but SMTP_HOST is not configured."
        logger.warning(detail)
        _record_notification_audit("JOB_ERROR_EMAIL_SKIPPED", job_name, detail)
        return {
            "sent": False,
            "skipped": True,
            "reason": "smtp_not_configured",
            "recipients": recipients,
            "source": source,
            "detail": detail,
        }

    try:
        await asyncio.to_thread(_send_smtp_sync, msg, smtp_cfg)
        detail = f"Sent error alert email for run #{run_record_id} to {', '.join(recipients)} (source={source})"
        logger.info(detail)
        _record_notification_audit("JOB_ERROR_EMAIL_SENT", job_name, detail)
        return {"sent": True, "skipped": False, "recipients": recipients, "source": source, "detail": detail}
    except Exception as exc:
        detail = f"Failed sending error alert email for run #{run_record_id} to {', '.join(recipients)} (source={source}): {exc}"
        logger.error(detail)
        _record_notification_audit("JOB_ERROR_EMAIL_FAILED", job_name, detail)
        return {"sent": False, "skipped": False, "error": str(exc), "recipients": recipients, "source": source, "detail": detail}


async def send_test_alert_email_for_job(job_id: int) -> Dict[str, Any]:
    """Sends (or dry-run resolves if SMTP_HOST is unset) a test alert email for a specific Job using Job -> Client fallback."""
    with get_db_context() as db:
        job = db.query(Job).filter(Job.id == job_id).first()
        if not job:
            return {"sent": False, "error": "Job not found", "recipients": [], "source": None}
        cust = db.query(Customer).filter(Customer.id == job.customer_id).first() if job.customer_id else None
        cust_name = cust.name if cust else "Generic / Internal Support"
        cust_code = cust.code if cust else "GENERIC"
        cust_email = cust.alert_email if cust else None

        recipients, source = resolve_alert_recipients(job.alert_email, cust_email)
        if not recipients:
            return {
                "sent": False,
                "skipped": True,
                "reason": "no_recipient_configured",
                "recipients": [],
                "source": None,
                "detail": "Neither this Job nor its Client Folder currently has an Error Alert Email configured.",
            }

        smtp_cfg = _load_smtp_runtime_config(db)
        msg = _build_error_email_message(
            from_addr=smtp_cfg["from_addr"],
            recipients=recipients,
            source=source or "job",
            job_name=job.name,
            script_type=job.script_type,
            customer_name=cust_name,
            customer_code=cust_code,
            run_id=None,
            trigger_type="test_alert",
            status="test_alert",
            exit_code=1,
            server=job.target_server or (cust.default_target_server if cust else None) or "localhost",
            queue_name="Default-MultiThread",
            started_at=datetime.now().astimezone(),
            finished_at=datetime.now().astimezone(),
            duration_seconds=0.12,
            error_message="Operator-initiated test error notification verifying Job -> Client email routing.",
            stderr="Sample test error output: verifying alert delivery.",
            stdout="Test alert initiated from NexusOrchestrator.",
            is_test=True,
        )
        job_name = job.name

    if not smtp_cfg["enabled"] or not smtp_cfg["host"]:
        return {
            "sent": False,
            "skipped": True,
            "reason": "smtp_not_configured",
            "recipients": recipients,
            "source": source,
            "detail": f"Routing verified -> {', '.join(recipients)} (source: {source}). Set SMTP_HOST in .env (or create Vault credential 'SMTP_RELAY') to deliver live emails.",
        }

    await asyncio.to_thread(_send_smtp_sync, msg, smtp_cfg)
    detail = f"Sent test alert email to {', '.join(recipients)} (source={source})"
    _record_notification_audit("JOB_TEST_EMAIL_SENT", job_name, detail)
    return {"sent": True, "skipped": False, "recipients": recipients, "source": source, "detail": detail}
