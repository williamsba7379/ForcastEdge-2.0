"""Immutable prospective prediction archives with duplicate and deadline checks.

A lock is written once per season-week with exclusive creation. A local
hash-chained manifest detects accidental or unanchored modification, but is
not independent proof. An external anchor of the lock SHA256 is required for
independent custody.
"""
import hashlib
import json
import math
import re
from pathlib import Path

from ats34.protocol import MODES, SECONDARY_MODELS, parse_utc

VERSION = "ats34-lock-1.0"
ZERO_HASH = "0" * 64
SHA_RE = re.compile(r"^[0-9a-f]{64}$")
GAME_RE = re.compile(r"^(\d{4})_(\d{2})_([A-Z]{2,3})_([A-Z]{2,3})$")
FORBIDDEN_KEYS = {
    "home_score", "away_score", "final_margin", "cover", "result", "units",
    "grade", "graded_at_utc", "outcome", "winner", "clv",
}


class ArchiveError(ValueError):
    pass


class DuplicateLockError(ArchiveError):
    pass


class IntegrityError(ArchiveError):
    pass


class DeadlineError(ArchiveError):
    pass


def canonical_json_bytes(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    return sha256_bytes(Path(path).read_bytes())


def _hex64(value):
    return isinstance(value, str) and bool(SHA_RE.match(value))


def _num(value):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    v = float(value)
    if not math.isfinite(v):
        return None
    return v


def _price(value):
    v = _num(value)
    if v is None or not v.is_integer() or abs(v) < 100:
        raise ArchiveError("invalid American price")
    return v


def _check_forbidden(obj, path="payload"):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in FORBIDDEN_KEYS:
                raise ArchiveError("outcome field forbidden in lock: " + path + "." + str(k))
            _check_forbidden(v, path + "." + str(k))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _check_forbidden(v, path + "[" + str(i) + "]")


def validate_payload(payload, cutoff_utc=None, schedule_games=None):
    if not isinstance(payload, dict):
        raise ArchiveError("lock payload must be a dict")
    for key in ("version", "season", "week", "cutoff_utc", "locked_at_utc",
                "status", "games", "predictions", "models",
                "evidence_manifest_sha256", "feature_snapshot_sha256",
                "schedule_sha256"):
        if key not in payload:
            raise ArchiveError("lock payload missing " + key)
    if payload.get("version") != VERSION:
        raise ArchiveError("invalid lock version")
    _check_forbidden(payload)
    try:
        season, week = int(payload["season"]), int(payload["week"])
    except (TypeError, ValueError):
        raise ArchiveError("season and week must be integers")
    if season >= 2027:
        raise ArchiveError("ATS 3.4 must not archive 2027 or later")
    if not 1 <= week <= 18:
        raise ArchiveError("week outside regular season")
    if payload["status"] != "NO BET":
        raise ArchiveError("lock status must be NO BET")
    cutoff = parse_utc(payload["cutoff_utc"])
    locked = parse_utc(payload["locked_at_utc"])
    if cutoff_utc is not None and parse_utc(cutoff_utc) != cutoff:
        raise ArchiveError("lock cutoff does not match requested cutoff")
    if not locked < cutoff:
        raise DeadlineError("lock must be strictly before cutoff")
    for key in ("evidence_manifest_sha256", "feature_snapshot_sha256", "schedule_sha256"):
        if not _hex64(payload.get(key)):
            raise ArchiveError("invalid digest field " + key)
    if payload.get("primary_validation_untouched") is not True:
        raise ArchiveError("lock must state primary_validation_untouched=true")
    if payload.get("no_2027") is not True:
        raise ArchiveError("lock must state no_2027=true")
    models = payload.get("models")
    if not isinstance(models, list) or set(models) != set(SECONDARY_MODELS) or len(models) != len(SECONDARY_MODELS):
        raise ArchiveError("lock model set must equal fixed secondary research set")
    games = payload.get("games")
    if not isinstance(games, list) or not games:
        raise ArchiveError("lock games missing")
    game_ids = set()
    for g in games:
        if not isinstance(g, dict):
            raise ArchiveError("invalid game row")
        for key in ("game_id", "home", "away", "kickoff_utc",
                    "market_line", "home_price", "away_price"):
            if key not in g:
                raise ArchiveError("game row missing " + key)
        m = GAME_RE.match(str(g["game_id"]))
        if not m:
            raise ArchiveError("invalid game ID " + str(g["game_id"]))
        if (int(m.group(1)), int(m.group(2))) != (season, week):
            raise ArchiveError("game ID does not match lock season/week")
        if g["home"] == g["away"]:
            raise ArchiveError("home equals away")
        if g["game_id"] in game_ids:
            raise ArchiveError("duplicate game ID " + str(g["game_id"]))
        game_ids.add(g["game_id"])
        kick = parse_utc(g["kickoff_utc"])
        if not kick > cutoff:
            raise ArchiveError("kickoff must be after cutoff")
        line = _num(g["market_line"])
        if line is None or not (2 * line).is_integer():
            raise ArchiveError("invalid market line")
        _price(g["home_price"])
        _price(g["away_price"])
    if schedule_games is not None:
        if not isinstance(schedule_games, list):
            raise ArchiveError("schedule_games must be a list")
        sched = {}
        for g in schedule_games:
            for key in ("game_id", "home", "away", "kickoff_utc"):
                if key not in g:
                    raise ArchiveError("schedule row missing " + key)
            if g["game_id"] in sched:
                raise ArchiveError("duplicate schedule game ID")
            sched[g["game_id"]] = g
        if set(sched) != game_ids:
            raise ArchiveError("lock games do not match approved schedule")
        for g in games:
            s = sched[g["game_id"]]
            if (s["home"], s["away"]) != (g["home"], g["away"]):
                raise ArchiveError("schedule matchup mismatch")
            if parse_utc(s["kickoff_utc"]) != parse_utc(g["kickoff_utc"]):
                raise ArchiveError("schedule kickoff mismatch")
    preds = payload.get("predictions")
    if not isinstance(preds, list):
        raise ArchiveError("predictions missing")
    seen = set()
    expected_keys = {(m, mode, g) for m in SECONDARY_MODELS for mode in MODES for g in game_ids}
    for p in preds:
        if not isinstance(p, dict):
            raise ArchiveError("invalid prediction row")
        for key in ("model", "mode", "game_id", "p", "side"):
            if key not in p:
                raise ArchiveError("prediction row missing " + key)
        if p["model"] not in SECONDARY_MODELS:
            raise ArchiveError("unknown research model " + str(p["model"]))
        if p["mode"] not in MODES:
            raise ArchiveError("unknown mode " + str(p["mode"]))
        if p["game_id"] not in game_ids:
            raise ArchiveError("prediction game not in lock schedule")
        if p["side"] not in ("HOME", "AWAY", "PASS"):
            raise ArchiveError("invalid side " + str(p["side"]))
        key = (p["model"], p["mode"], p["game_id"])
        if key in seen:
            raise ArchiveError("duplicate prediction row")
        seen.add(key)
        if p["p"] is not None:
            pv = _num(p["p"])
            if pv is None or not 0.0 <= pv <= 1.0:
                raise ArchiveError("invalid probability")
        elif p["side"] != "PASS":
            raise ArchiveError("a pick requires a probability")
    if seen != expected_keys:
        raise ArchiveError("predictions must cover every model, mode and game exactly once")
    return True


def _manifest_path(root):
    return Path(root) / "archive_manifest.jsonl"


def _manifest_record_hash(record):
    body = {k: v for k, v in record.items() if k != "record_sha256"}
    return sha256_bytes(canonical_json_bytes(body))


def _read_manifest(root):
    path = _manifest_path(root)
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def _verify_manifest_records(root, records):
    prev = ZERO_HASH
    lock_paths = set()
    for i, rec in enumerate(records, 1):
        if rec.get("seq") != i:
            raise IntegrityError("archive manifest sequence mismatch")
        if rec.get("prev_record_sha256") != prev:
            raise IntegrityError("archive manifest previous hash mismatch")
        if rec.get("record_sha256") != _manifest_record_hash(rec):
            raise IntegrityError("archive manifest record hash mismatch")
        rel = rec.get("lock_path")
        if not isinstance(rel, str) or rel.startswith("/") or ".." in Path(rel).parts:
            raise IntegrityError("unsafe archive lock path")
        path = Path(root) / rel
        if not path.exists():
            raise IntegrityError("archive lock file missing: " + rel)
        if sha256_file(path) != rec.get("lock_sha256"):
            raise IntegrityError("archive lock hash mismatch: " + rel)
        payload = json.loads(path.read_text())
        validate_payload(payload)
        if (int(payload["season"]), int(payload["week"])) != (rec.get("season"), rec.get("week")):
            raise IntegrityError("archive manifest season/week mismatch")
        expected_rel = f"{int(payload['season'])}/week-{int(payload['week']):02d}/lock.json"
        if rel != expected_rel:
            raise IntegrityError("archive lock path does not match season/week")
        if rel in lock_paths:
            raise IntegrityError("duplicate archive lock record")
        lock_paths.add(rel)
        prev = rec["record_sha256"]
    actual = set()
    for path in Path(root).glob("*/week-*/lock.json"):
        actual.add(str(path.relative_to(root)).replace("\\", "/"))
    if actual != lock_paths:
        raise IntegrityError("archive contains unlisted or missing lock files")
    return lock_paths, prev


def write_lock(root, payload, cutoff_utc=None, schedule_games=None):
    validate_payload(payload, cutoff_utc=cutoff_utc, schedule_games=schedule_games)
    root = Path(root)
    season, week = int(payload["season"]), int(payload["week"])
    if season >= 2027:
        raise ArchiveError("ATS 3.4 must not archive 2027 or later")
    week_dir = root / str(season) / f"week-{week:02d}"
    week_dir.mkdir(parents=True, exist_ok=True)
    lock_path = week_dir / "lock.json"
    if lock_path.exists():
        raise DuplicateLockError("duplicate lock rejected; first lock is immutable")
    text = canonical_json_bytes(payload).decode("utf-8") + "\n"
    try:
        with lock_path.open("x", encoding="utf-8") as f:
            f.write(text)
            f.flush()
    except FileExistsError:
        raise DuplicateLockError("duplicate lock rejected; first lock is immutable")
    lock_sha = sha256_file(lock_path)
    records = _read_manifest(root)
    _verify_manifest_records(root, records) if records else None
    prev = records[-1]["record_sha256"] if records else ZERO_HASH
    rec = dict(
        seq=len(records) + 1,
        season=season,
        week=week,
        lock_path=f"{season}/week-{week:02d}/lock.json",
        lock_sha256=lock_sha,
        locked_at_utc=payload["locked_at_utc"],
        prev_record_sha256=prev,
    )
    rec["record_sha256"] = _manifest_record_hash(rec)
    with _manifest_path(root).open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, sort_keys=True, separators=(",", ":")) + "\n")
        f.flush()
    return dict(lock_path=str(lock_path), lock_sha256=lock_sha, manifest_record=rec)


def verify_archive(root, expected_digests=None):
    root = Path(root)
    records = _read_manifest(root)
    lock_paths, head = _verify_manifest_records(root, records)
    if expected_digests:
        by_key = {}
        for rec in records:
            by_key[(rec["season"], rec["week"])] = rec["lock_sha256"]
            by_key[f"{rec['season']}_{rec['week']:02d}"] = rec["lock_sha256"]
        for key, digest in expected_digests.items():
            if key not in by_key:
                raise IntegrityError("expected archive record missing: " + str(key))
            if by_key[key] != digest:
                raise IntegrityError("external expected digest mismatch: " + str(key))
    return dict(records=len(records), locks=sorted(lock_paths),
                manifest_head_sha256=head)


def load_lock(root, season, week, expected_digest=None):
    root = Path(root)
    path = root / str(int(season)) / f"week-{int(week):02d}" / "lock.json"
    if not path.exists():
        raise ArchiveError("lock archive missing")
    raw = path.read_bytes()
    payload = json.loads(raw.decode("utf-8"))
    validate_payload(payload)
    digest = sha256_bytes(raw)
    if expected_digest is not None and digest != expected_digest:
        raise IntegrityError("external expected lock digest mismatch")
    records = _read_manifest(root)
    if records:
        match = [r for r in records if r.get("lock_path") == f"{int(season)}/week-{int(week):02d}/lock.json"]
        if not match or match[0].get("lock_sha256") != digest:
            raise IntegrityError("lock digest not bound by archive manifest")
    return payload, digest
