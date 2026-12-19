# NYC Indoor Pool Finder — Hand-off

A static React/Vite site that lists NYC indoor public pools and their
lap-swim / open-swim / etc. schedules, sourced from `nycgovparks.org`.

- **Live:** https://pools.thinkdesign.com/ (Netlify, built from `main` by Netlify's
  Git integration; the old GitHub Pages URL redirects here, and thinkdesign.com/pools/
  should too — see Hosting)
- **Repo:** `Think-Design-NYC/nyc-pool-finder` (default branch `main`)

## Where things stand (handed off 2026-09-08)

Steps 1–3 of the [SEO roadmap](#seo-roadmap--per-pool-pages-planned-2026-09-08)
shipped today and are verified in a real browser:

- **13 per-pool pages** at `/pool/<slug>/`, static HTML, full dated two-week
  timetable. Sitemap is 15 URLs.
- **`PoolDirectory`** — the rendered DOM no longer drops pools the filters
  exclude. Every filter state now lists all 13.
- **Filter state in the URL** — `?borough=&activity=&day=`, shareable, Back works.
- **Chelsea Pool** re-scraped to closed (found drained in person while NYC Parks
  still published a timetable), and `CALL_AHEAD_NOTE` added because of it.
- **Borough names in copy are derived**, no longer hardcoded.

Three things are waiting on a human, and one of them gates everything else:

1. **Google Search Console** — a verified property, then submit the sitemap.
   Nothing built today gets crawled on a schedule until this exists. See
   [Search Console](#search-console--parked-and-why-its-fiddly).
2. **`public/og-image.png`** — see [Images](#images-og-card-icons-and-a-known-gap).
3. **Re-verify membership prices** — see
   [Membership pricing](#membership-pricing-the-one-thing-that-isnt-scraped).

Step 4 (location metadata) is the only remaining code step in the roadmap.

**A verification lesson from today, worth keeping:** the pool pages shipped
broken — the service worker's `navigateFallback` served the homepage for every
`/pool/<slug>/` request — and every check passed, because every check was a
`curl` and curl has no service worker. A user found it in one click. Anything
touching the service worker, filters, history or rendered DOM must be tested in
a real browser. There is no test suite; `npm run build && npm run preview` plus
a browser is the harness. Headless Chrome over the DevTools protocol works with
no new dependencies (Chrome is installed, and node has a built-in `WebSocket`) —
that is how Step 3 was verified end to end against production.

## How the pieces fit

```
scraper.py            → writes nyc_pools_live.json + nyc_pools_meta.json
                        (4 requests per pool: facility page, pool detail page, and
                        the schedule page twice — this week and next)
scripts/refresh.sh    → runs scraper, sanity-checks, commits, pushes (launchd)
src/App.jsx           → imports the JSON at build time, renders the UI
src/faq.js            → FAQ copy, shared by the UI and the build-time SEO output
src/membership.js     → membership prices (hand-maintained, NOT scraped)
vite-plugin-seo.js    → build-time JSON-LD, no-JS fallback HTML, sitemap.xml
netlify.toml          → Netlify build command, publish dir, cache headers, redirects
.github/workflows/    → deploy.yml: build check + a GitHub Pages job that publishes
                        only a redirect page. It no longer deploys the site.
```

Data is baked in at build time (`import pools from '../nyc_pools_live.json'`),
so a data refresh = a commit = an auto-deploy. There is no runtime fetch on the
website; the mobile app fetches the published JSON (see Hosting below).

## Hosting (Netlify)

Netlify's Git integration watches `main` and runs `npm run build` itself; the
config lives in [netlify.toml](netlify.toml) (see [DEPLOY.md](DEPLOY.md)).
Nothing in GitHub Actions deploys the site any more, and there are no deploy
secrets in the repo.

- **The site is at the root of its own subdomain**, so Vite `base` is `/` and
  `SITE_URL` in `vite-plugin-seo.js` is `https://pools.thinkdesign.com/`.
- **No SPA catch-all rewrite.** The app is one page with anchor-only navigation
  (`#pool-…`); a `/* → /index.html 200` rule would turn every typo into a 200
  and let crawlers index infinite duplicates. Unknown paths 404 on purpose.
  There *is* a 301 from `/pools/*` to `/` for stray links to the old shape.
- **`public/robots.txt` is finally the real one.** At `/pools/` it was inert —
  robots.txt is only honoured at a domain root. Now it is served at
  `https://pools.thinkdesign.com/robots.txt` and advertises this site's sitemap
  directly, so the WP Engine root robots.txt no longer has to carry that line.
- **The mobile app's JSON moved.** The build copies `nyc_pools_live.json` +
  `nyc_pools_meta.json` into `dist/`, now published at
  `https://pools.thinkdesign.com/nyc_pools_live.json`, served with
  `Cache-Control: max-age=0, must-revalidate` and `Access-Control-Allow-Origin: *`.
  That removes the WP Engine caching quirk the app worked around with
  version-keyed URLs (Cloudflare in front of thinkdesign.com cached JSON for
  600s with the query string in the cache key). **The app still points at the
  old URL** — update it, or keep the WP Engine 301 in place indefinitely.

### thinkdesign.com/pools/ is now stale

The WP Engine deploy job was removed, so that path serves a frozen copy of the
last build. It needs a 301 to `https://pools.thinkdesign.com/$1` added in
WordPress/WP Engine (not deployable from this repo), and the root robots.txt
should drop its `Sitemap: https://thinkdesign.com/pools/sitemap.xml` line.
Until that happens the two copies compete for the same queries — the stale one
now carries a canonical pointing at the subdomain, which helps but is not a
substitute for the redirect.

## Local development

```bash
npm install
npm run dev      # vite dev server
npm run build    # outputs to dist/
```

Node 20, React 18, Vite 6, Tailwind v4 (via `@tailwindcss/vite`), `lucide-react`
for icons. No test suite, no linter configured.

## Where each field comes from

The listing page (`/facilities/indoor-pools`) only has name, rough location and a
phone number hidden in an HTML comment. Everything else needs two more fetches
per pool:

| Field | Source |
| --- | --- |
| `pool_name`, `phone`, rough address | listing page |
| `address`, `cross_streets`, `city`, `zip_code`, `building_hours` | `/facilities/recreationcenters/{code}` |
| `membership_required` | `/parks/{code}/facilities/indoor-pools` |
| `schedules`, closure notices | `/facilities/recreationcenters/{code}/schedule` |
| `notes` | `alert-error` boxes on **both** the recreation-center page and the schedule page |
| `status` | listing page, **overridden** by a closure notice — see below |

Parsing notes, all learned the hard way from real pages:

- The address block is unlabelled text nodes, so `parse_address_block` anchors on
  the "Cross Streets:" `<strong>` and reads backwards.
- Most pages say `Brooklyn, NY 11213`, but some spell the state out
  (`Brooklyn, New York 11210`) — the regex accepts both and normalises to `NY`.
- `building_hours` keys use underscores (`Monday_Friday`) because the UI renders
  `day.replaceAll('_', ' – ')`.
- Only `div.alert-error` becomes `notes`, from the recreation-center page *and*
  the schedule page. `alert-success` is general news and a bare `alert` is the
  membership-login promo.
- **One alert box can hold several unrelated notices concatenated.** A single
  `alert-error` routinely contains the site-wide "Membership Extensions" promo,
  the site-wide Labor Day note, and a real closure, in that order. Filtering by
  "does this notice mention the promo" therefore discarded real closures — that
  is how Flushing Meadows' three-week shutdown went missing. `NOTICE_BOILERPLATE_RES`
  now strips the boilerplate *blocks* and keeps whatever survives.
- **`status` cannot be read off the listing page alone.** It only says "currently
  closed" for long-term closures; a center shut for a week of repairs still reads
  as open there. `CLOSURE_RE` re-derives it from the cleaned notices, and a pool
  closed that way has its `schedules` cleared — a posted timetable for a closed
  building would still satisfy the day/activity filters and send someone to a
  locked door.
- **Closure notices are read by `classify_closure()`, which is subject- and
  date-aware.** (1) A closure sentence about the gym/field/any "<word> room"/etc.
  with no pool word is ignored — Chelsea's "gymnasium ... will be closed for
  voting" (Oct 22) used to mark the whole pool closed, and Shirley Chisholm's
  "the dance room ... will be closed for voting preparation" (Oct 22–Nov 2,
  2026) emptied two weeks of its pool sessions until rooms were matched
  generically (`\w+ rooms?` in `NON_POOL_RE`). Studios, courts, track, labs,
  lounge, kitchen and library are listed too, and "<x> center" only with a
  named sub-space prefix ("fitness center", "teen center") — "Recreation
  Center", "Aquatics Center" and "the center" must keep closing the pool. Sentences are split on `.!?`
  except after "St." — St. John's "the gymnasium at St. John’s Recreation
  Center will be closed" was split at "St." (the guard was missing its period)
  and the gym-less half closed the pool. (2) "Beginning <date> through <date>" is a
  window, stored in `closures`; the pool is `closed` only while today is inside
  it, and the window's days are emptied in `schedule_weeks` and `schedules`
  (NYC Parks keeps posting the normal timetable through a repair closure, so
  Shirley Chisholm listed sessions for a drained pool). (3) "remains temporarily
  closed" counts (Flushing). Known gap: a pool with a *future* window is not in
  the closed list for those days, only in the "other pools" directory.
- **`CLOSURE_RE`'s trailing lookahead is load-bearing.** "The pool is closed on
  Sundays" appears in the reduced-hours notice carried by five pools that are
  very much open; without the day-of-week exclusion every one of them gets
  marked closed. If you touch that regex, re-check it against all 13 pools —
  reduced-hours pools and genuinely-closed ones both mention "closed".
- **Closure notices carry links, and they matter.** `extract_notice_links`
  keeps the anchors inside `alert-error` boxes — capital project pages, the
  Clarkson Street input portal. Hrefs are sometimes site-relative or
  whitespace-padded, so they're absolutised and stripped. Links whose href
  mentions `membership` are skipped: on Chelsea and Flushing the only anchor is
  the membership-extension promo, labelled "webpage", which says nothing about
  the closure.
- **`CLOSURE_INFO_OVERRIDES` is hand-maintained**, like the membership prices.
  Some notices link only the tracker index — a filter view that tells a visitor
  nothing — so naming the real page here also drops the generic link. It can't
  be derived safely: a center can have several unrelated capital projects
  (Metropolitan's park page lists three, and only 10796 is the dehumidification
  work its notice describes), and the right page isn't always a capital project
  at all — Tony Dapolito has none, and the Clarkson Street Corridor planning
  page is where the replacement facility and its indoor pool are described.
  Confirm a page matches the stated closure reason before adding it.
- **Nearest subway is not published anywhere on nycgovparks.org.** Since
  2026-10-12 it comes from `data/pool_meta.json` instead (MTA station data, see
  "Step 4" below); `withPoolMeta()` fills `location.nearest_subway` at build
  time, and a value from the scraper would still win.

Known source gaps (not bugs): B250 has an empty `<p></p>` for cross streets, and
M103 has no Building Hours block because it's closed for reconstruction.

## Membership pricing (the one thing that isn't scraped)

**All 13 pools require a Recreation Center membership.** Don't let "free" creep
back into the copy — only the city's *outdoor* pools are free.

Prices live in [src/membership.js](src/membership.js), imported by the FAQ, the
rendered pricing table and the no-JS fallback so the three can't drift:

| Who | Cost |
| --- | --- |
| 24 and under | Free |
| 25–61 | $150/year, or $75 for six months |
| 62+, veterans, people with disabilities | $25/year |

Two things that are easy to get wrong, and are called out in the copy for that
reason:

- The senior tier starts at **62 with no upper limit**, and it covers veterans
  and people with disabilities **at any age**.
- NYC Parks also sells a **$100/year package that excludes every center with a
  pool**. Quoting that number on a pool finder sends people to buy the wrong
  membership — always name the "Access to All Centers" tier.

These figures are typed in by hand, so unlike everything else on the site they
can go stale silently. `MEMBERSHIP_CHECKED` is the date they were last verified
against NYC Parks and is rendered on the page as "As of …". It is deliberately
**not** derived from the build date — an auto-updating date would vouch for
numbers nobody had looked at. Bump it by hand when you re-check.

Source of truth: <https://www.nycgovparks.org/programs/recreation-centers/membership>

### The stakes went up on 2026-09-08 — please re-verify

These prices used to appear on one page. They now appear on **fifteen**: the
homepage (rendered table + no-JS fallback), all 13 pool pages, and the FAQ — and
they feed `priceRange` in the JSON-LD of every `PublicSwimmingPool` node, which
is the copy Google may surface directly in a result. A stale number is now a
stale number in structured data, quoted by search engines, on every pool.

`MEMBERSHIP_CHECKED` currently reads **Aug 31, 2026**. Nobody has re-checked
since. Two failure modes to avoid, both of which make the page lie:

- Updating a price without bumping `MEMBERSHIP_CHECKED` — the page then claims
  the new figure was verified on the old date.
- Bumping `MEMBERSHIP_CHECKED` without actually opening the Parks page — the
  date is the entire trust signal; it is worth nothing if it is applied by
  habit. Read the source, then bump it.

**The real fix is to scrape it.** The membership URL is stable and the markup is
a clean table, so this is a small, well-shaped job. Do it as a *separate* fetch
from the pool scrape and fail soft: if the membership page can't be parsed, keep
the last-known values rather than blanking prices across fifteen pages — and
keep `MEMBERSHIP_CHECKED` honest by setting it from the successful fetch date
rather than the build date. Note that this is the one place where deriving the
date automatically is correct, precisely because a machine really did look.

## Images (og card, icons, and a known gap)

**`public/og-image.png` is a placeholder** — a 548×289 copy of the Think Design
logo. Social cards want **1200×630**. Every share of the site currently renders
a squashed logo, and it is referenced twice in `index.html` (`og:image` and
`twitter:image`), so replacing the file is the whole job: same path, same name,
no code change.

**The pool pages have no `og:image` at all.** Added 2026-09-08 with `og:type`,
`og:site_name`, `og:title`, `og:description` and `og:url` but no image, so a
shared pool link renders as a bare text card. This is a one-line addition in
`pool-page.js`, deliberately not made yet because it would point at the bad
placeholder — do it at the same time as the replacement above. The genuinely
good version would be a per-pool card (pool name + borough + status), generated
at build time; that is a bigger job and probably not worth it before the generic
one exists.

**Favicons and PWA icons are generated, not hand-made.** `python3
scripts/make_icons.py` regenerates everything under `public/icons/` and needs
system `python3` with Pillow — not the project venv. The output is committed.
The favicon is the square PWA mark rather than the og image, because a 548×289
image squashes unreadably into a browser tab. Icons are also referenced by
`vite.config.js`'s manifest block; if you rename any of them, change both.

**Never change an icon casually on a PWA** — an installed home-screen icon is
how people find the app, and the manifest is served `max-age=0` precisely so a
change propagates, which cuts both ways.

**`public/qr-code.svg` encodes `https://pools.thinkdesign.com/`** and renders in
the footers of the homepage (React *and* the SEO fallback — parity applies) and
all 13 pool pages. Committed, not built: regenerate only if the domain changes,
with the command in the XML comment at the top of the file
(`npx qrcode -t svg -o public/qr-code.svg "https://pools.thinkdesign.com/"`).

## SEO

The app is client-rendered, so the HTML the host serves would otherwise be an empty
`<div id="root">`. [vite-plugin-seo.js](vite-plugin-seo.js) fixes that at build
time — it reads `nyc_pools_live.json` and:

- injects JSON-LD (`ItemList` of `PublicSwimmingPool`, plus `WebSite`/`WebPage`/
  `FAQPage`), with opening hours merged from each pool's session times;
- injects a static mirror of the UI into `#root` for crawlers that don't run JS.
  React's `createRoot()` wipes it on mount, so users never see it;
- emits `sitemap.xml` with `lastmod` from the scrape timestamp.

**The fallback markup must keep saying what React says.** If the two diverge a
crawler comparing raw vs. rendered HTML reads it as cloaking. Anything shared is
shared through a module for exactly this reason — [src/faq.js](src/faq.js),
[src/membership.js](src/membership.js), [src/copy.js](src/copy.js), and `poolAnchorId()` in
[src/utils.js](src/utils.js) (so JSON-LD `@id` fragments match the rendered card
`id`s).

**Borough names in prose are derived, never typed** (`boroughsPresent()` +
`joinBoroughs()` in [src/utils.js](src/utils.js), used by `App.jsx`,
`SeoContent.jsx` and the fallback). Fixed 2026-09-08: the React subhead
hardcoded "Manhattan, Brooklyn, Queens & the Bronx" and had gone on claiming the
Bronx after St. Mary's closed, while the fallback computed its own list — the
two disagreed on the same sentence. `boroughsPresent(pools, isOpen)` is the
open-pool list for the subhead; `boroughsPresent(pools)` is every borough with a
pool, for the "NYC Parks operates 13 pools across …" copy. **If you change the `<h1>`, the headings or the body copy in
`SeoContent.jsx`, change the fallback in `vite-plugin-seo.js` to match.**

### Call ahead (added 2026-09-08)

`CALL_AHEAD_NOTE` in [src/copy.js](src/copy.js) — *"Note: we recommend calling
ahead"* (shortened 2026-10-28 from "Please call ahead before planning your swim:
the Rec Center will have the most up-to-date information."; Riverbank's pages
say "we recommend calling the aquatics office at (212) 694-3660") — renders under the open-count line in the header and again in the closing
source disclaimer, in both React and the fallback.

It exists because on 2026-09-08 Chelsea Pool was found drained while NYC Parks
still published a full lap-swim timetable for it; the site faithfully repeated
that. The scrape can only ever be as good as what Parks has posted, and the
building itself is the only authority on whether there is water in the pool.
Don't remove it to save vertical space.

### Naming

The site is **NYC Indoor Pool Finder**. "Indoor" is load-bearing: NYC's ~50
*outdoor* pools are a separate system with different hours, no membership and a
late-June-to-Labor-Day season, and people arriving from an outdoor-pool search
need to see the distinction in the SERP title before they click. The name appears
in `index.html` (`<title>`, `og:site_name`, `og:title`, `twitter:title`), the
`<h1>` in `App.jsx`, the fallback `<h1>`, and the JSON-LD `WebSite`/`WebPage`
nodes. Keep them in sync.

### Keyword targeting

Aimed at the **indoor + lap swim + open now** cluster, deliberately *not* at bare
"NYC pools open now" — in summer that query wants the free outdoor pools this
site doesn't cover, so ranking for it would earn traffic that bounces.

### Counties vs. boroughs

JSON-LD `areaServed` uses **county** names (New York, Kings, Queens, Bronx,
Richmond) with the borough as `alternateName`. `addressLocality` stays the
**mailing city** ("Brooklyn", "Flushing", "Jamaica") because a `PostalAddress`
has to be deliverable. Visible copy and the filter buttons stay boroughs — that's
what people actually search.

Fallback styling uses a scoped `<style>` block, not Tailwind classes — the plugin
runs in `transformIndexHtml`, after Tailwind has scanned sources, so classes
introduced there would be purged.

`public/robots.txt` is now the effective robots.txt: on the subdomain it is
served at the domain root, where crawlers actually honour it, and it carries

```
Sitemap: https://pools.thinkdesign.com/sitemap.xml
```

Before the move it landed at `/pools/robots.txt` and was ignored; the real one
was a hand-edited static file at the WordPress web root on WP Engine, which was
given a second `Sitemap:` line on 2026-09-01 because the Yoast
`sitemap_index.xml` didn't include `/pools/`. That line is now dead and should
be removed via **Yoast SEO → Tools → File editor → robots.txt** (or SFTP/SSH).
It was never deployable from this repo.

## SEO roadmap — per-pool pages, planned 2026-09-08

From an outside SEO consultation on 2026-09-08, then checked against the repo
by a Codex review the same day (corrections folded in below). **Nothing in this
section is built yet.** It records which recommendations are real for *this*
site, which were already done, which to ignore, and the order to build the rest
in.

### Partly satisfied already — read this before re-doing anything

The consultation's "make schedules readable page content, not just React filter
output" and "show last-updated times" are **already handled for crawlers that
don't run JS, but less completely than the SEO section above implies.** The
fallback in `buildFallbackHtml()` renders `pool.schedules` — the legacy flat,
undated, current-week list — not `schedule_weeks`. So it carries this week's
sessions for open pools, addresses, cross streets, phone, membership table, FAQ
and the scrape date, and it omits **next week, per-day building hours and
holiday lines** entirely. Closed pools appear in it by name and closure
sentence only, since their flat list is deliberately empty.

Structured data, `robots.txt` and `sitemap.xml` do already exist. See the SEO
section above.

### The four gaps that are real

1. **Googlebot renders JS, and the rendered DOM loses the schedule tables the
   raw HTML has.** This is the sharp version of the consultation's headline
   concern, and the static fallback does *not* fix it. `createRoot()` wipes the
   mirror on mount. What replaces it is *not* strictly a subset — React always
   renders `ClosedPoolList` and all of `SeoContent` (membership, FAQ, boilerplate)
   — but the pool cards are filtered to the defaults, Manhattan / Lap Swim /
   Today. So the timetables are the part that vanishes: on a Tuesday afternoon
   in September that's three Manhattan pools' remaining lap-swim slots, against
   a raw page carrying every open pool's current week.

   Two caveats worth keeping straight. The count is **clock-dependent**, not a
   fixed property — `isPastToday()` reads the live clock and drops sessions that
   have already ended, so late in the day the rendered page can be nearly empty.
   And the raw page is not the richer one in every respect either: it lacks next
   week and building hours, per the note above. The two representations differ in
   *both* directions, which is precisely the drift the fallback invariant exists
   to prevent.

2. **No per-pool URLs.** All 13 pools share one URL and a `#pool-…` anchor. The
   hypothesis — and it is a hypothesis, not something this repo can verify — is
   that thirteen documents can each rank for their own "\<pool name\> schedule"
   long tail, where one document with thirteen anchors realistically competes
   for one. Worth testing; don't write it down as arithmetic.

3. **No shareable filtered URLs.** Filter state lives only in `localStorage` —
   no query params, no history entries, nothing to link to or share. UX debt as
   much as SEO: the back button does nothing and "here's family swim on
   Saturday" cannot be sent to anyone.

4. **Missing fields.** No lat/lng (so no "near me" sort and no geo coordinates
   in the JSON-LD), no accessibility, transit or parking data. lat/lng most
   likely comes from NYC Open Data rather than the Parks facility HTML, which
   doesn't carry it — see Step 4 on why that shouldn't necessarily become
   scraper work.

### What to ignore, and why

- **"Municipal pools"** — not a phrase New Yorkers search. The proposed
  homepage line ("Search municipal indoor pools by location, activity, date and
  time") also drops **Indoor**, which is load-bearing here; see Naming above.
  The current `<h1>` and subhead are better targeted than the suggested
  replacement, and changing them means syncing four places.
- **Generic `[city] indoor pool schedule` targeting** — template advice.
  Avoiding bare "NYC pools open now" was a deliberate call: in summer that
  query wants the free *outdoor* pools this site doesn't cover, and the traffic
  would bounce. See Keyword targeting above.
- **"Seek links from the municipality"** — NYC Parks will not link to a
  third-party scraper of its own pages. Realistic link targets are neighborhood
  blogs, r/nyc, swim clubs and Masters teams.

### Build order

**Step 1 — static per-pool pages at `/pool/<slug>/`. — BUILT 2026-09-08.**
All 13 pages ship: [pool-page.js](pool-page.js) renders one static document per
pool, [pool-schema.js](pool-schema.js) holds the shared `PublicSwimmingPool`
node (moved out of the plugin so the homepage graph and the pages can't
disagree), and `poolSlugs()` / `poolPath()` in [src/utils.js](src/utils.js) own
the URLs. The homepage JSON-LD now points at those pages instead of `#pool-…`
fragments, the sitemap carries 15 URLs, `/pool/*` gets `max-age=0` in
`netlify.toml`, and the pages are excluded from the precache. Cards and the
closed list link to them, so they are not orphans. The original plan follows,
for the reasoning:

Emit them in
`generateBundle` via `this.emitFile`, as **fully static HTML with no React
mount**. That is the point: with no JS replacing the markup there is no
rendered-vs-raw divergence to police, and the pages need no routing, no SPA
rewrite and no hydration. Each carries its own `<title>`, description,
canonical, `PublicSwimmingPool` JSON-LD, the full dated two-week timetable from
`schedule_weeks` (not the flat `schedules` list — closed pools have an empty
flat list but often a real timetable next week), per-day building hours,
phone, cross streets, membership copy, and a link back to the
finder.

Don't bolt thirteen more templates onto `vite-plugin-seo.js` as it stands. The
plugin already hand-builds the fallback while React separately renders the same
claims; a third renderer in the same file makes drift likelier. Factor the
shared view-model (status phrase, dated week, holiday lines, membership block)
into helpers and put the page template in its own module the plugin consumes.

Gotchas for this step:

- **The `/pools/*` redirect does not do what you'd assume.** It is
  `to = "/:splat"`, forced 301 — so `/pools/chelsea-pool/` redirects to
  `/chelsea-pool/`, which then 404s (there is deliberately no SPA catch-all).
  The plural namespace is still unusable without changing that rule; it just
  fails differently than "everything lands on the homepage".
- **Don't derive the slug from `poolAnchorId()`.** That helper prefers
  `pool.pool_code`, so stripping the `pool-` prefix yields `/pool/m164/`, not
  `/pool/asser-levy-pool/`. Write a name-based slug helper with collision
  handling (fall back to appending the code), and keep the anchor ids as they
  are so existing `#pool-…` links survive.
- **Escaping is not optional.** The existing fallback runs every interpolated
  value through `esc()` and escapes `<` inside the JSON-LD block. Any new page
  generator must do both — scraped copy is untrusted input.
- **`holiday` and `note` are different things** — neither is rendered any
  more (the holiday line was removed from cards and pool pages on 2026-09-12),
  but if one comes back it should be `holiday`, never the generic "no programs
  scheduled" note.
- **A closed pool with a future timetable must not read as open.** The
  homepage derives the return date from the first day with sessions and wears
  an amber "Reopens …" badge rather than a green "Open". Pool pages need the
  same current-status / future-timetable distinction, or a page will state a
  timetable for a locked building.
- **Static pages have no staleness banner.** React warns past
  `STALE_AFTER_HOURS`; a static page printing the scrape date does not warn
  anyone when the residential-Mac refresh has silently stopped. Decide
  deliberately: either render a build-time-honest date only, or give the pages
  a tiny inline script that does the same 48h comparison the app does.
- **`navigateFallbackDenylist` is not optional.** Shipped broken on
  2026-09-08: excluding the pages from the precache without denylisting them
  meant the SW's navigation route served the precached `/index.html` for every
  `/pool/<slug>/` request, so returning visitors were bounced to the homepage.
  Every curl check passed — curl has no service worker. Test PWA behaviour with
  `npm run build && npm run preview` in a real browser, not with curl.
- **Reconsider precaching these pages.** `workbox.globPatterns` matches
  `**/*.html`, so they'd be picked up automatically — but the bundle already
  contains every schedule and is the intended offline source, so this
  duplicates the same data across 13 documents, and a precached *static* page
  has no update prompt (that UI lives in React). Leaning toward adding
  `/pool/**` to `globIgnores` and keeping offline on the app shell.
- **Cache headers.** Only `/index.html` currently gets
  `max-age=0, must-revalidate`. Add the equivalent for `/pool/*/index.html` —
  these change daily.
- JSON-LD `@id` and `url` for each pool currently point at `${SITE_URL}#pool-…`.
  Once a real page exists they should point at it instead, with the homepage
  anchors still resolving.
- Styling must stay in a scoped `<style>` block, same reason as the fallback:
  the plugin runs after Tailwind has scanned sources.
- Add every page to `sitemap.xml` (15 URLs total with the homepage and
  `/privacy/`), `lastmod` from the scrape timestamp as the homepage already does.
- **7 of 13 pools are closed as of 2026-09-08** (summer closures ending
  mid-September). Their pages will be thin until they reopen. Build them
  anyway — people search closed pools by name, and the page is the right place
  to say "closed through mid-September, here's when it's back" — but expect
  nothing from them until the timetables return.

**Step 2 — make the rendered DOM stop dropping pools. — BUILT 2026-09-08.**
Cards and the closed list link to pool pages, and
[PoolDirectory](src/components/PoolDirectory.jsx) lists whatever the active
filters excluded, computed as the complement of the two rendered lists rather
than by re-deriving the filters — so it cannot fall out of step with them. Every
filter state now totals 13 pools on the page. Worth knowing how bad this was:
with the default Manhattan / Lap Swim / Today filters late in the day,
`isPastToday()` empties the grid completely, so the rendered DOM contained no
open pool at all while the fallback listed five. The original reasoning follows: Closes gap 1, but
*not* by bolting a second full pool index under the grid: React already renders
filtered cards, the closed list and the SEO section, so a thirteen-row status
table duplicating all of it earns its space only if a reader wants it. Better
shape: link each card and each `ClosedPoolList` entry to its pool page, then add
one compact semantic directory covering only the pools the active filters
excluded, so every pool is reachable from the rendered DOM under any filter
state. The depth then lives on the pool pages, and the fallback can be trimmed
toward what React renders rather than the reverse — noting that this adds a
third representation to keep in sync, and nothing tests drift.

**Step 3 — filter state in the URL. — BUILT 2026-09-08.** Shipped as planned,
with one thing the plan missed: the first history entry has to be normalised
with `replaceState` on mount. Without it, Back out of a filter change lands on
the bare URL, which re-reads `localStorage` — which that very change just wrote
— so the reader gets the view they were backing out of. Verified in real Chrome
over the DevTools protocol (bare-URL normalisation, deep link, push on click,
Back, Forward, garbage parameters); curl cannot see any of this. The original
plan follows:

`?borough=&activity=&day=`, read on
mount, written on change. Use **`pushState` for user-initiated filter changes**
— that's what makes Back traverse them — and reserve `replaceState` for the
initial normalization of a bare or legacy URL. `localStorage` stays the
fallback for a visit with no query string. Gives shareable links and the "pools
open now" / "family swim Saturday" URLs the consultation asked for. No Netlify
change needed — query strings don't touch routing, and the deliberate absence
of an SPA catch-all still holds.

**Step 4 — location and facility metadata. — PARTLY BUILT 2026-10-12.**
Built: neighborhood, coordinates and the three nearest subway complexes, in
`data/pool_meta.json` keyed by `pool_code`, generated by
`scripts/make_pool_meta.py` (NYC GeoSearch, cross-checked against the Census
geocoder; MTA Subway Stations from data.ny.gov) and reviewed by eye. Asser
Levy, Brownsville and Flushing have no Census match and were checked against
their published cross streets. `src/poolMeta.js` merges it onto the pools in
`App.jsx` and `vite-plugin-seo.js` — never into `nyc_pools_live.json`, which the
scraper rewrites and the mobile app reads raw. It feeds: the card header and
fallback card (neighborhood, nearest subway — both, for parity); the pool page
title, meta description, subway list and an "Other indoor pools in
<borough>" + "Nearest indoor pools in other boroughs" section, so every pool
page links to the others; and `geo`, `hasMap` and `containedInPlace` in
`poolNode()`. Distances are straight-line miles and labelled so. Past 1 mi the
subway line says "No subway nearby" (only Roy Wilkins, 1.9 mi) and leads with
the LIRR and buses instead. Buses are the local routes whose stops (from MTA
GTFS stop_times) fall within 0.25 mi, widening to 0.5 mi ("about a 10-minute
walk", recorded as `bus_miles`) where nothing is closer — only Flushing
Meadows, inside the park; express routes are dropped, and "+" (SBS)
routes shown as "M15 SBS". An LIRR station is listed only when it is nearer
than the subway — St. Albans for Roy Wilkins and Mets-Willets Point for
Flushing Meadows. Mets-Willets Point was checked against the Oct 2026 LIRR
timetable: it is everyday service now (~87 trains a weekday), not the old
event-day stop. Re-run the script when a pool is added or moves. Still not built: accessibility, parking,
and the opt-in "near me" sort.

**"Swim times today" on pool pages (2026-10-12).** Each pool page opens with
the sessions for the scrape's calendar day (New York time, from
`meta.updated_at`, not the build clock), stated with its date — "Swim times
today — Sunday, Oct 11" and a one-sentence list grouped by session type. It's
aimed at "where can I swim today" queries and answer engines. If the daily
refresh is missed, the heading keeps naming the scrape date, which is honest
but reads "today" for a past day; the refresh cadence is what keeps it true.
Closed pools with nothing that day get no block (the status line covers it),
and there is no holiday line, matching the 2026-09-12 decision.

Original plan, kept for the reasoning: lat/lng,
accessibility, nearest subway lines and parking; unlocks "pools near me"
sorting, `geo` in the JSON-LD, and the transit line each card is already built
to show.

**Do not put this in `scraper.py`.** That is the fragile daily path — four
requests per pool, residential IP only, 403 from any datacenter — and it is what
keeps the site's schedules alive. Coupling a second source's schema to it means
an outage or a markup change *there* breaks the daily refresh *here*, and the
failure would look like stale schedules rather than missing coordinates. This
data is also stable in a way schedules are not: a pool's latitude does not
change daily, so paying a daily fetch cost for it buys nothing.

Preferred shape: a hand-reviewed `data/pool_meta.json` keyed by `pool_code`
(`M260`, `B245`, …), committed, merged onto the pool objects at build time. 13
rows. It can be assembled once by hand in an afternoon and reviewed by eye,
which matters for coordinates — a wrong one sends someone to the wrong borough,
and nothing downstream can detect it.

Where the fields land: on the **pool object in `nyc_pools_live.json`** only.
`nyc_pools_meta.json` holds nothing but `updated_at` and `pool_count`, and
`schedules` is frozen for the mobile app — see the invariants.

**`nearest_subway` is already wired end to end except for the data.**
[PoolCard.jsx](src/components/PoolCard.jsx) renders `loc.nearest_subway` behind
a truthiness check, with a train icon, and has since before today; the scraper
has never produced the field, so the branch has simply never run. Populating it
lights up existing UI with no component changes. Anything else new — coordinates,
accessibility, parking — needs UI written for it, and needs adding to the pool
pages and the fallback too, or the parity invariant breaks.

Sourcing notes (unverified — check before relying on them): NYC Open Data
publishes DPR facility datasets that should carry coordinates keyed by property
code, which is what `pool_code` is; accessibility is described in prose on the
individual NYC Parks facility pages rather than as structured data, so it may
need reading by hand. Neither has been confirmed from this repo.

Once coordinates exist, `poolNode()` in [pool-schema.js](pool-schema.js) should
gain a `geo` property (`GeoCoordinates`), which is the single highest-value
structured-data addition for "indoor pool near me" queries. A "near me" *sort*
additionally needs the browser geolocation permission — a prompt on a page that
currently asks for nothing, so it should be opt-in behind a button rather than
fired on load.

**Step 5 — human-only, unchanged.** Search Console property + sitemap
submission (still parked, see below), the og-image replacement, and link
outreach to neighborhood blogs and swim clubs.

## Data refresh (runs locally, not on GitHub)

`nycgovparks.org` returns **403 Forbidden** to datacenter IPs, so the scraper
cannot run on GitHub-hosted runners. It needs a residential IP.

**It runs on the primary Mac** (there is no Raspberry Pi), daily at 06:00 local
via a launchd agent — since 2026-12-18 that is the most-used Mac, see DEPLOY.md. The secondary Mac is a dev machine with no scheduled job;
when the primary has been off, run `refresh.sh --if-stale 36` there by hand — it
exits without scraping unless the published data is already older than 36h. See
[DEPLOY.md](DEPLOY.md).

`refresh.sh` needs `.venv/` in the repo root. If it's missing the script falls
back to system `python3`, which doesn't have `requests`/`bs4`/`pydantic`, and
every run dies with `ModuleNotFoundError: No module named 'requests'`. Fix:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

Safety net: `refresh.sh` refuses to commit if the scrape returns fewer than 8
pools — guards against site HTML changes or network blips blanking the site.
There are currently 13 indoor pools, so <8 means something went wrong.

The "Last updated: …" line in the header comes from `nyc_pools_meta.json`
(`updated_at`), which the scraper rewrites on each run.

## UI state (App.jsx)

Defaults are opinionated for the most common use case:

- Borough: **Manhattan**
- Activity: **Lap Swim**
- Day: **Today**

Selections persist across reloads via `localStorage` (`poolfinder.borough` /
`.activity` / `.day`, no expiry) — the defaults above only apply on first
visit or when a stored value fails validation against the known filter
values (`usePersistedFilter` in `App.jsx`).

There is no "show closed pools" toggle. Closed pools have no schedules, so
whenever an activity or day filter is active they drop out on their own; with
filters off they show and sort last. Worth knowing when a pool you expect to
see isn't there — and why closure `notes` are invisible in the default view.

Filter helpers live in `src/utils.js`:

- `getBorough(pool)` — falls back to zip-prefix lookup when the scraped
  record has no `borough` field.
- `ACTIVITIES` + `matchesActivity` — regex-based session-type matching
  (Lap Swim, Open Swim, Family Swim, Learn to Swim, Water Exercise, Swim
  Team). Open Swim explicitly excludes "lap" to avoid double-matching.
- `matchesDay` — legacy weekday-name matching against the flat schedule's
  `days` string, for data scraped before `schedule_weeks` existed. Maps any
  day filter value (`Today`, `Tomorrow` or a picked ISO date) to a weekday
  name.
- `isPastToday` — when "Today" is active, hides schedules whose end time
  has already passed (parses `"9:45 a-11:15 a"` style ranges).

Pool sort order: open → transitioning → closed.

### Collapsible pool cards (added 2026-10-10)

Cards in the grid start collapsed: header (name, borough, status badge, arrow)
plus the filtered session times as chips. Clicking anywhere on the header —
name or arrow — opens the full card (notice, address, transit, phone, session
list, building hours, links). The click handler sits on `<header>`; the name is
a real `<button aria-expanded>` so keyboard and screen readers work, and its
clicks bubble up to the header. Don't add an `onClick` to the button too, or a
click toggles twice.

- Open state is a `Set` of `poolAnchorId`s in `App.jsx` (`openCards`), not in
  the card, so one control can drive the grid: it reads "Expand all" until
  every visible card is open, then "Collapse all". A `#pool-m260` hash (on load
  or on `hashchange`) opens that card. Nothing is persisted; every visit starts
  collapsed.
- A pool with `notes` shows an amber (red if closed) **Notice** button on the
  collapsed card. It opens the card and scrolls the notice — now first in the
  body — into view, so a warning is never silently behind the arrow.
- The collapsed body uses `hidden`, not conditional rendering, so the rendered
  DOM still contains everything the crawlable fallback does.
- The name no longer links to `/pool/<slug>/`; "Full schedule & directions",
  listed right under the phone number in the opened card, does.

### Homepage layout (redesigned 2026-10-27)

From the Figma "Pool Finder — Brand & UI" v4 mockups; decisions and rationale
are in `docs/superpowers/specs/2026-10-27-brand-ui-redesign.md`.

- **Header**: the lockup is the `<h1>` as live text ("NYC Indoor" over "Pool
  Finder", textContent "NYC Indoor Pool Finder"); a "Schedules checked today,
  8:25 am · NYC Parks" badge from `meta.updated_at` (`checkedLabel()`); a live
  headline (`liveSummary()`) that re-renders every minute and, on a picked day,
  describes that day instead. The headline and grouping are time-relative, so
  they have no fallback counterpart. The search box lives here.
- **Filters are always visible**: activity, borough and day share one bar pinned
  to the top of the viewport (`FilterBar`). It publishes its height as
  `--filters-h` (ResizeObserver) so the sticky map pane sits just below it,
  however the bar wraps. The mockup put activity chips in the navy header;
  they moved into the pinned bar on 2026-10-28 so they never scroll away.
- **Grouping**: still one card per pool. `leadSession()` picks the session a
  card leads with and its group — On now / Starting soon (≤60 min) / Later today
  / Done for today, or one dated group on other days. Pools whose sessions have
  all ended stay under Done for today rather than dropping to the directory.
  Neither the lead nor the headline ever uses a session starting before 5 am
  (NYC Parks am/pm typos — Roy Wilkins "12:00 a - 2:45 a"); those stay as chips.
- **Search** (`matchesQuery()`): name, neighborhood, borough, address over the
  bundled pools. Not persisted. While it has text it ignores the borough
  filter, and the closed list filters too. **A NYC ZIP is a location, not a
  match**: "10027" (no pool inside it) lists every pool nearest first from the
  ZIP's centre, with miles and a "10027" dot on the map. Centres come from
  `src/nycZips.js`, generated by `scripts/make_zips.py` from NYC Open Data
  MODZCTA (pri4-ifjk), including the building-only ZIPs each area absorbs. A
  5-digit non-NYC ZIP says so. A typed ZIP outranks Near me while it's there.
- **Near me**: opt-in geolocation, held in memory only, never stored or sent
  (the privacy page says so). Adds miles to cards, sorts each group nearest
  first, puts a "You" dot on the map. More than 30 mi from Midtown shows "Not
  in NYC" and no distances.
- **Map**: `src/components/PoolMap.jsx` over `src/nycMap.js`, generated by
  `scripts/make_map.py` from NYC Open Data borough boundaries (gthc-hcne),
  OpenStreetMap and the MTA's stations — see "Map layers" below. **It always
  covers the whole city**: every
  pool is on it whatever the borough filter — matching pools with their lead
  time, closed pools with a cone/no-entry icon, and the rest as grey "no lap
  swim" rings. The borough only sets the starting view (`focus`); drag to pan,
  wheel/pinch or +/− to zoom, and the expand button shows the whole city. The
  view takes the pane's shape (tall on phones) and pins are sized in screen
  pixels (`k` = view units per pixel), so they stay legible at any zoom; a
  drag never counts as a pin click. Desktop: sticky right column. Below `lg`:
  floating Map button → full-screen map with List. No tiles, no third-party
  requests.
- **Map layers** (added 2026-12-18). `make_map.py` bakes everything into
  `src/nycMap.js` (bundled, so precached and offline) and `public/nyc-map.svg`
  (the pool pages' crop); nothing is fetched at runtime.
  - *From OpenStreetMap, via the Overpass API:* parks of ~4 ha and up inside
    the five boroughs (the ~45 biggest carry a name), lakes, subway track, and
    the real coastline for New Jersey, Westchester and Nassau, which replaced
    the hand-traced New Jersey shore. Tidal rivers OSM maps as areas (the
    Hudson above the Bronx, the Hackensack) are cut out of that surrounding
    land *under* the boroughs, so they can never paint over a borough
    shoreline.
  - *From the MTA (data.ny.gov 39hk-dx4f, the dataset `make_pool_meta.py`
    already uses):* one dot per station complex with its name and daytime
    routes — so the map and "Nearest subway stations" name a station alike.
  - *No streets, on purpose:* unlabelled streets are texture, labelled ones
    are megabytes, and Get directions already hands off to a real map.
  - *Subway lines are one strand per trunk colour* (redrawn 2026-12-18; the
    first version was a single grey line). The 4/5/6 share one green line;
    where colours share a street (Central Park West, Queens Boulevard, Fourth
    Avenue) the strands run side by side, `STRAND_GAP` apart, always in the
    `TRUNKS` order. `strands()` in `make_map.py` does it per sample: find the
    other colours running parallel within reach for a sustained distance,
    take a slot among them, shift sideways, ease in and out. Sides are decided
    locally (the first colour in the group sets "left") — a global
    orientation was tried and cannot work, because three lines can pairwise
    share track in ways no single direction satisfies. Two clean-ups follow:
    branch ends are welded onto wherever their trunk was actually drawn
    (otherwise a short stub sits beside a shifted trunk), and points that
    double back on the inside of a tight bend are dropped. The A/C/E blue is
    desaturated towards steel so it can't be read as a "starts soon" pin.
    Stations are white bars across every strand that stops there, a dot when
    there is one.
  - *The map is held to WCAG 2 AA by the generator.* Colours live in
    `make_map.py` (`SURFACES`, `TRUNKS`, the label colours) and reach the
    page as `NYC_MAP.colors` and each line's `color`. Every line is tuned to
    the same contrast (3.2:1; AA needs 3) and every name to 4.6:1 (AA needs
    4.5) against land, park *and* water, and the script exits without writing
    if anything fails. So the MTA's hues are deepened: yellow is a dark gold,
    the G an olive, and the A/C/E blue is *lightened* to match. Station names
    are small and regular-weight in a passing grey — subtle by size, never by
    paleness. Water and parks were lightened slightly to leave the lines room.
    Never hand-pick a base-map colour in `PoolMap.jsx` or `pool-page.js`.
  - *Zoom levels* (constants at the top of `PoolMap.jsx`): lines always;
    station dots and park names from a borough-wide view; station names only
    when zoomed in further, where borough names drop out. `placeLabels()`
    fits names greedily over the whole map (pools' own labels always win), so
    panning never makes a name pop in or out — only zooming does.
  - *Pool pages:* the crop comes from `nyc-map.svg`; `stationLabels()` in
    `pool-page.js` writes the names of up to six nearest stations into the
    page as real text.
  - *Credit:* "© OpenStreetMap" in the homepage legend and "Map data ©
    OpenStreetMap contributors" under each pool-page map are required by the
    ODbL. Keep them while any OSM layer remains.
  - *Size:* `nycMap.js` went from 60 KB to 151 KB (24 → 59 KB gzipped), all in
    the app bundle; the coloured strands were 11 KB of that (4 KB gzipped). Paths use relative coordinates to keep it there; the
    thresholds at the top of `make_map.py` are the levers.
  - *Regenerating:* `python3 scripts/make_map.py --cache some/dir`. The public
    Overpass servers are often at capacity (502/504, and 406 without a
    User-Agent); the script retries across mirrors and `--cache` resumes with
    whatever already downloaded. `PAN` in the script is how far the reader can
    pan past the frame — `PoolMap.jsx` reads it as `NYC_MAP.pan`, and the
    surrounding land is drawn exactly that far.
- **Map summary box** (added 2026-12-18): on desktop a pin click opens
  `MapPoolBox` over the top of the map pane — the lead session's times, the
  activity, the pool and neighbourhood, its other times as chips, then
  "Details in list" (the old scroll-and-open) and "Full schedule &
  directions". It exists so a reader can look at a pool without losing the
  map. It was chosen over embedding the pool page or a hand-built panel
  because it costs no data and almost no code: `PoolSummary`/`summaryOf()`
  were lifted out of `PoolCard` and both the card and the box render them.
  Don't give the box its own idea of how to summarise a pool. Phones are
  unchanged for now; the same box could sit over the full-screen map later.
- **News**: a dismissible one-line strip (`NewsBanner`, dismissal per story in
  localStorage) plus a tag on the story's pool card (`NEWS.poolName`/`NEWS.tag`).

### Accessibility (WCAG 2.2 AA, audited 2026-12-18)

The site is held to WCAG 2.2 level AA. On 2026-12-18 it was audited and every
failure found was fixed.

**What was checked**

- *Automated:* `npm run audit:a11y` (`scripts/a11y-audit.mjs`) runs axe-core
  with the WCAG 2.0/2.1/2.2 A and AA rules over 38 page states: the homepage
  on desktop and phone with cards open, the map box open, the phone map, the
  day picker, an empty result, the no-JS fallback; all 14 pool pages; the
  privacy page and the news article. Some states run with the clock forced to
  mid-morning and mid-afternoon, because the "on now" colours only exist while
  a session is running — a first scan at 10 pm passed the green "On now" text
  that fails at 3.7:1. Result after the fixes: 0 violations.
- *By hand (scripted keyboard and layout probes):* Tab order and a visible
  focus indicator on every stop; nothing scrolling sideways at 320 px; inline
  links not marked by colour alone; heading order; motion.

**What was fixed**

- *Contrast:* muted text at 80% opacity (3.3–3.5:1, ~270 places) is now full
  `text-muted`; greyed borough pills, which are still clickable, are readable
  with a dashed outline instead of pale; green and blue small text use the
  darker `--color-open-ink` / `--color-tile-ink`; the "on now" map pin is the
  darker green behind its white time; on pool pages the hero subtitle (a CSS
  specificity bug had it grey on navy at 2.8:1), the timeline bars (finished
  sessions were faded to 45% opacity, text included), two bar colours, the
  now-line tag and the pool's name tag on its map.
- *Map:* keyboard operable (arrow keys pan, + / − zoom, 0 whole city);
  double-click zooms in on the spot, so nothing needs a drag; pins show a
  focus ring; only pins inside the frame are Tab stops (focusing a clipped,
  out-of-frame pin made the browser scroll the page to nowhere); the SVG is a
  `group`, not an `img`, so its buttons are exposed; pin names start with the
  text drawn on them.
- *Phone map:* now a real modal dialog — focus moves in, Esc closes, the page
  behind is `inert`, focus returns to the Map button.
- *Announcements:* the header sentence is a `role="status"` region, so a
  filter change is spoken.
- *Motion:* the "on now" dot pulses three times and stops, and not at all
  under `prefers-reduced-motion`.
- *Layout:* pool pages no longer scroll sideways at 320 px; `scroll-padding`
  keeps a focused control out from under the pinned filter bar and the
  floating Map button.
- *Links:* "Add to calendar" is underlined (it sits inside a line of text) and
  its accessible name starts with those words.

**What was not checked** — say so if asked whether the site "is compliant":
a real screen reader (VoiceOver, NVDA); Safari and Firefox; a physical phone;
text-spacing overrides (1.4.12) and 200% browser zoom beyond the 320 px reflow
test; the PDF and external pages the site links to. axe also marks ~20–60
items per page "needs review" where it cannot compute a background (text over
the map, the timeline bars); those were resolved by calculation — the map's
by `make_map.py`, which refuses to write a failing colour, the bars by the
pairs in `BUCKET_STYLE` — not by eye.

**Rules that keep it passing**

- Text and white-on-colour labels: `text-muted` at full opacity,
  `text-open-ink`, `text-tile-ink`. Never `text-open`, an opacity-reduced
  text colour, or brand blue on a tinted surface. The static pages repeat
  these by hex (`#0b7350`, `#145fd3`, `#4f6278` on tints, `#c93c1a` behind
  white text where the brand red was).
- A control that can be clicked must be readable; only a truly `disabled`
  one may be pale.
- Anything that moves stops by itself within five seconds.
- A new interactive SVG element needs the `map-pin` class (focus ring) and an
  accessible name that begins with its visible text.
- Run `npm run audit:a11y` after touching colours, markup or the map — and
  remember it cannot test the keyboard.

### Pool pages (redesigned 2026-10-27)

`pool-page.js` follows the "Pool detail v4" mockup: navy header with a stats
row (lap swim / today / entry / nearest subway — "Membership, from $25/yr",
never "Free"), Up next, today as a timeline (desktop, decorative) and a list
(mobile), "Lap swim this week", Good to know, Getting there (a crop of
`public/nyc-map.svg` from `scripts/make_map.py` via `<svg><image>`), About this
schedule, then everything the page had before: full two-week timetable,
building hours, costs, nearby pools.

- The build day and the next are both pre-rendered (`data-pp-day`); the inline
  `LIVE_SCRIPT` shows the reader's day, or hides both and shows a "built on"
  note if neither matches. Without the script the build day shows.
- Timeline, counts and live blocks skip school "Swim For Life" classes and
  am/pm-typo starts before 5 am; the full timetable keeps them as posted.
- **Add to calendar** (`src/calendar.js`, shared with the homepage cards): each
  link is the whole event as an `.ics` data URI — works offline, sends nothing.
  Events name `TZID=America/New_York` without a VTIMEZONE block (calendars
  resolve the name; embedding it doubled page weight). On pool pages the links
  live on the Today list rows (one per session per day); Up next copies its link
  from the matching row (`data-k`) when the live script runs.
- `[hidden]{display:none!important}` in the page style is load-bearing: the
  stats grid and flex rows would otherwise override the attribute.

## Known gotchas

- **`.venv/` is required and gitignored.** A fresh clone can't run
  `refresh.sh` until you create it — see the data refresh section above.
- **Push auth.** Uses the login keychain, so the job only fires while that Mac
  is awake and logged in. That gap is what `refresh.sh --if-stale 36` covers,
  run by hand from either Mac. See DEPLOY.md.
- **Fallback HTML and React must agree.** See the SEO section — divergence
  reads as cloaking, and nothing in the build catches it automatically.
- **Membership prices are hand-typed.** They have a "checked on" date, not a
  scrape. See the membership section.
- **Vite `base` (`vite.config.js`) and `SITE_URL` (`vite-plugin-seo.js`) are
  independent constants that must describe the same URL.** Both say the site is
  at the root of `pools.thinkdesign.com`. Change one without the other and you
  get either 404'd assets or canonical/JSON-LD/sitemap URLs pointing at the
  wrong place — silently, since nothing in the build compares them.
- **Borough inference relies on zip prefix.** If NYC ever assigns a new
  zip prefix outside the table in `utils.js`, those pools will fall into
  the "Other" bucket.
- **Activity regexes are heuristic.** New session-type strings from the
  scraper may not match any of the six buckets and will be invisible
  while a specific activity is selected. Check `ACTIVITIES` if a real
  session goes missing.

## Open follow-ups

Needs a human (can't be done from the repo):

- **Submit `sitemap.xml` in Google Search Console** — see below, it's more
  involved than it sounds. Started 2026-08-03, parked before completion.
- **Replace `public/og-image.png`** and then add `og:image` to the pool pages —
  see [Images](#images-og-card-icons-and-a-known-gap).
- **Re-verify membership prices** and bump `MEMBERSHIP_CHECKED`; they are now
  quoted on 15 pages and in structured data. See
  [Membership pricing](#the-stakes-went-up-on-2026-09-08--please-re-verify).
- ~~Add the pool sitemap to the root robots.txt~~ — **done 2026-09-01.**
  Search Console submission is still parked (see below); the robots.txt line
  covers Bing and other crawlers in the meantime.

### Search Console — parked, and why it's fiddly

**Submitting the sitemap is the easy part. Getting a verified property is not.**
Search Console won't accept a sitemap until the property exists and is verified.
The move to its own subdomain makes this simpler still:

- Either a **Domain property** for `thinkdesign.com` (a DNS TXT record, which
  also covers the subdomain) or a **URL-prefix** property for exactly
  `https://pools.thinkdesign.com/` works.
- For a URL-prefix property, verification is easiest via the **HTML tag** method.
  Google issues a token; add `<meta name="google-site-verification" content="…">`
  to `index.html`, push, and Netlify has it live within a minute or two. Then
  click Verify. The HTML-file method also works — drop the file in `public/` and
  it lands at `/<file>.html` — but the meta tag is one line and can't be
  forgotten during a rebuild.
- Once verified, the sitemap field wants just `sitemap.xml` (it's relative to
  the property URL).
- You must be signed into the Google account that should own the property.

Blocked on 2026-08-03 because the Claude in Chrome extension had
`search.google.com` in its blocked-sites list. Granting the extension access to
that host is the first step next time.

The move to `pools.thinkdesign.com` collapsed the last of the old blockers: the
site owns a domain root, so its own `robots.txt` advertises the sitemap and a
URL-prefix property covers the whole site. Search Console still needs a verified
property before Google will take a submission. Add the new property when you do
— the old `thinkdesign.com/pools/` prefix, if it was ever created, should be
left to age out behind the 301.

Code:

- ~~Per-pool pages, homepage pool index, filter state in the URL~~ —
  **Steps 1–3 built 2026-09-08**, browser-verified. See
  [SEO roadmap](#seo-roadmap--per-pool-pages-planned-2026-09-08) above; Step 4
  (location metadata) is the only code step left, and Step 5 needs a human.
- Scrape membership pricing instead of hand-maintaining it — the URL is
  stable and the markup is a clean table.
- Geolocation / "pools near me" sort (needs lat/lng in the scraped data;
  currently only address + zip). Step 4 of the SEO roadmap.
- Surface a clear empty-state when a borough/activity/day combo has no
  matches *because everything ended for today* vs. *no schedule at all*.
- ~~Add a small banner if `meta.updated_at` is more than ~48h old~~ — **done**;
  `STALE_AFTER_HOURS` in `src/utils.js` and the banner in `App.jsx`.

## Operational checks

- **Site looks empty / blanked out:** check the most recent commit on
  `main` — if `refresh.sh`'s 8-pool guard tripped,
  `~/Library/Logs/poolfinder-refresh.log` on the primary Mac will say so.
- **Deploy didn't run:** Actions tab → "Deploy". The `deploy-wpe` job needs
  the `WPE_SSHG_KEY_PRIVATE` secret; the Pages redirect job needs the Pages
  source set to **Actions** (not a branch), under repo Settings → Pages.
- **Manual refresh:** `./scripts/refresh.sh` from the repo root on either
  Mac. Safe to run by hand; it pulls, scrapes, sanity-checks, and only
  pushes if the data actually changed. It refuses to run off `main`.
- **Data going stale:** if `meta.updated_at` is drifting past ~36h, the primary
  Mac has been off. Either wake it and `launchctl kickstart` the agent (label
  in DEPLOY.md), or run `./scripts/refresh.sh --if-stale 36` from the other Mac.

## Dated schedules (this week / next week)

NYC Parks serves **any** week of a rec center's schedule at

```
/facilities/recreationcenters/<POOL_CODE>/schedule/<YYYY-MM-DD>   # a Monday
```

The undated `/schedule` is just that endpoint defaulting to the current week.
The scraper passes an explicit Monday for both weeks, so a run that straddles
midnight can't produce a half-shifted result.

The day-column headers read `Monday 9/7`. The scraper used to strip that date
(`DAY_DATE_SUFFIX_RE`) and keep only the weekday, which is why the schedule data
was an undated recurring grid and why a "next week" filter had nothing to filter
on. It now keeps the date, and cross-checks each column's `m/d` against the date
requested — if the site ever ignores the date in the URL, the week is dropped
rather than silently mislabelled.

Each day cell also carries things the old parser discarded:

| Markup | Meaning |
| --- | --- |
| `div.center-hrs` | that day's building hours, or `Closed` |
| `div.alert` + `h3` | holiday notice — "Labor Day: Recreation Centers will be closed." |
| `div.alert-error` | "There are no programs at this pool today." |

These land in **separate fields**, `holiday` and `note`, because only one of
them is worth showing. "There are no programs at this pool today" restates an
empty list; "Labor Day: Recreation Centers will be closed" explains it. Any
front-end that wants to surface a closure reason should read `holiday` and
ignore `note` — do not re-derive the distinction with a regex over the prose,
the markup already draws it.
| `p.program` | a session: time, `a.program-popup` name, `span.room` |

**A week with no programs at all collapses the body row into one `colspan`
cell** ("There are no programs scheduled at this time") instead of seven. Zip
that against seven headers and you pair it with Monday and lose Tuesday–Sunday,
leaving a one-day week. `parse_schedule` detects the mismatch, and emits seven
empty days carrying the week-level note. Any other header/cell count mismatch
drops the week rather than guessing.

**Page-level notices are now scoped to alerts outside the schedule table.**
`div.alert-error` is used both for real closure banners and for the per-day
"no programs" line inside the grid; the old page-wide `find_all` swept up both.

### Two shapes, on purpose

- `schedules` — flat, undated, **current week only**, cleared when the pool is
  closed. This is what the **mobile app** reads; leave its shape alone. Adding
  dated rows here would list Monday twice.
- `schedule_weeks` — `[{start, end, days: [{date, weekday, building_hours,
  note, sessions}]}]`, both weeks, populated even for closed pools. The website
  uses this.

Why closed pools still get weeks: Chelsea (M260) is closed as of 2026-09-05 and
reopens 9/8 with 17 sessions in the 9/7–9/13 week.

### Reopening pools surface on the day they reopen

`reopeningDate(pool, dayKey)` returns the first date **on the selected day** on
which a closed pool actually has sessions, or null. A pool it returns a date
for is promoted into the grid for that day and removed from the closed list —
being in both would have the same pool saying two different things.

The date comes from the timetable, never from the closure prose. For Chelsea
three independent sources agree on 2026-09-08, which is the check worth
repeating if this logic is ever touched:

| Source | Value |
| --- | --- |
| Notice text | "The center will reopen to the public on Tuesday, September 8." |
| `reopens` (regex over the notice) | `September 8` |
| First day in range with sessions | `2026-09-08` |

Note it correctly skips Monday 9/7 — Labor Day, zero sessions — rather than
taking the first day of the week.

The card does **not** read as open: `StatusBadge` swaps to the amber
`transitioning` style and reads "Reopens Tue 9/8", and the schedule heading
gains "· from Tue 9/8". `isClosed` in `PoolCard` becomes
`status === 'closed' && !reopening`, which is what lets the timetable render at
all — so if you add another closed-pool branch there, check both flags.

Since 2026-09-20 the day filters are single days (Today / Tomorrow / +2 / +3),
so promotion is per-day: a closed pool joins the grid only when the selected
day itself has sessions. The build-time SEO fallback mirrors the *unfiltered*
view and needs no matching change.

### What the dates fixed

Filtering is now by calendar date, not weekday name, so **Today on a holiday is
genuinely empty**. Before this change, selecting Today on Labor Day (9/7) would
have shown every pool's usual Monday sessions — all 13 centers are closed.

Verified 2026-09-05, this week vs next: Chelsea 0→17, Constance Baker Motley
19→0, Shirley Chisholm 23→9, St. John's 37→30, Gertrude Ederle 17→14, Roy
Wilkins 16→13. (The week pills these numbers justified were replaced by
single-day pills on 2026-09-20; the dated filtering they proved remains.)

### Filter values vs. labels (redesigned 2026-10-27)

The day chips are **Today · Tomorrow · Pick a day**. `Today` and `Tomorrow`
are relative tokens (offsets 0 and 1 from the reader's today), so a tab left
open past midnight keeps meaning "today". Any later day is the **picked ISO
date itself** (`'2026-10-29'`), chosen from a calendar of every date the
scraped weeks cover (`availableDates()`); once picked, the third chip shows it
("Thu 10/29").

What persists — in the URL *and* localStorage — is always the **resolved ISO
date** (`?day=2026-10-29`), so a copied link pins the calendar day the sharer
meant. Reading maps it back by offset from the reader's today: 0 → Today,
1 → Tomorrow, 2–21 → the date itself; anything past or further out falls
through URL → stored → the Today default. That fall-through is also the
migration story: stale stored dates self-clean, the legacy raw
`Today`/`Tomorrow` tokens still read, and the retired values (`Plus2`/`Plus3`,
the week values, old `?day=thisweek` links) land on Today. The pair is
`dateForDayFilter` / `dayFilterValue` in `utils.js`.

A picked date with no matching sessions still selects — the empty state says
what was asked for and when it next happens. The 2026-09-20 design (four
relative pills, the +2/+3 labelled by weekday name) was replaced because it
only reached four days ahead while the data covers about two weeks.

## The privacy page is indexable (changed 2026-09-05)

`public/privacy/index.html` used to carry `<meta name="robots" content="noindex">`,
which is why the sitemap listed only the homepage — a noindex page in a sitemap
is a contradiction Search Console reports as *"Submitted URL marked 'noindex'"*.
The noindex is gone, it now has a canonical and a description, and the sitemap
lists it.

`vite-plugin-seo.js` builds the sitemap from a `pages` array now rather than
hardcoding one URL. Two rules for anything added to it: it must not carry a
noindex, and it only gets a `lastmod` if there is a real date to point at — the
privacy page has none, so it carries none rather than a guessed one. Pool
anchors stay out; they are fragments, not URLs.

It is linked from a footer at the bottom of the page, so crawlers reach it by
following a link rather than only through the sitemap. **That footer exists
twice** — in `App.jsx` and again in `buildFallbackHtml()` in
`vite-plugin-seo.js` — and the two must keep saying the same thing, same links
in the same order. Nothing in the build catches drift; see the cloaking note in
the SEO section.

## Holiday closures on the cards

`holidaysForFilter(pool, dayKey)` returns the named closures on the selected day. Cards used to render each as an amber line above the session
list ("Mon 9/7 Labor Day: Recreation Centers will be closed."); that notice was
removed on 2026-09-12 — it repeated on every card and lingered all week after
the holiday had passed. Pool pages dropped it the same day; an empty day there
just reads "No swim sessions scheduled."

`holidaysInRange(pools, …)` is the page-level counterpart, and exists for the
case the per-card version cannot cover: **when a holiday empties the grid there
is no card left to carry the explanation.** Selecting Today on Labor Day used to
render "No pools match your filters", blaming the reader's filters for a
citywide closure. It now reads:

```
Labor Day — recreation centers are closed.
No pools have sessions on Mon 9/7.
```

This is filter-dependent and so has no counterpart in the build-time SEO
fallback, which mirrors the *unfiltered* view — the same reasoning as the
staleness banner. See the note in `vite-plugin-seo.js`.

## PWA (installable + offline)

Added with `vite-plugin-pwa` (`generateSW` mode). What ships: a
`manifest.webmanifest`, a Workbox service worker precaching the app shell, and
an icon set under `public/icons/`.

### Why offline actually works here

`App.jsx` imports `nyc_pools_live.json` **at build time**, so the JS bundle *is*
the data. Precaching the shell therefore precaches every schedule — which is the
whole point at a pool door with no signal. There is no runtime fetch to make
resilient.

`dist/nyc_pools_*.json` is excluded from the precache (`globIgnores`): it exists
only for the mobile app, the website never reads it, and precaching 150KB nobody
fetches is pure waste.

### Staleness still works, and that is not an accident

The obvious worry with offline caching is serving month-old schedules silently.
It doesn't happen: `meta.updated_at` is baked into the cached bundle and
`dataAgeHours()` compares it against the **live** clock, so a stale cache
reports itself stale and the 48h banner fires normally.

### Update flow

`registerType: 'prompt'`. A new build waits rather than replacing the page a
reader is looking at; `UpdatePrompt.jsx` shows a toast with a Refresh button and
re-checks hourly for long-lived installed sessions. If the reader ignores it,
the staleness banner is the backstop.

**`sw.js` and `manifest.webmanifest` are configured `max-age=0, must-revalidate`**
(see `netlify.toml`). This is the one piece that must not be got wrong: a cached
service worker pins returning visitors to an old build forever and no prompt can
fire. `workbox-*.js` is content-hashed and stays immutable.

**Cloudflare currently overrides that**, verified 2026-09-05: `/sw.js` comes back
`max-age=14400` (4h). It is the edge, not Netlify — `/assets/*` and
`/workbox-*.js` both keep the repo's `immutable` rule, and a cache-busting
request that reached origin (`cf-cache-status: MISS`) still returned 14400.
Cloudflare's Browser Cache TTL raises short max-ages on extensions it caches:
`.js` yes, `.webmanifest` no, which is exactly the split seen live.

The practical impact is small — browsers do not serve the service worker script
from the HTTP cache anyway (`updateViaCache` defaults to `'imports'`, plus the
spec's 24h bypass) — so update prompts still fire. To make it correct, add a
Cloudflare Cache Rule bypassing `/sw.js`. That is a dashboard change, not a repo
one.

### Fonts

The brand faces — Bricolage Grotesque (headings), Instrument Sans (body), DM
Mono (session times) — are self-hosted in `public/fonts/`, never loaded from a
font CDN. They are Latin-subset woff2 files copied out of the Fontsource 5.3.0
packages (not installed as dependencies), with their OFL licences alongside.
`public/fonts/fonts.css` declares them and is linked, not bundled, so the app,
the no-JS fallback, the pool pages, the news article and the privacy page all
share one stylesheet. Tailwind's `font-sans` / `font-display` / `font-mono`
point at them (`src/index.css`). The woff2 files are precached for offline use.
Their filenames aren't content-hashed, so `/fonts/*` must not be given an
immutable cache header.

### Icons

`scripts/make_icons.py` draws them — the Figma "Logo/App icon": a white map pin
with two waves and a lane-red dot on tile blue (`#1668e3`), from the Figma path
data — and is committed so any size can be regenerated. The header uses the
same mark the other way round (blue pin, white waves) via `LogoMark.jsx`. It needs Pillow, which
system `python3` has; it is deliberately **not** in `requirements.txt`, because
that file is the scraper's and `refresh.sh` must stay lean.

`og-image.png` is untouched and remains the social card. It is a 548x289
placeholder that squashes badly into a square, which is why the favicon now
points at `icons/favicon-32.png` instead.

Maskable icons inset the glyph to the middle 80% so Android's circular crop
doesn't shave it. iOS ignores the manifest for the home-screen label and uses
`apple-mobile-web-app-title` ("Pool Finder") — `<title>` is far too long to fit.

### Gotchas

- **`npm run dev` has no service worker** (`devOptions.enabled: false`). Test
  with `npm run build && npm run preview`, never the dev server.
- `directoryIndex: 'index.html'` is set so an offline visit to `/privacy/`
  resolves to the precached `privacy/index.html` rather than falling through to
  the app shell.
- The SEO plugin is listed **before** `VitePWA` in `vite.config.js` so the
  service worker hashes the final index.html — the one carrying the injected
  JSON-LD and no-JS fallback. Reversing them would precache a pre-injection
  shell and quietly serve crawlers different HTML than visitors.
- `UpdatePrompt` is filter-independent UI with no counterpart in the build-time
  SEO fallback, same as the staleness banner.

### Open question: overlap with the mobile app

There is already a mobile app consuming `nyc_pools_live.json`. An installable
PWA covers overlapping ground; worth deciding whether they complement each other
or whether one should be retired, before investing further in either.

## News articles (added 2026-10-04)

`public/news/st-marys-reopening/` is a hand-written static article (Ray's first
visit after St. Mary's reopened), with its photos beside it. Like `/privacy/` it
is a plain file Vite copies to `dist/`: no React mount, no build-time generation,
so there is no fallback parity to police inside it. Wiring:

- Linked from the news banner via `NEWS.postUrl` / `NEWS.postLabel` in
  `src/copy.js`; both render sites (`<NewsBanner>` and `newsHtml()`) read them.
  Deleting `NEWS` later should not delete the article, only the banner link.
- Since 2026-10-27 the homepage shows only a one-line strip (headline + link,
  dismissible) and a tag on St. Mary's card; `NEWS.photo` and `NEWS.summary`
  are no longer rendered on the homepage (the summary is the strip's tooltip).
  The banner deliberately doesn't link the Bronx Times; the article cites it.
- Listed in the sitemap in `vite-plugin-seo.js` with a hand-set `lastmod`; bump
  it when the article is edited.
- The HTML is precached by the service worker (same as `/privacy/`); the JPGs
  are not, because `globPatterns` has no `jpg`. Photos were resized to 1600px
  and had EXIF (including GPS) stripped; do the same for any new ones.
- Membership facts in the article are hand-typed from `src/membership.js`
  (checked Aug 31, 2026). If those prices change, update the article too.
