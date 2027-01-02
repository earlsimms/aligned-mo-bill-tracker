/* Private key-bill sync: each visitor's stars stay in their browser, and
   optionally in a secret GitHub Gist that only their account can see.
   The token is stored only in localStorage — never in the URL, the gist, or logs. */
(function (global) {
  var DESC = "Missouri General Assembly Bill Tracker — private key bills";
  var FILE = "mo-bill-tracker-key-bills.json";
  var TOKEN_KEY = "mo-leg-gist-token";
  var GIST_ID_KEY = "mo-leg-gist-id";
  var API = "https://api.github.com";
  var HASH_PREFIX = "keys=v1.";
  var hooks = {};
  var pushTimer = null;
  var chain = Promise.resolve();

  function norm(s) {
    s = s || {};
    var out = { add: [], del: [], ts: {} };
    var seenA = {}, seenD = {};
    (Array.isArray(s.add) ? s.add : []).forEach(function (id) {
      id = String(id || "");
      if (id && !seenA[id]) { out.add.push(id); seenA[id] = 1; }
    });
    (Array.isArray(s.del) ? s.del : []).forEach(function (id) {
      id = String(id || "");
      if (id && !seenA[id] && !seenD[id]) { out.del.push(id); seenD[id] = 1; }
    });
    var ts = s.ts && typeof s.ts === "object" ? s.ts : {};
    out.add.concat(out.del).forEach(function (id) {
      var n = +ts[id];
      if (n) out.ts[id] = n;
    });
    // positions: {billId: {p: "supported"|"opposed"|"neutral"|"", ts}}  ("" = cleared back to no position)
    var pos = normPos(s.positions);
    if (Object.keys(pos).length) out.positions = pos;
    // scorecard weights: {billId: {w: 1-5, ts}} and per-vote overrides {"vote:<voteId>": {w: 1-5|0, ts}}
    // (0 = override removed, back to the bill weight)
    var w = normW(s.weights);
    if (Object.keys(w).length) out.weights = w;
    // watched bills (not key, not scored): {add: [...], del: [...], ts: {id: ms}}, same shape as stars
    var wt = normList(s.watch);
    if (wt.add.length || wt.del.length) out.watch = wt;
    return out;
  }

  /* add/del/ts list, like the stars */
  function normList(s) {
    s = s || {};
    var out = { add: [], del: [], ts: {} };
    var seenA = {}, seenD = {};
    (Array.isArray(s.add) ? s.add : []).forEach(function (id) {
      id = String(id || "");
      if (id && !seenA[id]) { out.add.push(id); seenA[id] = 1; }
    });
    (Array.isArray(s.del) ? s.del : []).forEach(function (id) {
      id = String(id || "");
      if (id && !seenA[id] && !seenD[id]) { out.del.push(id); seenD[id] = 1; }
    });
    var ts = s.ts && typeof s.ts === "object" ? s.ts : {};
    out.add.concat(out.del).forEach(function (id) {
      var n = +ts[id];
      if (n) out.ts[id] = n;
    });
    return out;
  }

  /* Weights are whole numbers 1-5 (per-vote overrides may be 0 = removed). */
  function normW(w) {
    var out = {};
    if (!w || typeof w !== "object") return out;
    Object.keys(w).forEach(function (id) {
      var v = w[id];
      if (!id || !v || typeof v !== "object") return;
      var n = Math.round(+v.w);
      if (!(n >= 0 && n <= 5)) return;
      if (n === 0 && id.indexOf(VOTE_PREFIX) !== 0) return;
      out[id] = { w: n, ts: +v.ts || 0 };
    });
    return out;
  }

  var VOTE_PREFIX = "vote:";

  /* Last change wins per key. Ties keep "a" (the local copy). */
  function mergeW(a, b) {
    a = normW(a); b = normW(b);
    var out = {};
    Object.keys(a).concat(Object.keys(b)).forEach(function (id) {
      if (out[id]) return;
      var x = a[id], y = b[id];
      if (!x) out[id] = y;
      else if (!y) out[id] = x;
      else out[id] = (y.ts > x.ts) ? y : x;
    });
    return out;
  }

  var POS_VALUES = ["supported", "opposed", "neutral"];
  function normPos(p) {
    var out = {};
    if (!p || typeof p !== "object") return out;
    Object.keys(p).forEach(function (id) {
      var v = p[id];
      if (!id || !v || typeof v !== "object") return;
      var val = POS_VALUES.indexOf(v.p) >= 0 ? v.p : "";
      out[id] = { p: val, ts: +v.ts || 0 };
    });
    return out;
  }

  /* Last change wins per bill. Ties keep "a" (the local copy). */
  function mergePos(a, b) {
    a = normPos(a); b = normPos(b);
    var out = {};
    Object.keys(a).concat(Object.keys(b)).forEach(function (id) {
      if (out[id]) return;
      var x = a[id], y = b[id];
      if (!x) out[id] = y;
      else if (!y) out[id] = x;
      else out[id] = (y.ts > x.ts) ? y : x;
    });
    return out;
  }

  function inList(arr, id) { return (arr || []).indexOf(id) >= 0; }

  /* Last-change wins per bill for add/del lists (stars, watched bills). When neither side
     has a timestamp (old localStorage), take the union of adds; a deletion only sticks if
     the other side did not also add that bill. */
  function mergeList(a0, b0) {
    var a = normList(a0), b = normList(b0);
    var ids = {}, out = { add: [], del: [], ts: {} };
    a.add.concat(a.del, b.add, b.del).forEach(function (id) { ids[id] = 1; });
    Object.keys(ids).forEach(function (id) {
      var at = a.ts[id] || 0, bt = b.ts[id] || 0;
      var add, del, ts = Math.max(at, bt);
      if (at === 0 && bt === 0) {
        add = inList(a.add, id) || inList(b.add, id);
        del = !add && (inList(a.del, id) || inList(b.del, id));
      } else {
        var src = bt > at ? b : a;
        add = inList(src.add, id);
        del = !add && inList(src.del, id);
      }
      if (add) out.add.push(id);
      else if (del) out.del.push(id);
      if (ts) out.ts[id] = ts;
    });
    return out;
  }

  /* Last-change wins per bill. When neither side has a timestamp (old
     localStorage), take the union of adds; a deletion only sticks if the
     other side did not also add that bill. */
  function mergeKeys(a, b) {
    var pa = a && a.positions, pb = b && b.positions;
    var wa = a && a.weights, wb = b && b.weights;
    var ta = a && a.watch, tb = b && b.watch;
    a = norm(a); b = norm(b);
    var out = mergeList(a, b);
    var pm = mergePos(pa, pb);
    if (Object.keys(pm).length) out.positions = pm;
    var wm = mergeW(wa, wb);
    if (Object.keys(wm).length) out.weights = wm;
    var tm = mergeList(ta, tb);
    if (tm.add.length || tm.del.length) out.watch = tm;
    resolveExclusive(out); // Key and Watch are exclusive: Key wins
    return out;
  }

  /* Key ★ and Watch 👁 are mutually exclusive; when a bill is in both, Key wins.
     Called after every merge and when local data is loaded. For each bill in key.add and watch.add:
     move it from watch.add to watch.del and give that removal a timestamp that beats the watch add on both
     computers (max of the two lists' timestamps for the bill, plus 1). So the cleanup wins a later merge with
     the other side's copy and gets written to the Gist; an old tab that re-adds the watch without a newer
     timestamp loses again. Returns the list of bills whose watch was removed. */
  function resolveExclusive(sess) {
    if (!sess || !sess.watch) return [];
    var removed = [];
    sess.watch.add.slice().forEach(function (id) {
      if (!inList(sess.add, id)) return;
      sess.watch.add = sess.watch.add.filter(function (x) { return x !== id; });
      if (!inList(sess.watch.del, id)) sess.watch.del.push(id);
      sess.watch.ts = sess.watch.ts || {};
      sess.watch.ts[id] = Math.max(+sess.watch.ts[id] || 0, +(sess.ts && sess.ts[id]) || 0) + 1;
      removed.push(id);
    });
    if (!sess.watch.add.length && !sess.watch.del.length) delete sess.watch;
    return removed;
  }

  function toB64(s) {
    if (typeof btoa === "function") return btoa(unescape(encodeURIComponent(s)));
    return Buffer.from(s, "utf8").toString("base64");
  }
  function fromB64(s) {
    if (typeof atob === "function") return decodeURIComponent(escape(atob(s)));
    return Buffer.from(s, "base64").toString("utf8");
  }
  function b64url(s) {
    return toB64(s).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  }
  function unb64url(s) {
    s = String(s || "").replace(/-/g, "+").replace(/_/g, "/");
    while (s.length % 4) s += "=";
    return fromB64(s);
  }

  function encodeHash(sessions) {
    var payload = { v: 1, sessions: {} };
    Object.keys(sessions || {}).forEach(function (year) {
      payload.sessions[year] = norm(sessions[year]);
    });
    return HASH_PREFIX + b64url(JSON.stringify(payload));
  }

  function decodeHash(hash) {
    var h = String(hash || "").replace(/^#/, "");
    var i = h.indexOf(HASH_PREFIX);
    if (i < 0) return null;
    try {
      var data = JSON.parse(unb64url(h.slice(i + HASH_PREFIX.length).split("&")[0]));
      if (!data || !data.sessions) return null;
      var out = {};
      Object.keys(data.sessions).forEach(function (year) { out[year] = norm(data.sessions[year]); });
      return out;
    } catch (e) { return null; }
  }

  function countStars(sessions) {
    var n = 0;
    Object.keys(sessions || {}).forEach(function (y) { n += (sessions[y].add || []).length; });
    return n;
  }

  function getToken() {
    try { return localStorage.getItem(TOKEN_KEY) || ""; } catch (e) { return ""; }
  }
  function setToken(t) {
    t = String(t || "").trim();
    if (!t) return;
    localStorage.setItem(TOKEN_KEY, t);
  }
  function getGistId() {
    try { return localStorage.getItem(GIST_ID_KEY) || ""; } catch (e) { return ""; }
  }
  function setGistId(id) {
    if (id) localStorage.setItem(GIST_ID_KEY, id);
    else localStorage.removeItem(GIST_ID_KEY);
  }
  function clearToken() {
    localStorage.removeItem(TOKEN_KEY);
    localStorage.removeItem(GIST_ID_KEY);
  }

  function redact(s) {
    var t = getToken();
    s = String(s == null ? "" : s);
    if (t && s.indexOf(t) >= 0) s = s.split(t).join("[token]");
    return s;
  }

  function status(state, msg) {
    if (hooks.onStatus) hooks.onStatus(state, msg || "");
  }

  function api(path, opts) {
    opts = opts || {};
    var token = getToken();
    if (!token) return Promise.reject(new Error("No token"));
    var headers = {
      "Accept": "application/vnd.github+json",
      "Authorization": "Bearer " + token,
      "X-GitHub-Api-Version": "2022-11-28"
    };
    if (opts.body) headers["Content-Type"] = "application/json";
    return fetch((hooks.apiBase || API) + path, {
      method: opts.method || "GET",
      headers: headers,
      body: opts.body ? JSON.stringify(opts.body) : undefined
    }).then(function (r) {
      if (r.status === 204) return { ok: true, status: 204, data: null };
      return r.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = { message: text }; }
        if (!r.ok) {
          var err = new Error((data && data.message) ? redact(data.message) : ("GitHub request failed (" + r.status + ")"));
          err.status = r.status;
          throw err;
        }
        return { ok: true, status: r.status, data: data, headers: r.headers };
      });
    });
  }

  function listAllGists() {
    var out = [], page = 1;
    function next() {
      return api("/gists?per_page=100&page=" + page).then(function (res) {
        var batch = res.data || [];
        out = out.concat(batch);
        if (batch.length === 100 && page < 10) { page += 1; return next(); }
        return out;
      });
    }
    return next();
  }

  function findGist() {
    var stored = getGistId();
    var byDesc = function (gists) {
      var withFile = null, any = null;
      gists.forEach(function (g) {
        if (g.description === DESC) {
          if (!any) any = g;
          if (g.files && g.files[FILE]) withFile = withFile || g;
        }
      });
      return withFile || any || null;
    };
    if (stored) {
      return api("/gists/" + stored).then(function (res) { return res.data; }).catch(function (e) {
        if (e.status === 404) {
          setGistId("");
          return listAllGists().then(byDesc);
        }
        throw e;
      });
    }
    return listAllGists().then(byDesc);
  }

  function gistSessions(gist) {
    var f = gist && gist.files && gist.files[FILE];
    var content = f && (f.content || "");
    if (!content && f && f.truncated && gist.id) {
      /* caller may refetch; treat as empty if the body is missing */
      return {};
    }
    if (!content) return {};
    try {
      var data = JSON.parse(content);
      var src = (data && data.sessions) ? data.sessions : {};
      var out = {};
      Object.keys(src).forEach(function (y) { out[y] = norm(src[y]); });
      return out;
    } catch (e) { return {}; }
  }

  function payloadFrom(sessions) {
    return JSON.stringify({ v: 1, updated: new Date().toISOString(), sessions: sessions || {} });
  }

  function year() { return String((hooks.getYear && hooks.getYear()) || ""); }

  function localSessions() {
    return (hooks.collectSessions && hooks.collectSessions()) || {};
  }

  function applySessions(sessions, currentOnly) {
    if (hooks.applySessions) hooks.applySessions(sessions, !!currentOnly);
  }

  function createGist(sessions) {
    return api("/gists", {
      method: "POST",
      body: {
        description: DESC,
        public: false,
        files: { "mo-bill-tracker-key-bills.json": { content: payloadFrom(sessions) } }
      }
    }).then(function (res) {
      if (res.data && res.data.id) setGistId(res.data.id);
      if (res.data && res.data.public) {
        /* should never happen; we always send public:false */
        status("error", "The Gist was not created as secret. Disconnect and try again.");
      }
      return res.data;
    });
  }

  function writeGist(gistId, sessions) {
    return api("/gists/" + gistId, {
      method: "PATCH",
      body: { files: { "mo-bill-tracker-key-bills.json": { content: payloadFrom(sessions) } } }
    }).then(function (res) { return res.data; });
  }

  function mergeAll(a, b) {
    var years = {}, out = {};
    Object.keys(a || {}).concat(Object.keys(b || {})).forEach(function (y) { years[y] = 1; });
    Object.keys(years).forEach(function (y) {
      out[y] = mergeKeys(a[y], b[y]); // also merges positions and weights (last change wins)
    });
    return out;
  }

  function pullAndMerge() {
    if (!getToken()) return Promise.resolve(null);
    var run = function () {
    status("busy", "Syncing…");
    return findGist().then(function (gist) {
      if (!gist) {
        return createGist(localSessions()).then(function () {
          status("ok", "Synced");
          return localSessions();
        });
      }
      setGistId(gist.id);
      var merged = mergeAll(localSessions(), gistSessions(gist));
      applySessions(merged);
      return writeGist(gist.id, merged).then(function () {
        status("ok", "Synced");
        return merged;
      });
    }).catch(function (e) {
      status("error", e && e.status === 401
        ? "The token was refused. Generate a new one and connect again."
        : (e && e.message ? redact(e.message) : "Sync error"));
      throw e;
    });
    };
    var done = chain.then(run, run);
    chain = done.catch(function () {});
    return done;
  }

  function schedulePush() {
    if (!getToken()) return;
    clearTimeout(pushTimer);
    pushTimer = setTimeout(function () {
      pullAndMerge().catch(function () {});
    }, 800);
  }

  function connect(token) {
    token = String(token || "").trim();
    if (!token) return Promise.reject(new Error("Paste a GitHub token first."));
    setToken(token);
    return pullAndMerge();
  }

  function disconnect() {
    clearTimeout(pushTimer);
    clearToken();
    status("off", "");
  }

  function attach(h) { hooks = h || {}; }

  global.MOKeySync = {
    DESC: DESC,
    FILE: FILE,
    TOKEN_KEY: TOKEN_KEY,
    GIST_ID_KEY: GIST_ID_KEY,
    HASH_PREFIX: HASH_PREFIX,
    norm: norm,
    mergeKeys: mergeKeys,
    resolveExclusive: resolveExclusive,
    mergePos: mergePos,
    normPos: normPos,
    mergeW: mergeW,
    normW: normW,
    mergeList: mergeList,
    normList: normList,
    VOTE_PREFIX: VOTE_PREFIX,
    POS_VALUES: POS_VALUES,
    mergeAll: mergeAll,
    encodeHash: encodeHash,
    decodeHash: decodeHash,
    countStars: countStars,
    getToken: getToken,
    setToken: setToken,
    clearToken: clearToken,
    getGistId: getGistId,
    setGistId: setGistId,
    gistSessions: gistSessions,
    attach: attach,
    connect: connect,
    disconnect: disconnect,
    pullAndMerge: pullAndMerge,
    schedulePush: schedulePush,
    redact: redact
  };
})(typeof window !== "undefined" ? window : globalThis);
