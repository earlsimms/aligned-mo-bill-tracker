// Node tests for the Predicted votes text helpers (site/predict-ui.js). Run: node tests/test_predict_ui.js
const P = require("../site/predict-ui.js");
const fx = require("./fixtures/predictions_2027.json");
let fails = 0;
function check(c, m) { console.log((c ? "OK  " : "FAIL") + " " + m); if (!c) fails++; }

check(P.labelOf(10) === 0 && P.labelOf(30) === 1 && P.labelOf(50) === 2 && P.labelOf(70) === 3 && P.labelOf(90) === 4, "label cut points 15/40/60/85");
const ctx = { prior: { motion: "Perfection", date: "2027-02-10", y: 100, n: 50 }, other: { chamber: "Senate", y: 25, n: 8, motion: "Third reading", date: "2027-03-01" } };
const cases = [
  [["sp"], "Sponsor of this bill"],
  [["co"], "Co-sponsor of this bill"],
  [["op", "Y"], "Voted yes on this bill earlier (perfection, Feb 10, 2027)"],
  [["oc", "N"], "The Senate voted 25–8 on it; members there with records like this one's voted no"],
  [["al", "Y", ["Smith", "Jones"]], "Closest voting allies (Smith, Jones) voted yes on it earlier"],
  [["at", "N", "Abortion", ["A", "B", "C"]], "Closest voting allies (A, B, C) have been less supportive than their party of past Abortion bills"],
  [["tp", "Teachers", 13, 15], "Voted yes on 13 of 15 past Teachers bills"],
  [["pt", "D", "Immigration", 20], "Democrats voted yes 20% of the time on past Immigration bills"],
  [["ps", "D", "R", 73], "Democrats voted yes 73% of the time on Republican-sponsored bills"],
  [["ph", "R", 96, "Rick Brattin"], "Republicans voted yes 96% of the time on past bills by Rick Brattin"],
  [["sa", 82, "Bill Irwin"], "Votes with the sponsor (Bill Irwin) 82% of the time on close votes"],
  [["id", "far"], "Overall voting record is far from the sponsor's"],
  [["ma", "N"], "Votes no more often than their party on floor votes"],
];
cases.forEach(([c, want]) => { const got = P.reasonText(c, ctx); check(got === want, `reason ${c[0]}: "${got}"`); });
check(P.reasonText(["zz"], ctx) === "", "unknown reason code gives no text");

const pred = fx.predictions, det = fx.pred.SB1;
const rowsH = P.memberRows(pred, det, "H"), rowsS = P.memberRows(pred, det, "S");
check(rowsH.length === pred.members.filter(m => m[2] === "H").length && rowsS.length === pred.members.filter(m => m[2] === "S").length, `member rows for each chamber (${rowsH.length} House, ${rowsS.length} Senate)`);
check(rowsH.every(r => r.reasons.length >= 1 && r.reasons.every(x => typeof x === "string" && x.length > 5)), "every member has at least one plain-English reason");
check(rowsH.filter(r => r.fresh).every(r => /New member/.test(r.reasons[r.reasons.length - 1])), "new members are marked lower confidence");
const t = pred.bills.SB1.H, cnt = [0, 0, 0, 0, 0]; rowsH.forEach(r => cnt[r.label]++);
check(JSON.stringify(cnt) === JSON.stringify(t.slice(0, 5)), "label counts in the detail file match the tally");
check(rowsH.filter(r => r.p >= 50).length === t[5], "predicted yes count matches the tally");
const byP = P.sortRows(rowsH, "p", "desc"); check(byP[0].p >= byP[byP.length - 1].p, "sort by chance of yes");
const byN = P.sortRows(rowsH, "name", "asc"); check(byN[0].name.split(" ").pop() <= byN[1].name.split(" ").pop(), "sort by last name");
const byD = P.sortRows(rowsH, "district", "asc"); check(+byD[0].district <= +byD[1].district, "sort by district");
check(P.nextChamber({ chamber: "House", stage: 2 }) === "H" && P.nextChamber({ chamber: "House", stage: 5 }) === "S" && P.nextChamber({ chamber: "Senate", stage: 1 }) === "S", "next chamber to vote");
console.log("FAILURES:", fails); process.exit(fails ? 1 : 0);
