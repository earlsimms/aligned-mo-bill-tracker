"""Browser tests for the Watch button (right of the key star), the Watch tab, private watch sync
through a mocked GitHub Gist, and the rule that watch-only bills are left out of the scorecard."""
import copy, json, sys, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
FX = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
BILLS = dict(base.FIXTURE)
BILLS.update({"generated": "2026-11-11T16:00:00+00:00", "config": dict(FX["bills_meta"]["config"], preview=False, key_bills=[]),
              "stage_labels": FX["bills_meta"]["stage_labels"], "bills": [dict(b, key=False) for b in FX["bills"]]})
VOTES = FX["votes"]
STATE = {"bills": BILLS, "votes": VOTES}
FILE = "mo-bill-tracker-key-bills.json"
YEAR = "2026"


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT / "site"), **k)
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/data/predictions.json"):
            # empty predictions for the fixture session (Predicted votes has its own tests)
            body = json.dumps({"session_year": STATE["bills"]["config"]["session_year"], "bills": {}, "members": []}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        for name in ("bills", "votes"):
            if self.path.startswith(f"/data/{name}.json"):
                body = json.dumps(STATE[name]).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        return super().do_GET()


fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1


def main():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{srv.server_address[1]}/"
    base.GISTS.clear()
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])

        def new_page(w=1440, h=1000, theme="light", tab="house"):
            ctx = br.new_context(viewport={"width": w, "height": h}, timezone_id="America/Chicago")
            pg = ctx.new_page(); logs = []
            pg.on("console", lambda m: logs.append({"type": m.type, "text": m.text}))
            pg.on("pageerror", lambda e: logs.append({"type": "error", "text": str(e)}))
            pg.route("https://api.github.com/**", base.mock_gist_api)
            pg.goto(U + f"?theme={theme}&tab={tab}", wait_until="networkidle"); pg.wait_for_timeout(500)
            return ctx, pg, logs

        def errors(logs): return [l for l in logs if l["type"] == "error" or base.TOKEN in l["text"]]

        # 1. placement: Watch directly right of Key on every card
        ctx, pg, logs = new_page()
        n_cards = pg.locator("#grid .bill").count()
        check(pg.locator("#grid button[data-w]").count() == n_cards and n_cards > 5, f"every card has a Watch button ({n_cards})")
        order = pg.evaluate("""() => [...document.querySelectorAll('#grid .bill')].every(c => { var k=c.querySelector('.badges button[data-k]'), w=c.querySelector('.badges button[data-w]');
            return k && w && k.nextElementSibling === w && k.getBoundingClientRect().right <= w.getBoundingClientRect().left + 1 })""")
        if not order:
            print("   debug:", pg.evaluate("""() => { var c=document.querySelector('#grid .bill .badges'); return c.innerHTML + ' || ' + [...c.children].map(e=>e.tagName+':'+Math.round(e.getBoundingClientRect().left)+'-'+Math.round(e.getBoundingClientRect().right)+'/'+Math.round(e.getBoundingClientRect().top)).join(' ') }"""))
        check(order, "Watch is the next element to the right of the Key star")
        check(pg.locator("#grid button[data-w]").first.inner_text().replace("\n", " ").strip().endswith("Watch"), "button shows eye + Watch")
        check(pg.get_attribute("#grid button[data-w]", "aria-pressed") == "false", "default not watched")

        # 2. independent of the star
        pg.click('button[data-w="HB2872"]'); pg.wait_for_timeout(100)
        check(pg.get_attribute('button[data-w="HB2872"]', "aria-pressed") == "true" and "on" in pg.get_attribute('button[data-w="HB2872"]', "class"), "click marks watched")
        check("on" not in (pg.get_attribute('button[data-k="HB2872"]', "class") or ""), "watching does not star the bill")
        pg.click('button[data-k="HB1625"]'); pg.wait_for_timeout(100)
        check(pg.get_attribute('button[data-w="HB1625"]', "aria-pressed") == "false", "starring does not watch the bill")
        ls = json.loads(pg.evaluate(f"() => localStorage.getItem('mo-leg-watch-{YEAR}')"))
        check(ls["add"] == ["HB2872"] and ls["ts"]["HB2872"] > 0, f"watched saved per session in localStorage: {ls}")
        tabs = pg.inner_text("#tabs").replace("\n", " ")
        check("👁Watch1" in tabs.replace(" ", ""), f"Watch tab with count: {tabs}")
        tab_order = pg.eval_on_selector_all("#tabs button", "els=>els.map(e=>e.dataset.tab)")
        check(tab_order[:2] == ["key", "watch"], f"Watch tab next to Key bills: {tab_order}")

        # 3. Watch tab lists only watched bills; unwatch from there
        pg.click("button[data-tab=watch]"); pg.wait_for_timeout(200)
        ids = pg.eval_on_selector_all("#grid > .bill", "els=>els.map(e=>e.querySelector('button[data-w]').dataset.w)")
        check(ids == ["HB2872"], f"Watch tab shows watched bills only: {ids}")
        pg.click('button[data-w="HB2872"]'); pg.wait_for_timeout(200)
        check("No watched bills yet" in pg.inner_text("#grid"), "friendly empty state on the Watch tab")
        ls = json.loads(pg.evaluate(f"() => localStorage.getItem('mo-leg-watch-{YEAR}')"))
        check(ls["del"] == ["HB2872"], "unwatch stored as a removal (so it syncs)")
        pg.click('button[data-w]') if pg.locator('button[data-w]').count() else None
        check(not errors(logs), f"no console errors: {errors(logs)}")
        ctx.close()

        # 4. scorecard: watch-only bills with a position are left out; key + watched counts
        ctx, pg, logs = new_page(tab="score")
        pg.click("button[data-tab=house]"); pg.wait_for_timeout(200)
        for bid, val in [("HB2872", "supported"), ("HB1625", "opposed"), ("HB3080", "supported")]:
            pg.select_option(f'select[data-pos="{bid}"]', val); pg.wait_for_timeout(60)
        pg.click("button[data-tab=score]"); pg.wait_for_timeout(400)
        before = pg.inner_text("#sccount")
        pg.click("button[data-tab=house]"); pg.wait_for_timeout(200)
        pg.click('button[data-w="HB2872"]'); pg.wait_for_timeout(100)          # watch-only + supported -> excluded
        pg.click('button[data-w="HB1625"]'); pg.click('button[data-k="HB1625"]'); pg.wait_for_timeout(100)  # watch + key -> counted
        pg.click("button[data-tab=score]"); pg.wait_for_timeout(400)
        after = pg.inner_text("#sccount")
        panel = pg.inner_text(".scbills") if pg.locator(".scbills").count() else ""
        print("   before:", before, "| after:", after)
        def scored_n(t):
            import re; m = re.search(r"(\d+) scored vote", t); return int(m.group(1)) if m else None
        hb2872_votes = sum(1 for v in VOTES["votes"] if v.get("bills") == ["HB2872"] and v["motion"] in VOTES["scored_by_default"] and v.get("kind") != "procedural")
        check(scored_n(before) is not None and scored_n(after) == scored_n(before) - hb2872_votes,
              f"watch-only HB 2872 removed from the scorecard ({scored_n(before)} -> {scored_n(after)}, HB2872 votes {hb2872_votes})")
        pg.click(".scbills summary") if pg.locator(".scbills").count() and not pg.evaluate("() => document.querySelector('.scbills').open") else None
        panel_ids = pg.eval_on_selector_all(".scbrow a b", "els=>els.map(e=>e.innerText.replace(/\\s/g,''))")
        check("HB2872" not in panel_ids and "HB1625" in panel_ids and "HB3080" in panel_ids, f"bills panel: {panel_ids}")
        check("are never ★ Key and never scored" in pg.inner_text(".scmeth"), "method note explains the exclusive watch rule")
        ctx.close()

        # 4b. mutually exclusive: Key on -> Watch off, Watch on -> Key off, both changes timestamped
        ctx, pg, logs = new_page()
        on = lambda bid, a: "on" in (pg.get_attribute(f'button[data-{a}="{bid}"]', "class") or "").split()
        ls = lambda kind: json.loads(pg.evaluate(f"() => localStorage.getItem('mo-leg-{kind}-{YEAR}')") or "{}")
        pg.click('button[data-w="HB3080"]'); pg.wait_for_timeout(80)
        pg.click('button[data-k="HB3080"]'); pg.wait_for_timeout(80)
        check(on("HB3080", "k") and not on("HB3080", "w"), "turning on Key turns off Watch")
        k, w = ls("keys"), ls("watch")
        check("HB3080" in k["add"] and "HB3080" in w["del"] and "HB3080" not in w["add"] and k["ts"]["HB3080"] == w["ts"]["HB3080"], f"both changes stored with the same timestamp: key {k} watch {w}")
        pg.click('button[data-w="HB3080"]'); pg.wait_for_timeout(80)
        check(on("HB3080", "w") and not on("HB3080", "k"), "turning on Watch turns off Key")
        k, w = ls("keys"), ls("watch")
        check("HB3080" in w["add"] and "HB3080" in k["del"] and k["ts"]["HB3080"] == w["ts"]["HB3080"], f"watch on + key off, same timestamp: key {k} watch {w}")
        pg.click('button[data-w="HB3080"]'); pg.wait_for_timeout(80)   # un-watch
        check(not on("HB3080", "w") and not on("HB3080", "k"), "un-watching does not turn Key back on")
        check(not errors(logs), f"no console errors: {errors(logs)}")
        ctx.close()

        # 4c. stored data with a bill marked both (old local data): Key wins, Watch removed with a newer timestamp, and the cleanup syncs
        base.GISTS.clear()
        base.GISTS.append({"id": "g1", "description": "Missouri General Assembly Bill Tracker — private key bills", "public": False,
                           "files": {FILE: {"filename": FILE, "truncated": False, "content": json.dumps({"v": 1, "sessions": {
                               YEAR: {"add": ["HB1625"], "del": [], "ts": {"HB1625": 5}, "watch": {"add": ["HB1625", "HB2007"], "del": [], "ts": {"HB1625": 9, "HB2007": 9}}}}})}}})
        ctx = br.new_context(viewport={"width": 1440, "height": 1000})
        ctx.add_init_script(f"localStorage.setItem('mo-leg-gist-token', {json.dumps(base.TOKEN)});localStorage.setItem('mo-leg-keys-{YEAR}', JSON.stringify({{add:['HB1625'],del:[],ts:{{HB1625:5}}}}));localStorage.setItem('mo-leg-watch-{YEAR}', JSON.stringify({{add:['HB1625'],del:[],ts:{{HB1625:9}}}}))")
        pg = ctx.new_page(); logs = []
        pg.on("pageerror", lambda e: logs.append(str(e)))
        pg.route("https://api.github.com/**", base.mock_gist_api)
        pg.goto(U + "?tab=house", wait_until="networkidle"); pg.wait_for_timeout(1500)
        w = json.loads(pg.evaluate(f"() => localStorage.getItem('mo-leg-watch-{YEAR}')"))
        check(on("HB1625", "k") and not on("HB1625", "w") and "HB1625" in w["del"] and w["ts"]["HB1625"] > 9, f"stored 'both' cleaned: Key stays, Watch removed with newer ts: {w}")
        check(on("HB2007", "w"), "watch-only bill from the gist is kept")
        g = json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"][YEAR]
        check("HB1625" not in g.get("watch", {}).get("add", []) and "HB1625" in g["watch"]["del"] and g["watch"]["ts"]["HB1625"] > 9 and "HB1625" in g["add"], f"cleanup written to the gist: {g}")
        # an older open tab re-adds the watch (timestamp not newer than the cleanup) and syncs
        g["watch"] = {"add": ["HB1625", "HB2007"], "del": [], "ts": {"HB1625": 9, "HB2007": 9}}
        base.GISTS[0]["files"][FILE]["content"] = json.dumps({"v": 1, "sessions": {YEAR: g}})
        pg.evaluate("() => window.dispatchEvent(new Event('focus'))"); pg.wait_for_timeout(1500)
        check(on("HB1625", "k") and not on("HB1625", "w"), "old tab re-adding Watch is resolved to Key")
        g = json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"][YEAR]
        check("HB1625" not in g["watch"]["add"] and "HB1625" in g["watch"]["del"], f"gist cleaned again: {g}")
        check(not logs, f"no page errors {logs}")
        ctx.close()

        # 5. sync: old gist (stars + positions) gains watch; removals sync
        base.GISTS.clear()
        base.GISTS.append({"id": "g1", "description": "Missouri General Assembly Bill Tracker — private key bills", "public": False,
                           "files": {FILE: {"filename": FILE, "truncated": False, "content": json.dumps({"v": 1, "sessions": {
                               YEAR: {"add": ["HB1625"], "del": [], "ts": {"HB1625": 5}, "positions": {"HB1625": {"p": "opposed", "ts": 5}}}}})}}})
        ctx, pg, logs = new_page()
        pg.click('button[data-w="HB3080"]'); pg.wait_for_timeout(100)
        pg.click("#syncbtn"); pg.fill("#sync-token", base.TOKEN); pg.click("#sync-connect"); pg.wait_for_timeout(1000); base.close_dlg(pg)
        g = json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"][YEAR]
        check(g.get("watch", {}).get("add") == ["HB3080"] and g["add"] == ["HB1625"] and g["positions"]["HB1625"]["p"] == "opposed",
              f"watch pushed to an old-format gist without losing stars/positions: {g}")
        # other computer watches HB2007 and un-watches HB3080 later
        g["watch"] = {"add": ["HB2007"], "del": ["HB3080"], "ts": {"HB2007": 4102444800000, "HB3080": 4102444800000}}
        base.GISTS[0]["files"][FILE]["content"] = json.dumps({"v": 1, "sessions": {YEAR: g}})
        pg.evaluate("() => window.dispatchEvent(new Event('focus'))"); pg.wait_for_timeout(1200)
        check(pg.get_attribute('button[data-w="HB2007"]', "aria-pressed") == "true" and pg.get_attribute('button[data-w="HB3080"]', "aria-pressed") == "false",
              "remote watch + removal pulled in (last change wins)")
        # copy-link backup includes watch
        pg.click("#syncbtn")
        url = pg.evaluate("""() => location.origin + location.pathname + '#' + MOKeySync.encodeHash(collectKeySessions())""")
        dec = pg.evaluate("(u) => MOKeySync.decodeHash(new URL(u).hash)", url)
        check(dec[YEAR].get("watch", {}).get("add") == ["HB2007"], f"copy-link backup carries watched bills: {dec[YEAR].get('watch')}")
        check(not errors(logs), f"no console errors / token leaks: {errors(logs)}")
        ctx.close()

        # 6. dark + mobile
        for theme, w in [("dark", 1440), ("light", 390)]:
            ctx, pg, logs = new_page(w=w, theme=theme)
            check(pg.locator("#grid button[data-w]").count() > 0, f"{theme}/{w}: Watch buttons render")
            check(not errors(logs), f"{theme}/{w}: no console errors")
            ctx.close()
        br.close()
    srv.shutdown()
    print("FAILED" if fails else "all watch UI tests passed", fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
