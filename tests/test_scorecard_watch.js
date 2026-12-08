// Watch-only bills never count on the scorecard; key bills win if both. Run: node tests/test_scorecard_watch.js
const S = require("../site/scorecard.js");
let fails = 0;
const eq = (a, b, m) => { const ok = JSON.stringify(a) === JSON.stringify(b); if (!ok) { console.error("FAIL", m, "got", JSON.stringify(a), "want", JSON.stringify(b)); fails++; } else console.log("OK  ", m); };
const V = (id, bills, r) => ({ id, chamber: "House", bills, motion: "Third reading", kind: "bill", r, date: "2026-03-01", totals: { Y: 2, N: 0 } });
const votes = [V("v1", ["HB1"], "YN"), V("v2", ["HB2"], "YN"), V("v3", ["HB3"], "YN"), V("v4", ["HB1", "HB2"], "YN")];
const pos = { HB1: { p: "supported", ts: 1 }, HB2: { p: "supported", ts: 1 }, HB3: { p: "opposed", ts: 1 } };
// page rule: excluded = watched and not key
const KEYS = { add: ["HB2"], del: [] }, WATCH = { add: ["HB1", "HB2"] };
const isKey = id => KEYS.add.includes(id);
const isWatch = id => WATCH.add.includes(id);
const excluded = id => isWatch(id) && !isKey(id);
const sv = S.scoredVotes(votes, pos, {}, { excludeBill: excluded });
eq(sv.map(s => s.v.id), ["v2", "v3", "v4"], "watch-only HB1 dropped; HB2 (key + watch) kept; HB3 (neither) kept; v4 (HB1 watch-only + HB2 key) kept via HB2");
const res = S.scoreMembers([{ id: "a", chamber: "House" }], sv);
eq([res[0].pct, res[0].match, res[0].miss], [100 * 2 / 3, 2, 1], "score uses HB2, HB3 and the mixed v4 (not the watch-only HB1 vote)");
// mixed roll call v4 covers HB1 (watch-only) and HB2 (key): counts through HB2
const votes2 = [V("v4", ["HB1", "HB2"], "YN")];
eq(S.scoredVotes(votes2, pos, {}, { excludeBill: excluded }).length, 1, "roll call on a watch-only bill and a key bill still counts");
// without excludeBill nothing changes
eq(S.scoredVotes(votes, pos, {}).map(s => s.v.id), ["v1", "v2", "v3", "v4"], "no exclusion -> same as before");
console.log(fails ? `FAILED ${fails}` : "scorecard watch tests passed");
process.exit(fails ? 1 : 0);
