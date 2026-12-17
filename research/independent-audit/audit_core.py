"""Shared constants, parsing, hashing, and statistical helpers for the audit."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

VERSION = "Independent Audit 1.0"
COMPLETION_BUFFER_MINUTES = 195
CLAIMED_BASELINE_CORRECT = 557
CLAIMED_BASELINE_N = 879
CLAIMED_CLOSE_CORRECT = 123
CLAIMED_CLOSE_N = 228
BOOTSTRAP_SEED = 20261217
BOOTSTRAP_RESAMPLES = 2000
SEASONS = ("2023", "2024", "2025", "2026")
MODEL_KEYS = ("baseline", "b_fo", "b_so")
FORBIDDEN_PREGAME_KEYS = {
    "home_score", "away_score", "scoreHome", "scoreAway", "homeScore", "awayScore",
    "spread_line", "total_line", "winner", "result", "actual_margin",
    "home_moneyline", "away_moneyline", "home_spread_odds", "away_spread_odds",
}
CITED_COMMITS = {
    "a5271a6282ebe86913d6db7e1ea76d702f9b5ba3": {
        "date": "2026-12-17T10:52:05Z",
        "message": "Archive tested B-FO prototype (research only; calibration unverified)",
        "parent": "9d1dff3ed1c26a332339283e0aac1cbc183c7bf7",
    },
    "fd8addd168eb3109c88165548d4099b21c29b955": {
        "date": "2026-12-17T10:52:07Z",
        "message": "Archive tested B-FO prototype (research only; calibration unverified)",
        "parent": "a5271a6282ebe86913d6db7e1ea76d702f9b5ba3",
    },
}
CITED_FILES = {
    "research/bfo/model_b_fo.py": {
        "commit": "a5271a6282ebe86913d6db7e1ea76d702f9b5ba3",
        "git_blob_sha1": "1a35bf22f6d3dd2348624f69d116306fdefa3cdf",
        "github_url": "https://github.com/williamsba7379/ForcastEdge-2.0/blob/a5271a6282ebe86913d6db7e1ea76d702f9b5ba3/research/bfo/model_b_fo.py",
    },
    "research/bfo/test_model_b_fo.py": {
        "commit": "fd8addd168eb3109c88165548d4099b21c29b955",
        "git_blob_sha1": "5585b8fb42d2a3dd1913ea8fd33a524ade788201",
        "github_url": "https://github.com/williamsba7379/ForcastEdge-2.0/blob/fd8addd168eb3109c88165548d4099b21c29b955/research/bfo/test_model_b_fo.py",
    },
    "scripts/nfl_four_model_head_to_head.py": {
        "commit": "fd8addd168eb3109c88165548d4099b21c29b955",
        "git_blob_sha1": "c07b629d09115911ecde914e694938cbcab97048",
        "github_url": "https://github.com/williamsba7379/ForcastEdge-2.0/blob/fd8addd168eb3109c88165548d4099b21c29b955/scripts/nfl_four_model_head_to_head.py",
    },
}


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def parse_utc(value: str) -> dt.datetime:
    stamp = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=dt.timezone.utc)
    return stamp.astimezone(dt.timezone.utc)


def iso_z(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def git_blob_sha1(data: bytes) -> str:
    return hashlib.sha1(f"blob {len(data)}\0".encode("ascii") + data).hexdigest()


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, obj: Any, pretty: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if pretty:
        text = json.dumps(obj, indent=2, sort_keys=True)
    else:
        text = json.dumps(obj, separators=(",", ":"), sort_keys=True)
    path.write_text(text + "\n", encoding="utf-8")


def wilson_interval(k: int, n: int, z: float = 1.959963984540054) -> Optional[List[float]]:
    if n <= 0:
        return None
    p = k / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return [round(max(0.0, center - half) * 100, 3),
            round(min(1.0, center + half) * 100, 3)]


def mcnemar_exact(a_only: int, b_only: int) -> float:
    n = a_only + b_only
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(0, min(a_only, b_only) + 1)) / (2 ** n)
    return round(min(1.0, 2.0 * tail), 6)


def paired_bootstrap_ci(rows: Sequence[Dict[str, Any]], fn, n_boot: int = BOOTSTRAP_RESAMPLES,
                        seed: int = BOOTSTRAP_SEED) -> Optional[List[float]]:
    if not rows:
        return None
    rng = random.Random(seed)
    n = len(rows)
    values = []
    for _ in range(n_boot):
        sample = [rows[rng.randrange(n)] for _ in range(n)]
        values.append(fn(sample))
    values.sort()
    return [round(values[int(0.025 * (len(values) - 1))], 4),
            round(values[int(0.975 * (len(values) - 1))], 4)]
