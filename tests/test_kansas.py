"""Kansas data builder (fetcher/kansas.py): runs the whole Kansas pipeline offline against saved official data from
kslegislature.gov (bill_status API sample, legislator details, two bill pages, a trimmed subject index) and checks
stages, statuses, sponsors, hearings, supplemental notes, the biennium/preview logic and the "coming later"
placeholders for votes and predictions. Every URL the builder asks for must be on kslegislature.gov. No network."""
import copy, json, os, re, sys, tempfile
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fetcher import kansas as K

FX = ROOT / "tests" / "fixtures"
fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1

BS = json.loads((FX / "ks_bill_status_2025_sample.json").read_text())
MEM = json.loads((FX / "ks_members_2025_sample.json").read_text())["members"]
PAGES = {"sb1": (FX / "ks_bill_page_sb1_2025.html").read_text(), "hb2010": (FX / "ks_bill_page_hb2010_2025.html").read_text()}
SUBJ = (FX / "ks_subject_index_2025_sample.html").read_text()

# ---------------------------------------------------------------- unit checks
check(K.bcode(2027) == "b2027_28" and K.biennium_label(2027) == "2027–2028 Biennium", "biennium code and label for 2027-2028")
check(K.detect_biennium(BS["content"]) == 2025, "biennium detected from the data (2025-2026 sample -> 2025)")
check(K.parse_hearing({"text": "Hearing: Wednesday, March 5, 2025, 1:30 PM Room 582-N", "chamber": "House"}) ==
      {"date": "2025-03-05", "time": "1:30 PM", "room": "Room 582-N", "chamber": "House"}, "hearing action parsed (date, time, room)")
by_short = {"Representative Turk": {"name": "Turk", "party": "R", "district": "1", "chamber": "House"}}
check(K.sponsor_of(["Committee on Taxation"], by_short, "House")["name"] == "House Committee on Taxation", "committee sponsor gets the chamber of origin")
check(K.sponsor_of(["Committee on Taxation"], by_short, "House")["kind"] == "committee", "committee sponsor is marked as a committee (no Rep./Sen.)")
check(K.sponsor_of(["Joint Committee on State Building Construction"], by_short, "Senate")["name"].startswith("Joint Committee"), "joint committee name kept as is")
check(K.sponsor_of(["Turk"], by_short, "House")["party"] == "R", "bare last name matched to the legislator list")
check(K.sponsor_of([], by_short)["name"] == "", "no sponsor -> empty")
v = K.parse_bill_page(PAGES["sb1"], "SB1")
check(v and all(x["text"].startswith("/b2025_26/bills/download/") for x in v if x["text"]), "SB 1 page: bill text PDF links found")
check(all(("supp_note_sb1_" in x["supp"]) for x in v if x["supp"]), "SB 1 page: another bill's supplemental note is ignored")
v2 = K.parse_bill_page(PAGES["hb2010"], "HB2010")
check(len(v2) >= 1 and v2[0]["label"], "HB 2010 page: versions with labels")

# ---------------------------------------------------------------- whole pipeline, offline
asked = []
CT = ZoneInfo("America/Chicago")
soon = (datetime.now(CT) + timedelta(days=2)).date()
bs = copy.deepcopy(BS)
for x in bs["content"]:     # synthetic: give one bill an upcoming hearing so the card/calendar path is exercised
    if x["BILLNO"] == "HB2015":
        x["HISTORY"].insert(0, {"action_code": "misc_he", "chamber": "House", "committee_names": [], "session_date": "2025-02-20",
                                "occurred_datetime": "2025-02-20T09:00:00", "status": f"Hearing: {soon.strftime('%A, %B')} {soon.day}, {soon.year}, 3:30 PM Room 346-S"})

def fake_get(url, tries=3, timeout=60, binary=False):
    asked.append(url)
    if not url.startswith("https://www.kslegislature.gov/"): raise AssertionError("non-official URL " + url)
    if url.endswith("/members/"):
        h = [{"KPID": k} for k, m in MEM.items() if m["chamber"] == "House"]; s = [{"KPID": k} for k, m in MEM.items() if m["chamber"] == "Senate"]
        return json.dumps({"content": {"house_members": h, "senate_members": s}})
    m = re.search(r"/members/([^/]+)/$", url)
    if m:
        x = MEM[m.group(1)]
        return json.dumps({"content": {"FULLNAME": x["name"], "JEMEMBFULLSHORT": x["short"], "DISTRICT": x["district"],
                                       "PARTY": {"R": "Republican", "D": "Democrat"}.get(x["party"], "")}})
    if url.endswith("/subject-index/"): return SUBJ
    m = re.search(r"/bills/(\w+)/$", url)
    if m and m.group(1) in PAGES: return PAGES[m.group(1)]
    raise IOError("404 (not in fixtures) " + url)

tmp = tempfile.mkdtemp()
bsf = os.path.join(tmp, "bs.json"); json.dump(bs, open(bsf, "w"))
cfg = json.loads((ROOT / "config_ks.json").read_text()); cfgf = os.path.join(tmp, "cfg.json"); json.dump(cfg, open(cfgf, "w"))
K.get = fake_get
K.DATA = os.environ.get("KS_KEEP_OUT") or os.path.join(tmp, "out")   # KS_KEEP_OUT: the UI test reuses this output
check(cfg["key_bills"] == [] and cfg["session_year"] == 2027, "config_ks.json: target 2027-2028, no Kansas key bills to start")
sys.argv = ["kansas", "--config", cfgf, "--bill-status-file", bsf]
K.main()
D = json.load(open(os.path.join(K.DATA, "bills.json")))
B = {b["id"]: b for b in D["bills"]}
check(D["config"]["state"] == "ks" and D["config"]["preview"] is True and D["config"]["session_year"] == 2025 and D["config"]["session_code"] == "b2025_26",
      "2027-2028 not posted yet -> preview of real 2025-2026 bills, clearly marked")
check("2027" in D["config"]["preview_note"], "preview note says when 2027 bills will appear")
check(len(B) == len(bs["content"]), f"every sample measure is listed ({len(B)})")
exp = {"SB4": "Veto overridden", "HB2007": "Signed by Governor", "HB2028": "Veto sustained", "SB24": "Vetoed", "HB2366": "Failed final action",
       "HCR5002": "Adopted by both chambers", "HB2001": "Died in Committee", "SB22": "Died in Conference", "HB2513": "Signed, line-item veto"}
for k, s in exp.items():
    check(B[k]["status"] == s, f"{k} status '{B[k]['status']}' == '{s}'")
check(B["HB2007"]["stage"] == 8 and B["HB2001"]["stage"] == 2 and B["SB4"]["stage"] == 8, "stages: signed bill at the last stage, bill that died in committee near the start")
check(not any(b.get("in_committee") for b in B.values() if b["status"].startswith("Died")), "bills that died are not counted as in committee")
check(all(b["url"].startswith("https://www.kslegislature.gov/b2025_26/bills/") for b in B.values()), "official bill page links use the detected biennium")
sp = B["SB4"]["sponsor"]
check(sp.get("kind") == "committee" and sp["name"].startswith("Senate Committee on"), f"SB 4 sponsor is a Senate committee ({sp['name']})")
check(any(b["sponsor"].get("party") in ("R", "D") for b in B.values()), "individual sponsors get party and district from the legislator list")
check("Abortion" in B["HB2010"]["topics"], "topics come from the official subject index")
check(B["HB2015"]["hearings"] and B["HB2015"]["hearings"][0]["room"] == "Room 346-S", "upcoming hearing shown on the card")
check(any(h.get("bills") and any(y["id"] == "HB2015" for y in h["bills"]) for h in D["hearings"]), "upcoming hearing listed in the hearings calendar")
check(B["SB1"].get("text_url", "").startswith("https://www.kslegislature.gov/b2025_26/bills/download/"), "bill text link from the official bill page")
check(not B["SB1"].get("sum_url") or "supp_note_sb1_" in B["SB1"]["sum_url"], "SB 1 never shows another bill's supplemental note")
V = json.load(open(os.path.join(K.DATA, "votes.json"))); P = json.load(open(os.path.join(K.DATA, "predictions.json")))
check(V.get("deferred") is True and V["votes"] == [], "votes.json is an empty placeholder (Kansas vote history left out for now)")
check(P.get("coming_later") is True and P["bills"] == {}, "predictions.json says Kansas predictions are coming later")
check(all(u.startswith("https://www.kslegislature.gov/") for u in asked), f"only kslegislature.gov was asked ({len(asked)} requests)")
src = (ROOT / "fetcher" / "kansas.py").read_text().lower()
check("legiscan" not in src and "openstates" not in src and "billtrack" not in src, "no LegiScan or other third-party aggregators in the Kansas builder")
check(not re.search(r"roll_?call|/votes?/", src.replace("roll-call votes are not", "")), "the Kansas builder does not pull roll-call votes")

# second run: nothing changed -> no 'changed today'
K.SOURCES.clear() if hasattr(K.SOURCES, "clear") else None
K.main()
D2 = json.load(open(os.path.join(K.DATA, "bills.json")))
check(all(b.get("changed_at") == B[b["id"]].get("changed_at") for b in D2["bills"]), "a second run with the same data marks nothing as changed")

print("FAILURES:", fails)
sys.exit(1 if fails else 0)
