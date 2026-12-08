"""화면의 '구매·장바구니·비회원·약관' 글자 버튼 위치 실측. 사용: probe_buttons.py <URL> [scrollY] [click_selector]"""
import sys, json
from playwright.sync_api import sync_playwright
sys.path.insert(0, __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__))))
from mc.core import DEVICES, KOR
url = sys.argv[1]; sy = int(sys.argv[2]) if len(sys.argv) > 2 else 0; clk = sys.argv[3] if len(sys.argv) > 3 else None
JS = r"""()=>[...document.querySelectorAll('a,button,span,input[type=button],input[type=checkbox],label')].filter(e=>{const t=(e.innerText||e.value||'').trim();return (/구매|장바구니|비회원|가입 없이|동의/.test(t)&&t.length<40)||e.type==='checkbox'}).filter(e=>e.getClientRects().length).map(e=>{const r=e.getBoundingClientRect();const cs=getComputedStyle(e);return {tag:e.tagName,cls:String(e.className).slice(0,40),id:e.id,t:(e.innerText||e.value||'').trim().replace(/\s+/g,' ').slice(0,30),top:Math.round(r.top),h:Math.round(r.height),vis:cs.visibility,chk:e.type==='checkbox'?e.checked:undefined,name:e.name||undefined}}).filter(x=>x.h>0).slice(0,60)"""
with sync_playwright() as p:
    b = p.chromium.launch(headless=True); c = b.new_context(**DEVICES['samsung']['kw'], **KOR); pg = c.new_page()
    pg.goto(url, wait_until='load', timeout=60000); pg.wait_for_timeout(3000)
    pg.evaluate(f'window.scrollTo(0,{sy})'); pg.wait_for_timeout(1500)
    if clk:
        pg.locator(clk).first.tap(); pg.wait_for_timeout(2500)
    print(pg.url[:100])
    for x in pg.evaluate(JS): print(json.dumps(x, ensure_ascii=False))
    b.close()
