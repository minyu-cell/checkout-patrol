"""몰 상품 화면 버튼 구조 실측(설정 파일 잡을 때 1회용). 사용: probe.py <url>"""
import sys, json
from playwright.sync_api import sync_playwright
UA="Mozilla/5.0 (Linux; Android 14; SM-S918N) AppleWebKit/537.36 (KHTML, like Gecko) SamsungBrowser/25.0 Chrome/121.0.0.0 Mobile Safari/537.36"
JS="""()=>[...document.querySelectorAll('[data-buy-sheet],a,button,span[class*=Btn],span[class*=btn],div[class*=btn],input[type=button]')].filter(e=>{const r=e.getBoundingClientRect();return r.width>20&&r.height>15&&getComputedStyle(e).visibility!='hidden'&&/구매|장바구니|buy-sheet|바로|주문|결제|BUY|Npay|카카오|선물/i.test(e.innerText||e.value||'')}).map(e=>{const r=e.getBoundingClientRect();return [e.tagName,(e.id?'#'+e.id:'')+'.'+String(e.className).trim().split(/\\s+/).slice(0,3).join('.'),(e.innerText||e.value||'').trim().replace(/\\s+/g,' ').slice(0,20),Math.round(r.top),Math.round(r.bottom),getComputedStyle(e).position]}).slice(0,30)"""
with sync_playwright() as p:
    b=p.chromium.launch(); c=b.new_context(user_agent=UA,viewport={'width':360,'height':740},is_mobile=True,has_touch=True,locale='ko-KR'); pg=c.new_page()
    pg.goto(sys.argv[1],wait_until='load',timeout=90000); pg.wait_for_timeout(5000)
    print('URL',pg.url); print(pg.evaluate('innerHeight'))
    for r in pg.evaluate(JS): print(r)
    pg.mouse.wheel(0,900); pg.wait_for_timeout(2500); print('--스크롤 후', pg.evaluate('scrollY'))

    for r in pg.evaluate(JS): print(r)
    b.close()
