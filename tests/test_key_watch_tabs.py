"""Top tabs: ★ Key bills and 👁 Watch are toggles that can both be on (combined view, two labeled sections).
One on = that list only; both off = all bills; other tabs are single-select and clear the toggles; URL ?tab=key,watch
(and the old ?tab=key / ?tab=watch); the Predictions tab still lists key and watched bills. The per-card Key/Watch
exclusivity is unchanged."""
import json, sys, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
DATA = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
BILLS = dict(base.FIXTURE)
BILLS.update({"generated": "2026-11-11T16:00:00+00:00", "config": dict(DATA["bills_meta"]["config"], preview=False, key_bills=[]),
              "stage_labels": DATA["bills_meta"]["stage_labels"], "bills": [dict(b, key=False) for b in DATA["bills"]]})
YEAR = "2026"


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT / "site"), **k)
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/data/predictions.json"):
            body = json.dumps({"session_year": BILLS["config"]["session_year"], "bills": {}, "members": []}).encode()
        elif self.path.startswith("/data/bills.json"): body = json.dumps(BILLS).encode()
        elif self.path.startswith("/data/votes.json"): body = json.dumps(DATA["votes"]).encode()
        else: return super().do_GET()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)


fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1


def main():
    subprocess_build = __import__("subprocess").run([sys.executable, str(ROOT / "build_page.py")], capture_output=True)
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{srv.server_address[1]}/"
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        for w, name in ((1440, "desktop"), (390, "phone")):
            ctx = br.new_context(viewport={"width": w, "height": 1000})
            ctx.add_init_script(f"localStorage.setItem('mo-leg-keys-{YEAR}', JSON.stringify({{add:['HB2872','HB1625'],del:[],ts:{{HB2872:5,HB1625:5}}}}));localStorage.setItem('mo-leg-watch-{YEAR}', JSON.stringify({{add:['HB3080','HB1607'],del:[],ts:{{HB3080:5,HB1607:5}}}}))")
            pg = ctx.new_page(); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            st = lambda: pg.evaluate("""() => ({tab: TAB, url: location.search, on: [...document.querySelectorAll('#tabs button')].filter(b => b.classList.contains('on')).map(b => b.dataset.tab),
                pressed: [...document.querySelectorAll('#tabs button[data-tab=key],#tabs button[data-tab=watch]')].map(b => b.getAttribute('aria-pressed')),
                secs: [...document.querySelectorAll('.kwsec')].map(e => e.innerText.replace(/\\s+/g, ' ')), cards: [...document.querySelectorAll('#grid .bill h4 a')].map(e => e.innerText.replace(/\\s+/g, ''))})""")
            pg.goto(U + "?tab=key", wait_until="networkidle"); pg.wait_for_timeout(600)
            s = st(); check(s["tab"] == "key" and sorted(s["cards"]) == ["HB1625", "HB2872"] and s["pressed"] == ["true", "false"], f"[{name}] ?tab=key shows key bills only: {s['cards']} {s['pressed']}")
            pg.click("#tabs button[data-tab=watch]"); pg.wait_for_timeout(250)
            s = st(); check(s["tab"] == "key,watch" and s["url"] == "?tab=key,watch", f"[{name}] clicking Watch while Key is on -> both, URL {s['url']}")
            check(s["on"] == ["key", "watch"] and s["pressed"] == ["true", "true"], f"[{name}] both toggles look pressed, aria-pressed true: {s['on']} {s['pressed']}")
            check(s["secs"] == ["★ Key bills 2", "👁 Watched bills 2"], f"[{name}] two labeled sections, Key first: {s['secs']}")
            check(sorted(s["cards"][:2]) == ["HB1625", "HB2872"] and sorted(s["cards"][2:]) == ["HB1607", "HB3080"], f"[{name}] key cards then watched cards: {s['cards']}")
            counts = pg.eval_on_selector_all("#tabs button[data-tab=key] .n, #tabs button[data-tab=watch] .n", "els => els.map(e => e.innerText)")
            check(counts == ["2", "2"], f"[{name}] tab counts kept: {counts}")
            pg.click("#tabs button[data-tab=key]"); pg.wait_for_timeout(250)
            s = st(); check(s["tab"] == "watch" and s["url"] == "?tab=watch" and sorted(s["cards"]) == ["HB1607", "HB3080"] and s["pressed"] == ["false", "true"], f"[{name}] Key toggled off -> watch only: {s['cards']} {s['url']}")
            pg.click("#tabs button[data-tab=watch]"); pg.wait_for_timeout(250)
            s = st(); check(s["tab"] == "all" and s["url"] == "?tab=all" and s["on"] == [] and len(s["cards"]) > 4, f"[{name}] both off -> all bills ({len(s['cards'])} cards) {s['url']}")
            pg.click("#tabs button[data-tab=key]"); pg.wait_for_timeout(200)
            pg.click("#tabs button[data-tab=watch]"); pg.wait_for_timeout(200)
            pg.click("#tabs button[data-tab=house]"); pg.wait_for_timeout(250)
            s = st(); check(s["tab"] == "house" and s["on"] == ["house"], f"[{name}] another tab clears the Key and Watch toggles: {s['on']}")
            for q, want in (("key,watch", "key,watch"), ("watch,key", "key,watch"), ("key", "key"), ("watch", "watch"), ("all", "all")):
                pg.goto(U + "?tab=" + q, wait_until="networkidle"); pg.wait_for_timeout(500)
                check(st()["tab"] == want, f"[{name}] ?tab={q} -> {st()['tab']}")
            pg.goto(U + "?tab=key,watch", wait_until="networkidle"); pg.wait_for_timeout(500)
            pg.reload(wait_until="networkidle"); pg.wait_for_timeout(500)
            check(st()["tab"] == "key,watch", f"[{name}] combined state survives a reload")
            # per-card exclusivity still holds inside the combined view
            pg.click('#grid button[data-w="HB2872"]'); pg.wait_for_timeout(250)
            s = st(); check("HB2872" in s["cards"] and s["cards"].index("HB2872") >= 2, f"[{name}] per-card: watching a key bill moves it to the Watched section: {s['cards']}")
            k = json.loads(pg.evaluate(f"() => localStorage.getItem('mo-leg-keys-{YEAR}')"))
            check("HB2872" in k["del"], f"[{name}] per-card exclusivity unchanged (key removed): {k}")
            check(not errs, f"[{name}] no page errors {errs}")
            ctx.close()
        br.close()
    srv.shutdown()
    print("FAILED" if fails else "all key/watch tab tests passed", fails)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
