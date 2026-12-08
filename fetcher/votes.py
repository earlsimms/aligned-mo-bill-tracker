"""Recorded roll-call votes from the official Missouri House and Senate journals.

House: one roll-call PDF per recorded vote at
  https://documents.house.mo.gov/billtracking/bills{code}/rollcalls/{day:03d}.{n:03d}.pdf
  (the file number n can skip; the roll-call number printed inside is authoritative).
  The House journal PDFs (jrnpdf/jrn{day:03d}.pdf) describe each vote's motion
  ("read the third time and passed", "ordered perfected and printed", ...), so they are
  used to label each roll call and to link to the journal page.
Senate: the daily journal PDFs listed at https://www.senate.mo.gov/journallist/
  (26info/Journals/RDay....pdf) contain each roll call with YEAS / NAYS / Absent lists.

Only official house.mo.gov / senate.mo.gov / documents.house.mo.gov files are used.
"""
import hashlib
import json
import os
import re
from datetime import datetime

import pymupdf

from .http import get, pmap

HOUSE_DOCS = "https://documents.house.mo.gov/billtracking/bills{code}"
SENATE = "https://www.senate.mo.gov"

VOTE_MAP = {"Y": "Y", "N": "N", "@": "A", "P": "P"}


def house_code(year, session="R"):
    n = 1 if session == "R" else int(re.sub(r"\D", "", session) or 1) + 1
    return f"{str(year)[2:]}{n}"


def _is_pdf(b):
    return isinstance(b, (bytes, bytearray)) and b[:4] == b"%PDF"


def pdf_lines(data):
    """Text lines in reading order (sorted by position)."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    out = []
    for pno, page in enumerate(doc):
        words = page.get_text("words")
        rows = {}
        for w in words:
            rows.setdefault(round(w[1] / 3), []).append(w)
        for k in sorted(rows):
            ws = sorted(rows[k], key=lambda w: w[0])
            out.append({"page": pno + 1, "y": ws[0][1], "words": [(w[0], w[4]) for w in ws],
                        "text": " ".join(w[4] for w in ws)})
    return out


# ---------------------------------------------------------------- House roll calls
def _rc_calendar(data):
    """Calendar heading printed between "Session Day" and "Date" (e.g. "HBs FOR THIRD READING")."""
    try:
        ws = pymupdf.open(stream=data, filetype="pdf")[0].get_text("words")
    except Exception:
        return ""
    sd = [w for w in ws if w[4] == "Session" and w[1] < 120]
    dt = [w for w in ws if w[4] == "Date" and w[1] < 120]
    if not sd or not dt:
        return ""
    y = sd[0][1]
    mid = [w for w in sorted(ws, key=lambda w: w[0]) if abs(w[1] - y) < 6 and 150 < w[0] < dt[0][0] - 5]
    return " ".join(w[4] for w in mid).strip()


def _rc_header_lines(data):
    """Centered header lines of a House roll-call PDF, below the "State of Missouri" title
    and above the first vote line (calendar heading, bill version, sponsor, subject, LR
    number, and any motion text such as PREVIOUS QUESTION)."""
    try:
        ws = pymupdf.open(stream=data, filetype="pdf")[0].get_text("words")
    except Exception:
        return []
    rows = {}
    for w in ws:
        rows.setdefault(round(w[1] / 3), []).append(w)
    ordered = [sorted(rows[k], key=lambda w: w[0]) for k in sorted(rows)]
    first_vote = None
    for r in ordered:
        t = [w[4] for w in r]
        if any(t[i] in VOTE_MAP and i + 1 < len(t) and t[i + 1] == "-" for i in range(len(t))):
            first_vote = r[0][1]
            break
    out = []
    started = False
    for r in ordered:
        text = " ".join(w[4] for w in r)
        if not started:
            if "House of Representatives" in text:
                started = True
            continue
        if first_vote is not None and r[0][1] >= first_vote - 2:
            break
        mid = [w[4] for w in r if 150 < (w[0] + w[2]) / 2 < 460]
        if mid:
            out.append(" ".join(mid))
    return out


def parse_house_rollcall(data):
    lines = pdf_lines(data)
    tl = [l["text"] for l in lines]
    allt = "\n".join(tl)
    day = re.search(r"Session Day\s*:\s*(\d+)", allt)
    rc = re.search(r"Roll Call\s*:\s*(\d+)\s*(.*)", allt)
    date = re.search(r"Date\s*:\s*(\d{1,2}/\d{1,2}/\d{4})", allt)
    cat = _rc_calendar(data)
    hdr = _rc_header_lines(data) or hdr
    iso = ""
    if date:
        m, d, y = date.group(1).split("/")
        iso = f"{int(y):04d}-{int(m):02d}-{int(d):02d}"
    # header block between "Roll Call : n ..." and the first vote line
    hdr = []
    started = False
    for l in tl:
        if not started:
            if re.match(r"Roll Call\s*:", l):
                started = True
                tail = re.sub(r"^Roll Call\s*:\s*\d+\s*", "", l).strip()
                if tail:
                    hdr.append(tail)
            continue
        if re.match(r"^[YN@P]\s+-\s+", l) or "Total Yes" in l:
            break
        hdr.append(l.strip())
    votes = {}
    for l in lines:
        toks = [w[1] for w in l["words"]]
        i = 0
        while i < len(toks):
            if toks[i] in VOTE_MAP and i + 2 < len(toks) and toks[i + 1] == "-":
                j = i + 2
                name = []
                while j < len(toks) and not (toks[j] in VOTE_MAP and j + 1 < len(toks) and toks[j + 1] == "-") \
                        and not toks[j].startswith("Total"):
                    name.append(toks[j]); j += 1
                nm = " ".join(name).strip()
                if nm and nm not in votes:
                    votes[nm] = VOTE_MAP[toks[i]]
                i = j
            else:
                i += 1
    totals = {}
    for k, lab in (("Y", "Total Yes"), ("N", "Total No"), ("P", "Total Present"), ("A", "Total Absent")):
        m = re.search(lab + r"\s*:\s*(\d+)", allt)
        totals[k] = int(m.group(1)) if m else None
    return {
        "day": int(day.group(1)) if day else None,
        "roll_call": int(rc.group(1)) if rc else None,
        "date": iso, "calendar": cat, "header": hdr, "votes": votes, "totals": totals,
    }


def house_rollcall_url(year, session, day, n):
    return f"{HOUSE_DOCS.format(code=house_code(year, session))}/rollcalls/{day:03d}.{n:03d}.pdf"


def house_journal_url(year, session, day):
    return f"{HOUSE_DOCS.format(code=house_code(year, session))}/jrnpdf/jrn{day:03d}.pdf"


def _fetch_pdf(url):
    try:
        b = get(url, binary=True, tries=2)
        return b if _is_pdf(b) else None
    except Exception:
        return None


def house_journal_days(year, session):
    """Journal days listed on the House session page -> {day: url}."""
    try:
        s = get(f"https://house.mo.gov/Session.aspx?code={session}&year={year}")
    except Exception:
        return {}
    out = {}
    for u in re.findall(r'href="([^"]*jrnpdf/jrn(\d+)\.pdf[^"]*)"', s, re.I):
        url = u[0]
        if url.startswith("/"):
            url = "https://documents.house.mo.gov" + url
        out[int(u[1])] = url.split("#")[0]
    return out


def fetch_house(year, session, cache, log, workers=4, max_days=120, max_rc=90):
    """Download House roll-call PDFs and journals, using cache (sha-keyed) for unchanged files."""
    days = house_journal_days(year, session)
    if not days:
        # fall back: probe journal PDFs day by day
        for d in range(1, max_days + 1):
            if _fetch_pdf(house_journal_url(year, session, d)):
                days[d] = house_journal_url(year, session, d)
            elif d > 3 and not any(k >= d for k in days):
                break
    journals = {}
    for d, url in sorted(days.items()):
        key = f"hj:{d}"
        b = _fetch_pdf(url)
        if b:
            journals[d] = b
    # roll calls: probe each day; stop after 3 consecutive missing numbers
    jobs = []
    for d in sorted(days):
        miss = 0
        for n in range(1, max_rc + 1):
            jobs.append((d, n))
    results = {}

    def one(j):
        d, n = j
        return j, _fetch_pdf(house_rollcall_url(year, session, d, n))
    for (d, n), b in pmap(one, jobs, workers):
        if b:
            results[(d, n)] = b
    # drop days that have nothing after the last journal day? keep all found.
    rollcalls = {}
    for (d, n), b in sorted(results.items()):
        rc = parse_house_rollcall(b)
        if rc["day"] is None or rc["roll_call"] is None:
            continue
        rollcalls.setdefault((rc["day"], rc["roll_call"]), (b, rc, house_rollcall_url(year, session, d, n)))
    log("house_votes", True, f"{len(rollcalls)} House roll calls in {len(days)} journal days")
    return journals, rollcalls


# ---------------------------------------------------------------- journals (both chambers)
_PAGE_HDR = re.compile(r"(Day\s*[–—-]\s*\w+day,\s*\w+\s+\d+,\s*\d{4})|(^\d*\s*Journal of the (House|Senate)\s*\d*$)", re.I)


def journal_lines(data):
    """Lines with PDF page index and printed journal page number."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    out = []
    for pno, page in enumerate(doc):
        t = page.get_text("text", sort=True)
        printed = None
        for l in t.split("\n"):
            s = l.strip()
            m = re.search(r"Day\s*[–—-]\s*\w+day,\s*\w+\s+\d+,\s*\d{4}\s+(\d+)\s*$", s, re.I) or \
                re.match(r"^(\d+)\s+Journal of the (House|Senate)", s, re.I) or \
                re.match(r"^Journal of the (House|Senate)\s+(\d+)\s*$", s, re.I)
            if m:
                nums = [g for g in m.groups() if g and g.isdigit()]
                if nums:
                    printed = int(nums[-1])
        for l in t.split("\n"):
            raw = l.rstrip()
            s = re.sub(r"\s+", " ", raw).strip()
            if not s or _PAGE_HDR.search(s) or re.fullmatch(r"\d{1,4}", s):
                continue
            # keep column spacing (2+ spaces) so name lists in vote blocks can be split
            cols = re.sub(r"[ \t]{2,}", "  ", raw.strip())
            out.append({"pdf_page": pno + 1, "printed": printed, "text": s, "cols": cols})
    return out


_BILL = re.compile(r"\b(HB|SB|HJR|SJR|HCR|SCR|HR|SR|HC|SC)s?\s+(\d+)((?:\s*(?:,|&|and)\s*\d+)*)", re.I)


def bill_ids(text):
    ids = []
    for m in _BILL.finditer(text or ""):
        t = m.group(1).upper()
        nums = [m.group(2)] + re.findall(r"\d+", m.group(3) or "")
        for n in nums:
            bid = f"{t}{int(n)}"
            if bid not in ids:
                ids.append(bid)
    return ids


def classify_motion(text):
    t = " ".join((text or "").split())
    low = t.lower()
    if re.search(r"journal of the .* approved", low):
        return "Journal approval", "procedural"
    if "quorum" in low and "roll call" in low:
        return "Quorum call", "procedural"
    if "called the roll" in low:
        return "Roll call (attendance)", "procedural"
    if "previous question" in low:
        return "Previous question", "procedural"
    if re.search(r"rule \d+ .*suspended|suspend(ed)? rule", low):
        return "Rule suspension", "procedural"
    if "emergency clause" in low:
        return "Emergency clause", "bill"
    if "reconsider" in low:
        return "Reconsideration", "bill"
    if "override" in low or "objections of the governor" in low or "notwithstanding the objections" in low:
        return "Veto override", "bill"
    if "conference committee report" in low or re.search(r"\b(ccr|ccs)\b", low):
        return "Conference committee report", "bill"
    if re.search(r"\b(house|senate) amendment no|amendment no\.? \d", low) or re.search(r"\b[hs]a \d", low):
        return "Amendment", "bill"
    if "perfected" in low and "printed" in low:
        return "Perfection", "bill"
    if "truly agreed" in low or "finally passed" in low:
        return "Final passage (truly agreed and finally passed)", "bill"
    if re.search(r"third time|third read|3rd time", low):
        return "Third reading", "bill"
    if "adopted" in low or "prevailed" in low:
        return "Adoption", "bill"
    if "recommit" in low or "committed to" in low or "referred to" in low:
        return "Motion to recommit / refer", "bill"
    return "Recorded vote", "unknown"


_VOTE_END = re.compile(r"(following vote|quorum present|called the roll)[^:]*:\s*$", re.I)
_VOTE_MARK = re.compile(r"following vote|quorum present|called the roll", re.I)


def _cut_before_last_sentence(t):
    """Drop text before the last sentence end in t (keeps the final sentence)."""
    ends = list(re.finditer(_SENT_END, t + " "))
    return t[ends[-1].end():] if ends else t


def _paragraph_before(lines, i, max_lines=40):
    """The motion text that introduces the vote block starting at line i: the sentence ending in
    "following vote:", plus the sentence before it when that one is only "Which motion was adopted ...".
    Text before the previous vote block is never used."""
    cur = []
    j = i - 1
    while j >= 0 and len(cur) < max_lines:
        s = lines[j]["text"]
        if re.match(r"(AYES|NOES|PRESENT|ABSENT|VACANCIES|YEAS|NAYS|Absent|Vacancies)\b", s):
            break
        if cur and _VOTE_END.search(s):
            break
        cur.insert(0, s)
        j -= 1
    txt = " ".join(cur).strip()
    if not txt:
        return ""
    k = list(_VOTE_MARK.finditer(txt))
    if k:
        end = txt.find(":", k[-1].end())
        txt = txt[:end + 1] if end >= 0 else txt
    ends = [m.end() for m in re.finditer(_SENT_END, txt + " ")]
    ends = [e for e in ends if e < len(txt)]
    last = txt[ends[-1]:] if ends else txt
    if re.match(r"\s*Which motion", last) and ends:
        prev_start = ends[-2] if len(ends) >= 2 else 0
        last = txt[prev_start:]
    return last.strip()


_SENT_END = r"(?<!\bNo)(?<!\bNos)(?<!\bMr)(?<!\bMrs)(?<!\bMs)(?<!\bDr)(?<!\bSt)(?<!\bJr)[.!?][\"”]?\s+(?=[A-Z(\[])"


_H_SEC = [("AYES", "Y"), ("NOES", "N"), ("PRESENT", "P"), ("ABSENT WITH LEAVE", "A"), ("ABSENT", "A")]


def parse_house_journal(data):
    lines = journal_lines(data)
    votes = []
    i = 0
    while i < len(lines):
        if not re.match(r"AYES:\s*\d+", lines[i]["text"]):
            i += 1
            continue
        start = i
        motion = _paragraph_before(lines, i)
        groups = {}
        totals = {}
        cur = None
        j = i
        while j < len(lines):
            s = lines[j]["text"]
            m = re.match(r"(AYES|NOES|PRESENT|ABSENT WITH LEAVE|ABSENT|VACANCIES):\s*(\d+)\s*$", s)
            if m:
                if m.group(1) == "VACANCIES":
                    j += 1
                    break
                cur = dict(_H_SEC)[m.group(1)] if m.group(1) in dict(_H_SEC) else None
                totals[cur] = totals.get(cur, 0) + int(m.group(2))
                groups.setdefault(cur, [])
                j += 1
                continue
            if cur is None:
                break
            # names are separated by 2+ spaces in layout text; single spaces inside multi-word names
            groups[cur].extend([x.strip() for x in re.split(r"\s{2,}", lines[j]["cols"]) if x.strip()])
            j += 1
            # stop if we've passed vacancies or a narrative starts (lowercase sentence)
            if j < len(lines) and re.match(r"[a-z(]", lines[j]["text"]) and not re.match(r"(AYES|NOES|PRESENT|ABSENT)", lines[j]["text"]):
                # could be continuation? names are capitalized
                break
        mv = {}
        for k, names in groups.items():
            for n in names:
                mv.setdefault(n, k)
        label, kind = classify_motion(motion)
        votes.append({
            "motion_text": motion, "motion": label, "kind": kind,
            "bills": bill_ids(motion),
            "totals": totals, "votes": mv,
            "pdf_page": lines[start]["pdf_page"], "journal_page": lines[start]["printed"],
        })
        i = j
    return votes


# ---------------------------------------------------------------- Senate journals
def _sen_tokens(cols):
    """Split a Senate name list on 2+ spaces; drop the trailing "—30" count."""
    out = []
    for part in re.split(r"\s{2,}", (cols or "").strip()):
        part = part.replace("\u2019", "'").strip()
        part = re.sub(r"\s*[—–-]\s*\d+\s*$", "", part).strip(" ,")
        if part and part.lower() != "none":
            out.append(part)
    return out


_S_SEC = [("Absent with leave", "A"), ("Absent", "A"), ("YEAS", "Y"), ("NAYS", "N"), ("Present", "P")]


def _sen_section(text):
    for lab, k in _S_SEC:
        m = re.match(re.escape(lab) + r"\s*[—–-]\s*(?:Senators?\s*)?(?:[—–-]\s*)?(.*)$", text)
        if m and (lab != "Absent" or not text.startswith("Absent with leave")):
            return lab, k, (m.group(1) or "")
    return None


def parse_senate_journal(data):
    lines = journal_lines(data)
    votes = []
    i = 0
    while i < len(lines):
        if not re.match(r"YEAS\s*[—–-]", lines[i]["text"]):
            i += 1
            continue
        start = i
        motion = _paragraph_before(lines, i, max_lines=14)
        groups = {}
        totals = {}
        sec_counts = {}
        sec_start = None
        cur = None
        j = i
        while j < len(lines):
            s = lines[j]["text"]
            if re.match(r"Vacancies\s*[—–-]", s):
                j += 1
                break
            sec = _sen_section(s)
            if sec:
                lab, k, rest = sec
                cur = k
                sec_start = j
                groups.setdefault(k, [])
                m = re.search(r"[—–-]\s*(\d+)\s*$", s)
                sec_counts[(j, k)] = int(m.group(1)) if m else (0 if re.search(r"[—–-]\s*None\s*$", s) else None)
                if rest and not re.fullmatch(r"(None|\d+)", rest.strip()):
                    # names on the header line: use cols form, strip the label
                    cols = re.sub(r"^\s*" + re.escape(lab) + r"\s*[—–-]\s*Senators?\s*", "", lines[j]["cols"])
                    groups[k].extend(_sen_tokens(cols))
                j += 1
                continue
            if cur is None:
                break
            # stop at narrative text (lowercase start) — name lists are capitalized
            if re.match(r"[a-z(\[]", s):
                break
            m = re.search(r"[—–-]\s*(\d+)\s*$", s)
            if m and sec_counts.get((sec_start, cur)) is None:
                sec_counts[(sec_start, cur)] = int(m.group(1))
            groups[cur].extend(_sen_tokens(lines[j]["cols"]))
            j += 1
        for (sj, k), c in sec_counts.items():
            if c is not None:
                totals[k] = totals.get(k, 0) + c
        mv = {}
        for k, names in groups.items():
            for n in names:
                mv.setdefault(n, k)
        label, kind = classify_motion(motion)
        bills = bill_ids(motion)
        if not bills or label in ("Emergency clause",) or "conference committee report" in motion.lower():
            bills = bills or _nearest_bills_before(lines, start)
        votes.append({
            "motion_text": motion, "motion": label, "kind": kind, "bills": bills,
            "totals": totals, "votes": mv,
            "pdf_page": lines[start]["pdf_page"], "journal_page": lines[start]["printed"],
        })
        i = max(j, i + 1)
    return votes


def _nearest_bills_before(lines, i, n=45, far=900):
    """Bill a vote belongs to when its motion sentence names none (e.g. "SA 2 was adopted"):
    the nearest line before it where a senator takes the bill up or offers a substitute."""
    best = None
    for j in range(i - 1, max(-1, i - far), -1):
        t = lines[j]["text"]
        b = bill_ids(t)
        if not b:
            continue
        if best is None:
            best = b
        if re.search(r"moved that|offered|taken up|called from", t, re.I):
            return b
    return best or []


# ---------------------------------------------------------------- stage / motion labels
_HA_LINE = re.compile(r"^\*?\s*[HS]?A\s*\d+(\s*,?\s*(and\s+)?\*?[HS]?A\s*\d+)*\s*(,\s*A\.A\.)?$", re.I)
_LR = re.compile(r"^\d{4}[HS]\d*\.\d+[A-Z]?$", re.I)


def _stage_from_calendar(cal):
    c = (cal or "").upper()
    if "CONFERENCE" in c:
        return "Conference committee report"
    if "SENATE AMEND" in c:
        return "Senate amendments"
    if "PERFECTION" in c:
        return "Perfection"
    if "THIRD READING" in c or "3RD READ" in c or "REQUEST MESSAGE" in c:
        return "Third reading"
    if "RESOLUTION" in c:
        return "Adoption"
    return ""


def house_rc_label(rc):
    """Label one House roll call from its own PDF header.
    Returns dict(motion, kind, bills, version, subject, sponsor, amendment, motion_text)."""
    hdr = list(rc.get("header") or [])
    cal = rc.get("calendar") or ""
    if hdr and cal and hdr[0].strip().upper() == cal.strip().upper():
        hdr = hdr[1:]
    joined = " ".join(hdr)
    up = joined.upper()
    version = ""
    sponsor = ""
    subject = ""
    amend = ""
    motion_lines = []
    body = []
    for h in hdr:
        hs = h.strip()
        if not hs:
            continue
        if _HA_LINE.match(hs):
            amend = re.sub(r"^\*\s*", "", hs).strip()
            continue
        if re.match(r"^\*?(PREVIOUS QUESTION|THAT |MOTION\b)", hs, re.I) and not V_is_bill_line(hs):
            motion_lines.append(hs.lstrip("*").strip())
            continue
        body.append(hs)
    for h in body:
        if not version and bill_ids(h) and not re.match(r"^\*?APPROVAL", h, re.I):
            version = h.lstrip("*").strip()
        elif re.fullmatch(r".+\(\d{1,3}\)", h) and not sponsor:
            sponsor = h
        elif _LR.match(h):
            pass
        elif h.upper() in ("QUORUM", "PQ", "APPROVE JOURNAL", "RULE SUSPENSION", "RECONSIDER", "QUORUM CALL"):
            pass
        elif not subject and not h.startswith("*APPROVAL") and not motion_lines:
            subject = h
    keyword = body[0].upper() if body and not bill_ids(body[0]) else ""
    mtext = " ".join(motion_lines)
    bills = bill_ids(version) if version else []
    out = {"version": version, "sponsor": sponsor, "subject": subject, "amendment": amend,
           "motion_text": mtext, "bills": bills}
    ml = mtext.lower()
    if keyword.startswith("APPROVE JOURNAL"):
        out.update(motion="Journal approval", kind="procedural"); return out
    if keyword.startswith("QUORUM"):
        out.update(motion="Quorum call", kind="procedural"); return out
    if keyword == "PQ" or ml == "previous question" or (not bills and "previous question" in up.lower()):
        out.update(motion="Previous question", kind="procedural"); return out
    if keyword.startswith("RULE SUSPENSION"):
        out.update(motion="Rule suspension", kind="procedural"); return out
    if "previous question" in ml and bills:
        # PQ on a bill: still procedural, but keep the bill for context
        out.update(motion="Previous question", kind="procedural"); return out
    if "reconsider" in ml or keyword.startswith("RECONSIDER") or re.search(r"THAT THE VOTE BY WHICH|BE RECONSIDERED", up):
        if not bills:
            bills = bill_ids(mtext)
        out.update(motion="Reconsideration", kind="bill", bills=bills); return out
    if re.search(r"be recommitted|be committed|be referred", ml):
        out.update(motion="Motion to recommit / refer", kind="bill"); return out
    if amend:
        out.update(motion="Amendment", kind="bill"); return out
    st = _stage_from_calendar(cal)
    if "refuse to adopt" in ml or "further conference" in ml:
        out.update(motion="Conference committee report", kind="bill"); return out
    if st == "Senate amendments":
        out.update(motion="Senate amendments", kind="bill"); return out
    if st:
        out.update(motion=st, kind="bill"); return out
    out.update(motion="Recorded vote", kind="unknown")
    return out


def V_is_bill_line(h):
    return bool(bill_ids(h)) and not re.search(r"previous question|that ", h, re.I)


# ---------------------------------------------------------------- refine House labels with the journal
def refine_house_label(lab, jv):
    """Use the House journal's sentence to tell adoption from final passage, and to spot
    emergency-clause votes, which the roll-call header lists under the bill's calendar."""
    if not jv:
        return lab
    m = (jv.get("motion_text") or "").lower()
    out = dict(lab)
    if out["kind"] == "procedural":
        return out
    if "emergency clause" in m:
        out["motion"] = "Emergency clause"
    elif "truly agreed" in m or "finally passed" in m:
        out["motion"] = "Final passage"
    elif out["motion"] == "Conference committee report" and re.search(r"third time|third read", m):
        out["motion"] = "Third reading (conference version)"
    elif out["motion"] == "Senate amendments" and re.search(r"adopted|concur", m):
        out["motion"] = "Senate changes adopted"
    if not out.get("bills"):
        out["bills"] = jv.get("bills") or []
    return out


def align_house_day(journal_votes, rollcalls):
    """Pair each roll-call PDF of a day with its journal vote by order and printed totals.
    Returns list of (rc, journal_vote or None)."""
    out = []
    p = 0
    jv = journal_votes or []
    for rc in rollcalls:
        t = {k: rc["totals"].get(k) or 0 for k in "YNPA"}
        hit = None
        for q in range(p, min(len(jv), p + 4)):
            tj = {k: jv[q]["totals"].get(k) or 0 for k in "YNPA"}
            if tj == t:
                hit = q
                break
        if hit is not None:
            out.append((rc, jv[hit]))
            p = hit + 1
        else:
            out.append((rc, None))
    return out


# ---------------------------------------------------------------- members and name matching
def _key(s):
    s = (s or "").replace("\u2019", "'").upper()
    return re.sub(r"[^A-Z]", "", s)


def _title(s):
    s = (s or "").strip()
    if s != s.upper():
        return s
    return " ".join(w[:1] + w[1:].lower() if not w.startswith("MC") else "Mc" + w[2:3] + w[3:].lower() for w in s.split())


def member_id(chamber, district, last):
    return f"{chamber[0]}{int(district or 0):03d}-{_key(last).lower() or 'x'}"


class Matcher:
    """Map names printed in roll calls / journals to members.
    House roll calls print "SMITH 46" for shared last names, truncate long names
    ("FOUNTAIN HENDERS"), drop spaces ("VANSCHOIACK") and print "MR SPEAKER" for the Speaker.
    Senate journals print "Brown (16)" for shared last names and use curly apostrophes."""

    def __init__(self, members, chamber):
        self.chamber = chamber
        self.ms = [m for m in members if m["chamber"] == chamber]
        self.by_last = {}
        for m in self.ms:
            self.by_last.setdefault(_key(m["last"]), []).append(m)
            bare = _key(re.sub(r"\s+(?:Jr\.?|Sr\.?|II|III|IV|V)$", "", m["last"].strip(), flags=re.I))
            if bare != _key(m["last"]):
                self.by_last.setdefault(bare, []).append(m)
        self.speaker = None

    def find(self, raw):
        s = _norm_dist((raw or "").replace("\u2019", "'").strip())
        if re.fullmatch(r"(?i)mr\.?\s*speaker|madam\s*speaker", s):
            return self.speaker
        m = re.fullmatch(r"(.+?)\s*\(?\s*(\d{1,3})\s*\)?", s)
        dist = None
        if m:
            s, dist = m.group(1), int(m.group(2))
        k = _key(s)
        if not k:
            return None
        cands = self.by_last.get(k, [])
        if dist is not None:
            c = [x for x in cands if int(x["district"] or 0) == dist]
            if len(c) == 1:
                return c[0]
            c = [x for x in self.ms if int(x["district"] or 0) == dist and _key(x["last"]).startswith(k[:6])]
            return c[0] if len(c) == 1 else None
        if not cands and " " in s.strip():
            # two-word last names printed in full ("Thompson Rehder" for Holly Thompson Rehder)
            cands = [x for x in self.ms if _key(x.get("first", "") + x["last"]).endswith(k) and _key(x["last"]) and k.endswith(_key(x["last"]))]
        cur = [x for x in cands if x.get("current", True)]
        if len(cands) == 1:
            return cands[0]
        if len(cur) == 1:
            return cur[0]
        if not cands and len(k) >= 8:  # truncated long name
            c = [x for x in self.ms if _key(x["last"]).startswith(k)]
            if len(c) == 1:
                return c[0]
        return None


def house_roster(year, session, log=None):
    """Members of the House from {code}-MemberList.xml (vacant districts skipped)."""
    import xml.etree.ElementTree as ET
    base = "https://documents.house.mo.gov/xml"
    code = house_code(year, session)
    try:
        root = ET.fromstring(get(f"{base}/{code}-MemberList.xml").encode("utf-8"))
    except Exception as e:
        if log:
            log("vote_members_house", False, str(e))
        return []
    links = [x.findtext("RepresentativeXMLLink") for x in root.iter("RepresentativeXML")]

    def one(u):
        try:
            r = ET.fromstring(get(u).encode("utf-8"))
        except Exception:
            return None
        info = r.find(".//RepresentativeInfo")
        if info is None:
            return None
        last = (info.findtext("LastName") or "").strip()
        if not last:
            return None
        d = int(info.findtext("DistrictNum") or 0)
        return {"chamber": "House", "last": last, "first": (info.findtext("FirstName") or "").strip(),
                "district": str(d), "party": _party(info.findtext("Party"))}
    out = [m for m in pmap(one, [u for u in links if u], 6) if m]
    return out


def _party(p):
    p = (p or "").strip().lower()
    return "R" if p.startswith("rep") else "D" if p.startswith("dem") else "I" if p.startswith("ind") else ""


def senate_roster(log=None, known=None):
    """Senators from https://www.senate.mo.gov/Senators/ (name and district on the list page,
    party from each member page; parties already known from the last run are reused)."""
    from . import senate as sen
    try:
        s = get("https://www.senate.mo.gov/Senators/")
    except Exception as e:
        if log:
            log("vote_members_senate", False, str(e))
        return []
    known = known or {}
    out = []
    for mid, name, dist in re.findall(
            r'Senators/Member\?id=(\d+)"[^>]*aria-label="View Senator ([^"]+?) details page".*?District\s*(\d+)', s, re.S):
        name = " ".join(name.split())
        parts = name.split()
        out.append({"chamber": "Senate", "first": " ".join(parts[:-1]), "last": parts[-1],
                    "district": str(int(dist)), "party": "", "mid": mid})

    def one(m):
        k = member_id("Senate", m["district"], m["last"])
        if known.get(k):
            m["party"] = known[k]
            return m
        try:
            m["party"] = _party(sen.senator(m["mid"]).get("party"))
        except Exception:
            pass
        return m
    return pmap(one, out, 4)


def build_members(house, senate_, sponsors=None):
    """Current members, each with a stable id. sponsors: [(chamber, full name, district, party)]
    from the bill data, used to fill in former members who appear in journals."""
    out = []
    for m in house + senate_:
        m = dict(m)
        m["name"] = (m.get("first", "") + " " + m["last"]).strip()
        m["id"] = member_id(m["chamber"], m["district"], m["last"])
        m["current"] = True
        m.pop("mid", None)
        out.append(m)
    return out


def _norm_dist(s):
    """"Brown (16th Dist.)" -> "Brown 16" (older Senate journals)."""
    return re.sub(r"\(\s*(\d{1,3})(?:st|nd|rd|th)?\s*Dist\.?\s*\)", r"\1", s or "", flags=re.I).strip()


def add_former(members, chamber, raw, sponsors):
    """A name in a journal that matches no current member (resigned, died, or the seat is now
    vacant). Use the bill sponsor list for full name / district / party when it is unambiguous."""
    s = _norm_dist((raw or "").replace("\u2019", "'").strip())
    m = re.fullmatch(r"(.+?)\s*\(?\s*(\d{1,3})\s*\)?", s)
    dist = m.group(2) if m else ""
    last = m.group(1) if m else s
    k = _key(last)
    cands = [x for x in (sponsors or []) if x[0] == chamber and _key(x[1].split()[-1] if x[1] else "") == k
             and (not dist or int(x[2] or 0) == int(dist))]
    uniq = {(c[1], c[2]) for c in cands}
    if len(uniq) == 1:
        c = cands[0]
        name, dist, party = c[1], c[2], c[3]
        last = name.split()[-1]
    else:
        name, party = _title(last), ""
    mm = {"chamber": chamber, "first": " ".join(name.split()[:-1]), "last": _title(last), "name": name,
          "district": str(int(dist)) if dist else "", "party": party or "", "current": False}
    mm["id"] = member_id(chamber, mm["district"] or 0, last)
    if any(x["id"] == mm["id"] for x in members):
        return next(x for x in members if x["id"] == mm["id"])
    members.append(mm)
    return mm


# ---------------------------------------------------------------- assemble vote records
def senate_journal_date(url, year):
    m = re.search(r"[RV]Day(\d{2})(\d{2})(\d{2})", url, re.I)
    if not m:
        return "", None
    day, mo, dd = int(m.group(1)), int(m.group(2)), int(m.group(3))
    try:
        return f"{int(year):04d}-{mo:02d}-{dd:02d}", day
    except Exception:
        return "", day


def _split_merged(raw, matcher):
    """Two names the PDF text run together ("Brown (26th Dist.) Carter", "Thompson Rehder White")."""
    s = _norm_dist(raw)
    w = s.split()
    for i in range(1, len(w)):
        a, b = matcher.find(" ".join(w[:i])), matcher.find(" ".join(w[i:]))
        if a and b and a is not b:
            return [a, b]
    return None


def _vote_record(chamber, vid, date, lab, totals, names, matcher, members, sponsors, src, journal_url, journal_page, pdf_page, unmatched, jv_text=""):
    votes = {}
    for raw, code in names.items():
        m = matcher.find(raw)
        if m is None:
            if re.search(r"[a-z]{3,}\s+[a-z]{3,}\s+[a-z]{3,}", raw):  # sentence fragment, not a name
                continue
            if re.fullmatch(r"[\d\s.,]+", raw) or re.search(r"\d{4}|\b(?:Monday|Tuesday|Wednesday|Thursday|Friday|Saturday|Sunday)\b", raw):
                continue  # page number or date line, not a name
            parts = _split_merged(raw, matcher)
            if parts:
                for pm in parts:
                    votes[pm["id"]] = code
                continue
            m = add_former(members, chamber, raw, sponsors)
            matcher.ms.append(m)
            matcher.by_last.setdefault(_key(m["last"]), []).append(m)
            unmatched.add(raw)
        votes[m["id"]] = code
    return {"id": vid, "chamber": chamber, "date": date, "bills": lab.get("bills") or [],
            "version": lab.get("version", ""), "motion": lab["motion"], "kind": lab["kind"],
            "amendment": lab.get("amendment", ""), "text": (lab.get("motion_text") or "")[:400],
            "jtext": (jv_text or "")[:600],
            "totals": {k: totals.get(k) or 0 for k in "YNPA"}, "source": src,
            "journal": journal_url + (f"#page={pdf_page}" if journal_url and pdf_page else ""),
            "journal_page": journal_page, "votes": votes}


# Speaker of the House by year, used only when the roster has more than one member never named
# in a roll call (the Speaker votes as "MR SPEAKER"). Past sessions only; current ones detect it.
SPEAKER_HINTS = {2019: "Haahr", 2020: "Haahr", 2021: "Vescovo", 2022: "Vescovo", 2023: "Plocher",
                 2024: "Plocher", 2025: "Patterson", 2026: "Patterson"}


def house_records(year, session, rollcalls, journals, members, sponsors, unmatched):
    """rollcalls: {(day, rc): (parsed, url)}; journals: {day: [journal votes]}."""
    matcher = Matcher(members, "House")
    # the Speaker votes as "MR SPEAKER": the one seated member never named in any roll call
    named = set()
    for (rc, _u) in rollcalls.values():
        for n in rc["votes"]:
            mm = matcher.find(n)
            if mm:
                named.add(mm["id"])
    never = [m for m in matcher.ms if m.get("current") and m["id"] not in named]
    hint = SPEAKER_HINTS.get(int(year))
    if hint and len(never) > 1:
        never = [m for m in never if _key(m["last"]) == _key(hint)] or never
    if any("SPEAKER" in n.upper() for (rc, _u) in rollcalls.values() for n in rc["votes"]) and len(never) == 1:
        matcher.speaker = never[0]
        never[0]["speaker"] = True
    out = []
    days = sorted({d for d, _ in rollcalls})
    for d in days:
        rcs = [rollcalls[k] for k in sorted(rollcalls) if k[0] == d]
        pairs = align_house_day(journals.get(d), [x[0] for x in rcs])
        for (rc, jv), (_rc, url) in zip(pairs, rcs):
            lab = refine_house_label(house_rc_label(rc), jv)
            vid = f"H{year}-{d:03d}-{rc['roll_call']:03d}"
            out.append(_vote_record("House", vid, rc["date"], lab, rc["totals"], rc["votes"], matcher, members,
                                    sponsors, url, house_journal_url(year, session, d) if jv else "",
                                    jv and jv.get("journal_page"), jv and jv.get("pdf_page"), unmatched,
                                    (jv or {}).get("motion_text", "")))
            out[-1]["day"] = d
            out[-1]["roll_call"] = rc["roll_call"]
    return out


def senate_records(year, journals, members, sponsors, unmatched):
    """journals: [(url, [journal votes])] in day order."""
    matcher = Matcher(members, "Senate")
    out = []
    for url, vs in journals:
        date, day = senate_journal_date(url, year)
        for i, v in enumerate(vs):
            lab = {"motion": v["motion"], "kind": v["kind"], "bills": v["bills"], "motion_text": v["motion_text"]}
            if lab["motion"] == "Third reading" and re.search(r"\bHCS for S[BJR]|\bSCS for HCS|for HCS for", v["motion_text"]) is None:
                pass
            vid = f"S{year}-{(day or 0):03d}{'V' if re.search(r'VDay', url, re.I) else ''}-{i + 1:03d}"
            rec = _vote_record("Senate", vid, date, lab, v["totals"], v["votes"], matcher, members, sponsors,
                               url, url, v.get("journal_page"), v.get("pdf_page"), unmatched)
            rec["day"] = day
            out.append(rec)
    return out


# ---------------------------------------------------------------- output file (carried forward between runs)
SCORED_BY_DEFAULT = ["Perfection", "Third reading", "Third reading (conference version)", "Final passage",
                     "Conference committee report", "Senate changes adopted", "Senate amendments", "Adoption",
                     "Veto override"]


def encode(members, records, year, session, sources, generated, processed):
    """Compact JSON for the page: one string per vote, one character per member
    (Y yes, N no, P present, A absent, "." not on that roll call)."""
    idx = {m["id"]: i for i, m in enumerate(members)}
    out = []
    for r in records:
        s = ["."] * len(members)
        for mid, code in r["votes"].items():
            if mid in idx:
                s[idx[mid]] = code
        rr = {k: v for k, v in r.items() if k != "votes" and v not in (None, "", [])}
        rr["r"] = "".join(s)
        out.append(rr)
    return {"session_year": year, "session_code": session, "generated": generated,
            "scored_by_default": SCORED_BY_DEFAULT,
            "members": [{k: m[k] for k in ("id", "chamber", "name", "last", "district", "party", "current", "speaker") if k in m}
                        for m in members],
            "votes": out, "sources": sources, "processed": processed}


def decode(data):
    """Inverse of encode -> (members, records)."""
    members = [dict(m) for m in (data or {}).get("members", [])]
    recs = []
    for r in (data or {}).get("votes", []):
        rr = {k: v for k, v in r.items() if k != "r"}
        rr["votes"] = {members[i]["id"]: c for i, c in enumerate(r.get("r", "")) if c != "." and i < len(members)}
        rr.setdefault("bills", [])
        recs.append(rr)
    return members, recs


def _house_rollcalls_for_day(year, session, day, max_rc=150, misses=3):
    """Probe a day's roll-call PDFs: 001, 002, ... until `misses` numbers in a row are missing.
    (File numbers sometimes skip one, and a missing file returns an HTML error page.)"""
    found = {}
    n, miss = 1, 0
    while n <= max_rc and miss < misses:
        url = house_rollcall_url(year, session, day, n)
        b = _fetch_pdf(url)
        if b:
            miss = 0
            rc = parse_house_rollcall(b)
            if rc["day"] == day and rc["roll_call"] is not None:
                found.setdefault((day, rc["roll_call"]), (rc, url))
        else:
            miss += 1
        n += 1
    return found


def senate_journal_list(year):
    """[(url)] of daily Senate journals for the year, in day order (regular then veto session)."""
    try:
        s = get(f"{SENATE}/journallist/?SelectedYear={year}")
    except Exception:
        return None
    yy = str(year)[2:]
    urls = []
    for u in re.findall(r'href="([^"]*/%sinfo/Journals/[^"]+\.pdf)"' % yy, s, re.I):
        if u.startswith("/"):
            u = SENATE + u
        if u not in urls:
            urls.append(u)

    def key(u):
        f = u.rsplit("/", 1)[-1]
        m = re.match(r"([RV])Day(\d{2})(\d{4})?", f, re.I)
        if not m:
            return (2, 0, f)
        return (0 if m.group(1).upper() == "R" else 1, int(m.group(2)), f)
    urls.sort(key=key)
    # "RDay21.pdf" style duplicates of a dated file for the same day: keep the dated one
    dated = {key(u)[:2] for u in urls if re.search(r"[RV]Day\d{6}", u, re.I)}
    return [u for u in urls if re.search(r"[RV]Day\d{6}", u, re.I) or key(u)[:2] not in dated]


def update(year, session, data_dir, log, house_members=None, sponsors=None, refresh_last=2,
           senate_members=None, filename="votes.json"):
    """Refresh data/votes.json. Re-reads only new journal days plus the last `refresh_last` days
    (journals are sometimes reposted with corrections), and keeps everything else from the last run.
    Past sessions (fetcher/history.py) pass that year's rosters in senate_members / house_members
    and write to their own file name."""
    path = os.path.join(data_dir, filename)
    prev = None
    try:
        prev = json.load(open(path))
    except Exception:
        prev = None
    if prev and prev.get("session_year") != year:
        prev = None  # new session: start over
    members_prev, recs_prev = decode(prev) if prev else ([], [])
    processed = (prev or {}).get("processed") or {"house": {}, "senate": {}}
    known_party = {m["id"]: m.get("party") for m in members_prev if m.get("party")}

    # ---- members
    hm = []
    if house_members:
        for d, m in house_members.items():
            if m.get("last"):
                hm.append({"chamber": "House", "last": m["last"], "first": m.get("first", ""),
                           "district": str(int(d)), "party": _party(m.get("party"))})
    else:
        hm = house_roster(year, session, log)
    sm = list(senate_members) if senate_members is not None else senate_roster(log, known_party)
    if not hm or not sm:
        # keep last run's roster for a chamber whose site was down
        hm = hm or [m for m in members_prev if m["chamber"] == "House" and m.get("current")]
        sm = sm or [m for m in members_prev if m["chamber"] == "Senate" and m.get("current")]
    members = build_members(hm, sm, sponsors)
    for m in members:
        if not m.get("party"):
            m["party"] = known_party.get(m["id"], "")
            if not m["party"]:
                c = {x[3] for x in (sponsors or []) if x[0] == m["chamber"] and x[3] and
                     _key(x[1].split()[-1] if x[1] else "") == _key(m["last"]) and str(int(x[2] or 0)) == m["district"]}
                if len(c) == 1:
                    m["party"] = c.pop()
    # former members from the last run stay (their votes are still in the record)
    ids = {m["id"] for m in members}
    for m in members_prev:
        if m["id"] not in ids and not m.get("current"):
            members.append(dict(m)); ids.add(m["id"])
    for m in members_prev:
        if m["id"] not in ids:
            mm = dict(m); mm["current"] = False
            members.append(mm); ids.add(mm["id"])

    unmatched = set()
    # ---- House
    hrec_prev = [r for r in recs_prev if r["chamber"] == "House"]
    house_ok = True
    days = house_journal_days(year, session)
    if days is None:
        days = {}
    done = {int(k): v for k, v in (processed.get("house") or {}).items()}
    jdays = sorted(days)
    last = max(jdays + list(done) + [0])
    want = [d for d in jdays if d not in done] + jdays[-refresh_last:] + [last + 1]
    want = sorted(set(d for d in want if d > 0))
    new_rc, new_j = {}, {}
    for d in want:
        rcs = _house_rollcalls_for_day(year, session, d)
        if not rcs and d not in days:
            continue
        new_rc.update(rcs)
        if d in days:
            b = _fetch_pdf(days[d])
            if b:
                try:
                    new_j[d] = parse_house_journal(b)
                except Exception as e:
                    log("house_journal_parse", False, f"day {d}: {e}")
        done[d] = {"rollcalls": len(rcs), "journal": d in new_j}
    redo = {d for d, _ in new_rc}
    hrecs = [r for r in hrec_prev if r.get("day") not in redo]
    if new_rc:
        hrecs += house_records(year, session, new_rc, new_j, members, sponsors, unmatched)
    hrecs.sort(key=lambda r: (r.get("day") or 0, r.get("roll_call") or 0))
    # ---- Senate
    srec_prev = [r for r in recs_prev if r["chamber"] == "Senate"]
    urls = senate_journal_list(year)
    sdone = dict(processed.get("senate") or {})
    if urls is None:
        log("senate_votes", False, "Senate journal list unavailable; kept last run's votes")
        urls = []
    swant = [u for u in urls if u not in sdone] + urls[-refresh_last:]
    sj = []
    for u in urls:
        if u not in swant:
            continue
        b = _fetch_pdf(u)
        if not b:
            continue
        try:
            sj.append((u, parse_senate_journal(b)))
            sdone[u] = 1
        except Exception as e:
            log("senate_journal_parse", False, f"{u}: {e}")
    sredo = {u for u, _ in sj}
    srecs = [r for r in srec_prev if (r.get("source") or "") not in sredo]
    srecs += senate_records(year, sj, members, sponsors, unmatched)
    order = {u: i for i, u in enumerate(urls)}
    srecs.sort(key=lambda r: (order.get(r.get("source"), 9999), r["id"]))
    recs = hrecs + srecs
    n_h, n_s = len(hrecs), len(srecs)
    log("votes_house", house_ok, f"{n_h} House roll calls ({len(new_rc)} read this run, {len(days)} journal days posted)")
    log("votes_senate", True, f"{n_s} Senate roll calls ({sum(len(v) for _, v in sj)} read this run, {len(urls)} journals posted)")
    if unmatched:
        log("votes_names", True, "names not on the current roster (listed as former members): " + ", ".join(sorted(unmatched)))
    nH = sum(1 for m in members if m["chamber"] == "House" and m.get("current"))
    nS = sum(1 for m in members if m["chamber"] == "Senate" and m.get("current"))
    log("vote_members", bool(nH and nS), f"{nH} representatives and {nS} senators on the official rosters")
    out = encode(members, recs, year, session, [], datetime.utcnow().replace(microsecond=0).isoformat() + "Z",
                 {"house": {str(k): v for k, v in done.items()}, "senate": sdone})
    tmp = path + ".tmp"
    json.dump(out, open(tmp, "w"), separators=(",", ":"))
    os.replace(tmp, path)
    return out
