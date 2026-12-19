"""Evidence-gated replacement for fixed team-list pilot signals.

A feature file is accepted only if it carries:
- provenance.captured_at UTC timestamp at or before the prediction cutoff,
- provenance.source_uri and provenance.content_sha256,
- rows whose canonical JSON sha256 equals content_sha256.

When no verified file exists, verified_signal returns None (fail closed).
The locked RUSH/PASS/RUN lists in models.py are kept only to reproduce the
locked benchmark; the repaired pipeline does not use them.
"""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def canonical_rows(rows):
    return json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()


def utc(value):
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("missing UTC offset")
    return t.astimezone(timezone.utc)


def load_feature_file(path, cutoff):
    payload = json.loads(Path(path).read_text())
    provenance = payload["provenance"]
    rows = payload["rows"]
    if not isinstance(rows, list):
        raise ValueError("rows must be a list")
    digest = hashlib.sha256(canonical_rows(rows)).hexdigest()
    if digest != provenance["content_sha256"]:
        raise ValueError("content hash mismatch")
    captured = utc(provenance["captured_at"])
    if captured > utc(cutoff):
        raise ValueError("feature captured after cutoff")
    if not provenance.get("source_uri"):
        raise ValueError("missing source_uri")
    features = {}
    for row in rows:
        if not all(k in row for k in ("game", "feature", "value")):
            raise ValueError("bad feature row")
        value = float(row["value"])
        if value != value:
            raise ValueError("NaN feature")
        features[(row["game"], row["feature"])] = value
    return features


def verified_signal(game, feature, cutoff, paths=()):
    for path in paths or ():
        features = load_feature_file(path, cutoff)
        value = features.get((game, feature))
        if value is not None:
            return value
    return None


def stress_verified(game, p, cutoff, paths=()):
    """Apply a verified pregame home advantage in log-odds units.

    Feature names are life-of-file contract: 'home_advantage' is the net home
    minus away disruption/availability value. Returns None without evidence.
    """
    value = verified_signal(game, "home_advantage", cutoff, paths)
    if value is None or p in (None, 0, 1):
        return None
    from math import exp, log
    return 1 / (1 + exp(-(log(p / (1 - p)) + 0.10 * value)))
