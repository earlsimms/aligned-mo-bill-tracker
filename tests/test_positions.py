"""Browser tests for the bill Position dropdown (Supported / Opposed / Neutral),
with a mocked GitHub Gist API (no real token, no network to GitHub)."""
import copy, json, sys
from pathlib import Path

from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

FIXTURE = copy.deepcopy(base.FIXTURE)
# extra bills so filters / New tab combinations have choices
for b in FIXTURE["bills"]:
    b["filed_date"] = "2026-12-07"; b["filed_kind"] = "Prefiled"
FIXTURE["bills"].append(dict(FIXTURE["bills"][0], id="HB32", number=32, label="HB 32",
                             title="Education funding", short_title="Education funding"))
base.FIXTURE.clear(); base.FIXTURE.update(FIXTURE)

FILE = "aligned-mo-bill-tracker-key-bills.json"
TOKEN = base.TOKEN


def gist_sessions():
    return json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"]


def seed_gist(sessions):
    base.GISTS.clear()
    base.GISTS.append({"id": "1", "description": "Aligned MO Bill Tracker — private key bills",
                       "public": False, "files": {FILE: {"filename": FILE, "content": json.dumps({"v": 1, "sessions": sessions}), "truncated": False}}})


fails = 0
def check(cond, msg):
    global fails
    if not cond:
        print("FAIL", msg); fails += 1
    else:
        print("OK  ", msg)


def main():
    httpd, origin = base.serve()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])

        def new_page(width=1440, height=1100):
            ctx = browser.new_context(viewport={"width": width, "height": height}, timezone_id="America/Chicago")
            ctx.clock.install(time="2026-12-07T18:00:00-06:00")
            page = ctx.new_page()
            logs = []
            page.on("console", lambda m: logs.append({"type": m.type, "text": m.text}))
            page.on("pageerror", lambda e: logs.append({"type": "error", "text": str(e)}))
            page.route("https://api.github.com/**", base.mock_gist_api)
            return ctx, page, logs

        def pos(page, bid, val):
            page.select_option(f'select[data-pos="{bid}"]', val)
            page.wait_for_timeout(80)

        def connect(page):
            page.click("#syncbtn"); page.fill("#sync-token", TOKEN); page.click("#sync-connect")
            page.wait_for_timeout(900); base.close_dlg(page)

        # 1. Dropdown present, accessible, default no position, label appears
        ctx, page, logs = new_page()
        page.goto(origin + "?theme=light&tab=house", wait_until="networkidle")
        page.wait_for_timeout(300)
        n_cards = page.locator("#grid .bill").count()
        check(page.locator("#grid select[data-pos]").count() == n_cards and n_cards >= 2, "every card has a Position dropdown")
        check(page.evaluate("() => document.querySelector('select[data-pos=HB31]').tagName") == "SELECT", "control is a real <select>")
        lab = page.evaluate("""() => { var s=document.querySelector('select[data-pos=HB31]'); var l=document.querySelector('label[for="'+s.id+'"]'); return l && l.textContent }""")
        check(lab == "Position", "select has an associated <label>Position</label>")
        opts = page.locator('select[data-pos="HB31"] option').all_inner_texts()
        check(opts == ["No position", "Supported", "Opposed", "Neutral"], f"options: {opts}")
        check(page.input_value('select[data-pos="HB31"]') == "", "default is No position")
        check(page.locator("#grid .poslbl").count() == 0, "no colored label when no position")
        check(page.locator("#fpos").count() == 1, "Position filter exists")
        fopts = page.locator("#fpos option").all_inner_texts()
        check(fopts == ["All positions", "Supported", "Opposed", "Neutral", "No position"], f"filter options: {fopts}")

        page.focus('select[data-pos="HB31"]'); pos(page, "HB31", "supported"); pos(page, "HB32", "opposed")
        check(page.locator("#grid .bill:has(select[data-pos=HB31]) .poslbl").inner_text().strip().endswith("Supported"), "Supported label shown on HB 31")
        check(page.evaluate("document.activeElement && document.activeElement.id") == "pos-HB32", "focus stays on the changed select after re-render")
        saved = json.loads(page.evaluate("localStorage.getItem('aligned-mo-leg-pos-2027')"))
        check(saved["HB31"]["p"] == "supported" and saved["HB32"]["p"] == "opposed", "saved in per-session localStorage")
        page.reload(wait_until="networkidle"); page.wait_for_timeout(300)
        check(page.input_value('select[data-pos="HB31"]') == "supported", "position persists after reload")

        # 2. Filter combinations
        page.select_option("#fpos", "supported")
        labels = page.locator("#grid .bill h4 a").all_inner_texts()
        check(labels == ["HB 31"], f"filter Supported -> {labels}")
        page.select_option("#fpos", "none")
        check(page.locator("#grid .bill").count() == 0, "House tab, No position -> none (both House bills marked)")
        page.select_option("#fpos", "")
        page.click("button[data-tab=senate]")
        pos(page, "SB1", "neutral")
        page.select_option("#fpos", "neutral")
        labels = page.locator("#grid .bill h4 a").all_inner_texts()
        check(labels == ["SB 1"], f"Senate tab + Neutral -> {labels}")
        page.select_option("#fpos", "none")
        labels = page.locator("#grid .bill h4 a").all_inner_texts()
        check(labels == ["SB 2"], f"Senate tab + No position -> {labels}")
        page.fill("#q", "illegal")
        check(page.locator("#grid .bill h4 a").all_inner_texts() == ["SB 2"], "search + No position")
        page.fill("#q", "courts")
        check(page.locator("#grid .bill").count() == 0, "search for Neutral bill + No position -> none")
        page.fill("#q", "")
        page.select_option("#fpos", "")
        page.click("button[data-tab=new]")
        page.select_option("#fpos", "opposed")
        labels = page.locator("#grid .bill h4 a").all_inner_texts()
        check(labels == ["HB 32"], f"New bills tab + Opposed -> {labels}")
        page.select_option("#fpos", "")
        base.star(page, "HB31")
        page.click("button[data-tab=key]")
        page.select_option("#fpos", "supported")
        check(page.locator("#grid .bill h4 a").all_inner_texts() == ["HB 31"], "Key bills tab + Supported")
        page.select_option("#fpos", "opposed")
        check(page.locator("#grid .bill").count() == 0 and "No" in page.inner_text("#grid"), "Key bills tab + Opposed -> empty state")
        print("     key-tab empty text:", page.inner_text("#grid").strip()[:120])
        page.select_option("#fpos", "")
        base.console_ok(logs)
        ctx.close()

        # 3. Dark mode label readability + mobile layout
        for theme in ("light", "dark"):
            ctx, page, logs = new_page()
            page.goto(origin + f"?theme={theme}&tab=house", wait_until="networkidle")
            page.evaluate("""() => localStorage.setItem('aligned-mo-leg-pos-2027', JSON.stringify({HB31:{p:'supported',ts:1}}))""")
            page.reload(wait_until="networkidle"); page.wait_for_timeout(300)
            pos(page, "HB32", "opposed")
            ratios = page.evaluate("""() => {
              function lum(c){var m=c.match(/\\d+(\\.\\d+)?/g).map(Number);var a=m.slice(0,3).map(v=>{v/=255;return v<=0.03928?v/12.92:Math.pow((v+0.055)/1.055,2.4)});return 0.2126*a[0]+0.7152*a[1]+0.0722*a[2]}
              return [...document.querySelectorAll('.poslbl')].map(e=>{var s=getComputedStyle(e);var l1=lum(s.color),l2=lum(s.backgroundColor);return Math.round(((Math.max(l1,l2)+0.05)/(Math.min(l1,l2)+0.05))*100)/100})}""")
            check(len(ratios) == 2 and min(ratios) >= 4.5, f"{theme}: position labels contrast >= 4.5 ({ratios})")
            base.console_ok(logs)
            ctx.close()

        ctx, page, logs = new_page(390, 844)
        page.goto(origin + "?theme=light&tab=house", wait_until="networkidle")
        page.wait_for_timeout(300)
        pos(page, "HB31", "supported")
        box = page.locator('select[data-pos="HB31"]').bounding_box()
        check(box and box["height"] >= 28, f"mobile: select tap height {box and round(box['height'])}")
        check(page.locator("#fpos").is_visible(), "mobile: Position filter visible")
        sw = page.evaluate("document.documentElement.scrollWidth")
        base.console_ok(logs)
        print("     mobile scrollWidth", sw, "(pre-existing wide data-sources table ~528)")
        ctx.close()

        # 4. Mocked gist sync: existing gist with stars only (old format) -> positions added, stars kept
        seed_gist({"2027": {"add": ["SB2"], "del": [], "ts": {"SB2": 1000}}})
        ctxA, A, logsA = new_page()
        A.goto(origin + "?theme=light&tab=house", wait_until="networkidle")
        pos(A, "HB31", "supported")
        connect(A)
        s = gist_sessions()["2027"]
        check("SB2" in s["add"], "old gist: star kept after sync")
        check(s.get("positions", {}).get("HB31", {}).get("p") == "supported", "position written into the same gist file")
        check(len(base.GISTS) == 1, "still one gist")

        # second computer picks up stars + positions
        ctxB, B, logsB = new_page()
        B.goto(origin + "?theme=light&tab=house", wait_until="networkidle")
        connect(B)
        check(B.input_value('select[data-pos="HB31"]') == "supported", "second computer received the position")
        B.click("button[data-tab=key]")
        check(B.locator('#grid .bill.key:has(select[data-pos="SB2"])').count() == 1, "second computer received the star")
        B.click("button[data-tab=house]")

        # change on B (newer) -> A gets it; clear on B -> A gets removal
        B.wait_for_timeout(20)
        pos(B, "HB31", "opposed")
        B.wait_for_timeout(1300)
        check(gist_sessions()["2027"]["positions"]["HB31"]["p"] == "opposed", "changed position pushed")
        A.evaluate("() => window.dispatchEvent(new Event('focus'))"); A.wait_for_timeout(900)
        check(A.input_value('select[data-pos="HB31"]') == "opposed", "first computer got the newer change")
        pos(B, "HB31", "")
        B.wait_for_timeout(1300)
        check(gist_sessions()["2027"]["positions"]["HB31"]["p"] == "", "clearing recorded as a tombstone")
        A.evaluate("() => window.dispatchEvent(new Event('focus'))"); A.wait_for_timeout(900)
        check(A.input_value('select[data-pos="HB31"]') == "", "clearing synced to the first computer")
        check(A.locator("#grid .bill:has(select[data-pos=HB31]) .poslbl").count() == 0, "label removed after synced clear")
        check("SB2" in gist_sessions()["2027"]["add"], "stars still intact after position changes")
        base.console_ok(logsA); base.console_ok(logsB)
        ctxA.close(); ctxB.close()

        # 5. Conflict: offline older local change loses to newer remote change
        seed_gist({"2027": {"add": [], "positions": {"SB1": {"p": "neutral", "ts": 5000}}}})
        ctxC, C, logsC = new_page()
        C.goto(origin + "?theme=light&tab=senate", wait_until="networkidle")
        C.evaluate("() => localStorage.setItem('aligned-mo-leg-pos-2027', JSON.stringify({SB1:{p:'supported',ts:100},SB2:{p:'opposed',ts:100}}))")
        C.reload(wait_until="networkidle"); C.wait_for_timeout(200)
        connect(C)
        check(C.input_value('select[data-pos="SB1"]') == "neutral", "newer remote position wins conflict")
        check(C.input_value('select[data-pos="SB2"]') == "opposed", "local-only position kept")
        check(gist_sessions()["2027"]["positions"]["SB2"]["p"] == "opposed", "local-only position pushed to gist")
        base.console_ok(logsC)
        ctxC.close()

        # 6. Backup link includes positions
        ctxD, Dp, logsD = new_page()
        Dp.goto(origin + "?theme=light&tab=senate", wait_until="networkidle")
        pos(Dp, "SB1", "supported"); pos(Dp, "SB2", "neutral")
        Dp.click("#syncbtn")
        Dp.evaluate("() => { window.__copied = null; navigator.clipboard.writeText = async (t) => { window.__copied = t; }; }")
        Dp.click("#sync-copy"); Dp.wait_for_timeout(200)
        link = Dp.evaluate("window.__copied")
        check(link and "#keys=v1." in link, "backup link produced")
        ctxD.close()
        ctxE, E, logsE = new_page()
        E.goto(link, wait_until="networkidle"); E.wait_for_timeout(400)
        check(E.locator("#importbar").evaluate("e => e.className.includes('on')"), "import offer shown for positions-only link")
        check("2 bill positions" in E.inner_text("#importmsg"), "import message counts positions")
        E.click("#import-yes"); E.wait_for_timeout(300)
        check(E.input_value('select[data-pos="SB1"]') == "supported" and E.input_value('select[data-pos="SB2"]') == "neutral", "backup link restored positions")
        base.console_ok(logsE)
        ctxE.close()

        browser.close()
    httpd.shutdown()
    if fails:
        print(fails, "failed"); sys.exit(1)
    print("all position tests passed")


if __name__ == "__main__":
    main()
