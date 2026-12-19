#!/usr/bin/env python3
"""Independent Research 4.8 intake signer: fetch, verify, bind, sign, persist.

Research only. NO BET. This process owns the signing key. It independently
fetches approved HTTPS sources, validates every redirect, publication and
retrieval time, derives the slate and exact canonical model document, verifies
complete coverage, and signs canonical v2 attestations. It never accepts a
caller-supplied digest or document as a signing request.
"""
from __future__ import annotations

import argparse
import datetime as dt
import email.utils
import html as html_lib
import json
import os
import re
import signal
import socket
import stat
import sys
import tempfile
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

PKG = Path(__file__).resolve().parent
BASE45 = PKG.parent / "unified-nfl-4.5"
BASE47 = PKG.parent / "unified-nfl-4.7"
for _p in (str(BASE45), str(BASE47), str(PKG)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from archive_base import ArchiveError, canonical_json, iso_us, parse_utc, sha256_bytes, sha256_text  # noqa: E402
import evidence as evidence45  # noqa: E402
import model_b_research2_fetch as fetch2  # noqa: E402
import worker as worker45  # noqa: E402
from source_auth import SourceAuthenticator  # noqa: E402
from pins import verify_runtime_pins  # noqa: E402
import attestation as att48  # noqa: E402
from attestation import SigningKeyCustody, assert_key_independent  # noqa: E402
import prefreeze48  # noqa: E402
from audit_evidence import find_forbidden_keys  # noqa: E402

UTC = dt.timezone.utc
REDIRECT_STATUSES = {301, 302, 303, 307, 308}
SIGNER_FORBIDDEN_ENV = (
    "RESEARCH45_WORKER_KEY", "RESEARCH45_PUBLISHER_KEY",
    "RESEARCH45_ENQUEUER_KEY", "RESEARCH42_WORKER_HMAC",
)
TEAM_ALIASES = {
    "ARI": ("ari", "arizona cardinals", "cardinals"),
    "ATL": ("atl", "atlanta falcons", "falcons"),
    "BAL": ("bal", "baltimore ravens", "ravens"),
    "BUF": ("buf", "buffalo bills", "bills"),
    "CAR": ("car", "carolina panthers", "panthers"),
    "CHI": ("chi", "chicago bears", "bears"),
    "CIN": ("cin", "cincinnati bengals", "bengals"),
    "CLE": ("cle", "cleveland browns", "browns"),
    "DAL": ("dal", "dallas cowboys", "cowboys"),
    "DEN": ("den", "denver broncos", "broncos"),
    "DET": ("det", "detroit lions", "lions"),
    "GB": ("gb", "green bay packers", "packers"),
    "HOU": ("hou", "houston texans", "texans"),
    "IND": ("ind", "indianapolis colts", "colts"),
    "JAX": ("jax", "jacksonville jaguars", "jaguars", "jags"),
    "KC": ("kc", "kansas city chiefs", "chiefs"),
    "LA": ("la", "los angeles rams", "rams"),
    "LAC": ("lac", "los angeles chargers", "chargers"),
    "LV": ("lv", "las vegas raiders", "raiders"),
    "MIA": ("mia", "miami dolphins", "dolphins"),
    "MIN": ("min", "minnesota vikings", "vikings"),
    "NE": ("ne", "new england patriots", "patriots"),
    "NO": ("no", "new orleans saints", "saints"),
    "NYG": ("nyg", "new york giants", "giants"),
    "NYJ": ("nyj", "new york jets", "jets"),
    "PHI": ("phi", "philadelphia eagles", "eagles"),
    "PIT": ("pit", "pittsburgh steelers", "steelers"),
    "SEA": ("sea", "seattle seahawks", "seahawks"),
    "SF": ("sf", "san francisco 49ers", "49ers"),
    "TB": ("tb", "tampa bay buccaneers", "buccaneers", "bucs"),
    "TEN": ("ten", "tennessee titans", "titans"),
    "WAS": ("was", "washington commanders", "commanders"),
}
STATUS_PHRASES = {
    "concussion_protocol": ("concussion protocol", "in concussion protocol", "concussion"),
    "injury_dnp": ("did not practice", "didn t practice", "did not participate",
                   "didn t participate", "dnp", "non participant"),
    "questionable": ("questionable",),
    "doubtful": ("doubtful",),
    "out": ("ruled out", "out for", "out against", "out sunday", "out saturday",
            "out monday", "out thursday", "listed out", "listed as out", "inactive",
            "will not play", "won t play", "will miss", "is out"),
    "cleared": ("cleared", "cleared to play", "full participant", "no injury designation",
                "removed from injury report"),
    "confirmed_starter": ("confirmed starter", "will start", "named starter",
                          "starting quarterback", "is the starter", "will be the starter"),
    "conditional_backup": ("conditional backup", "backup quarterback", "will back up",
                           "backup", "second string", "no 2 quarterback"),
    "healthy_verified": ("healthy", "no injury", "full practice", "full participant",
                         "not listed on the injury report"),
}
STATUS_CONTRADICTIONS = {
    "concussion_protocol": ("cleared concussion protocol", "out of concussion protocol",
                            "cleared the concussion protocol"),
}
_NEGATIONS = {"not", "no", "never", "without", "isn", "isnt", "wasn", "wasnt",
              "aren", "arent", "weren", "werent", "denies", "denied"}
_HIDDEN_OPEN_RE = re.compile(
    r"(?is)<(script|style|noscript|template|svg)\b(?:[^>\"']|\"[^\"]*\"|'[^']*')*>"
)
_HEAD_RE = re.compile(r"(?is)<head\b[^>]*>.*?</head\s*>")
_TAG_RE = re.compile(r"(?s)<[^>]+>")
_BLOCK_TAG_RE = re.compile(
    r"(?is)</?(?:p|div|li|ul|ol|tr|td|th|table|thead|tbody|tfoot|section|article|"
    r"aside|header|footer|h[1-6]|br|blockquote|figure|figcaption|main|nav)\b[^>]*>"
)
_CLAUSE_SPLIT_RE = re.compile(
    r"(?is)\s*(?:[;!?]+|\.(?=\s|$)|,\s*(?:and|while|but|however|whereas|yet|so)\b|"
    r"\b(?:while|whereas|but|however|although|though)\b)"
)
_GAME_ID_RE = re.compile(r"^(\d{4})_(\d{1,2})_([A-Za-z0-9]+)_([A-Za-z0-9]+)$")
_YEAR_RE = re.compile(r"^(?:19|20)\d{2}$")


def _tokens(value: Any) -> List[str]:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return [token for token in text.split() if token]


def _cased_tokens(value: Any) -> List[Tuple[str, str]]:
    """Return tokens aligned with _tokens(), preserving original casing."""
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.replace("&", " and ")
    return [(raw.casefold(), raw) for raw in re.findall(r"[A-Za-z0-9]+", text)]


_NON_PLAYER_TEXT = (
    "week weeks game games season seasons sunday saturday monday tuesday wednesday thursday friday "
    "january february march april may june july august september october november december "
    "coach coaches head said says reported report practice injury injuries status update news "
    "team teams club sources source official nfl football sports player players "
    "quarterback qb running back receiver wide tight end linebacker cornerback defensive offensive "
    "limited full participant designation list listed start starter backup"
)
_NON_PLAYER_NAME_TOKENS = frozenset(_tokens(_NON_PLAYER_TEXT)) | frozenset({
    "the", "a", "an", "he", "his", "him", "they", "their", "is", "was", "are", "were",
})
for _aliases in TEAM_ALIASES.values():
    for _alias in _aliases:
        _NON_PLAYER_NAME_TOKENS = _NON_PLAYER_NAME_TOKENS | frozenset(_tokens(_alias))
for _phrases in STATUS_PHRASES.values():
    for _phrase in _phrases:
        _NON_PLAYER_NAME_TOKENS = _NON_PLAYER_NAME_TOKENS | frozenset(_tokens(_phrase))
for _phrases in STATUS_CONTRADICTIONS.values():
    for _phrase in _phrases:
        _NON_PLAYER_NAME_TOKENS = _NON_PLAYER_NAME_TOKENS | frozenset(_tokens(_phrase))
_NON_PLAYER_NAME_TOKENS = frozenset(_NON_PLAYER_NAME_TOKENS)


def _strip_html_comments(text: str) -> str:
    out: List[str] = []
    pos = 0
    while True:
        start = text.find("<!--", pos)
        if start < 0:
            out.append(text[pos:])
            break
        out.append(text[pos:start])
        out.append(" ")
        end = text.find("-->", start + 4)
        if end < 0:
            break
        pos = end + 3
    return "".join(out)


def _strip_hidden_html(text: str) -> str:
    """Remove hidden elements and their content, including unclosed elements."""
    out: List[str] = []
    pos = 0
    while True:
        match = _HIDDEN_OPEN_RE.search(text, pos)
        if not match:
            out.append(text[pos:])
            break
        out.append(text[pos:match.start()])
        out.append(" ")
        close = re.compile(r"(?is)</" + re.escape(match.group(1)) + r"\s*>").search(
            text, match.end()
        )
        if close is None:
            break
        pos = close.end()
    return "".join(out)


def _visible_html_blocks(raw_html: Any) -> str:
    text = str(raw_html or "")
    text = _strip_html_comments(text)
    text = _strip_hidden_html(text)
    body = re.search(r"(?is)<body\b[^>]*>(.*?)(?:</body\s*>|$)", text)
    if body:
        text = body.group(1)
    else:
        text = _HEAD_RE.sub(" ", text)
    text = _BLOCK_TAG_RE.sub("\n", text)
    text = _TAG_RE.sub(" ", text)
    return html_lib.unescape(html_lib.unescape(text))


def visible_html_text(raw_html: Any) -> str:
    """Return only rendered page text; discard scripts, styles, head and tags."""
    return " ".join(_visible_html_blocks(raw_html).split())


def visible_html_segments(raw_html: Any) -> List[str]:
    """Split visible text into sentences/clauses for local attribution."""
    blocks: List[str] = []
    for line in _visible_html_blocks(raw_html).replace("\xa0", " ").splitlines():
        for clause in _CLAUSE_SPLIT_RE.split(line):
            normalized = " ".join(clause.split())
            if normalized:
                blocks.append(normalized)
    return blocks


def _phrase_spans(tokens: Sequence[str], phrase: Any, *,
                  reject_next: Optional[Sequence[str]] = None,
                  reject_prev: Optional[Sequence[str]] = None) -> List[Tuple[int, int]]:
    needle = _tokens(phrase)
    if not needle:
        return []
    size = len(needle)
    next_bad = set(reject_next or ())
    prev_bad = set(reject_prev or ())
    spans: List[Tuple[int, int]] = []
    for index in range(0, len(tokens) - size + 1):
        if list(tokens[index:index + size]) != needle:
            continue
        before = tokens[max(0, index - 3):index]
        if any(word in _NEGATIONS for word in before):
            continue
        if index + size < len(tokens) and tokens[index + size] in next_bad:
            continue
        if index > 0 and tokens[index - 1] in prev_bad:
            continue
        spans.append((index, index + size))
    return spans


def _phrase_occurs(tokens: Sequence[str], phrase: Any, *,
                   reject_next: Optional[Sequence[str]] = None,
                   reject_prev: Optional[Sequence[str]] = None) -> bool:
    return bool(_phrase_spans(tokens, phrase, reject_next=reject_next, reject_prev=reject_prev))


def _team_supported(tokens: Sequence[str], team: Any) -> Tuple[bool, Optional[str]]:
    claim = str(team or "").strip()
    aliases = list(TEAM_ALIASES.get(claim.upper(), ()))
    if claim:
        aliases.insert(0, claim)
    for alias in aliases:
        if _phrase_occurs(tokens, alias):
            return True, " ".join(_tokens(alias))
    return False, None


def _status_spans(tokens: Sequence[str], status: Any) -> List[Tuple[int, int, str]]:
    status_key = str(status or "").strip()
    if not status_key:
        return []
    for phrase in STATUS_CONTRADICTIONS.get(status_key, ()):
        if _phrase_occurs(tokens, phrase):
            return []
    spans: List[Tuple[int, int, str]] = []
    for phrase in STATUS_PHRASES.get(status_key, (status_key,)):
        if status_key == "out" and _tokens(phrase) == ["out"]:
            for start, end in _phrase_spans(tokens, phrase, reject_next=("of",)):
                spans.append((start, end, "out"))
            continue
        for start, end in _phrase_spans(tokens, phrase):
            spans.append((start, end, " ".join(_tokens(phrase))))
    if _tokens(status_key) == ["out"]:
        for start, end in _phrase_spans(tokens, "out", reject_next=("of",)):
            spans.append((start, end, "out"))
    unique: List[Tuple[int, int, str]] = []
    seen = set()
    for start, end, evidence in sorted(spans):
        key = (start, end, evidence)
        if key not in seen:
            seen.add(key)
            unique.append(key)
    return unique


def _has_distinct_proper_name(cased_slice: Sequence[Tuple[str, str]],
                              claimed_tokens: Sequence[str]) -> bool:
    """True when another capitalized person/name token sits near the status."""
    claimed = set(claimed_tokens)
    for lower, original in cased_slice:
        if lower in claimed or lower in _NON_PLAYER_NAME_TOKENS:
            continue
        if not original or not original[0].isupper() or not any(ch.isalpha() for ch in original):
            continue
        return True
    return False


def _player_status_evidence(cased_tokens: Sequence[Tuple[str, str]],
                            claimed_tokens: Sequence[str],
                            player_spans: Sequence[Tuple[int, int]],
                            status_spans: Sequence[Tuple[int, int, str]]) -> Optional[str]:
    """Require status to follow the claimed player with no distinct player name between."""
    for p_start, p_end in player_spans:
        for s_start, s_end, evidence in status_spans:
            if not (s_start >= p_end and s_start - p_end <= 8):
                continue
            between = cased_tokens[p_end:s_start]
            if _has_distinct_proper_name(between, claimed_tokens):
                continue
            return evidence
    return None


def _status_supported(tokens: Sequence[str], status: Any) -> Tuple[bool, Optional[str]]:
    spans = _status_spans(tokens, status)
    if not spans:
        return False, None
    return True, spans[0][2]


def _game_supported(tokens: Sequence[str], game: Any) -> Tuple[bool, Optional[str]]:
    """Require current-game evidence and reject previous/other-game attribution."""
    claim = str(game or "").strip()
    match = _GAME_ID_RE.match(claim)
    if not match:
        return False, None
    season = int(match.group(1))
    week = int(match.group(2))
    teams = (match.group(3).upper(), match.group(4).upper())
    season_token = str(season)
    if season_token not in tokens:
        return False, None
    for token in tokens:
        if _YEAR_RE.match(token) and token != season_token:
            return False, None
    for marker in ("last week", "previous week", "prior week", "week before",
                   "last game", "previous game", "prior game"):
        if _phrase_occurs(tokens, marker):
            return False, None
    for index, token in enumerate(tokens[:-1]):
        if token in ("week", "wk") and tokens[index + 1].isdigit():
            if int(tokens[index + 1]) != week:
                return False, None
    week_ok = _phrase_occurs(tokens, f"week {week}") or _phrase_occurs(tokens, f"wk {week}")
    if not week_ok:
        week_ok = any(token in (f"week{week}", f"wk{week}") for token in tokens)
    if not week_ok:
        return False, None
    for team in teams:
        supported, _ = _team_supported(tokens, team)
        if not supported:
            return False, None
    return True, f"{season} season; week {week}; " + "; ".join(t.lower() for t in teams)


def verify_official_content(record: Mapping[str, Any]) -> Dict[str, Any]:
    """Verify one visible segment attributes player, team, status and game."""
    claimed_tokens = _tokens(record.get("player"))
    player_claim = " ".join(claimed_tokens)
    evaluated: List[Dict[str, Any]] = []
    for segment in visible_html_segments(record.get("raw_text")):
        tokens = _tokens(segment)
        cased = _cased_tokens(segment)
        if len(cased) != len(tokens):
            cased = [(token, token) for token in tokens]
        player_spans = _phrase_spans(tokens, player_claim) if player_claim else []
        player_ok = bool(player_spans)
        team_ok, team_match = _team_supported(tokens, record.get("team"))
        status_spans = _status_spans(tokens, record.get("status"))
        linked_evidence = _player_status_evidence(cased, claimed_tokens, player_spans, status_spans)
        status_present = bool(status_spans)
        status_linked = linked_evidence is not None
        status_match = linked_evidence or (status_spans[0][2] if status_spans else None)
        game_ok, game_match = _game_supported(tokens, record.get("game"))
        evaluated.append({
            "player": player_ok, "team": team_ok, "status": status_present,
            "status_linked": status_linked, "game": game_ok,
            "team_evidence": team_match, "status_evidence": status_match,
            "game_evidence": game_match,
        })
    full = next((item for item in evaluated if all(
        item[key] for key in ("player", "team", "status", "game")
    ) and item["status_linked"]), None)
    if full is not None:
        chosen = full
    else:
        status_pool = [item for item in evaluated if item["status"]]
        player_pool = [item for item in evaluated if item["player"]]
        pool = status_pool or player_pool or evaluated
        chosen = max(pool, key=lambda item: sum(
            bool(item[key]) for key in ("player", "team", "status", "game")
        )) if pool else None
    player_ok = bool(chosen and chosen["player"])
    team_ok = bool(chosen and chosen["team"])
    status_ok = bool(chosen and chosen["status"] and chosen["status_linked"])
    game_ok = bool(chosen and chosen["game"])
    missing = []
    if not player_ok:
        missing.append("player")
    if not team_ok:
        missing.append("team")
    if not status_ok:
        missing.append("status")
    if not game_ok:
        missing.append("game")
    verified = not missing
    return {
        "verified": verified,
        "code": "OFFICIAL_CONTENT_VERIFIED" if verified else "OFFICIAL_CONTENT_MISMATCH",
        "player_supported": player_ok,
        "team_supported": team_ok,
        "status_supported": status_ok,
        "game_supported": game_ok,
        "team_evidence": chosen.get("team_evidence") if chosen else None,
        "status_evidence": chosen.get("status_evidence") if chosen else None,
        "game_evidence": chosen.get("game_evidence") if chosen else None,
        "attribution": "single_segment",
        "missing": missing,
    }


@dataclass(frozen=True)
class FetchedResource:
    data: bytes
    final_url: str
    redirect_chain: List[Dict[str, str]]
    sha256: str
    retrieved_at: str
    published_at: Optional[str] = None


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _default_transport(url: str, timeout: int = 30):
    request = urllib.request.Request(
        url, headers={"User-Agent": "ForecastEdge-Research48-IndependentSigner/1.0"},
    )
    opener = urllib.request.build_opener(_NoRedirectHandler())
    try:
        with opener.open(request, timeout=timeout) as response:
            data = response.read()
            return SimpleNamespace(status=getattr(response, "status", 200), headers=response.headers, body=data)
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read()
        except Exception:
            body = b""
        return SimpleNamespace(status=exc.code, headers=exc.headers, body=body)


class StrictHttpsFetcher:
    """HTTPS-only approved-source fetcher that validates every redirect hop."""

    def __init__(self, authenticator: Optional[SourceAuthenticator] = None, *,
                 transport: Optional[Callable[..., Any]] = None,
                 timeout: int = 30, max_redirects: int = 5,
                 max_bytes: int = 25_000_000,
                 clock: Optional[Callable[[], dt.datetime]] = None):
        self.authenticator = authenticator or SourceAuthenticator()
        self._transport = transport or _default_transport
        self.timeout = int(timeout)
        self.max_redirects = int(max_redirects)
        self.max_bytes = int(max_bytes)
        self._clock = clock or (lambda: dt.datetime.now(UTC))

    def _validate_url(self, url: str) -> None:
        parsed = urllib.parse.urlsplit(str(url))
        if (parsed.scheme or "").lower() != "https":
            raise ArchiveError("SOURCE_URL_INSECURE", "independent fetch requires https")
        if parsed.username or parsed.password:
            raise ArchiveError("SOURCE_URL_CREDENTIALS", "URL userinfo is not allowed")
        self.authenticator._match_source(str(url))

    @staticmethod
    def _headers_get(headers: Any, name: str) -> Optional[str]:
        if headers is None:
            return None
        if isinstance(headers, dict):
            for key, value in headers.items():
                if str(key).lower() == name.lower():
                    return str(value)
            return None
        try:
            value = headers.get(name)
            if value is not None:
                return str(value)
        except Exception:
            pass
        try:
            for key, value in headers.items():
                if str(key).lower() == name.lower():
                    return str(value)
        except Exception:
            pass
        return None

    def _send(self, url: str):
        transport = self._transport
        try:
            response = transport(url, timeout=self.timeout)
        except TypeError:
            response = transport(url)
        if isinstance(response, tuple):
            if len(response) != 3 or not isinstance(response[0], int):
                raise ArchiveError("SOURCE_TRANSPORT_INVALID", "transport tuple must be (status, headers, body)")
            status, headers, body = response
        else:
            status = getattr(response, "status", None)
            if status is None and hasattr(response, "getcode"):
                status = response.getcode()
            headers = getattr(response, "headers", None)
            if hasattr(response, "body"):
                body = response.body
            elif hasattr(response, "data"):
                body = response.data
            elif hasattr(response, "read"):
                body = response.read()
            else:
                raise ArchiveError("SOURCE_TRANSPORT_INVALID", "transport response has no body")
        if isinstance(body, str):
            body = body.encode("utf-8")
        if not isinstance(body, (bytes, bytearray)):
            raise ArchiveError("SOURCE_TRANSPORT_INVALID", "transport body must be bytes")
        if len(body) > self.max_bytes:
            raise ArchiveError("SOURCE_TOO_LARGE", f"response exceeds {self.max_bytes} bytes")
        return int(status or 0), headers, bytes(body)

    def get(self, url: str) -> FetchedResource:
        current = str(url)
        self._validate_url(current)
        seen = {current}
        chain: List[Dict[str, str]] = []
        for _hop in range(self.max_redirects + 1):
            started = time.monotonic()
            status, headers, data = self._send(current)
            elapsed = time.monotonic() - started
            if status in REDIRECT_STATUSES:
                location = self._headers_get(headers, "Location")
                if not location:
                    raise ArchiveError("SOURCE_REDIRECT_INVALID", "redirect missing Location")
                next_url = urllib.parse.urljoin(current, location)
                if next_url in seen:
                    raise ArchiveError("SOURCE_REDIRECT_LOOP", "redirect loop detected")
                # Every hop must remain approved HTTPS with no userinfo.
                self._validate_url(next_url)
                chain.append({"from": current, "to": next_url, "status": str(status)})
                seen.add(next_url)
                current = next_url
                if len(chain) > self.max_redirects:
                    raise ArchiveError("SOURCE_REDIRECT_LIMIT", "too many redirects")
                continue
            if status != 200:
                raise ArchiveError("SOURCE_HTTP_ERROR", f"HTTP {status} for approved source")
            retrieved = parse_utc(self._clock())
            published_at = None
            last_modified = self._headers_get(headers, "Last-Modified")
            if last_modified:
                try:
                    parsed_pub = email.utils.parsedate_to_datetime(last_modified)
                    if parsed_pub is None:
                        raise ValueError("missing date")
                    if parsed_pub.tzinfo is None:
                        parsed_pub = parsed_pub.replace(tzinfo=UTC)
                    published_at = iso_us(parsed_pub.astimezone(UTC))
                except Exception:
                    raise ArchiveError("SOURCE_TIMESTAMP_INVALID", "invalid Last-Modified header") from None
                if parse_utc(published_at) > retrieved:
                    raise ArchiveError("SOURCE_TIMESTAMP_INVALID", "source publication timestamp is in the future")
            return FetchedResource(
                data=data, final_url=current, redirect_chain=chain,
                sha256=sha256_bytes(data), retrieved_at=iso_us(retrieved),
                published_at=published_at,
            )
        raise ArchiveError("SOURCE_REDIRECT_LIMIT", "too many redirects")


def _nflverse_urls() -> Dict[str, tuple]:
    urls: Dict[str, tuple] = {
        "games.csv.gz": ("schedules", fetch2.RELEASE + "schedules/games.csv.gz"),
        "injuries_2023.csv.gz": ("injuries", fetch2.RELEASE + "injuries/injuries_2023.csv.gz"),
    }
    for year in range(2023, 2027):
        urls[f"stats_team_week_{year}.csv.gz"] = (
            "stats_team", fetch2.RELEASE + f"stats_team/stats_team_week_{year}.csv.gz")
        urls[f"stats_player_week_{year}.csv.gz"] = (
            "stats_player", fetch2.RELEASE + f"stats_player/stats_player_week_{year}.csv.gz")
        urls[f"snap_counts_{year}.csv.gz"] = (
            "snap_counts", fetch2.RELEASE + f"snap_counts/snap_counts_{year}.csv.gz")
        if year > 2023:
            urls[f"injuries_{year}.csv.gz"] = (
                "injuries", fetch2.RELEASE + f"injuries/injuries_{year}.csv.gz")
    return urls


class IndependentSigner48:
    """Acquisition and signing service with separate key custody."""

    def __init__(self, custody: SigningKeyCustody, fetcher: StrictHttpsFetcher, *,
                 clock: Optional[Callable[[], dt.datetime]] = None,
                 snapshot_builder: Optional[Callable[..., Dict[str, Any]]] = None,
                 expected_slate_fn: Optional[Callable[[Mapping[str, Any], Path], Sequence[Any]]] = None,
                 rehearsal_mode: bool = False, staging_mode: bool = False,
                 work_root: Optional[Path | str] = None,
                 cache_root: Optional[Path | str] = None,
                 env: Optional[Mapping[str, str]] = None):
        if not isinstance(custody, SigningKeyCustody):
            raise ArchiveError("SIGNER_KEY_REQUIRED", "SigningKeyCustody required")
        assert_key_independent(custody._key, env=env if env is not None else os.environ)
        self.custody = custody
        self.attestor = custody.attestor()
        self.fetcher = fetcher
        self.authenticator = fetcher.authenticator
        self._clock = clock or (lambda: dt.datetime.now(UTC))
        self.snapshot_builder = snapshot_builder
        self.expected_slate_fn = expected_slate_fn
        self.rehearsal_mode = bool(rehearsal_mode)
        self.staging_mode = bool(staging_mode)
        self._explicit_work_root = Path(work_root) if work_root is not None else None
        self._explicit_cache_root = Path(cache_root) if cache_root is not None else None

    def clock(self) -> dt.datetime:
        return parse_utc(self._clock())

    def _download_nflverse(self, cache_dir: Path, now: dt.datetime) -> Dict[str, Any]:
        cache_dir.mkdir(parents=True, exist_ok=True)
        retrieved_at = iso_us(now)
        manifest: Dict[str, Any] = {
            "generated_at_utc": retrieved_at,
            "retrieved_at_utc": retrieved_at,
            "note": "Independently fetched raw free nflverse-data inputs by Research 4.8 signer.",
            "files": [],
        }
        for name, (tag, url) in _nflverse_urls().items():
            resource = self.fetcher.get(url)
            if len(resource.data) <= 0:
                raise ArchiveError("EVIDENCE_MISSING", f"empty nflverse file {name}")
            (cache_dir / name).write_bytes(resource.data)
            manifest["files"].append({
                "name": name, "tag": tag, "url": url,
                "bytes": len(resource.data), "sha256": sha256_bytes(resource.data),
                "github_asset_id": None,
                "github_asset_updated_at_utc": resource.published_at,
                "published_digest": None, "digest_match": None,
                "published_size_match": None,
                "redirect_chain": list(resource.redirect_chain),
                "final_url": resource.final_url,
            })
        (cache_dir / "input_manifest.json").write_text(
            json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8",
        )
        verified = evidence45.verify_nflverse_cache_manifest(cache_dir)
        return verified

    def _derive_expected_slate(self, job: Mapping[str, Any], cache_dir: Path) -> List[Dict[str, Any]]:
        if self.expected_slate_fn is not None:
            raw = self.expected_slate_fn(job, cache_dir)
        else:
            games = evidence45.r21.load_research_games(cache_dir)
            raw = [
                {"game_id": g.get("game_id"), "kickoff": g.get("date")}
                for g in games
                if int(g.get("season", -1)) == int(job["season"])
                and int(g.get("week", -1)) == int(job["week"])
            ]
        entries: List[Dict[str, Any]] = []
        for item in raw or []:
            if isinstance(item, str):
                entries.append({"game_id": item})
            elif isinstance(item, Mapping):
                gid = item.get("game_id") or item.get("id")
                entry = {"game_id": str(gid or "")}
                if item.get("kickoff") or item.get("date"):
                    entry["kickoff"] = iso_us(parse_utc(item.get("kickoff") or item.get("date")))
                entries.append(entry)
            else:
                raise ArchiveError("SLATE_INVALID", "expected slate entries invalid")
        if not entries:
            raise ArchiveError("SLATE_EMPTY", "independent slate has no games")
        ids = [e["game_id"] for e in entries]
        if any(not gid for gid in ids) or len(ids) != len(set(ids)):
            raise ArchiveError("SLATE_INVALID", "independent slate has duplicate or missing game ids")
        entries.sort(key=lambda e: e["game_id"])
        return entries

    def _validate_expected_slate(self, spec: Mapping[str, Any], expected: Sequence[Mapping[str, Any]],
                                 job: Mapping[str, Any]) -> List[Dict[str, Any]]:
        job_slate = spec.get("slate")
        if not isinstance(job_slate, list) or not job_slate:
            raise ArchiveError("SLATE_INVALID", "job spec slate required")
        by_id: Dict[str, Mapping[str, Any]] = {}
        for entry in job_slate:
            if not isinstance(entry, Mapping) or not entry.get("game_id"):
                raise ArchiveError("SLATE_INVALID", "job slate entry invalid")
            gid = str(entry["game_id"])
            if gid in by_id:
                raise ArchiveError("SLATE_DUPLICATE_GAME", "job slate contains duplicate games")
            by_id[gid] = entry
        expected_ids = sorted(str(e["game_id"]) for e in expected)
        if sorted(by_id.keys()) != expected_ids:
            raise ArchiveError(
                "SLATE_COVERAGE_MISMATCH",
                f"job slate differs from independently derived slate: missing={sorted(set(expected_ids)-set(by_id))[:5]} "
                f"extra={sorted(set(by_id)-set(expected_ids))[:5]}",
            )
        # Validate job kickoffs against independently derived schedule.
        spec_kicks = [iso_us(parse_utc(k)) for k in spec.get("kickoffs", [])]
        independent_kicks = sorted(
            str(e["kickoff"]) for e in expected if e.get("kickoff")
        )
        if independent_kicks:
            if sorted(spec_kicks) != independent_kicks:
                raise ArchiveError("SLATE_KICKOFF_MISMATCH", "job kickoff list differs from independent slate")
            for entry in expected:
                if entry.get("kickoff"):
                    job_kick = by_id[str(entry["game_id"])].get("kickoff")
                    if job_kick and iso_us(parse_utc(job_kick)) != entry["kickoff"]:
                        raise ArchiveError("SLATE_KICKOFF_MISMATCH", f"{entry['game_id']}: kickoff differs")
        return [
            {"game_id": e["game_id"], **({"kickoff": e["kickoff"]} if e.get("kickoff") else {})}
            for e in expected
        ]

    def _acquire_official(self, sources: Sequence[Mapping[str, Any]], freeze: dt.datetime) -> Dict[str, Any]:
        for source in sources or []:
            url = str(source.get("url") or "")
            self.fetcher._validate_url(url)

        def opener(url: str):
            res = self.fetcher.get(url)
            return res.data, res.final_url

        official = evidence45.acquire_official_sources(
            list(sources or []), freeze, now_fn=self.clock, opener=opener,
        )
        if official.get("errors"):
            first = official["errors"][0]
            raise ArchiveError(str(first.get("code") or "EVIDENCE_FETCH_FAILED"),
                               f"official source failed closed: {str(first.get('detail', ''))[:200]}")
        for record in official.get("records", []) or []:
            # Reject records whose final URL left the approved source manifest.
            self.fetcher._validate_url(str(record.get("final_url") or record.get("source")))
            retrieved = parse_utc(record.get("retrieved_at"))
            if retrieved >= freeze:
                record["verification"] = "REJECTED_LATE"
                record["pre_freeze"] = False
                record["reason"] = "RETRIEVED_AT_OR_AFTER_CUTOFF"
                record["content_verified"] = False
                record["content_verification"] = {"verified": False, "code": "OFFICIAL_CONTENT_NOT_CHECKED"}
            elif record.get("published") and parse_utc(record["published"]) >= freeze:
                record["verification"] = "REJECTED_LATE"
                record["pre_freeze"] = False
                record["reason"] = "PUBLISHED_AT_OR_AFTER_CUTOFF"
                record["content_verified"] = False
                record["content_verification"] = {"verified": False, "code": "OFFICIAL_CONTENT_NOT_CHECKED"}
            elif record.get("verification") != "VERIFIED":
                record["pre_freeze"] = False
                record["content_verified"] = False
                record["content_verification"] = {"verified": False, "code": "OFFICIAL_CONTENT_NOT_CHECKED"}
            else:
                check = verify_official_content(record)
                record["content_verified"] = bool(check["verified"])
                record["content_verification"] = check
                if not check["verified"]:
                    record["verification"] = "REJECTED_UNVERIFIED"
                    record["pre_freeze"] = False
                    record["reason"] = "CONTENT_MISMATCH"
        # Only verified pre-freeze events from content-verified pages.
        official["verified_events"] = [
            e for e in official.get("verified_events", [])
            if any(r.get("verification") == "VERIFIED" and r.get("pre_freeze") is True
                   and r.get("content_verified") is True
                   and r.get("sha256") == e.get("sha256")
                   for r in official.get("records", []))
        ]
        return official

    def acquire(self, job: Mapping[str, Any], *,
                work_root: Optional[Path | str] = None,
                cache_root: Optional[Path | str] = None) -> Dict[str, Any]:
        """Independently fetch and build the canonical job evidence document."""
        job_id = str(job.get("id") or "")
        if not job_id:
            raise ArchiveError("JOB_ID_REQUIRED", "job id required")
        spec = worker45.validate_job_spec(dict(job), self.rehearsal_mode, self.staging_mode)
        evidence_spec = spec.get("evidence") if isinstance(spec.get("evidence"), dict) else {}
        if evidence_spec.get("mode") != "live_free_sources":
            raise ArchiveError("EVIDENCE_INTAKE_REQUIRED", "signer requires live_free_sources evidence")
        freeze = parse_utc(job["freeze_at"])
        deadline = parse_utc(job["deadline_at"])
        now = self.clock()
        if now >= deadline:
            raise ArchiveError("DEADLINE_EXCEEDED", "intake deadline has passed")
        if now >= freeze:
            raise ArchiveError("EVIDENCE_POST_FREEZE", "independent signer must run before freeze_at")
        if evidence_spec.get("staging_only") is True or job.get("slot", "").startswith("u44stage-"):
            raise ArchiveError("EVIDENCE_INTAKE_INVALID", "signer cannot sign staging fixture jobs")
        root_choice = work_root or self._explicit_work_root
        temp_root = None
        if root_choice is None:
            temp_root = tempfile.TemporaryDirectory(prefix="research48-signer-")
            root = Path(temp_root.name)
        else:
            root = Path(root_choice)
        root.mkdir(parents=True, exist_ok=True)
        cache_dir = Path(cache_root or self._explicit_cache_root or (root / "cache"))
        out_dir = root / f"job_{job_id}"
        out_dir.mkdir(parents=True, exist_ok=True)
        try:
            nflverse = self._download_nflverse(cache_dir, now)
            expected = self._validate_expected_slate(
                spec, self._derive_expected_slate(job, cache_dir), job)
            builder = self.snapshot_builder or evidence45.build_live_week_snapshots
            snapshots_path = out_dir / f"week{int(job['week']):02d}_snapshots.json"
            built_doc = builder(
                int(job["season"]), int(job["week"]), cache_dir, snapshots_path,
                now_fn=self.clock,
            )
            document = built_doc.get("document")
            meta = dict(built_doc.get("meta") or {})
            if not isinstance(document, Mapping) or not isinstance(document.get("games"), list):
                raise ArchiveError("SNAPSHOT_DOCUMENT_INVALID", "builder did not return document games")
            try:
                meta_season = int(meta.get("season"))
            except (TypeError, ValueError):
                raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "built season missing or invalid") from None
            if meta_season != int(job["season"]):
                raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "built season differs from job")
            if int(meta.get("week", -1)) != int(job["week"]):
                raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "built week differs from job")
            if iso_us(meta.get("freeze_utc")) != iso_us(freeze):
                raise ArchiveError("EVIDENCE_SCOPE_MISMATCH", "built freeze differs from job")
            # File must deserialize to the exact same canonical document consumed.
            if snapshots_path.is_file():
                try:
                    file_doc = json.loads(snapshots_path.read_text(encoding="utf-8"))
                except Exception:
                    raise ArchiveError("SNAPSHOT_DOCUMENT_INVALID", "snapshot file is not JSON") from None
                if json.loads(canonical_json(file_doc)) != json.loads(canonical_json(dict(document))):
                    raise ArchiveError("SNAPSHOT_DOCUMENT_MISMATCH", "snapshot file differs from built document")
                file_sha = sha256_bytes(snapshots_path.read_bytes())
                meta.setdefault("snapshots_file_sha256", file_sha)
            meta["snapshots_path"] = str(snapshots_path)
            meta["snapshots_sha256"] = att48.document_sha256(document)
            meta["snapshots_bytes"] = len(canonical_json(dict(document)).encode("utf-8"))
            # Independent full-slate coverage and structural checks.
            doc_ids = att48.slate_game_ids(document)
            expected_ids = sorted(str(e["game_id"]) for e in expected)
            if doc_ids != expected_ids:
                raise ArchiveError(
                    "SLATE_COVERAGE_MISMATCH",
                    f"document slate differs from independent slate; missing={sorted(set(expected_ids)-set(doc_ids))[:5]} "
                    f"extra={sorted(set(doc_ids)-set(expected_ids))[:5]}",
                )
            for game in document["games"]:
                gid = str(game.get("game_id"))
                try:
                    game_season = int(game.get("season"))
                except (TypeError, ValueError):
                    raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: season missing or invalid") from None
                if game_season != int(job["season"]):
                    raise ArchiveError("SLATE_SEASON_MISMATCH", f"{gid}: season differs")
                if int(game.get("week", -1)) != int(job["week"]):
                    raise ArchiveError("SLATE_WEEK_MISMATCH", f"{gid}: week differs")
                if find_forbidden_keys(dict(game)):
                    raise ArchiveError("FORBIDDEN_OBJECT_KEY", gid)
                kickoff = parse_utc(game.get("date"))
                if kickoff <= freeze:
                    raise ArchiveError("INVALID_SCHEDULE", f"{gid}: kickoff at/before freeze")
            if self.snapshot_builder is None:
                evidence45.validate_snapshot_document(dict(document), freeze, expected_week=int(job["week"]))
            bound = att48.document_binding(document, dict(job), spec)
            official = self._acquire_official(evidence_spec.get("official_sources") or [], freeze)
            entries = list(nflverse.get("entries", []))
            weather_path = meta.get("weather_path")
            if weather_path and Path(weather_path).is_file() and meta.get("weather_sha256"):
                entries.append({
                    "evidence_key": "weather:week_targets",
                    "source": meta.get("weather_source") or "Open-Meteo Previous Runs API",
                    "url": "https://previous-runs-api.open-meteo.com/v1/forecast",
                    "kind": "WEATHER_ARCHIVE",
                    "retrieved_at": meta.get("acquired_at_utc") or iso_us(now),
                    "published_at": None,
                    "sha256": str(meta["weather_sha256"]),
                    "bytes": int(meta.get("weather_bytes") or Path(weather_path).stat().st_size),
                    "publisher": "Open-Meteo",
                    "metadata": {"weather_games": meta.get("weather_games"), "model": meta.get("weather_model")},
                })
            elif self.snapshot_builder is None:
                raise ArchiveError("WEATHER_MISSING", "live snapshot builder did not produce verified weather input")
            built = {
                "mode": "live_free_sources",
                "document": dict(document),
                "meta": meta,
                "snapshots_sha256": bound["document_sha256"],
                "document_sha256": bound["document_sha256"],
                "document_hash_version": att48.DOCUMENT_HASH_VERSION,
                "document_canonical_text": bound["document_canonical_text"],
                "slate_sha256": bound["slate_sha256"],
                "slate_game_ids": bound["slate_game_ids"],
                "slate_count": bound["slate_count"],
                "expected_slate": expected,
                "engine_revision": prefreeze48.pinned_engine_revision(),
                "source_manifest_sha256": self.authenticator.manifest_sha256,
                "evidence_entries": entries,
                "official": official,
                "injury_triage": built_doc.get("injury_triage"),
                "nflverse_manifest_sha256": nflverse.get("manifest_sha256"),
                "signer_retrieved_at_utc": iso_us(now),
            }
            return built
        finally:
            if temp_root is not None:
                temp_root.cleanup()

    def process_job(self, archive: Any, job: Mapping[str, Any], *,
                    work_root: Optional[Path | str] = None,
                    cache_root: Optional[Path | str] = None) -> Dict[str, Any]:
        """Acquire, sign and persist to the intake archive (must be intake role)."""
        job_id = str(job.get("id") or "")
        backend = getattr(archive, "backend", archive)
        role = getattr(backend, "role", None) or getattr(backend, "worker_role", None)
        if role is not None and att48 and __import__("http_policy48").normalize_role(role) != "bfo_research_intake":
            raise ArchiveError("HTTP_ROLE_FORBIDDEN", "independent signer requires the intake role")
        now = self.clock()
        if now >= parse_utc(job["deadline_at"]):
            raise ArchiveError("DEADLINE_EXCEEDED", "intake deadline has passed")
        if now >= parse_utc(job["freeze_at"]):
            raise ArchiveError("EVIDENCE_POST_FREEZE", "independent signer must run before freeze_at")
        existing = backend.get_prefreeze_bundle(job_id)
        if existing:
            info = prefreeze48.load_persisted_bundle(backend, job_id, attestor_key=self.custody._key)
            return {
                "status": "EVIDENCE_COMMITTED", "committed": int(info["input_count"]),
                "duplicates": int(info["input_count"]), "bundle_sha256": info["bundle_sha256"],
                "document_sha256": info["document_sha256"], "slate_sha256": info["slate_sha256"],
                "prediction_input_sha256": info["prediction_input_sha256"],
                "already_persisted": True, "research_only": True, "wager": "NO BET",
            }
        root_choice = work_root or self._explicit_work_root
        temp_root = None
        if root_choice is None:
            temp_root = tempfile.TemporaryDirectory(prefix="research48-intake-")
            root = Path(temp_root.name)
        else:
            root = Path(root_choice)
        cache = Path(cache_root or self._explicit_cache_root or (root / "cache"))
        try:
            built = self.acquire(job, work_root=root, cache_root=cache)
            return prefreeze48.commit_prospective_bundle(
                backend, dict(job), built, self.authenticator, self.attestor, self.clock,
                cache_dir=cache,
            )
        finally:
            if temp_root is not None:
                temp_root.cleanup()

    def run_once(self, archive: Any, *, lease_seconds: Optional[int] = None,
                 signer_id: str = "research48-signer") -> Dict[str, Any]:
        """Claim one intake job, acquire/sign before freeze, and report the outcome."""
        try:
            verify_runtime_pins()
        except Exception as exc:
            result = {"status": "BLOCKED", "reason": f"PIN_CHECK_FAILED: {str(exc)[:200]}",
                      "bet": "NO BET", "wager": "NO BET", "research_only": True}
            self.last_result = result
            return result
        lease = int(lease_seconds or 60)
        job = archive.claim_job(signer_id, lease)
        if job is None:
            result = {"status": "IDLE", "bet": "NO BET", "wager": "NO BET",
                      "research_only": True, "phase": "intake", "signer_id": signer_id}
            self.last_result = result
            return result
        job_id = str(job["id"])
        now = self.clock()
        if now >= parse_utc(job["deadline_at"]):
            result = {"status": "IDLE", "reason": "DEADLINE_EXCEEDED", "job_id": job_id,
                      "bet": "NO BET", "wager": "NO BET", "research_only": True,
                      "phase": "intake", "signer_id": signer_id}
            self.last_result = result
            return result
        if now >= parse_utc(job["freeze_at"]):
            result = {"status": "IDLE", "reason": "EVIDENCE_POST_FREEZE", "job_id": job_id,
                      "bet": "NO BET", "wager": "NO BET", "research_only": True,
                      "phase": "intake", "signer_id": signer_id}
            self.last_result = result
            return result
        try:
            result = self.process_job(archive, job)
        except ArchiveError as exc:
            result = {"status": "BLOCKED", "reason": str(exc.code), "job_id": job_id,
                      "bet": "NO BET", "wager": "NO BET", "research_only": True,
                      "phase": "intake", "signer_id": signer_id}
            self.last_result = result
            return result
        result = dict(result)
        result.update({"job_id": job_id, "phase": "intake", "signer_id": signer_id,
                       "wager": "NO BET", "research_only": True})
        self.last_result = result
        return result

    acquire_and_sign = process_job
    run_intake = process_job


@dataclass(frozen=True)
class SignerConfig:
    signer_id: str
    lease_seconds: int = 60
    poll_seconds: float = 30.0
    rehearsal_mode: bool = False
    staging_mode: bool = False
    work_dir: Optional[Path] = None
    cache_dir: Optional[Path] = None


def signer_env_violations(env: Optional[Mapping[str, str]] = None) -> List[str]:
    source = os.environ if env is None else env
    return sorted(name for name in SIGNER_FORBIDDEN_ENV if name in source)


def missing_signer_config_names(env: Optional[Mapping[str, str]] = None,
                               rehearsal: bool = False) -> List[str]:
    source = os.environ if env is None else env
    if rehearsal:
        names = ["RESEARCH42_LOCAL_DB", "RESEARCH42_RECEIPT_KEY"]
    else:
        names = ["SUPABASE_URL", "SUPABASE_PUBLISHABLE_KEY", "RESEARCH45_INTAKE_KEY"]
    missing = [name for name in names if not str(source.get(name) or "").strip()]
    if not (str(source.get("RESEARCH48_SIGNER_KEY_FILE") or "").strip()
            or str(source.get("RESEARCH48_SIGNER_KEY") or "").strip()):
        missing.append("RESEARCH48_SIGNER_KEY_FILE or RESEARCH48_SIGNER_KEY")
    return sorted(missing)


def signer_config_from_env(env: Optional[Mapping[str, str]] = None) -> SignerConfig:
    source = os.environ if env is None else env
    violations = signer_env_violations(source)
    if violations:
        raise ArchiveError("SIGNER_SECRET_FORBIDDEN",
                           "independent signer must not hold publication credentials")
    rehearsal = source.get("RESEARCH42_REHEARSAL_MODE", "0") == "1"
    staging = source.get("RESEARCH44_STAGING_MODE", "0") == "1"
    if rehearsal and staging:
        raise ArchiveError("ARCHIVE_CONFIG", "rehearsal and staging modes are exclusive")
    missing = [n for n in missing_signer_config_names(source, rehearsal)
               if "RESEARCH48_SIGNER_KEY" not in n]
    if missing:
        raise ArchiveError("ARCHIVE_CONFIG", "missing independent signer configuration: " + ", ".join(missing))
    signer_id = (source.get("RESEARCH48_SIGNER_ID")
                 or source.get("RESEARCH42_WORKER_ID")
                 or f"signer48-{socket.gethostname()}-{os.getpid()}")
    work_raw = source.get("RESEARCH48_SIGNER_WORK_DIR") or source.get("RESEARCH42_WORK_DIR")
    cache_raw = source.get("RESEARCH48_SIGNER_CACHE_DIR") or source.get("RESEARCH42_CACHE_DIR")
    return SignerConfig(
        signer_id=signer_id,
        lease_seconds=max(10, int(source.get("RESEARCH48_SIGNER_LEASE_SECONDS", "60"))),
        poll_seconds=max(1.0, float(source.get("RESEARCH48_SIGNER_POLL_SECONDS", "30"))),
        rehearsal_mode=rehearsal,
        staging_mode=staging,
        work_dir=Path(work_raw) if work_raw else None,
        cache_dir=Path(cache_raw) if cache_raw else None,
    )


def build_intake_archive48(config: SignerConfig, *, key: str, clock: Optional[Callable[[], dt.datetime]] = None,
                           env: Optional[Mapping[str, str]] = None,
                           transport: Optional[Callable[..., Any]] = None):
    source = os.environ if env is None else env
    violations = signer_env_violations(source)
    if violations:
        raise ArchiveError("SIGNER_SECRET_FORBIDDEN",
                           "independent signer must not hold publication credentials")
    from archive48 import GuardedArchive48, LocalArchive48, SupabaseArchive48
    import http_policy48
    if config.rehearsal_mode:
        db = str(source.get("RESEARCH42_LOCAL_DB") or "").strip()
        receipt_key = str(source.get("RESEARCH42_RECEIPT_KEY") or "")
        if not db:
            raise ArchiveError("ARCHIVE_CONFIG", "RESEARCH42_LOCAL_DB required in rehearsal mode")
        if len(receipt_key) < 32:
            raise ArchiveError("RECEIPT_KEY_INVALID", "RESEARCH42_RECEIPT_KEY required in rehearsal mode")
        backend: Any = LocalArchive48(
            db, receipt_key,
            key_id=str(source.get("RESEARCH42_RECEIPT_KEY_ID") or "bfo_research26-v1"),
            clock=clock, attestation_key=key, role=http_policy48.INTAKE_ROLE,
        )
    else:
        base_url = str(source.get("SUPABASE_URL") or "").strip()
        intake_key = str(source.get("RESEARCH45_INTAKE_KEY") or "").strip()
        publishable_key = str(source.get("SUPABASE_PUBLISHABLE_KEY") or "").strip()
        if not base_url or not intake_key or not publishable_key:
            raise ArchiveError(
                "ARCHIVE_CONFIG",
                "SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY and RESEARCH45_INTAKE_KEY are required",
            )
        backend = SupabaseArchive48(
            base_url, intake_key, publishable_key=publishable_key,
            role=http_policy48.INTAKE_ROLE,
            schema=str(source.get("RESEARCH42_SCHEMA") or "bfo_research26"),
            receipt_key=None,
            key_id=str(source.get("RESEARCH48_SIGNER_KEY_ID") or att48.DEFAULT_KEY_ID),
            transport=transport,
        )
    return GuardedArchive48(
        backend, now_fn=clock, prospective=True, enforce_card_gate=True,
        attestation_key=key, publication_only=False,
    )


def build_signer_runtime48(config: SignerConfig, *, clock: Optional[Callable[[], dt.datetime]] = None,
                           env: Optional[Mapping[str, str]] = None,
                           transport: Optional[Callable[..., Any]] = None,
                           archive_transport: Optional[Callable[..., Any]] = None,
                           custody: Optional[SigningKeyCustody] = None):
    source = os.environ if env is None else env
    custody = custody or SigningKeyCustody.from_env(source)
    assert_key_independent(custody._key, env=source)
    archive = build_intake_archive48(
        config, key=custody._key, clock=clock, env=source, transport=archive_transport,
    )
    fetcher = StrictHttpsFetcher(transport=transport, clock=clock)
    signer = IndependentSigner48(
        custody, fetcher, clock=clock,
        rehearsal_mode=config.rehearsal_mode, staging_mode=config.staging_mode,
        work_root=config.work_dir, cache_root=config.cache_dir, env=source,
    )
    return archive, signer


def poll_loop(signer: IndependentSigner48, archive: Any, stop_event: threading.Event,
              poll_seconds: float, lease_seconds: int, signer_id: str) -> None:
    while not stop_event.is_set():
        try:
            signer.run_once(archive, lease_seconds=lease_seconds, signer_id=signer_id)
        except Exception as exc:
            signer.last_error = type(exc).__name__
        stop_event.wait(max(1.0, float(poll_seconds)))


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true",
                        help="Claim and process one intake job, then exit")
    args = parser.parse_args(argv)
    try:
        verify_runtime_pins()
        config = signer_config_from_env()
        archive, signer = build_signer_runtime48(config)
    except Exception as exc:
        code = getattr(exc, "code", type(exc).__name__)
        payload: Dict[str, Any] = {
            "status": "BLOCKED", "reason": f"CONFIG: {code}", "bet": "NO BET",
            "wager": "NO BET", "research_only": True, "phase": "intake",
        }
        rehearsal = os.environ.get("RESEARCH42_REHEARSAL_MODE", "0") == "1"
        missing = missing_signer_config_names(os.environ, rehearsal)
        if missing and code in ("ARCHIVE_CONFIG", "SIGNER_KEY_REQUIRED"):
            payload["missing_config_names"] = missing
        violations = signer_env_violations(os.environ)
        if code == "SIGNER_SECRET_FORBIDDEN" and violations:
            payload["forbidden_config_names"] = violations
        print(json.dumps(payload, sort_keys=True))
        return 1
    if args.once:
        result = signer.run_once(
            archive, lease_seconds=config.lease_seconds, signer_id=config.signer_id,
        )
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") in ("EVIDENCE_COMMITTED", "IDLE") else 1
    stop_event = threading.Event()

    def _stop(signum, frame):
        stop_event.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    poll_loop(signer, archive, stop_event, config.poll_seconds,
              config.lease_seconds, config.signer_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
