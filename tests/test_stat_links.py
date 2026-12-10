"""Stat boxes at the top (Bills filed, In committee, Passed first chamber, Truly agreed & finally passed, Signed by Governor,
Changed today) are buttons that show exactly the bills that number counts (Earl, Dec 10 2026).
Fixed 2026 data with bills at every stage, a mocked clock for "Changed today", and a local server. No network."""
import datetime, json, sys, threading, http.server, socketserver
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
FX = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
BILLS = dict(base.FIXTURE)
NOW = datetime.datetime(2026, 3, 10, 18, 0, tzinfo=datetime.timezone.utc)   # 12:00 CT, March 10 2026
bills = [dict(b, key=False) for b in FX["bills"]]
for i, b in enumerate(bills):
    if i % 7 == 0: b["in_committee"] = True          # some in committee (incl. one signed, which must NOT count: stage < 7)
    if i % 5 == 0: b["changed_at"] = "2026-03-10T15:00:00+00:00"   # today in CT
    elif i % 5 == 1: b["changed_at"] = "2026-03-08T15:00:00+00:00" # two days ago
BILLS.update({"generated": "2026-03-10T17:00:00+00:00", "config": dict(FX["bills_meta"]["config"], preview=False, key_bills=[]),
              "stage_labels": FX["bills_meta"]["stage_labels"], "bills": bills})


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT / "site"), **k)
    def log_message(self, *a): pass
    def do_GET(self):
        body = None
        if self.path.startswith("/data/predictions.json"): body = {"session_year": BILLS["config"]["session_year"], "bills": {}, "members": []}
        elif self.path.startswith("/data/bills.json"): body = BILLS
        elif self.path.startswith("/data/votes.json"): body = FX["votes"]
        if body is not None:
            b = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        return super().do_GET()


fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1


def expected():
    import re
    today = NOW.astimezone(datetime.timezone(datetime.timedelta(hours=-5))).date().isoformat()
    def ct(s): return datetime.datetime.fromisoformat(s).astimezone(datetime.timezone(datetime.timedelta(hours=-5))).date().isoformat()
    return {
        "filed": len(bills),
        "committee": sum(1 for b in bills if b.get("in_committee") and b["stage"] < 7),
        "passed": sum(1 for b in bills if b["stage"] >= 4),
        "agreed": sum(1 for b in bills if b["stage"] >= 7),
        "signed": sum(1 for b in bills if re.match(r"signed", b["status"], re.I)),
        "changed": sum(1 for b in bills if b.get("changed_at") and ct(b["changed_at"]) == today),
    }


def main():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    O = f"http://127.0.0.1:{srv.server_address[1]}"
    exp = expected()
    print("expected:", exp)
    check(all(v > 0 for v in exp.values()), "test data has bills in every stat box")
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        def open_page(url, width=1440, height=1000):
            ctx = br.new_context(viewport={"width": width, "height": height})
            pg = ctx.new_page(); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.clock.set_fixed_time(NOW)
            pg.goto(url, wait_until="networkidle"); pg.wait_for_timeout(700)
            return ctx, pg, errs
        boxes = lambda pg: pg.eval_on_selector_all("#tallies [data-stat]", "els=>els.map(e=>({id:e.dataset.stat,tag:e.tagName,n:parseInt(e.querySelector('b').textContent.replace(/,/g,'')),pressed:e.getAttribute('aria-pressed'),cursor:getComputedStyle(e).cursor}))")
        listed = lambda pg: pg.eval_on_selector_all("#grid > .bill", "els=>els.map(e=>(e.querySelector('button[data-k]')||{}).dataset && e.querySelector('button[data-k]').dataset.k)")
        def count_text(pg):
            import re
            m = re.match(r"([\d,]+) bill", pg.inner_text("#count")); return int(m.group(1).replace(",", "")) if m else None
        def q(pg): return parse_qs(urlparse(pg.url).query)

        for theme in ("light", "dark"):
            ctx, pg, errs = open_page(O + "/?theme=" + theme)
            bx = boxes(pg)
            check(len(bx) == 6 and all(b["tag"] == "BUTTON" for b in bx), f"[{theme}] six stat boxes, all real buttons")
            check({b["id"]: b["n"] for b in bx} == exp, f"[{theme}] box numbers: {[(b['id'], b['n']) for b in bx]}")
            check(all(b["cursor"] == "pointer" for b in bx), f"[{theme}] pointer cursor on every box")
            for b in bx:
                pg.click(f'#tallies [data-stat="{b["id"]}"]'); pg.wait_for_timeout(400)
                n = count_text(pg); ids = listed(pg)
                u = q(pg)
                check(n == b["n"] == exp[b["id"]], f"[{theme}] click {b['id']}: list count {n} = box {b['n']}")
                check(len(ids) == min(n, 120), f"[{theme}] click {b['id']}: {len(ids)} cards shown")
                check(u.get("stat") == [b["id"]] and u.get("tab") == ["all"], f"[{theme}] click {b['id']}: URL {urlparse(pg.url).query}")
                bar = pg.inner_text("#statbar")
                check("Filter from the totals" in bar and "Clear filter" in bar, f"[{theme}] click {b['id']}: active-filter bar shown: {bar!r}")
                pressed = [x["id"] for x in boxes(pg) if x["pressed"] == "true"]
                check(pressed == [b["id"]], f"[{theme}] click {b['id']}: only that box marked active {pressed}")
                # click the same box again clears
                pg.click(f'#tallies [data-stat="{b["id"]}"]'); pg.wait_for_timeout(300)
                check("stat" not in q(pg) and not pg.locator("#statbar").is_visible(), f"[{theme}] click {b['id']} again clears the filter")
            check(not errs, f"[{theme}] no page errors {errs}")
            ctx.close()

        # shareable URLs open straight into the filtered list; default tab is Key bills, so this proves ?stat= overrides it
        for sid in exp:
            ctx, pg, errs = open_page(O + f"/?tab=all&stat={sid}")
            check(count_text(pg) == exp[sid], f"shared link ?tab=all&stat={sid}: {count_text(pg)} = {exp[sid]}")
            ctx.close()
        ctx, pg, errs = open_page(O + "/?stat=passed")
        check(count_text(pg) == exp["passed"] and q(pg).get("tab") is None, f"?stat=passed alone (no tab) shows all passed bills, not only Key bills: {count_text(pg)}")
        ctx, pg, errs = open_page(O + "/?stat=bogus")
        check(not pg.locator("#statbar").is_visible(), "unknown ?stat= value is ignored")
        ctx.close()

        # clear button, and other filters narrow the list but the bar says so
        ctx, pg, errs = open_page(O + "/")
        pg.click('#tallies [data-stat="passed"]'); pg.wait_for_timeout(300)
        pg.click("#statclear"); pg.wait_for_timeout(300)
        check("stat" not in q(pg) and not pg.locator("#statbar").is_visible(), "Clear filter button removes the stat filter and its URL part")
        # a search typed before clicking a box is cleared so the list matches the box
        pg.fill("#q", "zzzz-no-such-bill"); pg.wait_for_timeout(300)
        pg.click('#tallies [data-stat="filed"]'); pg.wait_for_timeout(300)
        check(count_text(pg) == exp["filed"] and pg.input_value("#q") == "", "clicking a box clears an earlier search so the list matches the box")
        # clicking a top tab clears the stat filter
        pg.click('#tabs [data-tab="house"]'); pg.wait_for_timeout(300)
        check("stat" not in q(pg) and not pg.locator("#statbar").is_visible() and q(pg).get("tab") == ["house"], "clicking a top tab clears the stat filter")
        ctx.close()

        # keyboard: Tab to a box and press Enter
        ctx, pg, errs = open_page(O + "/?tab=all")
        pg.focus('#tallies [data-stat="agreed"]'); pg.keyboard.press("Enter"); pg.wait_for_timeout(300)
        check(q(pg).get("stat") == ["agreed"] and count_text(pg) == exp["agreed"], "keyboard Enter on a focused box opens its list")
        pg.focus('#tallies [data-stat="signed"]'); pg.keyboard.press("Space"); pg.wait_for_timeout(300)
        check(q(pg).get("stat") == ["signed"] and count_text(pg) == exp["signed"], "keyboard Space on a focused box opens its list")
        outline = pg.evaluate("() => { var e=document.querySelector('#tallies [data-stat=\"signed\"]'); return getComputedStyle(e).outlineStyle }")
        ctx.close()

        # phone: no horizontal overflow, with and without a stat filter
        for url in (O + "/?tab=all", O + "/?tab=all&stat=filed"):
            ctx, pg, errs = open_page(url, 390, 844)
            sw = pg.evaluate("() => [document.documentElement.scrollWidth, window.innerWidth]")
            check(sw[0] <= sw[1], f"phone 390px {urlparse(url).query}: no horizontal overflow {sw}")
            check(len(boxes(pg)) == 6, "phone: six boxes")
            ctx.close()

        # existing features still work: Key/Watch top tab toggles together
        ctx, pg, errs = open_page(O + "/?tab=all")
        pg.click('#grid button[data-k]', ); pg.wait_for_timeout(100)
        pg.locator('#grid button[data-w]').nth(1).click(); pg.wait_for_timeout(100)
        pg.click('#tabs [data-tab="key"]'); pg.click('#tabs [data-tab="watch"]'); pg.wait_for_timeout(300)
        check(q(pg).get("tab") == ["key,watch"], f"Key and Watch top tabs still combine: {urlparse(pg.url).query}")
        check(pg.locator("#grid .kwsec").count() == 2, "combined view still shows two sections")
        # per-card exclusivity
        pg.click('#tabs [data-tab="key"]'); pg.click('#tabs [data-tab="watch"]'); pg.wait_for_timeout(200)  # both off -> all
        first_k = pg.locator('#grid button[data-k]').first; bid = first_k.get_attribute("data-k")
        pg.click(f'button[data-w="{bid}"]'); pg.wait_for_timeout(100)
        pg.click(f'button[data-k="{bid}"]'); pg.wait_for_timeout(100)
        check("on" in pg.get_attribute(f'button[data-k="{bid}"]', "class").split() and "on" not in pg.get_attribute(f'button[data-w="{bid}"]', "class").split(), "card Key and Watch still turn each other off")
        check(not errs, f"no page errors {errs}")
        ctx.close(); br.close()
    srv.shutdown()
    print("FAILED" if fails else "all stat-link tests passed", fails)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
