/* Predicted votes: card row, member detail dialog, and the Predictions tab.
   Data: data/predictions.json (tallies for every bill + member list + backtest numbers) and
   data/pred/{bill}.json (each member's chance of voting yes, with reason codes), both built by
   fetcher/predict.py from official roll calls. Uses the page's globals (D, CFG, TAB, esc, fd, tc,
   isKey, isWatch, tabs, render) when they exist; the text helpers also run under Node for tests. */
(function (root) {
  var LABELS = ["Likely No", "Lean No", "Toss-up", "Lean Yes", "Likely Yes"];
  var CUTS = [15, 40, 60, 85];
  var PN = { R: "Republicans", D: "Democrats", I: "Independents" };
  var PN1 = { R: "Republican", D: "Democratic", I: "Independent" };
  var CH = { H: "House", S: "Senate" };
  var MAJ = { H: 82, S: 18 }; // constitutional majority to pass a bill

  function labelOf(p) { for (var i = 0; i < CUTS.length; i++) if (p < CUTS[i]) return i; return 4; }
  function yn(c) { return c === "Y" ? "yes" : "no"; }
  function listNames(a) { a = (a || []).filter(Boolean); return a.length ? " (" + a.join(", ") + ")" : ""; }
  function pct(x) { return Math.round(x) + "%"; }

  /* plain-English reason for one reason code; ctx = {prior, other, chamber} from the bill's detail file */
  function reasonText(c, ctx) {
    ctx = ctx || {};
    var k = c && c[0];
    if (k === "sp") return "Sponsor of this bill";
    if (k === "co") return "Co-sponsor of this bill";
    if (k === "op") { var p = ctx.prior || {}; return "Voted " + yn(c[1]) + " on this bill earlier" + (p.motion ? " (" + p.motion.toLowerCase() + (p.date ? ", " + shortDate(p.date) : "") + ")" : ""); }
    if (k === "oc") { var o = ctx.other || {}; return "The " + (o.chamber || "other chamber") + " voted " + (o.y != null ? o.y + "–" + o.n : "") + " on it; members there with records like this one's voted " + yn(c[1]); }
    if (k === "al") return "Closest voting allies" + listNames(c[2]) + " voted " + yn(c[1]) + " on it earlier";
    if (k === "at") return "Closest voting allies" + listNames(c[3]) + " have been " + (c[1] === "Y" ? "more" : "less") + " supportive than their party of past " + c[2] + " bills";
    if (k === "tp") return "Voted yes on " + c[2] + " of " + c[3] + " past " + c[1] + " bills";
    if (k === "pt") return (PN[c[1]] || "Party members") + " voted yes " + pct(c[3]) + " of the time on past " + c[2] + " bills";
    if (k === "ps") return (PN[c[1]] || "Party members") + " voted yes " + pct(c[3]) + " of the time on " + (PN1[c[2]] || "") + "-sponsored bills";
    if (k === "ph") return (PN[c[1]] || "Party members") + " voted yes " + pct(c[2]) + " of the time on past bills by " + c[3];
    if (k === "sa") return "Votes with the sponsor" + (c[2] ? " (" + c[2] + ")" : "") + " " + pct(c[1]) + " of the time on close votes";
    if (k === "id") return c[1] === "near" ? "Overall voting record is close to the sponsor's" : "Overall voting record is far from the sponsor's";
    if (k === "ma") return c[1] === "Y" ? "Votes yes more often than their party on floor votes" : "Votes no more often than their party on floor votes";
    if (k === "new") return "New member: little voting history yet";
    return "";
  }
  function shortDate(s) {
    var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s || ""); if (!m) return s || "";
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][+m[2] - 1] + " " + (+m[3]) + ", " + m[1];
  }

  /* member rows for one chamber of a detail file */
  function memberRows(pred, det, ch) {
    var ms = (pred.members || []).filter(function (m) { return m[2] === ch; });
    var d = det && det[ch]; if (!d) return [];
    var ctx = { prior: d.prior, other: d.other, chamber: CH[ch] };
    return ms.map(function (m, i) {
      var p = d.p[i], ri = d.ri[i] || [];
      var reasons = ri.map(function (j) { return reasonText(d.r[j], ctx); }).filter(Boolean);
      if (m[5]) reasons.push("New member: little voting history, so this leans on party and allies (lower confidence)");
      return { id: m[0], name: m[1], chamber: ch, party: m[3], district: m[4], fresh: !!m[5], p: p, label: labelOf(p), reasons: reasons };
    });
  }
  function sortRows(rows, key, dir) {
    var s = dir === "asc" ? 1 : -1;
    var f = {
      name: function (a, b) { return a.name.split(" ").pop().localeCompare(b.name.split(" ").pop()) || a.name.localeCompare(b.name); },
      party: function (a, b) { return (a.party || "").localeCompare(b.party || ""); },
      district: function (a, b) { return (+a.district || 0) - (+b.district || 0); },
      p: function (a, b) { return a.p - b.p; }
    }[key] || function () { return 0; };
    return rows.slice().sort(function (a, b) { return s * f(a, b) || a.name.localeCompare(b.name); });
  }
  /* which chamber votes next: the bill's own chamber until it passes there, then the other one */
  function nextChamber(b) { var own = b.chamber === "Senate" ? "S" : "H"; return (b.stage || 0) >= 4 ? (own === "H" ? "S" : "H") : own; }

  var api = { LABELS: LABELS, labelOf: labelOf, reasonText: reasonText, memberRows: memberRows, sortRows: sortRows, nextChamber: nextChamber, MAJ: MAJ };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.MOPredict = api;
  if (typeof document === "undefined") return;

  /* ------------------------------------------------------------------ page UI */
  var PRED = null, PRED_DET = {}, PV = { id: null, ch: null, pt: "", lab: "", q: "", sort: "p", dir: "desc" };

  /* Kansas: vote predictions are not built yet (coming later). Nothing is fetched; the tab shows a short note.
     To turn them on later, set predictions:true for Kansas in STATES (template.html) and publish data/ks/predictions.json. */
  function predOff() { return typeof ST !== "undefined" && ST && ST.predictions === false; }
  root.loadPredictions = function (gen) {
    if (predOff()) {
      PRED = { bills: {}, members: [], coming_later: true };
      if (typeof tabs === "function") tabs();
      if (typeof render === "function") render(true);
      return Promise.resolve();
    }
    return fetch(((typeof ST !== "undefined" && ST) ? ST.data : "data/") + "predictions.json?" + encodeURIComponent(gen || Date.now())).then(function (r) {
      if (!r.ok) throw new Error("HTTP " + r.status); return r.json();
    }).then(function (j) {
      PRED = (j && String(j.session_year) === String(CFG.session_year)) ? j : { bills: {}, members: [], missing: true };
    }).catch(function () { PRED = { bills: {}, members: [], missing: true }; }).then(function () {
      if (typeof tabs === "function") tabs();
      if (typeof render === "function") render(true);
      var m = (location.search.match(/[?&]pv=([A-Z]+\d+)/) || [])[1];
      if (m && PRED.bills[m]) openPV(m, (location.search.match(/[?&]pvch=([HS])/) || [])[1]);
    });
  };
  root.predTabCount = function () {
    if (!PRED || !D) return 0;
    return D.bills.filter(function (b) { return (isKey(b) || isWatch(b)) && PRED.bills[b.id]; }).length;
  };

  function tallyText(t, ch) {
    if (!t) return "";
    return '<b>' + t[5] + "–" + t[6] + '</b> <span class="pvmut">' + (t[2] ? t[2] + " toss-up" + (t[2] > 1 ? "s" : "") : "") + '</span>';
  }
  /* compact row on each bill card */
  root.predRow = function (b) {
    if (!PRED || !PRED.bills) return "";
    var t = PRED.bills[b.id]; if (!t) return "";
    var nx = nextChamber(b), other = nx === "H" ? "S" : "H";
    var h = '<div class="pvrow"><span class="pvlab">🔮 Predicted votes</span>';
    [nx, other].forEach(function (ch, i) {
      if (!t[ch]) return;
      h += '<span class="pvch' + (i ? " pvsec" : "") + '">' + CH[ch] + ": " + tallyText(t[ch], ch) + "</span>";
    });
    return h + '<button type="button" class="pvbtn" data-pv="' + esc(b.id) + '">Members ▸</button></div>';
  };

  function bar(t) {
    var n = t[0] + t[1] + t[2] + t[3] + t[4] || 1, order = [4, 3, 2, 1, 0], cls = ["lno", "nno", "tu", "nyes", "lyes"];
    return '<div class="pvbar" role="img" aria-label="' + order.map(function (i) { return t[i] + " " + LABELS[i]; }).join(", ") + '">' +
      order.map(function (i) { return t[i] ? '<i class="' + cls[i] + '" style="width:' + (100 * t[i] / n) + '%" title="' + t[i] + " " + LABELS[i] + '"></i>' : ""; }).join("") + "</div>" +
      '<div class="pvkey">' + order.map(function (i) { return '<span><i class="' + cls[i] + '"></i>' + LABELS[i] + " <b>" + t[i] + "</b></span>"; }).join("") + "</div>";
  }

  function howText() {
    var bt = (PRED && PRED.backtest) || {}, a = bt.all || {}, c = bt.contested || {};
    var f = function (x) { return x == null ? "—" : (100 * x).toFixed(1) + "%"; };
    var ss = (PRED && PRED.sessions) || {}, yrs = Object.keys(ss).sort();
    var nrc = yrs.reduce(function (s, y) { return s + (ss[y].house_roll_calls || 0) + (ss[y].senate_roll_calls || 0); }, 0);
    return '<details class="pvhow"><summary>How predictions work</summary>' +
      "<p>Each prediction is a computer estimate of how a legislator is likely to vote on final passage, built only from official roll calls posted by the Missouri House and Senate" +
      (yrs.length ? " (" + nrc.toLocaleString() + " roll calls, " + yrs[0] + "–" + yrs[yrs.length - 1] + ")" : "") +
      ". It weighs five things: how the member and their party voted on past bills on the same topics; the party's record on bills from the sponsor's party and from this sponsor, and whether the member co-sponsored it; how the member's closest voting allies vote; any earlier vote on this same bill (an earlier floor vote in the same chamber, or the other chamber's vote); and where the member sits on a left–right scale worked out from all past roll calls. Committee votes are not published as data, so they are not used. Topics are matched by rules (official subject headings, title words and the statute chapters in the official summary), not by AI.</p>" +
      "<p><b>How well it worked:</b> trained on 2022–2025 and tested on every 2026 floor vote with the results hidden, it called " + f(a.combined) + " of individual votes correctly (" + (a.n || 0).toLocaleString() + " votes on " + (a.roll_calls || 0) + " roll calls). Simply guessing “yes” for everyone got " + f(a.always_yes) + ". On contested roll calls (at least 10% voted against the majority) it got " + f(c.combined) + ", against " + f(c.always_yes) + " for always guessing “yes.” Knowing in advance exactly how each party split on each vote would give " + f(c.party_line_oracle) + " on contested votes, so that is about the ceiling for party-based guessing.</p>" +
      "<p><b>Each signal alone (contested votes):</b> topics " + f(c.signal_topic) + ", party " + f(c.signal_party) + ", allies " + f(c.signal_bloc) + ", earlier votes on the same bill " + f(c.signal_same_bill) + ", left–right scale " + f(c.signal_ideology) + ".</p>" +
      "<p><b>Labels:</b> Likely Yes = 85% or higher chance of a yes vote; Lean Yes = 60–85%; Toss-up = 40–60%; Lean No = 15–40%; Likely No = under 15%. New members with little voting history are predicted mostly from party and allies and are marked lower confidence. Predictions update automatically as 2027 votes come in. They are estimates, not a whip count.</p></details>";
  }
  root.predHowText = howText;

  /* ---- member dialog */
  function dlg() {
    var d = document.getElementById("pvdlg");
    if (!d) {
      d = document.createElement("dialog"); d.id = "pvdlg"; d.className = "pvdlg";
      d.setAttribute("aria-labelledby", "pvtitle");
      document.body.appendChild(d);
      d.addEventListener("click", function (e) { if (e.target === d) closePV(); });
      d.addEventListener("close", function () { PV.id = null; });
    }
    return d;
  }
  function openPV(id, ch) {
    var b = (D.bills || []).find(function (x) { return x.id === id; }); if (!b) return;
    PV.id = id; PV.ch = ch || nextChamber(b); PV.pt = ""; PV.lab = ""; PV.q = "";
    var d = dlg(); drawPV(); if (!d.open) { if (d.showModal) d.showModal(); else d.setAttribute("open", ""); }
    if (!PRED_DET[id]) {
      fetch(((typeof ST !== "undefined" && ST) ? ST.data : "data/") + "pred/" + id + ".json?" + encodeURIComponent(D.generated || "")).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
        .then(function (j) { PRED_DET[id] = j; if (PV.id === id) drawPV(); })
        .catch(function () { PRED_DET[id] = { error: true }; if (PV.id === id) drawPV(); });
    }
  }
  function closePV() { var d = document.getElementById("pvdlg"); if (d && d.open) { if (d.close) d.close(); else d.removeAttribute("open"); } PV.id = null; }
  root.openPV = openPV; root.closePV = closePV;

  function drawPV() {
    var d = dlg(), id = PV.id, b = (D.bills || []).find(function (x) { return x.id === id; }); if (!b) return;
    var t = (PRED.bills || {})[id] || {}, det = PRED_DET[id], ch = PV.ch;
    var h = '<div class="pvbox"><div class="pvhead"><div><div class="pvkick">🔮 Predicted votes</div><h2 id="pvtitle">' + esc(b.label) + " — " + esc(tc(b.short_title) || b.title) + '</h2>' +
      '<div class="pvmut">Sponsor: ' + esc((b.sponsor || {}).name || "") + ((b.sponsor || {}).party ? " (" + esc(b.sponsor.party) + ")" : "") + "</div></div>" +
      '<button type="button" class="pvx" data-pvclose aria-label="Close">✕</button></div>';
    h += '<div class="pvtabs" role="tablist">' + ["H", "S"].filter(function (c) { return t[c]; }).map(function (c) {
      return '<button type="button" role="tab" aria-selected="' + (c === ch) + '" class="' + (c === ch ? "on" : "") + '" data-pvch="' + c + '">' + CH[c] + " " + t[c][5] + "–" + t[c][6] + (c === nextChamber(b) ? ' <span class="pvnext">votes next</span>' : "") + "</button>";
    }).join("") + "</div>";
    var tc_ = t[ch];
    if (tc_) {
      var pass = tc_[5] >= MAJ[ch];
      h += '<div class="pvsum"><div class="pvbig"><b>' + tc_[5] + " Yes – " + tc_[6] + " No</b><span>predicted in the " + CH[ch] + " · " + MAJ[ch] + " votes needed to pass · " + (pass ? "predicted to pass" : "predicted to fall short") + "</span></div>" + bar(tc_) + "</div>";
    }
    if (det && det[ch]) {
      var dd = det[ch], notes = [];
      if (dd.prior) notes.push("Earlier " + CH[ch] + " vote on this bill: " + esc(dd.prior.motion) + ", " + esc(shortDate(dd.prior.date)) + " — " + dd.prior.y + " yes, " + dd.prior.n + " no");
      if (dd.other) notes.push(esc(dd.other.chamber) + " vote on this bill: " + esc(dd.other.motion) + ", " + esc(shortDate(dd.other.date)) + " — " + dd.other.y + " yes, " + dd.other.n + " no");
      if (notes.length) h += '<div class="pvnotes">' + notes.map(function (n) { return "<div>" + n + "</div>"; }).join("") + "</div>";
    }
    h += '<div class="pvctl"><input type="search" id="pvq" placeholder="Find a member…" aria-label="Find a member" value="' + esc(PV.q) + '">' +
      '<select id="pvpt" aria-label="Party"><option value="">Both parties</option><option value="R"' + (PV.pt === "R" ? " selected" : "") + '>Republicans</option><option value="D"' + (PV.pt === "D" ? " selected" : "") + ">Democrats</option></select>" +
      '<select id="pvlab" aria-label="Prediction"><option value="">All predictions</option>' + [4, 3, 2, 1, 0].map(function (i) { return '<option value="' + i + '"' + (PV.lab === String(i) ? " selected" : "") + ">" + LABELS[i] + "</option>"; }).join("") + "</select>" +
      '<select id="pvsort" aria-label="Sort"><option value="p:desc"' + (PV.sort + ":" + PV.dir === "p:desc" ? " selected" : "") + '>Most likely yes first</option><option value="p:asc"' + (PV.sort + ":" + PV.dir === "p:asc" ? " selected" : "") + '>Most likely no first</option><option value="name:asc"' + (PV.sort === "name" ? " selected" : "") + '>Name</option><option value="district:asc"' + (PV.sort === "district" ? " selected" : "") + '>District</option><option value="party:asc"' + (PV.sort === "party" ? " selected" : "") + ">Party</option></select></div>";
    if (!det) h += '<div class="pvempty">Loading member predictions…</div>';
    else if (det.error) h += '<div class="pvempty">Could not load member predictions. Try again in a few minutes.</div>';
    else {
      var rows = memberRows(PRED, det, ch);
      var q = PV.q.trim().toLowerCase();
      rows = rows.filter(function (r) { return (!PV.pt || r.party === PV.pt) && (PV.lab === "" || String(r.label) === PV.lab) && (!q || r.name.toLowerCase().indexOf(q) >= 0 || String(+r.district) === q); });
      rows = sortRows(rows, PV.sort, PV.dir);
      var th = function (k, txt) { var on = PV.sort === k; return '<th><button type="button" class="pvsort" data-pvsort="' + k + '" aria-sort="' + (on ? (PV.dir === "asc" ? "ascending" : "descending") : "none") + '">' + txt + (on ? (PV.dir === "asc" ? " ▲" : " ▼") : "") + "</button></th>"; };
      h += '<div class="pvcount">' + rows.length + " member" + (rows.length === 1 ? "" : "s") + "</div>";
      h += '<div class="pvwrap"><table class="pvtable"><thead><tr>' + th("name", "Member") + th("party", "Party") + th("district", "District") + th("p", "Prediction") + "<th>Why</th></tr></thead><tbody>" +
        rows.map(function (r) {
          return '<tr class="' + esc(r.party) + '"><td class="pvname">' + esc(r.name) + (r.fresh ? ' <span class="pvnew" title="Little voting history: lower confidence">new</span>' : "") + '<span class="pvpd">' + esc(r.party) + " · District " + esc(+r.district || "") + "</span></td><td>" + esc(r.party) + "</td><td>" + esc(+r.district || "") + "</td>" +
            '<td><span class="pvpill l' + r.label + '">' + LABELS[r.label] + '</span><span class="pvpct">' + r.p + "% yes</span></td>" +
            '<td class="pvwhy">' + r.reasons.map(function (x) { return "<div>" + esc(x) + "</div>"; }).join("") + "</td></tr>";
        }).join("") + "</tbody></table></div>";
    }
    h += howText() + "</div>";
    var keepFocus = document.activeElement && document.activeElement.id;
    d.innerHTML = h;
    if (keepFocus && /^pv/.test(keepFocus)) { var f = document.getElementById(keepFocus); if (f) { f.focus(); if (f.setSelectionRange && f.type === "search") f.setSelectionRange(f.value.length, f.value.length); } }
  }

  document.addEventListener("click", function (e) {
    var b = e.target.closest && e.target.closest("[data-pv]"); if (b) { openPV(b.dataset.pv); return; }
    if (e.target.closest && e.target.closest("[data-pvclose]")) { closePV(); return; }
    var c = e.target.closest && e.target.closest("[data-pvch]"); if (c) { PV.ch = c.dataset.pvch; drawPV(); return; }
    var s = e.target.closest && e.target.closest("[data-pvsort]");
    if (s) { var k = s.dataset.pvsort; if (PV.sort === k) PV.dir = PV.dir === "asc" ? "desc" : "asc"; else { PV.sort = k; PV.dir = k === "p" ? "desc" : "asc"; } drawPV(); return; }
  });
  document.addEventListener("input", function (e) { if (e.target.id === "pvq") { PV.q = e.target.value; drawPV(); } });
  document.addEventListener("change", function (e) {
    if (e.target.id === "pvpt") { PV.pt = e.target.value; drawPV(); }
    else if (e.target.id === "pvlab") { PV.lab = e.target.value; drawPV(); }
    else if (e.target.id === "pvsort") { var v = e.target.value.split(":"); PV.sort = v[0]; PV.dir = v[1]; drawPV(); }
  });

  /* ---- Predictions tab: key and watched bills */
  root.renderPredTab = function (el) {
    if (predOff() || (PRED && PRED.coming_later)) {
      el.innerHTML = '<div class="empty"><b>' + esc(((typeof ST !== "undefined" && ST) ? ST.name : "") + " vote predictions are coming later.") + '</b><br>' +
        'Predictions for this state have not been built yet. Everything else on this page (bill tracking, Key and Watch lists, positions and sync) works now.</div>';
      return;
    }
    var h = '<div class="schead"><h2>🔮 Predicted votes for your key and watched bills</h2></div>';
    if (!PRED) { el.innerHTML = h + '<div class="empty">Loading predictions…</div>'; return; }
    if (PRED.missing) { el.innerHTML = h + '<div class="empty">Predictions are not available yet. They are rebuilt on every hourly update.</div>' + howText(); return; }
    var list = D.bills.filter(function (b) { return (isKey(b) || isWatch(b)) && PRED.bills[b.id]; });
    h += '<p class="scmeth">How each current legislator is likely to vote, estimated from official roll calls. Tap <b>Members</b> for every legislator\'s prediction and the reasons behind it. Every bill card also has a 🔮 Predicted votes row.</p>';
    if (!list.length) h += '<div class="empty">No key or watched bills yet. Tap ☆ Key or 👁 Watch on any bill and its predicted votes will show here.</div>';
    else {
      h += '<div class="sctable-wrap"><table class="sctable pvlist"><thead><tr><th>Bill</th><th>Votes next</th><th>Predicted</th><th>Toss-ups</th><th>Outlook</th><th></th></tr></thead><tbody>' +
        list.map(function (b) {
          var nx = nextChamber(b), t = PRED.bills[b.id][nx] || PRED.bills[b.id][nx === "H" ? "S" : "H"], ch = PRED.bills[b.id][nx] ? nx : (nx === "H" ? "S" : "H");
          var pass = t && t[5] >= MAJ[ch];
          return '<tr class="' + esc((b.sponsor || {}).party || "") + '"><td><b>' + esc(b.label) + "</b> " + (isKey(b) ? '<span class="pvtag k">★ Key</span>' : '<span class="pvtag w">👁 Watch</span>') + '<div class="ttl">' + esc(tc(b.short_title) || b.title) + "</div></td><td>" + CH[ch] + "</td><td><b>" + (t ? t[5] + "–" + t[6] : "—") + "</b></td><td>" + (t ? t[2] : "") + "</td><td>" + (t ? (pass ? '<span class="pvpill l4">Predicted to pass</span>' : '<span class="pvpill l0">Predicted to fall short</span>') : "") + '</td><td><button type="button" class="pvbtn" data-pv="' + esc(b.id) + '">Members ▸</button></td></tr>';
        }).join("") + "</tbody></table></div>";
    }
    el.innerHTML = h + howText();
  };
})(typeof window !== "undefined" ? window : globalThis);
