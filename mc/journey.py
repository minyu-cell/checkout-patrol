"""Customer journey: product page -> options -> cart/buy -> order form -> payment window, with blocker detection."""
import re, time
from .core import Guard, Tapper, new_context, find_primary, find_by_text, IN_VIEW_JS, DEVICES, _short, PG_METHODS, LOGIN_KINDS, js_status
from . import rules as RU

num = lambda s: int(re.sub(r'[^0-9]', '', str(s or '')) or 0)


def at(url, part):
    from urllib.parse import urlparse
    return part in urlparse(url or '').path

def _path(url):
    from urllib.parse import urlparse
    return urlparse(url or '').path.rstrip('/')


def _origin(pg, base):
    """지금 화면의 몰 주소(프로토콜+호스트). 몰이 m. 모바일 주소로 넘기면 쿠키(장바구니·주문서)가 그 주소에 있으므로 다음 이동도 그 주소로 한다."""
    from urllib.parse import urlparse
    u = urlparse(pg.url or '')
    return f'{u.scheme}://{u.netloc}' if u.scheme in ('http', 'https') and u.netloc and 'chrome-error' not in pg.url else base


LCP_JS = """()=>new Promise(r=>{let v=0;try{new PerformanceObserver(l=>{for(const e of l.getEntries())v=Math.max(v,e.startTime)}).observe({type:'largest-contentful-paint',buffered:true})}catch(e){return r(-1)}setTimeout(()=>r(Math.round(v)),300)})"""


FILL = [
    (r'^(rname|oname)(_\d+)?$', '점검테스트'),
    (r'(^|_)(r|o)?phone\d?(_\d+)?$|^c_rphone$|mobile', None),
    (r'^(oemail1|email1|oemail)$', 'patrol'),
    (r'^(oemail2|email2)$', 'example.com'),
    (r'order_password', 'Test!0000'),
    (r'^(raddr2|addr2)(_\d+)?$', '1층'),
]
SKIP_FILL = re.compile(r'allat_account_nm|pname|bankaccount|account_nm|coupon|mileage|point|search|keyword|card|cvc|gift|_message|omessage|ship_message', re.I)
KEEP_IDS = ['rname', 'rzipcode1', 'raddr1', 'raddr2', 'rphone2_1', 'rphone2_2', 'rphone2_3', 'c_rphone', 'rphone1_1', 'rphone1_2', 'rphone1_3']


class Journey:
    def __init__(self, run, browser_for, brand):
        self.run, self.browser_for, self.b = run, browser_for, brand
        self.base = brand['base'].rstrip('/')
        self.sel = brand['sel']
        self.ck = brand.get('checkout', {})
        self.patches = []
        self.no_order = (not brand.get('own', True))
        self.variant = None


    def _ctx(self, dev, mode='safe'):
        g = Guard(mode)
        c = new_context(self.browser_for(DEVICES[dev]['engine']), dev, self.run, g)
        for rx, fn in self.patches:
            c.route(rx, fn)
        if self.variant and self.variant.get('cookies'):

            from urllib.parse import urlparse
            host = urlparse(self.base).hostname
            c.add_cookies([dict(name=k, value=str(v), domain=host, path='/') for k, v in self.variant['cookies'].items()])
        g.failed_docs = []
        c.on('requestfailed', lambda rq: g.failed_docs.append(f'{rq.url[:150]} ({rq.failure})') if rq.resource_type == 'document' else None)
        return c, g

    def landing_url(self, prod):
        q = self.b.get('landing_query', '')
        p = prod['path']
        return self.base + p + (('&' if '?' in p else '?') + q if q else '')

    def open_product(self, tp, prod, measure=False):
        pg = tp.pg
        t0 = time.time()
        r = pg.goto(self.landing_url(prod), wait_until='load', timeout=90000)
        load_s = time.time() - t0
        pg.wait_for_timeout(3500)
        self.run.step(tp.flow, '랜딩', pg)
        tp.unblock = self.dismiss_overlays
        self.dismiss_overlays(tp)
        if measure:
            lcp = -1
            try: lcp = pg.evaluate(LCP_JS)
            except Exception: pass
            st = 'INFO' if lcp < 0 else ('PASS' if lcp <= 4000 else ('WARN' if lcp <= 6000 else 'FAIL'))
            self.run.rec('랜딩', f'{tp.dev} 상품{prod["no"]} 로딩', st, f'LCP={lcp}ms load={load_s:.1f}s status={r.status if r else None} (기준 LCP≤4초, WebKit=-1 측정불가)', 'x', pg if st != 'PASS' else None)
            self.run.metrics.setdefault('lcp', {})[f'{tp.dev}_{prod["no"]}'] = lcp

            px = dict(tp.guard.pixels)
            self.run.metrics.setdefault('pixels', {})[f'{tp.dev}_{prod["no"]}'] = px
            self.run.rec('추적태그', f'{tp.dev} 상품{prod["no"]} 랜딩 추적 요청', 'INFO' if px else 'WARN', (' · '.join(f'{k} {v}건' for k, v in px.items()) if px else '랜딩에서 메타·구글·네이버·클래리티 추적 요청이 하나도 안 나감') + ' (요청 발생만 봄 — 이벤트 종류·값은 미확인)', 's')
        return r

    def detail_total(self, pg):
        js = """(sels)=>{for(const s of sels){for(const e of document.querySelectorAll(s)){if(e.getClientRects().length&&/\\d/.test(e.innerText)){const m=e.innerText.replace(/\\s/g,'').match(/([\\d,]+)원/);if(m)return m[1]}}}return ''}"""
        try:
            v = num(pg.evaluate(js, self.sel.get('detail_total', ['#totalPrice', '.totalPrice', '#span_product_price_text'])))
            if not v:
                v = num(pg.evaluate("()=>{const m=document.querySelector('meta[property=\"product:sale_price:amount\"],meta[property=\"product:price:amount\"]');return m?m.content:''}"))
            return v
        except Exception:
            return 0

    def tap_buy_open(self, tp, prod):
        """상품 화면에서 '구매하기'(옵션 시트 열기 또는 바로구매). 첫 화면에 없으면 손님처럼 한 화면씩 내려 찾는다(랜딩 첫 화면 = WARN)."""
        pg = tp.pg
        sels = self.sel['buy_open']
        loc, info = find_primary(pg, sels, self.sel.get('buy_open_text'))
        if loc and info['inview'] and info['covered'] and self.close_cover(tp, loc):
            loc, info = find_primary(pg, sels, self.sel.get('buy_open_text'))
        stuck = False
        below_ok = bool(self.b.get('buy_below_fold_ok'))
        if not (loc and info['inview'] and not info['covered']):

            _hid = bool(loc and info['inview'] and info['covered'])
            self.run.rec('랜딩', f'{tp.flow} 첫 화면 구매 버튼', 'WARN' if (_hid or not below_ok) else 'INFO', (f'첫 화면(높이 {pg.viewport_size["height"]})에 구매 버튼이 있지만 팝업·레이어에 가려져 못 누름 {info}' if _hid else f'첫 화면(높이 {pg.viewport_size["height"]})에 구매 버튼 없음 — 스크롤해야 보임' + (' (몰 설정 buy_below_fold_ok: 의도)' if below_ok else '') + f' {info}'), 'f', pg if (_hid or not below_ok) else None)
            for _ in range(14):
                pg.evaluate('window.scrollBy(0, Math.round(innerHeight*0.8))'); pg.wait_for_timeout(900)
                loc, info = find_primary(pg, sels, self.sel.get('buy_open_text'))
                if loc and info['inview'] and info['covered']:
                    if self.close_cover(tp, loc):
                        loc, info = find_primary(pg, sels, self.sel.get('buy_open_text'))
                    else:
                        stuck = True; break
                if loc and info['inview'] and not info['covered']:
                    break
            y = pg.evaluate('scrollY'); hh = pg.viewport_size['height']
            if stuck:
                return tp.tap(loc, '구매하기', info)
            self.run.metrics.setdefault('buy_scroll', {})[tp.flow] = y

            found = bool(loc and info['inview'])
            st = 'FAIL' if y > hh * 2 else ('WARN' if y > hh * 0.5 else 'INFO')
            if below_ok:
                st = 'FAIL' if not found else ('WARN' if y > hh * 2 else 'INFO')
            self.run.rec('손님시점' if st == 'FAIL' else '랜딩', f'{tp.flow} 구매 버튼이 처음 보이는 스크롤', st, (f'{y}px = 약 {y / hh:.1f}화면 내려야 구매 버튼이 보임(기준 2화면 이내)' + (' (몰 설정 buy_below_fold_ok: 첫 화면에 안 띄움 = 의도)' if below_ok else '')) if found else f'{y}px 내려도 못 찾음', 'f', pg if st == 'FAIL' else None)
        elif tp.flow.endswith('바로구매'):
            self.run.rec('랜딩', f'{tp.flow} 첫 화면 구매 버튼', 'PASS', f"'{info['text']}' bottom={info['bottom']}/{info['h']}")
        if not loc:
            self.run.rec('구매경로', f'{tp.flow} 구매 버튼', 'FAIL', '보이는 구매 버튼 없음', 'a', pg); return None
        return tp.tap(loc, '구매하기', info)

    def close_cover(self, tp, target):
        """구매 버튼을 덮은 팝업·레이어 = 손님이 X/닫기를 눌러야 함(탭 +1, WARN 기록). 덮은 요소 안의 보이는 닫기 버튼만 누른다."""
        pg = tp.pg
        cov = target.evaluate("""(e)=>{const r=e.getBoundingClientRect();let t=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);let box=t;
            while(box&&box!==document.body){const cs=getComputedStyle(box);if(cs.position==='fixed'||cs.position==='absolute'&&box.offsetWidth>innerWidth*0.6)break;box=box.parentElement}
            if(!box||box===document.body)return null;box.setAttribute('data-mc-cover','1');return {cls:String(box.className||box.id).slice(0,50),txt:(box.innerText||'').trim().replace(/\\s+/g,' ').slice(0,40)}}""")
        if not cov:
            return False
        loc, info = find_primary(pg, ['[data-mc-cover] [class*=close]', '[data-mc-cover] button[aria-label*=닫]', '[data-mc-cover] a:has-text("닫기")', '[data-mc-cover] button:has-text("닫기")', '[data-mc-cover] button:has-text("×")', '[data-mc-cover] a:has-text("×")', '[class*=close]:visible'])
        if not loc:

            if self.dismiss_overlays(tp):
                return True
            if not getattr(tp, '_cover_fail', False):
                tp._cover_fail = True
                self.run.rec('손님시점', f'{tp.flow} 구매 버튼 가린 팝업', 'FAIL', f'닫기 버튼 못 찾음 {cov}', 'f', pg)
            return False
        _kn = self.known_popup(cov['txt'])
        self.run.rec('손님시점' if not _kn else '랜딩', f'{tp.flow} 구매 버튼 가린 팝업', 'INFO' if _kn else 'WARN', f"'{cov['txt']}'({cov['cls']}) 팝업이 구매 버튼을 덮음 → 닫기 1탭" + (f' (몰 설정 known_popups: {_kn} = 유지 결정)' if _kn else ''), 'f', None if _kn else pg)
        tp.tap(loc, '팝업 닫기', info, expect_change=True, wait=3)
        return True

    OPT_EMPTY_JS = """()=>{const out=[];const seen=new Set();
      for(const e of document.querySelectorAll('select[id^=product_option_id], [product_option_area], [ec-dev-id^=product_option_id]')){
        if(e.getAttribute('required')!=='true'||seen.has(e))continue;seen.add(e);
        if(e.tagName==='SELECT'){if(!e.value||e.value==='*'||e.value==='**'){const o=[...e.options].find(o=>o.value&&o.value!=='*'&&o.value!=='**'&&!o.disabled&&!/품절|sold\\s*out/i.test(o.text));
            out.push({kind:'select',id:e.id,vis:!!(e.getClientRects().length&&e.offsetWidth),val:o?o.value:'',txt:o?o.text.trim().slice(0,24):''})}}
        else{if(!e.querySelector('input:checked, li.ec-product-selected, li.selected, li.on')){const id=e.getAttribute('ec-dev-id')||'';out.push({kind:'list',id:id,vis:!!e.getClientRects().length})}}}
      return out}"""

    def pick_option(self, tp, back_top=False):
        pg = tp.pg
        first = pg.evaluate(self.OPT_EMPTY_JS)
        if not first:
            return False
        said = ''
        for _ in range(4):
            emp = pg.evaluate(self.OPT_EMPTY_JS)
            if not emp:
                break
            o = emp[0]; done = False
            loc, info = find_primary(pg, self.sel.get('option_choice', ['.bb-choice-btn', '.opt-btn', 'ul[option_style] li a', '.ec-product-button li a']))
            if loc:
                tp.tap(loc, '옵션(구성) 고르기', info, expect_change=False, wait=2, need_inview=False); said = said or (info.get('text') or '')[:30]; done = True
            elif o['kind'] == 'list' and o['id']:
                loc, info = find_primary(pg, [f'[ec-dev-id="{o["id"]}"] li label', f'[ec-dev-id="{o["id"]}"] li a', f'[ec-dev-id="{o["id"]}"] li'])
                if loc:
                    tp.tap(loc, '옵션(구성) 고르기', info, expect_change=False, wait=2, need_inview=False); said = said or (info.get('text') or '')[:30]; done = True
            elif o['kind'] == 'select' and o['vis'] and o['val']:
                try:
                    pg.locator('#' + o['id']).select_option(value=o['val'], timeout=5000); tp.taps += 2; pg.wait_for_timeout(1500); said = said or o['txt']; done = True
                except Exception:
                    pass
            if not done:
                break
            left = pg.evaluate(self.OPT_EMPTY_JS)
            if left and left[0].get('id') == o.get('id'):
                break
        ok = not pg.evaluate(self.OPT_EMPTY_JS)
        if not ok and said:
            try:
                ok = bool(pg.evaluate("()=>document.querySelectorAll('#totalProducts .option_product, tbody.option_products tr, .option_products .option_product, [class*=option_box]').length>0"))
            except Exception:
                pass
        if back_top:
            pg.evaluate('window.scrollTo(0,0)'); pg.wait_for_timeout(500)
        self.run.rec('옵션', f'{tp.flow} 필수 옵션 고르기', 'INFO' if ok else 'WARN', (f"기본 선택 없음 → 손님이 '{said}' 고름(+1)" if said else '기본 선택 없음 — 점검기가 고를 수 있는 옵션 칸을 못 찾음') + ('' if ok else ' — 옵션 값이 안 들어감(이 뒤 구매 버튼 경고는 점검기 탓일 수 있음)'), 'b')
        return ok

    def dismiss_overlays(self, tp):
        """첫 화면을 덮은 팝업(쿠폰·앱 설치·가입 유도) = 손님이 닫아야 구매 버튼에 닿는다. 화면 가운데·아래를 덮은 고정 레이어가 있으면 보이는 닫기 버튼을 실제로 탭(최대 3번), WARN 1줄(탭 수)."""
        pg = tp.pg; closed = []
        js = """()=>{document.querySelectorAll('[data-mc-pop]').forEach(e=>e.removeAttribute('data-mc-pop'));const all=document.querySelectorAll('*').length;
          for(const [fx,fy] of [[0.5,0.5],[0.5,0.85]]){const t=document.elementFromPoint(innerWidth*fx,innerHeight*fy);let box=null;
            for(let n=t;n&&n!==document.body&&n!==document.documentElement;n=n.parentElement){if(getComputedStyle(n).position==='fixed')box=n}
            if(!box)continue;const r=box.getBoundingClientRect();if(r.width*r.height<innerWidth*innerHeight*0.2)continue;
            if(box.querySelectorAll('*').length>all*0.5)continue;
            const tx=(box.innerText||'').trim().replace(/\\s+/g,' ');if(r.height<150&&/구매|BUY|장바구니|결제/i.test(tx))continue;
            box.setAttribute('data-mc-pop','1');return {txt:tx.slice(0,36),cls:String(box.className||box.id).slice(0,30)}}return null}"""
        for _ in range(3):
            try:
                cov = pg.evaluate(js)
            except Exception:
                break
            if not cov:
                break
            loc, info = find_primary(pg, ['[data-mc-pop] [class*=close i]', '[data-mc-pop] [aria-label*=닫]', '[data-mc-pop] [aria-label*=close i]', '[data-mc-pop] button:has-text("닫기")', '[data-mc-pop] a:has-text("닫기")',
                                          '[data-mc-pop] :text("웹으로")', '[data-mc-pop] :text("오늘 하루")', '[data-mc-pop] :text("다시 보지")', '[data-mc-pop] :text-is("×")', '[data-mc-pop] :text-is("X")',
                                          '[class*=close i]', '[aria-label*=닫]', '[aria-label*=close i]', 'button:has-text("닫기")', 'a:has-text("닫기")', 'img[alt*=닫기]', 'img[alt*=close i]'])
            if not (loc and info['inview'] and not info['covered']):
                break
            r = tp.tap(loc, '첫 화면 팝업 닫기', info, expect_change=False, wait=2, need_inview=False)
            closed.append(cov['txt'] or cov['cls'])
            pg.wait_for_timeout(600)
            if r['url'] != pg.url or not r['ok']:
                break
        if closed:

            new = [c for c in closed if not self.known_popup(c)]
            self.run.rec('랜딩', f'{tp.flow} 첫 화면 팝업', 'WARN' if new else 'INFO', f"첫 화면을 덮은 팝업 {len(closed)}개를 손님이 닫아야 함(탭 +{len(closed)}): " + ' | '.join(closed) + (f' — 새 팝업 {len(new)}개(몰 설정 known_popups 에 없음)' if new and self.b.get('known_popups') else ('' if new else ' (몰 설정 known_popups: 유지 결정)')), 'f')
        return len(closed)

    def known_popup(self, txt):
        """몰 설정 known_popups(운영자가 유지하기로 한 팝업의 문구 일부) 중 txt 에 들어 있는 첫 문구. 없으면 ''."""
        t = re.sub(r'\s+', '', txt or '')
        for k in (self.b.get('known_popups') or []):
            if re.sub(r'\s+', '', k) and re.sub(r'\s+', '', k) in t:
                return k
        return ''

    def go_buy(self, tp, prod, mode='direct'):
        """구매하기 → (시트) → 바로구매/장바구니. 반환 True = 주문서/장바구니 다음 화면까지 감."""
        pg = tp.pg
        self.pick_option(tp, back_top=True)
        dtot0 = self.detail_total(pg); self._dtot = dtot0
        if mode == 'cart':
            loc, info = find_primary(pg, self.sel['cart'], self.sel.get('cart_text'))
            if loc and info['inview'] and not info['covered']:
                self._dtot = dtot0; tp.accept_confirm = True
                r2 = tp.tap(loc, '장바구니 담기', info); self.run.step(tp.flow, '담기 뒤', pg)
                return r2['ok'] or r2['changed']
        r = self.tap_buy_open(tp, prod)
        if not r or not r['ok'] and not r['changed']:
            return False
        if at(pg.url, 'orderform') or r.get('arrived'):
            return True

        if _path(pg.url) != _path(self.landing_url(prod)) and mode == 'direct':
            self._dtot = dtot0
            return True
        if _path(pg.url) != _path(self.landing_url(prod)) and mode == 'cart':

            try:
                pg.goto(self.landing_url(prod), wait_until='domcontentloaded', timeout=60000); pg.wait_for_timeout(1800)
            except Exception:
                pass
            self.pick_option(tp, back_top=True)
            loc, info = find_primary(pg, self.sel['cart'], self.sel.get('cart_text'))
            if not loc:
                self.run.rec('장바구니', f'{tp.flow} 장바구니 버튼', 'INFO', '구매 시트·상품 화면에 장바구니 버튼 없음(이 몰엔 장바구니 경로 없음)'); return False
            if not info['inview']:
                try:
                    loc.scroll_into_view_if_needed(timeout=5000); pg.wait_for_timeout(700)
                    info = loc.evaluate(IN_VIEW_JS)
                except Exception:
                    pass
            tp.accept_confirm = True
            r2 = tp.tap(loc, '장바구니 담기', info); self.run.step(tp.flow, '담기 뒤', pg)
            return r2['ok'] or r2['changed']
        self.run.step(tp.flow, '구매시트', pg)
        self.pick_option(tp)
        self._dtot = self.detail_total(pg) or dtot0
        key = 'buy_submit' if mode == 'direct' else 'cart'
        loc, info = find_primary(pg, self.sel[key], self.sel.get(key + '_text'))
        if not loc and mode == 'cart':
            self.run.rec('장바구니', f'{tp.flow} 장바구니 버튼', 'INFO', '구매 시트·상품 화면에 장바구니 버튼 없음(이 몰엔 장바구니 경로 없음)'); return False
        if not loc:
            self.run.rec('구매경로', f'{tp.flow} 시트 안 바로구매 버튼', 'FAIL', '보이는 버튼 없음', 'a', pg); return False
        if mode == 'cart':
            tp.accept_confirm = True
        r2 = tp.tap(loc, '바로구매' if mode == 'direct' else '장바구니 담기', info)
        self.run.step(tp.flow, '구매 누른 뒤', pg)

        if mode == 'direct' and r2.get('dialog') and _path(pg.url) == _path(self.landing_url(prod)) and not r2.get('arrived'):
            return False
        return r2['ok'] or r2['changed']

    def pass_interstitials(self, tp, who='guest'):
        """구매하기 뒤 주문서 전 끼는 화면 = 규칙 c FAIL. 경로 끝까지 보기 위해 손님이 누를 버튼(비회원 구매)을 첫 화면에서 찾아 누른다."""
        pg = tp.pg
        if not at(pg.url, 'orderform') and at(pg.url, 'login'):

            t0 = time.time(); u0 = _short(pg.url)
            while time.time() - t0 < 8 and not at(pg.url, 'orderform'):
                pg.wait_for_timeout(400)
            if at(pg.url, 'orderform'):
                sec = round(time.time() - t0, 1)
                self.run.rec('구매경로', f'{tp.flow} 구매하기→주문서 직행', 'PASS' if sec <= 3 else 'WARN',
                             f'로그인 화면을 탭 없이 자동 통과({sec}초, {u0})' + ('' if sec <= 3 else ' — 빈 화면이 3초 넘게 보임'), 'c', None if sec <= 3 else pg)
                return True
        app = [a for a in tp.guard.arrived if a[0] in ('kakao_login', 'app') or 'kauth.kakao.com' in a[1]] or [('app', f) for f in getattr(tp.guard, 'failed_docs', []) if 'kauth.kakao.com' in f] or [('app', f) for f in getattr(tp.guard, 'failed_docs', []) if re.match(r'(intent|kakaotalk|kakao\w*):', f)]
        if (pg.url.startswith('chrome-error') or 'kauth.kakao.com' in pg.url or 'accounts.kakao.com' in pg.url) and app:


            self.run.rec('구매경로', f'{tp.flow} 구매하기→카카오 자동 로그인 앱 호출', 'WARN',
                         f'구매하기 뒤 카카오 앱 호출 {app[0][1][:90]} — 카톡 안에서 동의·로그인 화면이 끼는지 자동으로 못 봄(실폰 확인 필요)', 'c', pg)
            tp.app_handoff = True
            return False
        for i in range(3):
            if at(pg.url, 'orderform'):
                if i == 0:
                    self.run.rec('구매경로', f'{tp.flow} 구매하기→주문서 직행', 'PASS', '끼는 화면 없음(로그인·가입·연동 화면 0)', 'c')
                return True
            if who == 'member' and at(pg.url, 'login'):

                self.run.rec('구매경로', f'{tp.flow} 구매하기→주문서 사이 끼는 화면', 'FAIL', f'회원으로 로그인한 상태인데 주문서 대신 {_short(pg.url)} — 로그인이 풀렸거나 다시 로그인하라는 화면', 'c', pg)
                return False
            keep = self.login_screen_kept(tp) if (i == 0 and at(pg.url, 'login') and self.b.get('login_screen_ok')) else None
            if keep:
                self.run.rec('구매경로', f'{tp.flow} 구매하기→주문서 사이 끼는 화면', keep[0], f'주문서 대신 {_short(pg.url)} — ' + keep[1], 'c', pg)
            else:
                self.run.rec('구매경로', f'{tp.flow} 구매하기→주문서 사이 끼는 화면', 'FAIL', f'주문서 대신 {_short(pg.url)} — 손님이 한 번 더 골라야 함' + (f' | 실패한 이동 {tp.guard.failed_docs[-2:]}' if pg.url.startswith('chrome-error') else ''), 'c', pg)
            self.run.step(tp.flow, f'끼는화면{i + 1}', pg)
            if at(pg.url, 'login'):
                loc, info = find_primary(pg, self.sel['guest_btn'], self.sel.get('guest_text'))
                if not loc:
                    self.run.rec('구매경로', f'{tp.flow} 로그인 화면 비회원 구매 버튼', 'FAIL', '보이는 비회원 구매 버튼 없음', 'c', pg); return False
                r = tp.tap(loc, '비회원 구매', info)
                if not r['ok'] and not r['changed']:
                    return False
            else:
                return False
        return at(pg.url, 'orderform')

    def login_screen_kept(self, tp):
        """몰 설정 login_screen_ok(로그인 화면을 일부러 유지하는 몰용) 전용 판정."""
        pg = tp.pg
        g_loc, g = find_primary(pg, self.sel['guest_btn'], self.sel.get('guest_text'))
        k_loc, k = find_primary(pg, (self.b.get('kakao') or {}).get('login_btn') or ['.btnKakao', 'a[onclick*=kakao i]'])
        if not k_loc:
            k_loc, k = find_by_text(pg, r'카카오', 'a, button, input[type=button], [role=button], [class*=kakao i], [onclick*=kakao i]')
        def pos(name, loc, info):
            if not loc:
                return False, f'{name} 버튼 없음'
            ok = bool(info.get('inview') and not info.get('covered'))
            return ok, f"{name} '{(info.get('text') or '')[:14]}' top={info.get('top')} bottom={info.get('bottom')}" + ('' if ok else (' (가려짐)' if info.get('covered') and info.get('inview') else ' (첫 화면 밖)'))
        ok_k, d_k = pos('카카오', k_loc, k); ok_g, d_g = pos('비회원', g_loc, g)
        h = (g or k or {}).get('h')
        det = f'로그인 화면 유지 몰(설정 login_screen_ok): {d_k} · {d_g} · 화면높이 {h}'
        if ok_k and ok_g:
            return 'WARN', det + ' — 두 버튼 다 첫 화면 안(손님 탭 +1)'
        return 'FAIL', det + ' — 로그인 화면을 유지하려면 카카오·비회원 버튼이 둘 다 첫 화면 안이어야 함'


    def member_login(self, tp, qa):
        """몰 설정 qa_member 회원으로 로그인 — 손님처럼 로그인 화면에서 아이디·비밀번호를 치고 보이는 로그인 버튼을 실제로 누른다(규칙 a). 반환 True = 로그인됨."""
        pg = tp.pg
        name = '회원 경로(로그인→바로구매→주문서→결제하기)'
        def skip(why, shot=True):
            self.run.rec('점검기', f'{tp.flow} 회원 로그인', 'WARN', f"{why} → 이 기기 회원 경로 미점검(몰 결함 아님, 시험 회원 {qa.get('id')}·키체인 {qa.get('keychain')} 확인)", 'a', pg if shot else None)
            return False
        try:
            import subprocess
            pw = subprocess.run(['security', 'find-generic-password', '-s', str(qa.get('keychain')), '-w'], capture_output=True, text=True, timeout=15).stdout.strip()
        except Exception:
            pw = ''
        if not (qa.get('id') and pw):
            return skip('키체인에서 시험 회원 비밀번호를 못 읽음', False)
        try:
            pg.goto(self.base + qa.get('login_url', '/member/login.html'), wait_until='load', timeout=60000); pg.wait_for_timeout(2500)
        except Exception as e:
            return skip(f'로그인 화면이 안 열림 {str(e)[:80]}')
        tp.unblock = self.dismiss_overlays
        idl = pg.locator('#member_id:visible, input[name=member_id]:visible'); pwl = pg.locator('#member_passwd:visible, input[name=member_passwd]:visible')
        if not (idl.count() and pwl.count()):
            return skip(f'로그인 화면({_short(pg.url)})에 아이디·비밀번호 칸이 안 보임')
        self.run.step(tp.flow, '회원 로그인 화면', pg)
        try:
            idl.first.fill(str(qa['id']), timeout=5000); pwl.first.fill(pw, timeout=5000); tp.fields_typed += 2
        except Exception as e:
            return skip(f'아이디·비밀번호 입력 실패 {str(e)[:80]}')


        try:
            pwl.first.evaluate("""(p)=>{document.querySelectorAll('[data-mc-login]').forEach(e=>e.removeAttribute('data-mc-login'));
              const root=p.closest('form')||p.closest('fieldset')||document;
              const c=[...root.querySelectorAll('a,button,input[type=submit],input[type=button],input[type=image]')].filter(e=>e.getClientRects().length&&e.offsetWidth>20);
              const tx=e=>((e.innerText||e.value||e.getAttribute('alt')||'').replace(/\\s+/g,''));
              const b=c.find(e=>/MemberAction\\.login\\(/.test(e.getAttribute('onclick')||'')&&!/kakao|naver|sns/i.test(e.getAttribute('onclick')||''))||c.find(e=>/^(로그인|LOGIN|Login)$/.test(tx(e)));
              if(b)b.setAttribute('data-mc-login','1')}""")
        except Exception:
            pass
        loc = pg.locator('[data-mc-login]').first
        if not pg.locator('[data-mc-login]').count():
            return skip('로그인 폼 안에 보이는 로그인 버튼 없음')

        LOGGED_JS = """()=>!!document.querySelector('a[href*="logout" i], [onclick*="logout" i]')||/로그아웃|LOGOUT/i.test((document.body&&document.body.innerText)||'')||(document.querySelectorAll('.xans-layout-statelogon').length>0&&document.querySelectorAll('.xans-layout-statelogoff').length===0)"""
        try:
            pre = bool(pg.evaluate(LOGGED_JS))
        except Exception:
            pre = False
        if pre:
            return skip('로그인 전 화면에 이미 로그인 표식이 보임 — 로그인 성공을 가릴 수 없음')
        nd, u0 = len(tp.dialogs), pg.url
        try:
            loc.scroll_into_view_if_needed(timeout=5000)
            (loc.tap if tp.mobile else loc.click)(timeout=8000); tp.taps += 1
        except Exception as e:
            return skip(f'로그인 버튼을 못 누름 {str(e)[:80]}')
        t0 = time.time(); ok = False
        while time.time() - t0 < 12:
            pg.wait_for_timeout(500)
            if len(tp.dialogs) > nd:
                break
            try:
                if pg.url != u0 and not at(pg.url, 'login'):
                    pg.wait_for_load_state('load', timeout=20000); break
            except Exception:
                pass
        pg.wait_for_timeout(1500)
        said = ' / '.join(tp.dialogs[nd:]); tp.seen = len(tp.dialogs)
        try:
            ok = (not said) and bool(pg.evaluate(LOGGED_JS))
        except Exception:
            ok = False
        if not ok:
            return skip(f"로그인 안 됨(화면에 로그아웃 표시 없음) — 지금 화면 {_short(pg.url)[:60]}" + (f" 경고창 '{said[:80]}'" if said else ''))
        tp.screens += 1
        self.run.rec('회원', f'{tp.flow} 시험 회원 로그인', 'INFO', f"로그인 화면에서 아이디·비밀번호 입력 → 로그인 1탭 → {_short(pg.url)[:60]} (시험 회원 {qa.get('id')})", 'a')
        self.clear_member_basket(tp, qa)
        return True

    def clear_member_basket(self, tp, qa):
        pg = tp.pg
        CNT = "()=>Math.max(document.querySelectorAll('input[id^=quantity_id]').length, document.querySelectorAll('input[id^=basket_chk_id]').length)"
        try:
            pg.goto(self.base + '/order/basket.html', wait_until='load', timeout=60000); pg.wait_for_timeout(1500)
            n0 = int(pg.evaluate(CNT) or 0)
            if not n0:
                return
            keep = getattr(tp, 'accept_confirm', False); tp.accept_confirm = True
            try:
                how = pg.evaluate("()=>{try{if(window.Basket&&typeof Basket.emptyBasket==='function'){Basket.emptyBasket();return 'emptyBasket'}}catch(e){return 'err '+e.message}return 'none'}")
                pg.wait_for_timeout(3500)
                try:
                    pg.wait_for_load_state('load', timeout=15000)
                except Exception:
                    pass
            finally:
                tp.accept_confirm = keep
            pg.goto(self.base + '/order/basket.html', wait_until='load', timeout=60000); pg.wait_for_timeout(1200)
            n1 = int(pg.evaluate(CNT) or 0)
            tp.seen = len(tp.dialogs)
            self.run.rec('점검기', f'{tp.flow} 시험 회원 장바구니 비우기', 'INFO' if n1 == 0 else 'WARN', f"앞선 점검이 남긴 장바구니 {n0}행 → {n1}행({how}) — 시험 회원 {qa.get('id')}" + ('' if n1 == 0 else ' · 못 비움: 회원 경로 금액·쿠폰 경고는 잔여 탓일 수 있음'), 'a')
        except Exception as e:
            tp.seen = len(tp.dialogs)
            self.run.rec('점검기', f'{tp.flow} 시험 회원 장바구니 비우기', 'WARN', f'장바구니 화면 확인 실패 {str(e)[:100]}', 'a')


    def read_keep(self, pg):
        try:
            return pg.evaluate("ids=>{const o={};for(const i of ids){const e=document.getElementById(i);if(e)o[i]=e.value||''}return o}", KEEP_IDS)
        except Exception:
            return {}

    def fill_customer(self, tp):
        """손님이 치는 칸만(이름·전화·주소·이메일·비번). 선택·체크박스·약관·결제수단은 기본값 그대로(규칙 b)."""
        pg = tp.pg
        ao = self.ck.get('addr_open')
        if ao:
            loc, info = find_primary(pg, [ao])
            if loc and (info.get('top') or 0) < 0:
                pg.evaluate('window.scrollTo(0,0)'); pg.wait_for_timeout(600); loc, info = find_primary(pg, [ao])
            if loc:
                tp.tap(loc, '배송지 입력 열기', info, expect_change=True)
        filled = 0
        inputs = pg.evaluate("""()=>[...document.querySelectorAll('input,textarea')].filter(e=>(e.type==='text'||e.type==='tel'||e.type==='email'||e.type==='password'||e.tagName==='TEXTAREA')&&e.getClientRects().length&&e.offsetWidth>0&&!e.readOnly&&!e.disabled&&!e.value).map(e=>({id:e.id,name:e.name,type:e.type,ml:e.maxLength}))""")
        for f in inputs:
            key = f['id'] or f['name']
            if not key or SKIP_FILL.search(key):
                continue
            val = None
            for rx, v in FILL:
                if re.search(rx, key, re.I):
                    val = v; break
            if val is None and re.search(r'phone|mobile', key, re.I):
                m = re.search(r'_(\d)$', key)
                val = {'1': '010', '2': '1234', '3': '5678'}.get(m.group(1)) if m else '01012345678'
            if val == 'patrol' and not pg.locator('#oemail2:visible, [name=oemail2]:visible, #email2:visible, [name=email2]:visible, select[id*=email]:visible').count():
                val = 'patrol@example.com'
            if val is None:
                continue
            sel = f'#{key}' if f['id'] else f'[name="{key}"]'
            try:
                pg.locator(sel).first.fill(val, timeout=4000); filled += 1
            except Exception:
                pass
        tp.fields_typed += filled


        try:
            o_empty = pg.evaluate("()=>{const e=document.querySelector('#oaddr1');return !!(e&&e.getClientRects().length&&e.offsetWidth&&!e.value)}")
        except Exception:
            o_empty = False
        if o_empty:
            self.search_address(tp, ['#btn_search_ozipcode', '#ozipcode1', '#oaddr1'], '주문자 주소검색')
            a2 = pg.locator('#oaddr2:visible')
            try:
                if a2.count() and not a2.first.input_value():
                    a2.first.fill('1층'); tp.fields_typed += 1
            except Exception:
                pass
        z = self.read_keep(pg)
        if not (z.get('rzipcode1') or z.get('raddr1')):
            self.search_address(tp)

            z = self.read_keep(pg)
            if ('raddr1' in z or 'rzipcode1' in z) and not (z.get('rzipcode1') or z.get('raddr1')):
                self.run.rec('점검기', f'{tp.flow} 배송지 주소 입력', 'WARN', '주소검색을 했는데 배송지 주소 칸이 비어 있음 = 점검기 입력 실패(몰 결함 아님) — 이 뒤 주소 경고창은 점검기 탓', 'a', pg)
        a2 = pg.locator('#raddr2:visible, [name="raddr2"]:visible')
        try:
            if a2.count() and not a2.first.input_value():
                a2.first.fill('1층'); tp.fields_typed += 1
        except Exception:
            pass
        sv = self.ck.get('addr_save')
        if sv:
            loc, info = find_primary(pg, [sv])
            if loc:
                r = tp.tap(loc, '배송지 저장', info)

                left = pg.evaluate("""()=>[...document.querySelectorAll('input')].filter(e=>e.getClientRects().length&&e.offsetWidth&&!e.value&&(e.required||/rname|phone|addr|zip|email/i.test(e.id||e.name))).map(e=>e.id||e.name)""")
                if left and r['ok']:
                    self.run.rec('주문서', f'{tp.flow} 배송지 저장 후 빈칸', 'WARN', f'저장 뒤에도 빈 필수 칸 {left[:6]} — 저장 막힘 가능', 'i', pg)
        self.run.step(tp.flow, '배송지 입력', pg)
        return filled

    def search_address(self, tp, sels=None, label='주소검색'):
        pg = tp.pg
        loc = info = None
        if not sels and not self.ck.get('addr_search'):
            loc, info = find_primary(pg, ['#btn_search_rzipcode'])
        if not loc:
            loc, info = find_primary(pg, sels or self.ck.get('addr_search', ['#btn_search_rzipcode', 'a:has-text("주소검색")', 'button:has-text("주소검색")', 'a:has-text("우편번호")', 'button:has-text("주소 검색")', '#rzipcode1', '#raddr1']))
        if not loc:
            self.run.rec('주문서', f'{tp.flow} {label} 버튼', 'WARN', '보이는 주소검색 버튼 없음', 'a', pg); return False
        n_pop = len(tp.popups)
        tp.tap(loc, label, info, expect_change=False, need_inview=False)
        target = None
        for _ in range(30):
            cands = list(pg.frames) + [p for p in tp.popups[n_pop:]] + [f for p in tp.popups[n_pop:] for f in p.frames]
            for f in cands:
                try:
                    if f != pg.main_frame and f.locator('input[type=text], input[type=search]').count() > 0 and ('postcode' in f.url or 'daum' in f.url or 'kakao' in f.url or 'juso' in f.url):
                        target = f; break
                except Exception:
                    pass
            if target: break
            pg.wait_for_timeout(500)
        if not target:
            self.run.rec('주문서', f'{tp.flow} 주소검색 창', 'FAIL', '주소검색 눌러도 우편번호 창이 안 뜸', 'e', pg); return False
        try:
            q = target.locator('input[type=text], input[type=search]').first
            q.fill('세종대로 110'); q.press('Enter'); pg.wait_for_timeout(3000)
            it = target.locator('text=/세종대로 110/').first
            it.click(timeout=8000); pg.wait_for_timeout(2500)
            tp.taps += 2; tp.fields_typed += 1
            return True
        except Exception as e:
            self.run.rec('주문서', f'{tp.flow} 주소 고르기', 'FAIL', str(e)[:150], 'e', pg); return False

    def pay_methods(self, pg):
        return pg.evaluate("""()=>[...document.querySelectorAll('input[name=addr_paymethod]')].map(i=>{const l=document.querySelector('label[for="'+i.id+'"]');
            return {v:i.value,id:i.id,checked:i.checked,label:((l&&l.innerText)||i.value).trim().slice(0,20),vis:!!((l&&l.getClientRects().length)||i.getClientRects().length)}})""")

    def choose_method(self, tp, m):
        pg = tp.pg
        loc, info = find_primary(pg, [f'label[for="{m["id"]}"]', f'#{m["id"]}'])
        if not loc:
            return False
        tp.tap(loc, f'결제수단 {m["label"]}', info, expect_change=False, wait=2, need_inview=False)
        return pg.evaluate("id=>{const e=document.getElementById(id);return !!(e&&e.checked)}", m['id'])

    AGREE_SEL = ['label[for="allAgree"]', 'label:has-text("모두 동의")', 'label:has-text("전체 동의")', 'label:has-text("전체동의")', 'label:has-text("모든 약관")', 'label:has-text("모두 확인")',
                 '#allAgree', 'input[id*=allAgree]', 'input[name*=allAgree]', 'label[for*=agree i]', 'input[type=checkbox][id*=agree i]', 'label:has-text("동의")']

    def tap_agree(self, tp):
        """경고창이 '동의'를 요구한 뒤 손님이 하는 탭 1번(전체 동의). 경고가 뜨기 전에는 절대 안 누른다(규칙 b)."""
        loc, info = find_primary(tp.pg, self.ck.get('agree', self.AGREE_SEL))
        if not loc:
            return False
        r = tp.tap(loc, '약관 동의(경고창이 요구)', info, expect_change=False, wait=2, need_inview=False)
        return not r['dialog']

    def fix_after_alert(self, tp, msg):
        """경고창이 요구한 것 1가지를 손님처럼 해 주고 이어간다(경고는 이미 FAIL 로 적혔다 — 규칙 b: 경고가 뜨기 전에는 절대 대신 해 주지 않는다)."""
        pg = tp.pg
        if re.search(r'동의', msg):
            if self.tap_agree(tp):
                self._agree_needed = True; return '약관 전체 동의 1탭'
            return ''
        if re.search(r'선택', msg):
            key = 'card' if re.search(r'카드', msg) else ('bank' if re.search(r'은행', msg) else '')
            hit = pg.evaluate("""(key)=>{document.querySelectorAll('[data-mc-fix]').forEach(e=>e.removeAttribute('data-mc-fix'));
                const ss=[...document.querySelectorAll('select')].filter(e=>!e.classList.contains('card-grid-sel')&&e.getClientRects().length&&e.offsetWidth&&!e.disabled&&(!e.value||e.selectedIndex<=0)&&e.options.length>1);
                let s=key?ss.find(e=>new RegExp(key,'i').test((e.id||'')+' '+(e.name||''))):null;
                if(!s){const pm=document.querySelector('input[name=addr_paymethod]:checked');const y=pm?(document.querySelector('label[for="'+pm.id+'"]')||pm).getBoundingClientRect().top:-1e9;s=ss.find(e=>e.getBoundingClientRect().top>=y)}
                if(!s)return '';s.setAttribute('data-mc-fix','1');return (s.id||s.name||'select')+' → '+(s.options[1].text||'').trim().slice(0,16)}""", key)
            if hit:
                try:
                    pg.locator('[data-mc-fix]').first.select_option(index=1, timeout=4000); tp.taps += 2; pg.wait_for_timeout(1500)
                    tp.seen = len(tp.dialogs)
                    return f'선택 칸 {hit}'
                except Exception:
                    return ''
            if key:
                loc, info = find_primary(pg, {'card': ['.card-grid .card-grid-btn', '.ec-paymethod-card label', 'label[for^="card_"]', '#payment_input_direct_card label'],
                                              'bank': ['label[for^="bank_"]', '[class*=bank] label']}[key])
                if loc:
                    r = tp.tap(loc, f'{"카드사" if key == "card" else "은행"} 고르기(경고창이 요구)', info, expect_change=False, wait=2, need_inview=False)
                    if not r['dialog']:
                        return f"버튼형 선택 칸 '{(info.get('text') or '')[:12]}' 1탭"
            return ''
        if re.search(r'입력', msg) and re.search(r'예금주|입금자|이름|성명', msg):
            hit = pg.evaluate("""()=>{document.querySelectorAll('[data-mc-fix]').forEach(e=>e.removeAttribute('data-mc-fix'));
                const s=[...document.querySelectorAll('input[type=text]')].find(e=>e.getClientRects().length&&e.offsetWidth&&!e.value&&!e.readOnly&&/pname|account_nm|bankaccount|depositor|owner/i.test((e.id||'')+' '+(e.name||'')));
                if(!s)return '';s.setAttribute('data-mc-fix','1');return s.id||s.name}""")
            if hit:
                try:
                    pg.locator('[data-mc-fix]').first.fill('점검테스트', timeout=4000); tp.fields_typed += 1
                    return f'입력 칸 {hit}'
                except Exception:
                    return ''
        return ''

    def pay_pos(self, tp, loc, when):
        try:
            m = loc.evaluate("""(e)=>{const r=e.getBoundingClientRect();let fx=false;for(let n=e;n&&n!==document.documentElement;n=n.parentElement){const p=getComputedStyle(n).position;if(p==='fixed'||p==='sticky'){fx=true;break}}
              const top=r.top+scrollY, vh=innerHeight, H=document.documentElement.scrollHeight;
              const above=(q)=>{let b=0;for(const i of document.querySelectorAll(q)){if(!i.getClientRects().length)continue;const y=i.getBoundingClientRect().bottom+scrollY;if(y<=top&&y>b)b=y}return b};
              const pm=document.querySelector('input[name=addr_paymethod]:checked');let pmY=0;if(pm){const l=document.querySelector('label[for="'+pm.id+'"]')||pm;if(l.getClientRects().length)pmY=l.getBoundingClientRect().bottom+scrollY}
              const txt=above('input[type=text],input[type=tel],input[type=email],input[type=password],textarea');
              return {fixed:fx,inview:r.top>=-1&&r.bottom<=vh+1,top:Math.round(top),vh:vh,formScreens:+(H/vh).toFixed(1),btnAtScreen:+(top/vh).toFixed(1),
                      fromPay:pmY&&pmY<=top?+((top-pmY)/vh).toFixed(1):null,fromInput:txt?+((top-txt)/vh).toFixed(1):null}}""")
        except Exception:
            return None
        self.run.metrics.setdefault('pay_btn', {})[f'{tp.flow}|{when}'] = m
        return m

    def press_pay(self, tp, method):
        """기본값 그대로 결제하기 → (확인 레이어) → 결제창 요청 도착까지. 규칙 b·d·e·f·h."""
        pg = tp.pg
        g = tp.guard
        no_pg = self.no_order or (method not in PG_METHODS)
        g.block_order = no_pg or g.mode == 'safe'
        g.armed = True
        stop_cash = no_pg
        a0 = len(g.arrived)
        new_arr = lambda: [a for a in g.arrived[a0:] if a[0] != 'pg_xhr'] or g.arrived[a0:]
        fixed_msgs = set()
        host0 = self._host(pg)
        for i in range(8):
            if len(g.arrived) > a0:
                return self._arrived(tp, method, new_arr()[-1:])


            h1 = self._host(pg)
            if i > 0 and host0 and h1 and h1 != host0:
                bad = [n for n in getattr(g, 'navs', []) if n.startswith('[')]
                return self._unreached(tp, '결제하기 뒤 몰 밖 화면으로 넘어감 — ' + (f'오류 응답 화면 {bad[-1]}' if bad else 'PG_HOSTS 목록 밖 결제창일 수 있음(mc/core.py 에 호스트 추가 검토)') + ', 실폰 확인')
            cl, ci = find_primary(pg, self.ck.get('confirm_btn', ['#ec-shop_btn_layer_payment', '.sheetpay-confirm-pay', '.ec-base-layer a:has-text("결제")', '.layerConfirm a:has-text("결제")']), r'결제|확인')
            if cl and i > 0:
                self.run.step(tp.flow, '주문정보 확인', pg)
                if stop_cash:
                    self.run.rec('결제', f'{tp.flow} 확인 레이어 도착', 'PASS', '주문 정보 확인 레이어까지(최종 버튼은 주문 생성이라 안 누름' + (', 주문 생성 금지 모드' if self.no_order else '') + ') ' + RU.STOP['cash'], 'h'); return True
                r2 = tp.tap(cl, '확인 레이어 결제하기', ci, wait=15)
                if r2['arrived']:
                    return self._arrived(tp, method, new_arr()[-1:])
                return self._unreached(tp, '확인 레이어 결제하기 뒤 결제창 요청 없음' + (f" 경고창 '{r2['dialog'][:60]}'" if r2['dialog'] else ''))
            if i > 0 and getattr(self, '_auto_after_select', False):
                self._auto_after_select = False
                pg.wait_for_timeout(1500)
                continue
            loc, info = find_primary(pg, self.ck.get('pay_btn', ['#orderFixItem .btnSubmit', '#btn_payment', 'a:has-text("결제하기")', 'button:has-text("결제하기")']), r'결제')
            if not loc:
                self.run.rec('결제', f'{tp.flow} 결제하기 버튼', 'FAIL', '보이는 결제하기 버튼 없음' + self._where(tp), 'a', pg); return False
            if i == 0:
                self.judge_pay_pos(tp, loc, info)
            r = tp.tap(loc, '결제하기' if i == 0 else f'결제하기({i + 1}번째)', info, wait=12, need_inview=False)
            if r['arrived']:
                return self._arrived(tp, method, new_arr()[-1:])
            if r['dialog']:
                msg = r['dialog']
                if msg not in fixed_msgs and len(fixed_msgs) < 4:
                    fixed_msgs.add(msg)
                    did = self.fix_after_alert(tp, msg)
                    if did:
                        self.run.rec('결제', f'{tp.flow} 경고창 뒤 이어감({len(fixed_msgs)})', 'INFO', f"경고창 '{msg[:50]}' 이 요구한 것을 손님처럼 해 줌: {did} (앞 FAIL 그대로, 뒤 단계 검증용)", 'b')
                        continue
                return self._unreached(tp, f"경고창 '{msg[:70]}'")
            if not r['changed']:
                return self._unreached(tp, '결제하기 무반응')

            need = pg.evaluate("""()=>{const s=[...document.querySelectorAll('select')].find(e=>!e.classList.contains('card-grid-sel')&&e.getClientRects().length&&e.offsetWidth&&!e.value&&e.getBoundingClientRect().top>=0&&e.getBoundingClientRect().bottom<=innerHeight);return s?{id:s.id,n:s.options.length}:null}""")
            if need and need.get('id') and not find_primary(pg, self.ck.get('confirm_btn', ['#ec-shop_btn_layer_payment']), r'결제|확인')[0]:
                hint = pg.evaluate("()=>[...document.querySelectorAll('.sheetpay-hint,.sheetpay-card-hint,[class*=hint]')].filter(e=>e.getClientRects().length).map(e=>e.innerText.trim()).join(' / ').slice(0,80)")
                self.run.rec('결제', f'{tp.flow} 결제하기 뒤 추가 선택 요구', 'WARN', f'경고창 없이 #{need["id"]} 선택 요구(안내: {hint or "없음"}) — 손님 탭 +1', 'b', pg)
                nd = len(tp.dialogs)
                pg.select_option('#' + need['id'], index=1); tp.taps += 1
                pg.wait_for_timeout(3000)
                if len(tp.dialogs) > nd:
                    tp.seen = len(tp.dialogs)
                    self.run.rec('경고창', f'{tp.flow} 카드사 고른 뒤 경고창', 'FAIL', ' / '.join(tp.dialogs[nd:]), 'd', pg); return self._unreached(tp, '카드사 고른 뒤 경고창')
                self._auto_after_select = True
                continue


            rad = pg.evaluate("""()=>{document.querySelectorAll('[data-mc-fix]').forEach(e=>e.removeAttribute('data-mc-fix'));
                const lab=r=>r.closest('label')||(r.id&&document.querySelector('label[for="'+r.id+'"]'))||r.parentNode;
                const rs=[...document.querySelectorAll('input[type=radio][name="directpay_card_code_select"]')].filter(r=>r.getClientRects().length||(lab(r)&&lab(r).getClientRects().length));
                if(!rs.length){const bs=[...document.querySelectorAll('.card-grid .card-grid-btn')].filter(b=>b.getClientRects().length);
                  if(!bs.length||bs.some(b=>b.getAttribute('aria-pressed')==='true'))return null;bs[0].setAttribute('data-mc-fix','1');
                  const h2=[...document.querySelectorAll('.cp-hint,.sheetpay-hint,.sheetpay-card-hint,[class*=cp-hint]')].filter(e=>e.getClientRects().length).map(e=>e.innerText.trim()).join(' / ').slice(0,80);
                  return {n:bs.length,hint:h2,name:(bs[0].innerText||'').trim().slice(0,12)}}
                if(rs.some(r=>r.checked))return null;
                const l=lab(rs[0]);(l&&l.getClientRects().length?l:rs[0]).setAttribute('data-mc-fix','1');
                const hint=[...document.querySelectorAll('.cp-hint,.sheetpay-hint,.sheetpay-card-hint,[class*=cp-hint]')].filter(e=>e.getClientRects().length).map(e=>e.innerText.trim()).join(' / ').slice(0,80);
                return {n:rs.length,hint:hint,name:((l&&l.innerText)||rs[0].value||'').trim().slice(0,12)}}""")
            if rad and not find_primary(pg, self.ck.get('confirm_btn', ['#ec-shop_btn_layer_payment']), r'결제|확인')[0]:
                self.run.rec('결제', f'{tp.flow} 결제하기 뒤 추가 선택 요구', 'WARN', f'경고창 없이 카드사(버튼 {rad["n"]}개 중 하나) 선택 요구(안내: {rad["hint"] or "없음"}) — 손님 탭 +1', 'b', pg)
                loc2 = pg.locator('[data-mc-fix]').first
                r3 = tp.tap(loc2, '카드사 고르기(안내가 요구)', None, expect_change=False, wait=8, need_inview=False)
                if r3['arrived']:
                    return self._arrived(tp, method, new_arr()[-1:])
                if r3['dialog']:
                    return self._unreached(tp, f"카드사 '{rad['name']}' 고른 뒤 경고창 '{r3['dialog'][:60]}'")
                self._auto_after_select = True
                continue
        if len(g.arrived) > a0:
            return self._arrived(tp, method, new_arr()[-1:])
        self.run.rec('결제', f'{tp.flow} 결제창 도착', 'FAIL', '결제하기를 여러 번 눌러도 결제창(PG) 요청이 안 나감', 'e', pg)
        return False

    def judge_pay_pos(self, tp, loc, info):
        """규칙 f(주문서 결제하기) — rules.PAYBTN_NOTE 참고. 화면 아래 고정이면 PASS, 아니면 '결제수단 고른 자리 → 버튼' 거리로 판정."""
        m = self.pay_pos(tp, loc, '결제하기 누르기 전') or {}
        if not m:
            return
        det = (f"옛 규칙(탭 순간 화면 밖=FAIL) 해당={not info.get('inview')} · 하단 고정={m['fixed']} · 주문서 길이 {m['formScreens']}화면 · 버튼 위치 {m['btnAtScreen']}화면째 · 결제수단→버튼 {m['fromPay']}화면 · 마지막 입력칸→버튼 {m['fromInput']}화면"
               f" (화면높이 {m['vh']}) | " + RU.PAYBTN_NOTE)
        far = max(x for x in (m.get('fromPay'), m.get('fromInput'), 0) if x is not None)
        if m['fixed']:
            st = 'PASS'
        elif far > RU.PAYBTN_WARN_SCREENS:
            st = 'WARN'
        else:
            st = 'PASS'
        self.run.rec('손님시점', f'{tp.flow} · 결제하기 버튼 위치', st, det, 'f', tp.pg if st == 'WARN' else None)

    @staticmethod
    def _host(pg):
        try:
            from urllib.parse import urlparse
            return re.sub(r'^(www|m)\.', '', urlparse(pg.url).hostname or '') if pg.url.startswith('http') else ''
        except Exception:
            return ''

    def _where(self, tp):
        """미도달·버튼 없음 행에 '지금 화면 주소 + 결제하기 뒤 지나간 문서 이동'을 붙인다 — 결제창이 PG_HOSTS 목록 밖 호스트면 여기서 보인다."""
        try:
            from urllib.parse import urlparse
            u = urlparse(tp.pg.url); here = (u.hostname or '') + u.path
        except Exception:
            here = '?'
        navs = list(dict.fromkeys(getattr(tp.guard, 'navs', [])))[-5:]
        return f' | 지금 화면 {here[:90]}' + (f" | 결제하기 뒤 이동: {' → '.join(navs)}" if navs else '')

    def _unreached(self, tp, why):
        """끝 행 — 결제창까지 못 간 흐름을 '안 본 것'으로 남긴다(행이 아예 없으면 보고서에서 미검증이 안 보인다)."""
        self.run.rec('결제', f'{tp.flow} 결제창 도착', 'WARN', f'미도달(미검증): {why} — 이 뒤 단계(결제창 요청·결제창 갔다 돌아옴)는 이번 실행에서 못 봄' + self._where(tp), 'h')
        return False

    def _arrived(self, tp, method, arr):
        kinds = {a[0] for a in arr}
        if kinds and kinds <= set(LOGIN_KINDS):

            self.run.rec('결제', f'{tp.flow} 결제창 도착', 'FAIL', f'결제하기 뒤 결제창 대신 로그인 화면 요청 {arr[0][1][:90]}', 'c', tp.pg); return False
        if 'order_submit' in kinds and (method not in PG_METHODS or self.no_order):
            self.run.rec('결제', f'{tp.flow} 주문 제출 직전', 'PASS', f'주문 생성 요청을 차단기가 막음(주문 안 생김) {arr[0][1][:90]}', 'h'); return True
        if 'order_submit' in kinds:
            self.run.rec('결제', f'{tp.flow} 결제창 도착', 'PASS', f'주문 제출 요청까지(차단) {arr[0][1][:90]}', 'h'); return True
        if kinds == {'pg_xhr'}:
            self.run.rec('결제', f'{tp.flow} 결제창 도착', 'WARN', f'결제창 화면 요청은 못 봄 — PG 로 가는 데이터 요청만 관찰(차단) {arr[0][1][:90]}', 'h', tp.pg); return False
        self.run.rec('결제', f'{tp.flow} 결제창 도착', 'PASS', f'{"/".join(sorted(kinds))} 화면 요청 도착(차단 — 인증화면 안 엶) {arr[0][1][:90]}', 'h')
        self.run.step(tp.flow, '결제창 도착', tp.pg)
        return True

    def check_orderform(self, tp, who='guest'):
        pg = tp.pg
        pg.wait_for_timeout(3000)
        tp.orderform_url = pg.url
        self.run.step(tp.flow, '주문서', pg)
        fld = pg.evaluate("()=>[...document.querySelectorAll('input,select,textarea')].filter(e=>e.type!=='hidden'&&e.type!=='radio'&&e.type!=='checkbox'&&e.getClientRects().length&&e.offsetWidth).length")
        tp.form_fields = fld

        f = pg.evaluate("""(s)=>{const t=q=>{for(const x of q){const e=document.querySelector(x);if(e&&e.textContent.trim())return e.textContent.trim()}return ''};return {prod:t(s.prod),total:t(s.total)}}""",
                        dict(prod=self.ck.get('prod_price', ['#total_product_base_price_id', '#total_order_price_view']), total=self.ck.get('total_price', ['#payment_total_order_sale_price_view', '#total_order_sale_price_view'])))
        d = getattr(self, '_dtot', 0)
        if d and num(f['prod']):
            same = num(f['prod']) == d

            st = 'PASS' if same else ('WARN' if who == 'member' else 'FAIL')
            self.run.rec('가격', f'{tp.flow} 상세 총액 = 주문서 상품금액', st, f'상세 {d:,} / 주문서 {f["prod"]} / 결제 {f["total"]}' + ('' if same or who != 'member' else ' — 회원 경로: 시험 회원 장바구니 잔여·동시 사용 탓일 수 있음(비회원 경로 행과 대조)'), 'p', pg if st != 'PASS' else None)
        else:
            self.run.rec('가격', f'{tp.flow} 상세 총액 = 주문서 상품금액', 'WARN', f'비교 못 함 — 상세 {d} / 주문서 {f["prod"]!r} (점검기 선택자 확인: brands detail_total·checkout prod_price)', 'p')
        tp.prices = f
        if tp.errors:
            self.run.rec('주문서', f'{tp.flow} JS 오류', js_status(tp.errors), ' | '.join(tp.errors[:3]), 'x', pg)


    def flow_direct(self, dev, prod, methods='default', reentry=False, measure=False, label='', member=None):
        """바로구매 → 주문서 → 결제수단별. methods='default'(기본 선택 그대로 1번) | 'all'."""
        flow = f'{dev}·상품{prod["no"]}·바로구매{label}'
        c, g = self._ctx(dev, 'safe' if self.no_order else 'pg')
        pg = c.new_page(); tp = Tapper(self.run, pg, c, g, dev, flow); tp.accept_confirm = False
        self._agree_needed = False
        who = 'member' if member else 'guest'
        tp.member = bool(member)
        try:
            if member and not self.member_login(tp, member):
                return
            self.open_product(tp, prod, measure)
            if not self.go_buy(tp, prod, 'direct'):
                return
            if not self.pass_interstitials(tp, who):
                if getattr(tp, 'app_handoff', False):
                    return
                self.run.rec('구매경로', f'{flow} 주문서 도착', 'FAIL', f'주문서 못 감 {_short(pg.url)}', 'c', pg); return
            self.check_orderform(tp, who)
            ms = self.pay_methods(pg)
            self.run.metrics.setdefault('pay_methods', {})[dev] = [m['label'] for m in ms]
            self.fill_customer(tp)
            keep0 = self.read_keep(pg)
            default = next((m for m in ms if m['checked']), None)

            mname = default['v'] if default else 'unknown'
            ok = self.press_pay(tp, mname)
            m = tp.metrics(); m['form_fields'] = getattr(tp, 'form_fields', 0)
            self.run.metrics.setdefault('path', {})[flow] = m
            self.run.rec('지표', f'{flow} 상품→결제창', 'INFO' if ok else 'WARN', f"탭 {m['taps']} · 화면 {m['screens']} · {m['sec']}초 · 주문서 입력칸 {m['form_fields']}개 · 입력한 칸 {m['typed']}")
            self.run.metrics.setdefault('pay_values', {})[dev] = [m['v'] for m in ms]
            if methods == 'all':
                for mm in ms:
                    if default and mm['v'] == default['v'] or not mm['vis']:
                        continue
                    self.retry_method(tp, mm, keep0)
            elif ok:
                self.pg_return(tp, keep0)
            if reentry:
                self.reentry(tp, keep0)
            tp.flush_dialogs('흐름 끝')
            if tp.errors:
                self.run.rec('JS오류', f'{flow}', js_status(tp.errors), ' | '.join(tp.errors[:3]), 'x')
        except Exception as e:
            self.run.rec('구매경로', flow, 'FAIL', 'EXC ' + str(e)[:200], 'e', pg)
        finally:
            if g.posts:
                self.run.metrics.setdefault('order_posts', {})[flow] = g.posts[-14:]
            c.close()

    def back_to_orderform(self, tp):
        """재진입 1번 — 주문서에 있으면 새로고침, 결제창(차단기의 빈 화면)에 가 있으면 손님처럼 '뒤로'. 반환 = 방식 이름."""
        pg = tp.pg
        tp.guard.armed = False
        tp.in_reentry = True
        try:
            if at(pg.url, 'orderform'):
                pg.reload(wait_until='load', timeout=60000); pg.wait_for_timeout(3500)
                return '새로고침'
            u0 = _short(pg.url) or pg.url[:60]
            try:
                pg.go_back(wait_until='load', timeout=30000); pg.wait_for_timeout(3500)
            except Exception:
                pass
        finally:
            tp.in_reentry = False
        if at(pg.url, 'orderform'):
            return '결제창 갔다 뒤로가기'
        self.run.rec('재진입', f'{tp.flow} 결제창에서 뒤로가기 → 주문서', 'WARN', f'결제창({u0[:50]})에서 뒤로가기 했더니 주문서가 아님: {_short(pg.url) or pg.url[:60]} — 차단기의 빈 화면 탓일 수 있어 WARN(실폰 확인). 뒤 검사는 주문서 주소를 다시 열어 진행', 'i', pg)
        if getattr(tp, 'orderform_url', None):
            tp.in_reentry = True
            try:
                pg.goto(tp.orderform_url, wait_until='load', timeout=60000); pg.wait_for_timeout(3500)
            finally:
                tp.in_reentry = False
        return '결제창 갔다 주문서 다시 열기'

    def pg_return(self, tp, keep0):
        if at(tp.pg.url, 'orderform'):
            self.run.rec('재진입', f'{tp.flow} 결제창 갔다 뒤로가기 뒤 입력값 유지', 'INFO', '결제창이 화면 이동이 아님(레이어·팝업·주문 생성 차단) — 주문서가 그대로라 이 검사는 해당 없음', 'i'); return
        try:
            how = self.back_to_orderform(tp)
            tp.flush_dialogs(f'{how} 직후', 'FAIL', 'i')
            if at(tp.pg.url, 'orderform'):
                self._keep_check(tp, keep0, how)
        except Exception as e:
            self.run.rec('재진입', f'{tp.flow} 결제창 갔다 뒤로가기(안 돎 = 미검증)', 'WARN', 'EXC ' + str(e)[:120], 'i', tp.pg)

    def refill_password(self, tp, how):
        """재진입 뒤 비회원 주문 비밀번호 칸만 비는 건 카페24·브라우저가 비밀번호를 복원하지 않아서다(다른 칸은 복원) → 손님처럼 다시 치고 WARN 1줄."""
        pg = tp.pg
        try:
            n = pg.evaluate("""()=>{let n=0;for(const e of document.querySelectorAll('input[type=password]')){if(e.getClientRects().length&&!e.value&&!e.disabled){e.setAttribute('data-mc-pw','1');n++}}return n}""")
            if not n:
                return 0
            for i in range(min(n, 3)):
                pg.locator('[data-mc-pw]').nth(i).fill('Test!0000', timeout=4000)
            self.run.rec('재진입', f'{tp.flow} {how} 뒤 비밀번호 다시 입력', 'WARN', f'비회원 주문 비밀번호 칸 {n}개가 비어 손님이 다시 쳐야 함(다른 칸은 유지). 입력 +{n}칸', 'i')
            return n
        except Exception:
            return 0

    def retry_method(self, tp, m, keep0):
        """다른 결제수단으로 재시도 = 재진입(규칙 i) — 새로고침·결제창 갔다 뒤로가기 뒤 입력값 유지 확인 후 수단 고르고 기본값 그대로 결제하기."""
        pg = tp.pg
        flow0 = tp.flow; tp.flow = f'{flow0}·{m["label"]}'
        try:
            how = self.back_to_orderform(tp)
            tp.flush_dialogs(f'{how} 직후', 'FAIL', 'i')
            self._keep_check(tp, keep0, how)
            k = self.read_keep(pg)

            lost = [i for i in KEEP_IDS if (keep0 or {}).get(i) and i in k and not k.get(i)]
            if lost or not (k.get('rname') and (k.get('raddr1') or k.get('rzipcode1'))):
                self.fill_customer(tp)
                self.refill_password(tp, how)
            else:
                self.refill_password(tp, how)
            if not self.choose_method(tp, m):
                self.run.rec('결제', f'{tp.flow} 수단 고르기', 'FAIL', '결제수단 라디오를 못 누름', 'a', pg); return
            pg.wait_for_timeout(1200)
            if getattr(self, '_agree_needed', False):

                self.tap_agree(tp)
            self.press_pay(tp, m['v'])
        except Exception as e:
            self.run.rec('결제', f'{tp.flow} 재시도', 'FAIL', 'EXC ' + str(e)[:160], 'i', pg)
        finally:
            tp.flow = flow0

    def _keep_check(self, tp, keep0, how):
        k = self.read_keep(tp.pg)
        lost = [i for i, v in keep0.items() if v and not k.get(i)]
        st = 'FAIL' if lost else 'PASS'

        ba = ' · '.join(f"{i}: '{str(keep0.get(i))[:20]}'→'{str(k.get(i, '(칸 없음)'))[:20]}'" for i in (lost or [i for i, v in keep0.items() if v])[:8])
        if lost:
            try:
                tp.pg.evaluate("i=>{const e=document.getElementById(i);if(e){e.scrollIntoView({block:'center'})}}", lost[0]); tp.pg.wait_for_timeout(500)
            except Exception:
                pass
        det = (f'사라진 칸 {lost}' if lost else f'유지 {[i for i, v in keep0.items() if v]}') + f' | 전→후 {ba} | url {_short(tp.pg.url)}'
        self.run.rec('재진입', f'{tp.flow} {how} 뒤 입력값 유지', st, det, 'i', tp.pg if lost else None)

    def reentry(self, tp, keep0):
        pg = tp.pg
        try:
            if not at(pg.url, 'orderform'):
                self.back_to_orderform(tp)
            tp.guard.armed = False
            k0 = self.read_keep(pg)
            if not (k0.get('rname') and (k0.get('raddr1') or k0.get('rzipcode1'))):
                self.fill_customer(tp); k0 = self.read_keep(pg)
            pg.goto(_origin(pg, self.base) + '/', wait_until='load', timeout=60000); pg.wait_for_timeout(1500)
            tp.in_reentry = True
            try:
                pg.go_back(wait_until='load', timeout=60000); pg.wait_for_timeout(3500)
            finally:
                tp.in_reentry = False
            tp.flush_dialogs('다른 화면 갔다 뒤로가기 직후', 'FAIL', 'i')
            if not at(pg.url, 'orderform'):
                try:
                    mine = 'patrol: 결제창 요청 도착' in (pg.evaluate("()=>document.body?document.body.innerText.slice(0,80):''") or '')
                except Exception:
                    mine = False
                if mine:

                    self.run.rec('재진입', f'{tp.flow} 다른 화면 갔다 뒤로가기(미검증)', 'WARN', f'뒤로가기가 점검기 차단 화면({_short(pg.url)})으로 떨어져 이번 실행에선 이 검사를 못 함(몰 결함 아님)', 'i'); return
                self.run.rec('재진입', f'{tp.flow} 뒤로가기 → 주문서', 'FAIL', f'주문서로 못 돌아옴 {_short(pg.url)}', 'i', pg); return
            self._keep_check(tp, k0, '다른 화면 갔다 뒤로가기')
        except Exception as e:
            self.run.rec('재진입', f'{tp.flow} 다른 화면 갔다 뒤로가기(안 돎 = 미검증)', 'WARN', 'EXC ' + str(e)[:120], 'i', pg)

    def flow_cart(self, dev, prod):
        flow = f'{dev}·상품{prod["no"]}·장바구니'
        c, g = self._ctx(dev, 'safe')
        pg = c.new_page(); tp = Tapper(self.run, pg, c, g, dev, flow); tp.accept_confirm = True
        try:
            self.open_product(tp, prod)
            if not self.go_buy(tp, prod, 'cart'):
                return
            if not at(pg.url, 'basket'):


                loc, info = find_primary(pg, self.sel.get('cart_go', ['a:has-text("장바구니 가기")', 'a:has-text("장바구니로")', 'a:has-text("장바구니 보기")', 'button:has-text("장바구니 가기")', 'button:has-text("장바구니로")', 'button:has-text("장바구니 보기")', 'a:has-text("장바구니 이동")', 'button:has-text("장바구니 이동")']))
                if loc and info['inview']:
                    tp.tap(loc, '장바구니 가기', info)
                if not at(pg.url, 'basket'):
                    pg.goto(_origin(pg, self.base) + '/order/basket.html', wait_until='load', timeout=60000)
            pg.wait_for_timeout(2500)
            self.run.step(flow, '장바구니', pg)
            chk = pg.evaluate("""()=>[...document.querySelectorAll('input[type=checkbox]')].filter(e=>/check|basket|chk/i.test((e.className||'')+(e.name||'')+(e.id||''))&&!/all|agree/i.test((e.id||'')+(e.name||''))&&(e.getClientRects().length||e.closest('[class*=prd],[class*=item],tr'))).map(e=>e.checked)""")
            n_items = len(chk)
            self.run.rec('장바구니', f'{flow} 상품 체크 기본값', 'INFO' if all(chk) else 'WARN', f'체크박스 {chk}' + ('' if all(chk) else ' — 체크 해제 기본(선택상품주문 막힐 수 있음)'), 'b')
            for label, rx in (('선택상품주문', r'선택\s*상품\s*주문'), ('전체상품주문', r'전체\s*상품\s*주문')):
                if not at(pg.url, 'basket'):
                    pg.goto(_origin(pg, self.base) + '/order/basket.html', wait_until='load', timeout=60000); pg.wait_for_timeout(2500)
                loc, info = find_by_text(pg, rx)
                if not loc:
                    self.run.rec('장바구니', f'{flow} {label} 버튼', 'INFO', '버튼 없음(이 몰엔 없음)'); continue
                tp.flow = f'{flow}·{label}'
                r = tp.tap(loc, label, info, need_inview=(label == '전체상품주문'))
                if r['dialog'] and at(pg.url, 'basket'):

                    tp.flow = flow; continue
                if r['ok'] or r['changed']:
                    if self.pass_interstitials(tp):
                        self.run.rec('장바구니', f'{flow} {label} → 주문서', 'PASS', _short(pg.url))
                tp.flow = flow
        except Exception as e:
            self.run.rec('장바구니', flow, 'FAIL', 'EXC ' + str(e)[:200], 'e', pg)
        finally:
            if g.posts:
                self.run.metrics.setdefault('order_posts', {})[flow] = g.posts[-14:]
            c.close()

    def flow_easypay(self, dev, prod):
        for kind, key, label in (('npay', 'npay', '네이버페이'), ('kakaopay', 'kakaopay', '카카오페이')):
            sels = self.sel.get(key)
            if not sels:
                continue
            flow = f'{dev}·상품{prod["no"]}·{label}'
            c, g = self._ctx(dev, 'safe')
            pg = c.new_page(); tp = Tapper(self.run, pg, c, g, dev, flow)
            try:
                self.open_product(tp, prod)
                self.pick_option(tp, back_top=True)
                loc, info = find_primary(pg, sels)
                if not (loc and info['inview']):
                    if self.sel.get('easypay_in_sheet'):
                        self.tap_buy_open(tp, prod); loc, info = find_primary(pg, sels)
                    else:
                        for _ in range(8):
                            if loc and info['inview']: break
                            pg.evaluate('window.scrollBy(0, Math.round(innerHeight*0.8))'); pg.wait_for_timeout(800)
                            loc, info = find_primary(pg, sels)
                if not loc:
                    exp = key in (self.b.get('easypay_expect') or [])
                    indom = pg.locator(', '.join(sels)).count()
                    self.run.rec('간편결제', f'{flow} 버튼', 'FAIL' if exp else 'INFO',
                                 ('보이는 버튼 없음(몰 설정 easypay_expect 에 있음)' if exp else f'이 몰 상품 화면에 {label} 버튼 노출 안 됨(DOM {indom}개, 숨김) — 쓰는 몰이면 brands easypay_expect 에 넣으면 FAIL 판정'),
                                 'a', pg if exp else None); continue
                r = tp.tap(loc, label, info, wait=12)
                got = [a for a in g.arrived if a[0] == kind] or [a for a in g.arrived if a[0] in ('npay', 'kakaopay')]
                login = [a for a in g.arrived if a[0] in ('naver_login', 'kakao_login')]
                pops = [p.url for p in tp.popups]
                if got or any(('naver' in u or 'kakao' in u) for u in pops):
                    self.run.rec('간편결제', f'{flow} → 외부 주문서', 'PASS', (got[0][1] if got else pops[0])[:120], 'h')
                elif login:
                    self.run.rec('간편결제', f'{flow} → 외부 주문서', 'PASS', f'로그인 화면 요청까지(비로그인이라 로그인 먼저 — 외부 주문서는 못 봄) {login[0][1][:90]}', 'h')
                elif not r['dialog']:
                    self.run.rec('간편결제', f'{flow} → 외부 주문서', 'FAIL', f'외부 주문서 요청 없음 URL={_short(pg.url)} 팝업={pops[:1]}', 'e', pg)
            except Exception as e:
                self.run.rec('간편결제', flow, 'FAIL', 'EXC ' + str(e)[:200], 'e', pg)
            finally:
                c.close()

    def flow_kakao(self, dev):
        k = self.b.get('kakao') or {}
        if not k:
            return
        c, g = self._ctx(dev, 'safe')
        pg = c.new_page(); tp = Tapper(self.run, pg, c, g, dev, f'{dev}·카카오')
        try:
            for where, url, sels in (('로그인 화면 카카오 버튼', '/member/login.html', k.get('login_btn')), ('상세 카카오 띠', k.get('band_page'), k.get('band_btn'))):
                if not (url and sels):
                    continue
                pg.goto(self.base + url, wait_until='load', timeout=60000); pg.wait_for_timeout(2500)
                loc, info = find_primary(pg, sels)
                if not loc:

                    loc, info = find_by_text(pg, r'카카오', 'a, button, input[type=button], [role=button], [class*=kakao i], [onclick*=kakao i]')
                if not loc:
                    self.run.rec('카카오', f'{dev} {where}', 'FAIL', '보이는 카카오 버튼 없음', 'a', pg); continue
                n = len(g.arrived)
                tp.tap(loc, where, info, wait=8, need_inview=(where != '로그인 화면 카카오 버튼' or True))
                got = [a for a in g.arrived[n:] if a[0] == 'kakao_login' or (a[0] == 'kakaopay' and ('kauth.kakao.com' in a[1] or 'accounts.kakao.com' in a[1]))]
                self.run.rec('카카오', f'{dev} {where} → kauth', 'PASS' if got else 'FAIL', got[0][1][:110] if got else f'카카오 인증 요청 없음 URL={_short(pg.url)}', 'e', None if got else pg)
            ml = k.get('mapping_url')
            if ml:
                pg.goto(self.base + ml, wait_until='load', timeout=60000); pg.wait_for_timeout(2500)
                r = pg.evaluate("""()=>{const f=(rx)=>{const e=[...document.querySelectorAll('a,button')].find(e=>rx.test(e.innerText)&&e.getClientRects().length&&e.offsetHeight>0);if(!e)return null;const r=e.getBoundingClientRect();return {t:e.innerText.trim().slice(0,24),top:Math.round(r.top),bot:Math.round(r.bottom)}};
                    return {join:f(/신규\\s*가입|1초\\s*가입|가입하고/),link:f(/로그인하고|연동하기|기존.*(아이디|회원)/),h:innerHeight}}""")
                j, l = r['join'], r['link']
                ok = bool(j) and j['bot'] <= r['h'] and (not l or j['top'] < l['top'])
                self.run.rec('카카오', f'{dev} 연동 화면 버튼 순서(신규 가입이 위·첫 화면)', 'PASS' if ok else 'FAIL', str(r), 'f', None if ok else pg)
        except Exception as e:
            self.run.rec('카카오', dev, 'FAIL', 'EXC ' + str(e)[:200], 'e', pg)
        finally:
            c.close()
