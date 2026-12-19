#!/usr/bin/env python3
"""Has the NYS Parks page for Riverbank's pool changed since we last looked?

Riverbank is not scraped — its timetable is typed by hand into
data/riverbank.json from whatever NYS Parks has posted. This script is the
tripwire for "they posted something new": it reads the park's page, keeps only
the parts about the pool, and compares them with the snapshot in
data/riverbank-watch.json.

    python3 scripts/check_riverbank.py            # compare; print what changed
    python3 scripts/check_riverbank.py --update   # rewrite the snapshot

Exit codes: 0 nothing changed, 1 something changed (the differences are
printed), 2 the page or a linked document could not be read.

What it watches:
  - the pool-hours text on the page (the Aquatics block, up to the next
    complex's heading);
  - the pool admission prices;
  - the documents the page links to that could carry pool times (aquatics,
    swim, holiday hours, the program guide, any non-skating schedule): which
    ones there are, and the contents (SHA-256) of each — a new timetable can
    be uploaded under an unchanged URL.

scripts/watch_riverbank.sh runs this every morning on the primary Mac and
opens a pull request when it exits 1; merging that pull request accepts the
new snapshot as the baseline. Nothing edits data/riverbank.json — reading a
new timetable is still a person's job.

Standard library only.
"""

import hashlib
import html
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

PAGE = "https://parks.ny.gov/visit/state-parks/riverbank-state-park-denny-farrell-riverbank-state-park"
# RIVERBANK_SNAPSHOT points the comparison at another file — for trying the
# watch against a doctored snapshot without touching the real one.
SNAPSHOT = Path(
    os.environ.get("RIVERBANK_SNAPSHOT")
    or Path(__file__).resolve().parent.parent / "data" / "riverbank-watch.json"
)
USER_AGENT = "Mozilla/5.0 (compatible; page-watch/1.0)"
# Which of the page's ~35 documents are watched: anything that could carry pool
# times. The rest (picnic rules, tennis permits, film-shoot forms) would only
# raise false alarms. A skating schedule is a schedule, but not ours.
ABOUT_THE_POOL = re.compile(r"aquatic|pool|swim|holiday|program[ _-]?guide|schedule", re.I)
NOT_THE_POOL = re.compile(r"skat", re.I)


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    return urllib.request.urlopen(req, timeout=60).read()


def lines_of(fragment):
    """Visible text of an HTML fragment, one line per block element."""
    fragment = re.sub(r"<(br|/p|/li|/h\d|/div|/tr)\b[^>]*>", "\n", fragment, flags=re.I)
    text = html.unescape(re.sub(r"<[^>]+>", "", fragment)).replace("\xa0", " ")
    return [line for line in (re.sub(r"\s+", " ", raw).strip() for raw in text.split("\n")) if line]


def between(page, start, end, back=0):
    """The HTML from `start` (optionally `back` characters earlier) to `end`.
    None when either marker is missing — the page was redesigned."""
    i = page.find(start)
    if i < 0:
        return None
    j = page.find(end, i)
    if j < 0:
        return None
    cut = page[max(i - back, 0) : j]
    return cut[: cut.rfind("<")] if "<" in cut else cut  # never end inside a tag


def read_page():
    page = fetch(PAGE).decode("utf-8", "replace")
    pool = between(page, "Pool Hours of Operation", "Athletics Complex")
    aquatics = between(page, "212-694-3660", "Pool Hours of Operation")
    # The prices sit in an accordion; its drawer ends where the next item begins.
    fees = between(page, "Aquatics/Pool Entry", "c-accordion-item__heading")
    documents = {}
    # The Resources list writes its links without quotes (href=/sites/...), so
    # both forms are matched.
    for quoted, bare, label in re.findall(
        r'<a\b[^>]*?\bhref=(?:"([^"]+)"|([^\s>]+))[^>]*>(.*?)</a>', page, flags=re.S
    ):
        href = quoted or bare
        if "/sites/default/files/" not in href:
            continue
        url = urllib.parse.urljoin(PAGE, html.unescape(href))
        text = " ".join(lines_of(label))
        name = f"{text} {url}"
        if url in documents or not ABOUT_THE_POOL.search(name) or NOT_THE_POOL.search(name):
            continue
        documents[url] = {"text": text, "url": url, "sha256": hashlib.sha256(fetch(url)).hexdigest()}
    return {
        "page": PAGE,
        # A missing section is recorded as such, so a redesign shows up as a
        # change rather than as silence.
        "pool_hours": lines_of(pool) if pool else ["(section not found on the page)"],
        "aquatics_notes": lines_of(aquatics) if aquatics else ["(section not found on the page)"],
        "pool_fees": lines_of(fees) if fees else ["(section not found on the page)"],
        "documents": sorted(documents.values(), key=lambda d: d["url"]),
    }


def differences(old, new):
    out = []
    for key, title in (
        ("pool_hours", "Pool hours on the page"),
        ("aquatics_notes", "Aquatics notes on the page"),
        ("pool_fees", "Pool admission prices"),
    ):
        before, after = old.get(key, []), new[key]
        if before != after:
            out.append(f"{title} changed:")
            out += [f"  - {line}" for line in before if line not in after]
            out += [f"  + {line}" for line in after if line not in before]
    was = {d["url"]: d for d in old.get("documents", [])}
    now = {d["url"]: d for d in new["documents"]}
    for url in sorted(set(now) - set(was)):
        out.append(f"New document: {now[url]['text']} — {url}")
    for url in sorted(set(was) - set(now)):
        out.append(f"Document removed: {was[url]['text']} — {url}")
    for url in sorted(set(now) & set(was)):
        if now[url]["text"] != was[url]["text"]:
            out.append(f"Document renamed: {was[url]['text']} -> {now[url]['text']} — {url}")
        if now[url].get("sha256") != was[url].get("sha256"):
            out.append(f"Document contents changed (same link): {now[url]['text']} — {url}")
    return out


def main():
    update = sys.argv[1:] == ["--update"]
    if sys.argv[1:] and not update:
        sys.exit(__doc__)
    try:
        new = read_page()
    except Exception as e:  # noqa: BLE001 — any failure is "could not read"
        print(f"Could not read the page or one of its documents: {e}")
        sys.exit(2)
    old = json.loads(SNAPSHOT.read_text()) if SNAPSHOT.exists() else {}
    changes = differences(old, new)
    if update:
        SNAPSHOT.write_text(json.dumps(new, indent=2, ensure_ascii=False) + "\n")
        print(f"Snapshot written to {SNAPSHOT}.")
    if not changes:
        print("No change to Riverbank's pool hours, prices or documents.")
        return
    print("\n".join(changes))
    if not update:
        sys.exit(1)


if __name__ == "__main__":
    main()
