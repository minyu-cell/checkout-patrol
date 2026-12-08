#!/usr/bin/env python3
"""상품의 카카오 결제(톡체크아웃) 연동 끄기/켜기 — 바꾸기 전 값을 runs/_kakaopay_backup_*.json 에 남긴다. 예) kakaopay_flag.py mystore F 12 13"""
import sys, os, json, time, urllib.request
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
from mc import brand as BR, orders
m, flag, nos = sys.argv[1], sys.argv[2], sys.argv[3:]
assert flag in 'TF' and nos
b = BR.load(m); tok, why = orders._token(b); assert tok, why
mall = b['orders'].get('mall_id') or b['mall_id']
H = {'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json', 'X-Cafe24-Api-Version': orders.API_VERSION}
def get(n): return json.load(urllib.request.urlopen(urllib.request.Request(f'https://{mall}.cafe24api.com/api/v2/admin/products/{n}?fields=product_no,display,selling,use_kakaopay&_={time.time()}', headers=H), timeout=30))['product']
old = {n: get(n) for n in nos}
os.makedirs(f'{D}/runs', exist_ok=True); bk = f'{D}/runs/_kakaopay_backup_{m}_{time.strftime("%m%d_%H%M%S")}.json'; json.dump(old, open(bk, 'w'), ensure_ascii=False)
for n in nos:
    urllib.request.urlopen(urllib.request.Request(f'https://{mall}.cafe24api.com/api/v2/admin/products/{n}', method='PUT', headers=H, data=json.dumps({'shop_no': 1, 'request': {'use_kakaopay': flag}}).encode()), timeout=60).read()
    time.sleep(1); print(n, old[n]['use_kakaopay'], '→', get(n))
print('백업', bk)
