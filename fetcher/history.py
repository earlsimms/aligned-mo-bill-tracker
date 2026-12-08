"""Past sessions, fetched once and committed to history/ (used by the Predicted votes model).

    python -m fetcher.history 2021 2022 2023 2024 2025

For each regular session it writes
  history/votes-YYYY.json  same compact format as site/data/votes.json (House roll-call PDFs and
                           House journals from documents.house.mo.gov, Senate journals from senate.mo.gov)
  history/bills-YYYY.json  {bill id: {title, sponsor, sponsor_chamber, topics}} for every bill, from the
                           House bill list (house.mo.gov/BillList.aspx), the Senate bill list and the
                           Senate topical index (senate.mo.gov/BillTracking).
Rosters for past years: House from house.mo.gov/MemberGridCluster.aspx?year=YYYY (name, district, party);
Senate from that year's Senate bill sponsors and their member pages (name, district, party).
Only official house.mo.gov / senate.mo.gov sources are used."""
import html as H
import json
import os
import re
import sys

from .http import get, pmap
from . import votes as V
from . import senate as SEN

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST = os.path.join(ROOT, "history")


def _clean(s):
    return re.sub(r"\s+", " ", H.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


def house_roster_past(year):
    s = get(f"https://house.mo.gov/MemberGridCluster.aspx?year={year}&code=R", timeout=60)
    out = {}
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", s, re.S):
        tds = [_clean(x) for x in re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)]
        if tds and tds[0] == "" and len(tds) >= 5:
            tds = tds[1:]  # leading photo column
        if len(tds) >= 4 and re.fullmatch(r"\d{1,3}", tds[2] or ""):
            last, first, dist, party = tds[0], tds[1], str(int(tds[2])), tds[3]
            if not last or last.lower() == "vacant":
                continue
            out[dist] = {"last": last, "first": first, "party": {"R": "Republican", "D": "Democrat"}.get(party, party)}
    return out


def house_bill_list_past(year):
    s = get(f"https://house.mo.gov/BillList.aspx?year={year}&code=R", timeout=120)
    out = {}
    rows = re.findall(r'<tr class="(reportbillinfo|reportlongtitle)">(.*?)</tr>', s, re.S)
    cur = None
    for cls, row in rows:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", row, re.S)
        if cls == "reportbillinfo":
            bid = _clean(tds[0]) if tds else ""
            if not re.fullmatch(r"H[A-Z]*\d+", bid):
                cur = None
                continue
            sp = re.search(r"district=(\d+)", tds[1]) if len(tds) > 1 else None
            cur = out.setdefault(bid, {"sponsor": _clean(tds[1]) if len(tds) > 1 else "",
                                       "sponsor_district": sp.group(1).lstrip("0") if sp else "",
                                       "sponsor_chamber": "House", "bill_string": _clean(tds[3]) if len(tds) > 3 else ""})
        elif cur is not None and tds:
            t = _clean(" ".join(tds))
            t = re.sub(r"^\d{4}[HS]\.\d+[A-Z]?\s*-\s*", "", t)
            cur["title"] = "" if t.upper() == "NO TITLE" else t
            cur = None
    return out


def senate_bills_past(year):
    lst = SEN.bill_list(year, "R", {"SB", "SJR", "SCR", "SR"}, lambda *a: None)
    return lst


def topics_past(year):
    return SEN.keywords(year, "R", lambda *a: None)


def senate_roster_past(year, sbills):
    mids = sorted({b["sponsor_mid"] for b in sbills if b.get("sponsor_mid")})
    info = SEN.senators(mids, lambda *a: None)
    out, seen = [], set()
    for b in sbills:
        mid = b.get("sponsor_mid")
        if not mid or mid in seen or mid not in info:
            continue
        seen.add(mid)
        i = info[mid]
        name = " ".join((i.get("name") or b.get("sponsor_last") or "").split())
        parts = name.split()
        if not parts or not i.get("district"):
            continue
        out.append({"chamber": "Senate", "first": " ".join(parts[:-1]), "last": parts[-1],
                    "district": str(int(i["district"])), "party": V._party(i.get("party"))})
    return out


def fetch_year(year, log=print):
    os.makedirs(HIST, exist_ok=True)
    def lg(k, ok, msg):
        log(f"[{year}] {'OK ' if ok else 'ERR'} {k}: {msg}")
    hr = house_roster_past(year)
    lg("house_roster", bool(hr), f"{len(hr)} representatives")
    hb = house_bill_list_past(year)
    lg("house_bills", bool(hb), f"{len(hb)} House bills")
    sb = senate_bills_past(year)
    lg("senate_bills", bool(sb), f"{len(sb)} Senate bills")
    sr = senate_roster_past(year, sb)
    lg("senate_roster", bool(sr), f"{len(sr)} senators (bill sponsors)")
    tp = topics_past(year)
    lg("topics", bool(tp), f"{len(tp)} bills in the Senate topical index")
    bills = {}
    for bid, b in hb.items():
        bills[bid] = dict(b, topics=tp.get(bid, []))
    srn = {}
    for m in sr:
        srn[V._key(m["last"])] = m
    for b in sb:
        bid = f"{b['type']}{b['number']}"
        m = srn.get(V._key(b.get("sponsor_last", "").split()[-1] if b.get("sponsor_last") else ""))
        bills[bid] = {"title": b.get("title", ""), "sponsor": b.get("sponsor_last", ""),
                      "sponsor_district": m["district"] if m else "", "sponsor_chamber": "Senate",
                      "committee": "", "topics": tp.get(bid, [])}
    json.dump({"session_year": year, "bills": bills}, open(os.path.join(HIST, f"bills-{year}.json"), "w"),
              separators=(",", ":"), sort_keys=True)
    # sponsors tuple list for names that left mid-session: (chamber, full name, district, party)
    sponsors = [("House", f"{m['first']} {m['last']}", d, V._party(m["party"])) for d, m in hr.items()]
    sponsors += [("Senate", f"{m['first']} {m['last']}", m["district"], m["party"]) for m in sr]
    for bid, b in hb.items():
        if b.get("sponsor") and "," in b["sponsor"] and b.get("sponsor_district"):
            last, first = [x.strip() for x in b["sponsor"].split(",", 1)]
            sponsors.append(("House", f"{first} {last}", b["sponsor_district"], ""))
    out = V.update(year, "R", HIST, lg, house_members=hr, sponsors=sponsors, refresh_last=0,
                   senate_members=sr, filename=f"votes-{year}.json")
    return out


def check(year):
    """Compare each roll call's parsed names with the printed totals."""
    d = json.load(open(os.path.join(HIST, f"votes-{year}.json")))
    bad = []
    for v in d["votes"]:
        c = {k: v["r"].count(k) for k in "YN"}
        if c["Y"] != v["totals"].get("Y", 0) or c["N"] != v["totals"].get("N", 0):
            bad.append((v["id"], c, v["totals"]))
    return len(d["votes"]), bad


if __name__ == "__main__":
    for y in [int(a) for a in sys.argv[1:]]:
        fetch_year(y)
        n, bad = check(y)
        print(f"[{y}] {n} roll calls; {len(bad)} differ from printed totals", bad[:5])
