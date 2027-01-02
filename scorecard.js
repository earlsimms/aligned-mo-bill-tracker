/* Legislator scorecard: scores each member's recorded roll-call votes against the
   visitor's private bill positions (Supported / Opposed) and weights.
   Data: data/votes.json (built by fetcher/votes.py from official journals and House roll-call PDFs). */
(function (global) {
  var DEFAULT_SCORED = ["Perfection", "Third reading", "Third reading (conference version)", "Final passage",
    "Conference committee report", "Senate changes adopted", "Senate amendments", "Adoption", "Veto override"];
  var VOTE_NAME = { Y: "Yes", N: "No", P: "Present", A: "Absent" };

  /* Which kind of vote a reconsideration motion points at. */
  function reconTargetKind(t) {
    t = (t || "").toLowerCase();
    var k = t.indexOf("which the vote");
    if (k >= 0) t = t.slice(k);
    if (/\b(ha|sa)\s*\d+\s+to\b|amendment no\.?\s*\d+\s+to\b/.test(t)) return "Amendment";
    if (/third read|third time/.test(t)) return "Third reading";
    if (/perfected/.test(t)) return "Perfection";
    if (/finally passed|truly agreed/.test(t)) return "Final passage";
    if (/conference/.test(t)) return "Conference committee report";
    if (/adopted/.test(t)) return "adopted";
    return "";
  }
  function stageMatches(motion, want) {
    var m = (motion || "").toLowerCase();
    if (!want) return true;
    if (want === "adopted") return /adopted|final passage|senate changes/.test(m);
    return m.indexOf(want.toLowerCase()) >= 0;
  }
  /* Undo a reconsideration: a motion "that the vote by which X was ... be reconsidered" applies to the
     nearest earlier vote on the same bill whose stage matches X. A passed reconsideration cancels that vote. */
  function undoReconsiderations(votes) {
    var cancelled = {}, details = {};
    votes.forEach(function (v, i) {
      if (v.motion !== "Reconsideration" || !v.bills || !v.bills.length) return;
      var want = reconTargetKind((v.text || "") + " " + (v.jtext || ""));
      var target = null;
      for (var j = i - 1; j >= 0; j--) {
        var u = votes[j];
        if (u.chamber !== v.chamber || u.motion === "Reconsideration" ||
            !(u.bills || []).some(function (b) { return v.bills.indexOf(b) >= 0; })) continue;
        if (u.kind === "procedural") continue;
        if (stageMatches(u.motion, want)) { target = u; break; }
      }
      var passed = (v.totals && (v.totals.Y || 0) > (v.totals.N || 0));
      if (target && passed) cancelled[target.id] = v.id;
      details[v.id] = target ? target.id : null;
    });
    cancelled.details = details;
    return cancelled;
  }

  /* Positions: {billId:{p,ts}}; weights: {billId:{w,ts}, "vote:<id>":{w,ts}}. */
  function positionFor(bills, positions) {
    var found = "";
    for (var i = 0; i < (bills || []).length; i++) {
      var e = positions && positions[bills[i]];
      var p = e && e.p;
      if (p === "supported" || p === "opposed") {
        if (found && found !== p) return "conflict";
        found = p;
      }
    }
    return found;
  }
  function wOf(e) { return e && +e.w >= 1 ? Math.min(5, Math.round(+e.w)) : 0; }
  function weightFor(v, weights) {
    var o = wOf(weights && weights["vote:" + v.id]);
    if (o) return { w: o, override: true };
    var w = 1;
    (v.bills || []).forEach(function (b) { w = Math.max(w, wOf(weights && weights[b]) || 1); });
    return { w: w, override: false };
  }

  /* opts.excludeBill(billId) -> true for bills left out of the scorecard (watched bills; they are never key).
     Build the list of votes that count on the scorecard, with the visitor's position and weight on each. */
  function scoredVotes(votes, positions, weights, opts) {
    opts = opts || {};
    var types = opts.motions || DEFAULT_SCORED;
    var cancelled = undoReconsiderations(votes || []);
    var out = [];
    (votes || []).forEach(function (v) {
      if (v.kind === "procedural") return;
      if (opts.chamber && v.chamber !== opts.chamber) return;
      if (types.indexOf(v.motion) < 0) return;
      if (cancelled[v.id]) return;
      var bills = v.bills || [];
      if (opts.excludeBill) bills = bills.filter(function (b) { return !opts.excludeBill(b); });
      if ((v.bills || []).length && !bills.length) return; // every bill on this roll call is watch-only
      var pos = positionFor(bills, positions);
      if (pos !== "supported" && pos !== "opposed") return;
      var wt = weightFor({ id: v.id, bills: bills }, weights);
      out.push({ v: v, pos: pos, w: wt.w, override: wt.override });
    });
    return out;
  }

  /* Score every member on the scored votes taken in their own chamber.
     Yes on a Supported bill / No on an Opposed bill = match; the other Yes/No = miss.
     Score = weighted matches / weighted Yes-No votes. Absent and Present do not count
     (listed separately), nor does "." (not on that roll call, e.g. not yet seated). */
  function scoreMember(m, mi, scored) {
    var r = { m: m, mi: mi, earned: 0, possible: 0, match: 0, miss: 0, absent: 0, present: 0, other: 0, rows: [] };
    scored.forEach(function (s) {
      if (m.chamber && s.v.chamber && s.v.chamber !== m.chamber) return;
      var code = (s.v.r || "")[mi] || ".";
      var row = { s: s, code: code, result: "" };
      if (code === "Y" || code === "N") {
        var match = (s.pos === "supported" && code === "Y") || (s.pos === "opposed" && code === "N");
        r.possible += s.w;
        if (match) { r.earned += s.w; r.match++; row.result = "match"; } else { r.miss++; row.result = "miss"; }
      } else if (code === "A") { r.absent++; row.result = "absent"; }
      else if (code === "P") { r.present++; row.result = "present"; }
      else { r.other++; row.result = "not listed"; }
      r.rows.push(row);
    });
    r.pct = r.possible ? (100 * r.earned / r.possible) : null;
    return r;
  }
  function scoreMembers(members, scored) {
    return (members || []).map(function (m, mi) { return scoreMember(m, mi, scored); });
  }

  function csvCell(x) {
    x = x == null ? "" : String(x);
    if (/^[=+\-@\t\r]/.test(x)) x = "'" + x;  // keep spreadsheets from treating text as a formula
    return /[",\n\r]/.test(x) ? '"' + x.replace(/"/g, '""') + '"' : x;
  }
  function toCSV(rows) { return rows.map(function (r) { return r.map(csvCell).join(","); }).join("\r\n") + "\r\n"; }

  function fmtPct(p) { return p == null ? "—" : (Math.round(p * 10) / 10).toFixed(1).replace(/\.0$/, "") + "%"; }

  global.MOScorecard = {
    DEFAULT_SCORED: DEFAULT_SCORED, VOTE_NAME: VOTE_NAME,
    undoReconsiderations: undoReconsiderations, positionFor: positionFor, weightFor: weightFor,
    scoredVotes: scoredVotes, scoreMember: scoreMember, scoreMembers: scoreMembers, fmtPct: fmtPct,
    csvCell: csvCell, toCSV: toCSV
  };
  if (typeof module !== "undefined" && module.exports) module.exports = global.MOScorecard;
})(typeof window !== "undefined" ? window : globalThis);
