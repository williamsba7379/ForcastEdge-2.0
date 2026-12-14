"""Write-once recovery records and validation for the independent NFL service."""
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import tarfile
import tempfile

from nfl_wednesday_delivery import ET, stamp, slot_times, validate_archive
from nfl_review_current_schedule import verify_history


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def save(path, obj):
    """Create on the same volume, fsync, and link without replacing an existing record."""
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    raw = canonical(obj)
    with tempfile.NamedTemporaryFile(dir=path.parent) as temp:
        temp.write(raw)
        temp.flush()
        os.fchmod(temp.fileno(), 0o400)
        os.fsync(temp.fileno())
        try:
            os.link(temp.name, path)
        except FileExistsError:
            if path.read_bytes() != raw:
                raise ValueError(f"Conflicting immutable record {path.name}")
    fd = os.open(path.parent, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def unpack(blob):
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        names = archive.getnames()
        manifest = json.load(archive.extractfile("manifest.json"))
        if (len(names) != len(set(names)) or set(names) != set(manifest["members"]) | {"manifest.json"}
                or any(not m.isfile() for m in archive)):
            raise ValueError("Unexpected or duplicate members")
        return {n: json.load(archive.extractfile(n)) for n in names if n.endswith(".json")}


def check_live(blob, times):
    docs = unpack(blob)
    schedule = docs["inputs/schedule.json"]
    week, = schedule["weeks"]
    games = week["games"]
    teams = [g[side] for g in games for side in ("away", "home")]
    if len(teams) != len(set(teams)) or len(teams) + len(schedule["byes"]) != 32:
        raise ValueError("Incomplete slate")
    if len(set(teams + schedule["byes"])) != 32:
        raise ValueError("Invalid bye teams")
    meta = docs["manifest.json"]
    start = stamp(meta.get("preparationStartedAt") or meta["githubRunStartedAt"])
    end = stamp(meta["evaluatedAt"])
    if not start <= stamp(schedule["updatedAt"]) <= end:
        raise ValueError("Stale schedule")
    if not (meta.get("externalRevision") or meta.get("githubRunIdentityMatched") is True):
        raise ValueError("Missing preparation provenance")
    report = docs["report.json"]
    if report["deliveryTiming"] != "PRE_CUTOFF_PREPARATION" or stamp(report["sourceGeneratedAt"]) != end:
        raise ValueError("Ineligible review")
    if any(not 0 <= (stamp(g["date"]).astimezone(ET).date()-times[0].date()).days < 7 for g in games):
        raise ValueError("Wrong delivery week")
    history = docs["inputs/history.json"]
    verify_history(schedule, history)
    if {str(g["id"]) for g in history["games"] if g["season"] == schedule["season"]} != set(schedule["completedScores"]):
        raise ValueError("Unverified current-season history")
    if week["week"] > 1 and not schedule["completedScores"]:
        raise ValueError("Missing current-season history")
    for source in ("draft", "shadow"):
        data = docs[f"inputs/{source}.json"]
        if not start <= stamp(data["generatedAt"]) <= end or len(data["games"]) != len(games):
            raise ValueError("Stale or incomplete inputs")
    # Recompute four-model picks, projections and report from the sealed inputs.
    from nfl_current_week_review_handoff import prepare
    inputs = [docs[f"inputs/{n}.json"] for n in ("schedule", "draft", "shadow", "history")]
    expected = prepare(*inputs, end, docs["inputs/projections.json"], docs.get("inputs/market.json"))
    from nfl_four_model_review_report import render
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as archive:
        if archive.extractfile("report.html").read() != render(expected).encode():
            raise ValueError("Printable report differs from model inputs")
    if expected != report:
        raise ValueError("Report differs from model inputs")


def journal(root, day, kind, record):
    if root:
        save(root / f"{day}.{kind}.json", dict(record=record, sha256=hashlib.sha256(canonical(record)).hexdigest()))


def restore(db, root, day):
    if not root:
        return
    def load(kind):
        doc = json.loads((root / f"{day}.{kind}.json").read_bytes())
        record = doc["record"]
        if hashlib.sha256(canonical(record)).hexdigest() != doc["sha256"] or record["day"] != day:
            raise ValueError("Invalid recovery digest or day")
        return record
    seal = root / f"{day}.seal.json"
    receipt = root / f"{day}.receipt.json"
    if not seal.exists():
        if receipt.exists() or db.execute("SELECT 1 FROM archives WHERE day=?", (day,)).fetchone():
            raise ValueError("Missing recovery seal")
        return
    record = load("seal")
    blob = base64.b64decode(record["blob"], validate=True)
    checksum = hashlib.sha256(blob).hexdigest()
    sealed = stamp(record["sealed_at"])
    times = slot_times(sealed)
    values = (day, blob, checksum, record["sealed_at"], record["kickoff"])
    old = db.execute("SELECT * FROM archives WHERE day=?", (day,)).fetchone()
    if checksum != record["sha256"] or (old and old != values):
        raise ValueError("Conflicting archive")
    if not old:
        kickoff = validate_archive(blob, times, sealed)
        if (times[0].date().isoformat() != day or not sealed < times[0]
                or kickoff != stamp(record["kickoff"])):
            raise ValueError("Invalid restored seal")
        db.execute("INSERT INTO archives VALUES (?,?,?,?,?)", values)
    old = db.execute("SELECT * FROM receipts WHERE day=?", (day,)).fetchone()
    if receipt.exists():
        r = load("receipt")
        values = (day, r["source"], r["published_at"])
        if r["sha256"] != checksum or r["source"] not in ("primary","backup") or (old and old != values):
            raise ValueError("Conflicting receipt")
        if not old:
            db.execute("INSERT INTO receipts VALUES (?,?,?)", values)
    elif old:
        raise ValueError("Missing recovery receipt")
