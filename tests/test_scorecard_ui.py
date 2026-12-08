"""Browser tests for the Scorecard tab with fixed real 2026 vote data (tests/fixtures/scorecard_2026.json)
and a mocked GitHub Gist API (no real token, no network to GitHub)."""
import copy, csv, io, json, sys, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
FX = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
BILLS = dict(base.FIXTURE)
BILLS.update({"generated": "2026-11-11T16:00:00+00:00", "config": dict(FX["bills_meta"]["config"], preview=False),
              "stage_labels": FX["bills_meta"]["stage_labels"], "bills": FX["bills"]})
VOTES = FX["votes"]
STATE = {"bills": BILLS, "votes": VOTES}
FILE = "aligned-mo-bill-tracker-key-bills.json"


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


def py_score(member_id, positions, weights):
    """Independent re-implementation for simple cases (no reconsiderations on these bills)."""
    mi = [m["id"] for m in VOTES["members"]].index(member_id)
    ch = VOTES["members"][mi]["chamber"]
    earned = possible = 0
    for v in VOTES["votes"]:
        if v.get("kind") == "procedural" or v["motion"] not in VOTES["scored_by_default"] or v["chamber"] != ch: continue
        ps = {positions[b] for b in v.get("bills", []) if positions.get(b) in ("supported", "opposed")}
        if len(ps) != 1: continue
        p = ps.pop(); code = v["r"][mi]
        w = weights.get("vote:" + v["id"]) or max([weights.get(b, 1) for b in v.get("bills", [])] + [1])
        if code in "YN":
            possible += w
            if (p == "supported") == (code == "Y"): earned += w
    return None if not possible else round(100 * earned / possible, 1)


def main():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{srv.server_address[1]}/"
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])

        def new_page(w=1440, h=1100, theme="light", tab="score"):
            ctx = br.new_context(viewport={"width": w, "height": h}, timezone_id="America/Chicago", accept_downloads=True)
            ctx.clock.install(time="2026-12-07T18:00:00-06:00")
            pg = ctx.new_page(); logs = []
            pg.on("console", lambda m: logs.append({"type": m.type, "text": m.text}))
            pg.on("pageerror", lambda e: logs.append({"type": "error", "text": str(e)}))
            pg.route("https://api.github.com/**", base.mock_gist_api)
            pg.goto(U + f"?theme={theme}&tab={tab}", wait_until="networkidle"); pg.wait_for_timeout(400)
            return ctx, pg, logs

        def errors(logs): return [l for l in logs if l["type"] == "error" or base.TOKEN in l["text"]]

        # 1. no positions yet -> friendly empty state + bills panel
        ctx, pg, logs = new_page()
        txt = pg.inner_text("#score")
        check("Legislator scorecard" in txt and "How scores work" in txt, "Scorecard tab shows heading and method note")
        check("Mark bills Supported or Opposed to build your scorecard" in txt, "empty state when no positions are set")
        check(pg.locator(".scbills select[data-pos]").count() == len(FX["bills"]), "bills panel lists every bill with a floor vote, with a Position dropdown")
        check(pg.locator("#grid .bill").count() == 0 and not pg.is_visible("#controls"), "bill grid and bill filters hidden on the Scorecard tab")

        # 2. set positions in the panel -> table appears, scores match an independent calculation
        pg.select_option('select[data-pos="HB2872"]', "supported"); pg.wait_for_timeout(100)
        pg.select_option('select[data-pos="HB1625"]', "opposed"); pg.wait_for_timeout(100)
        pg.select_option('select[data-pos="HB3080"]', "opposed"); pg.wait_for_timeout(100)
        rows = pg.locator("#sctbody tr[data-scm]").count()
        check(rows > 150, f"member table shows legislators ({rows})")
        pos = {"HB2872": "supported", "HB1625": "opposed", "HB3080": "opposed"}
        sample = ["H001-farnan", VOTES["members"][40]["id"], next(m["id"] for m in VOTES["members"] if m["chamber"] == "Senate")]
        for mid in sample:
            want = py_score(mid, pos, {})
            got = pg.inner_text(f'#sctbody tr[data-scm="{mid}"] td.scpct').strip()
            exp = "—" if want is None else (f"{want:g}%" if want != int(want) else f"{int(want)}%")
            check(got.endswith(exp), f"{mid}: page shows {got!r}, independent calc {exp}")
        tab = pg.inner_text('#tabs button[data-tab="score"]')
        check("Scorecard" in tab, f"tab label: {tab!r}")

        # 3. bill weight (on the panel / bill card) recalculates instantly
        check(pg.locator('select[data-wt="HB2872"]').count() == 1, "weight select appears once a bill is Supported/Opposed")
        pg.select_option('select[data-wt="HB2872"]', "5"); pg.wait_for_timeout(100)
        want = py_score("H001-farnan", pos, {"HB2872": 5})
        got = pg.inner_text('#sctbody tr[data-scm="H001-farnan"] td.scpct')
        check(got.strip().endswith(f"{want:g}%"), f"bill weight 5 recalculates: {got.strip()} vs {want}")
        wt = json.loads(pg.evaluate("() => localStorage.getItem('aligned-mo-leg-wt-2026')"))
        check(wt["HB2872"]["w"] == 5 and wt["HB2872"]["ts"] > 0, "bill weight saved per session in localStorage")

        # 4. filters + sort
        pg.select_option("#scch", "Senate"); pg.wait_for_timeout(80)
        names = pg.locator("#sctbody .scname").all_inner_texts()
        check(names and all(n.startswith("Sen.") for n in names), f"chamber filter: {len(names)} senators")
        pg.select_option("#scpt", "D"); pg.wait_for_timeout(80)
        check(all(t == "D" for t in pg.locator("#sctbody tr td:nth-child(4)").all_inner_texts()), "party filter")
        pg.select_option("#scch", ""); pg.select_option("#scpt", ""); pg.select_option("#scsrt", "score-asc"); pg.wait_for_timeout(80)
        pcts = [t for t in pg.locator("#sctbody td.scpct").all_inner_texts() if "%" in t]
        nums = [float(t.split()[-1].rstrip("%")) for t in pcts]
        check(nums == sorted(nums), "sort lowest score first")
        pg.fill("#scq", "farnan"); pg.wait_for_timeout(80)
        check(pg.locator("#sctbody tr[data-scm]").count() == 1, "search by name")
        check(pg.evaluate("() => document.activeElement.id") == "scq", "search box keeps focus while typing")

        # 5. CSV download of the list
        with pg.expect_download() as d:
            pg.click("#sccsv")
        data = Path(d.value.path()).read_text(encoding="utf-8-sig")
        rows_csv = list(csv.reader(io.StringIO(data)))
        check(rows_csv[0][:5] == ["Legislator", "Chamber", "District", "Party", "Score (%)"] and len(rows_csv) == 2 and "Farnan" in rows_csv[1][0], f"list CSV: {rows_csv[:2]}")
        pg.fill("#scq", ""); pg.wait_for_timeout(80)

        # 6. member detail: every scored vote, per-vote override
        pg.click('#sctbody tr[data-scm="H001-farnan"] .scname'); pg.wait_for_timeout(200)
        det = pg.inner_text("#score")
        check("Rep. Jeff Farnan" in det and "House District 1" in det, "detail view header")
        vrows = pg.locator(".scvotes tbody tr").count()
        check(vrows >= 3, f"detail lists scored votes ({vrows})")
        heads = pg.locator(".scvotes thead th").all_inner_texts()
        check(heads == ["Date", "Bill", "Vote on", "Your position", "Their vote", "Result", "Weight", "Record"], f"detail columns {heads}")
        check(pg.locator(".scvotes a[href*='jrnpdf']").count() >= 1 and pg.locator(".scvotes a[href*='rollcalls']").count() >= 1, "journal and roll-call links")
        sel = pg.locator(".scvotes select[data-wt^='vote:']").first
        vkey = sel.get_attribute("data-wt")
        check("Bill weight" in sel.inner_text(), "per-vote select defaults to the bill weight")
        before = pg.inner_text(".scbig b")
        sel.select_option("1" if "(5)" in sel.inner_text() else "5"); pg.wait_for_timeout(150)
        wt = json.loads(pg.evaluate("() => localStorage.getItem('aligned-mo-leg-wt-2026')"))
        check(vkey in wt, f"per-vote override saved ({vkey})")
        vid = vkey[5:]
        w2 = {"HB2872": 5, vkey: wt[vkey]["w"]}
        want = py_score("H001-farnan", pos, w2)
        after = pg.inner_text(".scbig b")
        check(after == (f"{want:g}%"), f"per-vote override recalculates: {before} -> {after} (independent {want})")
        pg.locator(f'.scvotes select[data-wt="{vkey}"]').select_option(""); pg.wait_for_timeout(150)
        wt = json.loads(pg.evaluate("() => localStorage.getItem('aligned-mo-leg-wt-2026')"))
        check(wt[vkey]["w"] == 0 and pg.inner_text(".scbig b") == before, "override removed (stored as 0 so the removal syncs)")
        with pg.expect_download() as d:
            pg.click("#sccsv1")
        mc = list(csv.reader(io.StringIO(Path(d.value.path()).read_text(encoding="utf-8-sig"))))
        check(mc[0] == ["Legislator", "Rep. Jeff Farnan"] and len(mc) == 4 + vrows, "member CSV has every scored vote")

        # 7. print view: branded, no site chrome, no dropdowns
        pg.emulate_media(media="print"); pg.wait_for_timeout(100)
        vis = pg.evaluate("""() => ({hdr: getComputedStyle(document.querySelector('header')).display, tabs: getComputedStyle(document.getElementById('tabs')).display,
            brand: getComputedStyle(document.querySelector('#score .scbrand')).display, sel: getComputedStyle(document.querySelector('#score .wtsel')).display,
            nav: getComputedStyle(document.querySelector('#score .scnav')).display})""")
        check(vis == {"hdr": "none", "tabs": "none", "brand": "flex", "sel": "none", "nav": "none"}, f"print stylesheet: {vis}")
        pg.screenshot(path=str(ROOT / "screenshots-live" / "test-scorecard-print-media.png"), full_page=True)
        pg.emulate_media(media="screen")
        pg.click("[data-scback]"); pg.wait_for_timeout(100)
        check(pg.locator("#sctbody").count() == 1, "back to the list")
        check(not errors(logs), f"no console errors: {errors(logs)}")
        ctx.close()

        # 8. weights sync through the secret gist (old gist has only stars + positions)
        base.GISTS.clear()
        base.GISTS.append({"id": "g1", "description": base.FIXTURE and "Aligned MO Bill Tracker — private key bills", "public": False,
                           "files": {FILE: {"filename": FILE, "truncated": False, "content": json.dumps({"v": 1, "sessions": {
                               "2026": {"add": ["SB1019"], "del": [], "ts": {"SB1019": 5}, "positions": {"SB1019": {"p": "opposed", "ts": 5}}}}})}}})
        ctx, pg, logs = new_page()
        pg.click("#syncbtn"); pg.fill("#sync-token", base.TOKEN); pg.click("#sync-connect"); pg.wait_for_timeout(900); base.close_dlg(pg)
        check(pg.inner_text("#syncstat") == "Synced", "connects to an old-format gist")
        check(pg.locator("#sctbody tr").count() > 0, "position from the gist builds the scorecard")
        if not pg.evaluate("() => document.querySelector('.scbills').open"): pg.click(".scbills summary"); pg.wait_for_timeout(100)
        pg.select_option('select[data-wt="SB1019"]', "4"); pg.wait_for_timeout(1500)
        g = json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"]["2026"]
        check(g.get("weights", {}).get("SB1019", {}).get("w") == 4 and g["add"] == ["SB1019"] and g["positions"]["SB1019"]["p"] == "opposed",
              "weight pushed to the gist; old stars and positions kept")
        # another computer changes the weight later and adds a per-vote override -> pulled on focus
        g["weights"]["SB1019"] = {"w": 2, "ts": 4102444800000}
        g["weights"]["vote:S2026-062-004"] = {"w": 5, "ts": 4102444800000}
        base.GISTS[0]["files"][FILE]["content"] = json.dumps({"v": 1, "sessions": {"2026": g}})
        pg.click("button[data-tab=house]"); pg.wait_for_timeout(100)
        pg.evaluate("() => window.dispatchEvent(new Event('focus'))"); pg.wait_for_timeout(1200)
        wt = json.loads(pg.evaluate("() => localStorage.getItem('aligned-mo-leg-wt-2026')"))
        check(wt["SB1019"]["w"] == 2 and wt["vote:S2026-062-004"]["w"] == 5, "newer remote weights pulled in (last change wins)")
        pg.click("button[data-tab=score]"); pg.wait_for_timeout(200)
        check(pg.locator('select[data-wt="SB1019"]').input_value() == "2", "UI shows the synced weight")
        check(not errors(logs), f"no console errors / token leaks during sync: {errors(logs)}")
        ctx.close()

        # 9. other tabs, stars, dark mode, mobile still fine
        ctx, pg, logs = new_page(theme="dark", tab="house")
        check(pg.locator("#grid .bill").count() > 0 and pg.is_visible("#controls"), "House tab renders cards with filters")
        check(pg.locator("#score").is_hidden(), "scorecard hidden on other tabs")
        pg.click('button[data-k="HB1625"]'); pg.click("button[data-tab=key]"); pg.wait_for_timeout(100)
        check("HB 1625" in pg.inner_text("#grid"), "stars still work")
        pg.click("button[data-tab=score]"); pg.wait_for_timeout(100)
        check(pg.evaluate("() => document.documentElement.classList.contains('dark')"), "dark mode on the scorecard")
        check(not errors(logs), "no console errors (dark)")
        ctx.close()
        ctx, pg, logs = new_page(w=390, h=844)
        pg.select_option('select[data-pos="HB2872"]', "supported"); pg.wait_for_timeout(100)
        ov = pg.evaluate("() => document.documentElement.scrollWidth")
        check(ov <= 392, f"mobile: page does not scroll sideways (scrollWidth {ov})")
        pg.click("#sctbody tr[data-scm] .scname"); pg.wait_for_timeout(100)
        check(pg.locator(".scvotes").count() == 1 and pg.evaluate("() => document.documentElement.scrollWidth") <= 392, "mobile detail view (table scrolls inside its box)")
        ctx.close()

        # 10. 2027 with no votes yet -> friendly empty state
        STATE["bills"] = copy.deepcopy(base.FIXTURE); STATE["votes"] = {"session_year": 2027, "members": VOTES["members"][:3], "votes": []}
        ctx, pg, logs = new_page()
        t = pg.inner_text("#score")
        check("No floor votes have been recorded yet for the 2027 Regular Session" in t, "2027 empty state")
        check(not errors(logs), "no console errors (2027 empty)")
        ctx.close()
        br.close()
    srv.shutdown()
    print("FAILED" if fails else "all scorecard UI tests passed", fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
