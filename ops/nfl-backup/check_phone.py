from playwright.sync_api import sync_playwright
from pathlib import Path
import json, datetime
root=Path.cwd()
data=json.loads(Path('tests/fixtures/recovery-week15.json').read_text())
def report(day):
    r=dict(season=2026,week=15,status='REVIEW_ONLY_INCOMPLETE',games=data['games'],archiveSHA256='a'*64,stale=False,sourceGeneratedAt=day+'T15:40:00Z',receipt=dict(day=day,status='VERIFIED',sha256='a'*64,published_at=day+'T16:00:00Z'))
    for game in r["games"]:
        game['models']={m:dict(winner=game['home'],wagerStatus="NO BET") for m in ['A','B','C','C-QB']}
    return r
with sync_playwright() as pw:
    browser=pw.chromium.launch(executable_path=__import__('shutil').which('google-chrome') or '/usr/bin/chromium')
    for width in [375,430]:
        page=browser.new_page(viewport=dict(width=width,height=812),is_mobile=True,has_touch=True,service_workers="block")
        errors=[]
        page.on("pageerror",lambda err:errors.append(str(err)))
        page.set_default_timeout(3500)
        page.clock.set_fixed_time(datetime.datetime.fromisoformat('2026-12-16T16:09:00+00:00'))
        page.add_init_script("window.print=()=>window.printCount=(window.printCount||0)+1")
        mode='missing'
        def route(req):
            path=req.request.url.split('?')[0].split('test.local/')[-1]
            if path=='data/four-model-review-latest.json' and mode!='missing':
                return req.fulfill(json=report('2026-12-09' if mode=='stale' else '2026-12-16'))
            if path in ('index.html','model-c.js','system-health.js','original-forecastedge.js','four-model-review.js','data/four-model-head-to-head/2026-week-8.json'):
                return req.fulfill(path=str(root/path))
            req.fulfill(status=404)
        page.route('**/*',route)
        page.goto('https://test.local/index.html')
        b=page.locator('#fe-next')
        print(width,b.inner_text(),b.bounding_box(),errors,flush=True)
        assert b.bounding_box()['width']<width and b.bounding_box()['height']>=44
        for mode in ['missing','stale','verified']:
            b.tap()
            page.wait_for_function("document.querySelector('#fe-next').innerText.includes('"+('Print report' if mode=='verified' else 'Check again')+"')")
            print(mode,page.locator('#fourModelReviewStatus').inner_text(),flush=True)
            assert page.locator('#four-model-review').is_visible()
            if mode=='verified':
                assert page.locator('#fourModelReviewContent article').count()==16
                b.tap()
                assert page.evaluate("window.printCount")==1
            else:
                assert 'ARCHIVED' in page.locator('#fourModelReviewStatus').inner_text()
        page.emulate_media(media="print")
        assert not b.is_visible()
        assert not errors,errors
        print("PASS", width)
        page.close()
    browser.close()
