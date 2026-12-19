# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

**NYC Indoor Pool Finder** — a static React/Vite site listing NYC's 13 indoor public pools and their schedules, scraped from nycgovparks.org. Live at https://pools.thinkdesign.com/ on Netlify (repo `Think-Design-NYC/nyc-pool-finder`, Netlify's Git integration builds from `main`; the old GitHub Pages URL and thinkdesign.com/pools/ now redirect here).

**[HANDOFF.md](HANDOFF.md) is the authoritative deep-dive** — scraper field sources, SEO rationale, gotchas, open follow-ups. Read it before non-trivial work, and keep it current when you change how things work.

## Commands

```bash
npm run dev          # vite dev server
npm run build        # build to dist/ (also runs the SEO plugin: JSON-LD, fallback HTML, sitemap)
npm run preview      # serve the built dist/ (the ONLY way to exercise the service worker)
python3 scripts/make_icons.py   # regenerate public/icons/* (needs system python3 + Pillow)

# Scraper (Python; needs the venv — see below)
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # one-time setup
.venv/bin/python scraper.py    # rewrites nyc_pools_live.json + nyc_pools_meta.json
./scripts/refresh.sh           # scrape + sanity-check + commit + push (used by launchd/cron)
```

No test suite, no linter.

## Architecture

**Data is baked in at build time** — `App.jsx` imports `nyc_pools_live.json` directly; there is no runtime fetch. A data refresh is therefore a commit, which triggers a Netlify build (config in `netlify.toml`). `.github/workflows/deploy.yml` deploys nothing any more — it only runs a build check and publishes the GitHub Pages redirect page.

```
scraper.py            → nyc_pools_live.json + nyc_pools_meta.json (4 requests/pool:
                        facility, detail, and the schedule page twice — this week + next)
scripts/refresh.sh    → runs scraper, refuses to commit if <8 pools scraped
scripts/check_riverbank.py → compares the NYS Parks page for Riverbank with data/riverbank-watch.json
                        (run daily by scripts/watch_riverbank.sh under launchd, which opens a PR on a change)
netlify.toml          → Netlify build command, publish dir, headers, /pools/* → / 301
vite.config.js        → VitePWA: manifest, service worker, precache rules
scripts/make_icons.py → regenerates the PWA icon set (committed, not hand-made)
src/App.jsx           → filter state, imports the JSON, renders the UI
src/utils.js          → borough inference (zip prefix), activity regexes, day/time matching, poolAnchorId()
src/faq.js            → FAQ copy shared by UI and build-time SEO output
src/membership.js     → membership prices, hand-maintained (NOT scraped)
src/copy.js           → prose shared by UI and SEO output (CALL_AHEAD_NOTE)
src/html.js           → escapeHtml() for the build-time generators
src/nycMap.js         → generated map: borough outlines, OSM parks/water/subway/coast, MTA
                        stations, projection (scripts/make_map.py — also writes public/nyc-map.svg)
pool-schema.js        → schema.org PublicSwimmingPool node, shared (build-time only)
pool-page.js          → static HTML for one pool page (build-time only)
vite-plugin-seo.js    → build-time JSON-LD, no-JS fallback HTML injected into #root,
                        /pool/<slug>/index.html × 13, sitemap.xml
```

**The scraper cannot run in CI.** nycgovparks.org returns 403 to datacenter IPs; it runs on a residential IP. The primary Mac runs `refresh.sh` daily at 06:00 via launchd (no Raspberry Pi) from a dedicated clone, `../pool-finder-refresh/`, never from a checkout you develop in; since 2026-12-18 the primary is the Mac with this checkout at `Projects/nyc-pool-finder/`. The secondary Mac has no scheduled job, but `refresh.sh --if-stale 36` can be run there by hand and no-ops unless the published data is already >36h old. `refresh.sh` refuses to run off `main`. See DEPLOY.md. `refresh.sh` silently falls back to system `python3` if `.venv/` is missing, and then fails on imports — the venv is required.

## Invariants (violating these breaks things quietly)

- **Fallback HTML must say what React says.** `vite-plugin-seo.js` injects a static mirror of the UI for no-JS crawlers; if it diverges from `SeoContent.jsx` / `App.jsx`, crawlers read it as cloaking. Anything shared between the two goes through a module (`faq.js`, `membership.js`, `copy.js`, `poolAnchorId()`, `boroughsPresent()`/`joinBoroughs()`). **Copy that names boroughs must derive them** — the subhead hardcoded four boroughs and kept claiming the Bronx after St. Mary's closed, while the fallback derived its own list and said something different on the same line. If you change the `<h1>`, headings, or body copy in React, change the plugin's fallback to match. Nothing in the build catches drift.
- **The site name is "NYC Indoor Pool Finder" — "Indoor" is load-bearing** (NYC's ~50 outdoor pools are a separate free system). The name appears in `index.html` meta tags, the `App.jsx` `<h1>`, the fallback `<h1>`, and the JSON-LD `WebSite`/`WebPage` nodes; keep them in sync.
- **The call-ahead note renders in four places and the emphasis must match in all of them.** `CALL_AHEAD_LEAD` is uppercase bold, `CALL_AHEAD_DETAIL` is plain — via `<CallAheadNote>` in React and `callAheadHtml()` in `src/html.js` for the fallback and the pool pages. The casing is CSS, never baked into the string, so screen readers read a sentence rather than shouted capitals. Each generated context styles `.call-lead` in its own scoped block (`#seo-fallback`, `.pp`) because neither can use Tailwind.
- **All 13 pools require a paid Recreation Center membership — never let "free" into the copy.** Prices in `src/membership.js` are hand-typed; `MEMBERSHIP_CHECKED` is the date they were last verified and must be bumped by hand, never derived from the build date. Never quote the $100/yr tier — it excludes every center with a pool (name the "Access to All Centers" tier instead).
- **Fallback markup can't use Tailwind classes** — the SEO plugin runs after Tailwind scans sources, so classes introduced there get purged. It uses a scoped `<style>` block.
- **`schedules` is frozen for the mobile app; `schedule_weeks` is the real source.** NYC Parks serves any week at `/facilities/recreationcenters/<code>/schedule/<Monday>`, so the scraper pulls this week and next with real dates, per-day building hours and holiday notices. `schedules` stays a flat, undated, current-week list because the mobile app reads it — the site itself must use `schedule_weeks`. Adding dated rows to `schedules` would make Monday appear twice and break the app.
- **`schedule_weeks` is populated for closed pools too, and `schedules` is not.** A pool shut this week can have a full timetable next week (Chelsea did this in Sep 2026, before its repair closure). The flat list is still cleared on closure so nothing renders a timetable for a locked building.
- **`holiday` and `note` on a schedule day are different things.** `holiday` ("Labor Day: Recreation Centers will be closed.") explains an empty day; `note` ("There are no programs at this pool today.") restates an empty list. Only the homepage empty-grid message uses `holiday` now (cards and pool pages dropped it 2026-09-12); never surface `note`. The scraper splits them from the markup — don't re-derive it with a regex.
- **A closed pool is promoted into the grid only for a range it actually reopens in**, and then it must leave the closed list — appearing in both would state two different things about the same pool. `reopeningDate()` derives the return date from the first day in range that has sessions, never from the closure prose, and the card wears an amber "Reopens Tue 9/8" badge rather than a green "Open".
- **Each pool has a real page at `/pool/<slug>/`, emitted at build time as static HTML that is complete without JavaScript.** No React mount, no app bundle — so there is no rendered-vs-raw divergence to police on them. One small inline script (`LIVE_SCRIPT` in `pool-page.js`) only marks up what static HTML can't know — the reader's New York time: done/on-now sessions, the now-line, Up next, the lap swim stat — and switches between the two pre-rendered days (build day and the next). It must never fetch anything or add content the static page lacks. Slugs are name-based (`poolSlugs()`), deliberately NOT derived from `poolAnchorId()`, which prefers the facility code and would give `/pool/m260/`. The path is singular: `/pools/*` is a forced 301 in `netlify.toml`. Pool pages are excluded from the precache (`globIgnores`) because a static page carries no update prompt and would pin a reader to an old timetable — and they MUST also be in `navigateFallbackDenylist`, or the service worker answers those navigations with the precached homepage instead. The two settings go together; changing one without the other silently breaks every pool link for anyone with the SW installed, and curl can't see it.
- **The service worker must never be cached.** `netlify.toml` sends `sw.js` and `manifest.webmanifest` with `max-age=0, must-revalidate`. A cached `sw.js` pins every returning visitor to an old build and no update prompt can ever fire.
- **Offline works because the data is in the bundle, not because the JSON is cached.** `App.jsx` imports the JSON at build time, so precaching the app shell precaches the schedules. `dist/nyc_pools_*.json` is deliberately excluded from the precache (`globIgnores`) — it exists only for the mobile app and the website never fetches it.
- **`registerType` is `'prompt'`, not `'autoUpdate'`.** Swapping the schedule out from under someone mid-read is worse than a stale minute. If the prompt is ignored, the existing 48h staleness banner still fires: `meta.updated_at` is baked into the cached bundle and compared against the live clock, so a stale cache correctly reports itself as stale.
- **`npm run dev` has no service worker** (`devOptions.enabled: false`) — a SW caching a hot-reloading bundle is a debugging trap. Use `npm run build && npm run preview` to test PWA behaviour.
- **Riverbank State Park is a hand-maintained NYS Parks overlay, not a scraped pool.** `data/riverbank.json` (season window, holidays, session templates) → `src/riverbank.js` → `loadPools(from)` in `src/pools.js`, which both `App.jsx` and the SEO plugin use. It must never enter `nyc_pools_live.json` (the mobile app reads that). Its status is derived from `from` — the reader's clock in the browser, the scrape time at build — so a cached bundle still closes it when the season ends. Copy that counts "NYC Parks pools" or promises a Recreation Center membership filters on `isNycParks()`; `pools.length` includes Riverbank. Holiday dates are emitted empty (the PDF prints no holiday hours) and never set `holiday`, which the homepage reads as "recreation centers are closed". `make_pool_meta.py` preserves its `NYS-RBSP` entry on rerun. Next season = edit the JSON: `templates` is the regular week, `periods` are dated exceptions on top (first match wins, so a one-day entry goes above the range containing it) that can swap the templates, label, PDF link and notes, and a holiday with `"closed": true` reads "Pool closed" instead of "hours not posted". **When `season.end` passes, the pool shows as closed** — that is the reminder to enter the next timetable, and it is what happened on 2026-12-13 while the pool was open. The fall PDF link went 404 when NYS Parks replaced it, so never assume a `schedule_pdf` URL survives a season. A second LaunchAgent on the primary Mac runs `scripts/watch_riverbank.sh` at 07:00, which runs `scripts/check_riverbank.py` and opens a pull request when the park's pool hours, prices or pool-related documents differ from `data/riverbank-watch.json`; the PR only updates that snapshot and describes the change — typing the new timetable into `data/riverbank.json` is still done by hand, and merging the PR accepts the new baseline. (A cloud scheduled task was tried first and cannot work: the cloud sandbox blocks parks.ny.gov.)
- **Vite `base` is `/`, matching the subdomain root.** If the site ever moves back to a subpath, `base` in `vite.config.js` *and* `SITE_URL` in `vite-plugin-seo.js` must both change — they are separate constants and nothing checks they agree.

## UI behavior worth knowing

- **Filter state lives in the URL** (`?borough=&activity=&day=`, where `day` is a resolved ISO date — see HANDOFF.md "Filter values vs. labels"), with `localStorage` as the fallback for a visit with no query string and Manhattan / Lap Swim / Today as the defaults. A URL parameter always wins — someone who followed a link asked for that view. Reader-initiated changes `pushState` (so Back works); the app's own corrections and the mount-time normalisation `replaceState`. **The first entry must be normalised on mount**, or Back out of a filter change lands on a bare URL, re-reads the `localStorage` that change just wrote, and returns the view the reader was leaving. Unknown slugs fall through to the stored value rather than blanking the page.
- Filter defaults: Manhattan / Lap Swim / Today. **Every borough with a pool stays on the bar**; one with nothing matching the other filters is greyed but still pickable, with the reason in its tooltip, and picking it shows an explained empty state ("No open swim in the Bronx tomorrow. Next: Thursday, 5:15 pm at St. Mary's Pool."). Pills used to hide, which read as a missing borough while the header still named it. Nothing resets the borough automatically any more.
- **Every pool stays reachable under every filter state.** `PoolDirectory` lists the pools the active filters excluded — links only, no schedules. Without it the rendered DOM was a strict subset of the crawlable fallback: on a weekday evening the default Manhattan / Lap Swim / Today filters can leave the grid empty, and every open pool vanished from the page Googlebot indexes. It has no counterpart in the fallback on purpose — that markup filters nothing, so its excluded set is always empty.
- **The homepage follows the v4 mockup** (see HANDOFF.md "Homepage layout"): cards grouped On now / Starting soon / Later today / Done for today by `leadSession()`, header search (all boroughs while it has text), opt-in **Near me** (in memory only — never persist or send the position; the privacy page promises it), and a map generated by `scripts/make_map.py` — no tiles or third-party requests, keep it that way. Its parks, lakes, subway lines and surrounding coastline are OpenStreetMap data baked in when the script is run by hand (Overpass is flaky; nothing in the build calls it), so **the "© OpenStreetMap" credit in the map legend and under each pool page's map is a licence condition** — it stays while any OSM layer does. **The site must meet WCAG 2 AA.** On the map that is enforced by the generator: every base-map colour comes from `NYC_MAP.colors` / each subway line's `color`, which `make_map.py` checks (3:1 lines, 4.5:1 names, against land, park and water) and refuses to write on failure — never hand-pick a map colour in `PoolMap.jsx` or `pool-page.js`, and never make something subtle by making it pale. The rest of the site has not been audited against AA yet (as of 2026-12-18). The live headline and grouping are time-relative and React-only; everything they say is also derivable from the fallback's timetable.
- **Pool cards start collapsed** to the header and session-time chips; the header (name or arrow) toggles the rest, one control does Expand all / Collapse all, and a Notice button opens straight to a pool's notice. Open state lives in `App.jsx`; collapsed content is `hidden`, never unrendered (fallback parity). See HANDOFF.md "Collapsible pool cards".
- There is no "show closed" toggle: closed pools have no schedules, so any activity/day filter drops them naturally; unfiltered they show and sort last (open → transitioning → closed).
- Activity matching is regex-based (`ACTIVITIES` in `utils.js`); a new session-type string from the scraper that matches no bucket becomes invisible under activity filters.
