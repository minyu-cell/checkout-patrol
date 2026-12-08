"""Extra checks run after the main journey (first paint, payment-widget flags, stray orders)."""
import os, io, re, json, time, subprocess, urllib.request
from urllib.parse import urlparse
from . import core, orders
from .core import Tapper, find_primary, _short
from .journey import num as J_num

SEEN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'brands', '_kakaopay_seen.json')
NET = {'offline': False, 'latency': 150, 'downloadThroughput': 1.2e6, 'uploadThroughput': 9e4}
PAINT_WARN, PAINT_FAIL, COVER_FAIL = 2.5, 3.5, 2.0


COVER_JS = r"""(()=>{window.__mcCover={};const t0=performance.now();const f=()=>{try{const W=innerWidth,H=innerHeight;
 const L=document.body?[...document.body.children].concat(...[...document.body.children].slice(0,40).map(e=>[...e.children].slice(0,30))):[];
 for(const e of L){const s=getComputedStyle(e);if(!/fixed|absolute/.test(s.position)||s.display==='none'||s.visibility==='hidden'||+s.opacity<0.9)continue;
  const r=e.getBoundingClientRect();if(r.left>W*.03||r.top>H*.03||r.right<W*.97||r.bottom<H*.97)continue;
  const m=s.backgroundColor.match(/[\d.]+/g)||[];const a=m.length>=4?+m[3]:(m.length===3?1:0);if(a<0.9)continue;
  if(!(+s.zIndex>=10))continue;
  const k=(e.id?'#'+e.id:'.'+String(e.className).trim().split(/\s+/)[0]).slice(0,50);const t=performance.now();const o=window.__mcCover[k]||(window.__mcCover[k]={from:t,to:t});o.to=t}}catch(x){}
 if(performance.now()-t0<9000)setTimeout(f,100)};f()})()"""


def first_paint(run, J, b):
    from PIL import Image, ImageStat
    urls = [('홈', b['base'] + '/')] + [(f"상품{p['no']}", J.landing_url(p)) for p in b['products'][:3]]
    for label, url in urls:
        g = core.Guard('safe'); c = core.new_context(J.browser_for('chromium'), 'samsung', run, g)
        for rx, fn in J.patches: c.route(rx, fn)
        c.add_init_script(COVER_JS); pg = c.new_page()
        try:
            cdp = c.new_cdp_session(pg); cdp.send('Network.enable'); cdp.send('Network.emulateNetworkConditions', NET)
            t0 = time.time(); pg.goto(url, wait_until='commit', timeout=60000); tc = time.time(); first = None
            while time.time() - tc < 10:
                try:
                    if ImageStat.Stat(Image.open(io.BytesIO(pg.screenshot(timeout=3000))).convert('L')).stddev[0] > 15:
                        first = time.time() - tc; break
                except Exception:
                    pass
                time.sleep(0.1)
            pg.wait_for_timeout(max(0, int((9.2 - (time.time() - tc)) * 1000)))
            cov = {k: round((v['to'] - v['from']) / 1000, 1) for k, v in (pg.evaluate('window.__mcCover||{}') or {}).items()}
            st = 'FAIL' if first is None or first > PAINT_FAIL else ('WARN' if first > PAINT_WARN else 'PASS')
            run.rec('첫화면', f'4G {label} 화면이 보이는 시점', st, f"{'10초 안에 안 보임' if first is None else str(round(first, 1)) + '초'}(서버 응답 {tc - t0:.1f}초 뒤부터 잼) · 기준 {PAINT_WARN}초 WARN·{PAINT_FAIL}초 FAIL", 'v', None if st == 'PASS' else pg)
            bad = {k: v for k, v in cov.items() if v >= COVER_FAIL}
            run.rec('첫화면', f'4G {label} 전체 화면 가림막', 'FAIL' if bad else 'PASS', f'{COVER_FAIL}초 이상 덮음: {bad}' if bad else f'덮은 요소(초): {cov or "없음"}', 'v', pg if bad else None)
            run.metrics.setdefault('first_paint', {})[label] = first
        except Exception as e:
            run.rec('첫화면', f'4G {label}', 'WARN', '재지 못함 ' + str(e)[:150], 'v')
        finally:
            c.close()


def kakao_resume(run, J, b, dev):
    """앱 호출만 막아 원래 화면을 남기고 → 새로고침 → 동의 확인 요청이 다시 이어지는지. 실제 로그인은 안 한다."""
    k = b.get('kakao') or {}
    name = f'{dev} 카톡 앱 다녀온 뒤 새로고침돼도 동의 확인 이어짐'
    g = core.Guard('safe'); c = core.new_context(J.browser_for('chromium'), dev, run, g)
    for rx, fn in J.patches: c.route(rx, fn)
    pg = c.new_page(); polls, navs = [], []
    base_host = urlparse(b['base']).netloc.replace('www.', '')

    def h(r):
        rq = r.request; u = rq.url; net = urlparse(u).netloc
        if '/apiweb/code.json' in u:
            polls.append(u); return r.continue_()
        if rq.is_navigation_request() and rq.frame == pg.main_frame and base_host not in net and ('kakao' in net or not u.startswith('http')):
            navs.append(u); return r.fulfill(status=204)
        return r.fallback()
    c.route('**/*', h)
    try:
        pg.goto(b['base'] + '/member/login.html?noMember=1&returnUrl=%2Forder%2Forderform.html', wait_until='load', timeout=60000); pg.wait_for_timeout(2500)
        loc, info = find_primary(pg, k.get('login_btn') or ['.btnKakao', 'a[onclick*=kakaosync]'])
        if not loc:
            loc, info = core.find_by_text(pg, r'카카오', 'a, button, [role=button], [class*=kakao i], [onclick*=kakao i]')
        if not loc:
            run.rec('카카오', name, 'WARN', '로그인 화면에 보이는 카카오 버튼 없음', 'w', pg); return
        loc.tap() if core.DEVICES[dev]['kw'].get('has_touch') else loc.click()
        pg.wait_for_timeout(5500); n = len(polls)
        if not n:
            run.rec('카카오', name, 'INFO' if navs else 'WARN', f'확인 요청 방식이 아님(바로 이동 {navs[0][:80]}) — 새로고침에 끊길 것이 없음' if navs else '누른 뒤 확인 요청도 이동도 없음', 'w', None if navs else pg); return
        dia = "()=>({저장:Object.keys(sessionStorage).filter(k=>/kakao.*tran/i.test(k)),블록:/RESUME_MARK|resumeLogin/.test(document.documentElement.innerHTML)||!!document.querySelector('script[src*=\"skin.js\"]'),감쌈:!!(window.MemberAction&&MemberAction.kakaosyncLogin&&(MemberAction.kakaosyncLogin.wrapped))})"
        d1 = pg.evaluate(dia); pg.reload(wait_until='load', timeout=60000); d2 = pg.evaluate(dia); pg.wait_for_timeout(6000); m = len(polls) - n

        run.rec('카카오', name, 'PASS' if m else 'FAIL', f'누른 뒤 {n}회 → 새로고침 뒤 {m}회' + ('' if m else f' — 손님이 앱에서 동의해도 로그인 화면에 그대로 남는다 · 누른 뒤 {d1} / 새로고침 뒤 {d2}'), 'w', None if m else pg)
    except Exception as e:
        run.rec('카카오', name, 'WARN', '확인 못 함 ' + str(e)[:150], 'w')
    finally:
        c.close()


BANNER = ['a[href*="kakao=1"]', '[data-buy-kakao]', '.sheetpay a[href*="login"][href*="kakao"]']


def orderform_banner(run, J, b, dev):
    """비회원으로 주문서까지 간 뒤 카카오 배너를 눌러 로그인 화면을 거치지 않고 바로 인증으로 가는지."""
    flow = f'{dev}·주문서 카카오 배너'; name = f'{dev} 주문서 카카오 배너 → 바로 인증'
    c, g = J._ctx(dev, 'safe'); pg = c.new_page(); tp = Tapper(run, pg, c, g, dev, flow); tp.accept_confirm = False; J._agree_needed = False
    rows0 = len(run.rows)
    try:
        prod = b['products'][0]; J.open_product(tp, prod)
        ok = J.go_buy(tp, prod, 'direct') and J.pass_interstitials(tp, 'guest')
        del run.rows[rows0:]
        if not ok or 'orderform' not in pg.url:
            run.rec('카카오', name, 'WARN', f'주문서까지 못 가서 미확인 {_short(pg.url)}', 'w', pg); return
        pg.wait_for_timeout(2500); loc, info = find_primary(pg, (b.get('kakao') or {}).get('order_banner') or BANNER)
        if not loc:
            run.rec('카카오', name, 'INFO', '주문서에 카카오 배너 없음(해당 없음)', 'w'); return
        logins = []; pg.on('request', lambda r: logins.append(r.url) if r.is_navigation_request() and '/member/login' in r.url else None)
        n = len(g.arrived); loc.scroll_into_view_if_needed(); loc.tap() if core.DEVICES[dev]['kw'].get('has_touch') else loc.click()
        t0 = time.time()
        while time.time() - t0 < 8 and len(g.arrived) == n: pg.wait_for_timeout(200)
        got = [a for a in g.arrived[n:] if a[0] == 'kakao_login' or 'kauth' in a[1]]
        st = 'PASS' if got and not logins else 'FAIL'
        run.rec('카카오', name, st, f"인증 요청 {'있음 ' + format(time.time() - t0, '.1f') + '초' if got else '없음'} · 로그인 화면 거침 {len(logins)}회", 'w', None if st == 'PASS' else pg)
    except Exception as e:
        del run.rows[rows0:]; run.rec('카카오', name, 'WARN', '확인 못 함 ' + str(e)[:150], 'w')
    finally:
        c.close()


def kakao_scope(run, b):
    if (b.get('kakao') or {}).get('app_id'):
        run.rec('카카오', '카카오 동의 항목에 배송지', 'INFO', '공개본에는 없는 검사(카카오 개발자 콘솔 로그인 필요) — 콘솔에서 배송지 필수 동의인지 직접 확인', 'y')


def kakaopay_products(run, b):
    if not b.get('orders'):
        run.rec('카카오결제', '연동 상품 대표 그림', 'INFO', '해당 없음(API 토큰 설정 없음)', 'z'); return
    tok, why = orders._token(b)
    if not tok:
        run.rec('카카오결제', '연동 상품 대표 그림', 'WARN', f'미확인: {why}', 'z'); return
    mall = b['orders'].get('mall_id') or b['mall_id']; L = []
    try:
        for off in range(0, 1000, 100):
            rq = urllib.request.Request(f'https://{mall}.cafe24api.com/api/v2/admin/products?limit=100&offset={off}&fields=product_no,product_name,display,selling,use_kakaopay,detail_image,list_image&_={time.time()}',
                                        headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json', 'X-Cafe24-Api-Version': orders.API_VERSION})
            got = json.load(urllib.request.urlopen(rq, timeout=30))['products']; L += got
            if len(got) < 100: break
    except Exception as e:
        run.rec('카카오결제', '연동 상품 대표 그림', 'WARN', f'미확인: 상품 조회 실패 {str(e)[:100]}', 'z'); return
    on = [p for p in L if p.get('use_kakaopay') == 'T']
    seen = (json.load(open(SEEN)) if os.path.exists(SEEN) else {}).get(b['id'], {})
    key = lambda u: (u or '').split('/')[-1]
    exp, new = [], []
    for p in on:
        v = [seen.get(key(p.get(f))) for f in ('detail_image', 'list_image') if p.get(f)]
        if 'flagged' in v: exp.append(p['product_no'])
        elif None in v: new.append(p['product_no'])
    okx = b.get('kakaopay_flagged_ok') or []
    bad = [n for n in exp if n not in okx]
    run.rec('카카오결제', '연동 상품 대표 그림(정책상 금지 그림)', 'FAIL' if bad else 'PASS', f'연동 {len(on)}개 중 금지 그림: {bad or "없음"}' + (f' · 운영자 유지 결정 {[n for n in exp if n in okx]}' if okx else ''), 'z')
    run.rec('카카오결제', '연동 상품 그림 사람 확인', 'WARN' if new else 'PASS', f'아직 눈으로 안 본 그림이 있는 상품 {new} — 보고 tools/kakaopay_seen.py 로 ok/flagged 표시' if new else '전부 확인된 그림', 'z')
    main = b.get('kakaopay_main')
    extra_on = [p['product_no'] for p in on if main is not None and str(p['product_no']) not in map(str, main)]
    ch = b.get('kakao_channel')
    if not ch:
        run.rec('카카오결제', '랜딩용 복제 상품 노출', 'INFO', '해당 없음(설정 kakao_channel 없음)', 'z'); return
    try:
        H = json.load(urllib.request.urlopen(urllib.request.Request(f'https://pf.kakao.com/rocket-web/web/profiles/{ch}/home', headers={'User-Agent': 'Mozilla/5.0'}), timeout=20))
        cards = (H.get('normal_home') or {}).get('cards') or []
    except Exception as e:
        run.rec('카카오결제', '랜딩용 복제 상품 노출', 'WARN', f'미확인: 채널홈 조회 실패 {str(e)[:100]}', 'z'); return
    co = [c for c in cards if c.get('type') == 'checkout']
    if co:
        items = [it.get('link', '') for c in co for it in ((c.get('product') or {}).get('items') or [])]
        nos = sorted({int(x) for x in re.findall(r'product_no=(\d+)', ' '.join(items))})
        run.rec('카카오결제', '랜딩용 복제 상품 노출', 'WARN', f'카카오 채널({ch}) 홈에 \'톡체크아웃 인기상품\' 카드가 켜져 있어 상품 {nos}가 뜬다 — business.kakao.com/{ch}/profile/home 에서 카드 끔', 'z')
    else:
        run.rec('카카오결제', '랜딩용 복제 상품 노출', 'PASS', f'채널홈에 상품 카드 없음' + (f' · 랜딩용 상품 {extra_on}의 카카오 결제 연동은 랜딩 카카오 버튼용(채널홈엔 안 뜸)' if extra_on else ''), 'z')


REQ_SEEN = """()=>{const L=[...document.querySelectorAll('input[fw-filter*="isFill"]')].filter(e=>!/hidden|checkbox|radio/.test(e.type)&&!e.disabled&&!e.value.trim()&&/^(rname|raddr|rphone2_|oname|ophone2_|oemail|order_password|etc_subparam_)/.test(e.id||e.name));
const see=e=>{const r=e.getBoundingClientRect();if(r.width<2||r.height<2)return false;const x=r.left+r.width/2,y=r.top+r.height/2,t=document.elementFromPoint(x,y);return !!t&&(t===e||e.contains(t))};
const a=document.activeElement;return {n:L.length,seen:L.filter(see).map(e=>e.id||e.name),empty:L.map(e=>e.id||e.name).slice(0,6),focus:L.includes(a)?(a.id||a.name):'',focusSeen:L.includes(a)?see(a):null}}"""


def guest_need(run, pg, tag):
    """규칙 q2: 비회원 주문서가 배송에 안 쓰는 값(주문조회 비밀번호·이메일)을 필수로 받는가. 점검기는 이 칸을 알아서 채우고 지나가서 따로 본다."""
    need = pg.evaluate("""()=>['order_password','order_password_confirm','oemail1'].filter(k=>{const e=document.getElementById(k)||document.getElementsByName(k)[0];return e&&!e.disabled&&e.type!=='hidden'&&/isFill/.test(e.getAttribute('fw-filter')||'')})""")
    run.rec('주문서', f'{tag}비회원에게 안 받아도 되는 필수칸', 'FAIL' if need else 'PASS', f'필수로 받는 칸: {need}' if need else '주문조회 비밀번호·이메일 필수 아님', 'q2', pg if need else None)


def blank_guide(run, J, b, dev):
    """규칙 q: 빈칸인 채 결제하기(배송지 묶음은 접은 채)·간편 회원가입을 켜고 빈칸인 채 진행 → 채울 칸이 화면에 실제로 보이는가. 주문 생성 요청은 전부 막는다."""
    c, g = J._ctx(dev, 'safe'); pg = c.new_page(); tp = Tapper(run, pg, c, g, dev, f'{dev}·빈칸 안내'); tp.accept_confirm = False; J._agree_needed = False
    tag = f'{dev} ' + ((J.variant or {}).get('label') or ''); rows0 = len(run.rows); n1, n2 = f'{tag}빈칸 결제 뒤 채울 칸 보임', f'{tag}간편가입 빈칸 안내'
    c.route('**/exec/front/**', lambda r: r.abort() if r.request.method == 'POST' and 'process' in r.request.url else r.fallback())
    has_touch = core.DEVICES[dev]['kw'].get('has_touch'); hit = lambda l: (l.scroll_into_view_if_needed(timeout=5000), l.tap(timeout=5000) if has_touch else l.click(timeout=5000), pg.wait_for_timeout(2500))

    def pay():
        n = len(tp.dialogs); loc, info = find_primary(pg, ['#btn_payment', '#orderFixItem .btnSubmit'], r'결제')
        if not loc: return None, []
        hit(loc); return pg.evaluate(REQ_SEEN), tp.dialogs[n:]

    def judge(name, v, dl, where):
        if not v or not v['n']:
            run.rec('주문서', name, 'INFO', f'{where}: 빈 필수칸이 없거나 결제하기를 못 찾음(해당 없음)', 'q'); return
        ok = bool(v['seen']) and v['focusSeen'] is not False
        run.rec('주문서', name, 'PASS' if ok else 'FAIL', f"{where} → 안내창 {[x[:50] for x in dl]} · 화면에 보이는 빈 필수칸 {v['seen'][:4] or '없음'}" + (f" · 커서 간 칸 {v['focus']} {'보임' if v['focusSeen'] else '가려짐'}" if v['focus'] else '') + f" (빈 필수칸 {v['empty']})", 'q', None if ok else pg)
    try:
        J.open_product(tp, b['products'][0])
        ok = J.go_buy(tp, b['products'][0], 'direct') and J.pass_interstitials(tp, 'guest')
        del run.rows[rows0:]; rows0 = None
        if not ok or 'orderform' not in pg.url:
            run.rec('주문서', n1, 'WARN', f'주문서까지 못 가서 미확인 {_short(pg.url)}', 'q', pg); return
        pg.wait_for_timeout(3500); guest_need(run, pg, tag); sheet = pg.locator('#ec-jigsaw-area-shippingInfo.sheetpay-layer').count() > 0
        T = pg.locator('#ec-jigsaw-title-shippingInfo:visible'); fold = not sheet and T.count() > 0
        if fold: hit(T.first)
        v, dl = pay(); judge(n1, v, dl, '배송지 묶음을 접고 결제하기' if fold else '빈칸인 채 결제하기')
        if fold and 'selected' not in (pg.locator('#ec-jigsaw-area-shippingInfo').get_attribute('class') or ''): hit(T.first)
        lb = pg.locator('label[for="simple_join_is_check"]:visible')
        if not lb.count():
            run.rec('주문서', n2, 'PASS' if b.get('own', True) else 'INFO', '간편 회원가입 체크칸 없음(관리자 주문 시 설정 \'주문서 페이지 간단 회원가입\' 사용안함 유지)', 'q'); return
        if b.get('own', True):

            run.rec('주문서', f'{tag}주문서 간편 회원가입 칸 꺼짐 유지', 'FAIL', '비회원 주문서에 \'주문하면서 회원가입\' 칸이 다시 보임 → 관리자 쇼핑몰 설정>주문 설정>주문 시 설정 \'주문서 페이지 간단 회원가입\' 사용안함', 'q', pg)
        pg.evaluate("""()=>{const V={rname:'점검테스트',c_rphone:'01012345678',rzipcode1:'04524',raddr1:'서울 중구 세종대로 110',raddr2:'1층',rphone2_2:'1234',rphone2_3:'5678',oemail1:'patrol@example.com'};
          const set=(e,v)=>{e.value=v;['input','change','blur'].forEach(t=>e.dispatchEvent(new Event(t,{bubbles:true})))};
          for(const k in V){const e=document.getElementById(k)||document.getElementsByName(k)[0];if(e&&e.type!=='hidden')set(e,V[k])}
          if(!document.getElementById('rphone2_2'))document.querySelectorAll('[name^="rphone2_"]').forEach(e=>{if(e.tagName==='INPUT'&&e.type!=='hidden')set(e,'01012345678')})}""")
        hit(lb.first); sv = pg.locator('.sheetpay-addr-save:visible')
        if sheet and sv.count():
            hit(sv.first); v, dl = pg.evaluate(REQ_SEEN), []
            judge(n2, v, dl, '간편가입 켜고 가입칸 빈 채 시트 저장')
        else:
            v, dl = pay(); judge(n2, v, dl, '간편가입 켜고 가입칸 빈 채 결제하기')
    except Exception as e:
        if rows0 is not None: del run.rows[rows0:]
        run.rec('주문서', n1 if rows0 is not None else n2, 'WARN', '확인 못 함 ' + str(e)[:150], 'q')
    finally:
        c.close()


def swap_upsell(run, J, b, dev):
    sc = b.get('swap_check')
    if not sc: return
    c, g = J._ctx(dev, 'safe')
    host = urlparse(J.base).hostname
    if sc.get('cookies'): c.add_cookies([dict(name=k, value=str(v), domain=host, path='/') for k, v in sc['cookies'].items()])
    inj = os.environ.get('MC_SWAP_JS')
    if inj and sc.get('guard'): c.add_init_script("Object.defineProperty(window,%r,{get(){return 1},set(v){},configurable:false})" % sc['guard'])
    c.route('**/exec/front/**', lambda r: r.abort() if r.request.method == 'POST' and 'process' in r.request.url else r.fallback())
    pg = c.new_page(); tp = Tapper(run, pg, c, g, dev, f'{dev}·구성 바꿔 재구매'); tp.accept_confirm = True
    name = f'{dev} 구성 바꿔 재구매 → 주문서 바꾸기 금액'; rows0 = len(run.rows); prod = sc.get('prod') or b['products'][0]
    sel_prod = J.ck.get('prod_price', ['#total_product_base_price_id', '#total_order_price_view']) if hasattr(J, 'ck') else ['#total_product_base_price_id', '#total_order_price_view']
    amt = lambda: J_num(pg.evaluate("(q)=>{for(const x of q){const e=document.querySelector(x);if(e&&e.textContent.trim())return e.textContent.trim()}return ''}", sel_prod))
    def inject():
        if inj: pg.add_script_tag(content=open(os.path.expanduser(inj)).read()); pg.wait_for_timeout(4000)
    try:
        J.open_product(tp, prod)
        J.go_buy(tp, prod, 'direct')
        first = _short(pg.url)
        try: pg.go_back(wait_until='domcontentloaded', timeout=30000); pg.wait_for_timeout(2500)
        except Exception: pass
        if 'product' not in pg.url: pg.goto(J.landing_url(prod), wait_until='domcontentloaded', timeout=60000); pg.wait_for_timeout(2500)
        J.tap_buy_open(tp, prod); pg.wait_for_timeout(1500)
        alt = pg.locator(sc['alt']).filter(visible=True)
        k = pg.evaluate("([s,t])=>[...document.querySelectorAll(s)].filter(e=>e.getClientRects().length&&e.offsetWidth).findIndex(e=>!/(^|\\s)(is-on|on)(\\s|$)|selected/.test(e.className)&&(!t||e.textContent.includes(t)))", [sc['alt'], sc.get('alt_has', '')])
        if k is None or k < 0:
            del run.rows[rows0:]; run.rec('주문서', name, 'WARN', '다른 구성 버튼을 못 찾음(미확인)', 'u', pg); return
        alt_txt = alt.nth(k).inner_text().strip().replace('\n', ' ')[:30]
        tp.tap(alt.nth(k), '다른 구성', expect_change=False); pg.wait_for_timeout(1200)
        loc, info = find_primary(pg, J.sel['buy_submit'], J.sel.get('buy_submit_text'))
        if loc: tp.tap(loc, '바로구매', info)
        ok = J.pass_interstitials(tp, 'guest')
        del run.rows[rows0:]; rows0 = None
        if not ok or 'orderform' not in pg.url:
            run.rec('주문서', name, 'WARN', f'주문서까지 못 가서 미확인 {_short(pg.url)}', 'u', pg); return
        pg.wait_for_timeout(4000); inject()
        card = pg.locator(sc['card']).filter(visible=True)
        if not card.count():
            run.rec('주문서', name, 'INFO', f'바꾸기 카드 안 뜸(구성 {alt_txt} — 해당 없음)', 'u'); return
        if os.environ.get('MC_SWAP_SHOT'): card.first.scroll_into_view_if_needed(); pg.wait_for_timeout(600); card.first.screenshot(path=os.path.expanduser(os.environ['MC_SWAP_SHOT']))
        txt = card.first.inner_text().replace('\n', ' '); m = re.search(r'\+\s*([\d,]+)\s*원', txt)
        a0 = amt(); plus = J_num(m.group(1)) if m else None
        btn = card.first.locator(sc['btn']).first
        tp.tap(btn, '바꾸기 버튼', expect_change=True, wait=20.0, need_inview=False)
        t0 = time.time()
        while time.time() - t0 < 20 and pg.locator(sc['card']).filter(visible=True).count() and 'orderform' in pg.url: pg.wait_for_timeout(500)
        pg.wait_for_timeout(4000); a1 = amt()
        msg = pg.evaluate("(s)=>{const e=document.querySelector(s+' .optswap-msg');return e&&!e.hidden?e.textContent.trim():''}", sc['card'])
        det = f'첫 구매 {first} → 뒤로 → {alt_txt} → 주문서 {a0:,}원 → 바꾸기(+{plus:,}원 문구) → {a1:,}원' if (a0 and a1 and plus) else f'주문서 {a0} → 바꾼 뒤 {a1} · 카드 문구 {txt[:60]!r}'
        if msg: run.rec('주문서', name, 'WARN', det + f' · 바꾸기 실패 안내 {msg[:40]!r}', 'u', pg)
        elif not (a0 and a1 and plus): run.rec('주문서', name, 'WARN', '금액을 못 읽음 ' + det, 'u', pg)
        else: run.rec('주문서', name, 'PASS' if a1 == a0 + plus else 'FAIL', det + ('' if a1 == a0 + plus else f' — 기대 {a0 + plus:,}원'), 'u', None if a1 == a0 + plus else pg)
    except Exception as e:
        if rows0 is not None: del run.rows[rows0:]
        run.rec('주문서', name, 'WARN', '확인 못 함 ' + str(e)[:150], 'u')
    finally:
        c.close()


def logged_login(run, J, b, dev):
    qa = b.get('qa_member')
    if not qa: return
    c, g = J._ctx(dev, 'safe'); pg = c.new_page(); tp = Tapper(run, pg, c, g, dev, f'{dev}·로그인된 채 로그인 화면'); tp.accept_confirm = False; tp.member = True
    name = f'{dev} 로그인된 손님이 로그인 화면에 갇히지 않음'
    c.route('**/IssueDownload**', lambda r: r.abort())
    try:
        if not J.member_login(tp, qa): return
        for ret in ('%2Fexec%2Ffront%2Fnewcoupon%2FIssueDownload%3Fcoupon_no%3D1', '%2Fproduct%2Fdetail.html%3Fproduct_no%3D' + str(b['products'][0]['no'])):
            pg.goto(J.base.rstrip('/') + '/member/login.html?returnUrl=' + ret, wait_until='domcontentloaded'); pg.wait_for_timeout(4000)
            stuck = '/member/login.html' in pg.url and not pg.locator('#member_id:visible').count()
            run.rec('로그인', name, 'FAIL' if stuck else 'PASS', f"returnUrl={ret[:40]} → {_short(pg.url)}" + (' (빈 로그인 화면에 멈춤)' if stuck else ''), 'q3', pg if stuck else None)
    except Exception as e:
        run.rec('로그인', name, 'WARN', '확인 못 함 ' + str(e)[:150], 'q3')
    finally:
        c.close()


def run_all(run, J, b, devs, browser=True):
    if browser:
        first_paint(run, J, b)
        if b.get('kakao') and b.get('own', True):
            for d in ('iphone', 'samsung'):
                if not devs or d in devs: kakao_resume(run, J, b, d)
            orderform_banner(run, J, b, 'samsung')
        if b.get('own', True):
            keep = J.variant
            for vr in (b.get('variants') or [None]):
                J.variant = vr
                for d in ('samsung', 'iphone'):
                    if not devs or d in devs: blank_guide(run, J, b, d)
            J.variant = keep
            if not devs or 'samsung' in devs: logged_login(run, J, b, 'samsung')
            for d in ('samsung', 'iphone'):
                if b.get('swap_check') and (not devs or d in devs): swap_upsell(run, J, b, d)
    if b.get('own', True):
        kakao_scope(run, b); kakaopay_products(run, b)
