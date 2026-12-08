"""몰 설정 파일 읽기. 최소 = {"base": "https://몰주소", "products": ["16"]} — 나머지는 카페24 기본값, 없는 항목(FTP·스킨·믹스패널·QA회원·주문조회)은 '해당 없음'으로 건너뜀."""
import os, json, re

D = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_SEL = {

    'buy_open': ['.jsLayerBtn', '#actionBuy', 'a.btnSubmit', 'span.btnSubmit', 'button.btnSubmit',
                 'a:has-text("구매하기")', 'button:has-text("구매하기")', 'a:has-text("바로구매")', 'button:has-text("바로구매")', 'a:has-text("바로 구매")',

                 '.m-bottom-btn--buy', 'a.btn-buy', 'a.btnBuy', 'a[class*=buy i]', 'button[class*=buy i]', 'a:has-text("BUY")', 'button:has-text("BUY")', 'a:has-text("주문하기")'],
    'buy_open_text': r'구매|BUY|주문',
    'buy_submit': ['#skinSheet .btnSubmit', '.buy-sheet .btnSubmit', '.buy-sheet [class*=buy]', '#actionBuy', 'a.btnSubmit', 'button.btnSubmit', 'a:has-text("바로구매")', 'a:has-text("바로 구매")', 'button:has-text("바로구매")', 'a:has-text("구매하기")', 'button:has-text("구매하기")',
                   'a.btn-buy', 'a.btnBuy', '.m-bottom-btn--buy', 'a[class*=buy i]', 'button[class*=buy i]', 'a:has-text("BUY")', 'button:has-text("BUY")'],
    'buy_submit_text': r'구매|BUY|주문',
    'cart': ['#skinSheet .actionCart', '.actionCart', '#actionCart', 'a.btn-cart', 'a:has-text("장바구니")', 'button:has-text("장바구니")', 'a:has-text("CART")', 'button:has-text("CART")'],
    'cart_text': r'장바구니|CART',
    'guest_btn': ['a.btnNormal[href*="orderform"]', 'a:has-text("비회원")', 'button:has-text("비회원")', 'a:has-text("가입 없이")', 'button:has-text("가입 없이")', 'a[href*="noMember"]:not([href*="noMemberOrder"])', 'a[href*="orderform"]'],

    'guest_text': r'비회원(?!\s*주문\s*조회)|가입\s*없이|바로\s*구매|주문하기',
    'npay': ['.npay_btn_pay', '[id^=NaverChk_Button] a', '.npay_btn_link'],
    'kakaopay': ['#kakao-checkout-button .__checkout_btn_buy', '.__checkout_btn_buy'],
    'detail_total': ['#totalPrice', '.totalPrice', '#span_product_price_text'],
}
DEFAULT_CHECKOUT = {

    'addr_open': '.sheetpay-addr-add, .sheetpay-addr-open',
    'addr_save': '.sheetpay-addr-save',
    'pay_btn': ['#orderFixItem .btnSubmit', '#btn_payment', 'a:has-text("결제하기")', 'button:has-text("결제하기")'],
}


def load(name):
    p = name if name.endswith('.json') else os.path.join(D, 'brands', name + '.json')
    b = json.load(open(p))
    b.setdefault('id', os.path.basename(p)[:-5])
    b.setdefault('name', b['id'])
    b['base'] = b['base'].rstrip('/')
    b.setdefault('mall_id', re.sub(r'^https?://(www\.)?', '', b['base']).split('.')[0])
    prods = []
    for x in b.get('products', []):
        if isinstance(x, (str, int)):
            x = {'no': str(x), 'path': f'/product/detail.html?product_no={x}'}
        prods.append(x)
    b['products'] = prods
    sel = dict(DEFAULT_SEL); sel.update(b.get('sel', {})); b['sel'] = sel
    ck = dict(DEFAULT_CHECKOUT); ck.update(b.get('checkout', {})); b['checkout'] = ck
    b.setdefault('pages', ['/', '/order/basket.html', '/member/login.html', '/member/join.html'])
    b.setdefault('landing_query', 'utm_source=meta&utm_medium=paid&utm_campaign=patrol&fbclid=patrol_test&gclid=patrol_test')
    b.setdefault('own', True)
    return b


def all_brands():
    return sorted(f[:-5] for f in os.listdir(os.path.join(D, 'brands')) if f.endswith('.json') and not f.startswith('_'))
