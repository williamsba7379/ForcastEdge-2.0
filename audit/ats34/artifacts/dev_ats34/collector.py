"""Extended isolated prospective evidence collector for ATS 3.4.

Manual use only. It records free public responses into an append-only,
hash-chained store with UTC receipt timestamps, HTTP metadata and content
SHA256. It never schedules itself and never touches production. It fails
closed when a request or response finishes after a supplied cutoff.

Collector receipt time and the local hash chain are integrity controls only.
They are not independent proof of first publication or of a prediction lock.
"""
import argparse
import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from ats34.protocol import parse_utc, zulu

VERSION = "ats34-collector-1.0"
ZERO_HASH = "0" * 64

SOURCES = {
    "nflverse_injuries_2026": dict(
        url="https://github.com/nflverse/nflverse-data/releases/download/injuries/injuries_2026.csv.gz",
        kind="injury_report", classes=("injury",), free=True, key_required=False,
        publication_time_kind="collector_receipt_only",
        evidence="Weekly report/practice status. 2026 file has no date_modified; collector receipt time is the only timestamp.",
    ),
    "nflverse_depth_charts_2026": dict(
        url="https://github.com/nflverse/nflverse-data/releases/download/depth_charts/depth_charts_2026.csv.gz",
        kind="qb_depth_chart", classes=("qb",), free=True, key_required=False,
        publication_time_kind="collector_receipt_only",
        evidence="Daily depth chart rows; 2025+ files carry a row dt field. Not a confirmed starter or medical status.",
    ),
    "nflverse_weekly_rosters_2026": dict(
        url="https://github.com/nflverse/nflverse-data/releases/download/weekly_rosters/roster_weekly_2026.csv.gz",
        kind="roster", classes=("qb", "injury"), free=True, key_required=False,
        publication_time_kind="collector_receipt_only",
        evidence="Weekly roster membership; collector receipt time. Not an official inactive list.",
    ),
    "nflverse_stats_player_week_2026": dict(
        url="https://github.com/nflverse/nflverse-data/releases/download/stats_player/stats_player_week_2026.csv.gz",
        kind="qb_stats", classes=("qb",), free=True, key_required=False,
        publication_time_kind="collector_receipt_only",
        evidence="Completed-game player stats for prior-week QB evidence only; collector receipt time.",
    ),
    "nflverse_stats_team_week_2026": dict(
        url="https://github.com/nflverse/nflverse-data/releases/download/stats_team/stats_team_week_2026.csv.gz",
        kind="trenches_stats", classes=("offensive_line", "defensive_disruption"),
        free=True, key_required=False,
        publication_time_kind="collector_receipt_only",
        evidence="Completed-game team OL/DL box-score rates for prior completed weeks only; collector receipt time.",
    ),
    "open_meteo_forecast": dict(
        url="https://api.open-meteo.com/v1/forecast?latitude=39.0&longitude=-76.6&hourly=temperature_2m,wind_speed_10m,precipitation&forecast_days=3&timezone=UTC",
        kind="weather_forecast", classes=("weather",), free=True, key_required=False,
        publication_time_kind="collector_receipt_and_model_metadata",
        evidence="Open-Meteo forecast response; collector receipt time plus forecast model metadata in body.",
    ),
    "open_meteo_previous_runs": dict(
        url="https://previous-runs-api.open-meteo.com/v1/forecast?latitude=39.0&longitude=-76.6&hourly=temperature_2m,wind_speed_10m,precipitation&forecast_days=7&timezone=UTC",
        kind="weather_archive_forecast", classes=("weather",), free=True, key_required=False,
        publication_time_kind="collector_receipt_and_model_metadata",
        evidence="Open-Meteo previous-runs response; issue-time metadata must be checked before use in a lock.",
    ),
    "nfldata_games_commits": dict(
        url="https://api.github.com/repos/nflverse/nfldata/commits?path=data/games.csv&per_page=1",
        kind="market_commit_metadata", classes=("market",), free=True, key_required=False,
        publication_time_kind="external_git_archive_commit_time",
        evidence="GitHub commit metadata for nflverse/nfldata games.csv; archive commit time, not first sportsbook publication.",
    ),
    "nfldata_games_raw": dict(
        url="https://raw.githubusercontent.com/nflverse/nfldata/master/data/games.csv",
        kind="market_consensus_snapshot", classes=("market",), free=True, key_required=False,
        publication_time_kind="collector_receipt_only",
        evidence="Consensus game lines and listed QB IDs at capture time; single consensus proxy, not executable multi-book quotes.",
    ),
}

DEFAULT_CAPTURE_ORDER = (
    "nfldata_games_commits",
    "nfldata_games_raw",
    "open_meteo_forecast",
    "nflverse_injuries_2026",
    "nflverse_depth_charts_2026",
    "nflverse_weekly_rosters_2026",
    "nflverse_stats_player_week_2026",
    "nflverse_stats_team_week_2026",
)

REJECTED_SOURCES = {
    "espn_public_scoreboard": "HTTP 403 Access Denied from this environment; no usable anonymous market/quote feed.",
    "paid_or_keyed_odds_apis": "OddsPapi, EndzoneAPI, The Odds API, Statyx and similar options require account signup/API keys or paid tiers; rejected under no paid services and no accounts.",
    "sportsbook_direct": "No free anonymous timestamped multi-book opening/closing quote archive verified; true executable CLV unavailable.",
    "free_rfc3161_tsa": "Tested 2026-12-20: freetsa.org HTTP 403; timestamp.digicert.com unreachable. Not used as an anchor.",
    "collector_owned_custody": "Local collector timestamps and hash chains are not independent proof. Collector-owned GitHub anchors are rejected as independent custody.",
}


def canonical(record):
    body = {k: v for k, v in record.items() if k != "record_sha256"}
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def record_hash(record):
    return hashlib.sha256(canonical(record)).hexdigest()


def bytes_sha(data):
    return hashlib.sha256(data).hexdigest()


def stamp(dt):
    return zulu(dt)


class CaptureStore:
    def __init__(self, root):
        self.root = Path(root)
        self.snapshots = self.root / "snapshots"
        self.manifest = self.root / "captures.jsonl"
        self.snapshots.mkdir(parents=True, exist_ok=True)

    def _last_hash(self):
        if not self.manifest.exists():
            return ZERO_HASH, 0
        lines = [x for x in self.manifest.read_text().splitlines() if x.strip()]
        if not lines:
            return ZERO_HASH, 0
        last = json.loads(lines[-1])
        return last["record_sha256"], len(lines)

    def capture(self, source_id, url=None, fetcher=None, retrieved_at=None,
                requested_at=None, cutoff=None, extra=None):
        if source_id not in SOURCES and url is None:
            raise ValueError("unknown source_id " + str(source_id))
        default = SOURCES.get(source_id, {})
        target = url or default["url"]
        requested = requested_at or datetime.now(timezone.utc)
        if requested.tzinfo is None:
            raise ValueError("requested_at must be timezone aware")
        requested = requested.astimezone(timezone.utc)
        if cutoff is not None and requested > cutoff:
            raise ValueError("capture request after cutoff (fail closed)")
        if fetcher is None:
            req = urllib.request.Request(
                target, headers={"User-Agent": "ForecastEdge-ATS34-Collector/1.0"})
            with urllib.request.urlopen(req, timeout=120) as r:
                body = r.read()
                status = r.status
                headers = dict(r.headers.items())
                final_url = r.geturl()
        else:
            resp = fetcher(target)
            body = resp.get("body", b"")
            if isinstance(body, str):
                body = body.encode()
            status = int(resp.get("status", 200))
            headers = dict(resp.get("headers", {}))
            final_url = resp.get("final_url", target)
        finished = retrieved_at or datetime.now(timezone.utc)
        if finished.tzinfo is None:
            raise ValueError("retrieved_at must be timezone aware")
        finished = finished.astimezone(timezone.utc)
        if finished < requested:
            raise ValueError("retrieved_at before requested_at")
        if cutoff is not None and finished > cutoff:
            raise ValueError("capture finished after cutoff (fail closed)")
        digest = bytes_sha(body)
        snap_rel = f"snapshots/{digest}.bin"
        snap_path = self.root / snap_rel
        if snap_path.exists():
            if bytes_sha(snap_path.read_bytes()) != digest:
                raise ValueError("existing snapshot hash mismatch")
        else:
            with snap_path.open("xb") as f:
                f.write(body)
        prev, seq = self._last_hash()
        h_lower = {str(k).lower(): str(v) for k, v in headers.items()}
        record = dict(
            seq=seq + 1,
            source_id=source_id,
            kind=default.get("kind", "custom"),
            evidence_classes=sorted(set(default.get("classes", ()))),
            url=target,
            final_url=final_url,
            requested_at_utc=stamp(requested),
            retrieved_at_utc=stamp(finished),
            http_status=status,
            content_type=h_lower.get("content-type", ""),
            etag=h_lower.get("etag", ""),
            last_modified=h_lower.get("last-modified", ""),
            sha256=digest,
            bytes=len(body),
            snapshot_path=snap_rel,
            collector_version=VERSION,
            collector_owned_timestamp=True,
            independent_timestamp=False,
            publication_time_kind=default.get("publication_time_kind", "collector_receipt_only"),
            prev_record_sha256=prev,
        )
        if extra:
            record["extra"] = extra
        record["record_sha256"] = record_hash(record)
        line = json.dumps(record, sort_keys=True, separators=(",", ":")) + "\n"
        with self.manifest.open("a") as f:
            f.write(line)
            f.flush()
        return record


def load_manifest(root):
    path = Path(root) / "captures.jsonl"
    if not path.exists():
        return []
    return [json.loads(x) for x in path.read_text().splitlines() if x.strip()]


def verify_chain(root):
    root = Path(root)
    records = load_manifest(root)
    prev = ZERO_HASH
    for i, rec in enumerate(records, 1):
        if rec.get("seq") != i:
            raise ValueError("sequence mismatch")
        if rec.get("prev_record_sha256") != prev:
            raise ValueError("previous hash mismatch")
        if rec.get("record_sha256") != record_hash(rec):
            raise ValueError("record hash mismatch")
        snap = root / rec["snapshot_path"]
        if not snap.exists():
            raise ValueError("missing snapshot " + rec["snapshot_path"])
        if bytes_sha(snap.read_bytes()) != rec["sha256"]:
            raise ValueError("snapshot hash mismatch " + rec["snapshot_path"])
        prev = rec["record_sha256"]
    return dict(records=len(records), head_sha256=prev,
                sources=sorted({r["source_id"] for r in records}),
                collector_owned_timestamps=True, independent_timestamp=False)


def verify_capture(root, record, cutoff=None):
    root = Path(root)
    if record.get("record_sha256") != record_hash(record):
        raise ValueError("record hash mismatch")
    snap = root / record["snapshot_path"]
    if not snap.exists() or bytes_sha(snap.read_bytes()) != record["sha256"]:
        raise ValueError("snapshot hash mismatch")
    if cutoff is not None:
        if parse_utc(record["retrieved_at_utc"]) > parse_utc(cutoff):
            raise ValueError("capture after cutoff")
    if not (200 <= int(record.get("http_status", 0)) < 300):
        raise ValueError("capture HTTP status not successful")
    return True


def main():
    p = argparse.ArgumentParser(description="ATS 3.4 isolated prospective evidence collector")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    cap = sub.add_parser("capture")
    cap.add_argument("--store", required=True)
    cap.add_argument("--source", required=True)
    cap.add_argument("--url")
    cap.add_argument("--cutoff")
    allp = sub.add_parser("capture-all")
    allp.add_argument("--store", required=True)
    allp.add_argument("--cutoff")
    allp.add_argument("--sources", nargs="*", default=list(DEFAULT_CAPTURE_ORDER))
    ver = sub.add_parser("verify")
    ver.add_argument("--store", required=True)
    a = p.parse_args()
    if a.cmd == "list":
        print(json.dumps(dict(sources=SOURCES, rejected=REJECTED_SOURCES,
                              default_order=DEFAULT_CAPTURE_ORDER), indent=2, sort_keys=True))
    elif a.cmd == "capture":
        store = CaptureStore(a.store)
        cutoff = parse_utc(a.cutoff) if a.cutoff else None
        rec = store.capture(a.source, url=a.url, cutoff=cutoff)
        print(json.dumps(rec, indent=2, sort_keys=True))
    elif a.cmd == "capture-all":
        store = CaptureStore(a.store)
        cutoff = parse_utc(a.cutoff) if a.cutoff else None
        results = []
        for sid in a.sources:
            try:
                rec = store.capture(sid, cutoff=cutoff)
                results.append(dict(source_id=sid, status="ok", seq=rec["seq"],
                                    bytes=rec["bytes"], sha256=rec["sha256"]))
            except Exception as exc:
                results.append(dict(source_id=sid, status="error", error=str(exc)))
        print(json.dumps(dict(results=results), indent=2, sort_keys=True))
        if any(r["status"] != "ok" for r in results):
            raise SystemExit(1)
    elif a.cmd == "verify":
        print(json.dumps(verify_chain(a.store), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
