#!/usr/bin/env python3
"""카카오 결제 연동 상품의 대표·목록 그림을 사람이 눈으로 본 결과를 남긴다 — 검사 z 가 읽음.
사용: kakaopay_seen.py sheet <몰>  (안 본 그림 모아 보기) / kakaopay_seen.py mark <몰> ok|flagged <상품번호…|all>"""
import sys, os, io, json, time, urllib.request
D = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, D)
from mc import brand as BR, orders, extra
cmd, m = sys.argv[1:3]; b = BR.load(m); tok, why = orders._token(b); assert tok, why
mall = b['orders'].get('mall_id') or b['mall_id']
L = json.load(urllib.request.urlopen(urllib.request.Request(f'https://{mall}.cafe24api.com/api/v2/admin/products?limit=100&fields=product_no,use_kakaopay,detail_image,list_image&_={time.time()}', headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json', 'X-Cafe24-Api-Version': orders.API_VERSION}), timeout=30))['products']
S = json.load(open(extra.SEEN)) if os.path.exists(extra.SEEN) else {}
s = S.setdefault(m, {})
imgs = [(p['product_no'], p[f]) for p in L if p.get('use_kakaopay') == 'T' for f in ('detail_image', 'list_image') if p.get(f)]
todo = [(n, u) for n, u in imgs if u.split('/')[-1] not in s]
if cmd == 'sheet':
    from PIL import Image, ImageDraw
    W = 220; sh = Image.new('RGB', (8 * W, ((max(len(todo), 1) - 1) // 8 + 1) * (W + 16)), 'white'); d = ImageDraw.Draw(sh)
    for i, (n, u) in enumerate(todo):
        im = Image.open(io.BytesIO(urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent': 'Mozilla/5.0'}), timeout=20).read())).convert('RGB').resize((W - 4, W - 4))
        x, y = (i % 8) * W, (i // 8) * (W + 16); sh.paste(im, (x, y + 14)); d.text((x + 2, y), str(n), fill='red')
    sh.save(f'/tmp/kakaopay_{m}.jpg'); print(len(todo), f'/tmp/kakaopay_{m}.jpg')
else:
    v, nos = sys.argv[3], sys.argv[4:]; assert v in ('ok', 'flagged')
    for n, u in (todo if nos == ['all'] else [(n, u) for n, u in imgs if str(n) in nos]): s[u.split('/')[-1]] = v
    json.dump(S, open(extra.SEEN, 'w'), ensure_ascii=False, indent=1); print(m, {x: list(s.values()).count(x) for x in ('ok', 'flagged')})
