"""Predicted votes: data checks (history files match printed totals), name matching, the model,
the backtest numbers, and the files the page reads. Run: python3 tests/test_predict.py"""
import json, os, sys, tempfile, shutil
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fetcher import votes as V, predict as P

fails = 0
def check(c, msg):
    global fails
    print("OK  " if c else "FAIL", msg)
    if not c: fails += 1


def test_history_files():
    for y in range(2021, 2027):
        p = ROOT / "history" / f"votes-{y}.json"
        check(p.exists(), f"history/votes-{y}.json present")
        if not p.exists():
            continue
        d = json.loads(p.read_text())
        bad = [v["id"] for v in d["votes"] if v["r"].count("Y") != v["totals"].get("Y", 0) or v["r"].count("N") != v["totals"].get("N", 0)]
        nh = sum(1 for v in d["votes"] if v["chamber"] == "House"); ns = len(d["votes"]) - nh
        check(nh > 300 and ns > 80, f"{y}: {nh} House + {ns} Senate roll calls")
        check(not bad, f"{y}: every roll call's names match the printed Yes/No totals ({len(bad)} differ)")
        check((ROOT / "history" / f"bills-{y}.json").exists(), f"history/bills-{y}.json present")


def test_name_matching():
    ms = [{"chamber": "Senate", "first": "Holly Thompson", "last": "Rehder", "district": "27", "id": "a"},
          {"chamber": "Senate", "first": "Justin", "last": "Brown", "district": "16", "id": "b"},
          {"chamber": "Senate", "first": "Ben", "last": "Brown", "district": "26", "id": "c"},
          {"chamber": "Senate", "first": "Jill", "last": "Carter", "district": "32", "id": "d"},
          {"chamber": "House", "first": "Wiley", "last": "Price IV", "district": "84", "id": "f"}]
    m = V.Matcher(ms, "Senate")
    check(m.find("Brown (16th Dist.)")["id"] == "b" and m.find("Brown (26th Dist.)")["id"] == "c", "older Senate '(16th Dist.)' names")
    check(m.find("Thompson Rehder")["id"] == "a", "two-word last name 'Thompson Rehder'")
    check([x["id"] for x in V._split_merged("Brown (26th Dist.) Carter", m)] == ["c", "d"], "names run together in the PDF text are split")
    check(V.Matcher(ms, "House").find("PRICE")["id"] == "f", "roll call 'PRICE' matches 'Price IV'")
    pe = P.People()
    a = pe.get({"name": "Justin Brown", "last": "Brown", "party": "R"})
    b = pe.get({"name": "Jeff Brown", "last": "Brown", "party": "R"})
    c = pe.get({"name": "Jonathan Patterson", "last": "Patterson", "party": "R"})
    d = pe.get({"name": "Jon Patterson", "last": "Patterson", "party": "R"})
    e = pe.get({"name": "William Irwin", "last": "Irwin", "party": "R"})
    f = pe.get({"name": "Bill Irwin", "last": "Irwin", "party": "R"})
    check(a != b, "Jeff Brown and Justin Brown are different people")
    check(c == d and e == f, "Jon/Jonathan and Bill/William are the same person across sessions")


def test_helpers():
    check([P.label_of(x) for x in (0.05, 0.2, 0.5, 0.7, 0.9)] == [0, 1, 2, 3, 4], "labels: Likely No / Lean No / Toss-up / Lean Yes / Likely Yes")
    t = P.tokens("Modifies provisions relating to teachers", ["Teachers", "Education, Elementary and Secondary"], (),
                 "This act modifies sections 160.545 and 168.021, RSMo")
    check("t:teachers" in t and "s:160" in t and "s:168" in t and "w:teacher" in t, f"topic tokens from subjects, title and RSMo chapters ({sorted(t)})")
    check(P.TOPIC_TAGGER is None, "AI topic tagging hook is off by default")
    x = np.array([-2, -1.5, -1, -0.5, 0.5, 1, 1.5, 2.0]); y = np.array([0, 0, 0, 1, 0, 1, 1, 1.0])
    a, b = P._fit_1d(x, y)
    check(b > 0, f"1-D logistic fit slope is positive ({b:.2f})")
    X = np.c_[x, -x]; m = P.fit_logistic(X, y, 1.0); p = P.apply_logistic(m, X)
    check(((p >= .5) == (y == 1)).mean() >= 0.75, "logistic fit separates a simple example")


def synthetic_world():
    """Two parties, 10 members, one partisan topic: D always vote no on 'guns' bills, yes on others."""
    L = ["Adams", "Baker", "Clark", "Davis", "Evans", "Foster", "Green", "Hayes", "Irving", "Jones"]
    mem = [{"id": f"H{i:03d}-{L[i - 1].lower()}", "chamber": "House", "name": f"Pat {L[i - 1]}", "last": L[i - 1], "district": str(i),
            "party": "R" if i < 6 else "D", "current": True} for i in range(1, 11)]
    votes = []
    bills = {}
    for j in range(40):
        bid = f"HB{j + 1}"
        guns = j % 2 == 0
        bills[bid] = {"title": "Guns" if guns else "Roads", "tokens": P.tokens("", ["Firearms" if guns else "Highways"]),
                      "topics": [], "sponsor": {"name": "Pat Adams", "last": "Adams", "chamber": "House", "district": "1"}, "cosponsors": []}
        r = "".join("Y" if (m["party"] == "R" or not guns) else "N" for m in mem)
        votes.append({"id": f"H2024-{j + 1:03d}-001", "chamber": "House", "date": f"2024-03-{1 + j % 28:02d}", "bills": [bid],
                      "motion": "Third reading", "kind": "bill", "totals": {"Y": r.count("Y"), "N": r.count("N")}, "r": r})
    return P.Session(2024, {"session_year": 2024, "members": mem, "votes": votes}, bills), mem


def test_synthetic_model():
    s, mem = synthetic_world()
    w = P.World([s])
    st = P.State(len(w.people.info)); st.party = w.party; st.add_bills(s.bills)
    for v in w.rc:
        bill = s.bills[v["bills"][0]]
        si, _, sp = w.sponsor_idx(bill)
        st.add(v, bill, sp, si)
    idx = np.arange(len(w.people.info))
    guns = {"title": "Guns", "tokens": P.tokens("", ["Firearms"]), "sponsor": {"name": "Pat Adams", "last": "Adams"}, "cosponsors": []}
    roads = {"title": "Roads", "tokens": P.tokens("", ["Highways"]), "sponsor": {"name": "Pat Adams", "last": "Adams"}, "cosponsors": []}
    si, _, sp = w.sponsor_idx(guns)
    Fg, info, *_ = st.features(idx, "House", 2025, "HB900", guns, si, [], sp)
    Fr, *_ = st.features(idx, "House", 2025, "HB901", roads, si, [], sp)
    D = w.party == "D"
    pt = P.FI["party_topic"]
    check(Fg[D, pt].mean() < Fr[D, pt].mean() - 0.3 and Fg[~D, pt].mean() > 1, "party-on-topic signal: Democrats lower on gun bills than on road bills (small sample, heavily smoothed)")
    check(si is not None and Fg[si, P.FI["sponsor"]] == 2.0, "sponsor gets the sponsor flag")
    check(info["ptop_D"] < 0.5 < info["ptop_R"], "party topic rates recorded for the reasons")


def test_model_file():
    M = json.loads((ROOT / "history" / "model.json").read_text())
    bt = M["backtest"]
    for part in ("all", "contested"):
        r = bt[part]
        check(r["combined"] > r["always_yes"], f"backtest {part}: combined {r['combined']:.3f} beats always-yes {r['always_yes']:.3f}")
        check(r["combined"] >= max(r[k] for k in r if k.startswith("signal_")) - 0.002, f"backtest {part}: combined is at least as good as any one signal")
    check(len(M["model"]["w"]) == 1 + 2 * len(P.FEATURES) + 1, "model has a weight for every signal (plus party interactions)")
    check(M["features"] == P.FEATURES, "model features match the code")


def test_run_outputs():
    """predict.run on the 2026 House/Senate data treated as 'current' with a tiny bill list."""
    tmp = Path(tempfile.mkdtemp())
    try:
        d26 = json.loads((ROOT / "history" / "votes-2026.json").read_text())
        cur = {"session_year": 2027, "members": [dict(m) for m in d26["members"] if m.get("current")], "votes": []}
        (tmp / "votes.json").write_text(json.dumps(cur))
        full = [{"id": "HB5", "label": "HB 5", "chamber": "House", "title": "Modifies provisions relating to abortion",
                 "topics": ["Abortion"], "sponsor": {"name": "Brian Seitz", "party": "R", "district": "156", "chamber": "House"},
                 "sponsors": [{"type": "Sponsor", "name": "Brian Seitz", "district": "156"}, {"type": "Co-Sponsor", "name": "Bill Irwin", "district": "55"}]},
                {"id": "SB7", "label": "SB 7", "chamber": "Senate", "title": "Modifies provisions relating to roads",
                 "topics": ["Highways and Roads"], "sponsor": {"name": "Mike Bernskoetter", "party": "R", "district": "6", "chamber": "Senate"}}]
        o = P.run(2027, str(tmp), log=lambda *a: None, full=full, topics_map={})
        check(o is not None and set(o["bills"]) == {"HB5", "SB7"}, "predictions written for every bill")
        nH = sum(1 for m in o["members"] if m[2] == "H"); nS = sum(1 for m in o["members"] if m[2] == "S")
        for bid in ("HB5", "SB7"):
            for ch, n in (("H", nH), ("S", nS)):
                t = o["bills"][bid][ch]
                check(sum(t[:5]) == n and t[5] + t[6] == n, f"{bid} {ch}: label counts and yes/no add up to {n} members")
        det = json.loads((tmp / "pred" / "HB5.json").read_text())
        H = [m for m in o["members"] if m[2] == "H"]
        check(len(det["H"]["p"]) == len(H) == len(det["H"]["ri"]), "detail file has one prediction per House member")
        dem = [p for m, p in zip(H, det["H"]["p"]) if m[3] == "D"]
        rep = [p for m, p in zip(H, det["H"]["p"]) if m[3] == "R"]
        check(np.mean(dem) < 40 and np.mean(rep) > 70, f"abortion bill: Democrats lean no ({np.mean(dem):.0f}%), Republicans lean yes ({np.mean(rep):.0f}%)")
        irwin = [p for m, p in zip(H, det["H"]["p"]) if "Irwin" in m[1]]
        # every shown reason points the same way as the prediction (toss-ups excepted)
        bad = 0
        for p, ri in zip(det["H"]["p"], det["H"]["ri"]):
            lab = P.label_of(p / 100)
            for j in ri:
                dr = P._direction(det["H"]["r"][j])
                if lab != 2 and dr is not None and dr != (1 if p >= 50 else -1):
                    bad += 1
        check(bad == 0, f"no reason points against its prediction ({bad})")
        check(all(len(ri) <= 2 for ri in det["H"]["ri"]), "at most two reasons per member")
        check(not irwin or irwin[0] >= 85, "co-sponsor is Likely Yes")
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    test_history_files(); test_name_matching(); test_helpers(); test_synthetic_model(); test_model_file(); test_run_outputs()
    print("FAILURES:", fails)
    sys.exit(1 if fails else 0)
