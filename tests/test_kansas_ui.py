"""Aligned site, Missouri | Kansas state tabs (Earl, Dec 10 2026). Offline: Kansas data comes from the offline Kansas
pipeline run on saved official kslegislature.gov data (tests/test_kansas.py), Missouri data from the 2026 fixture, GitHub Gist API mocked.

Checks: Missouri is the default and old ?tab=/?stat= links stay on Missouri; ?state=ks opens Kansas; the six stat boxes,
search, Key/Watch (they turn each other off), the combined Key+Watch view, the Concurrent resolutions tab, the
"predictions coming later" note, the scorecard note, dark mode and the phone layout all work on Kansas; Kansas marks use
their own browser storage and their own "ks-<year>" section of the same private Gist, and never touch Missouri's.

Cross-site: the original Missouri tracker (earlsimms/mo-legislature-2027) is served read-only from a temporary copy at
/ms/ on the same origin, and must keep reading and writing its Missouri marks while leaving the Kansas section alone."""
import json, os, re, shutil, subprocess, sys, tempfile, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
MS_REPO = Path(os.environ.get("MS_REPO", "/workspace/mo-legislature-2027"))
SHOTS = Path(os.environ.get("KS_SHOTS", tempfile.mkdtemp()))
FX = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
MO = dict(base.FIXTURE)
MO.update({"generated": "2026-11-11T16:00:00+00:00", "config": dict(FX["bills_meta"]["config"], preview=False, key_bills=[]),
           "stage_labels": FX["bills_meta"]["stage_labels"], "bills": [dict(b, key=False) for b in FX["bills"]]})
FILE = "mo-bill-tracker-key-bills.json"

KS_OUT = tempfile.mkdtemp()
r = subprocess.run([sys.executable, str(ROOT / "tests" / "test_kansas.py")], env=dict(os.environ, KS_KEEP_OUT=KS_OUT), capture_output=True, text=True)
assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]
KS = json.load(open(os.path.join(KS_OUT, "bills.json")))
KY = str(KS["config"]["session_year"])

MS_SITE = None
if (MS_REPO / "site" / "template.html").exists():     # read-only: copy the original tracker and build it in a temp folder
    tmp = Path(tempfile.mkdtemp()) / "ms"
    shutil.copytree(MS_REPO, tmp, ignore=shutil.ignore_patterns(".git", "screenshots*", "history", "node_modules"))
    subprocess.run([sys.executable, "build_page.py"], cwd=tmp, capture_output=True)
    MS_SITE = tmp / "site"
subprocess.run([sys.executable, "build_page.py"], cwd=ROOT, capture_output=True)


class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
    def send_json(self, body):
        b = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        p = self.path.split("?")[0]
        for pre, site in (("/aligned", ROOT / "site"), ("/ms", MS_SITE)):
            if p == pre or p.startswith(pre + "/"):
                rest = p[len(pre):] or "/"
                if rest.startswith("/data/ks/"):
                    fp = Path(KS_OUT) / rest[len("/data/ks/"):]
                    if fp.exists(): return self.send_json(json.load(open(fp)))
                    self.send_error(404); return
                if rest.startswith("/data/predictions.json"): return self.send_json({"session_year": MO["config"]["session_year"], "bills": {}, "members": []})
                if rest.startswith("/data/bills.json"): return self.send_json(MO)
                if rest.startswith("/data/votes.json"): return self.send_json(FX["votes"])
                if rest.startswith("/data/"): self.send_error(404); return
                fp = Path(site) / (rest.lstrip("/") or "index.html")
                if fp.is_dir(): fp = fp / "index.html"
                if not fp.exists(): self.send_error(404); return
                b = fp.read_bytes(); self.send_response(200)
                self.send_header("Content-Type", "text/html" if fp.suffix == ".html" else "application/javascript" if fp.suffix == ".js" else "application/octet-stream")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        self.send_error(404)


fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1


def gist_sessions():
    return json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"] if base.GISTS else {}


def main():
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), H); srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    O = f"http://127.0.0.1:{srv.server_address[1]}"
    base.GISTS.clear()
    kb = KS["bills"]
    exp = {"filed": len(kb), "committee": sum(1 for b in kb if b.get("in_committee") and b["stage"] < 7), "passed": sum(1 for b in kb if b["stage"] >= 4),
           "agreed": sum(1 for b in kb if b["stage"] >= 7), "signed": sum(1 for b in kb if re.match(r"signed", b["status"], re.I))}
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        def open_page(ctx, path, wait=600):
            pg = ctx.new_page(); errs = []
            pg.on("pageerror", lambda e: errs.append(str(e)))
            pg.route("https://api.github.com/**", base.mock_gist_api)
            pg.goto(O + path, wait_until="networkidle"); pg.wait_for_timeout(wait); return pg, errs
        on = lambda pg, bid, a="k": "on" in (pg.get_attribute(f'button[data-{a}="{bid}"]', "class") or "").split()
        ls = lambda pg: pg.evaluate("() => { var o={}; for (var i=0;i<localStorage.length;i++){var k=localStorage.key(i); o[k]=localStorage.getItem(k)} return o }")

        ctx = br.new_context(viewport={"width": 1440, "height": 1000})
        # ---- Missouri stays the default
        mo, e1 = open_page(ctx, "/aligned/?tab=house")
        check(mo.evaluate("STATE") == "mo" and mo.get_attribute('#statetabs a[data-state="mo"]', "aria-current") == "page", "no ?state -> Missouri tab selected")
        check("Missouri" in mo.inner_text("#title") and mo.locator("#grid .bill").count() > 0, "Missouri bills load as before")
        check(mo.get_attribute('#statetabs a[data-state="ks"]', "href") == "./?state=ks" and mo.get_attribute('#statetabs a[data-state="mo"]', "href") == "./", "state tab links: Missouri -> ./, Kansas -> ./?state=ks")
        mo2, _ = open_page(ctx, "/aligned/?stat=passed"); check(mo2.evaluate("STATE") == "mo" and mo2.evaluate("STAT") == "passed", "old ?stat= link opens on Missouri"); mo2.close()
        mo.click('button[data-k="HB2872"]'); mo.wait_for_timeout(100)
        # ---- Kansas
        ks, e2 = open_page(ctx, "/aligned/?state=ks")
        check(ks.evaluate("STATE") == "ks" and ks.get_attribute('#statetabs a[data-state="ks"]', "aria-current") == "page", "?state=ks -> Kansas tab selected")
        check("Kansas" in ks.inner_text("#title") and "Kansas" in ks.title(), "Kansas title")
        check("PREVIEW" in ks.inner_text("body") and "2027" in ks.inner_text("body"), "preview banner explains the 2027-2028 switch")
        boxes = ks.eval_on_selector_all("#tallies [data-stat]", "els=>els.map(e=>[e.dataset.stat,e.tagName,parseInt(e.querySelector('b').textContent.replace(/,/g,''))])")
        got = {b[0]: b[2] for b in boxes}
        check(len(boxes) == 6 and all(b[1] == "BUTTON" for b in boxes), "six clickable stat boxes")
        check(all(got[k] == v for k, v in exp.items()), f"Kansas stat counts {got} match the data {exp}")
        check("Passed both chambers" in ks.inner_text("#tallies"), "Kansas wording: Passed both chambers")
        ks.click('#tallies [data-stat="signed"]'); ks.wait_for_timeout(300)
        n = int(re.match(r"([\d,]+)", ks.inner_text("#count")).group(1))
        check(n == exp["signed"] and "state=ks" in ks.url and "stat=signed" in ks.url, f"Signed box lists {n} bills and the link keeps state=ks ({ks.url})")
        ks.click('#tallies [data-stat="signed"]'); ks.wait_for_timeout(200)
        ks.click('button[data-tab="jr"]'); ks.wait_for_timeout(200)
        ids = ks.eval_on_selector_all("#grid .bill button[data-k]", "els=>els.map(e=>e.dataset.k)")
        check(ids and all(re.match(r"^(HCR|SCR)", i) for i in ids) and "Concurrent resolutions" in ks.inner_text("#tabs"), f"Concurrent resolutions tab lists HCR/SCR only ({ids})")
        ks.click('button[data-tab="house"]'); ks.wait_for_timeout(200)
        ks.fill("#q", "HB2010"); ks.wait_for_timeout(400)
        check(ks.locator("#grid .bill").count() == 1, "search works on Kansas")
        ks.fill("#q", ""); ks.wait_for_timeout(300)
        # Key / Watch
        ks.click('button[data-k="HB2007"]'); ks.click('button[data-w="HB2015"]'); ks.wait_for_timeout(150)
        check(on(ks, "HB2007") and on(ks, "HB2015", "w"), "Key and Watch buttons work on Kansas")
        ks.click('button[data-w="HB2007"]'); ks.wait_for_timeout(150)
        check(not (on(ks, "HB2007") and on(ks, "HB2007", "w")), "Key and Watch turn each other off on one bill")
        ks.click('button[data-k="HB2007"]') if not on(ks, "HB2007") else None; ks.wait_for_timeout(150)
        st = ls(ks)
        check(f"ks-leg-keys-{KY}" in st and "HB2007" in st[f"ks-leg-keys-{KY}"] and f"ks-leg-watch-{KY}" in st, "Kansas marks saved under ks-leg-*-<year>")
        check(not any("HB2007" in v for k, v in st.items() if k.startswith("mo-leg-")), "Kansas marks never land in Missouri storage")
        check("HB2872" in st.get(f"mo-leg-keys-{MO['config']['session_year']}", ""), "Missouri star still saved under the Missouri name")
        ks.click('button[data-tab="key"]'); ks.click('button[data-tab="watch"]'); ks.wait_for_timeout(300)
        check(ks.locator(".kwsec").count() == 2 and "key,watch" in ks.url, "combined Key + Watch view works on Kansas")
        ks.goto(O + "/aligned/?state=ks&tab=pred", wait_until="networkidle"); ks.wait_for_timeout(500)
        check("Kansas vote predictions are coming later" in ks.inner_text("#predv"), "Predictions tab: 'Kansas vote predictions are coming later'")
        ks.goto(O + "/aligned/?state=ks&tab=house", wait_until="networkidle"); ks.wait_for_timeout(500)
        check(ks.locator(".pvrow").count() == 0, "no predicted-vote rows on Kansas cards")
        ks.screenshot(path=str(SHOTS / "local-ks-desktop-light.png"))
        ks.goto(O + "/aligned/?state=ks&tab=score", wait_until="networkidle"); ks.wait_for_timeout(500)
        check("Kansas roll-call votes are not loaded yet" in ks.inner_text("#score"), "Scorecard tab explains Kansas votes are coming later")
        ks.goto(O + "/aligned/?state=ks&tab=cal", wait_until="networkidle"); ks.wait_for_timeout(500)
        check("HB 2015" in ks.inner_text("#cal") or "HB2015" in ks.inner_text("#cal"), "hearings calendar shows the upcoming Kansas hearing")
        body = ks.inner_text("body")
        check("kslegislature.gov" in body and "house.mo.gov" not in body and "Missouri House" not in body, "Kansas page names only kslegislature.gov as its source")

        # ---- sync: Kansas section in the same gist
        ks.goto(O + "/aligned/?state=ks", wait_until="networkidle"); ks.wait_for_timeout(400)
        ks.click("#syncbtn"); ks.fill("#sync-token", base.TOKEN); ks.click("#sync-connect"); ks.wait_for_timeout(1200); base.close_dlg(ks)
        g = gist_sessions()
        check(len(base.GISTS) == 1 and FILE in base.GISTS[0]["files"], "Kansas sync uses the same secret gist and file")
        check(f"ks-{KY}" in g and "HB2007" in g[f"ks-{KY}"]["add"] and g[f"ks-{KY}"]["watch"]["add"] == ["HB2015"], f"Kansas marks stored in their own ks-{KY} section")
        check(not any("HB2007" in json.dumps(v) for k, v in g.items() if not k.startswith("ks-")), "no Kansas bill in a Missouri section")
        mo.bring_to_front(); mo.evaluate("() => MOKeySync.pullAndMerge()"); mo.wait_for_timeout(1200)
        g = gist_sessions(); MY = str(MO["config"]["session_year"])
        check(MY in g and "HB2872" in g[MY]["add"] and "HB2007" in g[f"ks-{KY}"]["add"], "Missouri side syncs its own section and keeps the Kansas section")
        check(not any(k.startswith("mo-leg-") and "ks-" in k for k in ls(mo)), "Missouri side writes no Kansas data into browser storage")

        # ---- copy-link backup: only the state on screen
        link = ks.evaluate("() => location.origin+location.pathname+location.search+'#'+MOKeySync.encodeHash(collectKeySessions())")
        dec = ks.evaluate("(h) => MOKeySync.decodeHash(h)", link.split("#", 1)[1])
        check(dec and list(dec.keys()) == [f"ks-{KY}"] and "state=ks" in link, f"Kansas copy-link carries only the Kansas section ({list((dec or {}).keys())})")
        check(not e1 and not e2, f"no page errors {e1 + e2}")
        ctx.close()

        ctx3 = br.new_context(viewport={"width": 1440, "height": 1000})
        imp, e3 = open_page(ctx3, link.replace(O, ""))
        check("1 starred key bill" in imp.inner_text("#importmsg") and "1 watched bill" in imp.inner_text("#importmsg"), f"copy-link import offers the Kansas marks ({imp.inner_text('#importmsg')})")
        imp.click("#import-yes"); imp.wait_for_timeout(300)
        check(on(imp, "HB2007"), "imported Kansas star shows after Add them here")
        check(not e3, f"no page errors {e3}"); ctx3.close()

        # ---- original Missouri tracker on the same origin, read-only copy
        if MS_SITE:
            ctx4 = br.new_context(viewport={"width": 1440, "height": 1000})
            ms, e4 = open_page(ctx4, "/ms/?tab=house")
            ms.click("#syncbtn"); ms.fill("#sync-token", base.TOKEN); ms.click("#sync-connect"); ms.wait_for_timeout(1200); base.close_dlg(ms)
            check(on(ms, "HB2872"), "original Missouri tracker reads the Missouri star from the shared gist")
            before = json.dumps(gist_sessions()[f"ks-{KY}"], sort_keys=True)
            ms.click('button[data-k="HB3080"]'); ms.wait_for_timeout(2000)
            g = gist_sessions()
            check("HB3080" in g[MY]["add"] and "HB2872" in g[MY]["add"], "original Missouri tracker writes Missouri marks as before")
            check(json.dumps(g.get(f"ks-{KY}"), sort_keys=True) == before, "original Missouri tracker leaves the Kansas section exactly as it was")
            check("Kansas" not in ms.inner_text("body") and ms.locator("#statetabs").count() == 0, "original Missouri tracker shows no Kansas anything")
            al, e5 = open_page(ctx4, "/aligned/?state=ks&tab=house", 1500)
            check(on(al, "HB2007") and on(al, "HB2015", "w"), "Kansas marks come back intact after the original Missouri tracker synced")
            al.goto(O + "/aligned/?tab=house", wait_until="networkidle"); al.wait_for_timeout(500)
            check(on(al, "HB3080") and on(al, "HB2872"), "Aligned Missouri tab sees the star made on the original tracker")
            check(not e4 and not e5, f"no page errors {e4 + e5}"); ctx4.close()
        else:
            check(False, "original Missouri tracker not found for the cross-site test (set MS_REPO)")

        # ---- phone + dark
        for theme in ("light", "dark"):
            ctx5 = br.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            ph, e6 = open_page(ctx5, f"/aligned/?state=ks&theme={theme}")
            ow = ph.evaluate("document.documentElement.scrollWidth")
            tabsbox = ph.eval_on_selector_all("#statetabs a", "els=>els.map(e=>{var r=e.getBoundingClientRect();return [r.width,r.height,r.top]})")
            check(ow <= 390 and len(tabsbox) == 2 and all(t[1] >= 40 and t[2] < 5 for t in tabsbox), f"phone {theme}: state tabs large at the very top, no sideways scroll ({ow}px, {tabsbox})")
            check(ph.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark"), f"{theme} mode applies on Kansas")
            ph.screenshot(path=str(SHOTS / f"local-ks-phone-{theme}.png"))
            check(not e6, f"no page errors {e6}"); ctx5.close()
        br.close()
    srv.shutdown()
    print("FAILURES:", fails)
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
