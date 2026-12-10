"""Build site/data/ks/ (the Kansas side of the Aligned tracker) from the official Kansas Legislature website only.

  python3 -m fetcher.kansas                 # uses config_ks.json

Sources (all on kslegislature.gov, the Kansas Legislature's official site; no third-party data):
  - Bill list, titles, sponsors and full action history: the Legislature's public JSON API
    https://www.kslegislature.gov/li/api/v13/rev-1/bill_status/   (serves the current biennium)
  - Legislators (party, district): https://www.kslegislature.gov/li/api/v13/rev-1/members/ and members/<KPID>/
  - Topics: the official subject index page  https://www.kslegislature.gov/<biennium>/subject-index/
  - Bill text and supplemental notes (the Kansas Legislative Research Department's official bill summaries):
    each bill's page  https://www.kslegislature.gov/<biennium>/bills/<bill>/  -> PDFs, text pulled with PyMuPDF
  - Hearings: the "Hearing: <date> <time> Room ..." actions in each bill's official history

Kansas runs a two-year biennium (2025-2026, 2027-2028...). Bills keep their numbers and carry over from the first
year to the second. The API path /li/ always serves the current biennium, so the biennium is detected from the data.

Roll-call votes and vote predictions are NOT built for Kansas yet (deferred on purpose); votes.json and
predictions.json are written as clearly-marked placeholders so the page can say "coming later".
Every step is tolerant: a failed source is logged in data.sources and the last good copy is kept."""
import argparse
import html as htmlmod
import json
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone, date
from zoneinfo import ZoneInfo

from .http import get, pmap

CT = ZoneInfo("America/Chicago")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "site", "data", "ks")
SITE = "https://www.kslegislature.gov"
API = SITE + "/li/api/v13/rev-1/"
SOURCES = []

STAGES = ["Introduced", "{o} committee", "Committee of the Whole", "Passed {o}", "{s} committee", "Passed {s}",
          "Passed both chambers (enrolled)", "Signed or vetoed"]


def log(name, ok, detail):
    SOURCES.append({"name": name, "ok": bool(ok), "detail": detail,
                    "at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    print(("OK  " if ok else "FAIL"), name, "-", detail, file=sys.stderr)


def bcode(start):
    """2025 -> 'b2025_26' (the biennium path used on kslegislature.gov)."""
    return f"b{start}_{(start + 1) % 100:02d}"


def biennium_label(start):
    return f"{start}–{start + 1} Biennium"


def detect_biennium(content):
    """First year of the biennium the API is serving, from the earliest introduction/prefiling date.
    Prefiling for a new biennium can start in November or December of the year before, so those count toward the next year;
    a biennium always starts in an odd year."""
    firsts = []
    for b in content:
        ds = [h.get("session_date") or (h.get("occurred_datetime") or "")[:10] for h in b.get("HISTORY") or []]
        ds = [d for d in ds if re.match(r"\d{4}-\d{2}-\d{2}$", d or "")]
        if ds:
            firsts.append(min(ds))
    if not firsts:
        return None
    firsts.sort()
    d = firsts[len(firsts) // 50] if len(firsts) > 50 else firsts[0]   # ignore a stray early date
    y, m = int(d[:4]), int(d[5:7])
    if m >= 11:
        y += 1
    return y if y % 2 == 1 else y - 1


# ------------------------------------------------------------------ legislators
def members(prev_members, log):
    """KPID -> {name, short, party, district, chamber}. Details are cached between runs (refreshed weekly)."""
    out = dict(prev_members or {})
    try:
        lst = json.loads(get(API + "members/"))["content"]
    except Exception as e:
        log("kansas_members", bool(out), f"legislator list not refreshed: {e}")
        return out
    ids = [(m["KPID"], "House") for m in lst.get("house_members", [])] + [(m["KPID"], "Senate") for m in lst.get("senate_members", [])]
    now = datetime.now(timezone.utc)
    stale = []
    for kpid, ch in ids:
        m = out.get(kpid)
        if not m or not m.get("fetched") or (now - datetime.fromisoformat(m["fetched"])).days >= 7:
            stale.append((kpid, ch))
    errs = []

    def one(x):
        kpid, ch = x
        try:
            c = json.loads(get(API + f"members/{kpid}/"))["content"]
            return kpid, {"name": c.get("FULLNAME") or "", "short": c.get("JEMEMBFULLSHORT") or "", "party": party_abbr(c.get("PARTY")),
                          "district": str(c.get("DISTRICT") or ""), "chamber": ch, "fetched": now.isoformat(timespec="seconds")}
        except Exception as e:
            errs.append(str(e)); return kpid, None
    for kpid, m in pmap(one, stale, 4):
        if m:
            out[kpid] = m
    log("kansas_members", len(out) > 0, f"{len(ids)} legislators ({len(stale) - len(errs)} refreshed this run, {len(errs)} failed)")
    return out


def party_abbr(p):
    p = (p or "").lower()
    return "R" if p.startswith("rep") else "D" if p.startswith("dem") else "I" if p.startswith("ind") else ""


def sponsor_of(names, by_short, origin="House"):
    """'Representative Turk' / 'Senator Masterson' / 'Committee on Taxation' -> sponsor dict."""
    if not names:
        return {"name": "", "party": "", "district": "", "chamber": ""}
    n = re.sub(r"\s+", " ", names[0]).strip()
    m = by_short.get(n)
    if not m and not re.match(r"(Representative|Senator|Committee|Joint|House|Senate)\b", n):
        m = by_short.get(("Representative " if origin == "House" else "Senator ") + n)   # some lists give only the last name
    if not m and re.match(r"Committee\b", n):
        n = f"{origin} {n}"
    if m:
        return {"name": m["name"], "party": m["party"], "district": m["district"], "chamber": m["chamber"]}
    if re.match(r"(Representative|Senator)\s", n):
        ch = "House" if n.startswith("Rep") else "Senate"
        return {"name": re.sub(r"^(Representative|Senator)\s+", "", n), "party": "", "district": "", "chamber": ch}
    # committees and others ("Committee on Taxation", "House Committee on Appropriations", "Joint Committee on ...")
    return {"name": n, "party": "", "district": "", "chamber": "", "kind": "committee"}


# ------------------------------------------------------------------ stages
FINAL_PASS = re.compile(r"(Final Action|Consent Calendar)\b.*?\b(Passed|Adopted|Substitute passed)", re.I)
NOT_PASSED = re.compile(r"Not\s+passed|Not adopted|failed", re.I)
HEARING = re.compile(r"Hearing:\s*(?:\w+day,\s*)?([A-Z][a-z]+ \d{1,2}, \d{4})(?:,\s*(\d{1,2}:\d{2}\s*[AP]M))?\s*(.*)$", re.I)


def actions_of(b):
    """Official history, oldest first, as [{date, text, code, chamber, committees}]."""
    acts = []
    for i, h in enumerate(reversed(b.get("HISTORY") or [])):
        st = re.sub(r"\s+", " ", h.get("status") or "").strip()
        cn = [re.sub(r"\s+", " ", c).strip() for c in h.get("committee_names") or []]
        if cn and re.search(r"(Referred|Rereferred) to$", st):
            st = st + " " + ", ".join(cn)
        acts.append({"date": (h.get("session_date") or (h.get("occurred_datetime") or "")[:10]), "at": h.get("occurred_datetime") or "",
                     "text": st, "code": h.get("action_code") or "", "chamber": h.get("chamber") or "", "committees": cn, "i": i})
    acts.sort(key=lambda a: (a["date"], a["at"], a["i"]))
    return acts


def short_committee(n):
    return re.sub(r"^(House |Senate )?Committee on (the )?", "", n or "").strip()


def analyze(bill_id, acts):
    o = "House" if bill_id.startswith("H") else "Senate"
    s = "Senate" if o == "House" else "House"
    stage = 1 if acts else 0
    committee, committee_ch, in_committee, outcome = "", "", False, ""
    main = ("", "")
    for a in acts:
        code, t, ch = a["code"], a["text"], a["chamber"] or o
        pre = code.split("_")[0]
        if pre in ("ref", "cref") and a["committees"]:
            nm = short_committee(a["committees"][-1])
            committee, committee_ch, in_committee = nm, ch, True
            main = (nm, ch)
            stage = max(stage, 2 if ch == o else 5)
        elif pre == "cr":
            in_committee = False
        elif pre == "cow" and ch == o and re.search(r"Be (passed|adopted)|recommended", t, re.I):
            stage = max(stage, 3); in_committee = False
        elif pre in ("fa", "efa", "ccal") and FINAL_PASS.search(t) and not NOT_PASSED.search(t):
            stage = max(stage, 4 if ch == o else 6); in_committee = False
        elif pre in ("fa", "efa") and NOT_PASSED.search(t) and re.search(r"Final Action", t):
            outcome = outcome or "Failed final action"
        elif pre == "ee" and re.search(r"^Enrolled", t):
            stage = max(stage, 7); in_committee = False
        elif pre == "ccac" and re.search(r"Conference Committee Report was adopted", t):
            pass
        elif pre == "gov":
            if re.search(r"Approved by Governor", t):
                stage, outcome = 8, "Signed by Governor"
            elif re.search(r"line.item", t, re.I):
                stage, outcome = 8, "Signed, line-item veto"
            elif re.search(r"Vetoed by Governor", t):
                stage, outcome = 8, "Vetoed"
            elif re.search(r"without Governor's signature", t):
                stage, outcome = 8, "Law without Governor's signature"
            elif re.search(r"override veto prevailed", t) and outcome in ("Vetoed", "Veto overridden in one chamber"):
                outcome = "Veto overridden" if outcome == "Veto overridden in one chamber" else "Veto overridden in one chamber"
            elif re.search(r"Veto sustained", t):
                outcome = "Veto sustained"
        elif pre == "intro" and re.search(r"Adopted without roll call", t):
            stage = max(stage, 4 if ch == o else 6)
        elif pre == "dead":
            outcome = re.sub(r"^Died on\s*$", "Died on calendar", t) or "Died"
            in_committee = False   # a bill that died is no longer pending in a committee
    if not in_committee and main[0]:
        committee, committee_ch = main
    labels = [x.format(o=o, s=s) for x in STAGES]
    is_cr = bill_id[1:3] == "CR"
    if is_cr:
        labels[6] = "Adopted by both chambers"
        labels[7] = "Ballot or filed (no Governor signature)"
    status = labels[stage - 1] if stage else "Introduced"
    if stage == 8:
        status = outcome or "Governor acted"
    elif stage in (2, 5) and not in_committee and committee:
        status = f"Reported from {labels[stage - 1].replace(' committee', '')} committee"
    elif stage in (2, 5) and in_committee:
        status = f"In {labels[stage - 1]}"
    if outcome and stage < 8 and (outcome.startswith("Died") or outcome == "Failed final action"):
        status = outcome
    return {"stage": stage, "stage_labels": labels, "status": status, "outcome": outcome,
            "committee": committee, "committee_chamber": committee_ch, "in_committee": in_committee}


def parse_hearing(a):
    m = HEARING.search(a["text"])
    if not m:
        return None
    try:
        d = datetime.strptime(m.group(1), "%B %d, %Y").date().isoformat()
    except ValueError:
        return None
    room = re.sub(r"^Room\s*", "Room ", (m.group(3) or "").strip(" ,;"))
    return {"date": d, "time": (m.group(2) or "").upper().replace(" ", " "), "room": room, "chamber": a["chamber"]}


# ------------------------------------------------------------------ bill pages (text + supplemental notes)
VROW = re.compile(r'<details class="version-row">(.*?)</details>', re.S)


def parse_bill_page(page, bill_id):
    """Versions on the official bill page, newest first: [{label, text, supp}] (paths are site-relative download links)."""
    out = []
    low = bill_id.lower()
    for blk in VROW.findall(page):
        lab = re.search(r'<span class="label">(.*?)</span>', blk, re.S)
        lab = htmlmod.unescape(re.sub(r"\s+", " ", re.sub("<[^>]+>", "", lab.group(1)))).strip() if lab else ""
        bill = re.search(r'data-doc-label="Bill"><a class="version-pdf-link" href="([^"]+)"', blk)
        supp = re.search(r'data-doc-label="Supp\. Note"><a class="version-pdf-link" href="([^"]+)"', blk)
        sp = htmlmod.unescape(supp.group(1)) if supp else ""
        if sp and f"supp_note_{low}_" not in sp:
            sp = ""   # the site occasionally links another bill's note; only use a note filed for this bill
        out.append({"label": lab, "text": htmlmod.unescape(bill.group(1)) if bill else "", "supp": sp})
    return out


def pdf_text(pdf_bytes):
    from .official_summaries import pdf_to_paragraphs
    return pdf_to_paragraphs(pdf_bytes)


def clean_supp(t):
    """Drop the page headers/footers of a supplemental note, keep its paragraphs."""
    paras = [p for p in t.split("\n\n") if p.strip() and not re.match(r"^(Kansas Legislative Research Department|\d+ - \d+|\d+)$", p.strip())]
    return "\n\n".join(paras).strip()


# ------------------------------------------------------------------ topics
def topics_from_index(code, log):
    try:
        s = get(f"{SITE}/{code}/subject-index/", timeout=90)
    except Exception as e:
        log("kansas_subject_index", False, f"subject index not refreshed: {e}")
        return None
    out = {}
    for sec in re.split(r'<div class="subject-topic-section">', s)[1:]:
        h = re.search(r'<h3 class="subject-topic-heading"[^>]*>(.*?)</h3>', sec, re.S)
        if not h:
            continue
        topic = htmlmod.unescape(re.sub(r"\s+", " ", re.sub("<[^>]+>", "", h.group(1)))).strip()
        for bid in set(re.findall(r'/bills/([A-Z]+\d+)/', sec)):
            out.setdefault(bid, [])
            if topic not in out[bid]:
                out[bid].append(topic)
    log("kansas_subject_index", bool(out), f"{len(out)} bills with official subject-index topics")
    return out


# ------------------------------------------------------------------ main
def load_json(path):
    try:
        return json.load(open(path))
    except Exception:
        return None


def signature(b):
    return json.dumps([b["last_action"], b["status"], b["stage"], b.get("committee"),
                       [(h["date"], h["time"]) for h in b.get("hearings", [])]])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(ROOT, "config_ks.json"))
    ap.add_argument("--bill-status-file", default="", help="read the bill_status API response from a file (tests)")
    ap.add_argument("--no-pages", action="store_true", help="skip bill pages (text links and supplemental notes)")
    args = ap.parse_args()
    cfg = json.load(open(args.config))
    os.makedirs(DATA, exist_ok=True)
    prev = load_json(os.path.join(DATA, "full.json")) or {}
    now = datetime.now(timezone.utc)
    today = now.astimezone(CT).date()

    # ---- bills (official API)
    content = None
    try:
        raw = open(args.bill_status_file).read() if args.bill_status_file else get(API + "bill_status/", timeout=120)
        content = json.loads(raw)["content"]
        log("kansas_bill_status", True, f"{len(content)} measures from the Kansas Legislature API (kslegislature.gov/li/api/v13/rev-1/bill_status)")
    except Exception as e:
        log("kansas_bill_status", False, f"bill list not refreshed, keeping the last good copy: {e}")
    if content is None:
        if prev.get("bills"):
            # keep everything; only the sources table changes
            prev["sources"] = SOURCES + [s for s in prev.get("sources", []) if not s["name"].startswith("kansas_bill_status")][:0]
            write_outputs(prev, cfg, now, keep_prev=True)
            return 0
        print("no Kansas data", file=sys.stderr)
        return 0

    start = detect_biennium(content) or cfg["session_year"]
    target = cfg["session_year"]
    preview = start < target
    code = bcode(start)
    label = biennium_label(start)
    if preview:
        log("kansas_session", True, f"No {target}–{target + 1} bills posted yet; showing the {label} until they are")
    else:
        log("kansas_session", True, f"{label}: tracking")
    if start > target:
        log("kansas_session", False, f"The API is serving the {label}; update session_year in config_ks.json")
    prev_bills = {b["id"]: b for b in prev.get("bills", [])} if prev.get("config", {}).get("session_year") == start else {}

    mem = members(prev.get("members"), log)
    by_short = {}
    for m in mem.values():
        if m.get("short"):
            by_short[re.sub(r"\s+", " ", m["short"]).strip()] = m
    topics = topics_from_index(code, log)
    if topics is None:
        topics = {b["id"]: b.get("topics", []) for b in prev_bills.values()}

    types = cfg.get("bill_types", ["HB", "SB", "HCR", "SCR"])
    out = []
    for x in content:
        bid = re.sub(r"\s+", "", x.get("BILLNO") or "")
        m = re.match(r"^([A-Z]+)(\d+)$", bid)
        if not m or m.group(1) not in types:
            continue
        acts = actions_of(x)
        a = analyze(bid, acts)
        b = {"id": bid, "type": m.group(1), "number": int(m.group(2)), "chamber": "House" if bid.startswith("H") else "Senate",
             "label": f"{m.group(1)} {int(m.group(2))}", "title": re.sub(r"\s+", " ", x.get("SHORTTITLE") or x.get("LONGTITLE") or "").strip(),
             "long_title": re.sub(r"\s+", " ", x.get("LONGTITLE") or "").strip(), "url": f"{SITE}/{code}/bills/{bid.lower()}/",
             "effective": re.sub(r"\s+", " ", x.get("EFFECTIVEDATE") or "").strip(), "actions": acts}
        b.update({k: v for k, v in a.items() if k != "stage_labels"})
        sps = x.get("ORIGINAL_SPONSOR") or x.get("SPONSOR_NAMES") or []
        b["sponsor"] = sponsor_of(sps, by_short, b["chamber"])
        b["cosponsors"] = max(0, len(sps) - 1)
        b["topics"] = topics.get(bid, [])
        la = acts[-1] if acts else None
        b["last_action"] = {"date": la["date"], "text": la["text"]} if la else {"date": "", "text": ""}
        # hearings from the official history: upcoming ones show on the card and in the calendar
        hs, last_h = [], None
        cur_com = {}
        for ac in acts:
            if ac["committees"]:
                cur_com[ac["chamber"]] = short_committee(ac["committees"][-1])
            h = parse_hearing(ac) if ac["code"].startswith("misc_he") or ac["text"].startswith("Hearing:") else None
            if not h:
                continue
            h["committee"] = cur_com.get(h["chamber"], "")
            if h["date"] >= today.isoformat():
                h.update({"status": "Upcoming", "stream": None}); hs.append(h)
            else:
                last_h = {"date": h["date"], "text": f"Hearing held ({h['chamber']} {h['committee']})".strip()}
        b["hearings"] = sorted({(h["date"], h["time"], h["room"]): h for h in hs}.values(), key=lambda h: (h["date"], h["time"]))
        b["last_hearing"] = last_h
        intro = next((ac for ac in acts if ac["code"].startswith("intro")), None)
        b["filed_date"] = intro["date"] if intro else ""
        b["filed_kind"] = "Prefiled" if intro and re.search(r"Prefiled", intro["text"], re.I) else ("Introduced" if intro else "")
        b["key"] = bid in set(cfg.get("key_bills", []))
        old = prev_bills.get(bid)
        for k in ("text_url", "text_version", "page_sig", "supp_url", "supp_version"):
            if old and old.get(k):
                b[k] = old[k]
        b["first_seen"] = (old.get("first_seen") or "") if old else (now.isoformat(timespec="seconds") if prev_bills else "")
        sig = signature(b)
        if old is None:
            b["changed_at"] = None if not prev_bills else now.isoformat(timespec="seconds")
            b["change"] = "" if not prev_bills else "New bill"
        elif old.get("_sig") != sig:
            b["changed_at"] = now.isoformat(timespec="seconds")
            b["change"] = "New action" if old.get("last_action") != b["last_action"] else "Status changed"
        else:
            b["changed_at"], b["change"] = old.get("changed_at"), old.get("change", "")
        b["_sig"] = sig
        out.append(b)

    # ---- bill pages: latest bill text link + supplemental note (only for bills whose history changed; capped per run)
    sums_cache = load_json(os.path.join(DATA, "supp_notes_cache.json")) or {}
    if not args.no_pages:
        todo = [b for b in out if b.get("page_sig") != str(len(b["actions"])) + b["last_action"]["date"]]
        todo.sort(key=lambda b: (b["stage"] < 2, b["number"]))   # bills that moved first
        cap = int(cfg.get("max_bill_pages_per_run", 400))
        errs = []

        def page(b):
            try:
                return b["id"], parse_bill_page(get(b["url"]), b["id"])
            except Exception as e:
                errs.append(f"{b['id']}: {e}"); return b["id"], None
        got = dict(pmap(page, todo[:cap], int(cfg.get("workers", 4))))
        need = set()
        for b in out:
            vs = got.get(b["id"])
            if vs is None:
                continue
            b["page_sig"] = str(len(b["actions"])) + b["last_action"]["date"]
            tv = next((v for v in vs if v["text"]), None)
            if tv:
                b["text_url"], b["text_version"] = SITE + tv["text"], tv["label"]
            sv = next((v for v in vs if v["supp"]), None)
            if sv:
                b["supp_url"], b["supp_version"] = SITE + sv["supp"], sv["label"]
                if b["supp_url"] not in sums_cache:
                    need.add(b["supp_url"])
        serr = []

        def note(u):
            try:
                return u, clean_supp(pdf_text(get(u, binary=True, timeout=60)))
            except Exception as e:
                serr.append(f"{u}: {e}"); return u, None
        for u, t in pmap(note, sorted(need), int(cfg.get("workers", 4))):
            if t:
                sums_cache[u] = t
        left = max(0, len(todo) - cap)
        log("kansas_bill_pages", len(errs) < max(5, len(todo[:cap]) // 4),
            f"{len(todo[:cap]) - len(errs)} bill pages read for text links and supplemental notes ({len(errs)} failed, {left} left for the next run); "
            f"{len(need) - len(serr)} new supplemental notes downloaded")
    used = {b.get("supp_url") for b in out if b.get("supp_url")}
    sums_cache = {u: v for u, v in sums_cache.items() if u in used}
    json.dump(sums_cache, open(os.path.join(DATA, "supp_notes_cache.json"), "w"), separators=(",", ":"))
    full_sums = {}
    for b in out:
        t = sums_cache.get(b.get("supp_url") or "")
        if not t:
            continue
        full_sums[b["id"]] = {"version": b.get("supp_version", ""), "url": b["supp_url"], "text": t}
        paras = t.split("\n\n")
        while len(paras) > 1 and (re.match(r"^(SESSION OF|SUPPLEMENTAL NOTE ON|As (Amended|Recommended|Introduced|Further))", paras[0], re.I) or len(paras[0]) < 40):
            paras = paras[1:]
        body = " ".join(" ".join(paras).split())
        b["sum_preview"] = body if len(body) <= 260 else body[:260].rsplit(" ", 1)[0] + "…"
        b["sum_full_len"] = len(t)
        b["sum_version"] = b.get("supp_version", "")
        b["sum_url"] = b["supp_url"]
    json.dump(full_sums, open(os.path.join(DATA, "summaries-full.json"), "w"), separators=(",", ":"))

    # ---- hearings calendar (from the official histories)
    cal = {}
    for b in out:
        for h in b["hearings"]:
            k = (h["date"], h["time"], h["chamber"], h["committee"], h["room"])
            cal.setdefault(k, {"date": h["date"], "time": h["time"], "chamber": h["chamber"], "committee": h["committee"] or "Committee",
                               "room": h["room"], "status": "Upcoming", "stream": None, "bills": []})["bills"].append({"id": b["id"]})
    hearings = sorted(cal.values(), key=lambda h: (h["date"], tkey(h["time"])))

    # ---- "moving this week"
    ref = today
    ref_note = ""
    if preview:
        cnt = Counter(a["date"] for b in out for a in b["actions"] if a["date"] and not a["code"].startswith(("gov", "ee", "dead")))
        busy = sorted(d for d, n in cnt.items() if n >= 150)
        if busy:
            ref = date.fromisoformat(busy[-1])
            ref_note = f"Preview: \"this week\" is measured back from {ref.strftime('%B')} {ref.day}, {ref.year}, a busy floor day near the end of the {label} sessions."
    win = cfg.get("moving_window_days", 7)
    lo, hi = (ref - timedelta(days=win)).isoformat(), (today + timedelta(days=win)).isoformat()
    routine = re.compile(r"^(intro|ref|cref|misc_he|dead|ee_eng)")
    for b in out:
        recent = any(a["date"] and lo < a["date"] <= ref.isoformat() and not routine.match(a["code"]) for a in b["actions"])
        upcoming = any(h["date"] and h["date"] <= hi for h in b["hearings"])
        b["moving"] = recent or upcoming
        b["moving_why"] = "Upcoming hearing" if upcoming else "Recent action" if recent else ""

    order = {t: i for i, t in enumerate(types)}
    out.sort(key=lambda b: (order.get(b["type"], 9), b["number"]))
    eff = {"state": "ks", "session_year": start, "title": cfg["title"], "session_label": label, "session_code": code,
           "preview": preview, "key_bills": [] if preview else cfg.get("key_bills", [])}
    if preview:
        eff["preview_note"] = cfg.get("fallback_preview_note", "").replace("{label}", label)
        eff["next_session_year"] = target
    data = {
        "generated": now.isoformat(timespec="seconds"), "config": eff, "show_ai": False,
        "moving_reference": ref.isoformat(), "moving_note": ref_note,
        "streams": STREAMS, "archives": ARCHIVES, "hearings": hearings, "sources": SOURCES,
        "members": mem, "bills": out,
        "stage_labels": {"House": [x.format(o="House", s="Senate") for x in STAGES], "Senate": [x.format(o="Senate", s="House") for x in STAGES]},
    }
    write_outputs(data, cfg, now)
    print(f"wrote {len(out)} Kansas measures ({label}{', preview' if preview else ''}), {len(hearings)} upcoming hearings", file=sys.stderr)
    return 0


def tkey(t):
    m = re.search(r"(\d{1,2}):?(\d{2})?\s*([ap])\.?\s*m", t or "", re.I)
    if not m:
        return 9999
    return (int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)) * 60 + int(m.group(2) or 0)


# Official live video links (from the "House Video" / "Senate Video" links on kslegislature.gov) and archives.
SLIQ = "https://sg001-harmony.sliq.net/00287/Harmony/en/PowerBrowser/RoomRouter?location={}&viewMode=1"
STREAMS = {
    "house_chamber_video": {"label": "Watch House floor (live video)", "kind": "video", "url": SLIQ.format("house")},
    "senate_chamber_video": {"label": "Watch Senate floor (live video)", "kind": "video", "url": SLIQ.format("senate")},
}
ARCHIVES = {
    "house_video": {"label": "Statehouse live & archived video", "url": "https://sg001-harmony.sliq.net/00287/Harmony/en/View/EventListView/20250101/-1"},
    "senate_audio": {"label": "Kansas Legislature YouTube channel", "url": "https://www.youtube.com/channel/UC_0NO-Pb96CFABvxDwXAq8A"},
}

KEEP = ("id", "type", "number", "chamber", "label", "title", "sponsor", "cosponsors", "topics", "stage", "status", "outcome",
        "committee", "committee_chamber", "in_committee", "last_action", "last_hearing", "hearings", "text_url", "text_version",
        "url", "key", "changed_at", "change", "moving", "moving_why", "effective", "sum_preview", "sum_full_len", "sum_version",
        "sum_url", "filed_date", "filed_kind", "first_seen")


def write_outputs(data, cfg, now, keep_prev=False):
    json.dump(data, open(os.path.join(DATA, "full.json"), "w"), separators=(",", ":"))
    compact = {k: v for k, v in data.items() if k not in ("members", "bills")}
    compact["bills"] = [{k: b[k] for k in KEEP if b.get(k) not in (None, "", [], False) or k in ("stage", "key")} for b in data["bills"]]
    json.dump(compact, open(os.path.join(DATA, "bills.json"), "w"), separators=(",", ":"))
    yr = data["config"]["session_year"]
    # Placeholders (deferred on purpose): Kansas roll-call votes and vote predictions are not built yet.
    json.dump({"session_year": yr, "state": "ks", "members": [], "votes": [], "deferred": True,
               "note": "Kansas roll-call votes are not loaded yet."}, open(os.path.join(DATA, "votes.json"), "w"), separators=(",", ":"))
    json.dump({"session_year": yr, "state": "ks", "bills": {}, "members": [], "coming_later": True,
               "note": "Kansas vote predictions are coming later."}, open(os.path.join(DATA, "predictions.json"), "w"), separators=(",", ":"))


if __name__ == "__main__":
    sys.exit(main())
