"""Stateless Week 15 staging service. Authenticated calls only. No read API."""
import base64
from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import hmac
import json
import os
from pathlib import Path
import sys
import time

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'scripts'),str(ROOT/'ops/nfl32')]
from worker import generate

class Handler(BaseHTTPRequestHandler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def log_message(self,*args):
        pass

    def reply(self,status,obj):
        body=json.dumps(obj,allow_nan=False,separators=(',',':')).encode()
        self.send_response(status)
        self.send_header('Content-Type','application/json')
        self.send_header('Content-Length',str(len(body)))
        self.send_header('Cache-Control','no-store')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.reply(200 if self.path in ('/','/health') else 404,{'service':'nfl-stage-33'})

    def do_POST(self):
        if self.path!='/week15' or self.headers.get('Transfer-Encoding'):
            return self.reply(404,{})
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=150000:
                return self.reply(413,{})
            raw=self.rfile.read(length)
            sig=hmac.new(self.server.key,raw,hashlib.sha256).hexdigest()
            if not hmac.compare_digest(self.headers.get('X-Stage-Signature',''),sig):
                return self.reply(403,{})
            req=json.loads(raw)
            if abs(time.time()-req['issued'])>150 or req['mode'] not in ('preview','stage'):
                return self.reply(400,{})
            card=generate(req['board'],base64.b64decode(req['history']),req['mode']=='preview')
        except (ValueError,KeyError,TypeError,RuntimeError):
            return self.reply(422,{'error':'invalid or incomplete staging inputs'})
        self.reply(200,{'card':card,'nonce':req['nonce'],'revision':os.environ.get('RENDER_GIT_COMMIT','local')})

def server(host,port,key):
    if len(key)<32:
        raise ValueError('missing key')
    instance=HTTPServer((host,port),Handler)
    instance.key=key
    return instance

if __name__=='__main__':
    server('0.0.0.0',int(os.environ['PORT']),os.environ['STAGING_HMAC'].encode()).serve_forever()
