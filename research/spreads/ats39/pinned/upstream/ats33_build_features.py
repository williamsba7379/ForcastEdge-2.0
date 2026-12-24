"""Build pre-registered ATS 3.3 features from audited ATS 3.2 inputs.

T1 interaction features use only prior completed team games (rolling last 16).
T2 agreement features use only locked pre-freeze market movement and prior
season statistical diffs. T3 situational features use only locked schedule
fields and audited ATS 3.2 rest/travel columns. No 2027 rows are built.
"""
import argparse
import csv
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from ats3.models import quote, tilt
from ats32.build_features import load_team_rows, mean_block, team_prior
from ats32.fetch_sources import verify_file

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
BASE_FEATURES = SPREADS / "ats32/features.csv"
BASE_FEATURES_SHA = "f83df853a7c1f647e911b8b9d22fd2e81c74caa6ca019f69b82b36ac04b49889"
BASE_MANIFEST = SPREADS / "ats32/source_manifest.json"
PREREG = ROOT / "PREREGISTRATION.md"

T1_KEYS = (
    "off_sack_rate", "off_sack_yards", "off_pass_epa", "off_rush_epa",
    "off_rush_yds", "off_turnover", "def_pressure", "def_sack", "def_tfl",
    "def_takeaway", "def_epa",
)
T1_COLS = ("t1_pressure_sack", "t1_sack_yards", "t1_tfl_rush", "t1_def_pass")
T2_COLS = ("t2_move_trench", "t2_move_qb", "t2_move_rest",
           "t2_juice_trench", "t2_move_joint")
T3_NEW_COLS = ("division", "home_favorite", "home_underdog", "abs_line",
               "key3", "key7", "key10", "division_x_rest", "line_x_rest",
               "away_short_x_travel")

LOCKED_HASHES = {
    "ats3/inputs.csv": "eb4b90802cc80072c4ab8fdbdf91d00107b3a787a4703705aa7ded005d97cb37",
    "ats3/scores.csv": "1a96abcedb1343f49a57bd0e04463d9a5742506eda1f061a44777af969bf626f",
    "ats3/sources.csv": "f29dcae83d43444da729f6e80c1607c490399e3c01a51aef34ba682b122c6339",
    "ats31/manifest.csv": "3fdce2b02e5d404f997a846cd0c8a2e14785984e80da8eacbe2b8dc3a436236b",
    "ats31/monday.csv": "3cd6b93de0bb7230e8fccdce313f7e580491775790ea7540bb64c85c8e4d4499",
    "ats31/pregame.csv": "9046ff50350bdcc8c983159c758dd456a751bc970789cd9702868d8f6ef21a39",
    "ats31/metrics.csv": "aed01e47a9f7a627b154f2ce460daf603a887d3f69b245f86ccc2869987efc5d",
    "ats31/paired.csv": "41619720cd5a8dd0df7db3172f86198a916c2b906cfae6549db908bb38d0899a",
    "ats31/models.py": "7584c0f76041e54065162ac9a4ba95ae7e03b0b2d07ea8bdbd6e4c63c858ca90",
    "ats31/protocol_2027.md": "9cb2b239d7c9328dd41e8318564f949b9beec783f28067d930fc82d86cd7dc26",
    "ats32/features.csv": BASE_FEATURES_SHA,
    "ats32/source_manifest.json": "b6aaebf873b02af7c7e7bce1774acd901d1d953696e8f1a7301a88f83f85de4d",
}


def t1_features(H, A):
    """Pre-registered T1 home-minus-away interaction terms from prior means."""
    return dict(
        t1_pressure_sack=(H["def_pressure"] * A["off_sack_rate"]
                          - A["def_pressure"] * H["off_sack_rate"]) * 100.0,
        t1_sack_yards=(H["def_sack"] * A["off_sack_yards"]
                       - A["def_sack"] * H["off_sack_yards"]) * 100.0,
        t1_tfl_rush=(H["def_tfl"] * (-A["off_rush_epa"])
                     - A["def_tfl"] * (-H["off_rush_epa"])) * 10.0,
        t1_def_pass=(H["def_epa"] * (-A["off_pass_epa"])
                     - A["def_epa"] * (-H["off_pass_epa"])) * 10.0,
    )


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_csv(path):
    with Path(path).open(newline="") as f:
        return list(csv.DictReader(f))


def fnum(row, key):
    raw = row.get(key, "")
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def finite(v):
    return v is not None and v == v and abs(v) != float("inf")


def build(raw_dir, out_path=None, manifest_out=None):
    out_path = Path(out_path or (ROOT / "features33.csv"))
    raw_dir = Path(raw_dir)
    verify_file(BASE_FEATURES, BASE_FEATURES_SHA)
    base_rows = read_csv(BASE_FEATURES)
    inputs = {r["game"]: r for r in read_csv(SPREADS / "ats3/inputs.csv")}
    if len(base_rows) != 1024 or len({r["game"] for r in base_rows}) != 1024:
        raise ValueError("unexpected ATS 3.2 feature rows")
    if any(r["season"] == "2027" for r in base_rows):
        raise ValueError("2027 row must not be present")
    per_team = load_team_rows(raw_dir)

    base_fields = list(base_rows[0].keys())
    fields = base_fields + [c for c in T1_COLS + T2_COLS + T3_NEW_COLS
                            if c not in base_fields]
    rows_out = []
    for base in base_rows:
        g = base["game"]
        y, w = int(base["season"]), int(base["week"])
        h, a = base["home"], base["away"]
        inp = inputs[g]
        H = mean_block(team_prior(per_team, h, y, w), T1_KEYS)
        A = mean_block(team_prior(per_team, a, y, w), T1_KEYS)
        t1 = t1_features(H, A)
        now = quote(inp["line"], inp["hp"], inp["ap"])
        early = quote(inp["early"], inp["ehp"], inp["eap"])
        t2 = {k: None for k in T2_COLS}
        if now is not None and early is not None:
            line, hp, ap = now
            old, oh, oa = early
            shift = line - old
            juice = tilt(hp, ap) - tilt(oh, oa)
            trench = (fnum(base, "ol_pass_epa_diff") + fnum(base, "ol_rush_epa_diff")
                      + fnum(base, "def_epa_diff")) / 3.0
            qb = fnum(base, "qb_pass_epa_diff")
            rest = fnum(base, "rest_diff")
            t2 = dict(
                t2_move_trench=shift * trench,
                t2_move_qb=shift * qb,
                t2_move_rest=shift * rest,
                t2_juice_trench=juice * trench,
                t2_move_joint=shift * (trench + qb + rest) / 3.0,
            )
        line = now[0] if now is not None else None
        rest_diff = fnum(base, "rest_diff")
        away_short = fnum(base, "away_short")
        travel = fnum(base, "away_travel_miles_1000")
        div = float(inp["division"])
        t3 = dict(
            division=div,
            home_favorite=float(line > 0) if line is not None else None,
            home_underdog=float(line < 0) if line is not None else None,
            abs_line=abs(line) / 7.0 if line is not None else None,
            key3=float(abs(line) == 3) if line is not None else None,
            key7=float(abs(line) == 7) if line is not None else None,
            key10=float(abs(line) == 10) if line is not None else None,
            division_x_rest=div * rest_diff,
            line_x_rest=(line / 7.0) * rest_diff if line is not None else None,
            away_short_x_travel=away_short * travel,
        )
        row = {k: base.get(k, "") for k in base_fields}
        for k, v in {**t1, **t2, **t3}.items():
            row[k] = "" if v is None or not finite(v) else repr(float(v))
        rows_out.append(row)

    with out_path.open("w", newline="") as f:
        wr = csv.DictWriter(f, fields, lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows_out)

    am = json.loads(BASE_MANIFEST.read_text())
    manifest = dict(
        created_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        purpose="ATS 3.3 pre-registered challenger sources (research only, NO BET)",
        repository="williamsba7379/ForcastEdge-2.0",
        base_commit="4a28ff251fceef3dfee47ac62ca179d25c5b2245",
        preregistration=dict(file="PREREGISTRATION.md", sha256=sha(PREREG)),
        locked_hashes={k: sha(SPREADS / k) for k in LOCKED_HASHES},
        source_features=dict(file="ats32/features.csv", sha256=BASE_FEATURES_SHA,
                             source="audited ATS 3.2 feature table"),
        features_file="features33.csv",
        features_sha256=sha(out_path),
        row_counts=dict(
            rows=len(rows_out),
            target_rows=sum(1 for r in rows_out if int(r["season"]) >= 2024),
            t1_complete=sum(1 for r in rows_out if all(fnum(r, c) is not None for c in T1_COLS)),
            t2_complete=sum(1 for r in rows_out if all(fnum(r, c) is not None for c in T2_COLS)),
            t3_complete=sum(1 for r in rows_out if all(fnum(r, c) is not None for c in T3_NEW_COLS)),
            no_2027=not any(r["season"] == "2027" for r in rows_out),
        ),
        new_columns=dict(T1=list(T1_COLS), T2=list(T2_COLS), T3=list(T3_NEW_COLS)),
        nflverse_assets=am["nflverse_assets"],
        evidence_validity=dict(
            team_weekly_stats=dict(
                source="nflverse-data releases tags stats_team assets stats_team_week_YYYY.csv.gz (2022-2026)",
                event_time_valid=True,
                publication_time_verified=False,
                rule="Only strictly earlier seasons/weeks than the target game; rolling last 16 prior team games.",
                note="Raw files were retrieved after the historical seasons. Prior-game completion proves event-time order, not an archived pregame publication snapshot.",
            ),
            player_weekly_stats=dict(
                source="nflverse-data releases tag stats_player assets stats_player_week_YYYY.csv.gz (2022-2026)",
                event_time_valid=True,
                publication_time_verified=False,
                rule="Only strictly earlier seasons/weeks; rolling last 16 QB games; effective QB uses Monday listed ID with last-known fallback.",
                note="Listed QB IDs are not official medical availability or confirmed starters.",
            ),
            market=dict(
                source="locked ATS 3.1 Monday/early/late nflverse/nfldata git-commit consensus snapshots",
                event_time_valid=True,
                publication_time_verified=True,
                publication_time_kind="git commit time when snapshot entered the archive",
                executable_quote_verified=False,
                note="Consensus proxy snapshot; not multi-book executable opening/closing quotes and not proof of first sportsbook publication or tradability.",
            ),
            schedule=dict(
                source="locked ats3/inputs.csv and ats3/sources.csv",
                event_time_valid=True,
                publication_time_verified=True,
                note="Schedule fields, division, rest and travel use pre-freeze locked snapshots only.",
            ),
            weather=dict(
                used_by_ats33_models=False,
                note="ATS 3.3 models do not use weather. ATS 3.2 weather audit covers 732 non-neutral 2024-2026 games; 2023 wind/precipitation and 20 neutral-site games are missing.",
            ),
            injuries=dict(
                used_by_ats33_models=False,
                reason="nflverse injuries_2023/2024 include date_modified; injuries_2025/2026 do not. No consistent verified pre-freeze panel.",
            ),
        ),
        future_rows_excluded=True,
        no_2027_outcomes_accessed=True,
    )
    target_manifest = Path(manifest_out or (ROOT / "source_manifest.json"))
    target_manifest.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    assets = dict(
        created_utc=manifest["created_utc"],
        note="Assets used to build ATS 3.3 features. Team weekly files are used for T1 prior-only interactions; player/QB, weather and injury metadata are documented for validity only.",
        assets={
            k: {"url": v["url"], "sha256": v["sha256"], "size": v["size"],
                "updated_at": v["updated_at"],
                "used_for": ("T1 prior team rates; base team diffs in ats32/features.csv"
                             if k.startswith("stats_team_week") else
                             "base QB diffs in ats32/features.csv (event-time prior games only)"
                             if k.startswith("stats_player_week") else
                             "validity diagnostic only; not a model feature")}
            for k, v in am["nflverse_assets"].items()
        },
    )
    (ROOT / "source_assets.json").write_text(json.dumps(assets, indent=2, sort_keys=True) + "\n")
    return manifest


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw-dir", required=True)
    p.add_argument("--out", default=str(ROOT / "features33.csv"))
    a = p.parse_args()
    result = build(Path(a.raw_dir), Path(a.out))
    print(json.dumps(dict(features_sha256=result["features_sha256"],
                          row_counts=result["row_counts"]), indent=2, sort_keys=True))
