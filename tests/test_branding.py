"""Aligned branding checks: no leftover Missouri Strategies branding (Kansas is allowed: the Aligned site has a Kansas tab since Dec 10 2026), brand colors/fonts present, logo files valid and
undistorted, favicon set, the same private-sync identity as the Missouri Strategies tracker, and readable
text contrast (WCAG AA) for the main controls in light and dark mode."""
import base64, io, json, re, struct, sys, threading, http.server, socketserver, subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright
import test_key_sync_ui as base

ROOT = Path(__file__).resolve().parents[1]
fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1

def png_info(b64):
    raw = base64.b64decode(b64); assert raw[:8] == b"\x89PNG\r\n\x1a\n"
    w, h, depth, ctype = struct.unpack(">IIBB", raw[16:26]); return w, h, ctype

# --- source scan -----------------------------------------------------------------------------------
text_files = [p for p in ROOT.rglob("*") if p.is_file() and p.suffix in {".py", ".js", ".html", ".md", ".yml", ".json", ".b64"} and
              not any(x in p.parts for x in ("history", "screenshots-live", "screenshots-local", "notes", "__pycache__", "data", ".git")) and p.name != "index.html" and "fixtures" not in p.parts
              and p.name != Path(__file__).name]
bad = re.compile(r"missouri strategies|missouri-strategies|missouristrategies|#0b3d6b|#a51c36", re.I)
hits = [str(p.relative_to(ROOT)) for p in text_files if p.suffix != ".b64" and bad.search(p.read_text(errors="ignore"))]
check(not hits, f"no Missouri Strategies branding or old brand colors left in source ({hits})")
tpl = (ROOT / "site" / "template.html").read_text()
for c in ("#F7AA00", "#545960", "#A8AAAF", "#A8D1BF", "#F44702"):
    check(c.lower() in tpl.lower(), f"brand color {c} defined")
check("family=Bitter" in tpl and "family=Montserrat" in tpl and "family=Raleway" in tpl, "Bitter, Montserrat and Raleway from Google Fonts")
check("<title>Missouri General Assembly Bill Tracker | Aligned</title>" in tpl, "page title")
check('rel="icon" type="image/png"' in tpl and "__FAVICON__" in tpl, "favicon is the Aligned logomark")
check("wearealigned.org" in tpl, "footer links to wearealigned.org")

# --- logo assets ------------------------------------------------------------------------------------
dims = {}
for n in ("aligned-logo-dark", "aligned-logo-light", "aligned-mark-128"):
    w, h, ctype = png_info((ROOT / "branding" / f"{n}.png.b64").read_text().strip()); dims[n] = (w, h)
    check(ctype == 6, f"{n}.png is RGBA (transparent background) {w}x{h}")
r = dims["aligned-logo-dark"][0] / dims["aligned-logo-dark"][1]
check(abs(r - dims["aligned-logo-light"][0] / dims["aligned-logo-light"][1]) < 0.01, "light and dark logos share one aspect ratio")
check(abs(r - 1998 / 359) < 0.05, f"logo aspect ratio is the original's (not distorted): {r:.2f}")
check(dims["aligned-mark-128"][0] == dims["aligned-mark-128"][1], "favicon is square")

# --- private sync is shared with the Missouri Strategies tracker (same gist, same file, same browser storage keys) ---
ks = (ROOT / "site" / "key-sync.js").read_text()
check('"Missouri General Assembly Bill Tracker — private key bills"' in ks and '"mo-bill-tracker-key-bills.json"' in ks, "same gist description and filename as the Missouri Strategies tracker")
check('"mo-leg-gist-token"' in ks and '"mo-leg-gist-id"' in ks, "same browser storage keys (same github.io origin, so the token and stars are shared)")
# Missouri keeps the shared names mo-leg-keys-/watch-/pos-/wt-<year>; Kansas uses its own ks-leg-... names
check('mo:{id:"mo",name:"Missouri",data:"data/",store:"mo-leg-",sess:""' in tpl, "Missouri storage prefix mo-leg- and plain-year gist sessions")
check('store:"ks-leg-",sess:"ks-"' in tpl, "Kansas has its own storage prefix ks-leg- and ks-<year> gist sessions")
for kind in ("keys", "watch", "pos", "wt"):
    check(f'return ST.store+"{kind}-"+CFG.session_year' in tpl, f"storage key <state>-leg-{kind}-<year> used")
check("aligned-mo-leg" not in tpl + ks, "no separate Aligned storage keys")

# --- rendered checks --------------------------------------------------------------------------------
def lum(rgb):
    c = []
    for v in rgb[:3]:
        v /= 255; c.append(v / 12.92 if v <= .03928 else ((v + .055) / 1.055) ** 2.4)
    return .2126 * c[0] + .7152 * c[1] + .0722 * c[2]
def ratio(a, b):
    la, lb = lum(a), lum(b); hi, lo = max(la, lb), min(la, lb); return (hi + .05) / (lo + .05)

JS = """(sel) => { const el = document.querySelector(sel); if (!el) return null;
  const parse = s => { const m = s.match(/rgba?\\(([^)]+)\\)/); if(!m) return null; const p = m[1].split(',').map(x=>parseFloat(x)); return {r:p[0],g:p[1],b:p[2],a:p.length>3?p[3]:1}; };
  let fg = parse(getComputedStyle(el).color); let n = el, bg = null; const layers = [];
  while (n) { const c = parse(getComputedStyle(n).backgroundColor); if (c && c.a > 0) { layers.push(c); if (c.a >= 1) break; } n = n.parentElement; }
  let base = {r:255,g:255,b:255}; if (!layers.length) base = parse(getComputedStyle(document.body).backgroundColor) || base;
  let out = layers.length && layers[layers.length-1].a >= 1 ? layers.pop() : base;
  while (layers.length) { const l = layers.pop(); out = {r: l.r*l.a+out.r*(1-l.a), g: l.g*l.a+out.g*(1-l.a), b: l.b*l.a+out.b*(1-l.a)}; }
  return {fg: [fg.r,fg.g,fg.b], bg: [out.r,out.g,out.b]}; }"""

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(ROOT / "site"), **k)
    def log_message(self, *a): pass
    def do_GET(self):
        for name, body in (("bills", base.FIXTURE), ("predictions", {"session_year": base.FIXTURE["config"]["session_year"], "bills": {}, "members": []})):
            if self.path.startswith(f"/data/{name}.json"):
                b = json.dumps(body).encode(); self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b); return
        return super().do_GET()

def main():
    subprocess.run([sys.executable, str(ROOT / "build_page.py")], check=True, capture_output=True)
    srv = socketserver.TCPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
    U = f"http://127.0.0.1:{srv.server_address[1]}/"
    with sync_playwright() as p:
        br = p.chromium.launch(executable_path=base.CHROME, args=["--no-sandbox"])
        for theme in ("light", "dark"):
            ctx = br.new_context(viewport={"width": 1440, "height": 1000}); pg = ctx.new_page(); logs = []
            pg.on("pageerror", lambda e: logs.append(str(e)))
            pg.goto(U + f"?theme={theme}", wait_until="networkidle"); pg.wait_for_timeout(500)
            pg.evaluate("() => { const b = document.querySelector('.kt'); if (b) b.classList.add('on'); const w = document.querySelector('.wtch'); if (w) w.classList.add('on'); }")
            logo = pg.evaluate("() => { const i = document.querySelector('header .logo'); return [i.naturalWidth, i.naturalHeight, i.getBoundingClientRect().width, i.getBoundingClientRect().height]; }")
            check(logo[0] > 0 and abs(logo[0] / logo[1] - logo[2] / logo[3]) < 0.02, f"[{theme}] header logo loads and is shown at its own proportions {logo}")
            check(pg.evaluate("() => getComputedStyle(document.querySelector('header')).backgroundColor") == "rgb(84, 89, 96)", f"[{theme}] header is brand Dark Gray")
            check(pg.evaluate("() => getComputedStyle(document.body).fontFamily").startswith("Raleway"), f"[{theme}] body font is Raleway")
            check("Bitter" in pg.evaluate("() => getComputedStyle(document.querySelector('header h1')).fontFamily"), f"[{theme}] headline font is Bitter")
            check(pg.evaluate("() => document.fonts.check('700 14px Montserrat') && document.fonts.check('400 14px Raleway')"), f"[{theme}] brand fonts loaded")
            pairs = {"body text": "body", "header title": "header h1", "header button": "#darkbtn", "active tab": "nav button.on", "tab": "nav button:not(.on)",
                     "card title": ".bill h4", "card meta": ".ttl", "key star on": ".kt.on", "watch on": ".wtch.on", "tally number": ".tally b", "tally label": ".tally span",
                     "chip": ".chip", "link": ".links a", "footer": ".afoot", "footer link": ".afoot a", "note": "#count"}
            for label, sel in pairs.items():
                r = pg.evaluate(JS, sel)
                if r is None: continue
                cr = ratio(r["fg"], r["bg"]); check(cr >= 4.5, f"[{theme}] {label} contrast {cr:.1f}:1 (>= 4.5)")
            check(not logs, f"[{theme}] no page errors {logs}")
            ctx.close()
        # white on yellow must never be used
        check(not re.search(r"background:\s*(var\(--y\)|#F7AA00)[^;}]*;[^}]*color:\s*#fff", tpl, re.I), "no white text on brand yellow")
        br.close()
    print("FAILURES:", fails)
    sys.exit(1 if fails else 0)
main()
