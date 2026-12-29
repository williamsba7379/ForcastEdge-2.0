"""Independent backup v2 gate; isolated research implementation, no live authority configured.

The producer/write token is not evidence. Separate trusted authorities attest pre-freeze
slate/history, the official frozen card, and recipient delivery. Never upgrade review bytes.
"""
import base64
import datetime as dt
import hashlib
import hmac
import io
import json
import re
import sqlite3
import tarfile
from contextlib import closing

from nfl_wednesday_delivery import ET, MODELS, slot_times, stamp, validate_archive

MAX_CARD = 2 * 1024 * 1024
MAX_ARCHIVE = 16 * 1024 * 1024
MAX_UNCOMPRESSED = 64 * 1024 * 1024
HEX = re.compile(r"^[0-9a-f]{64}$")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


def digest(value):
    return hashlib.sha256(value).hexdigest()


def exact_json(raw):
    def pairs(items):
        out = {}
        for key, value in items:
            if key in out:
                raise ValueError("duplicate JSON key")
            out[key] = value
        return out
    def invalid(value):
        raise ValueError("nonfinite JSON")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)


def b64(value, max_size):
    if not isinstance(value, str) or len(value) > 4 * ((max_size + 2) // 3):
        raise ValueError("encoded size")
    result = base64.b64decode(value, validate=True)
    if not result or len(result) > max_size:
        raise ValueError("decoded size")
    return result


def require(condition, message):
    if not condition:
        raise ValueError(message)


def scoped_reference(value):
    return isinstance(value, str) and 0 < len(value) <= 512 and bool(value.strip())


class Authorities:
    def __init__(self, slate_key, freeze_key, recipient_key, recipient, route):
        keys = (slate_key, freeze_key, recipient_key)
        require(all(isinstance(k, bytes) and len(k) >= 32 for k in keys)
                and len(set(keys)) == 3, "three distinct authority keys required")
        require(scoped_reference(recipient), "configured recipient identifier required")
        self.keys = dict(zip(("PREPARED_SOURCES", "OFFICIAL_FREEZE", "RECIPIENT_DELIVERY"), keys))
        require(scoped_reference(route), "configured exclusive publication route required")
        self.recipient, self.route = recipient, route

    def verify(self, envelope, kind, day):
        require(isinstance(envelope, dict) and set(envelope) == {"claims", "mac"}, "proof envelope")
        claims, mac = envelope["claims"], envelope["mac"]
        require(isinstance(claims, dict) and isinstance(mac, str) and HEX.fullmatch(mac), "proof schema")
        require(claims.get("version") == 1 and claims.get("kind") == kind and
                claims.get("day") == day, "proof scope")
        expected = hmac.new(self.keys[kind], canonical(claims), hashlib.sha256).hexdigest()
        require(hmac.compare_digest(expected, mac), "invalid independent authority proof")
        require(scoped_reference(claims.get("source_ref")), "missing independent source reference")
        return claims


def archive_inputs(blob, times, now):
    require(isinstance(blob, bytes) and 0 < len(blob) <= MAX_ARCHIVE, "archive size")
    # Read only regular, unique members and bound expanded data before legacy validation.
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        entries = {}
        total = 0
        for member in tar:
            require(member.isfile() and member.name not in entries and member.size >= 0,
                    "duplicate or unsafe archive member")
            total += member.size
            require(total <= MAX_UNCOMPRESSED and len(entries) < 64, "archive expansion limit")
            entries[member.name] = tar.extractfile(member).read()
    manifest = exact_json(entries["manifest.json"])
    require(set(entries) == set(manifest["members"]) | {"manifest.json"}, "unmanifested archive member")
    kickoff = validate_archive(blob, times, now)
    schedule = exact_json(entries["inputs/schedule.json"])
    history = exact_json(entries["inputs/history.json"])
    report = exact_json(entries["report.json"])
    projections = exact_json(entries["inputs/projections.json"])
    return kickoff, schedule, history, report, projections, stamp(manifest["evaluatedAt"])


def slate_rows(games):
    result = {}
    for game in games:
        gid = str(game["id"])
        require(gid.isdigit() and gid not in result, "duplicate/invalid slate ID")
        require(isinstance(game["home"], str) and isinstance(game["away"], str) and
                game["home"] and game["away"] and game["home"] != game["away"], "invalid matchup")
        result[gid] = {"id": gid, "date": stamp(game["date"]).astimezone(dt.timezone.utc).isoformat(),
                       "home": game["home"], "away": game["away"]}
    require(bool(result), "empty slate")
    return [result[k] for k in sorted(result)]


def history_rows(history, season, week):
    result = {}
    seen_team_weeks = set()
    for game in history["games"]:
        require(type(game["season"]) is int and game["season"] <= season, "future or invalid history season")
        if game["season"] != season:
            continue
        gid = str(game["id"])
        require(gid.isdigit() and gid not in result, "duplicate/invalid history ID")
        require(type(game["week"]) is int and 1 <= game["week"] < week, "future or invalid historical week")
        require(type(game["awayScore"]) is int and type(game["homeScore"]) is int and
                min(game["awayScore"], game["homeScore"]) >= 0, "invalid historical score")
        require(isinstance(game["home"], str) and isinstance(game["away"], str) and
                game["home"] and game["away"] and game["home"] != game["away"], "invalid history teams")
        team_weeks = {(game["week"],game["home"]),(game["week"],game["away"])}
        require(not (seen_team_weeks & team_weeks), "duplicate historical team/week")
        seen_team_weeks.update(team_weeks)
        result[gid] = {"id": gid, "week": game["week"], "home": game["home"],
                       "away": game["away"], "awayScore": game["awayScore"], "homeScore": game["homeScore"]}
    require(bool(result), "empty current-season historical evidence")
    require({g["week"] for g in result.values()} == set(range(1,week)), "missing historical week")
    return [result[k] for k in sorted(result)]


def normalize_picks(document, expected, key):
    games = document["games"]
    require(slate_rows(games) == slate_rows(expected.values()), "wrong slate in predictions")
    # Existing validation compares original matchup/kickoff strings; normalize timestamps here.
    result = {}
    for g in games:
        require(set(g["models"]) == MODELS, "incomplete four-model coverage")
        values = {}
        for model, row in g["models"].items():
            require(row[key] in (g["home"], g["away"]), "invalid winner")
            if key == "winner":
                require(row["wagerStatus"] == "NO BET", "NO BET violation")
            values[model] = row[key]
        result[str(g["id"])] = values
    return result


def semantic_archive(blob, evidence, authorities, times, now):
    day = times[0].date().isoformat()
    claims = authorities.verify(evidence, "PREPARED_SOURCES", day)
    issued = stamp(claims["issued_at"])
    require(times[10] <= issued <= now < times[0], "pre-freeze evidence time")
    require(claims["archive_sha256"] == digest(blob), "untrusted archive digest")
    kickoff, schedule, history, report, projections, evaluated = archive_inputs(blob, times, now)
    require(evaluated <= issued, "source proof predates archive")
    week, = schedule["weeks"]
    season, w = schedule["season"], week["week"]
    require(type(season) is int and type(w) is int and 1 <= w <= 18 and
            (season, w) == (claims["season"], claims["week"]), "season/week mismatch")
    require((season,w,day)==(2026,17,"2026-12-30"), "only authorised 2026 Week 17 research scope")
    slate = slate_rows(week["games"])
    completed = history_rows(history, season, w)
    # Signed source rows, not self-asserted counts or the producer's embedded slate.
    require(slate == claims["slate"], "independent complete slate mismatch")
    require(completed == claims["completed"], "independent completed history mismatch")
    # The upstream schedule's own completed scores must agree too.
    expected_scores = {g["id"]: {"away": g["awayScore"], "home": g["homeScore"]} for g in completed}
    require(schedule.get("completedScores") == expected_scores, "schedule/history totals mismatch")
    require(not {g["id"] for g in slate} & set(expected_scores), "history and slate overlap")
    # Match known Week 17 reconciliation, scoped to season 2026, not model weights.
    if (season, w) == (2026, 17):
        require(len(slate) == 16 and len(completed) == 240, "Week 17 requires 16 games and 240 finals")
        require(len({g[k] for g in slate for k in ("home", "away")}) == 32, "Week 17 team coverage")
    expected = {str(g["id"]): g for g in week["games"]}
    picks = normalize_picks(report, expected, "winner")
    require(picks == normalize_picks(projections, expected, "winnerPick"), "archive pick mismatch")
    require(now < kickoff, "kickoff closed")
    return kickoff, season, w, slate, picks


def official_card(proof, authorities, day, times, now, blob_digest, season, week, slate, review_picks):
    c = authorities.verify(proof, "OFFICIAL_FREEZE", day)
    issued = stamp(c["issued_at"])
    require(times[0] <= issued <= now < times[30], "official proof time/window")
    require(stamp(c["frozen_at"]) == times[0], "wrong official freeze")
    require(c.get("exclusive_shared_route") is True and c.get("publication_route") == authorities.route
            and c.get("recipient") == authorities.recipient, "shared exclusive recipient route unverified")
    require(c["archive_sha256"] == blob_digest and (c["season"], c["week"]) == (season, week),
            "official proof archive/scope mismatch")
    raw = b64(c["card_b64"], MAX_CARD)
    require(c["card_sha256"] == digest(raw), "official card digest mismatch")
    card = exact_json(raw)
    # Deliberately narrow supported official-card contract. Unsupported source formats stop;
    # a separate authorised official-source verifier must attest the unchanged artifact.
    require(card.get("status") == "OFFICIAL_FROZEN" and card.get("bet") == "NO BET" and
            stamp(card["frozenAt"]) == times[0] and
            (card["season"], card["week"]) == (season, week), "not an authenticated official frozen card")
    expected = {g["id"]: g for g in slate}
    picks = normalize_picks(card, expected, "winner")
    require(picks == review_picks, "official frozen picks differ from review; no substitution")
    return raw


class AuthenticatedPublication:
    """Separate, fail-closed database; never import or auto-adopt legacy receipts."""
    def __init__(self, database, authorities, clock=lambda: dt.datetime.now(dt.timezone.utc)):
        require(isinstance(authorities, Authorities), "trusted authority configuration required")
        self.database, self.authorities, self.clock = database, authorities, clock
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name IN ('archives','receipts')").fetchall()
            require(not old, "legacy publication database forbidden; no auto-adoption")
            db.execute("""CREATE TABLE IF NOT EXISTS authenticated_slots (
              day TEXT PRIMARY KEY, archive BLOB NOT NULL, archive_sha TEXT NOT NULL,
              sealed_at TEXT NOT NULL, kickoff TEXT NOT NULL, prepared BLOB NOT NULL,
              season INTEGER NOT NULL, week INTEGER NOT NULL, slate BLOB NOT NULL, picks BLOB NOT NULL,
              card BLOB, card_sha TEXT, freeze_proof BLOB,
              source TEXT, published_at TEXT, delivery_proof BLOB)""")

    def connect(self):
        db = sqlite3.connect(self.database, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA synchronous=FULL")
        return db

    def row(self, db, day):
        return db.execute("SELECT * FROM authenticated_slots WHERE day=?", (day,)).fetchone()

    def seal(self, blob, evidence=None):
        now = self.clock()
        times = slot_times(now)
        day = times[0].date().isoformat()
        kickoff, year, week, slate, picks = semantic_archive(blob, evidence, self.authorities, times, now)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            r = self.row(db, day)
            if r:
                require(r["archive_sha"] == digest(blob) and r["archive"] == blob,
                        "conflicting existing seal; never overwrite")
                return {"status": "ALREADY_SEALED", "day": day, "sha256": r["archive_sha"]}
            sealed = self.clock()
            require(now <= sealed < min(times[0], kickoff), "late seal")
            db.execute("""INSERT INTO authenticated_slots
                (day,archive,archive_sha,sealed_at,kickoff,prepared,season,week,slate,picks)
                VALUES (?,?,?,?,?,?,?,?,?,?)""", (day, blob, digest(blob), sealed.isoformat(), kickoff.isoformat(),
                canonical(evidence), year, week, canonical(slate), canonical(picks)))
        return {"status": "SEALED", "day": day, "sha256": digest(blob)}

    def validate_sealed(self, row, times):
        require(digest(row["archive"]) == row["archive_sha"], "archive digest mismatch")
        sealed = stamp(row["sealed_at"])
        kickoff, season, week, slate, picks = semantic_archive(row["archive"], exact_json(row["prepared"]),
                self.authorities, times, sealed)
        require((kickoff, season, week, canonical(slate), canonical(picks)) ==
                (stamp(row["kickoff"]), row["season"], row["week"], row["slate"], row["picks"]),
                "stored independent evidence mismatch")
        return kickoff, slate, picks

    def authorize_freeze(self, proof):
        now = self.clock()
        times = slot_times(now)
        day = times[0].date().isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.row(db, day)
            require(row is not None, "no authenticated sealed archive")
            kickoff, slate, picks = self.validate_sealed(row, times)
            require(now < kickoff, "kickoff closed")
            card = official_card(proof, self.authorities, day, times, now, row["archive_sha"],
                                 row["season"], row["week"], slate, picks)
            if row["card"] is not None:
                require(row["card"] == card and row["freeze_proof"] == canonical(proof), "conflicting official freeze")
                return {"status":"ALREADY_AUTHORIZED","day":day,"card_sha256":digest(card)}
            require(self.clock() < min(times[30], kickoff), "authorization window closed")
            db.execute("UPDATE authenticated_slots SET card=?,card_sha=?,freeze_proof=? WHERE day=?",
                       (card, digest(card), canonical(proof), day))
        return {"status":"AUTHORIZED","day":day,"card_sha256":digest(card)}

    def validate_card(self, row, times, slate, picks, now):
        require(row["card"] is not None and row["freeze_proof"] is not None, "official frozen proof missing")
        proof = exact_json(row["freeze_proof"])
        issued = stamp(proof["claims"]["issued_at"])
        require(issued <= now and issued < stamp(row["kickoff"]), "future/late stored official proof")
        card = official_card(proof, self.authorities, row["day"], times, issued, row["archive_sha"],
                             row["season"], row["week"], slate, picks)
        require(card == row["card"] and digest(card) == row["card_sha"], "official frozen card integrity")
        return issued

    def publish(self, source):
        require(source in ("primary", "backup"), "invalid source")
        times = slot_times(self.clock())
        day = times[0].date().isoformat()
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.row(db, day)
            if row is None:
                return {"status":"NO_ARCHIVE","day":day}
            kickoff, slate, picks = self.validate_sealed(row, times)
            now = self.clock()
            deadline = min(times[30], kickoff)
            if row["source"] is not None:
                self.validate_published(row, times, now)
                return {"status":"ALREADY_PUBLISHED","day":day,"source":row["source"]}
            if now >= deadline:
                return {"status":"DEADLINE_MISSED","day":day}
            # Cannot authenticate an 11 AM frozen card before an earlier kickoff.
            if now < times[0] or deadline <= times[0]:
                return {"status":"WAITING","day":day}
            if row["card"] is None:
                return {"status":"OFFICIAL_FREEZE_UNVERIFIED","day":day}
            issued = self.validate_card(row, times, slate, picks, now)
            opening = times[0] if source == "primary" else min(times[7], times[0] + (deadline-times[0])/2)
            now = self.clock()
            if now >= deadline:
                return {"status":"DEADLINE_MISSED","day":day}
            if now < max(opening, issued):
                return {"status":"WAITING","day":day}
            db.execute("UPDATE authenticated_slots SET source=?,published_at=? WHERE day=?",
                       (source, now.isoformat(), day))
        return {"status":"PUBLISHED","day":day,"source":source,"card_sha256":row["card_sha"],
                "published_at":now.isoformat(),"download":f"/frozen-card/{day}",
                "delivery_status":"RECIPIENT_UNVERIFIED"}

    def validate_published(self, row, times, now):
        kickoff, slate, picks = self.validate_sealed(row, times)
        issued = self.validate_card(row, times, slate, picks, now)
        deadline = min(times[30], kickoff)
        require(row["source"] in ("primary","backup"), "invalid stored publisher")
        opening = times[0] if row["source"] == "primary" else min(times[7], times[0]+(deadline-times[0])/2)
        published = stamp(row["published_at"])
        require(max(opening, issued) <= published < deadline and published <= now, "invalid publication timestamp")
        return deadline, published

    def validate_ack(self, row, proof, deadline, published, now):
        c = self.authorities.verify(proof,"RECIPIENT_DELIVERY",row["day"])
        require(c["recipient"] == self.authorities.recipient and c.get("publication_route") == self.authorities.route and c["card_sha256"] == row["card_sha"] and
                c["archive_sha256"] == row["archive_sha"] and c["source"] == row["source"],
                "recipient or delivery identity mismatch")
        issued, delivered = stamp(c["issued_at"]), stamp(c["delivered_at"])
        require(published <= delivered < deadline and delivered <= issued <= now, "late/invalid recipient receipt")
        require(c["status"] == "DELIVERED" and scoped_reference(c["receipt_id"]), "recipient delivery not confirmed")
        return c

    def acknowledge(self, proof):
        day = proof["claims"]["day"]
        cutoff = dt.datetime.combine(dt.date.fromisoformat(day),dt.time(11),ET)
        times = slot_times(cutoff)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = self.row(db, day)
            require(row is not None and row["source"] is not None, "publication absent")
            now = self.clock()
            deadline, published = self.validate_published(row,times,now)
            c = self.validate_ack(row,proof,deadline,published,now)
            if row["delivery_proof"] is not None:
                require(row["delivery_proof"] == canonical(proof), "conflicting delivery receipt")
                return {"status":"ALREADY_ACKNOWLEDGED","day":day}
            db.execute("UPDATE authenticated_slots SET delivery_proof=? WHERE day=?",(canonical(proof),day))
        return {"status":"DELIVERY_VERIFIED","day":day,"receipt_id":c["receipt_id"]}

    def read(self, day, resource="receipt"):
        require(resource in ("receipt","archive","frozen-card"), "unknown resource")
        cutoff = dt.datetime.combine(dt.date.fromisoformat(day),dt.time(11),ET)
        times = slot_times(cutoff)
        with closing(self.connect()) as db:
            row = self.row(db, day)
        if row is None:
            return {"status":"NO_ARCHIVE","day":day}
        self.validate_sealed(row,times)
        if row["source"] is None:
            return {"status":"SEALED","day":day}
        now = self.clock()
        deadline,published=self.validate_published(row,times,now)
        if resource=="archive":
            return row["archive"] # explicitly supplemental review archive, not official card
        if resource=="frozen-card":
            return row["card"]
        result={"status":"ARCHIVE_VERIFIED_RECIPIENT_UNVERIFIED","day":day,"source":row["source"],
                "archive_sha256":row["archive_sha"],"card_sha256":row["card_sha"],
                "published_at":published.isoformat(),"download":f"/frozen-card/{day}",
                "review_archive":f"/archive/{day}"}
        if row["delivery_proof"] is not None:
            c=self.validate_ack(row,exact_json(row["delivery_proof"]),deadline,published,now)
            result.update(status="DELIVERY_VERIFIED",recipient_receipt=c["receipt_id"],delivered_at=c["delivered_at"])
        return result
