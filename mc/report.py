"""보고서 1장(report.html): 요약·FAIL/WARN/PASS 표(고치는 법)·경고창 문구·이동 경로 지표·단계별 캡처·'자동으로 못 보는 것'."""
import html, os, json
from . import rules as RU

C = {'FAIL': '#d0021b', 'WARN': '#e08a00', 'PASS': '#1a8f3c', 'INFO': '#666'}


def write(run, summ):
    e = html.escape
    rows = sorted(run.rows, key=lambda r: ['FAIL', 'WARN', 'PASS', 'INFO'].index(r['status']))
    h = [f"""<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>patrol {e(run.brand['name'])}</title>
<style>body{{font:14px/1.5 -apple-system,sans-serif;margin:16px;max-width:1200px}}table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #ddd;padding:4px 6px;vertical-align:top}}
.s{{font-weight:700;color:#fff;padding:1px 6px;border-radius:4px}}img{{max-width:220px;border:1px solid #ccc}}.g{{display:flex;flex-wrap:wrap;gap:8px}}.g div{{width:230px;font-size:12px}}h2{{margin-top:28px}}</style>
<h1>{e(run.brand['name'])} 손님 경로 점검 — {e(summ['when'])}</h1>
<p><b style="color:{C['FAIL']}">FAIL {summ['fail']}</b> · <b style="color:{C['WARN']}">WARN {summ['warn']}</b> · PASS {summ['pass']} · 범위 {e(summ['scope'])} · {summ['sec']}초 · 주문 생성 금지 모드={summ.get('no_order')}
{'<br><b>재현 모드: ' + e(summ['repro']) + '</b>' if summ.get('repro') else ''}<br>찌꺼기 주문: {e(str(summ.get('orders_note')))}</p>
<h2>판정 줄</h2><table><tr><th>판정</th><th>영역</th><th>항목</th><th>규칙</th><th>근거</th><th>고치는 법</th><th>캡처</th></tr>"""]
    for r in rows:
        shot = f'<a href="{e(r["shot"])}"><img src="{e(r["shot"])}" style="max-width:120px"></a>' if r.get('shot') else ''
        h.append(f"<tr><td><span class=s style='background:{C[r['status']]}'>{r['status']}</span></td><td>{e(r['area'])}</td><td>{e(r['name'])}</td>"
                 f"<td title='{e(RU.RULES.get(r['rule'], ''))}'>{e(r['rule'])}</td><td>{e(r['detail'])}</td><td>{e(r.get('fix', ''))}</td><td>{shot}</td></tr>")
    h.append('</table>')
    dl = [r for r in run.rows if r['area'] == '경고창']
    h.append('<h2>손님이 본 경고창 문구</h2>' + ('<ul>' + ''.join(f"<li>{e(r['name'])}: <b>{e(r['detail'])}</b></li>" for r in dl) + '</ul>' if dl else '<p>없음</p>'))
    p = run.metrics.get('path', {})
    h.append('<h2>이동 경로 지표(상품→결제창)</h2><table><tr><th>경로</th><th>탭</th><th>화면</th><th>초</th><th>주문서 입력칸</th><th>입력한 칸</th></tr>' +
             ''.join(f"<tr><td>{e(k)}</td><td>{v['taps']}</td><td>{v['screens']}</td><td>{v['sec']}</td><td>{v.get('form_fields')}</td><td>{v['typed']}</td></tr>" for k, v in p.items()) + '</table>')
    pb = run.metrics.get('pay_btn', {})
    if pb:
        h.append('<h2>주문서 결제하기 버튼 위치</h2><table><tr><th>경로</th><th>하단 고정</th><th>주문서 길이(화면)</th><th>버튼 위치(화면째)</th><th>결제수단→버튼</th><th>마지막 입력칸→버튼</th></tr>' +
                 ''.join(f"<tr><td>{e(k)}</td><td>{v.get('fixed')}</td><td>{v.get('formScreens')}</td><td>{v.get('btnAtScreen')}</td><td>{v.get('fromPay')}</td><td>{v.get('fromInput')}</td></tr>" for k, v in pb.items()) + '</table>')
    op = run.metrics.get('order_posts', {})
    if op:
        h.append('<h2>차단기가 본 주문 계열 요청(주문 생성 차단 실증)</h2><ul>' + ''.join(f"<li>{e(k)}: {e(' | '.join(v))}</li>" for k, v in op.items()) + '</ul>')
    sug = suggestions(run)
    if sug:
        h.append('<h2>개선 제안(지표 기준)</h2><ul>' + ''.join(f'<li>{e(s)}</li>' for s in sug) + '</ul>')
    h.append('<h2>단계별 캡처</h2>')
    flows = {}
    for s in run.steps:
        flows.setdefault(s['flow'], []).append(s)
    for f, ss in flows.items():
        h.append(f'<h3>{e(f)}</h3><div class=g>' + ''.join(f"<div>{e(s['label'])} · {s['t']}s<br><small>{e(s['url'])}</small><br>" + (f"<a href='{e(s['shot'])}'><img src='{e(s['shot'])}'></a>" if s['shot'] else '') + '</div>' for s in ss) + '</div>')
    h.append('<h2>자동으로 못 보는 것</h2><ul>' + ''.join(f'<li>{e(x)}</li>' for x in RU.CANT_SEE) + '</ul>')
    h.append('<h2>규칙</h2><ul>' + ''.join(f'<li><b>{k}</b> {e(v)}</li>' for k, v in RU.RULES.items()) + '</ul>')
    open(os.path.join(run.outdir, 'report.html'), 'w').write('\n'.join(h))


def suggestions(run):
    out = []
    for k, v in run.metrics.get('path', {}).items():
        if v['screens'] > 2:
            out.append(f'{k}: 상품→결제창 화면 {v["screens"]}개 — 구매하기→주문서 사이 화면을 없애면 이탈 지점 1곳 감소')
        if v['taps'] > 8:
            out.append(f'{k}: 탭 {v["taps"]}번 — 배송지 레이어·확인 레이어 단계 줄이기 검토')
        if (v.get('form_fields') or 0) > 12:
            out.append(f'{k}: 주문서 보이는 입력칸 {v["form_fields"]}개 — 비회원 필수칸(이메일·비밀번호 등) 줄이기 검토')
    return out
