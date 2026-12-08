"""규칙 h 마무리: 점검 시작 뒤 카페24에 생긴 주문(찌꺼기) 수. 읽기만(주문 취소·삭제 ✗ — 생기면 사람에게 보고)."""
import os, sys, json, datetime, urllib.request, urllib.parse

API_VERSION = '2026-03-01'


def _token(brand):
    o = brand.get('orders') or {}
    tf = os.path.expanduser(o.get('token_file', ''))
    if not tf or not os.path.exists(tf):
        return None, f'토큰 파일 없음 {tf}'
    if o.get('refresh', False):  # set true only if you provide your own cafe24_token helper in DASHBOARD_DIR
        sys.path.insert(0, os.environ.get('DASHBOARD_DIR', os.path.expanduser('~/dashboard')))
        try:
            import cafe24_token as CT
            return CT.ensure_fresh(tf)['token'], ''
        except Exception as e:
            return None, f'토큰 갱신 실패 {str(e)[:80]}'
    try:
        d = json.load(open(tf))
        return d.get('access_token') or d.get('token'), ''
    except Exception as e:
        return None, str(e)[:80]


def new_orders(brand, since):
    """since(datetime, KST) 이후 주문일 주문 목록. 반환 (list|None, 메모)."""
    tok, why = _token(brand)
    if not tok:
        return None, why
    mall = brand['orders'].get('mall_id') or brand['mall_id']
    d0 = since.date().isoformat(); d1 = datetime.date.today().isoformat()

    allo = []
    for page in range(10):
        q = urllib.parse.urlencode({'start_date': d0, 'end_date': d1, 'date_type': 'order_date', 'limit': 200, 'offset': page * 200, 'embed': 'receivers'})
        req = urllib.request.Request(f'https://{mall}.cafe24api.com/api/v2/admin/orders?{q}',
                                     headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json', 'X-Cafe24-Api-Version': API_VERSION})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                got = json.loads(r.read()).get('orders', [])
        except Exception as e:
            return None, f'주문 조회 실패 {str(e)[:100]}'
        allo += got
        if len(got) < 200:
            break
    qa = str((brand.get('qa_member') or {}).get('id') or '')
    out = []
    for o in allo:
        od = (o.get('order_date') or '')[:19]
        try:
            t = datetime.datetime.fromisoformat(od)
        except Exception:
            continue
        if t >= since.replace(tzinfo=None) - datetime.timedelta(minutes=2):
            rc = (o.get('receivers') or [{}])[0]
            out.append(dict(order_id=o.get('order_id'), date=od, paid=o.get('paid'), buyer=o.get('billing_name'), receiver=rc.get('name'),
                            member=o.get('member_id'),
                            test=any('점검' in str(x or '') for x in (o.get('billing_name'), rc.get('name'))) or bool(qa and str(o.get('member_id') or '') == qa)))
    return out, ''
