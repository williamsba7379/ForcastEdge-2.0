#!/usr/bin/env python3
"""Durable alert outbox. Standard library only.

Each alert is a separate JSON file. A send creates an .acked.json sidecar only
after a 2xx HTTP response. Event files are never deleted, so an operator can
inspect pending alerts. Retries reuse the same Idempotency-Key.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import time
import urllib.request
import uuid
from urllib.parse import urlsplit


class AlertError(RuntimeError):
    pass


def validate_webhook(url):
    parts = urlsplit(url or "")
    if parts.scheme == "https" and parts.hostname:
        return
    if parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        return
    raise ValueError("Webhook URL must use https (http is allowed only for loopback tests)")


def _utcnow(now=None):
    if now is None:
        return dt.datetime.now(dt.timezone.utc).isoformat()
    if isinstance(now, str):
        return now
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return now.astimezone(dt.timezone.utc).isoformat()


def enqueue(root, event_type, message, details=None, now=None, event_id=None):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    event_id = event_id or uuid.uuid4().hex
    if not isinstance(event_type, str) or not event_type.strip():
        raise ValueError("event_type required")
    if not isinstance(message, str) or not message.strip():
        raise ValueError("message required")
    stamp = _utcnow(now)
    safe_stamp = stamp.replace(":", "").replace("+", "_").replace(".", "-")
    name = f"{safe_stamp}-{event_id[:24]}.json"
    path = root / name
    event = {"id": event_id, "type": event_type, "message": message,
             "details": details or {}, "createdAt": stamp}
    raw = (json.dumps(event, sort_keys=True, separators=(",", ":")) + "\n").encode()
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise AlertError("Alert event already exists: " + name) from exc
    try:
        os.write(fd, raw)
        os.fsync(fd)
    finally:
        os.close(fd)
    return {"id": event_id, "path": str(path), "event": event}


def pending(root):
    root = Path(root)
    if not root.exists():
        return []
    result = []
    for path in sorted(root.glob("*.json")):
        if path.name.endswith(".acked.json"):
            continue
        if (root / (path.name + ".acked.json")).exists():
            continue
        result.append(path)
    return result


def _ack_path(path):
    return path.with_name(path.name + ".acked.json")


def flush(root, url, attempts=3, timeout=10, opener=urllib.request.urlopen, sleep=time.sleep):
    """Send every pending alert. Ack only after 2xx. Keep failed events pending."""
    validate_webhook(url)
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    sent = []
    failed = []
    for path in pending(root):
        try:
            event = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            failed.append({"path": str(path), "error": "unreadable event: " + str(exc)})
            continue
        payload = {"event": "forecastedge.alert", "id": event.get("id"),
                   "type": event.get("type"), "message": event.get("message"),
                   "details": event.get("details", {}), "createdAt": event.get("createdAt")}
        data = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json", "User-Agent": "ForecastEdge-alert-outbox",
                   "Idempotency-Key": str(event.get("id"))}
        last = None
        delivered = False
        for attempt in range(max(1, int(attempts))):
            request = urllib.request.Request(url, data=data, headers=headers, method="POST")
            try:
                with opener(request, timeout=timeout) as response:
                    status = getattr(response, "status", 200)
                    response.read()
                    if 200 <= status < 300:
                        ack = {"id": event.get("id"), "ackedAt": _utcnow(), "httpStatus": status,
                               "attempts": attempt + 1}
                        raw = (json.dumps(ack, sort_keys=True, separators=(",", ":")) + "\n").encode()
                        fd = os.open(_ack_path(path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                        try:
                            os.write(fd, raw)
                            os.fsync(fd)
                        finally:
                            os.close(fd)
                        delivered = True
                        sent.append({"id": event.get("id"), "path": str(path), "httpStatus": status})
                        break
                    last = "HTTP " + str(status)
            except Exception as exc:
                last = type(exc).__name__ + ": " + str(exc)
            if attempt < max(1, int(attempts)) - 1:
                sleep(2 ** attempt)
        if not delivered:
            failed.append({"id": event.get("id"), "path": str(path), "error": last})
    return {"sent": sent, "failed": failed, "pending": len(pending(root))}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p_enqueue = sub.add_parser("enqueue")
    p_enqueue.add_argument("--root", type=Path, required=True)
    p_enqueue.add_argument("--type", required=True)
    p_enqueue.add_argument("--message", required=True)
    p_enqueue.add_argument("--details-json", default="{}")
    p_flush = sub.add_parser("flush")
    p_flush.add_argument("--root", type=Path, required=True)
    p_flush.add_argument("--url", required=True)
    p_flush.add_argument("--attempts", type=int, default=3)
    args = parser.parse_args(argv)
    if args.command == "enqueue":
        details = json.loads(args.details_json)
        print(json.dumps(enqueue(args.root, args.type, args.message, details), sort_keys=True))
        return 0
    result = flush(args.root, args.url, attempts=args.attempts)
    print(json.dumps(result, sort_keys=True))
    return 0 if not result["failed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
