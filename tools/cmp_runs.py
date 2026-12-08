#!/usr/bin/env python3
"""두 실행(전·후) 비교. 사용: cmp_runs.py <몰> <전 폴더> <후 폴더>"""
import json, sys, re, collections
ROOT = __import__("os").path.dirname(__import__("os").path.dirname(__import__("os").path.abspath(__file__)))
b, pa, pc = sys.argv[1:4]
A = json.load(open(f'{ROOT}/runs/{b}/{pa}/result.json')); C = json.load(open(f'{ROOT}/runs/{b}/{pc}/result.json'))
key = lambda x: (x['area'], x['name'])
print(f"== {b}: 전 {pa} F{A['fail']} W{A['warn']} P{A['pass']} → 후 {pc} F{C['fail']} W{C['warn']} P{C['pass']} {C['sec']}s | {C.get('orders_note')}")
for tag, R in (('전', A), ('후', C)):
    print(f'  {tag} FAIL 규칙별', dict(collections.Counter(x['rule'] for x in R['rows'] if x['status'] == 'FAIL')), '| WARN 규칙별', dict(collections.Counter(x['rule'] for x in R['rows'] if x['status'] == 'WARN')))
cm = collections.defaultdict(list)
for x in C['rows']: cm[key(x)].append(x['status'])
st = collections.Counter()
for x in A['rows']:
    if x['status'] != 'FAIL': continue
    s = '/'.join(sorted(set(cm.get(key(x), ['행없음'])))); st[(x['rule'], s)] += 1
print('  전 FAIL 키의 후 상태', dict(st))
for x in C['rows']:
    if x['status'] == 'FAIL': print(f"  후 FAIL [{x['rule']}] {x['area']}|{x['name']} :: {x['detail'][:260]}")
arr = lambda R: collections.Counter(re.sub(r'\s*(결제창 도착|주문 정보 확인 레이어 도착|주문 제출 직전).*', '', x['name']) for x in R['rows'] if x['area'] == '결제' and re.search('결제창 도착|확인 레이어 도착|주문 제출 직전', x['name']) and x['status'] == 'PASS')
a, c = arr(A), arr(C)
print(f'  결제창 도착 PASS 전 {sum(a.values())} → 후 {sum(c.values())}')
for k in sorted(set(a) | set(c)):
    if a[k] != c[k]: print(f'    도착 수 다름: {k} 전 {a[k]} 후 {c[k]}')
for x in C['rows']:
    if x['area'] == '결제' and re.search('결제창 도착|확인 레이어 도착|주문 제출 직전', x['name']) and x['status'] != 'PASS': print('  후 결제창 비PASS', x['status'], x['name'], '::', x['detail'][:300])
def cc(R):
    r = [x for x in R['rows'] if x['rule'] == 'c']
    return collections.Counter(x['status'] for x in r)
print('  c(끼는 화면) 전', dict(cc(A)), '후', dict(cc(C)))
for x in C['rows']:
    if x['rule'] == 'c' and x['status'] != 'PASS': print('    후 c', x['status'], x['name'], '::', x['detail'][:200])
print('  후 d(경고창) 비PASS', [(x['status'], x['name'], x['detail'][:90]) for x in C['rows'] if x['rule'] == 'd' and x['status'] in ('FAIL', 'WARN')][:12])
print('  후 k', [(x['status'], x['name'], x['detail'][:200]) for x in C['rows'] if x['rule'] == 'k'])
