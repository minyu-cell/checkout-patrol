"""스킨·스크립트 정적 검사(브라우저 없이)."""
import os, re, glob, ast, urllib.request

EVENT_STEPS_PY = os.path.join(os.environ.get('DASHBOARD_DIR', os.path.expanduser('~/dashboard')), 'event_steps.py')


def allowed_steps(b=None):
    """Event names the tracking receiver accepts: brand config 'allowed_steps', else STEPS = {...} in DASHBOARD_DIR/event_steps.py."""
    if b and b.get('allowed_steps'):
        return set(b['allowed_steps'])
    src = open(EVENT_STEPS_PY, encoding='utf-8').read()
    m = re.search(r'^STEPS\s*=\s*(\{.*?\})', src, re.S | re.M)
    return set(ast.literal_eval(m.group(1)))


def check_events(run, b):
    urls = b.get('event_js') or []
    if not urls:
        run.rec('기록', '스킨 기록 이벤트 이름 ⊂ 대시보드 허용 목록', 'INFO', '해당 없음(설정 event_js 없음)', 'j'); return
    try:
        allow = allowed_steps(b)
    except Exception as e:
        run.rec('기록', '대시보드 허용 목록 읽기', 'WARN', str(e)[:120], 'j'); return
    for u in urls:
        try:
            js = urllib.request.urlopen(urllib.request.Request(b['base'] + u if u.startswith('/') else u, headers={'User-Agent': 'Mozilla/5.0 patrol'}), timeout=30).read().decode('utf-8', 'replace')
        except Exception as e:
            run.rec('기록', f'{u} 받기', 'FAIL', str(e)[:120], 'j'); continue
        names = set(re.findall(r"""\btrack\(\s*['"]([\w.:-]+)['"]\s*\)""", js)) | set(re.findall(r"""\btrack\(\s*['"]([\w.:-]+)['"]\s*,""", js))
        prefixes = set(re.findall(r"""\btrack\(\s*['"]([\w.:-]+)['"]\s*\+""", js))
        bad = sorted(n for n in names if n not in allow)
        badp = sorted(p for p in prefixes if not any(a.startswith(p) for a in allow))
        st = 'FAIL' if bad or badp else ('PASS' if (names or prefixes) else 'WARN')
        run.rec('기록', f'{u.split("/")[-1]} 이벤트 {len(names) + len(prefixes)}종 ⊂ 대시보드 허용 목록', st,
                f'허용 목록에 없음: {bad + [p + "*" for p in badp]} — 이 이름이 섞인 기록 묶음은 통째로 버려짐' if st == 'FAIL' else ','.join(sorted(names))[:300], 'j')


def newest_skin(b, rel):
    pat = b.get('skin_local')
    if not pat:
        return None
    pat = os.path.expanduser(pat)
    c = [p for p in glob.glob(os.path.join(pat, rel)) if os.path.isfile(p)]
    return max(c, key=os.path.getmtime) if c else None


TAGS = {'메타 fbq Purchase': r"fbq\(\s*['\"]track['\"]\s*,\s*['\"]Purchase", 'GA/구글 gtag purchase': r"gtag\(\s*['\"]event['\"]\s*,\s*['\"](purchase|conversion)",
        '네이버 wcs 전환': r"wcs_do|_nasa\s*\[\s*['\"]cnv"}


def check_tags(run, b):
    f = newest_skin(b, os.path.join('*', 'order', 'order_result.html'))
    if not f:
        run.rec('추적태그', '주문완료 추적 태그(스킨 정적)', 'INFO', '해당 없음(설정 skin_local 없음/사본 없음)', 's'); return
    src = open(f, encoding='utf-8', errors='replace').read()
    lay = newest_skin(b, os.path.join('*', 'layout', 'basic', 'layout.html'))
    if lay:
        src += open(lay, encoding='utf-8', errors='replace').read()
    import time
    age = int((time.time() - os.path.getmtime(f)) / 86400)
    for name, rx in TAGS.items():
        hit = re.search(rx, src)
        run.rec('추적태그', f'주문완료 {name}', 'PASS' if (hit and age <= 7) else 'WARN',
                f'{os.path.relpath(f, os.path.expanduser("~"))} (사본 {age}일 전) 에서 ' + ('찾음' + ('' if age <= 7 else ' — 사본이 7일 넘어 라이브와 다를 수 있음') if hit else '못 찾음 — 카페24 마케팅 연동(앱)으로 들어가면 정상일 수 있음, 미확인'), 's')


def check_mp(run, b):
    u = b.get('mp_js')
    ev = b.get('mp_alert_event', 'alert_shown')  # event name your tracking snippet sends when a customer sees an alert
    if not u:
        run.rec('기록', f'손님이 본 경고창 기록({ev})', 'INFO', '해당 없음(설정 mp_js 없음)', 'j'); return
    try:
        js = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0 patrol'}), timeout=30).read().decode('utf-8', 'replace')
    except Exception as e:
        run.rec('기록', f'손님이 본 경고창 기록({ev})', 'WARN', f'스니펫 받기 실패 {str(e)[:100]}', 'j'); return
    ok = ev in js
    run.rec('기록', f'손님이 본 경고창 기록({ev})', 'PASS' if ok else 'WARN',
            f'{u[-60:]} ' + ('경고창 기록 있음' if ok else '경고창 기록 없음 — 옛 스니펫(CDN 캐시 최대 24시간)'), 'j')
