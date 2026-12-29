"""Upcoming committee hearings from the official schedule pages.
House: house.mo.gov/HearingsTimeOrder.aspx   Senate: senate.mo.gov/HearingsSchedule/hrings.htm
Both pages only list current/future hearings (empty between sessions)."""
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime
from bs4 import BeautifulSoup
from . import house
from .http import get

HOUSE_URL = "https://house.mo.gov/HearingsTimeOrder.aspx"
SENATE_URL = "https://www.senate.mo.gov/HearingsSchedule/hrings.htm"
BILL_RE = re.compile(r"\b(HJR|HCR|HB|SJR|SCR|SB)\s*0*(\d+)\b")


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _date(s, year_hint):
    s = _clean(s).replace(".", "")
    s = re.sub(r"\s*-\s*(Upcoming|Adjourned|Cancelled|In Progress|Recess).*$", "", s, flags=re.I)
    for fmt in ("%A, %B %d, %Y", "%B %d, %Y", "%A, %B %d", "%B %d", "%m/%d/%Y"):
        try:
            d = datetime.strptime(s, fmt)
            if "%Y" not in fmt:
                d = d.replace(year=year_hint)
            return d.date().isoformat()
        except ValueError:
            pass
    return ""


def parse_house(html, year_hint):
    soup = BeautifulSoup(html, "lxml")
    out = []
    for tbl in soup.find_all("table", id="cmtGroup"):
        rows = {}
        for tr in tbl.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) >= 2 and tds[0].get_text(strip=True).endswith(":"):
                rows[tds[0].get_text(strip=True)[:-1].lower()] = _clean(tds[1].get_text(" "))
        if "committee" not in rows:
            continue
        h = {"chamber": "House", "committee": rows.get("committee", ""), "date": _date(rows.get("date", ""), year_hint),
             "date_raw": rows.get("date", ""), "time": rows.get("time", ""), "room": rows.get("location", ""),
             "note": rows.get("note", "")[:400], "status": "", "bills": [], "source": HOUSE_URL}
        st = re.search(r"-\s*(Upcoming|Adjourned|Cancelled|In Progress|Recess)", rows.get("date", ""), re.I)
        if st:
            h["status"] = st.group(1)
        # bill list table follows the header table
        nxt = tbl.find_next_sibling("table")
        if nxt is not None and nxt.get("id") == "cmtGroup" and "Committee:" not in nxt.get_text():
            exec_mode = False
            for el in nxt.find_all(["a", "i"]):
                if el.name == "i" and "Executive Session" in el.get_text():
                    exec_mode = True
                if el.name == "a" and "Bill.aspx" in (el.get("href") or ""):
                    m = BILL_RE.search(el.get_text(" "))
                    if m:
                        h["bills"].append({"id": f"{m.group(1)}{m.group(2)}", "exec": exec_mode})
        out.append(h)
    return out


def parse_senate(html, year_hint):
    soup = BeautifulSoup(html, "lxml")
    out = []
    cur = None
    for tbl in soup.find_all("table"):
        txt = _clean(tbl.get_text(" "))
        if txt.startswith("Committee:"):
            cur = {"chamber": "Senate", "committee": re.sub(r"^Committee:\s*", "", txt), "date": "", "date_raw": "",
                   "time": "", "room": "", "note": "", "status": "", "bills": [], "source": SENATE_URL}
            cur["committee"] = re.sub(r",\s*(Senator|Rep\.|Representative)\s.*$", "", cur["committee"])
            out.append(cur)
            continue
        if cur is None:
            continue
        m = re.search(r"Date:\s*(.+?)\s*Time:\s*(.+?)\s*Room:\s*(.+)$", txt)
        if m:
            cur["date_raw"], cur["time"], cur["room"] = m.group(1), m.group(2), m.group(3)
            cur["date"] = _date(m.group(1), year_hint)
            continue
        for a in tbl.find_all("a"):
            mm = BILL_RE.search(a.get_text(" "))
            if mm:
                bid = f"{mm.group(1)}{mm.group(2)}"
                if all(b["id"] != bid for b in cur["bills"]):
                    cur["bills"].append({"id": bid, "exec": False})
        if not tbl.find_all("a") and txt and not cur["note"]:
            cur["note"] = txt[:400]
    for h in out:
        if re.search(r"cancel", h["note"] + h["committee"], re.I):
            h["status"] = "Cancelled"
    return out


def parse_house_xml(xml, year_hint):
    """Official UpcomingHearingList XML (documents.house.mo.gov), published by the House for automated downloads."""
    x = (xml or "").lstrip("\ufeff \r\n\t")
    x = re.sub(r"&(?!amp;|lt;|gt;|quot;|apos;|#)", "&amp;", x)
    try:
        root = ET.fromstring(x)
    except ET.ParseError as e:
        raise RuntimeError("House upcoming-hearings XML returned an unexpected page") from e
    if root.tag != "ROOT":
        raise RuntimeError("House upcoming-hearings XML returned an unexpected page")

    def val(el, key):
        e = el.find(key)
        return _clean(e.text) if e is not None and e.text else ""

    out = []
    for el in root.iter("HearingInfo"):
        raw_date = val(el, "HearingDate")
        d = _date(raw_date, year_hint)
        if not d:
            m = re.match(r"(\d{4}-\d{2}-\d{2})", raw_date)
            if m:
                d = m.group(1)
        status = val(el, "HearingProgress")
        cancel_text = " ".join(val(el, k) for k in ("HearingStatus", "Comments", "CommitteeName"))
        if "cancel" in cancel_text.lower():
            status = "Cancelled"
        time = val(el, "HearingTime")
        tm = re.fullmatch(r"(\d{1,2}:\d{2})\s*([AP]M)", time, re.I)
        if tm:
            time = tm.group(1) + " " + tm.group(2).upper()
        bills = []
        for b in el.iter("HearingBill"):
            bt, bn = val(b, "BillType").upper(), val(b, "BillNumber")
            if bt in ("HJR", "HCR", "HB", "SJR", "SCR", "SB") and bn.isdigit():
                bid = f"{bt}{int(bn)}"
            else:
                m = BILL_RE.search(val(b, "CurrentBillString"))
                if not m:
                    continue
                bid = f"{m.group(1)}{m.group(2)}"
            ex = val(b, "ExecutiveSession").lower() == "true" and val(b, "PublicHearing").lower() != "true"
            if all(y["id"] != bid for y in bills):
                bills.append({"id": bid, "exec": ex})
        out.append({"chamber": "House", "committee": val(el, "CommitteeName"), "date": d,
                    "date_raw": raw_date, "time": time, "room": val(el, "HearingLocation"),
                    "note": val(el, "Comments")[:400], "status": status, "bills": bills, "source": HOUSE_URL})
    return out


def checked_house(html, year_hint):
    hs = parse_house(html, year_hint)
    if not hs:
        # No hearings is normal before and between sessions. The House also serves some
        # error pages with HTTP 200; those must fall through to another source.
        soup = BeautifulSoup(html or "", "lxml")
        title = _clean(soup.title.get_text(" ")) if soup.title else ""
        if "hearings time order" not in title.lower():
            raise RuntimeError("House hearings page returned an unexpected page")
    return hs


def fetch(year_hint, log, year=None, session="R"):
    out = []
    # house.mo.gov sometimes answers 403 to cloud (GitHub Actions) addresses; try the www host too,
    # then the official XML export provided by the House for automated downloads.
    house_urls = [HOUSE_URL, HOUSE_URL.replace("https://house.mo.gov", "https://www.house.mo.gov")]
    xml_url = f"https://documents.house.mo.gov/xml/{house.code(year or year_hint, session)}-UpcomingHearingList.xml"
    house_urls.append(xml_url)
    for name, urls in (("house_hearings", house_urls), ("senate_hearings", [SENATE_URL])):
        errs = []
        for url in urls:
            try:
                html = get(url)
                if url == xml_url:
                    hs = parse_house_xml(html, year_hint)
                elif name == "house_hearings":
                    hs = checked_house(html, year_hint)
                else:
                    hs = parse_senate(html, year_hint)
                out += hs
                if name == "house_hearings":
                    detail = f"{len(hs)} hearings listed" if hs else "No House hearings scheduled yet"
                    if url == xml_url:
                        detail += " (from the official House hearings XML; the House schedule pages were unavailable)"
                    log(name, True, detail)
                else:
                    log(name, True, f"{len(hs)} hearings listed")
                break
            except Exception as e:
                msg = str(e)
                errs.append(msg if url in msg else f"{url}: {msg}")
        else:
            note = " (House hearings are still shown from each bill's next-hearing field)" if name == "house_hearings" else ""
            log(name, False, "; ".join(errs) + note)
    return out
