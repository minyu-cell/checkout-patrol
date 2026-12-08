"""patrol 공용 — 결과 줄·기기·브라우저 문맥·판정 규칙 도우미. 규칙 원문은 rules.py(규칙 id) 한 곳."""
import os, re, json, time, hashlib, datetime
from urllib.parse import urlparse
from . import rules as RU

DASH_TOOLS = os.path.join(os.environ.get('DASHBOARD_DIR', os.path.expanduser('~/dashboard')), 'tools', 'patrol_init')


HARD_BLOCK = ('facebook.net', 'facebook.com/tr', 'clarity.ms', 'google-analytics', 'googletagmanager', 'doubleclick',
              'datarize', 'kakao.com/v1/pixel', 'analytics.tiktok', 'wcs.naver', 'criteo', 'mobon', 'channel.io/front')


ECLOG_BLOCK = ('/app/Eclog/', 'ca-log.cafe24data.com', 'js-error-tracer-api.cafe24.com', 'assets.poxo.com/jet/', 'optimizer.poxo.com')

PG_HOSTS = ('tosspayments', 'pay.toss', 'inicis', 'kcp.co.kr', 'nicepay', 'danal', 'kicc', 'allatpay', 'allat.co.kr',
            'payco.com', 'settlebank', 'ksnet', 'kspay', 'mobilians', 'uplus', 'lgdacom', 'cafe24pay', 'pg-web')

PG_NOISE = ('event.tosspayments.com', '/logging', '/api/v1/log', 'sentry', 'beacon', '/collect')

EASY_HOSTS = {'npay': ('order.pay.naver.com', 'pay.naver.com', 'm.pay.naver.com'),
              'kakaopay': ('kakaopay.com', 'pay.kakao.com', 'kakao.com/checkout', 'checkout.kakao.com'),
              'naver_login': ('nid.naver.com',),
              'kakao_login': ('kauth.kakao.com', 'accounts.kakao.com', 'talk-apps.kakao.com')}
LOGIN_KINDS = ('kakao_login', 'naver_login', 'app')


ORDER_SUBMIT = re.compile(r'/exec/front/order/(process|pay|orderform|order_pay|payment)', re.I)

PG_METHODS = ('card', 'cell', 'tcash', 'icash', 'esc_rcash', 'esc_vcash', 'esc_icash', 'kakaopay', 'naverpay', 'payco', 'smilepay', 'toss', 'tosspay', 'samsungpay', 'kpay', 'paynow', 'applepay', 'cvs', 'phone')

SYNTAX_ERR = re.compile(r'Invalid regular expression|Unterminated|Unexpected (token|identifier|end of|string|number|EOF|keyword)|Invalid or unexpected token|missing \) after|SyntaxError', re.I)
def js_status(errs): return 'FAIL' if any(SYNTAX_ERR.search(str(e)) and 'JSON' not in str(e) for e in errs) else 'WARN'
NOISE_ERR = ('ServiceWorkerRegistration', 'ResizeObserver loop', 'Script error.')

UA = {
    'samsung': 'Mozilla/5.0 (Linux; Android 14; SM-S918N) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36',
    'iphone': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1',
    'kakao': 'Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/121.0.0.0 Mobile Safari/537.36;KAKAOTALK 2410460',
    'insta': 'Mozilla/5.0 (Linux; Android 14; SM-S918N Build/UP1A; wv) AppleWebKit/537.36 (KHTML, like Gecko) Version/4.0 Chrome/121.0.0.0 Mobile Safari/537.36 Instagram 350.0.0.0.0 Android',
    'youtube': 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Mobile/15E148 com.google.ios.youtube/19.45.4',
}

DEVICES = {
    'samsung': dict(engine='chromium', kw=dict(user_agent=UA['samsung'], viewport={'width': 360, 'height': 740}, is_mobile=True, has_touch=True, device_scale_factor=3), mobile=True),
    'iphone': dict(engine='webkit', kw=dict(user_agent=UA['iphone'], viewport={'width': 390, 'height': 664}, is_mobile=True, has_touch=True, device_scale_factor=3), mobile=True),
    'pc': dict(engine='chromium', kw=dict(viewport={'width': 1400, 'height': 860}), mobile=False),
    'kakao': dict(engine='chromium', kw=dict(user_agent=UA['kakao'], viewport={'width': 360, 'height': 700}, is_mobile=True, has_touch=True, device_scale_factor=3), mobile=True),
    'insta': dict(engine='chromium', kw=dict(user_agent=UA['insta'], viewport={'width': 360, 'height': 700}, is_mobile=True, has_touch=True, device_scale_factor=3), mobile=True),
    'youtube': dict(engine='webkit', kw=dict(user_agent=UA['youtube'], viewport={'width': 390, 'height': 664}, is_mobile=True, has_touch=True, device_scale_factor=3), mobile=True),
}
KOR = dict(locale='ko-KR', timezone_id='Asia/Seoul')


try:
    import sys
    sys.path.insert(0, DASH_TOOLS)
    from common import INIT as DASH_INIT
except Exception:
    DASH_INIT = ''
ANTI_BOT = "try{Object.defineProperty(navigator,'webdriver',{get:()=>false})}catch(e){}"


class Run:
    """한 번 실행 = 몰 1개. rows = 판정 줄(규칙 id 포함). steps = 경로 단계별 캡처(보고서)."""

    def __init__(self, brand, outdir, scope):
        self.brand, self.outdir, self.scope = brand, outdir, scope
        self.rows, self.steps, self.metrics, self.payhit = [], [], {}, []
        self.t0 = time.time()
        self.started = datetime.datetime.now()
        os.makedirs(outdir, exist_ok=True)

    def shot(self, pg, name, full=False):
        fn = re.sub(r'[^0-9A-Za-z가-힣_]+', '_', name)[:90] + '.png'
        try:
            pg.screenshot(path=os.path.join(self.outdir, fn), full_page=full, timeout=15000)
            return fn
        except Exception:
            return None

    def rec(self, area, name, status, detail='', rule='', pg=None, fix='', shot=None):
        """status = PASS/WARN/FAIL/INFO. FAIL·WARN이면 캡처."""
        row = dict(area=area, name=name, status=status, rule=rule, detail=str(detail)[:600], fix=fix or (RU.FIX.get(rule, '') if status in ('FAIL', 'WARN') else ''))
        if shot:
            row['shot'] = shot
        elif status in ('FAIL', 'WARN') and pg is not None:
            s = self.shot(pg, f'{status}_{area}_{name}')
            if s: row['shot'] = s
        self.rows.append(row)
        print(f"[{status}] {area} · {name} · {row['detail'][:180]}", flush=True)
        return row

    def step(self, flow, label, pg, note=''):
        s = self.shot(pg, f'step_{flow}_{len(self.steps):02d}_{label}')
        self.steps.append(dict(flow=flow, label=label, url=_short(pg.url), shot=s, note=note[:300], t=round(time.time() - self.t0, 1)))


def _short(u):
    return re.sub(r'^https?://[^/]+', '', u or '')[:120]


def new_context(browser, dev, run, guard):
    """guard = Guard 객체(결제수단별 멈춤 지점). 모든 문맥: 픽셀 차단·대시보드 기록 가로채기·경고창 기록."""
    d = DEVICES[dev]

    c = browser.new_context(**d['kw'], **KOR, service_workers='block')
    if DASH_INIT: c.add_init_script(DASH_INIT)
    c.add_init_script(DIALOG_JS)
    c.route('**/*', guard.route)
    if os.environ.get('MC_NETLOG'):
        def _ctxlog(r, tag='CTX'):
            try:
                if any(k in r.url for k in ('facebook', 'fbcdn', '/tr?', '/tr/')):
                    with open(os.environ['MC_NETLOG'], 'a') as _f:
                        _f.write(f"{tag} {r.method} {r.resource_type} {r.url[:300]} sw={getattr(r, 'service_worker', None) is not None}\n")
            except Exception:
                pass
        c.on('request', _ctxlog)
        c.on('requestfinished', lambda r: _ctxlog(r, 'CTXOK'))
        def _resplog(resp):
            try:
                u = resp.url
                try:
                    sc = [h['value'][:160] for h in resp.headers_array() if h['name'].lower() == 'set-cookie' and ('fb_' in h['value'] or 'ECLOG' in h['value'].upper())]
                except Exception:
                    sc = []
                if resp.request.method == 'POST' and '/exec/front/order/' in u:
                    try:
                        ck = resp.request.all_headers().get('cookie', '')
                        names = sorted({x.split('=')[0].strip() for x in ck.split(';') if x.strip().startswith(('fb_', '_fbc', '_fbp'))})
                        with open(os.environ['MC_NETLOG'], 'a') as _f:
                            _f.write(f"REQCK POST {u.split('?')[0][-40:]} {names}\n")
                    except Exception:
                        pass
                if sc:
                    with open(os.environ['MC_NETLOG'], 'a') as _f:
                        _f.write(f"SETCK {resp.request.method} {u[:160]} {sc}\n")
                if not any(k in u for k in ('/exec/front/order/', 'orderform.html', 'basket.html', '/exec/front/manage/async')):
                    return
                b = resp.text()
                hits = [b[max(0, m.start() - 80):m.end() + 120].replace('\n', ' ') for m in re.finditer(r'(?i)event_?id|eventID|fbq\(|InitiateCheckout|AddToCart|fbe|capi|facebook', b)][:12]
                with open(os.environ['MC_NETLOG'], 'a') as _f:
                    _f.write(f"RESP {resp.request.method} {resp.status} {u[:200]} len={len(b)} hits={len(hits)}\n")
                    for h in hits:
                        _f.write(f"   HIT {h!r}\n")
            except Exception as _e:
                pass
        c.on('response', _resplog)
    return c


DIALOG_JS = r"""(()=>{window.__mcDialogs=[];const w=(k)=>{const o=window[k];window[k]=function(m){try{window.__mcDialogs.push(k+':'+String(m).slice(0,120))}catch(e){}return o.apply(window,arguments)}};try{w('alert');w('confirm')}catch(e){}})();"""


class Guard:
    """결제·주문 생성 요청 차단기. mode:"""

    def __init__(self, mode='safe'):
        self.mode = mode
        self.block_order = (mode == 'safe')
        self.armed = False
        self.arrived = []
        self.blocked = []
        self.posts = []
        self.navs = []
        self.pixels = {}

    PIXEL_KIND = (('메타 픽셀', ('facebook.com/tr', 'facebook.net')), ('구글(GA·광고)', ('google-analytics', 'googletagmanager', 'doubleclick')),
                  ('네이버 wcs', ('wcs.naver',)), ('클래리티', ('clarity.ms',)), ('카카오 픽셀', ('kakao.com/v1/pixel',)), ('틱톡', ('analytics.tiktok',)))

    def _stop_doc(self, route, kind, u):
        """결제창·외부 주문서 = 도착 기록 뒤 내용만 가짜 빈 화면으로 바꾼다(실제 PG 화면은 절대 안 엶 → 인증·승인 불가)."""
        self.arrived.append((kind, u[:200]))
        rq = route.request
        try:
            if rq.is_navigation_request():
                return route.fulfill(status=200, content_type='text/html; charset=utf-8', body='<html><body style="font:16px sans-serif;padding:24px">patrol: 결제창 요청 도착 — 여기서 차단(실제 결제창은 열지 않음)</body></html>')
        except Exception:
            pass
        return route.abort()

    def route(self, route):
        rq = route.request
        u = rq.url
        try:
            host = (urlparse(u).hostname or '')
            if os.environ.get('MC_NETLOG'):
                with open(os.environ['MC_NETLOG'], 'a') as _f:
                    _f.write(f"{rq.method} {u[:400]} {(rq.post_data or '')[:300]!r}\n")
            if not os.environ.get('MC_ALLOW_ECLOG') and any(x in u for x in ECLOG_BLOCK):
                self.pixels['카페24 ECLOG'] = self.pixels.get('카페24 ECLOG', 0) + 1
                return route.abort()
            if any(x in u for x in HARD_BLOCK):
                for name, keys in self.PIXEL_KIND:
                    if any(k in u for k in keys):
                        self.pixels[name] = self.pixels.get(name, 0) + 1; break
                return route.abort()
            nav = False
            try: nav = rq.is_navigation_request()
            except Exception: nav = (rq.resource_type == 'document')
            if nav and self.armed and host:
                try:
                    if rq.frame.parent_frame is None:
                        self.navs.append((host + urlparse(u).path)[:110]); del self.navs[:-12]
                except Exception:
                    pass
            for kind, hosts in EASY_HOSTS.items():
                if any(h in u.split('?')[0] for h in hosts) and (nav or rq.resource_type == 'document' or rq.method == 'POST' or (kind == 'kakao_login' and ('/oauth' in u or '/apiweb/code.json' in u))):
                    return self._stop_doc(route, kind, u)
            if u.startswith(('intent:', 'kakaotalk:', 'kakaokompassauth:')):
                self.arrived.append(('kakao_login' if 'kakao' in u or u == 'intent:' else 'app', u[:200])); return route.abort()


            if any(h in host for h in PG_HOSTS):
                if any(n in u for n in PG_NOISE):
                    return route.continue_()
                if nav or rq.resource_type == 'document':
                    return self._stop_doc(route, 'pg', u)
                if rq.method == 'POST':
                    self.arrived.append(('pg_xhr', u[:200])); return route.abort()
            if rq.method == 'POST' and '/exec/front/' in u:
                block = (self.mode == 'safe' or self.block_order)

                hit = block and (self.armed or bool(ORDER_SUBMIT.search(u)))
                if '/exec/front/order/' in u or hit:
                    self.posts.append(('차단 ' if hit else '통과 ') + ('[결제하기 뒤] ' if self.armed else '') + u.split('?')[0][-60:])
                if hit:
                    self.blocked.append(u[:200]); self.arrived.append(('order_submit', u[:200])); return route.abort()
            return route.continue_()
        except Exception:
            try: return route.continue_()
            except Exception: return None


IN_VIEW_JS = """(e)=>{const r=e.getBoundingClientRect();const cs=getComputedStyle(e);
  const vis=r.width>2&&r.height>2&&cs.visibility!=='hidden'&&cs.display!=='none'&&parseFloat(cs.opacity||'1')>0.05;
  const cx=Math.min(Math.max(r.left+r.width/2,1),innerWidth-1), cy=Math.min(Math.max(r.top+r.height/2,1),innerHeight-1);
  let top=null;try{const t=document.elementFromPoint(cx,cy);top=t&&(t===e||e.contains(t)||t.contains(e))}catch(x){}
  return {vis, top:Math.round(r.top), bottom:Math.round(r.bottom), h:innerHeight, w:innerWidth, inview: vis && (Math.min(r.bottom,innerHeight)-Math.max(r.top,0))>=r.height*0.67 && (Math.min(r.right,innerWidth)-Math.max(r.left,0))>=r.width*0.67, covered: top===false,
          text:((e.innerText||e.value||'').trim()||e.getAttribute('aria-label')||e.getAttribute('title')||'').trim().replace(/\\s+/g,' ').slice(0,30)}}"""


def find_primary(pg, sels, text_re=None):
    best = cov = None
    for s in sels:
        try:
            loc = pg.locator(s)
            n = min(loc.count(), 12)
        except Exception:
            continue
        for i in range(n):
            el = loc.nth(i)
            try:
                info = el.evaluate(IN_VIEW_JS)
            except Exception:
                continue
            if not info['vis']:
                continue
            if text_re and not re.search(text_re, info['text'] or ''):
                continue
            if info['inview'] and not info['covered']:
                return el, info
            if info['inview'] and not cov:
                cov = (el, info)
            best = best or (el, info)
    return cov or best or (None, None)


def find_by_text(pg, rx, base='a, button, input[type=button], [role=button]'):
    """글자로 보이는 버튼 찾기(화면 안·안 가려진 것 우선)."""
    loc = pg.locator(base).filter(has_text=re.compile(rx))
    best = (None, None)
    for i in range(min(loc.count(), 15)):
        el = loc.nth(i)
        try:
            info = el.evaluate(IN_VIEW_JS)
        except Exception:
            continue
        if not info['vis']:
            continue
        if info['inview'] and not info['covered']:
            return el, info
        best = best if best[0] else (el, info)
    return best


def page_sig(pg):
    """화면 변화 감지용 서명: 주소 + 보이는 고정·레이어 요소 글자 + 본문 길이."""
    try:
        return pg.evaluate("""()=>{let s=location.href+'|'+document.body.innerText.length+'|'+scrollY;
          for(const e of document.querySelectorAll('body *')){const cs=getComputedStyle(e);if((cs.position==='fixed'||cs.position==='absolute')&&e.offsetWidth>200&&e.offsetHeight>100&&cs.visibility!=='hidden'&&cs.display!=='none'){s+='|'+(e.className||e.id)+':'+(e.innerText||'').length}}
          return s}""")
    except Exception:
        return 'ERR' + str(time.time())


class Tapper:

    def __init__(self, run, pg, ctx, guard, dev, flow):
        self.run, self.pg, self.ctx, self.guard, self.dev, self.flow = run, pg, ctx, guard, dev, flow
        self.mobile = DEVICES[dev]['mobile']
        self.dialogs, self.errors, self.popups = [], [], []
        self.taps, self.screens, self.t_start = 0, 1, time.time()
        self.fields_typed = 0
        self.seen = 0
        pg.on('dialog', self._dialog)
        pg.on('pageerror', lambda e: None if any(n in str(e) for n in NOISE_ERR) else self.errors.append(_short(pg.url)[:50] + ' ' + str(e)[:160]))
        ctx.on('page', lambda p: self.popups.append(p))
        pg.on('response', self._doc_status)

    def _doc_status(self, r):
        try:
            if self.guard.armed and r.status >= 400 and r.request.is_navigation_request() and r.frame == self.pg.main_frame:
                u = urlparse(r.url)
                self.guard.navs.append(f'[{r.status}] {(u.hostname or "") + u.path}'[:110]); del self.guard.navs[:-12]
        except Exception:
            pass

    def _dialog(self, d):


        ok = d.type == 'confirm' and (getattr(self, 'accept_confirm', False) or getattr(self, 'in_reentry', False))
        self.dialogs.append(f'{d.type}: {d.message[:150]}' + (' [확인 누름]' if ok and getattr(self, 'in_reentry', False) else ''))
        try:
            d.accept() if ok else d.dismiss()
        except Exception:
            pass

    def flush_dialogs(self, where, status='WARN', rule='d'):
        """탭하지 않은 사이에 뜬 경고창을 행으로 남긴다. 재진입(새로고침·뒤로가기) 직후 = 규칙 i FAIL('다시 입력하라는 화면'), 그 밖 = WARN(입력 중 검증 경고 등)."""
        new = self.dialogs[self.seen:]
        self.seen = len(self.dialogs)
        if new:
            if all('[확인 누름]' in x for x in new):
                self.taps += len(new)
                self.run.rec('재진입', f'{self.flow} · {where} 확인창', 'WARN', ' / '.join(new)[:300] + ' — 손님이 확인을 눌러야 입력값이 돌아옴(취소 누르면 다시 입력). 탭 +1', rule, self.pg)
            else:
                self.run.rec('경고창', f'{self.flow} · {where} 뜬 경고창(누르지 않았는데)', status, ' / '.join(new)[:400], rule, self.pg)
        return new

    def tap(self, loc, label, info=None, expect_change=True, wait=10.0, need_inview=True, rule_scope='next'):
        """규칙 a·d·e·f 를 한 번에 판정. 반환 dict(ok, dialog, changed, url, arrived)."""
        pg = self.pg
        info = info or loc.evaluate(IN_VIEW_JS)
        res = dict(ok=True, dialog=None, changed=False, arrived=None, url=pg.url)
        self.flush_dialogs(f'{label} 누르기 전')
        if need_inview and not info.get('inview') and (info.get('bottom') or 0) <= 0 and info.get('vis', True):

            try: loc.scroll_into_view_if_needed(timeout=5000); info = loc.evaluate(IN_VIEW_JS)
            except Exception: pass
        if need_inview and not info.get('inview'):
            self.run.rec('손님시점', f'{self.flow} · {label} 버튼 첫 화면 안', 'FAIL', f"버튼 '{info.get('text')}' top={info.get('top')} bottom={info.get('bottom')} 화면높이={info.get('h')} (스크롤해야 보임)", 'f', pg)
            res['ok'] = False
            try: loc.scroll_into_view_if_needed(timeout=5000)
            except Exception: pass
        nd, sig0, url0, arr0, pop0 = len(self.dialogs), page_sig(pg), pg.url, len(self.guard.arrived), len(self.popups)
        try:
            if self.mobile:
                loc.tap(timeout=8000)
            else:
                loc.click(timeout=8000)
        except Exception as e:

            again = False
            if getattr(self, 'unblock', None) and not getattr(self, '_unblocking', False):
                self._unblocking = True
                try:
                    if self.unblock(self):
                        (loc.tap if self.mobile else loc.click)(timeout=8000); again = True
                except Exception:
                    again = False
                finally:
                    self._unblocking = False
            if not again:
                try:
                    sold = pg.evaluate("()=>{const t=(document.body.innerText||'');return /재고가 없습니다|품절된 상품|일시품절|SOLD ?OUT/i.test(t)}")
                except Exception:
                    sold = False
                self.run.rec('구매경로', f'{self.flow} · {label} 누르기', 'FAIL', ('[화면에 품절 문구 있음 — 품절 상품이면 재고 탓] ' if sold else '') + f'실제 탭 불가(가려짐·안 보임): {str(e)[:150]}', 'a', pg)
                res['ok'] = False; return res
        self.taps += 1
        t0 = time.time()
        while time.time() - t0 < wait:
            pg.wait_for_timeout(500)
            if len(self.dialogs) > nd or len(self.guard.arrived) > arr0 or len(self.popups) > pop0:
                break
            try:
                if pg.url != url0:
                    pg.wait_for_load_state('load', timeout=20000); break
            except Exception:
                pass
            if time.time() - t0 > 2.5 and page_sig(pg) != sig0:
                break
        pg.wait_for_timeout(1200)
        if len(self.dialogs) > nd:
            res['dialog'] = ' / '.join(self.dialogs[nd:])
        if len(self.guard.arrived) > arr0:
            res['arrived'] = self.guard.arrived[arr0:]
        try:
            res['url'] = pg.url
        except Exception:
            pass
        res['changed'] = bool(res['dialog'] or res['arrived'] or len(self.popups) > pop0 or res['url'] != url0 or page_sig(pg) != sig0)
        if res['url'] != url0:
            self.screens += 1
        self.seen = len(self.dialogs)
        if res['dialog'] and getattr(self, 'accept_confirm', False) and all(x.startswith('confirm') and '장바구니' in x for x in self.dialogs[nd:]):
            self.run.rec('경고창', f'{self.flow} · {label} 뒤 확인창', 'WARN', res['dialog'] + ' (장바구니 이동 확인 — 확인 눌러 진행)', 'd', pg)
        elif res['dialog'] and getattr(self, 'member', False) and all(x.startswith('confirm') and '장바구니' in x and '동일' in x for x in self.dialogs[nd:]):


            self.run.rec('경고창', f'{self.flow} · {label} 뒤 확인창(시험 회원 장바구니 잔여)', 'WARN', res['dialog'][:160] + ' — 시험 회원 장바구니에 남은 상품 탓(몰 결함 아님). 취소(이 상품만 구매)로 진행', 'd', pg)
        elif res['dialog']:
            self.run.rec('경고창', f'{self.flow} · {label} 누르자 경고창', 'FAIL', res['dialog'], 'd', pg)
            res['ok'] = False
        elif expect_change and not res['changed']:
            self.run.rec('구매경로', f'{self.flow} · {label} 눌러도 반응 없음', 'FAIL', f'{wait:.0f}초 안에 이동·화면 변화·결제창 없음 URL={_short(pg.url)}', 'e', pg)
            res['ok'] = False
        return res

    def metrics(self):
        return dict(taps=self.taps, screens=self.screens, sec=round(time.time() - self.t_start, 1), typed=self.fields_typed)
