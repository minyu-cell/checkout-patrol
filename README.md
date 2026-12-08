# checkout-patrol

An automated "mystery shopper" for Cafe24 (Korean e-commerce platform) storefronts. It walks the real customer path — product page → buy now → order form → payment window — exactly like a shopper who keeps every default, on mobile and desktop, and reports anything that blocks the purchase.

We run it every morning and after every storefront skin change, so a broken checkout is found by a script instead of by lost sales.

## What it catches

- Pop-ups, alerts and interstitials that stop the flow (login walls, "same item already in cart", agreement warnings)
- Buttons rendered off-screen or covered by other elements
- Form values that disappear between steps (name, phone, address)
- Payment window never opening for a given payment method
- Tracking pixels that fire (or don't) on the landing page — measured for free while blocking them so test runs never pollute ad data
- Regressions between two runs (`tools/diff_runs.py`, `tools/cmp_runs.py`)

Each run saves a `result.json`, screenshots for every failure and a human-readable report.

## Layout

```
patrol.py      CLI: run / list / daily / pushcheck / watchdog
mc/core.py        browser session, request guard (blocks trackers & real orders)
mc/journey.py     the customer journeys (guest / member, PC / mobile)
mc/extra.py       extra checks (order form fields, payment methods)
mc/static.py      static checks without a browser (skin scripts, tracking event names)
mc/sweep.py       page sweep (horizontal overflow, JS errors, broken images, 404 links)
mc/rules.py       PASS / WARN / FAIL rules and fix hints
mc/report.py      report output
mc/orders.py      cross-check with real orders via Cafe24 Admin API (optional)
mc/brand.py       per-store config loader
brands/           store configs (see _example_minimal.json, _daily.example.json)
tools/            probes and run comparison helpers
```

## Quick start

```bash
pip install -r requirements.txt && playwright install chromium webkit
cp brands/_example_minimal.json brands/mystore.json   # set "base" and product numbers
python3 patrol.py run mystore --scope one          # one quick path on a mobile Chromium profile
python3 patrol.py run mystore                      # full run: Android / iPhone (WebKit) / PC
```

Scopes: `one`, `quick`, `full` (default). `daily` runs the stores listed in `brands/_daily.json` (copy `_daily.example.json`).

Store config (minimal):

```json
{"base": "https://your-mall.cafe24.com", "products": ["12"], "own": false}
```

Optional keys: `qa_member` (test member login, password read from macOS Keychain), `orders` (`{"token_file": "..."}` — a JSON file with a Cafe24 Admin API `access_token`; refreshing it is up to you), `allowed_steps` (tracking event names your receiver accepts), `mp_js` + `mp_alert_event` (your tracking snippet URL and the event name it sends when a customer sees an alert).

Optional environment variables: `DASHBOARD_DIR` (folder with your own helper scripts), `MC_NETLOG`, `MC_ALLOW_ECLOG`, `MC_SWAP_JS`, `MC_SWAP_SHOT` (debug switches).

`tools/kakaopay_flag.py` is not read-only: it changes a product setting through the Cafe24 API (it saves the previous value first).

The checker never completes a real payment — it stops when the payment window opens.

## Status

Runs daily on our live storefronts. Most source comments were removed for this public release; report text is in Korean.

## License

MIT — see [LICENSE](LICENSE).
