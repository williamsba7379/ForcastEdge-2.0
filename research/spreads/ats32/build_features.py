"""Build timestamp-filtered ATS 3.2 features from free public archives.

Raw team/player weekly files are downloadable nflverse releases. They are
retrieved after the historical seasons; leakage is prevented by using only
records from strictly earlier seasons/weeks than each target game. The
weather archive is Open-Meteo Previous Runs API with fixed lead-time offsets;
each forecast issue time is checked to be at or before the Monday freeze.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import math
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).parent
SPREADS = ROOT.parent
ET = ZoneInfo("America/New_York")
START = {2023: 6, 2024: 4, 2025: 3, 2026: 9}
YEARS = (2022, 2023, 2024, 2025, 2026)
TEAM_BLOCKS = (
    "ol_sack_rate_diff", "ol_sack_yards_diff", "ol_pass_epa_diff",
    "ol_rush_epa_diff", "ol_rush_yds_diff", "off_turnover_diff",
    "def_pressure_diff", "def_sack_diff", "def_tfl_diff",
    "def_takeaway_diff", "def_epa_diff",
)
QB_BLOCKS = (
    "qb_pass_epa_diff", "qb_comp_diff", "qb_sack_rate_diff",
    "qb_int_rate_diff", "qb_rush_epa_diff", "qb_changed_diff",
    "qb_missing_diff", "qb_known_diff",
)
REST_BLOCKS = (
    "rest_diff", "home_short", "away_short", "home_bye", "away_bye",
    "neutral", "away_travel_miles_1000", "away_tz_diff",
)
WEATHER_BLOCKS = ("weather_temp", "weather_wind", "weather_precip", "weather_bad")


def num(x, default=0.0):
    try:
        v = float(x)
        return v if math.isfinite(v) else default
    except (TypeError, ValueError):
        return default


def freeze_kick(game, r):
    y, w = int(game[:4]), int(game[5:7])
    freeze = datetime(y, 9, START[y], 11, tzinfo=ET) + timedelta(weeks=w - 1)
    kick = datetime.fromisoformat(r["date"] + "T" + r["kickoff"]).replace(tzinfo=ET)
    return freeze.astimezone(timezone.utc), kick.astimezone(timezone.utc)


def zulu(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_gz_csv(path):
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def load_team_rows(raw):
    rows = []
    for y in YEARS:
        p = raw / f"stats_team_week_{y}.csv.gz"
        if not p.exists():
            continue
        for r in read_gz_csv(p):
            if r.get("season_type") not in (None, "", "REG"):
                continue
            rows.append(r)
    by_key = {(r["season"], r["week"], r["team"]): r for r in rows}
    rates = {}
    for r in rows:
        opp = by_key.get((r["season"], r["week"], r.get("opponent_team")))
        if not opp:
            continue
        att, sacks = num(opp.get("attempts")), num(opp.get("sacks_suffered"))
        opp_db = att + sacks
        opp_plays = opp_db + num(opp.get("carries"))
        db = num(r.get("attempts")) + num(r.get("sacks_suffered"))
        plays = db + num(r.get("carries"))
        carries = num(r.get("carries"))
        if db <= 0 or opp_db <= 0 or opp_plays <= 0 or plays <= 0:
            continue
        rates[(r["season"], r["week"], r["team"])] = dict(
            off_sack_rate=num(r.get("sacks_suffered")) / db,
            off_sack_yards=abs(num(r.get("sack_yards_lost"))) / db,
            off_pass_epa=num(r.get("passing_epa")) / db,
            off_rush_epa=num(r.get("rushing_epa")) / carries if carries > 0 else 0.0,
            off_rush_yds=num(r.get("rushing_yards")) / carries if carries > 0 else 0.0,
            off_turnover=(num(r.get("passing_interceptions"))
                          + num(r.get("rushing_fumbles_lost"))
                          + num(r.get("receiving_fumbles_lost"))) / plays,
            def_pressure=(num(r.get("def_sacks")) + num(r.get("def_qb_hits"))) / opp_db,
            def_sack=num(r.get("def_sacks")) / opp_db,
            def_tfl=num(r.get("def_tackles_for_loss")) / opp_plays,
            def_takeaway=(num(r.get("def_interceptions"))
                          + num(r.get("def_fumbles_forced"))) / opp_plays,
            def_epa=-(num(opp.get("passing_epa")) + num(opp.get("rushing_epa"))) / opp_plays,
        )
    per_team = defaultdict(list)
    for (s, w, t), v in rates.items():
        per_team[t].append((int(s), int(w), v))
    for t in per_team:
        per_team[t].sort(key=lambda x: (x[0], x[1]))
    return per_team


def mean_block(prior_rows, keys, window=16):
    rows = prior_rows[-window:]
    if not rows:
        return {k: 0.0 for k in keys}
    return {k: sum(v[k] for _, _, v in rows) / len(rows) for k in keys}


def team_prior(per_team, team, year, week):
    rows = [(s, w, v) for s, w, v in per_team.get(team, [])
            if s < year or (s == year and w < week)]
    return rows


def load_qb_rows(raw):
    rows = []
    for y in YEARS:
        p = raw / f"stats_player_week_{y}.csv.gz"
        if not p.exists():
            continue
        for r in read_gz_csv(p):
            pos = r.get("position") or r.get("position_group") or ""
            if pos != "QB":
                continue
            rows.append(r)
    per_qb = defaultdict(list)
    for r in rows:
        att, sacks = num(r.get("attempts")), num(r.get("sacks_suffered"))
        carries = num(r.get("carries"))
        if att + sacks <= 0 and carries <= 0:
            continue
        per_qb[r.get("player_id") or r.get("gsis_id")].append((int(r["season"]), int(r["week"]), dict(
            pass_epa=num(r.get("passing_epa")) / att if att > 0 else 0.0,
            comp=num(r.get("completions")) / att if att > 0 else 0.0,
            sack_rate=sacks / (att + sacks) if att + sacks > 0 else 0.0,
            int_rate=num(r.get("passing_interceptions")) / att if att > 0 else 0.0,
            rush_epa=num(r.get("rushing_epa")) / carries if carries > 0 else 0.0,
            attempts=att,
        )))
    for q in per_qb:
        per_qb[q].sort(key=lambda x: (x[0], x[1]))
    return per_qb


def qb_prior(per_qb, qb, year, week):
    rows = [(s, w, v) for s, w, v in per_qb.get(qb, [])
            if s < year or (s == year and w < week)]
    rows = rows[-16:]
    if not rows:
        return dict(pass_epa=0.0, comp=0.0, sack_rate=0.0, int_rate=0.0,
                    rush_epa=0.0, known=0, games=0)
    n = len(rows)
    total_att = sum(v["attempts"] for _, _, v in rows)
    return dict(pass_epa=sum(v["pass_epa"] for _, _, v in rows) / n,
                comp=sum(v["comp"] for _, _, v in rows) / n,
                sack_rate=sum(v["sack_rate"] for _, _, v in rows) / n,
                int_rate=sum(v["int_rate"] for _, _, v in rows) / n,
                rush_epa=sum(v["rush_epa"] for _, _, v in rows) / n,
                known=int(total_att >= 20), games=n)


def load_weather(path):
    out = {}
    if not path.exists():
        return out
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            d = json.loads(line)
            if d.get("status") != "ok":
                out[d["game"]] = {"status": d.get("status"), "url": d.get("url"),
                                  "sha256": d.get("sha256"), "lead": d.get("lead")}
                continue
            vals = d["values"]
            def pick(prefix):
                for k, v in vals.items():
                    if k.startswith(prefix):
                        return v
                return None
            out[d["game"]] = dict(status="ok", temp=pick("temperature_2m"),
                                  wind=pick("wind_speed_10m"), precip=pick("precipitation"),
                                  lead=d.get("lead"), issue=d.get("issue_utc"),
                                  valid=d.get("valid_utc"), url=d.get("url"),
                                  sha256=d.get("sha256"), retrieved_at=d.get("retrieved_at"))
    return out


def haversine_miles(a, b):
    lat1, lon1 = map(math.radians, a)
    lat2, lon2 = map(math.radians, b)
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))


def injury_diagnostic(raw, inputs, freezes):
    out = {"seasons": {}, "date_modified_seasons": [], "missing_timestamp_seasons": []}
    for y in (2023, 2024, 2025, 2026):
        p = raw / f"injuries_{y}.csv.gz"
        if not p.exists():
            continue
        rows = read_gz_csv(p)
        has = bool(rows and "date_modified" in rows[0])
        entry = dict(rows=len(rows), has_date_modified=has)
        if has:
            out["date_modified_seasons"].append(y)
            # Count rows whose timestamp is at/before each target game's freeze.
            cutoff_counts = [0, 0]
            qb_asof = defaultdict(int)
            for g, r in inputs.items():
                if int(g[:4]) != y:
                    continue
                freeze = freezes[g]
                team_f, team_a = g.split("_")[3], g.split("_")[2]
                for row in rows:
                    dt = row.get("date_modified", "")
                    if not dt:
                        continue
                    try:
                        t = datetime.fromisoformat(dt.replace("Z", "+00:00")).astimezone(timezone.utc)
                    except ValueError:
                        continue
                    if t <= freeze and row.get("team") in (team_f, team_a):
                        cutoff_counts[0] += 1
                        if row.get("position") == "QB" and row.get("report_status") in ("Out", "Doubtful", "Questionable"):
                            cutoff_counts[1] += 1
            entry["rows_at_or_before_freeze_team_sides"] = cutoff_counts[0]
            entry["qb_report_rows_at_or_before_freeze"] = cutoff_counts[1]
            entry["qb_out_or_doubtful_rows_total"] = sum(
                1 for row in rows if row.get("position") == "QB"
                and row.get("report_status") in ("Out", "Doubtful"))
        else:
            out["missing_timestamp_seasons"].append(y)
            entry["reason"] = "no date_modified field; cannot verify pre-freeze publication"
        out["seasons"][str(y)] = entry
    return out


def build(raw, weather_path, out_path):
    inputs = {r["game"]: r for r in csv.DictReader((SPREADS / "ats3/inputs.csv").open())}
    monday = {r["game"]: r for r in csv.DictReader((SPREADS / "ats31/monday.csv").open())}
    airports = {r["team"]: (float(r["latitude"]), float(r["longitude"]), float(r["time_zone"]))
                for r in csv.DictReader((ROOT / "reference/airports.csv").open())}
    per_team = load_team_rows(raw)
    per_qb = load_qb_rows(raw)
    weather = load_weather(weather_path)

    # Schedule-only rest and travel, plus last known pre-freeze Monday listed QB.
    weeks = defaultdict(list)
    for g in sorted(inputs):
        weeks[g[:7]].append(g)
    last_date, last_qb = {}, {}
    rest_by_game, travel_by_game, qb_by_game, freeze_by_game = {}, {}, {}, {}
    for week in sorted(weeks):
        y, w = map(int, week.split("_"))
        for g in sorted(weeks[week]):
            r = inputs[g]
            _, _, a, h = g.split("_")
            d = date.fromisoformat(r["date"])
            freeze, kick = freeze_kick(g, r)
            freeze_by_game[g] = freeze
            rest = {}
            for side, team in (("home", h), ("away", a)):
                rest[side] = 7 if w == 1 else (d - last_date[team]).days
            rest_by_game[g] = rest
            if r["location"] == "Neutral":
                travel = dict(neutral=1.0, away_travel_miles_1000=0.0, away_tz_diff=0.0)
            else:
                lat_h, lon_h, tz_h = airports[h]
                lat_a, lon_a, tz_a = airports[a]
                miles = haversine_miles((lat_a, lon_a), (lat_h, lon_h))
                travel = dict(neutral=0.0, away_travel_miles_1000=miles / 1000.0,
                              away_tz_diff=abs(tz_a - tz_h) / 3.0)
            travel_by_game[g] = travel
            m = monday[g]
            qbd = {}
            for side, team, k in (("home", h, "hq"), ("away", a, "aq")):
                listed = (m.get(k) or "").strip()
                prev = last_qb.get(team, "")
                changed = int(bool(listed) and bool(prev) and listed != prev)
                effective = listed or prev
                qbd[side] = dict(qb=effective, changed=changed, missing=int(not listed))
                if listed:
                    last_qb[team] = listed
            qb_by_game[g] = qbd
        for g in sorted(weeks[week]):
            r = inputs[g]
            _, _, a, h = g.split("_")
            d = date.fromisoformat(r["date"])
            last_date[h] = d
            last_date[a] = d

    fields = ["game", "season", "week", "freeze_utc", "kick_utc", "home", "away",
              "location", "roof"] + list(REST_BLOCKS) + list(TEAM_BLOCKS) + list(QB_BLOCKS) + list(WEATHER_BLOCKS) + [
              "weather_lead", "weather_issue_utc", "weather_status", "weather_sha256"]
    rows_out = []
    for g in sorted(inputs):
        r = inputs[g]
        y, w = int(g[:4]), int(g[5:7])
        _, _, a, h = g.split("_")
        freeze, kick = freeze_by_game[g], freeze_kick(g, r)[1]
        rr = rest_by_game[g]
        rest = dict(rest_diff=(rr["home"] - rr["away"]) / 7.0,
                    home_short=float(rr["home"] <= 4), away_short=float(rr["away"] <= 4),
                    home_bye=float(rr["home"] >= 10), away_bye=float(rr["away"] >= 10),
                    **travel_by_game[g])
        H = mean_block(team_prior(per_team, h, y, w), ("off_sack_rate", "off_sack_yards", "off_pass_epa",
                        "off_rush_epa", "off_rush_yds", "off_turnover", "def_pressure", "def_sack",
                        "def_tfl", "def_takeaway", "def_epa"))
        A = mean_block(team_prior(per_team, a, y, w), ("off_sack_rate", "off_sack_yards", "off_pass_epa",
                        "off_rush_epa", "off_rush_yds", "off_turnover", "def_pressure", "def_sack",
                        "def_tfl", "def_takeaway", "def_epa"))
        team_f = dict(
            ol_sack_rate_diff=(A["off_sack_rate"] - H["off_sack_rate"]) * 10.0,
            ol_sack_yards_diff=(A["off_sack_yards"] - H["off_sack_yards"]),
            ol_pass_epa_diff=(H["off_pass_epa"] - A["off_pass_epa"]) * 2.0,
            ol_rush_epa_diff=(H["off_rush_epa"] - A["off_rush_epa"]) * 2.0,
            ol_rush_yds_diff=(H["off_rush_yds"] - A["off_rush_yds"]) / 2.0,
            off_turnover_diff=(A["off_turnover"] - H["off_turnover"]) * 5.0,
            def_pressure_diff=(H["def_pressure"] - A["def_pressure"]) * 10.0,
            def_sack_diff=(H["def_sack"] - A["def_sack"]) * 10.0,
            def_tfl_diff=(H["def_tfl"] - A["def_tfl"]) * 5.0,
            def_takeaway_diff=(H["def_takeaway"] - A["def_takeaway"]) * 10.0,
            def_epa_diff=(H["def_epa"] - A["def_epa"]) * 5.0,
        )
        qbh = qb_prior(per_qb, qb_by_game[g]["home"]["qb"], y, w)
        qba = qb_prior(per_qb, qb_by_game[g]["away"]["qb"], y, w)
        qb_f = dict(
            qb_pass_epa_diff=(qbh["pass_epa"] - qba["pass_epa"]) * 2.0,
            qb_comp_diff=(qbh["comp"] - qba["comp"]) * 5.0,
            qb_sack_rate_diff=(qba["sack_rate"] - qbh["sack_rate"]) * 10.0,
            qb_int_rate_diff=(qba["int_rate"] - qbh["int_rate"]) * 10.0,
            qb_rush_epa_diff=(qbh["rush_epa"] - qba["rush_epa"]),
            qb_changed_diff=float(qb_by_game[g]["home"]["changed"] - qb_by_game[g]["away"]["changed"]),
            qb_missing_diff=float(qb_by_game[g]["home"]["missing"] - qb_by_game[g]["away"]["missing"]),
            qb_known_diff=float(qbh["known"] - qba["known"]),
        )
        wx = weather.get(g)
        wf = {k: None for k in WEATHER_BLOCKS}
        wmeta = dict(weather_lead="", weather_issue_utc="", weather_status="missing", weather_sha256="")
        if wx and wx.get("status") == "ok":
            temp, wind, precip = float(wx["temp"]), float(wx["wind"]), float(wx["precip"])
            issue = datetime.fromisoformat(wx["issue"].replace("Z", "+00:00")).astimezone(timezone.utc)
            if not (1 <= int(wx["lead"]) <= 7 and issue <= freeze):
                raise ValueError("weather lead/issue violates freeze: " + g)
            wf = dict(weather_temp=(temp * 9 / 5 + 32 - 65) / 20.0,
                      weather_wind=wind / 15.0,
                      weather_precip=precip,
                      weather_bad=float(wind >= 25 or precip >= 1.0 or temp <= 0))
            wmeta = dict(weather_lead=wx["lead"], weather_issue_utc=wx["issue"],
                         weather_status="ok", weather_sha256=wx["sha256"])
        elif wx:
            wmeta["weather_status"] = wx.get("status", "missing")
        row = dict(game=g, season=y, week=w, freeze_utc=zulu(freeze), kick_utc=zulu(kick),
                   home=h, away=a, location=r["location"], roof=r["roof"])
        row.update(rest)
        row.update(team_f)
        row.update(qb_f)
        row.update({k: ("" if v is None else v) for k, v in wf.items()})
        row.update(wmeta)
        rows_out.append(row)
    with Path(out_path).open("w", newline="") as f:
        wr = csv.DictWriter(f, fields, lineterminator="\n")
        wr.writeheader()
        wr.writerows(rows_out)
    diag = injury_diagnostic(raw, inputs, freeze_by_game)
    (ROOT / "injury_diagnostic.json").write_text(json.dumps(diag, indent=2, sort_keys=True) + "\n")
    summary = dict(rows=len(rows_out), target_rows=sum(1 for r in rows_out if r["season"] >= 2024),
                   weather_ok=sum(1 for r in rows_out if r["season"] >= 2024 and r["weather_status"] == "ok"),
                   weather_missing=sum(1 for r in rows_out if r["season"] >= 2024 and r["weather_status"] != "ok"),
                   features_sha256=hashlib.sha256(Path(out_path).read_bytes()).hexdigest(),
                   injury_diagnostic=diag)
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--raw-dir", required=True)
    p.add_argument("--weather", default=str(ROOT / "weather_raw.jsonl.gz"))
    p.add_argument("--out", default=str(ROOT / "features.csv"))
    a = p.parse_args()
    print(json.dumps(build(Path(a.raw_dir), Path(a.weather), Path(a.out)), indent=2, sort_keys=True))
