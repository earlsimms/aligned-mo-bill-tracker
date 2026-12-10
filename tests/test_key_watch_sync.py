"""Sync covers Key bills AND watched bills the same way (Earl, Dec 10 2026).
Three separate browser profiles (three "computers") on one origin with two site paths, /mo/ (original tracker) and
/aligned/ (Aligned), and a mocked GitHub Gist API. Checks for watched bills, side by side with Key bills:
upload to sessions.{year}.watch, download on connect, newest-change-wins when one profile was offline,
removals, Key winning when one profile marked Key and the other Watch, the copy-link backup, and the sync wording."""
import base64, json, sys, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
FX = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
BILLS = dict(base.FIXTURE)
BILLS.update({"generated": "2026-11-11T16:00:00+00:00", "config": dict(FX["bills_meta"]["config"], preview=False, key_bills=[]),
              "stage_labels": FX["bills_meta"]["stage_labels"], "bills": [dict(b, key=False) for b in FX["bills"]]})
YEAR = "2026"
FILE = "mo-bill-tracker-key-bills.json"


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT / "site"), **k)
    def log_message(self, *a): pass
    def _strip(self):
        for pre in ("/mo", "/aligned"):
            if self.path == pre: self.path = "/"
            elif self.path.startswith(pre + "/") or self.path.startswith(pre + "?"):
                self.path = self.path[len(pre):] or "/"
                if self.path.startswith("?"): self.path = "/" + self.path
    def do_GET(self):
        self._strip()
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


def gist():
    if not base.GISTS: return {}
    return json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"].get(YEAR, {})


def main():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    O = f"http://127.0.0.1:{srv.server_address[1]}"
    base.GISTS.clear()
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        def profile(path):
            ctx = br.new_context(viewport={"width": 1440, "height": 1000})
            pg = ctx.new_page(); logs = []
            pg.on("pageerror", lambda e: logs.append(str(e)))
            pg.route("https://api.github.com/**", base.mock_gist_api)
            pg.goto(O + path + "?tab=all", wait_until="networkidle"); pg.wait_for_timeout(600)
            return ctx, pg, logs
        def connect(pg):
            pg.click("#syncbtn"); pg.fill("#sync-token", base.TOKEN); pg.click("#sync-connect"); pg.wait_for_timeout(1500); base.close_dlg(pg)
        def focus(pg):
            pg.evaluate("() => window.dispatchEvent(new Event('focus'))"); pg.wait_for_timeout(2200)
        def click(pg, bid, a):
            pg.click(f'button[data-{a}="{bid}"]'); pg.wait_for_timeout(2500)
        def ls(pg, key): return json.loads(pg.evaluate(f"() => localStorage.getItem('{key}')") or "{}")
        watch_on = lambda P, b: b in ls(P[1], f"mo-leg-watch-{YEAR}").get("add", [])
        key_on = lambda P, b: b in ls(P[1], f"mo-leg-keys-{YEAR}").get("add", [])
        def offline(P, yes):
            P[1].unroute("https://api.github.com/**")
            P[1].route("https://api.github.com/**", (lambda r: r.abort()) if yes else base.mock_gist_api)

        A = profile("/mo/")        # computer 1, original tracker site
        B = profile("/aligned/")   # computer 2, Aligned site
        C = profile("/mo/")        # computer 3, original tracker site

        # wording
        check(A[1].inner_text("#syncbtn").strip() == "Sync my Key and watched bills", f"header button names Key and watched bills: {A[1].inner_text('#syncbtn')!r}")
        A[1].click("#syncbtn")
        dlg = A[1].inner_text("#syncdlg")
        check("Sync my Key and watched bills" in dlg and "Copy my Key and watched bills link" in dlg, "dialog title and copy-link button name Key and watched bills")
        check("Sync my key bills" not in dlg and "Copy my key bills link" not in dlg, "no leftover 'key bills only' sync labels in the dialog")
        base.close_dlg(A[1])

        # upload: A keys one bill and watches another, connects
        click(A[1], "HB2872", "k"); click(A[1], "HB1625", "w")
        connect(A[1])
        g = gist()
        check("HB2872" in g.get("add", []) and "HB1625" in g.get("watch", {}).get("add", []), f"upload: gist has Key HB2872 and watch HB1625 under sessions.{YEAR}.watch: {g}")

        # download on connect: B (Aligned) and C
        connect(B[1]); connect(C[1])
        check(key_on(B, "HB2872") and watch_on(B, "HB1625"), "download: Aligned site (B) got Key HB2872 and watch HB1625")
        check(key_on(C, "HB2872") and watch_on(C, "HB1625"), "download: second original-tracker computer (C) got both")
        check(A[1].inner_text("#syncbtn").strip() == "Key and watched bill sync", f"connected button label: {A[1].inner_text('#syncbtn')!r}")

        # B (Aligned) adds a watch and a key
        click(B[1], "HB3080", "w")
        g = gist()
        check("HB3080" in g.get("watch", {}).get("add", []), "Aligned site pushes a new watch to the shared gist")
        focus(A[1]); focus(C[1])
        check(watch_on(A, "HB3080") and watch_on(C, "HB3080"), "watch made on Aligned arrives on both original-tracker computers")

        # removals
        click(B[1], "HB1625", "w")       # un-watch
        click(A[1], "HB2872", "k")       # un-star
        focus(A[1]); focus(B[1]); focus(C[1])
        check(not watch_on(A, "HB1625") and not watch_on(C, "HB1625"), "removal: B's un-watch syncs to A and C")
        check(not key_on(B, "HB2872") and not key_on(C, "HB2872"), "removal: A's un-star syncs to B and C")

        # newest change wins for watch: B offline un-watches HB3080 (older), A re-watches? Use: B offline watches HB2007 is add.
        # Case 1: all have HB3080 watched. B offline un-watches it; then A ... A does nothing to it. B reconnects -> removal wins.
        # First make sure HB3080 is watched everywhere
        check(all(watch_on(P, "HB3080") for P in (A, B, C)), "HB3080 watched on all three before conflict")
        offline(B, True)
        click(B[1], "HB3080", "w")       # B un-watches offline
        check(not watch_on(B, "HB3080"), "B un-watched HB3080 while offline")
        focus(A[1]); focus(C[1])
        check(watch_on(A, "HB3080") and watch_on(C, "HB3080"), "A and C still show HB3080 watched (B's change not uploaded yet)")
        offline(B, False)
        focus(B[1]); B[1].wait_for_timeout(2000); focus(A[1]); focus(C[1])
        check(not any(watch_on(P, "HB3080") for P in (A, B, C)), "newest wins: B's later un-watch of HB3080 wins on A, B and C")

        # Case 2: older removal must not beat a newer add. A watches HB2007, then B offline... do: B offline watches HB2007, A later un-watches? 
        # Simpler: B offline un-watches HB2007? First get HB2007 watched.
        click(A[1], "HB2007", "w"); focus(B[1]); focus(C[1])
        check(all(watch_on(P, "HB2007") for P in (A, B, C)), "HB2007 watched on all three")
        offline(B, True)
        click(B[1], "HB2007", "w")       # B un-watches offline (older change)
        B[1].wait_for_timeout(1500)
        click(A[1], "HB2007", "w"); click(A[1], "HB2007", "w")   # A: un-watch then watch again, newest = watch
        check(watch_on(A, "HB2007"), "A ends with HB2007 watched (newest change)")
        offline(B, False)
        focus(B[1]); B[1].wait_for_timeout(2000); focus(A[1]); focus(C[1])
        check(all(watch_on(P, "HB2007") for P in (A, B, C)), f"newest wins: A's later re-watch of HB2007 beats B's older offline un-watch: {[watch_on(P,'HB2007') for P in (A,B,C)]}")

        # Key vs Watch across profiles: B offline watches HB3080; A later keys HB3080 -> Key wins everywhere
        offline(B, True)
        click(B[1], "HB3080", "w")
        click(A[1], "HB3080", "k")
        offline(B, False)
        focus(B[1]); B[1].wait_for_timeout(2000); focus(A[1]); focus(C[1])
        check(all(key_on(P, "HB3080") and not watch_on(P, "HB3080") for P in (A, B, C)), "Key wins: B watched HB3080 offline, A keyed it; all show Key only")

        # copy-link backup carries watch
        A[1].click("#syncbtn")
        link = A[1].evaluate("() => location.origin + location.pathname + location.search + '#' + MOKeySync.encodeHash(collectKeySessions())")
        base.close_dlg(A[1])
        payload = link.split("keys=v1.")[1]
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        check("watch" in data["sessions"].get(YEAR, {}), "copy-link backup includes watched bills")
        D = br.new_context(viewport={"width": 1440, "height": 1000}); dp = D.new_page()
        dp.route("https://api.github.com/**", base.mock_gist_api)
        dp.goto(link.replace("/mo/", "/aligned/"), wait_until="networkidle"); dp.wait_for_timeout(800)
        msg = dp.inner_text("#importmsg") if dp.locator("#importbar").is_visible() else ""
        check("watched bill" in msg, f"import bar on the Aligned site mentions watched bills: {msg!r}")
        if dp.locator("#import-yes").is_visible(): dp.click("#import-yes"); dp.wait_for_timeout(500)
        dw = json.loads(dp.evaluate(f"() => localStorage.getItem('mo-leg-watch-{YEAR}')") or "{}")
        check(watch_on(A, "HB2007") and "HB2007" in dw.get("add", []), "copy-link backup: watched bill imported on the other site")
        D.close()

        errs = A[2] + B[2] + C[2]
        check(not errs, f"no page errors {errs}")
        br.close()
    srv.shutdown()
    print("FAILED" if fails else "all key+watch sync tests passed", fails)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
