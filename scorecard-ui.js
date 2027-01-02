/* Scorecard tab UI. Uses the page's globals (D, CFG, POS, WT, esc, fd, ct, posSelect, setWeight,
   billWeight, tabs, render) and the scoring math in scorecard.js (MOScorecard). */
var VOTES = null, SC_MEMBER = ((location.search.match(/[?&]member=([\w'-]+)/) || [])[1]) || null;
var SCF = { q: "", ch: "", pt: "", srt: "score-desc" };
var SC_PANEL = null; // bills panel open/closed (null = open only while nothing is scored yet)
var PARTY = { R: "Republican", D: "Democrat", I: "Independent" };

function loadVotes(gen) {
  if (typeof ST !== "undefined" && ST && ST.votes === false) { /* Kansas roll-call votes are not loaded yet */
    VOTES = { members: [], votes: [], deferred: true }; tabs(); if (TAB === "score") render(true); return Promise.resolve();
  }
  return fetch(((typeof ST !== "undefined" && ST) ? ST.data : "data/") + "votes.json?" + encodeURIComponent(gen || Date.now())).then(function (r) {
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }).then(function (j) {
    if (!j || String(j.session_year) !== String(CFG.session_year)) j = { members: (j && String(j.session_year) === String(CFG.session_year) ? j.members : []) || [], votes: [], other_session: j && j.session_year };
    VOTES = j;
  }).catch(function () { VOTES = { members: [], votes: [], missing: true }; }).then(function () {
    tabs(); if (TAB === "score") render(true);
  });
}

function scName() { return (typeof ST !== "undefined" && ST) ? ST.name.toLowerCase() : "missouri"; }
var _billMap = null, _billMapGen = null;
function billById(id) {
  if (!_billMap || _billMapGen !== D.generated) {
    _billMap = {}; _billMapGen = D.generated;
    D.bills.forEach(function (b) { _billMap[b.id] = b; });
  }
  return _billMap[id];
}
function billLabel(id) { var b = billById(id); return b ? b.label : String(id).replace(/^([A-Z]+)(\d+)$/, "$1 $2"); }
function billTitle(id) { var b = billById(id); return b ? (tc(b.short_title) || b.title || "") : ""; }

/* everything the tab needs, recomputed on each render so positions, weights and new votes apply at once */
function scoreState() {
  var V = VOTES || { members: [], votes: [] };
  var motions = (V.scored_by_default && V.scored_by_default.length) ? V.scored_by_default : MOScorecard.DEFAULT_SCORED;
  var scored = MOScorecard.scoredVotes(V.votes || [], POS, WT, { motions: motions, excludeBill: window.scorecardExcluded });
  var results = MOScorecard.scoreMembers(V.members || [], scored);
  // bills that had a scoreable floor vote (whether or not a position is set)
  var cancelled = MOScorecard.undoReconsiderations(V.votes || []), bv = {};
  (V.votes || []).forEach(function (v) {
    if (v.kind === "procedural" || motions.indexOf(v.motion) < 0 || cancelled[v.id]) return;
    (v.bills || []).forEach(function (b) { if (window.scorecardExcluded && scorecardExcluded(b)) return; bv[b] = (bv[b] || 0) + 1; });
  });
  var billsScored = {};
  scored.forEach(function (s) { (s.v.bills || []).forEach(function (b) { billsScored[b] = 1; }); });
  return { V: V, motions: motions, scored: scored, results: results, billVotes: bv, billsScored: Object.keys(billsScored) };
}
function scoreTabCount() { return VOTES ? scoreState().scored.length : 0; }

function memberTitle(m) { return (m.chamber === "Senate" ? "Sen. " : "Rep. ") + (m.name || m.last || m.id); }
function memberSub(m) {
  return [PARTY[m.party] || (m.party || "Party not listed"), m.chamber + " District " + (+m.district || m.district || "?")]
    .concat(m.current === false ? ["former member"] : []).concat(m.speaker ? ["Speaker"] : []).join(" · ");
}
function visibleMembers(st) {
  var q = SCF.q.trim().toLowerCase();
  var rows = st.results.filter(function (r) {
    var m = r.m;
    if (m.current === false && !r.rows.some(function (x) { return x.code !== "."; })) return false;
    if (SCF.ch && m.chamber !== SCF.ch) return false;
    if (SCF.pt && (m.party || "") !== SCF.pt) return false;
    if (q && (memberTitle(m) + " " + m.district + " " + (PARTY[m.party] || "")).toLowerCase().indexOf(q) < 0) return false;
    return true;
  });
  var byName = function (a, b) { return String(a.m.last || a.m.name).localeCompare(String(b.m.last || b.m.name)) || String(a.m.name).localeCompare(String(b.m.name)); };
  var s = SCF.srt;
  rows.sort(function (a, b) {
    if (s === "name") return byName(a, b);
    if (s === "district") return a.m.chamber.localeCompare(b.m.chamber) || (+a.m.district - +b.m.district) || byName(a, b);
    if (s === "absent") return b.absent - a.absent || byName(a, b);
    var pa = a.pct == null ? -1 : a.pct, pb = b.pct == null ? -1 : b.pct;
    if (a.pct == null && b.pct != null) return 1;
    if (b.pct == null && a.pct != null) return -1;
    return (s === "score-asc" ? pa - pb : pb - pa) || b.possible - a.possible || byName(a, b);
  });
  return rows;
}

var SC_METHOD = '<b>How scores work.</b> Only bills you mark <b>Supported</b> or <b>Opposed</b> count. On each recorded floor vote on those bills ' +
  '(perfection, third reading, final passage, conference reports, House or Senate changes, veto overrides), a <b>Yes on a Supported</b> bill or a <b>No on an Opposed</b> bill is a match. ' +
  '<b>Score = weighted matches ÷ weighted Yes/No votes cast.</b> Absent and Present are listed but never count against anyone. ' +
  'Each bill has a weight from 1 to 5 (default 1); you can also give a single vote its own weight in a legislator’s detail view. ' +
  'Procedural votes (amendments, previous question, emergency clauses, journal approval) are not scored, and a vote that was reconsidered is replaced by the new vote. ' +
  'Watched bills (<b>👁 Watch</b>) are never <b>★ Key</b> and never scored; ★ Key bills and Supported/Opposed bills that are not watched still count. ' +
  'Your positions and weights are private: saved in this browser and, if you use Sync my Key and watched bills, in your own secret Gist.';

function wtSelect(key, cur, labelText, defLabel) {
  var id = "wt-" + key.replace(/[^\w-]/g, "-");
  var h = '<select class="wtsel" id="' + esc(id) + '" data-wt="' + esc(key) + '" aria-label="' + esc(labelText) + '">';
  if (defLabel) h += '<option value=""' + (cur ? "" : " selected") + '>' + esc(defLabel) + '</option>';
  for (var i = 1; i <= 5; i++) h += '<option value="' + i + '"' + (cur === i ? " selected" : "") + '>' + (defLabel ? "Weight " + i : i + (i === 1 ? " (normal)" : "")) + '</option>';
  return h + '</select>';
}
function billWtCtl(id) {
  var w = billWeight(id);
  return '<span class="wtrow"><label for="wt-' + esc(id) + '">Weight</label>' + wtSelect(id, w, "Scorecard weight for " + billLabel(id), "") + '</span>';
}

function scHeader(st) {
  return '<div class="schead"><h2>Legislator scorecard · ' + esc(CFG.session_label || CFG.session_year) + '</h2>' +
    (typeof ST !== "undefined" && ST && ST.votes === false ? '' : '<p class="scmeth">' + SC_METHOD + '</p>') + '</div>';
}

function scEmpty(st) {
  var V = st.V;
  if (V.deferred) {
    return '<div class="empty"><b>Kansas roll-call votes are not loaded yet, so scores can\'t be calculated.</b><br>' +
      'Vote history for Kansas is coming later. You can already mark bills <b>Supported</b> or <b>Opposed</b> and set their weights on the bill cards; they are saved and synced, and scores will appear once Kansas votes are added.</div>';
  }
  if (!V.votes || !V.votes.length) {
    return '<div class="empty"><b>No floor votes have been recorded yet for the ' + esc(CFG.session_label || "session") + '.</b><br>' +
      'The 2027 session opens January 6, 2027, and recorded roll-call votes usually start a few weeks later. This scorecard fills in by itself as the ' +
      '<a href="https://house.mo.gov" target="_blank" rel="noopener">House</a> and <a href="https://www.senate.mo.gov/journallist/" target="_blank" rel="noopener">Senate</a> post their journals and roll calls (checked hourly). ' +
      'You can already mark bills <b>Supported</b> or <b>Opposed</b> and set their weights on the bill cards; scores appear as soon as those bills get a floor vote.' +
      (V.missing ? '<br><span class="ttl">Vote data has not been published yet.</span>' : '') + '</div>';
  }
  if (!st.scored.length) {
    var n = Object.keys(st.billVotes).length;
    return '<div class="empty"><b>Mark bills Supported or Opposed to build your scorecard.</b><br>' + n.toLocaleString() + ' bill' + (n === 1 ? " has" : "s have") +
      ' had a recorded floor vote so far. Set positions and weights in the list below or on any bill card, and scores update right away.</div>';
  }
  return "";
}

function scBillsPanel(st) {
  var ids = Object.keys(st.billVotes);
  if (!ids.length) return "";
  var withPos = ids.filter(function (id) { var p = posOf(id); return p === "supported" || p === "opposed"; });
  ids.sort(function (a, b) {
    var pa = withPos.indexOf(a) >= 0 ? 0 : 1, pb = withPos.indexOf(b) >= 0 ? 0 : 1;
    var ba = billById(a), bb = billById(b);
    return pa - pb || String(a.replace(/\d+/, "")).localeCompare(b.replace(/\d+/, "")) || ((ba ? ba.number : +a.replace(/\D/g, "")) - (bb ? bb.number : +b.replace(/\D/g, "")));
  });
  var h = '<details class="scbills"' + ((SC_PANEL == null ? !st.scored.length : SC_PANEL) ? " open" : "") + '><summary>Bills with floor votes: your positions and weights (' + withPos.length + ' of ' + ids.length + ' scored)</summary><div class="scbl">';
  ids.forEach(function (id) {
    var b = billById(id), p = posOf(id);
    h += '<div class="scbrow"><div class="scbt"><a href="' + esc(b ? b.url : "#") + '" target="_blank" rel="noopener"><b>' + esc(billLabel(id)) + '</b></a> ' +
      '<span class="ttl">' + esc(billTitle(id)) + '</span><span class="ttl"> · ' + st.billVotes[id] + ' floor vote' + (st.billVotes[id] === 1 ? "" : "s") + '</span></div>' +
      (b ? posSelect(b) : '') + '</div>';
  });
  return h + '</div></details>';
}

function scTableRows(st) {
  var rows = visibleMembers(st);
  var h = rows.map(function (r) {
    var m = r.m;
    return '<tr data-scm="' + esc(m.id) + '" class="' + esc(m.party || "") + '"><td><button type="button" class="scname" data-scm="' + esc(m.id) + '">' + esc(memberTitle(m)) + '</button>' +
      (m.current === false ? ' <span class="ttl">(former)</span>' : '') + '</td><td>' + esc(m.chamber) + '</td><td>' + esc(+m.district || m.district) + '</td><td>' + esc(m.party || "—") + '</td>' +
      '<td class="scpct">' + scBar(r) + '</td><td>' + r.match + '</td><td>' + r.miss + '</td><td>' + r.absent + '</td><td>' + r.present + '</td></tr>';
  }).join("");
  return { html: h || '<tr><td colspan="9" class="ttl">No legislators match these filters.</td></tr>', n: rows.length, rows: rows };
}
function scBar(r) {
  if (r.pct == null) return '<span class="ttl" title="No scored Yes/No votes yet">—</span>';
  var p = Math.round(r.pct), cls = p >= 70 ? "hi" : p >= 40 ? "mid" : "lo";
  return '<span class="scb ' + cls + '"><i style="width:' + p + '%"></i></span><b>' + MOScorecard.fmtPct(r.pct) + '</b>';
}
function scCountText(st, n) {
  return n.toLocaleString() + " legislator" + (n === 1 ? "" : "s") + " · " + st.scored.length.toLocaleString() + " scored vote" + (st.scored.length === 1 ? "" : "s") +
    " on " + st.billsScored.length + " bill" + (st.billsScored.length === 1 ? "" : "s") + " you marked Supported or Opposed";
}
function updateScoreTable() {
  var tb = document.getElementById("sctbody"); if (!tb) return;
  var st = scoreState(), t = scTableRows(st);
  tb.innerHTML = t.html;
  var c = document.getElementById("sccount"); if (c) c.textContent = scCountText(st, t.n);
}

function voteLabel(v) {
  var t = v.motion || "Vote";
  if (v.amendment) t += " (" + v.amendment + ")";
  return t;
}
function resultCell(row) {
  var map = { match: ["✓ Match", "r-match"], miss: ["✕ Miss", "r-miss"], absent: ["Absent (not counted)", "r-other"], present: ["Present (not counted)", "r-other"] };
  var x = map[row.result] || ["Not on this roll call", "r-other"];
  return '<span class="scres ' + x[1] + '">' + x[0] + '</span>';
}
function detailRows(r) {
  return r.rows.slice().sort(function (a, b) { return String(b.s.v.date).localeCompare(String(a.s.v.date)) || String(b.s.v.id).localeCompare(String(a.s.v.id)); });
}
function scDetail(st, r, forPrint) {
  var m = r.m, logo = window.ALIGNED_LOGO_LIGHT || (document.querySelector("header img") || {}).src || "";
  var h = '<div class="scdetail' + (forPrint ? " scpage" : "") + '">';
  if (!forPrint) h += '<div class="scnav noprint"><button type="button" class="scbtn" data-scback="1">← All legislators</button>' +
    '<button type="button" class="scbtn" id="scprint">🖨 Print scorecard</button><button type="button" class="scbtn" id="sccsv1">⬇ Download CSV</button></div>';
  h += '<div class="scbrand' + (forPrint ? "" : " printonly") + '"><img src="' + esc(logo) + '" alt="Aligned: Every. Student. Prepared."><div><div class="scbk">ALIGNED · MISSOURI BILL TRACKER</div><div class="scbt2">Legislator Scorecard · ' + esc(CFG.session_label || CFG.session_year) + '</div></div></div>';
  h += '<div class="scmember ' + esc(m.party || "") + '"><div><h2>' + esc(memberTitle(m)) + '</h2><div class="meta">' + esc(memberSub(m)) + '</div></div>' +
    '<div class="scbig"><b>' + MOScorecard.fmtPct(r.pct) + '</b><span>' + (r.possible ? (fmtW(r.earned) + " of " + fmtW(r.possible) + " weighted points") : "No scored Yes/No votes yet") + '</span></div></div>';
  h += '<div class="scstats"><span><b>' + r.match + '</b> match' + (r.match === 1 ? "" : "es") + '</span><span><b>' + r.miss + '</b> miss' + (r.miss === 1 ? "" : "es") +
    '</span><span><b>' + r.absent + '</b> absent</span><span><b>' + r.present + '</b> present</span>' + (r.other ? '<span><b>' + r.other + '</b> not on roll call</span>' : '') + '</div>';
  var rows = detailRows(r);
  if (!rows.length) h += '<div class="empty">No scored votes in the ' + esc(m.chamber) + ' yet on bills you marked Supported or Opposed.</div>';
  else {
    h += '<div class="sctable-wrap"><table class="sctable scvotes"><thead><tr><th>Date</th><th>Bill</th><th>Vote on</th><th>Your position</th><th>Their vote</th><th>Result</th><th>Weight</th><th>Record</th></tr></thead><tbody>';
    rows.forEach(function (row) {
      var v = row.s.v, ov = voteOverride(v.id), bw = MOScorecard.weightFor(v, mapNoVote()).w;
      var bills = (v.bills || []).map(function (id) { var b = billById(id); return '<a href="' + esc(b ? b.url : "#") + '" target="_blank" rel="noopener" title="' + esc(billTitle(id)) + '">' + esc(billLabel(id)) + '</a>'; }).join(", ");
      var wcell = forPrint ? String(row.s.w) + (ov ? " (this vote)" : "") :
        wtSelect("vote:" + v.id, ov, "Weight for this vote", "Bill weight (" + bw + ")") + '<span class="po">' + row.s.w + '</span>';
      var rec = (v.journal ? '<a href="' + esc(v.journal) + '" target="_blank" rel="noopener">' + (v.chamber === "House" ? "House" : "Senate") + ' Journal' + (v.journal_page ? " p. " + esc(v.journal_page) : "") + '</a>' : '') +
        (v.chamber === "House" && v.source ? (v.journal ? '<br>' : '') + '<a href="' + esc(v.source) + '" target="_blank" rel="noopener">Roll call' + (v.roll_call ? " " + esc(v.roll_call) : "") + '</a>' : '');
      h += '<tr><td>' + esc(fd(v.date)) + '</td><td>' + bills + (v.version ? '<div class="ttl">' + esc(v.version) + '</div>' : '') + '</td><td title="' + esc(v.text || v.jtext || "") + '">' + esc(voteLabel(v)) +
        '</td><td><span class="poslbl pos-' + row.s.pos + '">' + POSN[row.s.pos] + '</span></td><td><b>' + esc(MOScorecard.VOTE_NAME[row.code] || "—") + '</b></td><td>' + resultCell(row) +
        '</td><td class="scw">' + wcell + '</td><td>' + rec + '</td></tr>';
    });
    h += '</tbody></table></div>';
  }
  h += '<p class="scfoot">' + SC_METHOD + '</p><p class="scfoot">' + (typeof STATE !== "undefined" && STATE === "ks" ? 'Kansas roll-call votes are coming later. ' : 'Votes from the official Missouri House roll calls and journals (house.mo.gov) and Missouri Senate journals (senate.mo.gov). ') +
    (VOTES && VOTES.generated ? 'Vote data updated ' + esc(ct(VOTES.generated)) + '. ' : '') + 'Prepared by Aligned (wearealigned.org).</p>';
  return h + '</div>';
}
function mapNoVote() { var o = {}; Object.keys(WT || {}).forEach(function (k) { if (k.indexOf("vote:") !== 0) o[k] = WT[k]; }); return o; }
function fmtW(x) { return (Math.round(x * 10) / 10).toLocaleString(); }

function renderScore(el) {
  if (!VOTES) { el.innerHTML = scHeader({}) + '<div class="empty">Loading vote data…</div>'; return; }
  var st = scoreState();
  if (SC_MEMBER) {
    var r = st.results.find(function (x) { return x.m.id === SC_MEMBER; });
    if (r) { el.innerHTML = scDetail(st, r, false); return; }
    SC_MEMBER = null;
  }
  var h = scHeader(st), empty = scEmpty(st);
  if (empty) { el.innerHTML = h + empty + scBillsPanel(st); return; }
  var parties = {}; st.V.members.forEach(function (m) { if (m.party) parties[m.party] = 1; });
  h += '<div class="controls sccontrols noprint"><input id="scq" type="search" placeholder="Search legislator or district…" aria-label="Search legislators" value="' + esc(SCF.q) + '">' +
    '<select id="scch" aria-label="Chamber"><option value="">Both chambers</option><option value="House"' + (SCF.ch === "House" ? " selected" : "") + '>House</option><option value="Senate"' + (SCF.ch === "Senate" ? " selected" : "") + '>Senate</option></select>' +
    '<select id="scpt" aria-label="Party"><option value="">All parties</option>' + Object.keys(parties).sort().map(function (p) { return '<option value="' + esc(p) + '"' + (SCF.pt === p ? " selected" : "") + '>' + esc(PARTY[p] || p) + '</option>'; }).join("") + '</select>' +
    '<select id="scsrt" aria-label="Sort">' + [["score-desc", "Sort: highest score"], ["score-asc", "Sort: lowest score"], ["name", "Sort: name"], ["district", "Sort: chamber & district"], ["absent", "Sort: most absences"]].map(function (o) { return '<option value="' + o[0] + '"' + (SCF.srt === o[0] ? " selected" : "") + '>' + o[1] + '</option>'; }).join("") + '</select>' +
    '<button type="button" class="scbtn" id="sccsv">⬇ Download CSV</button><button type="button" class="scbtn" id="scprintall">🖨 Print all scorecards</button></div>';
  var t = scTableRows(st);
  h += '<div id="sccount" class="sccount">' + esc(scCountText(st, t.n)) + '</div>';
  h += '<div class="sctable-wrap"><table class="sctable"><thead><tr><th>Legislator</th><th>Chamber</th><th>District</th><th>Party</th><th>Score</th><th>Matches</th><th>Misses</th><th>Absent</th><th>Present</th></tr></thead><tbody id="sctbody">' + t.html + '</tbody></table></div>';
  h += '<p class="ttl" style="margin:6px 0 12px">Click a legislator to see every scored vote, change the weight of a single vote, print their scorecard, or download it.</p>';
  el.innerHTML = h + scBillsPanel(st);
}

function download(name, text) {
  var blob = new Blob(["\ufeff" + text], { type: "text/csv;charset=utf-8" });
  var a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = name;
  document.body.appendChild(a); a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 500);
}
function listCSV() {
  var st = scoreState(), rows = visibleMembers(st);
  var out = [["Legislator", "Chamber", "District", "Party", "Score (%)", "Weighted matches", "Weighted Yes/No votes", "Matches", "Misses", "Absent", "Present", "Former member"]];
  rows.forEach(function (r) {
    out.push([memberTitle(r.m), r.m.chamber, +r.m.district || r.m.district, r.m.party || "", r.pct == null ? "" : (Math.round(r.pct * 10) / 10), fmtW(r.earned), fmtW(r.possible), r.match, r.miss, r.absent, r.present, r.m.current === false ? "yes" : ""]);
  });
  return MOScorecard.toCSV(out);
}
function memberCSV(r) {
  var out = [["Legislator", memberTitle(r.m)], ["Score (%)", r.pct == null ? "" : (Math.round(r.pct * 10) / 10)], [],
    ["Date", "Bills", "Version", "Vote on", "Your position", "Their vote", "Result", "Weight", "Weight set on this vote", "Journal", "Roll call"]];
  detailRows(r).forEach(function (row) {
    var v = row.s.v;
    out.push([v.date, (v.bills || []).map(billLabel).join("; "), v.version || "", voteLabel(v), POSN[row.s.pos], MOScorecard.VOTE_NAME[row.code] || "", row.result, row.s.w, row.s.override ? "yes" : "", v.journal || "", v.chamber === "House" ? (v.source || "") : ""]);
  });
  return MOScorecard.toCSV(out);
}
function printAll() {
  var st = scoreState(), rows = visibleMembers(st), ps = document.getElementById("printsc");
  ps.innerHTML = rows.map(function (r) { return scDetail(st, r, true); }).join("");
  ps.hidden = false; document.body.classList.add("print-all");
  var done = function () { document.body.classList.remove("print-all"); ps.hidden = true; ps.innerHTML = ""; window.removeEventListener("afterprint", done); };
  window.addEventListener("afterprint", done);
  window.print();
  setTimeout(function () { if (!window.matchMedia || !matchMedia("print").matches) done(); }, 1000);
}
function slug(s) { return String(s).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }

document.addEventListener("click", function (e) {
  if (TAB !== "score") return;
  var t = e.target;
  if (t.closest("[data-scback]")) { SC_MEMBER = null; render(true); return; }
  if (t.closest("#sccsv")) { download(scName() + "-scorecard-" + CFG.session_year + ".csv", listCSV()); return; }
  if (t.closest("#scprintall")) { printAll(); return; }
  if (t.closest("#scprint")) { window.print(); return; }
  if (t.closest("#sccsv1")) {
    var st = scoreState(), r = st.results.find(function (x) { return x.m.id === SC_MEMBER; });
    if (r) download(scName() + "-scorecard-" + CFG.session_year + "-" + slug(memberTitle(r.m)) + ".csv", memberCSV(r));
    return;
  }
  if (t.closest("a,select,input")) return;
  var m = t.closest("[data-scm]");
  if (m) { SC_MEMBER = m.dataset.scm; render(true); var tb = document.getElementById("tabs"); if (tb) window.scrollTo({ top: tb.offsetTop }); }
});
document.addEventListener("input", function (e) { if (e.target.id === "scq") { SCF.q = e.target.value; updateScoreTable(); } });
document.addEventListener("change", function (e) {
  var id = e.target.id;
  if (id === "scch" || id === "scpt" || id === "scsrt") { SCF[{ scch: "ch", scpt: "pt", scsrt: "srt" }[id]] = e.target.value; updateScoreTable(); return; }
  var ws = e.target.closest && e.target.closest("select[data-wt]");
  if (!ws) return;
  var key = ws.dataset.wt, n = parseInt(ws.value, 10) || 0;
  if (key.indexOf("vote:") !== 0 && !n) n = 1;
  setWeight(key, n);
  var fid = ws.id; tabs(); render(true);
  var f = document.getElementById(fid); if (f) f.focus();
});
document.addEventListener("toggle", function (e) { if (e.target.classList && e.target.classList.contains("scbills")) SC_PANEL = e.target.open; }, true);
document.addEventListener("change", function (e) { if (e.target.closest && e.target.closest(".scbills")) SC_PANEL = true; }, true);
