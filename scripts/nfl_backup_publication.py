"""Fail-closed authenticated Wednesday publication entrypoint (isolated; not deployed)."""
import argparse
import datetime as dt
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from nfl_backup_integrity import (AuthenticatedPublication, Authorities, MAX_ARCHIVE,
                                  b64, canonical, digest, exact_json, require)
from nfl_wednesday_delivery import ET, confirm_empty_slate, slot_times

MAX_REQUEST = 24 * 1024 * 1024
Publication = AuthenticatedPublication


def handler(store, token, read_token=None):
    require(isinstance(token, str) and bool(token) and token != read_token, "distinct write/read tokens")
    class Handler(BaseHTTPRequestHandler):
        def reply(self, status, result, resource="receipt"):
            raw = isinstance(result, bytes)
            payload = result if raw else canonical(result)
            self.send_response(status)
            self.send_header("Content-Type", "application/gzip" if raw and resource=="archive" else "application/json")
            if raw:
                name = "review-only.tar.gz" if resource=="archive" else "official-frozen-card.json"
                self.send_header("Content-Disposition", f'attachment; filename="{name}"')
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(payload)

        def authorized(self, read=False):
            provided = self.headers.get("Authorization","").encode()
            if hmac.compare_digest(provided, ("Bearer "+token).encode()):
                return True
            if read and read_token and hmac.compare_digest(provided, ("Bearer "+read_token).encode()):
                return True
            self.reply(401,{"status":"UNAUTHORIZED"})
            return False

        def do_GET(self):
            if not self.authorized(read=True):
                return
            resource, sep, day = self.path.lstrip("/").partition("/")
            if not sep or resource not in ("receipt","archive","frozen-card"):
                return self.reply(404,{"status":"NOT_FOUND"})
            try:
                result=store.read(day,resource)
            except (ValueError, TypeError, KeyError, OSError):
                return self.reply(409,{"status":"UNVERIFIED"})
            except Exception:
                return self.reply(503,{"status":"STORE_UNAVAILABLE"})
            self.reply(404 if resource!="receipt" and isinstance(result,dict) else 200,result,resource)

        def do_POST(self):
            if not self.authorized():
                return
            try:
                size=int(self.headers.get("Content-Length","0"))
                require(0 <= size <= MAX_REQUEST,"request size")
                self.connection.settimeout(15)
                raw=self.rfile.read(size)
                require(len(raw)==size,"incomplete request")
                if self.path=="/seal":
                    value=exact_json(raw)
                    result=store.seal(b64(value["archive_b64"],MAX_ARCHIVE),value["proof"])
                elif self.path=="/authorize-freeze":
                    result=store.authorize_freeze(exact_json(raw))
                elif self.path=="/acknowledge":
                    result=store.acknowledge(exact_json(raw))
                elif self.path in ("/primary","/backup"):
                    require(not raw,"unexpected body")
                    result=store.publish(self.path[1:])
                else:
                    return self.reply(404,{"status":"NOT_FOUND"})
            except (ValueError,KeyError,TypeError,AttributeError,OSError,EOFError):
                # Do not echo private claims/tokens or artifact bytes.
                return self.reply(422,{"status":"REJECTED"})
            except Exception:
                return self.reply(503,{"status":"STORE_UNAVAILABLE"})
            self.reply(200,result)
    return Handler


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def request(route,data=None):
    base=os.environ["FORECASTEDGE_PUBLICATION_URL"].rstrip("/")
    endpoint=urlsplit(base)
    require(endpoint.scheme=="https" or (endpoint.scheme=="http" and endpoint.hostname in
            ("127.0.0.1","::1","localhost")),"publication requires HTTPS or loopback")
    q=Request(base+route,data=data,headers={"Authorization":"Bearer "+os.environ["FORECASTEDGE_PUBLICATION_TOKEN"],
                                           "Content-Type":"application/json"})
    try:
        with build_opener(NoRedirect()).open(q,timeout=15) as response:
            return exact_json(response.read())
    except HTTPError as e:
        raise ValueError(f"authenticated publication HTTP {e.code}") from e


def main():
    import base64
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("operation",choices=("serve","seal","authorize-freeze","acknowledge","primary","tick","verify","needs-preparation"))
    p.add_argument("--database",type=Path)
    p.add_argument("--archive",type=Path)
    p.add_argument("--proof",type=Path)
    p.add_argument("--port",type=int,default=8765)
    a=p.parse_args()
    if a.operation=="serve":
        if not a.database:
            p.error("serve requires database; isolated database only")
        auth=Authorities(*(bytes.fromhex(os.environ[k]) for k in (
            "FORECASTEDGE_SLATE_AUTHORITY_HEX","FORECASTEDGE_FREEZE_AUTHORITY_HEX",
            "FORECASTEDGE_RECIPIENT_AUTHORITY_HEX")),os.environ["FORECASTEDGE_RECIPIENT_ID"],os.environ["FORECASTEDGE_EXCLUSIVE_ROUTE_ID"])
        token=os.environ["FORECASTEDGE_PUBLICATION_TOKEN"]
        read_token=os.environ.get("FORECASTEDGE_PUBLICATION_READ_TOKEN")
        for k in auth.keys.values():
            require(k.hex() not in (token,read_token) and k not in (token.encode(),(read_token or "").encode()),
                    "authority keys distinct from access tokens")
        store=Publication(a.database,auth)
        ThreadingHTTPServer(("127.0.0.1",a.port),handler(store,token,read_token)).serve_forever()
        return
    if a.operation in ("seal","authorize-freeze","acknowledge"):
        if not a.proof:
            p.error("independent proof required; no automatic assertion or generated proof")
        proof=exact_json(a.proof.read_bytes())
        if a.operation=="seal":
            if not a.archive:
                p.error("archive required")
            result=request("/seal",canonical({"archive_b64":base64.b64encode(a.archive.read_bytes()).decode(),"proof":proof}))
        else:
            result=request("/"+a.operation,canonical(proof))
    elif a.operation=="primary":
        result=request("/primary",b"")
    else:
        now=dt.datetime.now(dt.timezone.utc).astimezone(ET)
        if a.operation=="tick":
            if now.weekday()!=2 or not dt.time(10)<=now.time()<dt.time(11,30):
                return
            result=request("/backup",b"")
        else:
            result=request(f"/receipt/{now.date().isoformat()}")
            if a.operation=="needs-preparation":
                raise SystemExit(0 if result["status"]=="NO_ARCHIVE" else 3)
            if result["status"]=="NO_ARCHIVE" and confirm_empty_slate(slot_times(now)[0]):
                return
            if result["status"]!="DELIVERY_VERIFIED":
                print(json.dumps(result),flush=True)
                raise SystemExit(1)
    print(json.dumps(result),flush=True)
    if a.operation=="primary" and result["status"] not in ("PUBLISHED","ALREADY_PUBLISHED"):
        raise SystemExit(1)


if __name__=="__main__":
    main()
