#!/usr/bin/env python3
"""두 실행의 FAIL 을 '종류'(기기·상품·횟수 빼고)로 묶어 직전 대비 새로 생긴/사라진 것을 보여 준다. 사용: diff_runs.py <옛 폴더> <새 폴더>"""
import json, sys, re
from collections import Counter, defaultdict
DEV = r'(samsung|iphone|pc|kakao|insta|youtube|naverapp|desktop)'
def kind(x):
    n = x.get('name', '')
    n = re.sub(DEV + r'·상품\d+·', '', n); n = re.sub(r'\(\d+번째\)', '', n); n = re.sub(r'·(새주문서|기존주문서)', '', n)
    d = str(x.get('detail', ''))
    m = re.search(r'(alert|confirm): ([^\[{]{0,40})', d)
    return (x.get('rule', ''), x.get('area', ''), n.strip()[:46], (m.group(2).strip() if m else ''))
def load(p):
    r = json.load(open(p + '/result.json')); rows = r.get('rows') or r.get('results') or []
    return r, rows
(_, a), (rb, b) = load(sys.argv[1]), load(sys.argv[2])
ca, cb = Counter(x.get('status') for x in a), Counter(x.get('status') for x in b)
print('옛', dict(ca), '| 새', dict(cb))
fa, fb = defaultdict(list), defaultdict(list)
for x in a:
    if x.get('status') == 'FAIL': fa[kind(x)].append(x)
for x in b:
    if x.get('status') == 'FAIL': fb[kind(x)].append(x)
for title, keys in (('계속', sorted(set(fa) & set(fb))), ('새로 생김', sorted(set(fb) - set(fa))), ('사라짐', sorted(set(fa) - set(fb)))):
    print(f'## {title} {len(keys)}종')
    for k in keys:
        ex = (fb.get(k) or fa.get(k))[0]
        print(f"  {k[0]} | {k[1]} | {k[2]} | {k[3]} | 옛{len(fa.get(k, []))} 새{len(fb.get(k, []))} | {str(ex.get('detail',''))[:110]}")
