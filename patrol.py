#!/usr/bin/env python3
"""checkout-patrol — command-line entry: run / list / daily / pushcheck / watchdog."""
import os, re, sys, json, time, shutil, argparse, datetime, importlib, contextlib
D = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, D)
from mc import brand as BR, core, rules as RU, report, static, sweep, orders, extra
from mc.journey import Journey

RUNS = os.path.join(D, 'runs')
MARK = os.path.join(RUNS, '_daily_mark.json')
SCOPES = {


    'full': {'samsung': ['direct_all', 'cart', 'easy', 'kakao', 'reentry', 'measure', 'member_all'], 'iphone': ['direct', 'cart', 'measure', 'member'], 'pc': ['direct', 'cart', 'kakao', 'member'],
             'kakao': ['direct'], 'insta': ['direct'], 'youtube': ['direct'], '_sweep': ['samsung', 'pc'], '_static': True, '_extra': True},
    'quick': {'samsung': ['direct', 'cart', 'measure', 'member'], 'iphone': ['direct'], 'pc': ['direct'], '_static': True, '_extra': True},
    'extra': {'_extra': True},
    'swap': {'_swap': True},
    'journey': {'samsung': ['direct_all', 'cart', 'easy', 'kakao', 'reentry', 'measure', 'member_all'], 'iphone': ['direct', 'cart', 'member'], 'pc': ['direct', 'cart', 'kakao', 'member'], 'kakao': ['direct'], 'insta': ['direct'], 'youtube': ['direct']},
    'sweep': {'_sweep': ['samsung', 'pc'], '_static': True},

    'ref': {'samsung': ['direct', 'cart', 'easy', 'reentry', 'measure']},
    'easyonly': {'samsung': ['easy']},
    'one': {'samsung': ['direct']},
    'cart': {'samsung': ['cart'], 'iphone': ['cart'], 'pc': ['cart']},
    'member': {'samsung': ['member_all'], 'iphone': ['member'], 'pc': ['member']},
}


def run_brand(name, scope='full', devs=None, no_order=False, repro=None, fail_test=False, reason='manual'):
    from playwright.sync_api import sync_playwright
    b = BR.load(name)
    if no_order:
        b['own'] = False
    root = os.path.join(RUNS, b['id']); os.makedirs(root, exist_ok=True)
    cut = time.time() - 30 * 86400
    for x in os.listdir(root):
        p = os.path.join(root, x)
        if os.path.isdir(p) and os.path.getmtime(p) < cut: shutil.rmtree(p, ignore_errors=True)
    out = os.path.join(root, datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S') + (f'_{repro}' if repro else ''))
    run = core.Run(b, out, scope)
    plan = {k: v for k, v in SCOPES[scope].items()}
    if devs:
        plan = {k: v for k, v in plan.items() if k.startswith('_') or k in devs}
        if '_sweep' in plan: plan['_sweep'] = [d for d in plan['_sweep'] if d in devs]
    with sync_playwright() as p:
        browsers = {}

        def browser_for(engine):
            if engine not in browsers:
                browsers[engine] = getattr(p, engine).launch(headless=True)
            return browsers[engine]
        J = Journey(run, browser_for, b)
        if repro:
            mod = importlib.import_module(f'repro.{repro}')
            J.patches = mod.patches()
            run.rec('재현', f'재현 모드 {repro}', 'INFO', mod.__doc__.strip().splitlines()[0])
        prods = b['products']
        for dev, ways in plan.items():
            if dev.startswith('_'):
                continue
            for w in ways:
                if w in ('direct', 'direct_all'):
                    for v in (b.get('variants') or [None]):
                        J.variant = v
                        for i, pr in enumerate(prods if dev in ('samsung', 'pc') else prods[:1]):
                            J.flow_direct(dev, pr, methods='all' if (w == 'direct_all' and i == 0) else 'default', reentry=('reentry' in ways and i == 0), measure=('measure' in ways), label=(v or {}).get('label', ''))
                    J.variant = None
                elif w in ('member', 'member_all'):
                    if not b.get('own', True):
                        continue
                    qa = b.get('qa_member') or {}
                    if not (qa.get('id') and qa.get('keychain')):
                        if not any(r['area'] == '회원' and r['name'].startswith('회원 경로') for r in run.rows):
                            run.rec('회원', '회원 경로(로그인→바로구매→주문서→결제하기)', 'WARN', 'qa_member 없음 → 회원 경로 미점검 — 로그인한 손님 길의 막힘(저장 배송지·회원 약관·적립금 칸)은 이 몰에서 자동으로 못 봄. 시험 회원이 생기면 brands/<몰>.json 에 "qa_member": {"id": …, "keychain": <키체인 서비스 이름>} 을 넣으면 돈다(점검기는 회원을 만들지 않는다)', 'h')
                        continue
                    for v in (b.get('variants') or [None]):
                        J.variant = v
                        J.flow_direct(dev, prods[0], methods='all' if w == 'member_all' else 'default', label=(v or {}).get('label', '') + '·회원', member=qa)
                    J.variant = None
                elif w == 'cart':
                    J.flow_cart(dev, prods[0])
                elif w == 'easy':
                    J.flow_easypay(dev, prods[0])
                elif w == 'kakao':
                    J.flow_kakao(dev)
        for dev in plan.get('_sweep', []):
            sweep.sweep(run, browser_for, b, dev)
        if plan.get('_extra'):
            extra.run_all(run, J, b, devs)
        if plan.get('_swap'):
            for d in (devs or ['samsung', 'iphone']): extra.swap_upsell(run, J, b, d)
        for br in browsers.values():
            br.close()
    if repro:
        lg = getattr(mod, 'LOG', [])
        if hasattr(mod, 'established'):
            ok = bool(mod.established())
        else:
            ok = bool(lg)
        run.rec('재현', f'재현 성립 조건(표식 제거) {repro}', 'INFO' if ok else 'WARN', ' | '.join(sorted(set(lg)))[:500])
    if plan.get('_static'):
        static.check_events(run, b)
        static.check_tags(run, b)
        static.check_mp(run, b)
    if fail_test:
        run.rec('안전', '일부러 실패(알림 시험)', 'FAIL', '--fail-test')

    if b.get('orders'):
        od, why = orders.new_orders(b, run.started)
        if od is None:
            run.rec('안전', '찌꺼기 주문 0(카페24 주문 목록)', 'WARN', f'미확인: {why}', 'h'); onote = '미확인 ' + why
        else:
            mine = [o for o in od if o['test']]
            run.rec('안전', '찌꺼기 주문 0(카페24 주문 목록)', 'FAIL' if mine else 'PASS', f'점검 시작 뒤 주문 {len(od)}건 중 점검테스트 이름·시험 회원 주문 {len(mine)}건 {mine[:3]}', 'h'); onote = f'점검 뒤 주문 {len(od)}건, 점검테스트 {len(mine)}건'
    else:
        onote = '해당 없음(주문 조회 설정 없음)'

    prev = _prev(root, scope, devs, repro, out)
    keys = {r['area'] + '|' + r['name'] for r in run.rows if r['status'] in ('PASS', 'INFO') and r['area'] not in ('안전', '점검기') and not r['name'].startswith('재현')}


    _nk = lambda ks: {re.sub(r'이벤트 \d+종', '이벤트', re.sub(r'보이는 내부링크 \d+개', '보이는 내부링크', re.sub(r'(새로고침|결제창 갔다 뒤로가기|결제창 갔다 주문서 다시 열기) 뒤 입력값 유지', '재진입 뒤 입력값 유지', k))) for k in ks}


    _ls = bool(b.get('login_screen_ok'))
    _dep = lambda ks: {k for k in ks if '경고창 뒤 이어감' not in k and '필수 옵션 고르기' not in k and '장바구니 버튼' not in k and not (_ls and '구매하기→주문서 직행' in k and '회원' not in k)}
    keys = _dep(_nk(keys))

    _unv = {r['name'].split('다른 화면 갔다 뒤로가기(미검증)')[0].strip() for r in run.rows if '다른 화면 갔다 뒤로가기(미검증)' in r['name']}
    _un = lambda ks: {k for k in ks if not ('다른 화면 갔다 뒤로가기 뒤 입력값 유지' in k and any(k.split('|', 1)[-1].replace('다른 화면 갔다 뒤로가기 뒤 입력값 유지', '').strip() == u.replace('·', '·') for u in _unv))}
    if prev:
        prev['keys'] = _dep(_nk(prev['keys']))

        seen = _dep(_nk({r['area'] + '|' + r['name'] for r in run.rows}))
        lost = sorted(k for k in _un(prev['keys'] - keys) - seen if not (k.startswith('간편결제|') and k.endswith(' 버튼') and k[:-3] + ' → 외부 주문서' in seen))
        run.rec('점검기', f'점검 항목 소실(직전 {len(prev["keys"])} → 지금 {len(keys)})', 'FAIL' if lost else 'PASS', ('사라진 항목: ' + ' | '.join(lost[:8])) if lost else f'직전 {os.path.basename(prev["dir"])}', 'k')
    fails = [r for r in run.rows if r['status'] == 'FAIL']
    summ = dict(brand=b['id'], when=datetime.datetime.now().isoformat(timespec='seconds'), sec=int(time.time() - run.t0), scope=scope, devs=devs or 'all', repro=repro, reason=reason,
                no_order=not b.get('own', True), total=len(run.rows), fail=len(fails), warn=sum(r['status'] == 'WARN' for r in run.rows), **{'pass': sum(r['status'] == 'PASS' for r in run.rows)},
                orders_note=onote, fail_test=bool(fail_test), keys=sorted(keys), rows=run.rows, steps=run.steps, metrics=run.metrics)
    json.dump(summ, open(os.path.join(out, 'result.json'), 'w'), ensure_ascii=False, indent=1)
    report.write(run, summ)
    if not repro and not fail_test:
        shutil.copy(os.path.join(out, 'result.json'), os.path.join(root, 'latest.json'))
    print(f'\n== {b["name"]} {summ["pass"]} PASS / {len(fails)} FAIL / {summ["warn"]} WARN · {summ["sec"]}s · {out}/report.html')
    for r in fails:
        print('  FAIL', r['rule'], r['area'], r['name'], '·', r['detail'][:160])
    return summ, out


def _prev(root, scope, devs, repro, cur):
    best = None
    for x in sorted(os.listdir(root), reverse=True):
        f = os.path.join(root, x, 'result.json')
        if os.path.join(root, x) == cur or not os.path.exists(f):
            continue
        try:
            d = json.load(open(f))
        except Exception:
            continue
        if d.get('scope') == scope and d.get('devs') == (devs or 'all') and d.get('repro') == repro and not d.get('fail_test'):
            return dict(keys=set(d.get('keys', [])), dir=os.path.join(root, x))
    return best


def daily():
    """매일 07:10(launchd com.example.patrol). 정상 = 출력 없음. FAIL = 몰별 3줄(알림 도구로 넘기면 됨)."""
    os.makedirs(RUNS, exist_ok=True)
    fp = os.path.join(D, 'brands', '_daily.json')
    if not os.path.exists(fp):
        return [f'daily 설정 없음: {fp} (brands/_daily.example.json 을 복사해 만드세요)']
    cfg = json.load(open(fp))
    lines = []
    for name in cfg['brands']:
        try:
            try:

                root = os.path.join(RUNS, BR.load(name)['id'])
                pv = _prev(root, cfg.get('scope', 'full'), None, None, None)
                pj = json.load(open(os.path.join(pv['dir'], 'result.json') if pv else os.path.join(root, 'latest.json')))
                prevf = {r['area'] + '|' + r['name'] for r in pj['rows'] if r['status'] == 'FAIL'}
            except Exception:
                prevf = set()
            with contextlib.redirect_stdout(sys.stderr):
                summ, out = run_brand(name, scope=cfg.get('scope', 'full'), reason='daily', no_order=name in cfg.get('no_order', []))
            f = [r for r in summ['rows'] if r['status'] == 'FAIL']
            new = [r for r in f if r['area'] + '|' + r['name'] not in prevf]

            if new or (f and datetime.date.today().weekday() == 0):
                lines.append(f"[{summ['brand']}] 손님 경로 FAIL {len(f)}건(새 {len(new)}) — {out}/report.html")
                lines.append(' | '.join(f"{r['rule']}:{r['name'][:40]} {r['detail'][:50]}" for r in (new or f)[:4]))
        except Exception as e:
            lines.append(f'[{name}] 점검기 죽음: {str(e)[:200]}')
    json.dump(dict(at=datetime.datetime.now().isoformat(timespec='seconds'), lines=len(lines)), open(MARK, 'w'))
    return lines


def pushcheck(bid, stamp, debounce=90):
    """스킨 push 훅이 부름. 90초 기다려 그 사이 더 늦은 push 가 있으면 조용히 끝(마지막 것만 돈다). FAIL 만 출력(알림 도구로 넘기면 됨)."""
    pf = os.path.join(RUNS, '_push_pending', bid + '.json')
    time.sleep(debounce)
    try:
        cur = json.load(open(pf)).get('at')
    except Exception:
        cur = stamp
    if stamp and cur != stamp:
        return []
    os.makedirs(RUNS, exist_ok=True)
    lock = os.path.join(RUNS, f'_push_{bid}.lock')
    if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 1800:
        return []
    open(lock, 'w').write(str(os.getpid()))
    try:
        with contextlib.redirect_stdout(sys.stderr):
            summ, out = run_brand(bid, scope='quick', reason='push')
    finally:
        try: os.remove(lock)
        except Exception: pass
    f = [r for r in summ['rows'] if r['status'] == 'FAIL']
    if not f:
        return []
    return [f"[{summ['brand']}] 스킨 올린 뒤 손님 경로 FAIL {len(f)}건 — {out}/report.html",
            ' | '.join(f"{r['rule']}:{r['name'][:40]} {r['detail'][:50]}" for r in f[:4])]


def watchdog(hour=7, minute=10, grace_min=120):
    now = datetime.datetime.now()
    due = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if now < due + datetime.timedelta(minutes=grace_min):
        return []
    try:
        at = datetime.datetime.fromisoformat(json.load(open(MARK))['at'])
    except Exception:
        at = None
    if not at or at < due:
        return [f'자사몰 손님경로 매일 점검이 오늘 {hour:02d}:{minute:02d}에 안 돌았음(마지막 {at}) — launchctl print gui/$(id -u)/com.example.patrol 확인']
    return []


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cmd'); ap.add_argument('brand', nargs='?')
    ap.add_argument('--scope', default='full'); ap.add_argument('--dev'); ap.add_argument('--no-order', action='store_true')
    ap.add_argument('--repro'); ap.add_argument('--fail-test', action='store_true'); ap.add_argument('--reason', default='manual')
    ap.add_argument('--stamp'); ap.add_argument('--debounce', type=int, default=90)
    a = ap.parse_args()
    if a.cmd == 'list':
        print('\n'.join(BR.all_brands())); return
    if a.cmd == 'daily':
        out = daily()
        if out: print('\n'.join(out))
        return
    if a.cmd == 'pushcheck':
        out = pushcheck(a.brand, a.stamp, a.debounce)
        if out: print('\n'.join(out))
        return
    if a.cmd == 'watchdog':
        out = watchdog()
        if out: print('\n'.join(out))
        return
    if a.cmd == 'run':
        summ, _ = run_brand(a.brand, a.scope, a.dev.split(',') if a.dev else None, a.no_order, a.repro, a.fail_test, a.reason)
        sys.exit(min(summ['fail'], 100))
    ap.error(f"unknown command '{a.cmd}' (run / list / daily / pushcheck / watchdog)")


if __name__ == '__main__':
    main()
