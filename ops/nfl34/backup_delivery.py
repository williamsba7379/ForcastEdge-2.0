#!/usr/bin/env python3
"""Independent backup delivery client for the stateless staging service.

Runs outside Supabase (for example, a separate host timer or a GitHub Actions
job). It builds a signed request from the source board and history, calls the
stateless Render service, validates the returned card, stores the card in an
off-site archive mirror, and alerts through a durable outbox on any failure.

It never changes frozen picks. It rejects any card whose projected winner
contradicts the frozen winner pick or shows a projected tie.
"""
import argparse
import fcntl
import tempfile
import base64
import copy
import datetime as dt
import hashlib
import hmac
import json
import math
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from archive_mirror import _fsync_dir, store as mirror_store, MirrorError  # noqa: E402
from alert_outbox import enqueue, flush  # noqa: E402

UTC = dt.timezone.utc
MODELS = ("A", "B", "C", "C-QB")
DEFAULT_CONFIG = {
    "season": 2026,
    "week": 15,
    "boardGames": 31,
    "cardGames": 16,
    "finals": 208,
    "historySha256": "4862987959c9aee025c1b107f3e46ebcec411b38823859c12d0eea2a571c1698",
    "modeStatus": {"preview": "STAGING_PREVIEW", "stage": "STAGING_ONLY"},
    "endpointPath": "/week15",
}


class DeliveryError(ValueError):
    def __init__(self, message, alert=None):
        super().__init__(message)
        self.alert = alert or {}


def parse_time(value):
    if isinstance(value, dt.datetime):
        parsed = value
    else:
        parsed = dt.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def load_config(path=None):
    config = copy.deepcopy(DEFAULT_CONFIG)
    if path:
        loaded = json.loads(Path(path).read_text())
        if not isinstance(loaded, dict):
            raise ValueError("Config must be a JSON object")
        config.update(loaded)
    if not isinstance(config.get("modeStatus"), dict):
        raise ValueError("Config modeStatus must be an object")
    for key in ("season", "week", "boardGames", "cardGames", "finals"):
        if type(config.get(key)) is not int:
            raise ValueError("Config " + key + " must be an integer")
    if not isinstance(config.get("endpointPath"), str) or not config["endpointPath"].startswith("/"):
        raise ValueError("Config endpointPath must start with /")
    if len(str(config.get("historySha256", ""))) != 64:
        raise ValueError("Config historySha256 must be a SHA-256 hex digest")
    return config


def validate_endpoint(endpoint, config):
    if not isinstance(endpoint, str) or not endpoint:
        raise DeliveryError("Endpoint is required")
    from urllib.parse import urlsplit
    parts = urlsplit(endpoint)
    if parts.scheme == "https" and parts.hostname:
        pass
    elif parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1"):
        pass
    else:
        raise DeliveryError("Endpoint must use https (http is allowed only for loopback tests)")
    if parts.path != config["endpointPath"]:
        raise DeliveryError("Endpoint path must be " + config["endpointPath"])
    return endpoint


def validate_board(board, now, config):
    if not isinstance(board, dict) or not isinstance(board.get("games"), list):
        raise DeliveryError("Board must contain a games list")
    if len(board["games"]) != config["boardGames"]:
        raise DeliveryError(f"Board has {len(board['games'])} games; expected {config['boardGames']}")
    observed = parse_time(board.get("observed"))
    delta = (now - observed).total_seconds()
    if delta < 0 or delta > 15 * 60:
        raise DeliveryError("Board observed time is stale or in the future")
    seen = set()
    slate = []
    for game in board["games"]:
        gid = str(game.get("id", ""))
        if not gid.isdigit() or gid in seen:
            raise DeliveryError("Board has duplicate or invalid game ID")
        seen.add(gid)
        if game.get("week") == config["week"]:
            if game.get("state") != "pre" or game.get("final") is not False:
                raise DeliveryError("Week slate game is not pregame: " + gid)
            kickoff = parse_time(game.get("date"))
            if kickoff <= now:
                raise DeliveryError("Week slate game has started: " + gid)
            teams = game.get("teams") or {}
            if not all(isinstance(teams.get(side), list) and teams[side] and teams[side][0]
                       for side in ("home", "away")):
                raise DeliveryError("Board game is missing teams: " + gid)
            slate.append(game)
    if len(slate) != config["cardGames"]:
        raise DeliveryError(f"Week slate has {len(slate)} games; expected {config['cardGames']}")
    return observed, slate


def build_request(board, history_bytes, mode, nonce=None, issued=None, now=None):
    if mode not in ("preview", "stage"):
        raise DeliveryError("Mode must be preview or stage")
    if not isinstance(history_bytes, (bytes, bytearray)) or not history_bytes:
        raise DeliveryError("History bytes are required")
    issued_at = int(issued if issued is not None else (now or dt.datetime.now(UTC)).timestamp())
    request = {
        "nonce": nonce or str(uuid.uuid4()),
        "issued": issued_at,
        "board": board,
        "mode": mode,
        "history": base64.b64encode(bytes(history_bytes)).decode("ascii"),
    }
    return request


def sign(hmac_key, raw):
    if isinstance(hmac_key, str):
        hmac_key = hmac_key.encode()
    return hmac.new(hmac_key, raw, hashlib.sha256).hexdigest()


def validate_card(response, request, expected_revision, history_sha, board_observed, board, config, mode):
    if not isinstance(response, dict):
        raise DeliveryError("Service response is not an object")
    if response.get("nonce") != request["nonce"]:
        raise DeliveryError("Service nonce mismatch")
    if not expected_revision or response.get("revision") != expected_revision:
        raise DeliveryError("Service revision mismatch")
    card = response.get("card")
    if not isinstance(card, dict):
        raise DeliveryError("Service response has no card")
    expected_status = config["modeStatus"].get(mode)
    if card.get("status") != expected_status:
        raise DeliveryError("Card status mismatch: " + str(card.get("status")))
    if (card.get("season"), card.get("week")) != (config["season"], config["week"]):
        raise DeliveryError("Card season or week mismatch")
    if card.get("finals") != config["finals"]:
        raise DeliveryError("Card finals count mismatch")
    if card.get("pending") != []:
        raise DeliveryError("Card has pending games")
    if card.get("historyDigest") != history_sha or history_sha != config["historySha256"]:
        raise DeliveryError("Card history digest mismatch")
    source_board = card.get("sourceBoard")
    try:
        source_observed = parse_time(source_board.get("observed")) if isinstance(source_board, dict) else None
    except (TypeError, ValueError):
        source_observed = None
    if source_observed != board_observed or source_board != board:
        raise DeliveryError("Card source board does not match request board")
    if card.get("wagerPolicy") != "NO_BET_NO_CALIBRATED_EDGE" or card.get("qualifiedWagers") != []:
        raise DeliveryError("Card violates NO BET policy")
    games = card.get("games")
    if not isinstance(games, list) or len(games) != config["cardGames"]:
        raise DeliveryError("Card games count mismatch")
    board_slate = {str(g["id"]): g for g in board["games"] if g.get("week") == config["week"]}
    seen = set()
    checks = 0
    for game in games:
        gid = str(game.get("id", ""))
        if gid in seen or gid not in board_slate:
            raise DeliveryError("Card game ID is duplicate or not on the board slate: " + gid)
        seen.add(gid)
        reference = board_slate[gid]
        if (game.get("date") != reference["date"] or game.get("home") != reference["teams"]["home"][0]
                or game.get("away") != reference["teams"]["away"][0]):
            raise DeliveryError("Card matchup differs from board: " + gid)
        models = game.get("models")
        if not isinstance(models, dict) or set(models) != set(MODELS):
            raise DeliveryError("Card game must contain exactly A, B, C and C-QB: " + gid)
        for model in MODELS:
            row = models[model]
            if not isinstance(row, dict):
                raise DeliveryError("Card model row is invalid: " + gid + "/" + model)
            if row.get("winner") not in (game["home"], game["away"]):
                raise DeliveryError("Model winner is not in matchup: " + gid + "/" + model)
            if row.get("wagerStatus") != "NO BET":
                raise DeliveryError("Model violates NO BET policy: " + gid + "/" + model)
            home = row.get("projectedHome")
            away = row.get("projectedAway")
            if (type(home) not in (int, float) or type(away) not in (int, float)
                    or not math.isfinite(home) or not math.isfinite(away)
                    or home < 0 or away < 0):
                raise DeliveryError("Projected scores are missing or invalid: " + gid + "/" + model)
            if home == away:
                raise DeliveryError("Projected tie in card: " + gid + "/" + model)
            if row["winner"] == game["home"] and not home > away:
                raise DeliveryError("Projection contradicts winner pick: " + gid + "/" + model)
            if row["winner"] == game["away"] and not away > home:
                raise DeliveryError("Projection contradicts winner pick: " + gid + "/" + model)
            checks += 1
    if seen != set(board_slate):
        raise DeliveryError("Card does not cover the full board slate")
    return {"games": len(games), "modelsPerGame": len(MODELS), "projectionChecks": checks}


def _post(url, raw, headers, timeout, opener=urllib.request.urlopen):
    request = urllib.request.Request(url, data=raw, headers=headers, method="POST")
    try:
        with opener(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            body = response.read(2_000_000)
            return status, body
    except urllib.error.HTTPError as exc:
        body = exc.read(500) if hasattr(exc, "read") else b""
        raise DeliveryError("Service HTTP " + str(exc.code) + ": " + body.decode("utf-8", "replace")[:200]) from exc
    except Exception as exc:
        raise DeliveryError("Service transport error: " + type(exc).__name__ + ": " + str(exc)) from exc


def deliver(endpoint, hmac_key, board, history_bytes, mode, revision,
            mirror_dir, outbox_dir, webhook=None, now=None, config=None,
            nonce=None, issued=None, timeout=30, opener=urllib.request.urlopen,
            alert_attempts=1, sleep=lambda _: None):
    """Deliver one signed request, validate the card, store it off-site, and alert on failure."""
    if isinstance(hmac_key, str):
        hmac_key = hmac_key.encode()
    config = config or load_config()
    now = now or dt.datetime.now(UTC)
    if not isinstance(now, dt.datetime):
        now = parse_time(now)
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    try:
        if not hmac_key or len(hmac_key) < 32:
            raise DeliveryError("HMAC key must be at least 32 bytes")
        validate_endpoint(endpoint, config)
        if not revision or not isinstance(revision, str):
            raise DeliveryError("Expected service revision is required")
        board_observed, _ = validate_board(board, now, config)
        request = build_request(board, history_bytes, mode, nonce=nonce, issued=issued, now=now)
        history_sha = hashlib.sha256(bytes(history_bytes)).hexdigest()
        raw = json.dumps(request, sort_keys=True, separators=(",", ":")).encode()
        status, body = _post(endpoint, raw,
                             {"Content-Type": "application/json",
                              "X-Stage-Signature": sign(hmac_key, raw)},
                             timeout, opener)
        if status != 200:
            raise DeliveryError("Service returned HTTP " + str(status))
        try:
            response = json.loads(body)
        except json.JSONDecodeError as exc:
            raise DeliveryError("Service returned invalid JSON") from exc
        checks = validate_card(response, request, revision, history_sha, board_observed, board, config, mode)
        card = response["card"]
        # A single staging receipt per week. Each distinct preview board has its own slot.
        root = Path(mirror_dir)
        directory = root / "receipts"
        directory.mkdir(parents=True, exist_ok=True)
        slot = f"{mode}-{config['season']}-{config['week']}"
        if mode == "preview":
            slot += "-" + hashlib.sha256(json.dumps(board, sort_keys=True).encode()).hexdigest()
        receipt_path = directory / (slot + ".json")
        def comparable(data):
            return {k:v for k,v in data.items() if k != "generated"}
        with (directory / ".delivery.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if receipt_path.exists():
                receipt = json.loads(receipt_path.read_bytes())
                digest = receipt["cardSha256"]
                if len(digest)!=64 or any(c not in "0123456789abcdef" for c in digest):
                    raise DeliveryError("Invalid receipt digest")
                path = root / "blobs" / (digest + ".bin")
                data = path.read_bytes()
                if (hashlib.sha256(data).hexdigest()!=digest or receipt["revision"]!=revision
                        or comparable(json.loads(data))!=comparable(card)):
                    raise DeliveryError("Conflicting or corrupt sealed receipt")
                duplicate = True
            else:
                canonical = json.dumps(card, sort_keys=True, separators=(",", ":")).encode()
                stored = mirror_store(root, canonical, source="backup_delivery",
                    metadata={"nonce":request["nonce"],"revision":revision,"mode":mode},now=now)
                digest, path = stored["sha256"], stored["path"]
                receipt = dict(status="STORED",storedAt=now.isoformat(),cardSha256=digest,
                    cardBytes=len(canonical),revision=revision,nonce=request["nonce"],mode=mode,
                    season=config["season"],week=config["week"],validation=checks,endpointHost=endpoint.split("/")[2])
                with tempfile.NamedTemporaryFile(dir=directory) as temp:
                    temp.write(json.dumps(receipt,sort_keys=True).encode())
                    temp.flush()
                    os.fsync(temp.fileno())
                    os.link(temp.name, receipt_path)
                    _fsync_dir(directory)
                duplicate = False
            return dict(status="STORED",cardSha256=digest,duplicate=duplicate,
                revision=revision,nonce=receipt["nonce"],receipt=str(receipt_path),mirror=str(path),validation=checks)
    except Exception as exc:
        alert_info = {}
        try:
            if outbox_dir:
                event = enqueue(outbox_dir, "BACKUP_DELIVERY_FAILED", str(exc)[:500],
                                {"errorType": type(exc).__name__, "mode": mode,
                                 "revision": revision if isinstance(revision, str) else None}, now=now)
                alert_info["event"] = event["id"]
                if webhook:
                    alert_info["flush"] = flush(outbox_dir, webhook, attempts=alert_attempts,
                                                opener=opener, sleep=sleep)
        except Exception as alert_exc:
            alert_info["error"] = type(alert_exc).__name__ + ": " + str(alert_exc)
        if isinstance(exc, DeliveryError):
            exc.alert = alert_info
            raise
        raise DeliveryError(type(exc).__name__ + ": " + str(exc), alert=alert_info) from exc


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--board", type=Path, required=True)
    parser.add_argument("--history", type=Path, required=True)
    parser.add_argument("--mode", choices=("preview", "stage"), default="stage")
    parser.add_argument("--endpoint", default=os.environ.get("NFL33_ENDPOINT", ""))
    parser.add_argument("--revision", default=os.environ.get("NFL33_REVISION", ""))
    parser.add_argument("--key-env", default="STAGING_HMAC")
    parser.add_argument("--mirror", type=Path, default=os.environ.get("FORECASTEDGE_ARCHIVE_MIRROR", ""))
    parser.add_argument("--outbox", type=Path, default=os.environ.get("FORECASTEDGE_ALERT_OUTBOX", ""))
    parser.add_argument("--webhook", default=os.environ.get("FORECASTEDGE_BACKUP_WEBHOOK")
                        or os.environ.get("FORECASTEDGE_ALERT_WEBHOOK", ""))
    parser.add_argument("--config", type=Path)
    parser.add_argument("--now")
    parser.add_argument("--nonce")
    args = parser.parse_args(argv)
    key = os.environ.get(args.key_env, "")
    if not args.mirror:
        print(json.dumps({"status": "FAILED", "error": "Mirror directory is required"}))
        return 2
    try:
        board = json.loads(args.board.read_text())
        history_bytes = args.history.read_bytes()
        result = deliver(args.endpoint, key, board, history_bytes, args.mode, args.revision,
                         args.mirror, args.outbox or None, webhook=args.webhook or None,
                         now=parse_time(args.now) if args.now else None,
                         config=load_config(args.config), nonce=args.nonce)
    except Exception as exc:
        alert = getattr(exc, "alert", {})
        print(json.dumps({"status": "FAILED", "error": str(exc), "alert": alert}, sort_keys=True))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
