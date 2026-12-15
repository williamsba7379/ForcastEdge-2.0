#!/usr/bin/env python3
"""Send a bounded failure alert to an operator HTTPS webhook. No credentials in code."""
import datetime as dt
import hashlib
import json
import os
import re
import socket
import ssl
import sys
import time
import urllib.request
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")
SECRET_ENV_NAMES = (
    "FORECASTEDGE_PUBLICATION_TOKEN",
    "FORECASTEDGE_PUBLICATION_READ_TOKEN",
    "FORECASTEDGE_DELIVERY_SECRET",
    "FORECASTEDGE_ALERT_WEBHOOK",
    "FORECASTEDGE_DELIVERY_WEBHOOK",
    "FORECASTEDGE_ALERT_URL",
)


def redact(value, env=None):
    """Remove URLs, secret values and signed query values from log text."""
    text = str(value)
    env = os.environ if env is None else env
    for name in SECRET_ENV_NAMES:
        secret = env.get(name)
        if secret and len(secret) >= 4:
            text = text.replace(secret, "[redacted]")
    text = re.sub(r"(?i)(sig|token|key|secret|exp)=([^&\s'\"]+)", r"\1=[redacted]", text)
    text = re.sub(r"https?://[^\s'\"<>]+", "[redacted-url]", text)
    return text


class WebhookError(RuntimeError):
    """Webhook delivery failure with whether a retry is definitely safe."""

    def __init__(self, message, outcome="UNKNOWN"):
        super().__init__(message)
        self.outcome = outcome


def _classify(exc):
    if isinstance(exc, HTTPError):
        return "REJECTED"
    if isinstance(exc, (TimeoutError, socket.timeout)):
        return "UNKNOWN"
    if isinstance(exc, URLError):
        reason = exc.reason
        if isinstance(reason, (ConnectionRefusedError, socket.gaierror, ssl.SSLError)):
            return "UNREACHABLE"
        text = str(reason).lower()
        if "timed out" in text or "timeout" in text:
            return "UNKNOWN"
        return "UNREACHABLE"
    if isinstance(exc, (ConnectionRefusedError, socket.gaierror, ssl.SSLError)):
        return "UNREACHABLE"
    if isinstance(exc, (ConnectionResetError, BrokenPipeError)):
        return "UNKNOWN"
    if isinstance(exc, WebhookError):
        return exc.outcome
    return "UNKNOWN"


def validate_webhook(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("FORECASTEDGE_ALERT_WEBHOOK must be an https URL")


def event_identity(env=None):
    """Return a stable key for one failure class on one Eastern service day.

    Repeated scheduled failure runs on the same day share one event id, so the
    receiver can deduplicate them. A manual dispatch or explicit run stays
    unique by its run URL.
    """
    env = os.environ if env is None else env
    now = dt.datetime.now(dt.timezone.utc)
    if env.get("EVENT") == "workflow_dispatch" and env.get("RUN_URL"):
        return env["RUN_URL"]
    day = now.astimezone(ET).date().isoformat()
    key = "|".join([env.get("WORKFLOW", "unknown-workflow"),
                    env.get("ALERT_STATUS", "failed"),
                    env.get("SCHEDULE", ""), day])
    return "fe-" + hashlib.sha256(key.encode()).hexdigest()[:24]


def build_payload(env=None):
    env = os.environ if env is None else env
    workflow = env.get("WORKFLOW", "unknown-workflow")
    status = env.get("ALERT_STATUS", "failed")
    run_url = env.get("RUN_URL", "")
    message = f"ForecastEdge alert: {workflow} {status}"
    if run_url:
        message += " " + run_url
    return {
        "event": "forecastedge.failure",
        "eventId": event_identity(env),
        "workflow": workflow,
        "status": status,
        "runUrl": run_url,
        "eventName": env.get("EVENT", ""),
        "schedule": env.get("SCHEDULE", ""),
        "generatedAt": dt.datetime.now(dt.timezone.utc).isoformat(),
        "text": message,
    }


def send(url, payload, attempts=3, timeout=10, opener=urllib.request.urlopen, sleep=time.sleep,
         retry_unknown=True):
    validate_webhook(url)
    data = json.dumps(payload, sort_keys=True).encode()
    last = None
    tries = 0
    for attempt in range(attempts):
        tries += 1
        request = urllib.request.Request(
            url,
            data=data,
            headers={
                "Content-Type": "application/json",
                "User-Agent": "ForecastEdge-notify",
                "Idempotency-Key": payload.get("eventId") or payload.get("runUrl") or payload.get("generatedAt", ""),
            },
        )
        try:
            with opener(request, timeout=timeout) as response:
                status = getattr(response, "status", 200)
                if 200 <= status < 300:
                    return
                last = WebhookError(f"HTTP {status}", outcome="REJECTED")
        except Exception as exc:  # bounded retry for transport failures
            last = WebhookError(redact(str(exc)), outcome=_classify(exc))
        if isinstance(last, WebhookError) and last.outcome == "UNKNOWN" and not retry_unknown:
            break
        if attempt < attempts - 1:
            sleep(2 ** attempt)
    outcome = getattr(last, "outcome", "UNKNOWN")
    raise WebhookError(f"Alert webhook failed after {tries} attempts: {redact(last)}", outcome=outcome)


def main():
    url = os.environ.get("FORECASTEDGE_ALERT_WEBHOOK", "").strip()
    payload = build_payload()
    if not url:
        print("::error::ALERT_NOT_CONFIGURED: set repository secret FORECASTEDGE_ALERT_WEBHOOK to enable automatic failure notifications")
        print(json.dumps(payload, sort_keys=True))
        return 1
    send(url, payload)
    print("ALERT_SENT", payload["status"], payload["eventId"])
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"::error::Alert delivery failed: {redact(exc)}")
        sys.exit(1)
