"""The Aligned tracker and the original Missouri tracker (earlsimms/mo-legislature-2027) share one private sync: the same secret Gist (same description and
file) and the same browser storage keys. Both sites live on one origin (earlsimms.github.io) under different paths, so a
star made on one is visible on the other right away, and the GitHub token only has to be pasted once per browser.
This serves the same page under two paths (/mo/ and /aligned/) to check that, with a mocked GitHub Gist API."""
import json, sys, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
FX = json.loads((ROOT / "tests" / "fixtures" / "scorecard_2026.json").read_text())
BILLS = dict(base.FIXTURE)
BILLS.update({"generated": "2026-11-11T16:00:00+00:00", "config": dict(FX["bills_meta"]["config"], preview=False, key_bills=[]),
              "stage_labels": FX["bills_meta"]["stage_labels"], "bills": [dict(b, key=False) for b in FX["bills"]]})
YEAR = "2026"
DESC = "Missouri General Assembly Bill Tracker — private key bills"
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


def main():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    O = f"http://127.0.0.1:{srv.server_address[1]}"
    base.GISTS.clear()
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        def open_page(ctx, path):
            pg = ctx.new_page(); logs = []
            pg.on("pageerror", lambda e: logs.append(str(e)))
            pg.route("https://api.github.com/**", base.mock_gist_api)
            pg.goto(O + path + "?tab=house", wait_until="networkidle"); pg.wait_for_timeout(500); return pg, logs
        pressed = lambda pg, bid, attr="k": "on" in (pg.get_attribute(f'button[data-{attr}="{bid}"]', "class") or "").split()

        # one browser, both sites (same origin, shared localStorage)
        ctx = br.new_context(viewport={"width": 1440, "height": 1000})
        mo, l1 = open_page(ctx, "/mo/")
        mo.click('button[data-k="HB2872"]'); mo.click('button[data-w="HB1625"]'); mo.wait_for_timeout(100)
        mo.click("#syncbtn"); mo.fill("#sync-token", base.TOKEN); mo.click("#sync-connect"); mo.wait_for_timeout(1000); base.close_dlg(mo)
        check(len(base.GISTS) == 1 and base.GISTS[0]["description"] == DESC and FILE in base.GISTS[0]["files"], "first site created the secret gist with the shared description and file")
        al, l2 = open_page(ctx, "/aligned/")
        check(pressed(al, "HB2872") and pressed(al, "HB1625", "w"), "star and watch made on one site show on the other (shared browser storage)")
        check(al.evaluate("() => !!localStorage.getItem('mo-leg-gist-token')"), "token already there on the second site: no second paste in this browser")
        al.click('button[data-k="HB3080"]'); al.wait_for_timeout(100)
        al.click("#syncbtn"); al.wait_for_timeout(1200); base.close_dlg(al)
        g = json.loads(base.GISTS[0]["files"][FILE]["content"])["sessions"][YEAR]
        check(len(base.GISTS) == 1 and sorted(g["add"]) == ["HB2872", "HB3080"] and g.get("watch", {}).get("add") == ["HB1625"], f"second site wrote to the same gist, nothing lost: {g}")
        mo.bring_to_front(); mo.reload(wait_until="networkidle"); mo.wait_for_timeout(600)
        check(pressed(mo, "HB3080"), "star made on the second site shows on the first")
        check(not l1 and not l2, f"no page errors {l1 + l2}")
        ctx.close()

        # another computer: paste the token once on the Aligned site, everything arrives from the shared gist
        ctx2 = br.new_context(viewport={"width": 390, "height": 844})
        al2, l3 = open_page(ctx2, "/aligned/")
        check(not pressed(al2, "HB2872"), "fresh browser starts empty")
        al2.click("#syncbtn"); al2.fill("#sync-token", base.TOKEN); al2.click("#sync-connect"); al2.wait_for_timeout(1200); base.close_dlg(al2)
        check(len(base.GISTS) == 1, "reused the existing gist, did not create a second one")
        check(pressed(al2, "HB2872") and pressed(al2, "HB3080") and pressed(al2, "HB1625", "w"), "after pasting the token once, stars and watch from the other site appear")
        check(not l3, f"no page errors {l3}")
        ctx2.close(); br.close()
    srv.shutdown()
    print("FAILED" if fails else "all shared-sync tests passed", fails)
    sys.exit(1 if fails else 0)

if __name__ == "__main__":
    main()
