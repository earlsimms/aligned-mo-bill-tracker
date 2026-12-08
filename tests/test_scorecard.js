// Scoring math for the Scorecard tab (site/scorecard.js). Run: node tests/test_scorecard.js
const S = require("../site/scorecard.js");
let fails = 0;
const ok = (c, m) => { if (!c) { console.error("FAIL", m); fails++; } else console.log("OK  ", m); };
const eq = (a, b, m) => ok(JSON.stringify(a) === JSON.stringify(b), m + (JSON.stringify(a) === JSON.stringify(b) ? "" : `  got ${JSON.stringify(a)} want ${JSON.stringify(b)}`));

// members: 0 = Rep. A, 1 = Rep. B, 2 = Sen. C
const members = [{ id: "H1", chamber: "House" }, { id: "H2", chamber: "House" }, { id: "S1", chamber: "Senate" }];
const V = (id, chamber, bills, motion, r, extra) => Object.assign({ id, chamber, bills, motion, kind: "bill", r, date: "2026-03-0" + id.slice(-1), totals: { Y: 2, N: 0 } }, extra || {});
const votes = [
  V("v1", "House", ["HB1"], "Third reading", "YN."),   // HB1 supported, weight 3
  V("v2", "House", ["HB2"], "Third reading", "YN."),   // HB2 opposed
  V("v3", "House", ["HB1"], "Amendment", "NN."),       // not a scored motion
  V("v4", "House", ["HB1"], "Previous question", "NN.", { kind: "procedural" }),
  V("v5", "House", ["HB3"], "Third reading", "YN."),   // no position -> not scored
  V("v6", "House", ["HB4"], "Third reading", "YN."),   // neutral -> not scored
  V("v7", "House", ["HB2"], "Final passage", "AP."),   // absent / present -> not counted
  V("v8", "Senate", ["HB1"], "Third reading", "..N"),  // Senate vote: only the senator
  V("v9", "House", ["HB1", "HB2"], "Third reading", "YY."), // conflicting positions -> skipped
];
const pos = { HB1: { p: "supported", ts: 1 }, HB2: { p: "opposed", ts: 1 }, HB4: { p: "neutral", ts: 1 } };
const wts = { HB1: { w: 3, ts: 1 } };

let sv = S.scoredVotes(votes, pos, wts);
eq(sv.map(s => s.v.id), ["v1", "v2", "v7", "v8"], "only Supported/Opposed bills on scored motions count (no amendments, procedural, neutral, unmarked, conflicts)");
eq(sv.map(s => s.w), [3, 1, 1, 3], "bill weight applies to every vote on that bill (default 1)");
let res = S.scoreMembers(members, sv);
// A: v1 Y on supported = match (3), v2 Y on opposed = miss (1), v7 absent -> 3/4 = 75%
eq([res[0].earned, res[0].possible, res[0].match, res[0].miss, res[0].absent, res[0].present], [3, 4, 1, 1, 1, 0], "Rep. A tallies");
eq(res[0].pct, 75, "Rep. A score = weighted matches / weighted Yes-No votes = 3/4 = 75%");
// B: v1 N on supported = miss (3), v2 N on opposed = match (1), v7 present -> 1/4 = 25%
eq([res[1].pct, res[1].present], [25, 1], "Rep. B = 25%, Present listed but not counted");
// Senator only sees the Senate vote: N on supported -> 0/3
eq([res[2].pct, res[2].rows.length, res[2].miss], [0, 1, 1], "senator scored only on Senate votes");

// per-vote override beats the bill weight; 0 = override removed
let w2 = Object.assign({}, wts, { "vote:v2": { w: 5, ts: 2 } });
res = S.scoreMembers(members, S.scoredVotes(votes, pos, w2));
eq(res[0].pct, 3 / 8 * 100, "override weight 5 on v2: Rep. A = 3/(3+5)");
ok(S.scoredVotes(votes, pos, w2).find(s => s.v.id === "v2").override === true, "override flagged");
w2["vote:v2"] = { w: 0, ts: 3 };
res = S.scoreMembers(members, S.scoredVotes(votes, pos, w2));
eq(res[0].pct, 75, "override removed (0) falls back to bill weight");

// changing a position recalculates
const pos2 = Object.assign({}, pos, { HB2: { p: "supported", ts: 2 } });
res = S.scoreMembers(members, S.scoredVotes(votes, pos2, wts));
eq(res[0].pct, 100, "flip HB2 to Supported: Rep. A = 100%");
const pos3 = Object.assign({}, pos, { HB1: { p: "", ts: 2 }, HB2: { p: "", ts: 2 } });
res = S.scoreMembers(members, S.scoredVotes(votes, pos3, wts));
eq([res[0].pct, res[0].rows.length], [null, 0], "no positions: no score (null), no rows");

// all absent -> null, not 0
res = S.scoreMembers([{ id: "H1", chamber: "House" }], S.scoredVotes([V("x1", "House", ["HB1"], "Third reading", "A")], pos, {}));
eq(res[0].pct, null, "only absences: no score instead of 0%");

// reconsideration: a passed motion to reconsider cancels the earlier vote on that bill
const rv = [
  V("r1", "House", ["HB9"], "Third reading", "NY", { totals: { Y: 1, N: 1 } }),
  V("r2", "House", ["HB9"], "Reconsideration", "YY", { totals: { Y: 2, N: 0 }, text: "THAT THE VOTE BY WHICH HB 9 WAS THIRD READ AND DEFEATED BE RECONSIDERED" }),
  V("r3", "House", ["HB9"], "Third reading", "YY", { totals: { Y: 2, N: 0 } }),
];
sv = S.scoredVotes(rv, { HB9: { p: "supported", ts: 1 } }, {});
eq(sv.map(s => s.v.id), ["r3"], "reconsidered vote is replaced by the new vote");
rv[1].totals = { Y: 0, N: 2 };
eq(S.scoredVotes(rv, { HB9: { p: "supported", ts: 1 } }, {}).map(s => s.v.id), ["r1", "r3"], "failed reconsideration cancels nothing");

// weights clamp
eq(S.weightFor({ id: "a", bills: ["HB1", "HB2"] }, { HB1: { w: 2 }, HB2: { w: 4 } }).w, 4, "vote on two bills uses the larger bill weight");
eq(S.weightFor({ id: "a", bills: ["HB1"] }, { HB1: { w: 9 } }).w, 5, "weights capped at 5");

// formatting + CSV
eq([S.fmtPct(75), S.fmtPct(37.5), S.fmtPct(null), S.fmtPct(66.666)], ["75%", "37.5%", "—", "66.7%"], "percent format");
eq(S.toCSV([["Name", "Score"], ["Smith, Jo", 50], ["=cmd", 'say "hi"']]), 'Name,Score\r\n"Smith, Jo",50\r\n\'=cmd,"say ""hi"""\r\n', "CSV quoting and formula guard");

// real 2026 data (fixture subset)
const fx = require("./fixtures/scorecard_2026.json");
const allPos = {}; fx.votes.votes.forEach(v => (v.bills || []).forEach(b => { allPos[b] = { p: "supported", ts: 1 }; }));
sv = S.scoredVotes(fx.votes.votes, allPos, {});
res = S.scoreMembers(fx.votes.members, sv);
ok(sv.length > 20 && res.some(r => r.pct != null), `2026 fixture: ${sv.length} scored votes`);
let bad = 0;
sv.forEach(s => { const c = { Y: 0, N: 0, P: 0, A: 0 }; [...s.v.r].forEach(ch => { if (c[ch] != null) c[ch]++; }); ["Y", "N"].forEach(k => { if (c[k] !== s.v.totals[k]) bad++; }); });
eq(bad, 0, "2026 fixture: member votes add up to the official Yes/No totals");
res.forEach(r => { if (r.pct != null && (r.pct < 0 || r.pct > 100)) bad++; });
eq(bad, 0, "every score is between 0 and 100");

console.log(fails ? `FAILED ${fails}` : "scorecard math tests passed");
process.exit(fails ? 1 : 0);
