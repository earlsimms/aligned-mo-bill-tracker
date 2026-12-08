"""Official bill summaries, as published by each chamber (no rewriting).
House: the summary PDF for the bill's latest version (documents.house.mo.gov/billtracking/bills{code}/sumpdf/...), converted
       to text with PyMuPDF (or pdftotext -layout), paragraphs kept. Cached by PDF URL in site/data/official_summaries_cache.json.
Senate: the first (most current) entry of the bill's "Summaries" panel on senate.mo.gov, fetched in senate.py."""
import json
import os
import re
import subprocess
import tempfile
from .http import get, pmap


def pdf_to_paragraphs(pdf_bytes):
    """PDF -> paragraphs. Uses PyMuPDF (pip wheel, no system packages needed); falls back to poppler's pdftotext.
    Both give identical text after paragraph joining (checked on 118 House summary PDFs)."""
    try:
        import pymupdf
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        txt = "\n\n".join(b[4].strip() for page in doc for b in page.get_text("blocks", sort=True) if b[6] == 0)
        return layout_to_paragraphs(txt)
    except ImportError:
        pass
    with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
        f.write(pdf_bytes); f.flush()
        out = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", f.name, "-"], capture_output=True, text=True, timeout=60).stdout
    return layout_to_paragraphs(out)


def layout_to_paragraphs(txt):
    paras, cur = [], []
    for line in txt.replace("\f", "\n").splitlines():
        s = line.strip()
        if not s:
            if cur:
                paras.append(cur); cur = []
            continue
        cur.append(s)
    if cur:
        paras.append(cur)
    out = []
    for p in paras:
        t = ""
        for s in p:
            if not t:
                t = s
            elif t.endswith("-") and not t.endswith(" -") and not t.endswith("--"):
                t += s          # line broke right after a hyphen in a hyphenated word ("court-" + "appointed")
            else:
                t += " " + s
        out.append(re.sub(r"[ \t]+", " ", t))
    return "\n\n".join(out).strip()


def house(bills, cache_path, log, workers=6):
    try:
        cache = json.load(open(cache_path))
    except Exception:
        cache = {}
    todo = []
    for b in bills:
        sums = b.get("summaries") or []
        if not sums:
            continue
        latest = sums[-1]  # House XML lists summary versions oldest -> newest
        b["official_summary_version"] = latest["name"]
        b["official_summary_url"] = latest["url"]
        if latest["url"] not in cache:
            todo.append(latest["url"])
    errs = []

    def one(u):
        try:
            return u, pdf_to_paragraphs(get(u, binary=True))
        except Exception as e:
            errs.append(f"{u}: {e}")
            return u, None
    for u, t in pmap(one, sorted(set(todo)), workers):
        if t:
            cache[u] = t
    n = 0
    for b in bills:
        u = b.get("official_summary_url")
        if u and cache.get(u):
            b["official_summary"] = cache[u]
            n += 1
    used = {b.get("official_summary_url") for b in bills if b.get("official_summary_url")}
    if used:
        cache = {u: v for u, v in cache.items() if u in used}  # drop text for PDFs no longer shown (e.g. last session's)
    json.dump(cache, open(cache_path, "w"), separators=(",", ":"))
    offered = sum(1 for b in bills if b.get("official_summary_url"))
    if offered:
        log("house_summaries", n > 0, f"{n} bills with an official House summary ({len(todo)} PDFs downloaded this run, {len(errs)} failed)")
    else:
        log("house_summaries", True, "no official House summaries posted yet for this session (normal at the start of prefiling)")

    return n
