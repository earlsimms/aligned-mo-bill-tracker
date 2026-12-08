"""New bills tab: official filed-date extraction, first-seen baseline, and browser behavior (local copy of the site)."""
import re
import json, sys, os, threading, http.server, socketserver
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fetcher.fetch import official_filed

fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1

# 1. official filed actions
for acts, want in [
    ([{"date": "2026-12-07", "text": "Prefiled (H)"}], ("2026-12-07", "Prefiled")),
    ([{"date": "2025-12-01", "text": "Prefiled"}, {"date": "2026-01-07", "text": "S First Read"}], ("2025-12-01", "Prefiled")),
    ([{"date": "2026-01-07", "text": "Introduced and Read First Time (H)"}], ("2026-01-07", "Filed")),
    ([{"date": "2026-01-07", "text": "S First Read"}], ("2026-01-07", "Filed")),
    ([{"date": "2026-01-08", "text": "Read Second Time (H)"}], ("", "")),
    ([], ("", "")),
]:
    check(official_filed(acts) == want, f"official_filed {acts} -> {want}")

# 2. first_seen baseline: reproduce the rule in fetch.py
src = (ROOT / "fetcher" / "fetch.py").read_text()
check('elif prev_bills:\n            b["first_seen"] = now.isoformat' in src, "first_seen only for bills new to an existing baseline")

# 3. browser, with fixed data (not the live bills file): 8 House bills prefiled Dec 7 (HB 416-423),
#    18 bills filed Dec 4 (HB 31-40, SB 1-8) and 5 older ones filed Dec 1.
from playwright.sync_api import sync_playwright
import copy
import test_key_sync_ui as base
SITE = ROOT / "site"
FIX = copy.deepcopy(base.FIXTURE)
_tpl = FIX["bills"][0]
def _bill(t, n, day):
    ch = "House" if t.startswith("H") else "Senate"
    return dict(_tpl, id=f"{t}{n}", type=t, number=n, chamber=ch, label=f"{t} {n}", title=f"Test bill {t} {n}",
                short_title=f"Test bill {t} {n}", filed_date=day, filed_kind="Prefiled",
                sponsor=dict(_tpl["sponsor"], chamber=ch))
FIX["bills"] = ([_bill("HB", n, "2026-12-07") for n in range(416, 424)] +
                [_bill("HB", n, "2026-12-04") for n in range(31, 41)] + [_bill("SB", n, "2026-12-04") for n in range(1, 9)] +
                [_bill("HB", n, "2026-12-01") for n in range(1, 6)])
class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(SITE), **k)
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/data/predictions.json"):
            # empty predictions for the fixture session (Predicted votes has its own tests)
            body = json.dumps({"session_year": 2027, "bills": {}, "members": []}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if self.path.startswith("/data/votes.json"):
            body = json.dumps({"session_year": 2027, "members": [], "votes": []}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers(); self.wfile.write(body); return
        return super().do_GET()
srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
U = f"http://127.0.0.1:{srv.server_address[1]}/"

def run(clock_iso, mutate=None, label=""):
    data = copy.deepcopy(FIX)
    if mutate: mutate(data)
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        ctx = br.new_context(viewport={"width": 1440, "height": 1400}, timezone_id="America/Chicago")
        ctx.clock.install(time=clock_iso)
        pg = ctx.new_page()
        errs = []
        pg.on("console", lambda m: errs.append(m.text) if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.route("**/data/bills.json*", lambda r: r.fulfill(status=200, content_type="application/json", body=json.dumps(data)))
        pg.goto(U + "?theme=light&tab=new", wait_until="networkidle"); pg.wait_for_timeout(500)
        tabs = pg.inner_text("#tabs").replace("\n", " ")
        cards = pg.eval_on_selector_all("#grid > .bill", "els=>els.map(e=>e.querySelector('h4 a').innerText+' | '+(e.querySelector('.filed')||{innerText:''}).innerText)")
        grid = pg.inner_text("#grid")
        br.close()
    print(f"[{label}] tabs: {tabs}\n   cards: {cards}\n   errors: {errs or 'none'}")
    return tabs, cards, grid, errs

# Monday Dec 7 2026, 1:50 PM CT
tabs, cards, grid, errs = run("2026-12-07T13:50:00-06:00", label="Dec 7")
check("Newbills8" in re.sub(r"\s+", "", tabs), "Dec 7: 8 new bills (filed Dec 7; none Dec 6)")
check(cards and cards[0].startswith("HB 423"), "newest first (highest number first within the day)")
check(all("Prefiled: December 7, 2026" in c for c in cards), "filed date shown on each card")
check(not errs, "no console errors")

# Wednesday Dec 9: Dec 7 is older than yesterday -> empty
tabs, cards, grid, errs = run("2026-12-09T10:00:00-06:00", label="Dec 9")
check("Newbills0" in re.sub(r"\s+", "", tabs), "Dec 9: 0 new")
check("No new bills in the last 48 hours" in grid, "friendly empty state")

# Saturday Dec 5: filed Dec 4 = yesterday -> 18 bills
tabs, cards, grid, errs = run("2026-12-05T10:00:00-06:00", label="Dec 5")
check("Newbills18" in re.sub(r"\s+", "", tabs), "Dec 5: bills filed Dec 4 (yesterday) count")
# just after midnight CT Dec 8: Dec 7 is yesterday -> 8
tabs, cards, grid, errs = run("2026-12-08T00:30:00-06:00", label="Dec 8 00:30 CT")
check("Newbills8" in re.sub(r"\s+", "", tabs), "Dec 8 00:30 CT: yesterday Dec 7 counts")

# first_seen fallback: strip official dates from 3 bills, give one a recent first_seen, one old, one none
def mut(d):
    for b in d["bills"]:
        if b["id"] in ("HB31", "HB32", "SB1"):
            b.pop("filed_date", None); b.pop("filed_kind", None)
        if b["id"] == "HB31": b["first_seen"] = "2026-12-07T15:00:00+00:00"   # 9 AM CT today
        if b["id"] == "HB32": b["first_seen"] = "2026-12-03T15:00:00+00:00"   # old
tabs, cards, grid, errs = run("2026-12-07T13:50:00-06:00", mutate=mut, label="first_seen fallback")
ids = [c.split(" |")[0] for c in cards]
check("HB 31" in ids and "HB 32" not in ids and "SB 1" not in ids, "first_seen: recent counts, old/none don't")
check(any(c.startswith("HB 31") and "First seen on this site" in c for c in cards), "first-seen label shown")
srv.shutdown()
print("FAILED" if fails else "all tests passed", fails)
sys.exit(1 if fails else 0)
