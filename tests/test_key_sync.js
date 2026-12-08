const { pathToFileURL } = require("url");
const fs = require("fs");
const path = require("path");
const vm = require("vm");
const src = fs.readFileSync(path.join(__dirname, "..", "site", "key-sync.js"), "utf8");
const store = {};
const localStorage = {
  getItem: k => (k in store ? store[k] : null),
  setItem: (k,v) => { store[k] = String(v); },
  removeItem: k => { delete store[k]; }
};
const ctx = { console, Buffer, btoa, atob, localStorage };
ctx.globalThis = ctx;
vm.runInNewContext(src, ctx);
const S = ctx.MOKeySync;
let fails = 0;
function eq(a, b, msg) {
  const sa = JSON.stringify(a), sb = JSON.stringify(b);
  if (sa !== sb) { console.error("FAIL", msg, "\n got", sa, "\n want", sb); fails++; }
  else console.log("OK  ", msg);
}
function ok(c, msg) { if (!c) { console.error("FAIL", msg); fails++; } else console.log("OK  ", msg); }

// merge: union of adds
eq(S.mergeKeys({ add: ["SB1"] }, { add: ["HB31"] }).add.sort(), ["HB31", "SB1"], "union adds");

// last-write removal wins
const t1 = 1000, t2 = 2000;
const a = { add: ["SB1"], ts: { SB1: t1 } };
const b = { del: ["SB1"], ts: { SB1: t2 } };
eq(S.mergeKeys(a, b), { add: [], del: ["SB1"], ts: { SB1: t2 } }, "newer delete wins");
eq(S.mergeKeys(b, a), { add: [], del: ["SB1"], ts: { SB1: t2 } }, "newer delete wins either order");

// later add beats earlier delete
eq(S.mergeKeys(
  { del: ["SB1"], ts: { SB1: t1 } },
  { add: ["SB1"], ts: { SB1: t2 } }
).add, ["SB1"], "newer add beats older delete");

// no timestamps: union adds, ignore del if other added
eq(S.mergeKeys({ add: ["SB1"], del: ["HB1"] }, { add: ["HB1"] }).add.sort(), ["HB1", "SB1"], "untimed: add wins over del");
eq(S.mergeKeys({ del: ["SB2"] }, { del: ["SB3"] }).del.sort(), ["SB2", "SB3"], "untimed: dels union when no add");

// hash round-trip
const sessions = { "2027": { add: ["SB1", "HB31"], del: ["SB2"], ts: { SB1: 9, HB31: 8, SB2: 7 } } };
const decoded = S.decodeHash("#" + S.encodeHash(sessions));
eq(decoded["2027"].add.sort(), ["HB31", "SB1"], "hash add");
eq(decoded["2027"].del, ["SB2"], "hash del");

ok(!S.decodeHash(""), "empty hash");
ok(!S.decodeHash("#foo"), "junk hash");

// redact
S.setToken("secret-token-xyz");
ok(S.redact("failed secret-token-xyz here").indexOf("secret-token-xyz") < 0, "redact token");
ok(S.redact("failed secret-token-xyz here").indexOf("[token]") >= 0, "redact placeholder");
S.clearToken();
ok(!S.getToken() && !S.getGistId(), "disconnect clears token and gist id");

// describe constants — no username or hardcoded gist id
ok(S.DESC.indexOf("Earl") < 0 && S.DESC.indexOf("earlsimms") < 0, "description is not user-specific");
ok(!S.DESC.match(/gist_[a-z0-9]+/i), "no gist id in description");

if (fails) { console.error(fails + " failed"); process.exit(1); }
console.log("all unit tests passed");

// ---- positions (Supported / Opposed / Neutral) stored in the same gist JSON ----
const strip = o => { const c = JSON.parse(JSON.stringify(o)); if (c.positions && !Object.keys(c.positions).length) delete c.positions; return c; };
eq(strip(S.mergeKeys({ add: ["SB1"] }, { del: ["SB1"] })).add, ["SB1"], "old gist without positions: stars unchanged");
eq(S.norm({ add: ["HB1"] }).positions, undefined, "old gist: no positions key added");

const L = { add: ["SB1"], positions: { SB1: { p: "supported", ts: 100 }, HB9: { p: "opposed", ts: 500 } } };
const R = { positions: { SB1: { p: "opposed", ts: 200 }, HB9: { p: "neutral", ts: 300 }, SB7: { p: "neutral", ts: 50 } } };
const m = S.mergeAll({ "2027": L }, { "2027": R })["2027"];
eq(m.positions.SB1, { p: "opposed", ts: 200 }, "newer remote position wins");
eq(m.positions.HB9, { p: "opposed", ts: 500 }, "newer local position wins");
eq(m.positions.SB7, { p: "neutral", ts: 50 }, "remote-only position kept");
eq(m.add, ["SB1"], "stars survive alongside positions");

// clearing a position (back to no position) syncs if it is newer
const cleared = S.mergePos({ SB1: { p: "supported", ts: 100 } }, { SB1: { p: "", ts: 400 } });
eq(cleared.SB1, { p: "", ts: 400 }, "newer clear wins");
eq(S.mergePos({ SB1: { p: "", ts: 100 } }, { SB1: { p: "neutral", ts: 400 } }).SB1.p, "neutral", "newer set after clear wins");
// tie keeps local
eq(S.mergePos({ SB1: { p: "supported", ts: 100 } }, { SB1: { p: "opposed", ts: 100 } }).SB1.p, "supported", "tie keeps local");
// invalid values ignored
eq(S.normPos({ SB1: { p: "maybe", ts: 1 } }).SB1.p, "", "invalid position treated as none");

// hash backup round-trips positions
const hs = S.decodeHash("#" + S.encodeHash({ "2027": { add: ["SB1"], positions: { SB1: { p: "supported", ts: 5 } } } }));
eq(hs["2027"].positions.SB1, { p: "supported", ts: 5 }, "hash link carries positions");
if (fails) { console.error(fails + " failed"); process.exit(1); }
console.log("position tests passed");

// ---- scorecard weights (bill weight 1-5, per-vote override "vote:<id>", 0 = override removed) ----
eq(S.norm({ add: ["HB1"], positions: { HB1: { p: "supported", ts: 1 } } }).weights, undefined, "gist with only stars + positions: no weights key added");
const oldGist = { "2027": { add: ["SB1"], positions: { SB1: { p: "opposed", ts: 10 } } } };
const localW = { "2027": { add: ["SB1"], positions: { SB1: { p: "opposed", ts: 10 } }, weights: { SB1: { w: 4, ts: 20 } } } };
const mw = S.mergeAll(localW, oldGist)["2027"];
eq([mw.add, mw.positions.SB1.p, mw.weights.SB1], [["SB1"], "opposed", { w: 4, ts: 20 }], "old gist (no weights) merges with local weights; stars and positions kept");
eq(S.mergeAll(oldGist, localW)["2027"].weights.SB1.w, 4, "weights pulled from gist into a browser that has none");
const W1 = { SB1: { w: 2, ts: 100 }, "vote:H2027-010-004": { w: 5, ts: 100 }, HB7: { w: 3, ts: 900 } };
const W2 = { SB1: { w: 5, ts: 300 }, "vote:H2027-010-004": { w: 0, ts: 400 }, HB7: { w: 1, ts: 200 } };
const mm = S.mergeW(W1, W2);
eq(mm.SB1, { w: 5, ts: 300 }, "newer bill weight wins");
eq(mm["vote:H2027-010-004"], { w: 0, ts: 400 }, "newer override removal (0) wins, so removals sync");
eq(mm.HB7, { w: 3, ts: 900 }, "newer local bill weight wins over older remote");
eq(S.mergeW({ SB1: { w: 2, ts: 5 } }, { SB1: { w: 4, ts: 5 } }).SB1.w, 2, "tie keeps local");
eq(S.normW({ SB1: { w: 9, ts: 1 }, SB2: { w: 0, ts: 1 }, "vote:x": { w: 0, ts: 1 }, SB3: { w: "3", ts: 1 }, SB4: "x" }),
  { "vote:x": { w: 0, ts: 1 }, SB3: { w: 3, ts: 1 } }, "invalid weights dropped (bill weights 1-5; only per-vote may be 0)");
const hwatch = S.decodeHash("#" + S.encodeHash({ "2027": { add: [], weights: { SB1: { w: 3, ts: 7 }, "vote:S2027-005-002": { w: 2, ts: 8 } } } }));
eq(hwatch["2027"].weights, { SB1: { w: 3, ts: 7 }, "vote:S2027-005-002": { w: 2, ts: 8 } }, "copy-link backup carries weights");
if (fails) { console.error(fails + " failed"); process.exit(1); }
console.log("weight sync tests passed");

// ---- watched bills: sessions.{year}.watch = {add, del, ts}, same rules as stars ----
eq(S.norm({ add: ["HB1"], positions: { HB1: { p: "supported", ts: 1 } }, weights: { HB1: { w: 2, ts: 1 } } }).watch, undefined, "old gist (stars + positions + weights): no watch key added");
const w1 = 1000, w2 = 2000, w3 = 3000;
eq(S.mergeList({ add: ["HB5"], ts: { HB5: w1 } }, { del: ["HB5"], ts: { HB5: w2 } }), { add: [], del: ["HB5"], ts: { HB5: w2 } }, "watch: newer removal wins");
eq(S.mergeList({ del: ["HB5"], ts: { HB5: w2 } }, { add: ["HB5"], ts: { HB5: w3 } }).add, ["HB5"], "watch: newer re-watch beats older removal");
eq(S.mergeList({ add: ["HB1"] }, { add: ["HB2"] }).add.sort(), ["HB1", "HB2"], "watch: no timestamps -> union");
const oldGistW = { "2027": { add: ["SB1"], del: [], ts: { SB1: 5 }, positions: { SB1: { p: "opposed", ts: 5 } } } };
const localWatch = { "2027": { watch: { add: ["HB9"], del: [], ts: { HB9: 50 } } } };
const mw1 = S.mergeAll(localWatch, oldGistW)["2027"];
eq([mw1.add, mw1.positions.SB1.p, mw1.watch], [["SB1"], "opposed", { add: ["HB9"], del: [], ts: { HB9: 50 } }], "watch merges into an old-format gist; stars and positions kept");
// removals sync both ways
const A = { "2027": { watch: { add: ["HB1", "HB2"], del: [], ts: { HB1: w1, HB2: w1 } } } };
const B = { "2027": { watch: { add: ["HB1"], del: ["HB2", "HB3"], ts: { HB1: w1, HB2: w2, HB3: w2 } }, add: ["SB5"] } };
const mw2 = S.mergeAll(A, B)["2027"];
eq([mw2.watch.add.sort(), mw2.watch.del.sort(), mw2.add], [["HB1"], ["HB2", "HB3"], ["SB5"]], "watch removal from the other computer syncs; stars separate");
eq(S.mergeAll(B, A)["2027"].watch.del.sort(), ["HB2", "HB3"], "watch removal syncs in either order");
// watch and stars are independent for the same bill
const ind = S.mergeAll({ "2027": { add: ["HB7"], ts: { HB7: w1 } } }, { "2027": { watch: { del: ["HB7"], ts: { HB7: w2 } } } })["2027"];
eq([ind.add, ind.watch.del], [["HB7"], ["HB7"]], "a bill can be key but not watched (independent lists)");
const hwatch2 = S.decodeHash("#" + S.encodeHash({ "2027": { add: ["SB1"], watch: { add: ["HB9"], del: ["HB4"], ts: { HB9: 7, HB4: 8 } } } }));
eq(hwatch2["2027"].watch, { add: ["HB9"], del: ["HB4"], ts: { HB9: 7, HB4: 8 } }, "copy-link backup carries watched bills (and removals)");
if (fails) { console.error(fails + " failed"); process.exit(1); }
console.log("watch sync tests passed");

// Key ★ and Watch 👁 are mutually exclusive: Key wins, and the Watch removal is timestamped so it syncs
const both = { "2027": { add: ["HB1", "HB2"], ts: { HB1: 10, HB2: 10 }, watch: { add: ["HB1", "HB3"], ts: { HB1: 20, HB3: 5 } } } };
const ex = S.mergeAll(both, {})["2027"];
eq([ex.add.sort(), ex.watch.add, ex.watch.del, ex.watch.ts.HB1], [["HB1", "HB2"], ["HB3"], ["HB1"], 21], "bill in both: stays Key, Watch removed with ts = max(20, 10) + 1");
// old tab re-adds the watch with the same (older) timestamp; merged by a new client
const oldTab = { "2027": { add: ["HB1"], ts: { HB1: 10 }, watch: { add: ["HB1", "HB3"], ts: { HB1: 20, HB3: 5 } } } };
const ex2 = S.mergeAll({ "2027": ex }, oldTab)["2027"];
eq([ex2.add, ex2.watch.add, ex2.watch.del], [["HB1", "HB2"], ["HB3"], ["HB1"]], "old tab re-adding Watch: still Key, Watch removed");
const ex3 = S.mergeAll(oldTab, { "2027": ex })["2027"];
eq([ex3.watch.add, ex3.watch.del], [["HB3"], ["HB1"]], "same in the other merge order");
// the user explicitly turns Watch on (newer timestamp) which turns Key off in the new code: both changes recorded
const switched = { "2027": { add: [], del: ["HB1"], ts: { HB1: 50 }, watch: { add: ["HB1"], ts: { HB1: 50 } } } };
const ex4 = S.mergeAll(switched, { "2027": ex })["2027"];
eq([ex4.add, ex4.del, ex4.watch.add], [["HB2"], ["HB1"], ["HB1", "HB3"]], "newer explicit Watch (with Key turned off) is kept");
// no watch at all -> unchanged
eq(S.mergeAll({ "2027": { add: ["SB1"] } }, {})["2027"].watch, undefined, "no watch data -> nothing added");
if (fails) { console.error(fails + " failed"); process.exit(1); }
console.log("exclusive key/watch tests passed");
