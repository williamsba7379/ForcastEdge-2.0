"""Independent Wednesday primary, receipt checks and durable webhook outbox."""
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import sys
from urllib.request import Request, build_opener
from urllib.parse import urlsplit

from nfl_backup_publication import NoRedirect, digest, request, utcnow
from nfl_recovery_store import save, canonical, unpack
from nfl_wednesday_delivery import ET, slot_times, stamp, confirm_empty_slate


def send(url, event):
    dest = urlsplit(url)
    if dest.scheme != "https" and not (dest.scheme == "http" and dest.hostname == "127.0.0.1"):
        raise ValueError("HTTPS required")
    req = Request(url, data=canonical(event), headers={"Content-Type": "application/json",
                  "Idempotency-Key": event["id"]})
    with build_opener(NoRedirect()).open(req, timeout=5) as response:
        if not 200 <= response.status < 300:
            raise ValueError("Alert rejected")


def flush(root):
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (root / ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        failed = []
        for path in sorted(root.glob("*.json")):
            done = path.with_suffix(".sent")
            if done.exists():
                continue
            try:
                send(os.environ["FORECASTEDGE_ALERT_URL"], json.loads(path.read_bytes()))
                save(done, {"id": path.stem})
            except Exception as exc:
                failed.append((path.stem, type(exc).__name__))
        if failed:
            raise RuntimeError(f"Webhook events pending {failed}")


def event(root, day, code, **detail):
    key = f"nfl-{day}-{code}"
    message = dict(id=key, day=day, status=code, **detail)
    save(root / (key + ".json"), message)
    print(json.dumps(message), flush=True)


def watch(now, root):
    local = now.astimezone(ET)
    day = local.date().isoformat()
    if local.weekday() != 2 or not dt.time(10) <= local.time() <= dt.time(11, 59, 59):
        return
    times = slot_times(local)
    result = request("/receipt/" + day)
    if result["day"] != day:
        raise ValueError("Stale receipt")
    if result["status"] == "VERIFIED":
        blob = request("/archive/" + day)
        if digest(blob) != result["sha256"]:
            raise ValueError("Archive digest mismatch")
        event(root, day, "VERIFIED", source=result["source"], sha256=result["sha256"],
              published_at=result["published_at"], download=result["download"],
              report="/report/"+day, degradations=unpack(blob)["manifest.json"].get("degradations",[]))
        return
    if result["status"] not in ("SEALED", "NO_ARCHIVE"):
        raise ValueError("Invalid receipt")
    deadline = min(times[30], stamp(result["kickoff"])) if "kickoff" in result else times[30]
    if result["status"] == "NO_ARCHIVE" and local >= times[0] - dt.timedelta(minutes=15):
        if (root / (day + ".empty")).exists() or confirm_empty_slate(times[10]):
            save(root / (day + ".empty"), {"day":day})
            return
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
