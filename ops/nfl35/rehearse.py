"""Week 15 private preview only. No access to Render, primary DB or production."""
import datetime as dt
import hashlib
import io
import json
import math
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

UTC = dt.timezone.utc


def stamp():
    return dt.datetime.now(UTC).isoformat()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def check(raw, pin):
    if digest(raw) != pin:
        raise ValueError("archive hash")
    c = json.loads(raw)
    if (c["season"], c["week"], c["status"], c["sourceStatus"], c["finals"]) != (
            2026, 15, "preview", "STAGING_ONLY", 208):
        raise ValueError("wrong card")
    if (c["wagerPolicy"] != "NO_BET_NO_CALIBRATED_EDGE" or c["qualifiedWagers"] != []
            or c["sourceFrozenAt"] is not None):
        raise ValueError("policy")
    games = c["games"]
    if len(games) != 16 or len({g["id"] for g in games}) != 16 or len(
            {g[k] for g in games for k in ("home","away")}) != 32:
        raise ValueError("coverage")
    for g in games:
        if set(g["models"]) != {"A","B","C","C-QB"}:
            raise ValueError("models")
        for p in g["models"].values():
            h, a = p["projectedHome"], p["projectedAway"]
            if (any(type(x) not in (int,float) or not math.isfinite(x) for x in (h,a))
                    or h == a or p["winner"] != g["home" if h>a else "away"]
                    or p["wagerStatus"] != "NO BET"):
                raise ValueError("projection")
    return min(dt.datetime.fromisoformat(g["date"]) for g in games)


def once(path, data):
    # Link only a completed file. Existing slots cannot be replaced by a retry.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    try:
        try:
            os.link(tmp, path)
        except FileExistsError:
            if path.read_bytes() != data:
                raise ValueError("slot conflict")
            return False
        directory = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
        return True
    finally:
        tmp.unlink()


def recover(raw, pin, root, opening, now):
    kickoff = check(raw, pin)
    if not opening <= now < min(opening+dt.timedelta(minutes=30), kickoff):
        raise ValueError("window")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("STAGING-ONLY-W15.json"), raw)
        z.writestr(zipfile.ZipInfo("SHA256SUMS"), pin+"  STAGING-ONLY-W15.json\n")
    return once(root/"NFL35-Week15-Rehearsal.zip", buf.getvalue())


def probe(address):
    try:
        with socket.create_connection(address, timeout=1):
            return True
    except ConnectionRefusedError:
        return False


def run(downloader, pin, root):
    request = sys.stdin.buffer.read()
    root.mkdir(mode=0o700)
    events = []
    def record(event):
        events.append([stamp(),event])
        print(json.dumps(events[-1]), flush=True)
    from http.client import HTTPConnection
    from threading import Thread
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"nfl34"))
    from http_stage import server
    with server("127.0.0.1", 0, os.urandom(32)) as primary:
        address = primary.server_address
        worker = Thread(target=primary.handle_request, daemon=True)
        worker.start()
        client = HTTPConnection(*address, timeout=3)
        client.request("GET","/health")
        response = client.getresponse()
        if response.status != 200 or json.loads(response.read()).get("service") != "nfl-stage-34":
            raise RuntimeError("baseline")
        client.close()
        worker.join(timeout=3)
        if worker.is_alive():
            raise RuntimeError("unresponsive")
        record("ISOLATED_34_HEALTH_OK")
    opening = dt.datetime.now(UTC)
    for _ in range(3):
        time.sleep(1)
        if probe(address):
            raise RuntimeError("primary present")
        record("CONNECTION_REFUSED")
    once(root/"outage.json",json.dumps(events).encode())
    record("PRIMARY_UNAVAILABLE")
    with tempfile.TemporaryDirectory(dir=root) as clean:
        subprocess.run([sys.executable,downloader],cwd=clean,input=request,
                       check=True,timeout=90,stdout=subprocess.DEVNULL)
        raw = (Path(clean)/"archive"/("NFL34-preview-"+pin+".json")).read_bytes()
    record("OFFSITE_READ")
    for _ in range(2):
        if probe(address):
            raise RuntimeError("primary returned")
        sent = recover(raw,pin,root,opening,dt.datetime.now(UTC))
        record("PRIVATE_PACKAGE_READY" if sent else "DUPLICATE_SUPPRESSED")
    record("REHEARSAL_ONLY")
    once(root/"events.json",json.dumps(events).encode())


if __name__ == "__main__":
    run(sys.argv[1],sys.argv[2],Path(sys.argv[3]))
