import sys,base64,json,time,hmac,threading,http.client,secrets
from pathlib import Path
from service import server
key=secrets.token_bytes(32)
with server('127.0.0.1',0,key) as s:
    threading.Thread(target=s.serve_forever,daemon=True).start()
    req=dict(history=base64.b64encode(Path(sys.argv[1]).read_bytes()).decode(),board=json.loads(Path(sys.argv[2]).read_text()),issued=int(time.time()),nonce='test',mode='preview')
    for want,secret,params in [(403,b'bad',{}),(400,key,{'issued':0}),(200,key,{}),(422,key,{'mode':'stage'}),(422,key,{'history':'AAAA'})]:
        c=http.client.HTTPConnection('127.0.0.1',s.server_port)
        body=json.dumps({**req,**params}).encode()
        c.request('POST','/week15',body,{'X-Stage-Signature':hmac.digest(secret,body,'sha256').hex()})
        r=c.getresponse()
        assert r.status==want,(r.status,want)
        o=json.load(r)
        if want==200:
            assert len(o['card']['games'])==16 and o['card']['status']=='STAGING_PREVIEW'
        else: assert 'card' not in o
        print('PASS',want)
        c.close()
    s.shutdown()
