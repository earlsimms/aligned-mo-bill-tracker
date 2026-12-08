"""Predicted votes: how each current legislator is likely to vote on a bill, from past roll calls.

Only official roll calls are used (history/votes-YYYY.json for past sessions, site/data/votes.json for the
current one). Five signals, combined by a logistic model fitted on past sessions:

  1. topic     - how the member (and their party) voted on past bills on the same subjects
  2. party     - party baseline for bills from the sponsor's party; sponsor / cosponsor; agreement with the sponsor
  3. bloc      - the member's closest allies (pairwise agreement on contested votes)
  4. same bill - the member's own earlier vote on this bill and the other chamber's vote on it
                 (committee votes are not published as data by either chamber, so they are not used)
  5. ideology  - one-dimensional ideal point from the roll-call matrix (first SVD component)

Topic matching is rule-based (Senate topical index subjects, House subject headings, title words, RSMo
chapters from the official summary). `TOPIC_TAGGER` is the hook for an optional AI tagger later; it is
None and nothing calls an AI service.

    python -m fetcher.predict backtest      # fit on 2022-2025, test on 2026 -> history/model.json
    python -m fetcher.predict run           # predictions for the current session -> site/data/predictions.json
"""
import json
import math
import os
import re
import sys
from collections import defaultdict

import numpy as np

from . import votes as V

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HIST = os.path.join(ROOT, "history")
DATA = os.path.join(ROOT, "site", "data")
TARGET = set(V.SCORED_BY_DEFAULT)
TOPIC_TAGGER = None  # optional: function(bill dict) -> list of topic strings (e.g. an AI tagger); off

FEATURES = ["party_sp", "party_sponsor_hist", "party_motion", "party_topic", "mem_topic", "mem_all", "sponsor", "sponsor_agree",
            "bloc_prior", "bloc_topic", "own_prior", "other_chamber", "ideo_bill", "ideo_topic"]
GROUPS = {"topic": ["party_topic", "mem_topic"],
          "party": ["party_sp", "party_sponsor_hist", "party_motion", "sponsor", "sponsor_agree", "mem_all"],
          "bloc": ["bloc_prior", "bloc_topic"], "same_bill": ["own_prior", "other_chamber"],
          "ideology": ["ideo_bill", "ideo_topic"]}
FI = {f: i for i, f in enumerate(FEATURES)}
LABELS = ["Likely No", "Lean No", "Toss-up", "Lean Yes", "Likely Yes"]
CUTS = [0.15, 0.40, 0.60, 0.85]
STOP = set("""a an the and or of to in on for with by from at as into under over relating relates relating
modifies modify modifying establishes establish creates create creating provisions provision certain various
several act acts bill bills section sections chapter state missouri department program programs requires
require changes change changing repeals repeal enacts enact amends amend allows allow authorizes authorize
prohibits prohibit regarding concerning laws law new other their such that this these those which who its
designates designate""".split())


def label_of(p):
    for i, c in enumerate(CUTS):
        if p < c:
            return i
    return 4


def _logit(p):
    p = min(max(p, 0.01), 0.99)
    return math.log(p / (1 - p))


def _sig(x):
    return 1 / (1 + np.exp(-x))


# ---------------------------------------------------------------- people across sessions
def _first(m):
    n = (m.get("name") or "").strip()
    last = (m.get("last") or "").strip()
    return n[: -len(last)].strip() if last and n.endswith(last) else ""


NICK = {"BILL": "WILLIAM", "WILL": "WILLIAM", "BOB": "ROBERT", "ROB": "ROBERT", "MIKE": "MICHAEL",
        "JIM": "JAMES", "DAVE": "DAVID", "DAN": "DANIEL", "TOM": "THOMAS", "JOE": "JOSEPH", "CHUCK": "CHARLES",
        "RICK": "RICHARD", "DICK": "RICHARD", "DOUG": "DOUGLAS", "TONY": "ANTHONY", "GREG": "GREGORY",
        "BEN": "BENJAMIN", "MATT": "MATTHEW", "CHRIS": "CHRISTOPHER", "STEVE": "STEVEN", "ED": "EDWARD",
        "JEFF": "JEFFREY", "NICK": "NICHOLAS", "PAT": "PATRICK", "RON": "RONALD", "DON": "DONALD",
        "JERRY": "GERALD", "ANDY": "ANDREW", "SAM": "SAMUEL", "TIM": "TIMOTHY", "KEN": "KENNETH",
        "JON": "JONATHAN", "LIZ": "ELIZABETH", "BETH": "ELIZABETH", "KATHY": "KATHERINE", "CATHY": "CATHERINE"}


def _first_ok(a, b):
    """Could two first names be the same person ("Jon"/"Jonathan", "Bill"/"William")?"""
    if not a or not b:
        return True
    a, b = NICK.get(a, a), NICK.get(b, b)
    return a == b or a.startswith(b) or b.startswith(a)


class People:
    """Same person across sessions and chambers: last name + first initial (+ party when needed)."""

    def __init__(self):
        self.keys = {}       # key -> index
        self.info = []       # index -> {name, party, last}
        self.by_last = defaultdict(list)

    def key_for(self, m):
        last = V._key(re.sub(r"\s+(?:Jr\.?|Sr\.?|II|III|IV)$", "", m.get("last") or "", flags=re.I))
        f = (_first(m).split() or [""])[0].strip('"')
        fi = V._key(f)
        return last, fi

    def get(self, m, create=True):
        last, fi = self.key_for(m)
        if not last:
            return None
        party = m.get("party") or ""
        cands = [i for i in self.by_last[last] if _first_ok(fi, self.info[i]["fi"])]
        if party:
            same = [i for i in cands if self.info[i]["party"] in ("", party)]
            cands = same
        if len(cands) == 1:
            i = cands[0]
            if fi and len(fi) > len(self.info[i]["fi"]):
                self.info[i]["fi"] = fi
            if party and not self.info[i]["party"]:
                self.info[i]["party"] = party
            if m.get("name") and len(m["name"]) > len(self.info[i]["name"]):
                self.info[i]["name"] = m["name"]
            return i
        if len(cands) > 1:
            exact = [i for i in cands if self.info[i]["fi"] == fi and self.info[i]["party"] == party]
            if len(exact) == 1:
                return exact[0]
        if not create:
            return None
        i = len(self.info)
        self.info.append({"name": m.get("name") or m.get("last") or "", "party": party, "fi": fi, "last": last})
        self.by_last[last].append(i)
        return i


# ---------------------------------------------------------------- bills -> topic tokens
def _stem(w):
    w = w.lower()
    for suf in ("ations", "ation", "ments", "ment", "ings", "ing", "ies", "es", "s", "ed"):
        if len(w) > len(suf) + 3 and w.endswith(suf):
            return w[: -len(suf)]
    return w


TOPIC_NAMES = {}
_SMALL = {"and", "of", "the", "for", "to", "in", "on", "or", "a"}


def _smart_title(s):
    out = []
    for i, w in enumerate(s.lower().split()):
        out.append(w if (i and w in _SMALL) else w[:1].upper() + w[1:])
    return " ".join(out)


def tokens(title="", topics=(), subjects=(), summary="", committee=""):
    out = set()
    for t in list(topics or []) + list(subjects or []):
        t0 = re.sub(r"\s+", " ", t.strip())
        t = t0.lower()
        if t:
            out.add("t:" + t)
            if t0 != t0.upper() or "t:" + t not in TOPIC_NAMES:
                TOPIC_NAMES["t:" + t] = t0 if t0 != t0.upper() else _smart_title(t0)
    for w in re.findall(r"[A-Za-z][A-Za-z'\-]{3,}", title or ""):
        s = _stem(w)
        if s.lower() not in STOP and w.lower() not in STOP:
            out.add("w:" + s)
    for ch in re.findall(r"\b(\d{1,3}[A-Z]?)\.\d{3,4}", summary or "")[:40]:
        out.add("s:" + ch)
    if committee:
        out.add("c:" + committee.lower())
    if TOPIC_TAGGER:
        try:
            for t in TOPIC_TAGGER({"title": title, "summary": summary}) or []:
                out.add("t:" + t.lower())
        except Exception:
            pass
    return out


def topic_name(tok):
    return TOPIC_NAMES.get(tok, _smart_title(tok[2:])) if tok.startswith("t:") else ""


# ---------------------------------------------------------------- loading sessions
class Session:
    def __init__(self, year, votes_json, bills_meta):
        self.year = year
        self.raw = votes_json
        self.bills = bills_meta      # id -> {tokens, sponsor:{name,chamber,district,party}, cosponsors:[names], title}


def load_history_bills(year):
    p = os.path.join(HIST, f"bills-{year}.json")
    if not os.path.exists(p):
        return {}
    d = json.load(open(p))["bills"]
    out = {}
    for bid, b in d.items():
        sp = b.get("sponsor") or ""
        if "," in sp:
            last, first = [x.strip() for x in sp.split(",", 1)]
            name = f"{first} {last}"
        else:
            name, last = sp, sp.split()[-1] if sp else ""
        out[bid] = {"title": b.get("title", ""), "tokens": tokens(b.get("title", ""), b.get("topics")),
                    "topics": b.get("topics") or [],
                    "sponsor": {"name": name, "last": last or (name.split()[-1] if name else ""),
                                "chamber": b.get("sponsor_chamber", ""), "district": b.get("sponsor_district", "")},
                    "cosponsors": []}
    return out


def current_bills(full, topics_map=None):
    """From the fetcher's full bill records (site/data/full.json 'bills')."""
    topics_map = topics_map or {}
    out = {}
    for b in full:
        sp = b.get("sponsor") or {}
        cos = [s for s in (b.get("sponsors") or []) if isinstance(s, dict) and s.get("type") not in (None, "Sponsor")]
        tops = list(dict.fromkeys(list(topics_map.get(b["id"], [])) + list(b.get("topics") or [])))
        out[b["id"]] = {"title": b.get("title", ""), "label": b.get("label", b["id"]),
                        "tokens": tokens(b.get("title", ""), tops, (), b.get("official_summary", "")),
                        "topics": tops,
                        "sponsor": {"name": sp.get("name", ""), "last": (sp.get("name") or " ").split()[-1],
                                    "chamber": sp.get("chamber", b.get("chamber")), "district": sp.get("district", ""),
                                    "party": sp.get("party", "")},
                        "cosponsors": [{"name": c.get("name", ""), "last": (c.get("name") or " ").split()[-1],
                                        "chamber": b.get("chamber"), "district": c.get("district", "")} for c in cos]}
    return out


def _decode_votes(sess, people):
    """-> list of roll calls {year, chamber, date, motion, kind, bills, target, Y, N} (person indices)."""
    d = sess.raw
    mem = d.get("members", [])
    pidx = []
    seen_in_session = {}
    for m in mem:
        i = people.get(m)
        if i is not None:
            # two different members of one session must not share a person
            k = (i, m["chamber"])
            if i in seen_in_session and seen_in_session[i] != m["id"]:
                mm = dict(m); mm["last"] = m["last"] + " " + m["chamber"][0] + str(m.get("district", ""))
                i = people.get(mm)
            seen_in_session[i] = m["id"]
        pidx.append(i)
    out = []
    for v in d.get("votes", []):
        r = v.get("r", "")
        Y = [pidx[j] for j, c in enumerate(r) if c == "Y" and j < len(pidx) and pidx[j] is not None]
        N = [pidx[j] for j, c in enumerate(r) if c == "N" and j < len(pidx) and pidx[j] is not None]
        out.append({"year": sess.year, "id": v["id"], "chamber": v["chamber"], "date": v.get("date", ""),
                    "motion": v.get("motion", ""), "kind": v.get("kind", ""), "bills": v.get("bills") or [],
                    "target": v.get("kind") == "bill" and v.get("motion") in TARGET and bool(v.get("bills")),
                    "Y": np.array(sorted(set(Y)), dtype=int), "N": np.array(sorted(set(N) - set(Y)), dtype=int),
                    "totals": v.get("totals", {})})
    out.sort(key=lambda x: (x["date"] or "", x["chamber"], x["id"]))
    return out, pidx


# ---------------------------------------------------------------- running state
class State:
    def __init__(self, n):
        self.n = n
        self.A = np.zeros((n, n), dtype=np.float32)   # agreements on contested votes
        self.B = np.zeros((n, n), dtype=np.float32)   # both voted on contested votes
        self.party_sp = defaultdict(lambda: [0.0, 0.0])
        self.party_tok = defaultdict(lambda: [0.0, 0.0])
        self.mem_tok = {}                              # tok -> [resid_sum, n, yes, tot] arrays
        self.mem_all = np.zeros((2, n))
        self.ntarget = np.zeros(n)
        self.prior = defaultdict(list)                 # (year, bill) -> [vote]
        self.contested = []                            # (Y, N) for the ideology matrix
        self.ideo = np.zeros(n)
        self.ideo_ok = np.zeros(n, dtype=bool)
        self.since_ideo = 0
        self.df = defaultdict(int)
        self.party_person = defaultdict(lambda: [0.0, 0.0])   # (sponsor person, party) -> yes, n
        self.party_mot = defaultdict(lambda: [0.0, 0.0])      # (chamber, motion, party) -> yes, n
        self.tok_lin = {}                              # (chamber, tok) -> [n, sx, sy, sxy, sxx] (vote ~ ideology)
        self.nbills = 0
        self.party = None

    def grow(self, n):
        if n <= self.n:
            return
        def g(a, shape):
            b = np.zeros(shape, dtype=a.dtype); b[tuple(slice(0, s) for s in a.shape)] = a; return b
        self.A = g(self.A, (n, n)); self.B = g(self.B, (n, n))
        self.mem_all = g(self.mem_all, (2, n)); self.ntarget = g(self.ntarget, (n,))
        self.ideo = g(self.ideo, (n,)); self.ideo_ok = g(self.ideo_ok, (n,))
        for t in self.mem_tok:
            self.mem_tok[t] = g(self.mem_tok[t], (4, n))
        self.n = n

    def add_bills(self, bills):
        for b in bills.values():
            self.nbills += 1
            for t in b["tokens"]:
                self.df[t] += 1

    def w(self, t):
        base = 2.0 if t[:2] in ("t:", "s:") else 1.0
        return base * math.log((self.nbills + 1) / (self.df.get(t, 0) + 1) + 1)

    # ---- update after a roll call
    def add(self, v, bill, sp_party, sponsor_idx=None):
        Y, N = v["Y"], v["N"]
        ny, nn = len(Y), len(N)
        tot = ny + nn
        if tot == 0:
            return
        if min(ny, nn) >= 0.1 * tot:
            both = np.concatenate([Y, N])
            self.B[np.ix_(both, both)] += 1
            self.A[np.ix_(Y, Y)] += 1
            self.A[np.ix_(N, N)] += 1
            self.contested.append((Y, N))
            self.since_ideo += 1
        if not v["target"]:
            return
        P = self.party
        for b in v["bills"][:1]:
            self.prior[(v["year"], b)].append(v)
        toks = bill["tokens"] if bill else set()
        ch = v["chamber"]
        allp = np.concatenate([Y, N])
        yes = np.zeros(self.n); yes[Y] = 1
        prate = {}
        for party in ("R", "D"):
            ps = allp[P[allp] == party]
            if len(ps) == 0:
                continue
            py = yes[ps].sum()
            prate[party] = py / len(ps)
            k = self.party_sp[(ch, party, sp_party or "")]
            k[0] += py; k[1] += len(ps)
            k = self.party_mot[(ch, v["motion"], party)]
            k[0] += py; k[1] += len(ps)
            if sponsor_idx is not None:
                k = self.party_person[(sponsor_idx, party)]
                k[0] += py; k[1] += len(ps)
            for t in toks:
                kk = self.party_tok[(ch, party, t)]
                kk[0] += py; kk[1] += len(ps)
        exp = np.array([prate.get(P[i], (ny / tot)) for i in allp])
        resid = yes[allp] - exp
        self.mem_all[0, allp] += resid
        self.mem_all[1, allp] += 1
        self.ntarget[allp] += 1
        xs = self.ideo_of(allp)
        ys = yes[allp]
        lin = np.array([len(allp), xs.sum(), ys.sum(), (xs * ys).sum(), (xs * xs).sum()])
        for t in toks:
            k2 = (ch, t)
            self.tok_lin[k2] = self.tok_lin.get(k2, 0) + lin
        for t in toks:
            a = self.mem_tok.get(t)
            if a is None:
                a = self.mem_tok[t] = np.zeros((4, self.n))
            a[0, allp] += resid; a[1, allp] += 1; a[2, allp] += yes[allp]; a[3, allp] += 1

    def refresh_ideology(self, min_votes=20, force=False):
        if not force and self.since_ideo < 150:
            return
        self.since_ideo = 0
        cs = self.contested[-6000:]
        if len(cs) < 30:
            return
        M = np.zeros((self.n, len(cs)), dtype=np.float32)
        for j, (Y, N) in enumerate(cs):
            M[Y, j] = 1; M[N, j] = -1
        cnt = (M != 0).sum(1)
        rows = np.where(cnt >= min_votes)[0]
        if len(rows) < 10:
            return
        X = M[rows]
        mask = X != 0
        colmean = np.where(mask.sum(0) > 0, X.sum(0) / np.maximum(mask.sum(0), 1), 0)
        Xc = np.where(mask, X - colmean, 0)
        Xc = Xc / np.sqrt(np.maximum(mask.sum(1, keepdims=True), 1))
        U, S, Vt = np.linalg.svd(Xc, full_matrices=False)
        x = U[:, 0] * S[0]
        P = self.party[rows]
        mr = x[P == "R"].mean() if (P == "R").any() else 1
        md = x[P == "D"].mean() if (P == "D").any() else -1
        if mr == md:
            return
        x = (x - (mr + md) / 2) / ((mr - md) / 2)
        self.ideo[:] = 0
        self.ideo_ok[:] = False
        self.ideo[rows] = np.clip(x, -3, 3)
        self.ideo_ok[rows] = True

    def ideo_of(self, idx):
        x = self.ideo[idx].copy()
        P = self.party[idx]
        bad = ~self.ideo_ok[idx]
        x[bad & (P == "R")] = 1.0
        x[bad & (P == "D")] = -1.0
        x[bad & (P != "R") & (P != "D")] = 0.0
        return x

    # ---- features for persons `idx` on a vote on `bill` in `chamber`
    def features(self, idx, chamber, year, bid, bill, sponsor_idx, cospons_idx, sp_party, before=None, motion="Third reading"):
        n = len(idx)
        P = self.party[idx]
        F = np.zeros((n, len(FEATURES)))
        info = {}
        # party | sponsor party
        base = np.zeros(n)
        for party in ("R", "D"):
            k = self.party_sp.get((chamber, party, sp_party or ""))
            r = (k[0] + 5 * 0.85) / (k[1] + 5) if k else 0.85
            base[P == party] = r
            info["psp_" + party] = (r, k[1] if k else 0)
        base[(P != "R") & (P != "D")] = 0.85
        F[:, FI["party_sp"]] = [_logit(b) for b in base]
        for party in ("R", "D"):
            k = self.party_person.get((sponsor_idx, party)) if sponsor_idx is not None else None
            b0 = info["psp_" + party][0]
            r = (k[0] + 3 * b0) / (k[1] + 3) if k else b0
            F[P == party, FI["party_sponsor_hist"]] = _logit(r) - _logit(b0)
            info["pph_" + party] = (r, int(k[1] / 30) if k else 0)
            k = self.party_mot.get((chamber, motion, party))
            r = (k[0] + 5 * b0) / (k[1] + 5) if k else b0
            F[P == party, FI["party_motion"]] = _logit(r)
        toks = sorted(bill["tokens"], key=lambda t: -self.w(t)) if bill else []
        toks = [t for t in toks if (chamber, "R", t) in self.party_tok or t in self.mem_tok][:25]
        # party on similar topics
        other_ch = "Senate" if chamber == "House" else "House"
        for party in ("R", "D"):
            sw = sy = 0.0
            b0 = info["psp_" + party][0]
            for t in toks:
                k = self.party_tok.get((chamber, party, t)) or [0.0, 0.0]
                ko = self.party_tok.get((other_ch, party, t)) or [0.0, 0.0]
                n_all = k[1] + ko[1]
                if not n_all:
                    continue
                pooled = (k[0] + ko[0] + 5 * b0) / (n_all + 5)          # both chambers
                rt = (k[0] + 40 * pooled) / (k[1] + 40)                  # this chamber, leaning on the pooled rate
                rel = n_all / (n_all + 60.0)
                ww = self.w(t) ** 2 * rel
                sy += ww * rt; sw += ww
            r = (sy + 20 * b0) / (sw + 20)
            F[P == party, FI["party_topic"]] = _logit(r)
            info["ptop_" + party] = r
        # member on similar topics (residual over party)
        num = np.zeros(n); den = np.zeros(n)
        for t in toks:
            a = self.mem_tok.get(t)
            if a is None:
                continue
            w = self.w(t)
            num += w * a[0, idx]; den += w * a[1, idx]
        F[:, FI["mem_topic"]] = num / (den + 8)
        F[:, FI["mem_all"]] = self.mem_all[0, idx] / (self.mem_all[1, idx] + 15)
        # sponsor / cosponsor
        sp_set = set(cospons_idx or [])
        F[:, FI["sponsor"]] = [2.0 if (sponsor_idx is not None and i == sponsor_idx) else 1.0 if i in sp_set else 0.0 for i in idx]
        # agreement with sponsor on contested votes
        if sponsor_idx is not None and sponsor_idx < self.n:
            a, b = self.A[idx, sponsor_idx], self.B[idx, sponsor_idx]
            F[:, FI["sponsor_agree"]] = np.where(b >= 10, (a + 1) / (b + 2) - 0.5, 0)
        # allies
        Bm = self.B[np.ix_(idx, idx)]
        Am = self.A[np.ix_(idx, idx)]
        rate = np.where(Bm >= 20, (Am + 1) / (Bm + 2), -1)
        np.fill_diagonal(rate, -1)
        k = min(8, max(n - 1, 1))
        allies = np.argsort(-rate, axis=1)[:, :k]
        ally_ok = np.take_along_axis(rate, allies, 1) > 0
        F[:, FI["bloc_topic"]] = np.array([F[allies[i][ally_ok[i]], FI["mem_topic"]].mean() if ally_ok[i].any() else 0 for i in range(n)])
        # earlier votes on this bill (this session)
        pri = [v for v in self.prior.get((year, bid), []) if before is None or (v["date"], v["id"]) < before]
        same = [v for v in pri if v["chamber"] == chamber]
        other = [v for v in pri if v["chamber"] != chamber]
        own = np.zeros(self.n)
        for v in same:  # latest wins
            own[v["Y"]] = 1; own[v["N"]] = -1
        F[:, FI["own_prior"]] = own[idx]
        if same:
            F[:, FI["bloc_prior"]] = np.array([own[idx][allies[i][ally_ok[i]]].mean() if ally_ok[i].any() else 0 for i in range(n)])
        if other:
            v = other[-1]
            ys, ns = v["Y"], v["N"]
            xo = np.concatenate([self.ideo_of(ys), self.ideo_of(ns)])
            yo = np.concatenate([np.ones(len(ys)), np.zeros(len(ns))])
            p = _fit_1d(xo, yo)
            F[:, FI["other_chamber"]] = np.clip(p[0] + p[1] * self.ideo_of(idx), -4, 4)
            info["other"] = {"id": v["id"], "y": int(len(ys)), "n": int(len(ns)), "chamber": v["chamber"],
                             "motion": v["motion"], "date": v["date"]}
        if same:
            v = same[-1]
            info["prior"] = {"id": v["id"], "y": int(len(v["Y"])), "n": int(len(v["N"])), "motion": v["motion"], "date": v["date"]}
        # ideology
        x = self.ideo_of(idx)
        spx = []
        for s in ([sponsor_idx] if sponsor_idx is not None else []) + list(cospons_idx or []):
            if s is not None and s < self.n and self.ideo_ok[s]:
                spx.append(self.ideo[s])
        if spx:
            bx = float(np.mean(spx[:1] * 2 + spx[1:]) if len(spx) > 1 else spx[0])
        else:
            bx = 1.0 if sp_party == "R" else -1.0 if sp_party == "D" else 0.0
        F[:, FI["ideo_bill"]] = x * bx
        # how ideology split past votes on the same topics (weighted linear fit vote ~ a + b*ideology)
        S = np.zeros(5)
        for t in toks:
            l = self.tok_lin.get((chamber, t))
            if l is not None:
                S = S + self.w(t) * l / max(l[0] / 150.0, 1.0)
        if S[0] > 0:
            n0, sx, sy, sxy, sxx = S
            mx, my = sx / n0, sy / n0
            b = (sxy / n0 - mx * my) / (sxx / n0 - mx * mx + 0.05)
            yh = np.clip(my + b * (x - mx), 0.02, 0.98)
            F[:, FI["ideo_topic"]] = np.log(yh / (1 - yh)) - _logit(my)
            info["slope"] = float(b)
        info["bx"] = bx
        return F, info, allies, ally_ok, toks


def _fit_1d(x, y, l2=1.0, iters=25):
    """Tiny logistic fit y ~ a + b x (returns a, b)."""
    if len(y) == 0:
        return (0.0, 0.0)
    m = y.mean()
    if m in (0.0, 1.0) or len(y) < 5:
        r = (y.sum() + 0.5) / (len(y) + 1)
        return (_logit(r), 0.0)
    w = np.zeros(2)
    X = np.stack([np.ones_like(x), x], 1)
    for _ in range(iters):
        p = _sig(X @ w)
        g = X.T @ (p - y) + l2 * np.r_[0, w[1]]
        H = (X.T * (p * (1 - p))) @ X + l2 * np.diag([1e-6, 1])
        w -= np.linalg.solve(H, g)
    return (float(w[0]), float(w[1]))


def design(F, party):
    """Features plus Democrat interactions (lets each signal carry a different weight for each party)."""
    D = (np.asarray(party) == "D").astype(float)[:, None]
    return np.c_[F, F * D, D]


def fit_logistic(X, y, l2=1.0, iters=50):
    mu, sd = X.mean(0), X.std(0) + 1e-9
    Z = np.c_[np.ones(len(X)), (X - mu) / sd]
    w = np.zeros(Z.shape[1])
    for _ in range(iters):
        p = _sig(Z @ w)
        g = Z.T @ (p - y) + l2 * np.r_[0, w[1:]]
        H = (Z.T * (p * (1 - p) + 1e-9)) @ Z + l2 * np.diag(np.r_[1e-6, np.ones(Z.shape[1] - 1)])
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-6:
            break
    return {"w": w.tolist(), "mu": mu.tolist(), "sd": sd.tolist()}


def apply_logistic(model, X, cols=None):
    w, mu, sd = np.array(model["w"]), np.array(model["mu"]), np.array(model["sd"])
    return _sig(w[0] + ((X - mu) / sd) @ w[1:])


# ---------------------------------------------------------------- building the whole picture
class World:
    """All sessions loaded, people registered, roll calls in date order."""

    def __init__(self, sessions):
        self.people = People()
        self.sessions = sessions
        self.rc = []
        self.pidx = {}
        for s in sessions:
            r, p = _decode_votes(s, self.people)
            self.rc += r
            self.pidx[s.year] = p
        self.rc.sort(key=lambda x: (x["year"], x["date"] or "", x["chamber"], x["id"]))
        n = len(self.people.info)
        self.party = np.array([self.people.info[i]["party"] or "" for i in range(n)], dtype=object)

    def sponsor_idx(self, bill):
        if not bill:
            return None, [], ""
        sp = bill.get("sponsor") or {}
        si = self.people.get({"name": sp.get("name", ""), "last": sp.get("last", ""), "party": sp.get("party", "")}, create=False) \
            if sp.get("last") else None
        party = sp.get("party") or (self.people.info[si]["party"] if si is not None else "")
        cos = []
        for c in bill.get("cosponsors") or []:
            ci = self.people.get({"name": c.get("name", ""), "last": c.get("last", "")}, create=False)
            if ci is not None:
                cos.append(ci)
        return si, cos, party


def bills_for(world, year):
    for s in world.sessions:
        if s.year == year:
            return s.bills
    return {}


def run_online(world, train_years, test_years, log=print):
    """Walk every roll call in date order. Before each target vote, compute features from what was known
    then; afterwards add the vote to the state. Returns rows for training and testing."""
    st = State(len(world.people.info))
    st.party = world.party
    for s in world.sessions:
        st.add_bills(s.bills)
    rows = {"train": [], "test": []}
    cur_year = None
    for v in world.rc:
        if v["year"] != cur_year:
            cur_year = v["year"]
            st.refresh_ideology(force=True)
        st.refresh_ideology()
        bills = bills_for(world, v["year"])
        bid = v["bills"][0] if v["bills"] else ""
        bill = bills.get(bid)
        si, cos, sp_party = world.sponsor_idx(bill)
        if v["target"] and (v["year"] in train_years or v["year"] in test_years):
            idx = np.concatenate([v["Y"], v["N"]])
            if len(idx):
                F, info, *_ = st.features(idx, v["chamber"], v["year"], bid, bill, si, cos, sp_party,
                                          before=(v["date"], v["id"]), motion=v["motion"])
                y = np.r_[np.ones(len(v["Y"])), np.zeros(len(v["N"]))]
                part = "train" if v["year"] in train_years else "test"
                hist = st.ntarget[idx]
                rows[part].append({"F": F, "y": y, "idx": idx, "party": world.party[idx], "vote": v["id"],
                                   "contested": min(len(v["Y"]), len(v["N"])) >= 0.1 * len(idx), "hist": hist})
        st.add(v, bill, sp_party, si)
    return rows, st


def _stack(rows, contested=None):
    rr = [r for r in rows if contested is None or r["contested"] == contested]
    if not rr:
        return np.zeros((0, len(FEATURES))), np.zeros(0), [], np.zeros(0)
    return (np.vstack([r["F"] for r in rr]), np.concatenate([r["y"] for r in rr]),
            np.concatenate([r["party"] for r in rr]), np.concatenate([r["hist"] for r in rr]))


def evaluate(rows_train, rows_test, l2=1.0):
    Xtr, ytr, ptr, _ = _stack(rows_train)
    res = {}
    cols = {g: [FEATURES.index(f) for f in fs] for g, fs in GROUPS.items()}
    models = {"combined": fit_logistic(design(Xtr, ptr), ytr, l2)}
    for g, c in cols.items():
        models[g] = fit_logistic(design(Xtr[:, c], ptr), ytr, l2)
    for part, contested in (("all", None), ("contested", True)):
        X, y, party, hist = _stack(rows_test, contested)
        if len(y) == 0:
            continue
        r = {"n": int(len(y)), "roll_calls": len([x for x in rows_test if contested is None or x["contested"] == contested])}
        r["always_yes"] = float((y == 1).mean())
        # party baseline from history (party_sp feature alone: yes if the party usually backs this sponsor party)
        r["party_history"] = float(((X[:, 0] > 0) == (y == 1)).mean())
        # party-line (knows how each party actually voted on this roll call: an upper reference, not a forecast)
        ok = 0
        for rw in [x for x in rows_test if contested is None or x["contested"] == contested]:
            for pt in ("R", "D", ""):
                m = rw["party"] == pt
                if m.any():
                    maj = rw["y"][m].mean() >= 0.5
                    ok += int(((rw["y"][m] == 1) == maj).sum())
        r["party_line_oracle"] = ok / len(y)
        for g, c in cols.items():
            p = apply_logistic(models[g], design(X[:, c], party))
            r["signal_" + g] = float(((p >= 0.5) == (y == 1)).mean())
        p = apply_logistic(models["combined"], design(X, party))
        r["combined"] = float(((p >= 0.5) == (y == 1)).mean())
        r["combined_logloss"] = float(-np.mean(y * np.log(np.clip(p, 1e-6, 1)) + (1 - y) * np.log(np.clip(1 - p, 1e-6, 1))))
        fr = hist < 5
        if fr.any():
            r["newer_members_n"] = int(fr.sum())
            r["newer_members_combined"] = float(((p[fr] >= 0.5) == (y[fr] == 1)).mean())
        lab = np.array([label_of(q) for q in p])
        r["by_label"] = {LABELS[i]: {"n": int((lab == i).sum()), "yes_share": float(y[lab == i].mean()) if (lab == i).any() else None}
                         for i in range(5)}
        res[part] = r
    return res, models


def load_world(years, current=None):
    sessions = []
    for y in years:
        p = os.path.join(HIST, f"votes-{y}.json")
        if os.path.exists(p):
            sessions.append(Session(y, json.load(open(p)), load_history_bills(y)))
    if current:
        sessions.append(current)
    return World(sessions)


def backtest(log=print):
    years = [2021, 2022, 2023, 2024, 2025, 2026]
    w = load_world(years)
    log(f"loaded {len(w.rc)} roll calls, {len(w.people.info)} people")
    rows, _ = run_online(w, train_years={2022, 2023, 2024, 2025}, test_years={2026})
    # tune L2 on 2025 (fit on 2022-2024), then refit on 2022-2025 and test on 2026
    tr = [r for r in rows["train"] if r["vote"][1:5] != "2025"]
    va = [r for r in rows["train"] if r["vote"][1:5] == "2025"]
    best = None
    for l2 in (0.1, 1.0, 10.0, 100.0):
        res, _ = evaluate(tr, va, l2)
        sc = res["contested"]["combined_logloss"] if "contested" in res else res["all"]["combined_logloss"]
        log(f"  l2={l2}: validation 2025 contested logloss {sc:.4f} acc {res.get('contested', {}).get('combined')}")
        if best is None or sc < best[0]:
            best = (sc, l2)
    l2 = best[1]
    res, models = evaluate(rows["train"], rows["test"], l2)
    # final model for 2027: fit on 2022-2026
    final_rows, _ = run_online(w, train_years={2022, 2023, 2024, 2025, 2026}, test_years=set())
    X, y, pt, _ = _stack(final_rows["train"])
    final = fit_logistic(design(X, pt), y, l2)
    out = {"features": FEATURES, "groups": GROUPS, "l2": l2, "model": final, "backtest_model": models["combined"],
           "backtest": res, "trained_on": [2022, 2023, 2024, 2025, 2026], "warmup": [2021],
           "sessions": {str(s.year): {"house_roll_calls": sum(1 for v in w.rc if v["year"] == s.year and v["chamber"] == "House"),
                                      "senate_roll_calls": sum(1 for v in w.rc if v["year"] == s.year and v["chamber"] == "Senate"),
                                      "target_votes": sum(1 for v in w.rc if v["year"] == s.year and v["target"])}
                        for s in w.sessions}}
    json.dump(out, open(os.path.join(HIST, "model.json"), "w"), indent=1)
    return out


# ---------------------------------------------------------------- current-session predictions
REASON_ORDER = ["sponsor", "own_prior", "other_chamber", "bloc_prior", "mem_topic", "party_topic",
                "sponsor_agree", "ideo_bill", "party_sp", "bloc_topic", "mem_all", "ideo"]


def run(year, data_dir=DATA, log=None, full=None, topics_map=None, model_path=None):
    """Write data_dir/predictions.json and data_dir/pred/{bill}.json for the current session."""
    log = log or (lambda *a: None)
    model_path = model_path or os.path.join(HIST, "model.json")
    try:
        M = json.load(open(model_path))
    except Exception as e:
        log("predictions", False, f"no model ({e})"); return None
    try:
        cur_votes = json.load(open(os.path.join(data_dir, "votes.json")))
    except Exception:
        cur_votes = {"members": [], "votes": []}
    if full is None:
        try:
            full = json.load(open(os.path.join(data_dir, "full.json")))["bills"]
        except Exception as e:
            log("predictions", False, f"no bill data ({e})"); return None
    if topics_map is None:
        try:
            topics_map = json.load(open(os.path.join(data_dir, "topics.json")))
        except Exception:
            topics_map = {}
    cbills = current_bills(full, topics_map)
    past = [y for y in range(2021, year) if os.path.exists(os.path.join(HIST, f"votes-{y}.json"))]
    cur = Session(year, cur_votes if cur_votes.get("session_year") == year else {"members": cur_votes.get("members", []), "votes": []}, cbills)
    w = load_world(past, cur)
    st = State(len(w.people.info))
    st.party = w.party
    for s in w.sessions:
        st.add_bills(s.bills)
    cy = None
    for v in w.rc:
        if v["year"] != cy:
            cy = v["year"]; st.refresh_ideology(force=True)
        st.refresh_ideology()
        bill = bills_for(w, v["year"]).get(v["bills"][0] if v["bills"] else "")
        si_, _, spp_ = w.sponsor_idx(bill)
        st.add(v, bill, spp_, si_)
    st.refresh_ideology(force=True)
    # current members
    mem = [m for m in cur_votes.get("members", []) if m.get("current")]
    pid = w.pidx.get(year) or []
    allm = cur_votes.get("members", [])
    cm = []
    for m in mem:
        j = allm.index(m)
        i = pid[j] if j < len(pid) else None
        if i is None:
            continue
        if not w.party[i] and m.get("party"):
            w.party[i] = m["party"]
        cm.append((m, i))
    st.party = w.party
    model = M["model"]
    nf = len(FEATURES)
    wsd = np.array(model["w"][1:]) / np.array(model["sd"])
    mu = np.array(model["mu"])
    bt = M.get("backtest", {})
    members_out = [[m["id"], m.get("name", ""), m["chamber"][0], m.get("party", ""), m.get("district", ""),
                    int(st.ntarget[i] < 5)] for m, i in cm]
    by_ch = {"House": [(k, m, i) for k, (m, i) in enumerate(cm) if m["chamber"] == "House"],
             "Senate": [(k, m, i) for k, (m, i) in enumerate(cm) if m["chamber"] == "Senate"]}
    os.makedirs(os.path.join(data_dir, "pred"), exist_ok=True)
    tallies = {}
    names = {i: m.get("last") or (m.get("name") or "").split()[-1] for m, i in cm}
    keep_files = set()
    for bid, bill in cbills.items():
        si, cos, sp_party = w.sponsor_idx(bill)
        det = {"id": bid, "v": 1, "topics": bill.get("topics", [])[:4], "sponsor": bill["sponsor"].get("name", ""),
               "sponsor_party": sp_party}
        tl = {}
        for ch, lst in by_ch.items():
            if not lst:
                continue
            idx = np.array([i for _, _, i in lst])
            F, info, allies, ally_ok, toks = st.features(idx, ch, year, bid, bill, si, cos, sp_party)
            Pp = w.party[idx]
            Dz = design(F, Pp)
            p = apply_logistic(model, Dz)
            # per-signal contribution for this member: base weight + Democrat interaction weight
            isd = (Pp == "D").astype(float)[:, None]
            weff = wsd[:nf][None, :] + isd * wsd[nf:2 * nf][None, :]
            meff = mu[:nf][None, :]
            contrib = (F - meff) * weff
            tt = [t for t in toks if t.startswith("t:") and (ch, "R", t) in st.party_tok]
            def _tw(t):
                n_all = sum((st.party_tok.get((c2, pt, t)) or [0, 0])[1] for c2 in ("House", "Senate") for pt in ("R", "D"))
                return st.w(t) ** 2 * n_all / (n_all + 60.0)
            top_topic = max(tt, key=_tw) if tt else None
            rows, rdict, rkeys = [], [], {}
            for r, (k, m, i) in enumerate(lst):
                lab = label_of(p[r])
                sign = 1 if p[r] >= 0.5 else -1
                toss = lab == 2
                order = sorted(range(len(FEATURES)), key=lambda c: -abs(contrib[r, c]) if toss else -(contrib[r, c] * sign))
                reasons = []
                for c in order:
                    if not toss and contrib[r, c] * sign <= 0.02 and reasons:
                        break
                    code = _reason(FEATURES[c], F[r, c], i, m, info, st, top_topic, allies[r][ally_ok[r]], idx, names, sp_party, bill)
                    if not code or code[0] in [x[0] for x in reasons]:
                        continue
                    d = _direction(code)
                    if not toss and d is not None and d != sign:
                        continue  # never show a reason that points the other way
                    reasons.append(code)
                    if len(reasons) >= 2:
                        break
                if st.ntarget[i] < 5:
                    reasons = reasons[:1]
                ri = []
                for code in reasons:
                    key = json.dumps(code, separators=(",", ":"))
                    if key not in rkeys:
                        rkeys[key] = len(rdict); rdict.append(code)
                    ri.append(rkeys[key])
                rows.append([int(round(p[r] * 100)), ri])
            counts = [0] * 5
            for row in rows:
                counts[label_of(row[0] / 100)] += 1
            exp_y = int(sum(1 for row in rows if row[0] >= 50))
            tl[ch[0]] = counts + [exp_y, len(rows) - exp_y]
            # members in the same order as predictions.json "members" filtered to this chamber
            det[ch[0]] = {"p": [row[0] for row in rows], "ri": [row[1] for row in rows], "r": rdict, "prior": info.get("prior"), "other": info.get("other"),
                          "party": {pt: [round(info["psp_" + pt][0], 3), int(info["psp_" + pt][1]), round(info["ptop_" + pt], 3)]
                                    for pt in ("R", "D")}}
        tallies[bid] = tl
        fn = re.sub(r"[^A-Za-z0-9]", "", bid) + ".json"
        keep_files.add(fn)
        json.dump(det, open(os.path.join(data_dir, "pred", fn), "w"), separators=(",", ":"))
    for f in os.listdir(os.path.join(data_dir, "pred")):
        if f not in keep_files:
            os.remove(os.path.join(data_dir, "pred", f))
    out = {"session_year": year, "v": 1, "members": members_out, "labels": LABELS, "cuts": CUTS,
           "backtest": {"test_year": 2026, "trained_on": [2022, 2023, 2024, 2025], "all": bt.get("all"), "contested": bt.get("contested")},
           "sessions": M.get("sessions"), "current_votes": len(cur_votes.get("votes", [])) if cur_votes.get("session_year") == year else 0,
           "bills": tallies}
    json.dump(out, open(os.path.join(data_dir, "predictions.json"), "w"), separators=(",", ":"))
    log("predictions", True, f"{len(tallies)} bills, {len(cm)} members")
    return out


def _direction(code):
    """+1 if a reason points toward Yes, -1 toward No, None if neutral."""
    c = code[0]
    if c in ("sp", "co"):
        return 1
    if c in ("op", "oc", "al", "at", "ma"):
        return 1 if code[1] == "Y" else -1
    if c == "tp":
        return 1 if code[2] * 2 >= code[3] else -1
    if c in ("pt", "ps"):
        return 1 if code[-1] >= 50 else -1
    if c == "sa":
        return 1 if code[1] >= 50 else -1
    if c == "id":
        return 1 if code[1] == "near" else -1
    if c == "ph":
        return 1 if code[2] >= 50 else -1
    return None


def _reason(f, val, i, m, info, st, top_topic, allies, idx, names, sp_party, bill):
    party = m.get("party", "")
    if f == "sponsor":
        return ["sp"] if val >= 2 else ["co"] if val >= 1 else None
    if f == "party_sponsor_hist" and party in ("R", "D") and info.get("pph_" + party, (0, 0))[1] >= 3:
        return ["ph", party, int(round(info["pph_" + party][0] * 100)), bill["sponsor"].get("name", "")]
    if f == "own_prior" and val != 0 and info.get("prior"):
        return ["op", "Y" if val > 0 else "N"]
    if f == "other_chamber" and val != 0 and info.get("other"):
        return ["oc", "Y" if val > 0 else "N"]
    if f == "bloc_prior" and val != 0 and len(allies):
        return ["al", "Y" if val > 0 else "N", [names.get(int(idx[a]), "") for a in allies[:3]]]
    if f in ("mem_topic", "bloc_topic") and top_topic:
        a = st.mem_tok.get(top_topic)
        if f == "mem_topic" and a is not None and a[3, i] >= 2:
            return ["tp", topic_name(top_topic), int(a[2, i]), int(a[3, i])]
        if f == "bloc_topic" and val != 0 and len(allies):
            return ["at", "Y" if val > 0 else "N", topic_name(top_topic), [names.get(int(idx[a]), "") for a in allies[:3]]]
        return None
    if f == "party_topic" and top_topic and party in ("R", "D"):
        return ["pt", party, topic_name(top_topic), int(round(info["ptop_" + party] * 100))]
    if f == "party_sp" and party in ("R", "D") and sp_party in ("R", "D"):
        return ["ps", party, sp_party, int(round(info["psp_" + party][0] * 100))]
    if f == "sponsor_agree" and val != 0:
        return ["sa", int(round((val + 0.5) * 100)), bill["sponsor"].get("name", "")]
    if f in ("ideo_bill", "ideo"):
        return ["id", "near" if (st.ideo_of(np.array([i]))[0] * info["bx"]) > 0 else "far"]
    if f == "mem_all" and abs(val) > 0.01:
        return ["ma", "Y" if val > 0 else "N"]
    return None


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "backtest":
        o = backtest()
        print(json.dumps(o["backtest"], indent=1))
        print("l2", o["l2"])
    else:
        y = int(sys.argv[2]) if len(sys.argv) > 2 else 2027
        o = run(y, log=lambda k, ok, msg: print(k, ok, msg))
