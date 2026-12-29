## Missouri | Kansas tabs (Dec 10, 2026)
Two large tabs at the very top switch between **Missouri** (the default, unchanged) and **Kansas**
(`?state=ks`, e.g. https://earlsimms.github.io/aligned-mo-bill-tracker/?state=ks). Old `?tab=` and `?stat=` links still open Missouri.
Kansas has the same features: hourly updates, bill cards and statuses, the six clickable stat boxes, search and filters,
★ Key / 👁 Watch (they turn each other off) and the combined Key + Watch view, positions and weights, private sync and
the copy-link backup, dark mode and the phone layout. Kansas starts with no Key bills (`config_ks.json`).

- **Data:** only the official Kansas Legislature website, kslegislature.gov: the public bill-status and legislator API
  (`/li/api/v13/rev-1/bill_status/`, `/members/`), the subject index (topics), and each bill's official page (bill-text
  PDF and the Kansas Legislative Research Department's supplemental note, used as the official summary). Hearings come from the
  "Hearing: …" entries in each bill's official history. No LegiScan, no third-party aggregators, no API key or secret.
  Builder: `fetcher/kansas.py` → `site/data/ks/`. Bill pages are read for changed bills only (up to 400 a run), so the first
  runs fill in text links and notes over a few hours.
- **Biennium:** Kansas runs two-year sessions. The API always serves the current biennium; until 2027–2028 bills are posted
  the Kansas tab shows the real 2025–2026 bills with a clear PREVIEW banner and switches by itself on the first run that finds 2027–2028 bills.
- **Not yet (on purpose):** Kansas roll-call vote history, Kansas vote predictions and their accuracy test. The Predictions tab says
  "Kansas vote predictions are coming later" and the Scorecard says Kansas votes aren't loaded yet (positions and weights already save and sync).
  To add later: write `site/data/ks/votes.json` / `predictions.json` in the Missouri format and set `votes`/`predictions` to true for `ks` in `STATES` (template.html).
- **Sync:** same secret Gist and file. Missouri marks stay in the plain-year sections (`"2027"`); Kansas marks go in their own
  `"ks-<first year of the biennium>"` section (`"ks-2027"`, or `"ks-2025"` during the preview). Browser storage names are `ks-leg-keys-<year>` etc.
  Each state only reads and writes its own sections; the original Missouri tracker keeps working and leaves the Kansas section alone.
- Tests: `tests/test_kansas.py` (builder, offline on saved official data) and `tests/test_kansas_ui.py` (tabs, features, sync both ways).

## Stat boxes at the top link to their bills (Dec 10, 2026)

The six totals at the top (**Bills filed**, **In committee**, **Passed first chamber**, **Truly agreed & finally passed**, **Signed by Governor**, **Changed today**) are buttons. Click one (or focus it and press Enter or Space) to see exactly the bills that number counts, in the normal bill list. The list uses the same rules as the numbers, so the count above the list matches the box. The box you picked gets an outline and a "✓ Showing these bills" line, and a bar above the list says which filter is on, with a **✕ Clear filter** button. Clicking the same box again also clears it, and so does clicking a top tab.

Each filtered view has a shareable link in the same style as `?tab=`: `?tab=all&stat=filed`, `?stat=committee`, `?stat=passed`, `?stat=agreed`, `?stat=signed`, `?stat=changed` (`?stat=` alone also works; it opens all bills, not only Key bills). Clicking a box clears any search or dropdown filters that were set, so the list matches the box. Test: `python3 tests/test_stat_links.py`.

# Aligned MO Bill Tracker (Missouri General Assembly)

A card dashboard of every Missouri House and Senate bill and joint resolution, in Aligned's branding: key-bill stars, Watch,
Supported/Opposed positions, New bills, legislator scorecards (printable), Predicted votes, and private sync. Live at
https://earlsimms.github.io/aligned-mo-bill-tracker/ (repo earlsimms/aligned-mo-bill-tracker). Updates hourly January–May and hourly 7 AM–9 PM Central in December.

This is an Aligned-branded copy of earlsimms/mo-legislature-2027 (same data pipeline, same features). The two trackers are independent:
separate repos and separate scheduled runs, but they share one private sync (same secret Gist and same browser storage keys, see below), so key stars, Watch, positions and weights are identical on both. Missouri only.

## Aligned branding
Follows *Aligned Brand Standards* (Jan 2018): Yellow `#F7AA00`, Dark Gray `#545960`, Medium Gray `#A8AAAF`, Aqua `#A8D1BF`, Warm Red `#F44702`.
Fonts from Google Fonts: **Bitter** (headlines), **Raleway** (body), **Montserrat** (subheads, buttons, callouts); subheads use the yellow ◢ bullet.
The header is brand Dark Gray with the dark-background logo. Dark text (`#33363b`) is used on yellow, never white, so it stays readable in light and dark mode.
`branding/*.png.b64` hold the logos as base64 text so the repo has no binary files: `aligned-logo-dark` (header), `aligned-logo-light` (printed scorecards), `aligned-mark-128` (favicon, the logomark alone).
They were made from `Aligned_Logo.png` (2387×375, with the tagline): background removed, then re-colored for the dark version the way the brand standards show it (yellow becomes white, gray becomes yellow).
`tests/test_branding.py` checks the colors, fonts, logo proportions, favicon and text contrast.

## What's here
| Path | What it does |
|---|---|
| `config.json` | Session year/code, default key bills, Grok model. Set to 2027 with a 2026 `fallback`: the page shows 2026 (PREVIEW banner) until the first 2027 bills are posted, then switches to 2027 by itself and the banner goes away. |
| `fetcher/` | Python fetcher. `python3 -m fetcher.fetch` writes `site/data/bills.json` (page), `votes.json` (scorecard roll calls), `full.json` (cache + "changed" baseline), `digest.html` / `digest.md`, `summaries.json`. |
| `site/template.html` → `build_page.py` → `site/index.html` | The page; `build_page.py` inlines the logos and favicon as data URIs. |
| `.github/workflows/update.yml` | Hourly January–May, hourly 7 AM–9 PM Central in December, plus on push and manual run. Deploys to the `gh-pages` branch. |
| `history/` | Past sessions (2021–2026) fetched once by `python3 -m fetcher.history 2021 … 2026` and committed: `votes-YYYY.json` (every House and Senate floor roll call, same format as `votes.json`) and `bills-YYYY.json` (title, sponsor, official subject headings). `model.json` = fitted Predicted-votes model + backtest numbers (`python3 -m fetcher.predict backtest`). |
| `tests/` | Offline parser tests (archived hearing pages), key-sync / position / scorecard tests (`node tests/test_key_sync.js`, `node tests/test_scorecard.js`, `python3 tests/test_scorecard_ui.py`, `python3 tests/test_branding.py`, …) using fixed data and a mocked GitHub Gist API. |

Run locally: `pip install beautifulsoup4 lxml curl_cffi pymupdf numpy`, then
`python3 -m fetcher.fetch && python3 build_page.py && cd site && python3 -m http.server` → http://localhost:8000
(`?theme=dark`, `?tab=moving|cal|house|senate|jr|score|pred`, `?tab=key,watch` (Key and Watch together), `?tab=all` and `?pv=SB1` (open a bill's predicted votes) work in the URL).

## Data sources (all official, no API keys)
- **House:** `documents.house.mo.gov/xml/{YY}{n}-BillList.XML` + one XML per bill (actions, sponsor, subjects, bill text, summaries,
  next hearing, floor calendar) and the member XMLs (party). The House asks for no more than one pull every 30 minutes; we pull hourly.
- **Senate:** `senate.mo.gov/BillTracking/Bills/BillList`, each bill's BillInformation page, its Actions and Bill Text panels,
  the senator pages (party/district), and the Senate topical index (topics). Actions/text are re-downloaded only when a bill's
  status/LR number/journal page changes or every 12 hours.
- **Hearings:** `house.mo.gov/HearingsTimeOrder.aspx` and `senate.mo.gov/HearingsSchedule/hrings.htm` (empty between sessions). If the House schedule is unavailable, the tracker uses the House's official upcoming-hearings XML export on documents.house.mo.gov (271-UpcomingHearingList.xml for the 2027 regular session).
- **Watch / listen (verified November 11, 2026):** House live video via Sliq for the chamber (plus audio-only), Hearing Rooms 1, 3, 5, 6, 7 and the
  Joint Committee Room (listed on `house.mo.gov/HearingRoomFeeds.aspx`; Hearing Room 4 has no feed). House archive video index.
  Senate live **audio only** at `chamber.senate.mo.gov/` (chamber, lounge, Committee Rooms 1 and 2) and the Senate floor audio archive
  (one mp3 per session day, linked on bill cards for the days the bill was on the Senate floor).

## Key bills
Default list in `config.json` → `key_bills` (2027; none picked yet) and `fallback.key_bills` (2026: SB 1442, HB 2872). Bill numbers restart each session, so each session has its own list and stars are saved per session. Anyone can star/unstar on a card; that's saved in their browser (localStorage).

### Sync stars across computers (optional, private)

**Sync covers Key bills and watched bills both** (Dec 10, 2026). Watched bills are uploaded to the secret Gist under `sessions.{year}.watch`, downloaded on connect and whenever the tab gets focus, merged newest-change-wins per bill, and un-watching is saved in `del` with a timestamp so removals sync. They also travel in the copy-link backup and between this tracker and the Aligned tracker. If one copy has a bill as Key and another as Watch, Key wins. The header button, dialog title, connected label and copy-link button now say "Key and watched bills". Checked end to end with three separate browser profiles across both sites by `python3 tests/test_key_watch_sync.py`.
Chrome does not sync `localStorage`, so stars on one computer do not appear on another by themselves. **Sync my Key and watched bills** in the header is optional:

1. Sign in to GitHub and open [the new-token page](https://github.com/settings/personal-access-tokens/new).
2. Name the token (for example “Bill tracker key bills”) and pick an expiration (90 days is fine).
3. Resource owner: your own account. Repository access: “No access” if you see it (this does not need a repository); otherwise “Public repositories.”
4. Under Account permissions, set **Gists** to **Read and write**. Leave every other permission as No access.
5. Generate the token, copy it, and paste it into the dialog. It is stored only in that browser, never in this repository, the page address, or the server.

The page then finds or creates a **secret** Gist named with the description “Missouri General Assembly Bill Tracker — private key bills” (file `mo-bill-tracker-key-bills.json`). The second computer uses the same steps and the same GitHub account; it finds that Gist by the description. Each person who connects uses their own token and their own Gist, so you only ever see your own stars. Disconnect clears the token from that browser; the stars stay there.

If you don’t see a Gists permission, use a [classic token](https://github.com/settings/tokens/new?scopes=gist&description=Bill%20tracker%20key%20bills) and check only the **gist** scope.

Without a token, **Copy my Key and watched bills link** puts your stars in the URL hash. Opening the link on another computer offers to merge them. Anyone who has that link could import those stars, so treat it like a private note. Visitors who never use Sync keep their stars only in their own browser.

## Top tabs: ★ Key bills and 👁 Watch can be on together
The **★ Key bills** and **👁 Watch** buttons at the top are toggles, and both can be on at the same time (this is only about these top buttons; the Key and Watch buttons on each bill card are still mutually exclusive).
- **Both on:** one screen with two labeled sections, **★ Key bills** first and then **👁 Watched bills**, each with its count. (A bill is never both, so nothing appears twice.)
- **One on:** only that list. **Both off:** all bills.
- The other tabs (New bills, House, Senate, …, Scorecard, Predictions) are single-select: clicking one clears the Key and Watch toggles.
- A toggle that is on looks pressed and has `aria-pressed="true"`. The counts on the buttons stay.
- **Links:** `?tab=key,watch` opens both (either order works). The old `?tab=key` and `?tab=watch` links still work. `?tab=all` shows every bill. Clicking the toggles updates the address, so the link can be copied or bookmarked. With no `tab` in the address the page opens on ★ Key bills, as before.
- The 🔮 Predictions tab is unchanged and still lists key and watched bills.

## Watch (👁)
Every bill card has a **👁 Watch** button directly to the right of the ★ Key star (the two stay side by side; on narrow cards they wrap together under the status badge). **Key and Watch are mutually exclusive:** turning on ★ Key turns off 👁 Watch on that bill, and turning on 👁 Watch turns off ★ Key. Both changes are saved with the same timestamp, so they sync to your other computers and to the Aligned tracker (same secret Gist). If older saved data (this browser or the Gist) has a bill marked as both, ★ Key wins and 👁 Watch is removed, and that cleanup is saved with a timestamp that beats the old watch entry, so it syncs too. An older open tab that adds the watch back without turning Key off is resolved to Key again the next time the data is merged.
- The **👁 Watch** tab, right after ★ Key bills, lists only watched bills (with a count). `?tab=watch` opens it directly.
- Watched bills are private to each visitor, saved per session year in localStorage `mo-leg-watch-{year}` as `{add, del, ts}` (same shape as the stars), and synced through the same secret Gist under `sessions.{year}.watch`. The newest change wins for each bill; un-watching is saved in `del` with a timestamp, so removals sync. Older Gists without `watch` keep working and are not changed until something is watched. **Copy my Key and watched bills link** includes watched bills.
- **Scorecard rule:** a bill counts on the scorecard if you marked it Supported or Opposed, unless it is watched. Watched bills are never key and never scored; ★ Key bills and Supported/Opposed bills that aren't watched still count. A roll call covering several bills is left out only if every bill on it is watch-only. Stars themselves never decided scoring (before this change every Supported/Opposed bill counted).

## Position (Supported / Opposed / Neutral)
Each card has a **Position** dropdown under its bill number, with the options No position (the default), Supported, Opposed and Neutral. A card with a position also shows a small label next to the dropdown: “✓ Supported” (green), “✕ Opposed” (red) or “● Neutral” (indigo). The label spells out the word and adds a symbol, so it does not rely on color alone, and it has dark-mode colors.

The **Position** filter in the controls row (All positions / Supported / Opposed / Neutral / No position) works together with the tabs (including New bills and Key bills), search and the other filters.

Positions are private to each user, like the stars. They are saved in that browser (localStorage `mo-leg-pos-{year}`, one list per session). If you connect **Sync my Key and watched bills**, they go into the same secret Gist file as the stars, under `sessions.{year}.positions`, for example `{"HB31": {"p": "supported", "ts": 1733600000000}}`. Setting a position back to No position is saved as `{"p": "", "ts": …}`, so the removal syncs too. When two copies disagree, the newest change wins for each bill; if the timestamps are equal, the copy in this browser is kept. Existing Gists that only have stars keep working, and an empty `positions` entry is not written. **Copy my Key and watched bills link** also includes positions.

## Official bill summaries (every card)
Each card shows the chamber's own published summary for the bill's most current version, labeled with that version
(Introduced, Committee, Perfected, Senate Substitute, Truly Agreed and Finally Passed, …). Text is not rewritten.
- House: the latest summary PDF listed in the bill's XML (`documents.house.mo.gov/billtracking/bills{code}/sumpdf/…`), converted with
  PyMuPDF (falls back to `pdftotext -layout`), paragraphs kept. PDF text is cached by URL (`site/data/official_summaries_cache.json`), so only new versions download.
- Senate: the first (current) entry of the bill's Summaries panel on senate.mo.gov.
The card shows a short preview; "Read full summary" loads the complete text from `site/data/summaries-full.json` (loaded only on first
expand) and links to the official PDF / Senate bill page. `?open=HB1696` in the URL opens one bill's summary.
House appropriations bills (HB 2–20, HB 2002–2020 in 2026) have no House summary, so their cards say "No official summary posted yet."

## Grok summaries (optional, off)
`fetcher/summaries.py` can send the official summary of key bills to xAI Grok (`https://api.x.ai/v1/chat/completions`). It runs only if
`summaries.enabled` is true in config.json and the `XAI_API_KEY` repository secret exists; cards show it only if `show_on_cards` is also true.

## Daily digest
Each run writes `site/data/digest.html` (email-ready) and `digest.md`: key bills changed in the last 24 hours + key-bill hearings in the next
7 days. Nothing is sent. Delivery options to decide: (a) a once-a-day GitHub Actions step that emails `digest.html` through an SMTP/SendGrid
secret, or (b) a Grok Bot routine that reads the published `digest.html` each morning and emails it.

## New bills tab
The **New bills** tab shows bills filed or prefiled in the last 48 hours, newest first, with the filed date on each card.
- Both chambers publish a filed/prefiled **date without a time** (House bill XML `PubDate` on the "Prefiled (H)" / "Introduced and Read First Time (H)" action; Senate Actions panel "Prefiled" / "S First Read"). So a bill counts when its official filed date is **today or yesterday, Central Time**; a small note on the tab says so.
- If a bill has no official filed date, the tab falls back to `first_seen`, a timestamp saved in `data/full.json` on gh-pages and carried forward each run. It is only set for bills that appear after the session already has a saved baseline, so the first run (or a session switch) never marks every existing bill as new.
- Empty state: "No new bills in the last 48 hours."

## Scorecard tab (legislator scores from your positions)
The **📊 Scorecard** tab scores every legislator on recorded floor votes, using **your own** Supported/Opposed positions and weights. It recalculates instantly when you change a position or weight, and whenever a new run adds votes.
- **What counts:** only bills you mark Supported or Opposed, and only these floor votes (`scored_by_default` in `data/votes.json`): perfection, third reading (incl. conference version), final passage, conference committee reports, Senate/House changes adopted, adoption (resolutions), veto overrides. Amendments, previous question, emergency clauses, quorum calls, journal approval and other procedural votes are not scored. A vote that was successfully reconsidered is dropped (the new vote replaces it). A single roll call on several bills you gave different positions is skipped.
- **Score** = weighted matches ÷ weighted Yes/No votes cast. A Yes on a Supported bill or a No on an Opposed bill is a match. Absent and Present are shown separately and never count against the member. Members are scored only on votes in their own chamber.
- **Weights:** each bill has a weight 1–5 (default 1), set on the bill card next to Position (appears once the bill is Supported/Opposed) or in the Scorecard tab's "Bills with floor votes" list. In a legislator's detail view each vote has its own weight dropdown ("Bill weight (n)" or 1–5) to override one vote. If a roll call covers several bills, the largest bill weight applies.
- **Private and synced:** weights are saved in localStorage `mo-leg-wt-{year}` and in the same secret Gist as stars and positions under `sessions.{year}.weights`, e.g. `{"HB31": {"w": 3, "ts": …}, "vote:H2027-012-004": {"w": 5, "ts": …}}`. Removing a per-vote override is saved as `w: 0` and a bill weight reset is saved as `w: 1`, so removals sync. Newest change wins per key; older Gists without weights keep working. **Copy my Key and watched bills link** includes weights.
- **Views:** member list with chamber, party, search and sort filters, **Download CSV**, and **Print all scorecards** (one Aligned-branded page per legislator). Clicking a member shows every scored vote (bill, stage/motion, date, their vote, match/miss, weight, journal page and House roll-call PDF), with **Print scorecard** and a per-member CSV.

### Vote data (`fetcher/votes.py` → `site/data/votes.json`)
- **House:** each roll-call PDF `documents.house.mo.gov/billtracking/bills{code}/rollcalls/{day}.{n}.pdf` (member votes, bill, calendar stage, motion) plus the House journal PDF `.../jrnpdf/jrn{day}.pdf` (journal page and "adopted" vs "finally passed" wording). Members from `{code}-MemberList.xml`.
- **Senate:** the daily journal PDFs listed on `senate.mo.gov/journallist/` (roll calls with each senator's vote, motion text, journal page). Members from `senate.mo.gov/Senators/`.
- Every roll call's member votes are checked against the printed totals. Runs are incremental: only new journal days plus the last 2 days (journals get corrected) are read; the rest is carried forward from gh-pages. A new session starts a fresh file.
- Members who left mid-session stay on the scorecard as "former" members. Duplicate last names are told apart by the district printed in the roll call.

## Predicted votes (🔮)
Every bill card has a **🔮 Predicted votes** row (predicted Yes–No in each chamber, chamber that votes next first).
**Members ▸** opens every legislator's prediction — Likely Yes / Lean Yes / Toss-up / Lean No / Likely No, chance of a yes vote,
and one or two plain-English reasons — sortable and filterable by chamber, party and label. The **🔮 Predictions** tab lists your
key and watched bills. Built by `fetcher/predict.py` on every run (`site/data/predictions.json` + `site/data/pred/{bill}.json`)
from official roll calls only:
1. **Topic:** how the member (and their party) voted on past bills with the same official subject headings, title words and
   RSMo chapters. Rule-based; `TOPIC_TAGGER` in `predict.py` is the hook for optional AI tagging later (off, no AI calls).
2. **Party:** party's record on bills from the sponsor's party, on this sponsor's bills, on this kind of motion; sponsor/co-sponsor; agreement with the sponsor.
3. **Bloc:** closest allies by pairwise agreement on contested votes (their earlier votes on the bill, their topic leanings).
4. **Same bill:** the member's own earlier floor vote on the bill and the other chamber's vote (via the left–right scale).
   Committee votes are not published as data by either chamber, so they are not used.
5. **Ideology:** one-dimensional left–right score from the first SVD component of all contested roll calls, and how that scale split past votes on the same topics.

A logistic model (separate weights for Democrats) combines them. **Backtest** (trained on 2022–2025, every 2026 floor vote predicted
with results hidden, earlier 2026 votes used as they happened): 88.8% of 57,688 individual votes right vs 86.1% for
"everyone votes yes"; on contested roll calls (≥10% against the majority) 81.6% vs 74.3%
(knowing exactly how each party split would give 86.5%). Each signal alone on contested votes: topic 77.9%,
party 76.6%, bloc 77.5%, same bill 78.2%, ideology 75.4%. The only tuning was the
regularization strength, picked on 2025. New members (fewer than 5 past floor votes) lean on party and allies and are marked lower confidence.
2027 predictions use the model refit on 2022–2026 and update every run as 2027 roll calls arrive.

## Known limits
- Party is blank for a few House sponsors who are no longer in the House member list (for example, a member who left mid-term).
- "Changed today" compares with the previous fetch, so the first run after a reset shows no badges.
- Scorecard: Senate vote ids are the journal day + order of the roll call in that journal, so if the Senate reposts a journal with a roll call added or removed, a per-vote weight override on that day could move to a neighboring vote. Stage/motion labels come from the official text and can be generic for unusual motions.
- House archive video can't be deep-linked to a specific day (the Sliq archive loads by script), so cards link to the archive index.
