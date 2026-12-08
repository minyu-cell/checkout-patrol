"""주문서 DOM 탐침(읽기만, 결제하기 안 누름): 결제수단 라디오·보이는 select·카드 관련 요소 덤프. 사용: probe_orderform.py <몰> [쿠키k=v]"""
import sys, os, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from playwright.sync_api import sync_playwright
from mc import brand as BR, core
from mc.journey import Journey
from mc.core import Tapper
b = BR.load(sys.argv[1]); b['own'] = False
run = core.Run(b, '/tmp/patrol_probe_' + b['id'], 'probe')
with sync_playwright() as p:
    br = {}
    J = Journey(run, lambda e: br.setdefault(e, getattr(p, e).launch(headless=True)), b)
    if len(sys.argv) > 2:
        k, v = sys.argv[2].split('='); J.variant = {'cookies': {k: v}}
    c, g = J._ctx('samsung', 'safe'); pg = c.new_page(); tp = Tapper(run, pg, c, g, 'samsung', 'probe')
    J.open_product(tp, b['products'][0]); J.go_buy(tp, b['products'][0], 'direct'); J.pass_interstitials(tp)
    pg.wait_for_timeout(3000)
    out = pg.evaluate("""()=>({url:location.pathname,
      pm:[...document.querySelectorAll('input[name=addr_paymethod]')].map(i=>i.value+(i.checked?'*':'')),
      sel:[...document.querySelectorAll('select')].map(e=>({id:e.id,name:e.name,vis:!!e.getClientRects().length,w:e.offsetWidth,val:e.value,n:e.options.length,o1:(e.options[1]||{}).text})).filter(x=>/card|bank|pay|halbu|install/i.test(x.id+x.name)||x.vis),
      card:[...document.querySelectorAll('[id*=card i],[class*=card i]')].filter(e=>e.getClientRects().length).slice(0,14).map(e=>e.tagName+'#'+e.id+'.'+String(e.className).slice(0,40)+' :'+(e.innerText||'').trim().slice(0,30).replace(/\\s+/g,' ')),
      agree:[...document.querySelectorAll('input[type=checkbox]')].filter(e=>/agree/i.test(e.id+e.name)).map(e=>e.id+(e.checked?'*':''))})""")
    print(json.dumps(out, ensure_ascii=False, indent=1)[:3500])
    c.close()
    for x in br.values(): x.close()
