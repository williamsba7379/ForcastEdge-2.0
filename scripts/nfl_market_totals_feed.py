#!/usr/bin/env python3
"""Read public NFL scoreboard totals; do not invent missing lines.

capturedAt is the local client clock. quoteTimeVerified is true only when the
upstream payload supplied its own timezone-aware quote time.
"""
import argparse
import datetime as dt
import json
import urllib.request
from pathlib import Path
from urllib.parse import urlencode
from nfl_four_model_head_to_head import stamp

URL = "https://site.api.espn.com/apis/site/v2/sports/football/nfl/scoreboard"
MAX_QUOTE_AGE_MINUTES = 30


def _quote_time(odd, event):
    for container in (odd, odd.get("provider") or {}, event):
        for key in ("lastUpdated", "updatedAt", "quoteTime", "timestamp"):
            value = container.get(key) if isinstance(container, dict) else None
            if isinstance(value, str):
                try:
                    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    continue
                if parsed.tzinfo is not None:
                    return parsed.isoformat()
    return None


def collect(card):
    query = urlencode({"dates": card["season"], "seasontype": 2, "week": card["week"]})
    source = f"{URL}?{query}"
    games = {str(g["id"]): g for g in card["games"]}
    req = urllib.request.Request(source, headers={"User-Agent": "ForecastEdge-Research"})
    with urllib.request.urlopen(req, timeout=20) as response:
        payload = json.load(response)
    now = dt.datetime.now(dt.timezone.utc)
    lines = []
    for event in payload.get("events", []):
        key = str(event.get("id", ""))
        if key not in games or now >= stamp(games[key]["date"]):
            continue
        for competition in event.get("competitions", [])[:1]:
            for odd in competition.get("odds", [])[:1]:
                total = odd.get("overUnder")
                provider = (odd.get("provider") or {}).get("name")
                if type(total) in (float, int) and 10 <= total <= 100 and provider:
                    provider_time = _quote_time(odd, event)
                    verified = False
                    stale_risk = True
                    if provider_time:
                        quote_dt = stamp(provider_time)
                        kickoff = stamp(games[key]["date"])
                        verified = quote_dt <= now and quote_dt < kickoff
                        stale_risk = (not verified) or ((now - quote_dt) > dt.timedelta(minutes=MAX_QUOTE_AGE_MINUTES))
                    lines.append({
                        "id": key, "total": float(total), "provider": provider,
                        "source": source, "capturedAt": now.isoformat(),
                        "captureClock": "local_client_clock",
                        "providerQuoteTime": provider_time,
                        "quoteTimeVerified": verified,
                        "quoteTimestampSource": "provider" if verified else "local_clock",
                        "staleRisk": stale_risk,
                    })
    return {"season": card["season"], "week": card["week"], "games": lines}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--draft", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = collect(json.loads(args.draft.read_text()))
    with args.output.open("x") as out:
        json.dump(result, out, indent=2)
    verified = sum(1 for g in result["games"] if g["quoteTimeVerified"])
    print(f"Market lines collected: {len(result['games'])}; provider quote time verified: {verified}")


if __name__ == "__main__":
    main()
