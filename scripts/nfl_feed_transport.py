"""Bounded transient retries and optional single-preparation NFL summary reuse."""
from http.client import IncompleteRead
import json
import os
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit, parse_qs
import urllib.request


def fetch_json(request, timeout):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.load(response)
        except HTTPError as exc:
            exc.close()
            if exc.code not in (408, 500, 502, 503, 504) or attempt == 2:
                raise
        except (OSError, IncompleteRead, json.JSONDecodeError):
            if attempt == 2:
                raise
        time.sleep(2 ** attempt)


def fetch_detail(request, timeout):
    """Only reuse box scores fetched for completed games in this temporary workspace."""
    directory = os.environ.get("FORECASTEDGE_RUN_SUMMARIES")
    url = urlsplit(request.full_url)
    ids = parse_qs(url.query).get("event", [])
    if not (directory and url.path.endswith("/summary") and len(ids)==1 and ids[0].isdigit()):
        return fetch_json(request, timeout)
    root = Path(directory)
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = root / (ids[0] + ".json")
    if path.exists():
        data = json.loads(path.read_bytes())
    else:
        data = fetch_json(request, timeout)
    event_id = data.get("header", {}).get("id")
    if event_id is None:
        # A valid response without an identifier cannot be reused across steps.
        return data
    if str(event_id) != ids[0]:
        raise ValueError("Box score does not match requested game")
    if "boxscore" in data and not path.exists():
        with tempfile.NamedTemporaryFile(dir=root, mode="w") as tmp:
            json.dump(data, tmp)
            tmp.flush()
            try:
                os.link(tmp.name, path)
            except FileExistsError:
                if json.loads(path.read_bytes()) != data:
                    raise ValueError("Conflicting summary in preparation")
    return data
