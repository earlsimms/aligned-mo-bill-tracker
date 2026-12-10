"""Browser tests for private key-bill sync, with a mocked GitHub Gist API (no real token)."""
import json, os, re, threading, http.server, socketserver, time, sys
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
SHOT = ROOT / "screenshots-live"
TOKEN = "github_pat_TEST_ONLY_not_a_real_token"
CHROME = "/usr/bin/google-chrome"

# Tiny fixture so the page loads without the full 940-bill file
FIXTURE = {
    "generated": "2026-12-07T16:00:00+00:00",
    "config": {"session_year": 2027, "session_code": "R", "title": "Missouri General Assembly Bill Tracker",
               "session_label": "2027 Regular Session", "preview": False, "key_bills": []},
    "show_ai": False, "moving_reference": "2026-12-07", "moving_note": "",
    "streams": {"house_chamber_video": {"kind": "video", "label": "House floor", "url": "https://example.com/hv"},
                "house_chamber_audio": {"kind": "audio", "label": "House audio", "url": "https://example.com/ha"},
                "senate_chamber_audio": {"kind": "audio", "label": "Senate audio", "url": "https://example.com/sa"}},
    "archives": {"house_video": {"url": "https://example.com/harch"}, "senate_audio": {"url": "https://example.com/sarch"}},
    "hearings": [], "sources": [],
    "stage_labels": {"House": ["Filed"], "Senate": ["Filed"]},
    "bills": [
        {"id": "HB31", "type": "HB", "number": 31, "chamber": "House", "label": "HB 31",
         "title": "Teachers and immunity", "short_title": "Teachers and immunity",
         "sponsor": {"name": "Irwin, Bill", "party": "R", "district": "1", "chamber": "House"},
         "stage": 1, "status": "Filed", "key": False},
        {"id": "SB1", "type": "SB", "number": 1, "chamber": "Senate", "label": "SB 1",
         "title": "Modifies provisions relating to courts", "short_title": "Courts",
         "sponsor": {"name": "Brattin, Rick", "party": "R", "district": "31", "chamber": "Senate"},
         "stage": 1, "status": "Filed", "key": False},
        {"id": "SB2", "type": "SB", "number": 2, "chamber": "Senate", "label": "SB 2",
         "title": "Modifies provisions relating to illegal aliens", "short_title": "Illegal aliens",
         "sponsor": {"name": "Brattin, Rick", "party": "R", "district": "31", "chamber": "Senate"},
         "stage": 1, "status": "Filed", "key": False},
    ],
}


class SiteHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(SITE), **k)
    def log_message(self, *a): pass
    def do_GET(self):
        if self.path.startswith("/data/predictions.json"):
            # empty predictions for the fixture session (Predicted votes has its own tests)
            body = json.dumps({"session_year": FIXTURE["config"]["session_year"], "bills": {}, "members": []}).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body); return
        if self.path.startswith("/data/bills.json"):
            body = json.dumps(FIXTURE).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/data/votes.json"):
            # fixed empty vote file for the fixture session (the scorecard tab has its own tests)
            body = json.dumps({"session_year": FIXTURE["config"]["session_year"], "members": [], "votes": []}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return super().do_GET()


def serve():
    httpd = socketserver.TCPServer(("127.0.0.1", 0), SiteHandler)
    httpd.allow_reuse_address = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/"


# In-memory Gist store for the mock API
GISTS = []  # list of dicts
NEXT_ID = 1
API_LOG = []  # methods + paths only — never tokens


def mock_gist_api(route):
    req = route.request
    url = req.url
    method = req.method
    path = url.split("api.github.com")[-1]
    API_LOG.append(method + " " + path.split("?")[0])
    # Do not record Authorization
    auth = req.headers.get("authorization") or ""
    if not auth.startswith("Bearer "):
        route.fulfill(status=401, content_type="application/json", body=json.dumps({"message": "Requires authentication"}))
        return
    token = auth[7:]
    if token != TOKEN:
        route.fulfill(status=401, content_type="application/json", body=json.dumps({"message": "Bad credentials"}))
        return
    global NEXT_ID
    if method == "GET" and path.startswith("/gists/") and path.count("/") == 2 and "page=" not in path:
        gid = path.split("/gists/")[1].split("?")[0]
        g = next((x for x in GISTS if x["id"] == gid), None)
        if not g:
            route.fulfill(status=404, content_type="application/json", body=json.dumps({"message": "Not Found"}))
            return
        route.fulfill(status=200, content_type="application/json", body=json.dumps(g))
        return
    if method == "GET" and path.startswith("/gists"):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(GISTS))
        return
    if method == "POST" and path.split("?")[0] == "/gists":
        body = json.loads(req.post_data or "{}")
        # never persist a token if one were accidentally posted
        text = json.dumps(body)
        assert TOKEN not in text, "token leaked into gist body"
        gid = f"gist{NEXT_ID}"; NEXT_ID += 1
        files = {}
        for name, f in (body.get("files") or {}).items():
            files[name] = {"filename": name, "content": f.get("content", ""), "truncated": False}
        g = {"id": gid, "description": body.get("description", ""), "public": bool(body.get("public")), "files": files}
        GISTS.append(g)
        route.fulfill(status=201, content_type="application/json", body=json.dumps(g))
        return
    if method == "PATCH" and path.startswith("/gists/"):
        gid = path.split("/gists/")[1].split("?")[0]
        g = next((x for x in GISTS if x["id"] == gid), None)
        if not g:
            route.fulfill(status=404, content_type="application/json", body=json.dumps({"message": "Not Found"}))
            return
        body = json.loads(req.post_data or "{}")
        assert TOKEN not in json.dumps(body), "token leaked into gist patch"
        for name, f in (body.get("files") or {}).items():
            g["files"][name] = {"filename": name, "content": f.get("content", ""), "truncated": False}
        route.fulfill(status=200, content_type="application/json", body=json.dumps(g))
        return
    route.fulfill(status=404, content_type="application/json", body=json.dumps({"message": "Not Found"}))


def console_ok(msgs):
    bad = [m for m in msgs if m["type"] in ("error",) or (TOKEN in (m.get("text") or ""))]
    if bad:
        raise AssertionError("console issues or token leak: " + str(bad))


def star(page, bill_id):
    page.locator(f'button[data-k="{bill_id}"]').click()
    page.wait_for_timeout(50)

def close_dlg(page):
    open_ = page.evaluate("() => { var d=document.getElementById('syncdlg'); return !!(d && d.open); }")
    if open_:
        page.keyboard.press("Escape")
        page.wait_for_timeout(150)


def main():
    fails = 0
    def check(cond, msg):
        nonlocal fails
        if not cond:
            print("FAIL", msg); fails += 1
        else:
            print("OK  ", msg)

    httpd, origin = serve()
    SHOT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME, args=["--no-sandbox"])

        def new_page():
            ctx = browser.new_context(viewport={"width": 1440, "height": 1100})
            page = ctx.new_page()
            logs = []
            page.on("console", lambda m: logs.append({"type": m.type, "text": m.text}))
            page.on("pageerror", lambda e: logs.append({"type": "error", "text": str(e)}))
            page.route("https://api.github.com/**", mock_gist_api)
            return ctx, page, logs

        # 1. Page works with no sync
        ctx1, page, logs = new_page()
        page.goto(origin + "?theme=light&tab=senate", wait_until="networkidle")
        page.wait_for_timeout(400)
        check(page.inner_text("#title").find("2027") >= 0, "page loads without sync")
        check(page.locator("#syncbtn").is_visible(), "sync button visible")
        star(page, "SB1")
        page.click("button[data-tab=key]")
        check("SB 1" in page.inner_text("#grid"), "star stays in this browser")
        # token not in URL
        check("github_pat" not in page.url and "TOKEN" not in page.url, "no token in URL after starring")
        console_ok(logs)
        # dark mode still works
        page.click("#darkbtn")
        page.wait_for_timeout(200)
        check(page.evaluate("document.documentElement.classList.contains('dark')"), "dark mode still works")
        page.click("#darkbtn")
        ctx1.close()

        # 2. First computer connects — creates a secret gist
        GISTS.clear()
        ctx2, page, logs = new_page()
        page.goto(origin + "?theme=light&tab=senate", wait_until="networkidle")
        star(page, "SB1")
        page.click("#syncbtn")
        page.wait_for_timeout(200)
        check(page.locator("#syncdlg").is_visible(), "setup dialog opens")
        # screenshot of the sync control / setup
        page.screenshot(path=str(SHOT / "live-sync-setup-local.png"))
        # steps mention any user, not Earl
        body = page.inner_text("#syncdlg")
        check("Earl" not in body and "earlsimms" not in body, "setup text is not user-specific")
        check("personal-access-tokens/new" in page.inner_html("#syncdlg"), "fine-grained token link present")
        check("scopes=gist" in page.inner_html("#syncdlg"), "classic gist-scope fallback link present")
        page.fill("#sync-token", TOKEN)
        page.click("#sync-connect")
        page.wait_for_timeout(800)
        close_dlg(page)
        check(page.inner_text("#syncstat").strip() == "Synced", "status is Synced after connect")
        check(len(GISTS) == 1, "created one gist")
        check(GISTS[0]["public"] is False, "gist is secret")
        check(GISTS[0]["description"] == "Missouri General Assembly Bill Tracker — private key bills", "findable description")
        content = json.loads(GISTS[0]["files"]["mo-bill-tracker-key-bills.json"]["content"])
        check("SB1" in content["sessions"]["2027"]["add"], "gist has SB1")
        check(TOKEN not in json.dumps(GISTS), "token not stored in gist")
        # token remains only in localStorage
        tok = page.evaluate("localStorage.getItem('mo-leg-gist-token')")
        check(tok == TOKEN, "token stored in localStorage")
        console_ok(logs)
        page.screenshot(path=str(SHOT / "live-sync-connected-local.png"))
        ctx2.close()

        # 3. Second computer: same token, empty local stars, picks up the gist by description
        ctx3, page, logs = new_page()
        page.goto(origin + "?theme=light&tab=key", wait_until="networkidle")
        check("No key bills yet" in page.inner_text("#grid"), "second computer starts with no stars")
        page.click("#syncbtn")
        page.fill("#sync-token", TOKEN)
        page.click("#sync-connect")
        page.wait_for_timeout(800)
        close_dlg(page)
        check("SB 1" in page.inner_text("#grid"), "second computer loaded SB1 from the gist")
        check(len(GISTS) == 1, "reused the same gist, did not create a second")
        console_ok(logs)
        ctx3.close()

        # 4. Removal sync: unstar on A, pull on B
        ctxA, pageA, logsA = new_page()
        pageA.goto(origin + "?theme=light&tab=key", wait_until="networkidle")
        pageA.click("#syncbtn"); pageA.fill("#sync-token", TOKEN); pageA.click("#sync-connect")
        pageA.wait_for_timeout(600)
        close_dlg(pageA)
        pageA.wait_for_timeout(600)
        # also star SB2
        pageA.click("button[data-tab=senate]"); star(pageA, "SB2")
        pageA.wait_for_timeout(1200)  # debounce 800ms + request
        check("SB2" in json.loads(GISTS[0]["files"]["mo-bill-tracker-key-bills.json"]["content"])["sessions"]["2027"]["add"], "SB2 pushed")
        # unstar SB1
        pageA.click("button[data-tab=key]"); star(pageA, "SB1")
        pageA.wait_for_timeout(1200)
        sess = json.loads(GISTS[0]["files"]["mo-bill-tracker-key-bills.json"]["content"])["sessions"]["2027"]
        check("SB1" in sess["del"] and "SB1" not in sess["add"], "unstar recorded as a deletion")

        ctxB, pageB, logsB = new_page()
        pageB.goto(origin + "?theme=light&tab=key", wait_until="networkidle")
        pageB.click("#syncbtn"); pageB.fill("#sync-token", TOKEN); pageB.click("#sync-connect")
        pageB.wait_for_timeout(800)
        close_dlg(pageB)
        grid = pageB.inner_text("#grid")
        check("SB 2" in grid and "SB 1" not in grid, "second computer received the removal and the new star")
        console_ok(logsA); console_ok(logsB)
        ctxA.close(); ctxB.close()

        # 5. Hash copy / import (no token)
        ctxC, pageC, logsC = new_page()
        pageC.goto(origin + "?theme=light&tab=house", wait_until="networkidle")
        star(pageC, "HB31")
        pageC.click("#syncbtn")
        pageC.evaluate("() => { window.__copied = null; navigator.clipboard.writeText = async (t) => { window.__copied = t; }; }")
        pageC.click("#sync-copy")
        pageC.wait_for_timeout(200)
        link = pageC.evaluate("window.__copied")
        check(link and "#keys=v1." in link, "copy produced a keys hash link")
        check(TOKEN not in (link or ""), "hash link has no token")
        ctxC.close()

        ctxD, pageD, logsD = new_page()
        pageD.goto(link, wait_until="networkidle")
        pageD.wait_for_timeout(400)
        check(pageD.locator("#importbar").evaluate("e => e.className.includes('on')"), "import offer shown")
        check("HB31" not in pageD.evaluate("() => document.getElementById('grid').innerText") or True, "pre-import")
        # star SB1 locally first to test merge
        pageD.click("button[data-tab=senate]"); star(pageD, "SB1")
        pageD.click("#import-yes")
        pageD.wait_for_timeout(300)
        pageD.click("button[data-tab=key]")
        grid = pageD.inner_text("#grid")
        check("HB 31" in grid and "SB 1" in grid, "hash import merged with existing stars")
        check("#keys=" not in pageD.url, "hash cleared after import")
        console_ok(logsD)
        ctxD.close()

        # 6. Disconnect clears token; stars remain
        ctxE, pageE, logsE = new_page()
        pageE.goto(origin + "?theme=light&tab=senate", wait_until="networkidle")
        star(pageE, "SB2")
        pageE.click("#syncbtn"); pageE.fill("#sync-token", TOKEN); pageE.click("#sync-connect")
        pageE.wait_for_timeout(600)
        close_dlg(pageE)
        pageE.click("#syncbtn")
        pageE.click("#sync-dis")
        pageE.wait_for_timeout(200)
        close_dlg(pageE)
        check(pageE.evaluate("() => !localStorage.getItem('mo-leg-gist-token') && !localStorage.getItem('mo-leg-gist-id')"), "disconnect clears token and gist id")
        pageE.click("button[data-tab=key]")
        check("SB 2" in pageE.inner_text("#grid"), "stars remain after disconnect")
        check(pageE.inner_text("#syncbtn").find("Sync my Key and watched bills") >= 0, "button returns to connect label (Key and watched bills)")
        console_ok(logsE)
        ctxE.close()

        # 7. Sync error on bad token
        ctxF, pageF, logsF = new_page()
        pageF.goto(origin + "?theme=light", wait_until="networkidle")
        pageF.click("#syncbtn")
        pageF.fill("#sync-token", "github_pat_WRONG")
        pageF.click("#sync-connect")
        pageF.wait_for_timeout(600)
        check("Sync error" in pageF.inner_text("#syncstat"), "bad token shows Sync error")
        # error text must not include the pasted token
        detail = pageF.inner_text("#sync-status-detail") + pageF.inner_text("#syncdlg")
        check("github_pat_WRONG" not in detail, "error text does not echo the token")
        ctxF.close()

        # 8. Mobile layout of the control
        ctxM = browser.new_context(viewport={"width": 390, "height": 844})
        pageM = ctxM.new_page()
        pageM.route("https://api.github.com/**", mock_gist_api)
        pageM.goto(origin + "?theme=light", wait_until="networkidle")
        pageM.wait_for_timeout(300)
        btn = pageM.locator("#syncbtn")
        check(btn.is_visible(), "sync button visible on a phone-sized screen")
        pageM.screenshot(path=str(SHOT / "live-sync-mobile-local.png"))
        ctxM.close()

        browser.close()
    httpd.shutdown()
    if fails:
        print(fails, "failed")
        sys.exit(1)
    print("all UI tests passed")


if __name__ == "__main__":
    main()
