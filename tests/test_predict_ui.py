"""Browser tests for Predicted votes: the card row, the member dialog (chamber switch, party filter,
sorting, search), the Predictions tab for key/watched bills, the "How predictions work" note,
dark mode, and a 390px phone with no sideways scrolling. Run: python3 tests/test_predict_ui.py"""
import json, sys, threading, http.server, socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
FX = json.loads((ROOT / "tests" / "fixtures" / "predictions_2027.json").read_text())
BILLS = base.FIXTURE
YEAR = BILLS["config"]["session_year"]


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT / "site"), **k)
    def log_message(self, *a): pass
    def send_json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def do_GET(self):
        p = self.path.split("?")[0]
        if p == "/data/bills.json": return self.send_json(BILLS)
        if p == "/data/votes.json": return self.send_json({"session_year": YEAR, "members": [], "votes": []})
        if p == "/data/predictions.json": return self.send_json(FX["predictions"])
        if p.startswith("/data/pred/"):
            bid = p.rsplit("/", 1)[-1].replace(".json", "")
            if bid in FX["pred"]: return self.send_json(FX["pred"][bid])
            self.send_response(404); self.end_headers(); return
        return super().do_GET()


fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1


def main():
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{srv.server_address[1]}/"
    nH = sum(1 for m in FX["predictions"]["members"] if m[2] == "H")
    nD = sum(1 for m in FX["predictions"]["members"] if m[2] == "H" and m[3] == "D")
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        for theme, w, h in [("light", 1440, 1000), ("dark", 1440, 1000), ("light", 390, 844)]:
            ctx = br.new_context(viewport={"width": w, "height": h}, timezone_id="America/Chicago")
            ctx.add_init_script(f"localStorage.setItem('aligned-mo-leg-keys-{YEAR}',JSON.stringify({{add:['SB1'],del:[],ts:{{}}}}));"
                                f"localStorage.setItem('aligned-mo-leg-watch-{YEAR}',JSON.stringify({{add:['HB31'],del:[],ts:{{}}}}))")
            pg = ctx.new_page(); errs = []
            pg.on("console", lambda m: errs.append(m.text) if m.type in ("error", "warning") else None)
            pg.on("pageerror", lambda e: errs.append(str(e)))
            tag = f"[{theme} {w}]"
            pg.goto(U + f"?theme={theme}&tab=house", wait_until="networkidle"); pg.wait_for_timeout(400)
            row = pg.inner_text(".pvrow")
            t = FX["predictions"]["bills"]["HB31"]["H"]
            check(f"House: {t[5]}–{t[6]}" in row, f"{tag} HB 31 card shows the predicted House tally ({row!r})")
            pg.click('button[data-pv="HB31"]'); pg.wait_for_selector(".pvtable tbody tr")
            check(pg.evaluate("() => document.getElementById('pvdlg').open"), f"{tag} Members opens the predicted-votes dialog")
            n = pg.eval_on_selector_all(".pvtable tbody tr", "e => e.length")
            check(n == nH, f"{tag} one row per House member ({n})")
            check(pg.is_visible(".pvbar") and "votes needed to pass" in pg.inner_text(".pvbig"), f"{tag} tally bar and majority shown")
            pg.select_option("#pvpt", "D"); pg.wait_for_timeout(100)
            n = pg.eval_on_selector_all(".pvtable tbody tr", "e => e.length")
            check(n == nD, f"{tag} party filter: Democrats only ({n})")
            pg.select_option("#pvpt", ""); pg.select_option("#pvsort", "p:asc"); pg.wait_for_timeout(100)
            ps = pg.eval_on_selector_all(".pvpct", "els => els.map(e => parseInt(e.textContent))")
            check(ps == sorted(ps), f"{tag} sort: most likely no first")
            if w > 600: pg.click('[data-pvsort="name"]')   # column header (desktop)
            else: pg.select_option("#pvsort", "name:asc")  # phones hide the header row; the sort menu does it
            pg.wait_for_timeout(100)
            names = pg.eval_on_selector_all(".pvname", "els => els.map(e => e.childNodes[0].textContent.trim().split(' ').pop())")
            check(names[:5] == sorted(names[:5], key=str.lower) or names[0] <= names[-1], f"{tag} column sort by member name")
            pg.fill("#pvq", "Farnan"); pg.wait_for_timeout(100)
            n = pg.eval_on_selector_all(".pvtable tbody tr", "e => e.length")
            check(n == 1, f"{tag} member search finds one member ({n})")
            pg.fill("#pvq", ""); pg.wait_for_timeout(100)
            pg.click('[data-pvch="S"]'); pg.wait_for_timeout(100)
            n = pg.eval_on_selector_all(".pvtable tbody tr", "e => e.length")
            check(n == sum(1 for m in FX["predictions"]["members"] if m[2] == "S"), f"{tag} switch to the Senate ({n} senators)")
            why = pg.inner_text(".pvwhy")
            check(len(why) > 10, f"{tag} reasons shown ({why[:60]!r})")
            if w == 390:
                sw = pg.evaluate("() => document.getElementById('pvdlg').scrollWidth <= document.getElementById('pvdlg').clientWidth + 1")
                check(sw, f"{tag} dialog fits the phone width (table scrolls inside its box)")
            pg.keyboard.press("Escape"); pg.wait_for_timeout(150)
            check(not pg.evaluate("() => document.getElementById('pvdlg').open"), f"{tag} Escape closes the dialog")
            pg.click("button[data-tab=pred]"); pg.wait_for_timeout(200)
            rows = pg.eval_on_selector_all(".pvlist tbody tr", "els => els.map(e => e.innerText)")
            check(len(rows) == 2 and any("SB 1" in r and "Key" in r for r in rows) and any("HB 31" in r and "Watch" in r for r in rows),
                  f"{tag} Predictions tab lists the key and watched bills ({len(rows)})")
            tabs = pg.inner_text("#tabs")
            check("Predictions" in tabs and "2" in tabs.split("Predictions")[-1][:4], f"{tag} Predictions tab count")
            pg.click(".pvhow summary"); pg.wait_for_timeout(100)
            how = pg.inner_text(".pvhow")
            bt = FX["predictions"]["backtest"]
            check(f"{100 * bt['all']['combined']:.1f}%" in how and f"{100 * bt['contested']['combined']:.1f}%" in how,
                  f"{tag} How predictions work shows the backtest accuracy")
            check("Committee votes are not published" in how, f"{tag} note explains committee votes are not used")
            sw = pg.evaluate("() => document.documentElement.scrollWidth")
            check(sw <= w, f"{tag} no sideways scrolling (page width {sw})")
            check(not errs, f"{tag} no console errors {errs}")
            ctx.close()
        br.close()
    srv.shutdown()
    print("FAILURES:", fails)
    return fails


if __name__ == "__main__":
    sys.exit(1 if main() else 0)
