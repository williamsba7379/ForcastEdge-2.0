"""Independent Wednesday primary, receipt checks and durable webhook outbox."""
import datetime as dt
import fcntl
import json
import os
import signal
from pathlib import Path
import sys
from urllib.request import Request, build_opener
from urllib.parse import urlsplit

from nfl_backup_publication import NoRedirect, delivery_links, digest, request, utcnow
from nfl_recovery_store import save, canonical, unpack
from nfl_wednesday_delivery import ET, slot_times, stamp
from nfl_review_current_schedule import upcoming_schedule
from forecastedge_notify import WebhookError, _classify, redact


def send(url, event):
    dest = urlsplit(url)
    if dest.scheme != "https" and not (dest.scheme == "http" and dest.hostname == "127.0.0.1"):
        raise ValueError("HTTPS required")
    req = Request(url, data=canonical(event), headers={"Content-Type": "application/json",
                  "Idempotency-Key": event["id"]})
    try:
        with build_opener(NoRedirect()).open(req, timeout=5) as response:
            if not 200 <= response.status < 300:
                raise WebhookError(f"HTTP {response.status}", outcome="REJECTED")
    except WebhookError:
        raise
    except Exception as exc:
        outcome = _classify(exc)
        if getattr(exc, "code", None):
            outcome = "REJECTED"
        raise WebhookError(redact(str(exc)), outcome=outcome) from exc


def _channel_claim(event_data):
    base = os.environ.get("FORECASTEDGE_PUBLICATION_URL")
    token = os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN")
    if not base or not token or not event_data.get("day"):
        return None
    kind = event_data.get("kind") if event_data.get("kind") in ("normal", "emergency") else "normal"
    payload = {"action": "claim", "kind": kind, "eventId": event_data["id"], "channel": "webhook"}
    return request("/delivery-channel/" + event_data["day"], json.dumps(payload).encode())


def _channel_finish(event_data, status, detail=None):
    base = os.environ.get("FORECASTEDGE_PUBLICATION_URL")
    token = os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN")
    if not base or not token or not event_data.get("day"):
        return None
    kind = event_data.get("kind") if event_data.get("kind") in ("normal", "emergency") else "normal"
    payload = {"action": "complete", "kind": kind, "eventId": event_data["id"],
               "status": status, "detail": redact(detail) if detail else None}
    return request("/delivery-channel/" + event_data["day"], json.dumps(payload).encode())


def flush(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        failed = []
        for path in sorted(root.glob("*.json")):
            done = path.with_suffix(".sent")
            if done.exists():
                continue
            event_data = json.loads(path.read_bytes())
            is_delivery = event_data.get("status") == "VERIFIED" and event_data.get("day")
            claim = None
            if is_delivery:
                event_data.pop("deliveryLinks", None)
                base = os.environ.get("FORECASTEDGE_DELIVERY_BASE_URL") or os.environ.get("FORECASTEDGE_PUBLICATION_URL")
                secret = os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN")
                try:
                    claim = _channel_claim(event_data)
                except Exception:
                    claim = None
                status = (claim or {}).get("status")
                if status == "ALREADY_ACCEPTED":
                    save(done, {"id": path.stem, "duplicateBlocked": status})
                    continue
                if status != "CLAIMED":
                    failed.append((path.stem, "CLAIM_PENDING"))
                    continue
                if base and secret:
                    event_data["deliveryLinks"] = delivery_links(event_data["day"], event_data.get("kind","normal"), base, secret, utcnow())
            try:
                send(os.environ["FORECASTEDGE_ALERT_URL"], event_data)
                save(done, {"id": path.stem})
                if is_delivery and claim and claim.get("status") == "CLAIMED":
                    try:
                        _channel_finish(event_data, "ACCEPTED")
                    except Exception:
                        pass
            except Exception as exc:
                outcome = getattr(exc, "outcome", "UNKNOWN")
                if is_delivery and claim and claim.get("status") == "CLAIMED":
                    status = "FAILED" if outcome in ("REJECTED", "UNREACHABLE") else "UNKNOWN"
                    try:
                        _channel_finish(event_data, status, str(exc))
                    except Exception:
                        pass
                    if status == "UNKNOWN":
                        failed.append((path.stem, "UNKNOWN"))
                        continue
                failed.append((path.stem, type(exc).__name__))
        if failed:
            raise RuntimeError(f"Webhook events pending {failed}")


def event(root, day, code, **detail):
    key = f"nfl-{day}-{code}"
    message = dict(id=key, day=day, status=code, **detail)
    save(root / (key + ".json"), {k:v for k,v in message.items() if k != "deliveryLinks"})
    logged = {key: value for key, value in message.items() if key != "deliveryLinks"}
    if "deliveryLinks" in message:
        logged["hasSignedLinks"] = bool(message["deliveryLinks"])
    print(json.dumps(logged), flush=True)


class WatchdogTimeout(RuntimeError):
    pass


def check_slate(opening):
    # Bound the complete board scan so an upstream outage cannot occupy the
    # watchdog through its next timer slot. This runs in the service main thread.
    def expired(*_):
        raise WatchdogTimeout("Schedule check timed out")
    prior = signal.signal(signal.SIGALRM, expired)
    try:
        signal.alarm(25)
        return upcoming_schedule(opening)
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, prior)


def watch(now, root):
    local = now.astimezone(ET)
    day = local.date().isoformat()
    if local.weekday() != 2 or not dt.time(10) <= local.time() <= dt.time(11, 59, 59):
        return
    times = slot_times(local)
    try:
        delivery = request("/delivery-receipt/" + day)
        if delivery.get("status") == "VERIFIED":
            kind = delivery.get("kind", "normal")
            blob = request("/archive/" + day if kind == "normal" else "/emergency/archive/" + day)
            if digest(blob) != delivery["sha256"]:
                raise ValueError("Archive digest mismatch")
            links = None
            base = os.environ.get("FORECASTEDGE_DELIVERY_BASE_URL") or os.environ.get("FORECASTEDGE_PUBLICATION_URL")
            secret = os.environ.get("FORECASTEDGE_DELIVERY_SECRET") or os.environ.get("FORECASTEDGE_PUBLICATION_TOKEN")
            if base and secret:
                links = delivery_links(day, kind, base, secret, now)
            confirmed = bool(delivery.get("userConfirmed"))
            event(root, day, "VERIFIED", source=delivery["source"], sha256=delivery["sha256"],
                  published_at=delivery["published_at"], download=delivery["download"],
                  report="/report/" + day, kind=kind, deliveryLinks=links,
                  userConfirmed=confirmed,
                  userReceiptStatus=("CONFIRMED" if confirmed else
                                     delivery.get("userReceiptStatus", "AWAITING_USER_CONFIRMATION")),
                  deliveryStage=delivery.get("deliveryStage", "PUBLISHED"),
                  channelStatus=delivery.get("channelStatus", "NOT_SENT"),
                  channelAcceptedAt=delivery.get("channelAcceptedAt"),
                  stages=delivery.get("stages"),
                  degradations=unpack(blob)["manifest.json"].get("degradations", []))
            return
    except Exception:
        pass
    try:
        result = request("/receipt/" + day)
    except Exception:
        if local >= times[30]:
            event(root, day, "DEADLINE_UNVERIFIED")
        event(root, day, "PUBLICATION_SERVICE_UNAVAILABLE")
        raise
    if result["day"] != day:
        raise ValueError("Stale receipt")
    if result["status"] == "VERIFIED":
        blob = request("/archive/" + day)
        if digest(blob) != result["sha256"]:
            raise ValueError("Archive digest mismatch")
        event(root, day, "VERIFIED", source=result["source"], sha256=result["sha256"],
              published_at=result["published_at"], download=result["download"],
              report="/report/"+day, kind="normal", userConfirmed=False,
              userReceiptStatus="AWAITING_USER_CONFIRMATION", deliveryStage="PUBLISHED",
              channelStatus="NOT_SENT", channelAcceptedAt=None,
              stages={"archivePublished": {"done": True, "at": result["published_at"]},
                      "channelAccepted": {"done": False, "at": None},
                      "reportOpened": {"done": False, "at": None},
                      "userConfirmed": {"done": False, "at": None}},
              degradations=unpack(blob)["manifest.json"].get("degradations",[]))
        return
    if result["status"] not in ("SEALED", "NO_ARCHIVE"):
        raise ValueError("Invalid receipt")
    deadline = min(times[30], stamp(result["kickoff"])) if "kickoff" in result else times[30]
    if result["status"] == "NO_ARCHIVE" and local >= times[0] - dt.timedelta(minutes=15):
        # A complete slate already observed remains expected even if ESPN goes down.
        expected = root / (day + ".expected")
        if expected.exists():
            deadline = min(deadline, stamp(json.loads(expected.read_bytes())["kickoff"]))
        elif (root / (day + ".empty")).exists():
            return
        else:
            try:
                schedule = check_slate(times[10])
            except Exception:
                if local >= times[30]:
                    event(root, day, "DEADLINE_UNVERIFIED")
                event(root, day, "SCHEDULE_UNAVAILABLE")
                raise
            if schedule is None:
                save(root / (day + ".empty"), {"day":day})
                return
            kickoff = min(stamp(g["date"]) for g in schedule["weeks"][0]["games"])
            deadline = min(deadline, kickoff)
            save(expected, {"kickoff":kickoff.isoformat()})
        event(root, day, "PREPARATION_MISSING")
    if local >= deadline:
        event(root, day, "DEADLINE_MISSED")
        raise RuntimeError("Delivery deadline missed")
    if local >= min(times[15], deadline - dt.timedelta(minutes=1)):
        event(root, day, "RECEIPT_MISSING")


def main():
    root = Path(os.environ["FORECASTEDGE_OUTBOX"])
    now = utcnow()
    try:
        if sys.argv[1] == "check":
            watch(now, root)
        elif sys.argv[1] != "retry":
            raise ValueError("Unknown operation")
    except Exception as exc:
        event(root, now.astimezone(ET).date().isoformat(), "CHECK_FAILED_" + type(exc).__name__)
        raise
    finally:
        flush(root)


if __name__ == "__main__":
    main()
