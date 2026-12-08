"""구석구석: 페이지 열림·가로넘침·JS 오류·깨진 이미지·보이는 내부 링크 404·하단 사업자정보·메인 상품카드."""
import re
from .core import Guard, new_context, DEVICES, NOISE_ERR, _short, js_status

ERR_TEXT = r'page you are trying|잘못된 접근|존재하지 않는|Please check again|페이지를 찾을 수 없'


def sweep(run, browser_for, b, dev):
    g = Guard('safe')
    c = new_context(browser_for(DEVICES[dev]['engine']), dev, run, g)
    pg = c.new_page(); errs = []
    pg.on('pageerror', lambda e: None if any(n in str(e) for n in NOISE_ERR) else errs.append(_short(pg.url)[:40] + ' ' + str(e)[:140]))
    host = re.sub(r'^https?://(www\.)?', '', b['base'])
    links, imgs_bad = set(), []
    pages = list(b['pages']) + [p['path'] for p in b['products']]
    try:
        for u in pages:
            n0 = len(errs)
            try:
                r = pg.goto(b['base'] + u, wait_until='load', timeout=90000); pg.wait_for_timeout(2500)
                pg.mouse.wheel(0, 3000); pg.wait_for_timeout(1200)
                info = pg.evaluate("""(a)=>({ov:document.documentElement.scrollWidth-innerWidth, err:new RegExp(a.rx,'i').test(document.body.innerText.slice(0,3000)),
                  links:[...document.querySelectorAll('a[href]')].filter(x=>x.getClientRects().length).map(x=>x.href).filter(h=>h.includes(a.host)&&!/#|javascript|logout|exec\\//.test(h)),
                  bad:[...document.images].filter(i=>i.complete&&i.getClientRects().length&&i.naturalWidth===0&&i.currentSrc&&!/^data:/.test(i.currentSrc)).map(i=>i.currentSrc).slice(0,5)})""", dict(rx=ERR_TEXT, host=host))
                links.update(info['links'])
                prob = []
                if r is None or r.status >= 400 or info['err']:
                    prob.append(f'status={r.status if r else None} 오류문구={info["err"]}')
                if info['ov'] > 2: prob.append(f'가로넘침 {info["ov"]}px')
                if info['bad']: prob.append('깨진 이미지 ' + ' | '.join(x[-60:] for x in info['bad'][:3]))
                if len(errs) > n0: prob.append('JS오류 ' + ' | '.join(errs[n0:n0 + 2]))
                st = 'FAIL' if (r is None or r.status >= 400 or info['err'] or js_status(errs[n0:]) == 'FAIL') else ('WARN' if prob else 'PASS')
                run.rec('페이지', f'{dev} {u}', st, '; '.join(prob), 'x', pg if st != 'PASS' else None)
            except Exception as e:
                run.rec('페이지', f'{dev} {u}', 'FAIL', 'EXC ' + str(e)[:150], 'x', pg)
        fm = b.get('footer_must')
        if fm:
            pg.goto(b['base'] + '/', wait_until='load', timeout=90000); pg.wait_for_timeout(2000)
            ft = pg.evaluate("document.body.innerText")
            miss = [k for k, v in fm.items() if v not in ft]
            run.rec('하단정보', f'{dev} 사업자정보', 'FAIL' if miss else 'PASS', '빠짐: ' + ','.join(miss) if miss else ','.join(fm), 'x')
        dead = []
        for l in sorted(links)[:160]:
            try:
                rr = c.request.get(l, timeout=30000, max_redirects=5)
                if rr.status >= 400: dead.append(f'{rr.status} {_short(l)}')
                elif re.search(ERR_TEXT, rr.text()[:20000]): dead.append(f'오류페이지 {_short(l)}')
            except Exception:
                dead.append('EXC ' + _short(l))
        known = b.get('known_dead', {})
        real = [d for d in dead if not any(k in d for k in known)]
        run.rec('링크', f'{dev} 보이는 내부링크 {len(links)}개', 'FAIL' if real else ('WARN' if dead else 'PASS'), ' | '.join(dead[:8]), 'x')
    finally:
        c.close()
