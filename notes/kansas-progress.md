# Kansas tab (Aligned site only) — progress notes

Asked by Earl, Dec 10 2026, 2:00 PM CT: "Only for the Aligned version… one large tab at the top for Missouri and one for Kansas. Exact same functions on both."
Steer, 2:01 PM CT: "leave out the vote history for now please" → no Kansas roll-call votes, no Kansas predictions or accuracy test.

## Done
- Big Missouri | Kansas tabs at the very top (Aligned gray/gold). Missouri = default, unchanged. Kansas = `?state=ks`. Old `?tab=`/`?stat=` links open Missouri.
- `fetcher/kansas.py` builds `site/data/ks/` from kslegislature.gov only (bill_status + members API, subject index, bill pages for text and
  supplemental notes, hearing lines in the official history). Runs in the hourly workflow after the Missouri fetch. No secret needed.
- Kansas: cards/statuses/8-step progress bar, six stat boxes ("Passed both chambers" in place of "Truly agreed"), search + filters,
  Key/Watch + combined view, positions/weights, sync + copy-link, dark mode, phone layout, hearings calendar, live House/Senate video links.
- "Joint resolutions" tab is "Concurrent resolutions" (HCR/SCR) on Kansas.
- Predictions tab on Kansas: "Kansas vote predictions are coming later." Scorecard: Kansas votes not loaded yet (positions still save).
- Sync: same gist + file; Kansas in `sessions["ks-<year>"]`, browser storage `ks-leg-*-<year>`. Each state touches only its own sections.
  The original Missouri tracker (unchanged) keeps the Kansas section intact (tested with its real files, read-only copy).
- Biennium: the API serves the current biennium; until 2027–2028 bills exist the tab previews the real 2025–2026 bills (banner) and switches automatically.
- Tests: tests/test_kansas.py, tests/test_kansas_ui.py; branding test allows Kansas, still blocks "Missouri Strategies".

## Known gaps / later
- Kansas roll-call votes, predictions, accuracy test (deferred on purpose). Hooks: `STATES.ks.votes/predictions` in template.html,
  placeholders `data/ks/votes.json` (`deferred`) and `data/ks/predictions.json` (`coming_later`).
- Most Kansas bills are sponsored by committees, so they have no party (party filter only applies to member-sponsored bills).
- Bill pages (text links + supplemental notes) are read for up to 400 changed bills a run, so the first few runs fill them in.
- Kansas marks made during the 2025–2026 preview are kept under `ks-2025` and don't carry into 2027–2028 (same as Missouri year to year).
- The original Missouri tracker writes a few harmless, unused browser-storage entries named like `mo-leg-keys-ks-2027` when it syncs a gist that has a Kansas section.
