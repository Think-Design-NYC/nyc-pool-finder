#!/usr/bin/env python3
"""Generate src/nycMap.js — the flat map behind the homepage map pane and the
pool pages' "Getting there" map — and public/nyc-map.svg, the same drawing as
a standalone file.

Sources, all read here and never at runtime (the map works offline and makes
no third-party requests because everything is drawn once and committed):

  - NYC Open Data "Borough Boundaries" (gthc-hcne), the shoreline-clipped
    version, so land is land and the rivers come out as gaps.
  - OpenStreetMap, through the Overpass API: parks, lakes and rivers, subway
    track, and the coastline around the city (New Jersey, Westchester,
    Nassau). © OpenStreetMap contributors, ODbL — the credit on the homepage
    map and on each pool page's map is a licence condition, not decoration.
  - MTA Subway Stations (data.ny.gov 39hk-dx4f) for station names and routes —
    the same dataset scripts/make_pool_meta.py reads, so a dot on the map and
    "Nearest subway stations" on a pool page name a station the same way.

    python3 scripts/make_map.py                # download everything, generate
    python3 scripts/make_map.py --cache DIR    # keep/reuse the downloads in DIR

The public Overpass servers are often at capacity. The script retries across
mirrors; if it still gives up, rerun with --cache and it resumes with whatever
already downloaded. Nothing in the build depends on Overpass — only this
script does, and its output is committed.

Standard library only (like make_icons.py, it is not part of the scraper's
requirements). Rerun it when the view box, a tolerance or a threshold changes,
or to pick up a new park or subway station.
"""

import colorsys
import json
import math
import sys
import tempfile
import time
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

BOROUGHS_URL = "https://data.cityofnewyork.us/resource/gthc-hcne.geojson"
STATIONS_URL = "https://data.ny.gov/resource/39hk-dx4f.json?$limit=1000"
OVERPASS = [
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]
USER_AGENT = "map-build-script/1.0"  # Overpass answers 406 without one
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "src" / "nycMap.js"
# The same map as a standalone file for the static pool pages, which frame it
# with an <svg viewBox> around each pool. One cached file instead of the
# outlines inlined into every page.
SVG_OUT = ROOT / "public" / "nyc-map.svg"

# The view: every pool with room to spare. Staten Island has no indoor pool,
# so it is only the corner of the frame.
WEST, EAST = -74.04, -73.73
SOUTH, NORTH = 40.615, 40.885
WIDTH = 1000  # view box units; height follows from the projection

# Equirectangular, corrected for latitude — at city scale this is
# indistinguishable from Web Mercator and keeps the maths in one line.
LAT0 = (SOUTH + NORTH) / 2
KX = math.cos(math.radians(LAT0))
SCALE = WIDTH / ((EAST - WEST) * KX)
HEIGHT = round((NORTH - SOUTH) * SCALE)

# How far past the frame the reader can pan (SLACK in PoolMap.jsx reads this
# as NYC_MAP.pan). The OSM layers are fetched and clipped that far out, so a
# pan never runs off the edge of the land.
PAN = 250
BOX = (  # west, south, east, north — in degrees
    WEST - PAN / (KX * SCALE),
    SOUTH - PAN / SCALE,
    EAST + PAN / (KX * SCALE),
    NORTH + PAN / SCALE,
)

# One view box unit is about 26 m; a square unit about 0.07 ha.
TOLERANCE = 0.9  # Douglas–Peucker for the boroughs' shorelines (~25 m)
CONTEXT_TOLERANCE = 0.9  # the land around the city
MIN_AREA = 12.0  # drop islets smaller than this many square units
PARK_MIN_AREA = 60.0  # ~4 ha: Tompkins Square is in, a playground is not
PARK_LABEL_AREA = 450.0  # ~30 ha: only parks big enough to hold their name
WATER_MIN_AREA = 12.0  # lakes and ponds inside the city
OUTSIDE_WATER_MIN_AREA = 200.0  # everything else: only the rivers that shape the land
SHAPE_TOLERANCE = 0.7  # parks and lakes
TRACK_TOLERANCE = 0.25  # subway lines — finer, so curves stay curves when zoomed in
# Parallel tracks (local and express, the two directions) are a few metres
# apart and would draw as one stroke anyway; anything already drawn within
# about this many units is skipped. Lines a block apart (~3 units) survive.
TRACK_MERGE = 0.6
TRACK_MIN_RUN = 3.0  # drop leftover stubs (crossovers, sidings) shorter than this
# Where trunk lines of different colours share a street (Central Park West,
# Queens Boulevard, Fourth Avenue) each colour gets its own strand, this many
# units apart. PoolMap.jsx sizes its strokes against it (NYC_MAP.subway.gap).
STRAND_GAP = 1.5
STRAND_NEAR = 1.3  # another colour's track this close and parallel shares the street
STRAND_MIN_SHARE = 12.0  # ...for at least this far: Broadway crossing Seventh Avenue at
# Times Square is within reach for ten units and is not sharing anything
STRAND_EASE = 3.0  # strands part and rejoin over about this distance

# --- colour ------------------------------------------------------------------
#
# The whole map has to meet WCAG 2 AA, and this file is where that is enforced:
# every colour below is checked against every surface it can sit on, and the
# script refuses to write a map that fails. Lines are "graphical objects"
# (1.4.11, 3:1); names are text (1.4.3, 4.5:1). Both are measured against the
# land, the parks AND the water, since a line or a label crosses all three.
#
# So "subtle" can never mean "pale" here. Subway lines keep the MTA's hue
# families but each is brought to the same modest contrast — the yellow lines
# come out a dark gold, the G an olive — and labels are quiet through size and
# weight, not through a light grey.
SURFACES = {"land": "#f4f7fa", "park": "#e0efdb", "water": "#d6f1fa"}
CONTEXT_LAND = "#eef2f5"  # New Jersey, Westchester, Nassau: fainter than the city
SHORELINE = "#dce4ec"
LINE_CONTRAST = 3.2  # AA asks for 3; the margin covers anti-aliasing on thin strokes
TEXT_CONTRAST = 4.6  # AA asks for 4.5

# Trunk colours in the order strands are laid out across a shared street,
# with the MTA's own hex, the services that wear it, and how much of its
# saturation survives (brown is pulled back so it doesn't read as the gold).
TRUNKS = [
    # The A/C/E is pulled well back towards steel: at full strength it is the
    # same blue as the map's "starts soon" pins.
    ("blue", "#0039A6", ["A", "C", "E"], 0.42),
    ("orange", "#FF6319", ["B", "D", "F", "<F>", "M"], 0.9),
    ("yellow", "#FCCC0A", ["N", "Q", "R", "W"], 1.0),
    ("red", "#EE352E", ["1", "2", "3"], 0.8),
    ("green", "#00933C", ["4", "5", "6", "<6>"], 0.85),
    ("purple", "#B933AD", ["7", "<7>"], 0.75),
    ("lime", "#6CBE45", ["G"], 0.85),
    ("brown", "#996633", ["J", "Z"], 0.55),
    ("grey", "#808183", ["L", "S"], 1.0),
    ("sir", "#0078C6", ["SIR"], 0.7),
]

# Where each borough's name sits, in lat/lng.
LABELS = {
    "Manhattan": (40.7835, -73.9665),
    "Brooklyn": (40.6505, -73.9480),
    "Queens": (40.7280, -73.8130),
    "Bronx": (40.8550, -73.8750),
    "Staten Island": (40.6230, -74.0300),
}
# Names for the land around the city: (lat, lng, text-anchor). New Jersey is
# right-aligned against the Hudson so it stays readable however tightly the
# view frames Manhattan.
CONTEXT_LABELS = {
    "New Jersey": (40.805, -73.992, "end"),
}


def project(lat, lng):
    return ((lng - WEST) * KX * SCALE, (NORTH - lat) * SCALE)


def perp(p, a, b):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    dx, dy = x2 - x1, y2 - y1
    if dx == dy == 0:
        return math.hypot(x - x1, y - y1)
    return abs(dy * x - dx * y + x2 * y1 - y2 * x1) / math.hypot(dx, dy)


def simplify(pts, tol):
    """Douglas–Peucker, iterative so long shorelines don't hit the recursion limit."""
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        i, j = stack.pop()
        best, idx = 0.0, None
        for k in range(i + 1, j):
            d = perp(pts[k], pts[i], pts[j])
            if d > best:
                best, idx = d, k
        if idx is not None and best > tol:
            keep[idx] = True
            stack += [(i, idx), (idx, j)]
    return [p for p, k in zip(pts, keep) if k]


def area(pts):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]))) / 2


def num(v):
    """A coordinate to one decimal, as short as SVG allows: "-.5", "12", "3.4"."""
    text = f"{v:.1f}"
    if text.endswith(".0"):
        text = text[:-2]
    if text in ("-0", "0"):
        return "0"
    return text.replace("0.", ".", 1) if text.startswith(("0.", "-0.")) else text


def line_path(pts):
    """An open path. After the first point everything is a relative `l`, which
    is about a third smaller than absolute coordinates — each delta is taken
    from the rounded position so far, so rounding never accumulates."""
    x, y = round(pts[0][0], 1), round(pts[0][1], 1)
    out = [f"M{num(x)} {num(y)}"]
    deltas = []
    for px, py in pts[1:]:
        nx, ny = round(px, 1), round(py, 1)
        if (nx, ny) != (x, y):
            deltas += [num(nx - x), num(ny - y)]
            x, y = nx, ny
    if deltas:
        body = deltas[0]
        for d in deltas[1:]:
            body += d if d.startswith("-") else " " + d
        out.append("l" + body)
    return "".join(out)


def ring_path(pts):
    return line_path(pts) + "z"


def luminance(hex_colour):
    r, g, b = (int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5))

    def lin(c):
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a, b):
    """WCAG 2 contrast ratio between two colours."""
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def worst_contrast(colour, surfaces=None):
    return min(contrast(colour, s) for s in (surfaces or SURFACES.values()))


def tuned(hex_colour, target, saturation=1.0, surfaces=None):
    """The lightest shade of this hue that reaches `target` on every surface.
    Dark colours come up to it as well as light ones coming down, so every
    line carries the same visual weight."""
    r, g, b = (int(hex_colour[i : i + 2], 16) / 255 for i in (1, 3, 5))
    hue, _, sat = colorsys.rgb_to_hls(r, g, b)

    def shade(lightness):
        rgb = colorsys.hls_to_rgb(hue, lightness, sat * saturation)
        return "#" + "".join(f"{round(c * 255):02x}" for c in rgb)

    lo, hi = 0.0, 1.0
    for _ in range(24):
        mid = (lo + hi) / 2
        if worst_contrast(shade(mid), surfaces) >= target:
            lo = mid
        else:
            hi = mid
    return shade(lo)


# --- downloads ---------------------------------------------------------------


def download(cache, name, url):
    path = cache / name
    if not path.exists():
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        path.write_bytes(urllib.request.urlopen(req, timeout=120).read())
    return json.loads(path.read_text())


def overpass(cache, name, query):
    """One Overpass query, cached. Retries across mirrors: the public servers
    answer 502/504 whenever they are busy, which is often."""
    path = cache / name
    if path.exists():
        return json.loads(path.read_text())["elements"]
    west, south, east, north = BOX
    bbox = f"{south:.4f},{west:.4f},{north:.4f},{east:.4f}"
    body = urllib.parse.urlencode(
        {"data": "[out:json][timeout:180];" + query.replace("BBOX", bbox)}
    ).encode()
    for attempt in range(9):
        endpoint = OVERPASS[attempt % len(OVERPASS)]
        try:
            req = urllib.request.Request(endpoint, body, {"User-Agent": USER_AGENT})
            raw = urllib.request.urlopen(req, timeout=240).read()
            elements = json.loads(raw)["elements"]
        except Exception as e:  # noqa: BLE001 — any failure means try the next mirror
            print(f"  {name}: {endpoint.split('/')[2]} — {str(e)[:60]}; retrying")
            time.sleep(5 * (attempt + 1))
            continue
        path.write_bytes(raw)
        return elements
    sys.exit(
        f"Overpass would not answer for {name}. It is often at capacity — rerun "
        "later with --cache DIR to keep what has already downloaded."
    )


# --- geometry ----------------------------------------------------------------


def signed_area(pts):
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1])) / 2


def centroid(pts):
    a = signed_area(pts)
    if a == 0:
        return pts[0]
    cx = cy = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        f = x1 * y2 - x2 * y1
        cx += (x1 + x2) * f
        cy += (y1 + y2) * f
    return (cx / (6 * a), cy / (6 * a))


def inside(pt, rings):
    """Even-odd point-in-polygon over a set of rings."""
    x, y = pt
    hit = False
    for ring in rings:
        for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1]):
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                hit = not hit
    return hit


def stitch(lines):
    """Join polylines that share an endpoint into longer chains (OSM splits a
    shoreline, a track or a park boundary into many ways). A chain keeps the
    direction of its first line, which matters for coastlines."""
    lines = [list(line) for line in lines if len(line) >= 2]
    ends = defaultdict(list)
    for i, line in enumerate(lines):
        ends[line[0]].append(i)
        ends[line[-1]].append(i)
    used = [False] * len(lines)
    chains = []
    for i, line in enumerate(lines):
        if used[i]:
            continue
        used[i] = True
        chain = list(line)
        for _ in (0, 1):  # grow the tail, then flip and grow the other end
            while chain[0] != chain[-1]:
                j = next((j for j in ends[chain[-1]] if not used[j]), None)
                if j is None:
                    break
                used[j] = True
                seg = lines[j] if lines[j][0] == chain[-1] else lines[j][::-1]
                chain += seg[1:]
            chain.reverse()
        chains.append(chain)
    return chains


def simplify_ring(pts, tol):
    """A closed ring, simplified, without the repeated closing point."""
    if pts[0] != pts[-1]:
        pts = pts + [pts[0]]
    return simplify(pts, tol)[:-1]


def clip_line(pts, box):
    """The parts of a polyline inside the box, cut exactly at its edge
    (Liang–Barsky per segment)."""
    w, s, e, n = box
    pieces, cur = [], None
    for a, b in zip(pts, pts[1:]):
        dx, dy = b[0] - a[0], b[1] - a[1]
        t0, t1 = 0.0, 1.0
        for p, q in ((-dx, a[0] - w), (dx, e - a[0]), (-dy, a[1] - s), (dy, n - a[1])):
            if p == 0:
                if q < 0:
                    t0, t1 = 1.0, 0.0
            elif p < 0:
                t0 = max(t0, q / p)
            else:
                t1 = min(t1, q / p)
        if t0 > t1:
            cur = None
            continue
        if cur is None or t0 > 0:
            cur = [(a[0] + t0 * dx, a[1] + t0 * dy)]
            pieces.append(cur)
        cur.append((a[0] + t1 * dx, a[1] + t1 * dy))
        if t1 < 1:
            cur = None
    return pieces


def clip_ring(pts, box):
    """A closed ring cut to the box (Sutherland–Hodgman). Rivers arrive from
    OSM whole, running for miles past anything the reader can pan to."""
    w, s, e, n = box
    for axis, limit, keep_below in ((0, w, False), (0, e, True), (1, s, False), (1, n, True)):
        out = []
        for a, b in zip(pts, pts[1:] + pts[:1]):
            a_in = (a[axis] <= limit) == keep_below or a[axis] == limit
            b_in = (b[axis] <= limit) == keep_below or b[axis] == limit
            if a_in != b_in:
                t = (limit - a[axis]) / (b[axis] - a[axis])
                out.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            if b_in:
                out.append(b)
        pts = out
        if len(pts) < 3:
            return []
    return pts


def land_from_coastline(ways, box):
    """Land polygons, in (lng, lat), from OSM coastline ways clipped to the box.

    OSM draws coastlines with land on the left. Each stretch of shore that
    crosses the box is closed off by walking the box's edge anticlockwise —
    which also keeps the inside on the left — to wherever the next stretch
    comes in. Islands wholly inside the box are returned separately; most are
    New York City, which the borough outlines already draw.
    """
    w, s, e, n = box
    eps = 1e-9
    perimeter = 2 * (e - w) + 2 * (n - s)
    corners = [
        (e - w, (e, s)),
        (e - w + n - s, (e, n)),
        (2 * (e - w) + n - s, (w, n)),
        (perimeter, (w, s)),
    ]

    def along(p):  # distance round the box's edge, anticlockwise from (w, s)
        x, y = p
        if abs(y - s) < eps:
            return x - w
        if abs(x - e) < eps:
            return e - w + y - s
        if abs(y - n) < eps:
            return e - w + n - s + e - x
        if abs(x - w) < eps:
            return 2 * (e - w) + n - s + n - y
        return None

    chains = stitch([[(p["lon"], p["lat"]) for p in way["geometry"]] for way in ways])
    pieces, islands = [], []
    for chain in chains:
        for piece in clip_line(chain, box):
            if along(piece[0]) is not None and along(piece[-1]) is not None:
                pieces.append(piece)
            elif piece[0] == piece[-1]:
                islands.append(piece[:-1])
            else:
                print(f"  coastline: dropped a loose end of {len(piece)} points")
    entries = sorted((along(piece[0]), i) for i, piece in enumerate(pieces))
    used, polygons = set(), []
    for start in range(len(pieces)):
        if start in used:
            continue
        ring, i = [], start
        while True:
            used.add(i)
            ring += pieces[i]
            t = along(pieces[i][-1])
            ahead = next(((te, j) for te, j in entries if te >= t), None)
            if ahead:
                ring += [c for d, c in corners if t < d < ahead[0]]
            else:  # round the (w, s) corner
                ahead = entries[0]
                ring += [c for d, c in corners if t < d]
                ring += [c for d, c in corners if d < ahead[0]]
            i = ahead[1]
            if i == start or i in used:
                break
        polygons.append(ring)
    return polygons, islands


def osm_shapes(elements):
    """(tags, outer rings, inner rings), projected, for each closed way or
    multipolygon relation."""
    def ring_of(geometry):
        return [project(p["lat"], p["lon"]) for p in geometry]

    for el in elements:
        if el["type"] == "way":
            pts = ring_of(el.get("geometry") or [])
            if len(pts) >= 4 and pts[0] == pts[-1]:
                yield el.get("tags", {}), [pts[:-1]], []
        elif el["type"] == "relation":
            parts = {"outer": [], "inner": []}
            for m in el["members"]:
                if m["type"] == "way" and m.get("geometry"):
                    role = "inner" if m["role"] == "inner" else "outer"
                    parts[role].append(ring_of(m["geometry"]))
            closed = {
                role: [c[:-1] for c in stitch(lines) if len(c) >= 4 and c[0] == c[-1]]
                for role, lines in parts.items()
            }
            if closed["outer"]:
                yield el.get("tags", {}), closed["outer"], closed["inner"]


def shape_layer(elements, min_area, keep=lambda tags, outers: True):
    """Filter OSM areas by size and reduce them to one path.

    Outer rings are all wound one way and holes the other, so under the
    default nonzero fill overlapping parks merge and a lake's island still
    shows through. Returns the path and [(name, area, centroid)] for labels.
    """
    seen, parts, named = set(), [], []
    for tags, outers, inners in osm_shapes(elements):
        area = sum(abs(signed_area(r)) for r in outers) - sum(abs(signed_area(r)) for r in inners)
        if area < min_area or not keep(tags, outers):
            continue
        biggest = max(outers, key=lambda r: abs(signed_area(r)))
        cx, cy = centroid(biggest)
        key = (round(cx), round(cy), round(area))
        if key in seen:  # the same area mapped as both a way and a relation
            continue
        seen.add(key)
        for rings, sign in ((outers, 1), (inners, -1)):
            for ring in rings:
                ring = clip_ring(ring, (-PAN, -PAN, WIDTH + PAN, HEIGHT + PAN))
                if len(ring) < 3 or abs(signed_area(ring)) < MIN_AREA / 2:
                    continue
                pts = simplify_ring(ring, SHAPE_TOLERANCE)
                if len(pts) < 3:
                    continue
                if (signed_area(pts) > 0) != (sign > 0):
                    pts.reverse()
                parts.append(ring_path(pts))
        if tags.get("name"):
            named.append((tags["name"], area, (cx, cy)))
    return "".join(parts), named


def length(pts):
    return sum(math.hypot(x2 - x1, y2 - y1) for (x1, y1), (x2, y2) in zip(pts, pts[1:]))


def merge_tracks(chains):
    """Drop track that runs alongside track already kept.

    OSM maps every track: four parallel ways down a trunk line, two each way.
    Longest chains first; each is resampled and only the stretches not within
    TRACK_MERGE of earlier chains survive, with a little overlap so a branch
    visibly joins the line it leaves.
    """
    cell, step = TRACK_MERGE, TRACK_MERGE / 2
    overlap = round(3.6 / step)
    covered, kept = set(), []

    def key(p):
        return (round(p[0] / cell), round(p[1] / cell))

    def near(p):
        kx, ky = key(p)
        return any((kx + i, ky + j) in covered for i in (-1, 0, 1) for j in (-1, 0, 1))

    for chain in sorted(chains, key=length, reverse=True):
        samples = [chain[0]]
        for (x1, y1), (x2, y2) in zip(chain, chain[1:]):
            n = max(1, math.ceil(math.hypot(x2 - x1, y2 - y1) / step))
            samples += [(x1 + (x2 - x1) * i / n, y1 + (y2 - y1) * i / n) for i in range(1, n + 1)]
        taken = [near(p) for p in samples]
        i = 0
        while i < len(samples):
            if taken[i]:
                i += 1
                continue
            j = i
            while j < len(samples) and not taken[j]:
                j += 1
            if (j - i) * step >= TRACK_MIN_RUN:
                kept.append(samples[max(i - overlap, 0) : j + overlap])
            i = j
        covered.update(key(p) for p in samples)
    return kept


def in_view(pt):
    return -PAN <= pt[0] <= WIDTH + PAN and -PAN <= pt[1] <= HEIGHT + PAN


def tangents(pts):
    out = []
    for i in range(len(pts)):
        (x1, y1), (x2, y2) = pts[max(i - 4, 0)], pts[min(i + 4, len(pts) - 1)]
        d = math.hypot(x2 - x1, y2 - y1) or 1.0
        out.append(((x2 - x1) / d, (y2 - y1) / d))
    return out


def point_grid(points, cell):
    """points: iterable of (x, y, payload). A dict of cell -> entries."""
    grid = defaultdict(list)
    for x, y, payload in points:
        grid[(int(x // cell), int(y // cell))].append((x, y, payload))
    return grid


def around(grid, cell, x, y):
    cx, cy = int(x // cell), int(y // cell)
    for i in (-1, 0, 1):
        for j in (-1, 0, 1):
            yield from grid.get((cx + i, cy + j), ())


def smooth(values, half):
    """Moving average, twice — a step becomes a gentle S."""
    for _ in range(2):
        total, out = 0.0, []
        prefix = [0.0]
        for v in values:
            total += v
            prefix.append(total)
        n = len(values)
        for i in range(n):
            a, b = max(i - half, 0), min(i + half + 1, n)
            out.append((prefix[b] - prefix[a]) / (b - a))
        values = out
    return values


def strands(by_colour):
    """One line per trunk colour, laid side by side where colours share a street.

    by_colour: {key: [dense polylines]} in strand order, already thinned to one
    centreline per colour. Each sample finds which other colours run alongside
    it, takes its place among them (always in the same order, so blue is
    always the same side of orange), and is pushed sideways by whole strand
    widths. Returns {key: [offset polylines]}.
    """
    order = list(by_colour)
    cell = STRAND_NEAR * 1.2
    step = TRACK_MERGE / 2  # merge_tracks' sample spacing

    def northward(pts):
        # Every run points north (or east, if it mostly runs east-west), so
        # two pieces of the same line agree about which side is "left".
        dx, dy = pts[-1][0] - pts[0][0], pts[-1][1] - pts[0][1]
        return pts if (dy < 0 if abs(dy) >= abs(dx) else dx > 0) else pts[::-1]

    runs = [(key, northward(pts)) for key in order for pts in by_colour[key]]
    tans = [tangents(pts) for _, pts in runs]
    grid = point_grid(
        ((x, y, (r, i)) for r, (_, pts) in enumerate(runs) for i, (x, y) in enumerate(pts)), cell
    )
    need = round(STRAND_MIN_SHARE / step)
    moved = []  # per run, its samples after the sideways shift
    for r, (key, pts) in enumerate(runs):
        n = len(pts)
        # Which other colours run alongside each sample, and whether they run
        # the same way (True) or head-on (False).
        beside = []
        for i, (x, y) in enumerate(pts):
            tx, ty = tans[r][i]
            best = {}
            for ox, oy, (o, j) in around(grid, cell, x, y):
                other = runs[o][0]
                if other == key:
                    continue
                d = math.hypot(ox - x, oy - y)
                dot = tx * tans[o][j][0] + ty * tans[o][j][1]
                if d <= STRAND_NEAR and abs(dot) > 0.94 and d < best.get(other, (9, 0))[0]:
                    best[other] = (d, dot > 0)
            beside.append({c: same for c, (_, same) in best.items()})

        # Sharing, per colour: bridge short gaps, then drop anything too brief
        # to be more than a crossing. `same` is carried across the bridges.
        sharing = [{} for _ in range(n)]
        for other in {c for row in beside for c in row}:
            flags = [row.get(other) for row in beside]  # True / False / None
            last = None
            for i, f in enumerate(flags):
                if f is not None:
                    if last is not None and i - last <= need // 2:
                        for g in range(last + 1, i):
                            flags[g] = flags[last]
                    last = i
            i = 0
            while i < n:
                if flags[i] is None:
                    i += 1
                    continue
                j = i
                while j < n and flags[j] is not None:
                    j += 1
                if j - i >= need:
                    for g in range(i, j):
                        sharing[g][other] = flags[g]
                i = j

        # Each sample's place across the street. The first colour in the
        # group (in TRUNKS order) sets which way is "left" for all of them;
        # a strand running head-on to it counts the other way.
        shifts = []
        for group in sharing:
            ranked = [c for c in order if c == key or c in group]
            slot = (ranked.index(key) - (len(ranked) - 1) / 2) * STRAND_GAP
            anchor = ranked[0]
            shifts.append(slot if anchor == key or group[anchor] else -slot)
        shifts = smooth(shifts, round(STRAND_EASE / step / 2))
        moved.append(
            [(x + ty * off, y - tx * off) for (x, y), (tx, ty), off in zip(pts, tans[r], shifts)]
        )

    # Weld branch ends onto the line they leave. merge_tracks cuts a branch
    # where it meets track already drawn in its colour, leaving its last few
    # samples running alongside that trunk — but the trunk may have been
    # shifted to make room for another colour while the stub was too short to
    # be. So each loose end is pulled, tapering over the stub, onto wherever
    # the trunk was actually drawn. A true terminus has no trunk and stays put.
    weld = round(3.6 / step)
    where = point_grid(
        (
            (x, y, (r, moved[r][i]))
            for r, (_, pts) in enumerate(runs)
            for i, (x, y) in enumerate(pts)
        ),
        cell,
    )
    for r, (key, pts) in enumerate(runs):
        line = moved[r]
        for end in (0, -1):
            x, y = pts[end]
            near = [
                (math.hypot(ox - x, oy - y), target)
                for ox, oy, (o, target) in around(where, cell, x, y)
                if o != r and runs[o][0] == key
            ]
            near = [n for n in near if n[0] <= STRAND_NEAR]
            if not near:
                continue
            tx, ty = min(near)[1]
            dx, dy = tx - line[end][0], ty - line[end][1]
            span = min(weld, len(line) // 2)
            for i in range(span):
                w = 1 - i / span
                j = i if end == 0 else len(line) - 1 - i
                line[j] = (line[j][0] + dx * w, line[j][1] + dy * w)

    out = defaultdict(list)
    for r, (key, pts) in enumerate(runs):
        # A strand shifted to the inside of a tight bend can double back on
        # itself (the offset is wider than the curve). Keep only the points
        # that still make headway along the track.
        kept = [moved[r][0]]
        for p, (tx, ty) in zip(moved[r][1:], tans[r][1:]):
            if (p[0] - kept[-1][0]) * tx + (p[1] - kept[-1][1]) * ty > 0:
                kept.append(p)
        if len(kept) >= 2:
            out[key].append(kept)
    return out


def station_marks(rows, lines):
    """Station markers and labels from the MTA's station list.

    A marker is a short bar across every strand that stops there — a dot when
    there is only one — so a transfer between colours reads as one station.
    Returns (path, stations): the markers as one path of zero-or-short
    segments, and [x, y, name, "A C E", half-width] per station complex,
    busiest first (the map labels them in this order, so a hub wins a crowded
    spot). half-width is how far the marker reaches sideways, so a label can
    start clear of it.
    """
    cell = 3.0
    grid = point_grid(
        ((x, y, key) for key, runs in lines.items() for pts in runs for x, y in pts), cell
    )
    complexes = defaultdict(list)
    for row in rows:
        at = project(float(row["gtfs_latitude"]), float(row["gtfs_longitude"]))
        complexes[row["complex_id"]].append((at, row["stop_name"], row["daytime_routes"].split()))

    marks, stations = [], []
    for stops in complexes.values():
        # Platforms a block apart (Times Sq's Seventh and Eighth Avenue lines)
        # are separate markers; ones that share a street are one.
        clusters = []
        for stop in stops:
            home = next(
                (c for c in clusters if any(math.dist(stop[0], o[0]) <= 3.0 for o in c)), None
            )
            if home is None:
                clusters.append([stop])
            else:
                home.append(stop)
        placed = []
        for cluster in clusters:
            cx = sum(s[0][0] for s in cluster) / len(cluster)
            cy = sum(s[0][1] for s in cluster) / len(cluster)
            nearest = {}
            for x, y, key in around(grid, cell, cx, cy):
                d = math.hypot(x - cx, y - cy)
                if d <= 2.6 and d < nearest.get(key, (9,))[0]:
                    nearest[key] = (d, x, y)
            hits = [(x, y) for _, x, y in nearest.values()]
            if not hits:
                a = b = (cx, cy)
            else:
                a, b = max(
                    ((p, q) for p in hits for q in hits), key=lambda pair: math.dist(*pair)
                )
                if math.dist(a, b) > 3 * STRAND_GAP + 1:  # not one street after all
                    a = b = min(hits, key=lambda p: math.hypot(p[0] - cx, p[1] - cy))
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if in_view(mid):
                marks.append(line_path([a, b]) if a != b else f"M{num(a[0])} {num(a[1])}h0")
            routes = [r for s in cluster for r in s[2]]
            placed.append((len(routes), mid, abs(a[0] - b[0]) / 2))
        _, (x, y), half = max(placed, key=lambda p: p[0])
        if not in_view((x, y)):
            continue
        routes = []
        for stop in stops:
            routes += [r for r in stop[2] if r not in routes]
        name = Counter(s[1] for s in stops).most_common(1)[0][0]
        stations.append([round(x, 1), round(y, 1), name, " ".join(routes), round(half, 1)])
    stations.sort(key=lambda s: (-len(s[3].split()), s[2], s[0]))
    return "".join(marks), stations


def main():
    args = sys.argv[1:]
    if args[:1] == ["--cache"] and len(args) == 2:
        cache = Path(args[1])
        cache.mkdir(parents=True, exist_ok=True)
    elif not args:
        cache = Path(tempfile.mkdtemp())
    else:
        sys.exit(__doc__)

    data = download(cache, "boroughs.geojson", BOROUGHS_URL)
    boroughs, nyc_rings = [], []
    for f in sorted(data["features"], key=lambda f: f["properties"]["boroname"]):
        name = f["properties"]["boroname"]
        parts = []
        for polygon in f["geometry"]["coordinates"]:
            for ring in polygon:
                pts = simplify([project(lat, lng) for lng, lat in ring], TOLERANCE)
                if len(pts) >= 4 and area(pts) >= MIN_AREA:
                    parts.append(ring_path(pts[:-1]))
                    nyc_rings.append(pts[:-1])
        lx, ly = project(*LABELS[name])
        boroughs.append({"name": name, "d": "".join(parts), "label": [round(lx), round(ly)]})

    # Land around the city, from the OSM coastline. Drawn under the boroughs
    # and fainter — context only, never used to place anything.
    coast = overpass(cache, "osm-coastline.json", 'way["natural"="coastline"](BBOX);out geom;')
    mainland, islands = land_from_coastline(coast, BOX)
    context_parts = []
    for polygon in mainland + islands:
        pts = simplify_ring([project(lat, lng) for lng, lat in polygon], CONTEXT_TOLERANCE)
        if len(pts) < 3 or area(pts) < MIN_AREA:
            continue
        if polygon in islands and inside(centroid(pts), nyc_rings):
            continue  # a New York City island: the borough outlines draw it
        context_parts.append(ring_path(pts))
    context = {
        "d": "".join(context_parts),
        "labels": [
            {"name": name, "at": [round(v) for v in project(lat, lng)], "anchor": anchor}
            for name, (lat, lng, anchor) in CONTEXT_LABELS.items()
        ],
    }

    # Parks, inside the five boroughs only — New Jersey's would be clutter.
    def in_nyc(tags, outers):
        biggest = max(outers, key=lambda r: abs(signed_area(r)))
        return inside(centroid(biggest), nyc_rings) or inside(biggest[0], nyc_rings)

    park_d, park_names = shape_layer(
        overpass(
            cache,
            "osm-parks.json",
            '(way["leisure"="park"](BBOX);relation["leisure"="park"](BBOX););out geom;',
        ),
        PARK_MIN_AREA,
        in_nyc,
    )
    park_labels = [
        {"name": name, "at": [round(x), round(y)]}
        for name, size, (x, y) in sorted(park_names, key=lambda p: -p[1])
        if size >= PARK_LABEL_AREA and in_view((x, y))
    ]

    # Water comes in two kinds. Lakes and ponds inside the city go over the
    # parks (most are in one). Everything else big enough to shape the land —
    # the Hudson above the Bronx, the Hackensack, the Passaic — is cut out of
    # the context land, *under* the boroughs: OSM maps the tidal rivers as
    # areas as well as coastline, and those must never paint over a borough
    # shoreline the city's own outlines got right.
    water = overpass(
        cache,
        "osm-water.json",
        '(way["natural"="water"](BBOX);relation["natural"="water"](BBOX););out geom;',
    )

    def is_lake(tags, outers):
        biggest = max(outers, key=lambda r: abs(signed_area(r)))
        return tags.get("tidal") != "yes" and inside(centroid(biggest), nyc_rings)

    water_d, _ = shape_layer(water, WATER_MIN_AREA, is_lake)
    context["water"], _ = shape_layer(
        water,
        OUTSIDE_WATER_MIN_AREA,
        lambda tags, outers: not is_lake(tags, outers)
        and any(in_view(p) for ring in outers for p in ring),
    )

    # Subway track: every way of every NYC Subway and Staten Island Railway
    # service, grouped by trunk colour, thinned to one centreline per colour,
    # then laid out as side-by-side strands where colours share a street.
    routes = overpass(cache, "osm-subway.json", 'relation["route"="subway"](BBOX);out geom;')
    trunk_of = {ref: key for key, _, refs, _ in TRUNKS for ref in refs}
    chains = {key: [] for key, _, _, _ in TRUNKS}
    for rel in routes:
        tags = rel.get("tags", {})
        if tags.get("network") not in ("NYC Subway", "Staten Island Railway"):
            continue  # PATH has no stations in the MTA dataset
        key = "sir" if tags["network"] == "Staten Island Railway" else trunk_of.get(tags.get("ref"))
        if key is None:
            print(f"  subway: no trunk colour for service {tags.get('ref')!r} — skipped")
            continue
        ways = [
            [project(p["lat"], p["lon"]) for p in m["geometry"]]
            for m in rel["members"]
            if m["type"] == "way" and m["role"] == "" and m.get("geometry")
        ]
        chains[key] += stitch(ways)
    laid = strands({key: merge_tracks(lines) for key, lines in chains.items()})
    subway_lines = []
    for key, mta, _, saturation in TRUNKS:
        parts = []
        for run in laid.get(key, []):
            # Keep only what the reader can pan to.
            for piece in clip_line(
                simplify(run, TRACK_TOLERANCE), (-PAN, -PAN, WIDTH + PAN, HEIGHT + PAN)
            ):
                parts.append(line_path(piece))
        if parts:
            subway_lines.append(
                {"key": key, "color": tuned(mta, LINE_CONTRAST, saturation), "d": "".join(parts)}
            )
    marks_d, stations = station_marks(download(cache, "mta-stations.json", STATIONS_URL), laid)

    # The colours every consumer draws with, and the AA check on all of them.
    colors = {
        **SURFACES,
        "context": CONTEXT_LAND,
        "shore": SHORELINE,
        # Names: station and borough names, and park names in a green that
        # still passes on the park itself.
        "label": tuned("#5a6e85", TEXT_CONTRAST),
        "parkLabel": tuned("#3f7a48", TEXT_CONTRAST, surfaces=[SURFACES["land"], SURFACES["park"]]),
        # Station markers: a white bar with this outline, on any line colour.
        "mark": tuned("#475569", TEXT_CONTRAST),
    }
    failures = [
        f"{line['key']} line {line['color']} is {worst_contrast(line['color']):.2f}:1"
        for line in subway_lines
        if worst_contrast(line["color"]) < 3
    ] + [
        f"{name} text {colors[name]} is {worst_contrast(colors[name], surfaces):.2f}:1"
        for name, surfaces in (
            ("label", None),
            ("mark", None),
            ("parkLabel", [SURFACES["land"], SURFACES["park"]]),
        )
        if worst_contrast(colors[name], surfaces) < 4.5
    ]
    if failures:
        sys.exit("WCAG AA contrast failures — nothing written:\n  " + "\n  ".join(failures))

    projection = {
        "west": WEST,
        "north": NORTH,
        "kx": round(KX, 6),
        "scale": round(SCALE, 3),
    }
    body = json.dumps(
        {
            "width": WIDTH,
            "height": HEIGHT,
            "pan": PAN,
            "projection": projection,
            "boroughs": boroughs,
            "context": context,
            "parks": {"d": park_d, "labels": park_labels},
            "water": water_d,
            "colors": colors,
            "subway": {
                "gap": STRAND_GAP,
                "lines": subway_lines,
                "marks": marks_d,
                "stations": stations,
            },
        },
        separators=(",", ":"),
        ensure_ascii=False,
    )
    OUT.write_text(
        "// Generated by scripts/make_map.py from NYC Open Data \"Borough Boundaries\"\n"
        "// (gthc-hcne), OpenStreetMap (© OpenStreetMap contributors, ODbL) and the\n"
        "// MTA's subway stations. Do not edit by hand — rerun the script.\n"
        f"export const NYC_MAP = {body}\n\n"
        "// lat/lng -> [x, y] in the map's view box (same projection the outlines used).\n"
        "export function projectToMap(lat, lng) {\n"
        "  const { west, north, kx, scale } = NYC_MAP.projection\n"
        "  return [(lng - west) * kx * scale, (north - lat) * scale]\n"
        "}\n"
    )
    labels = "".join(
        f'<text x="{b["label"][0]}" y="{b["label"][1]}" text-anchor="middle">{b["name"].upper()}</text>'
        for b in boroughs
    )
    # Colours and layer order match PoolMap.jsx. No station names here:
    # pool-page.js writes the few around each pool into the page, in the
    # page's own font.
    line_paths = "".join(
        f'<path d="{line["d"]}" stroke="{line["color"]}"/>' for line in subway_lines
    )
    SVG_OUT.write_text(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}">'
        f'<rect x="-2000" y="-2000" width="{WIDTH + 4000}" height="{HEIGHT + 4000}" fill="{colors["water"]}"/>'
        f'<path d="{context["d"]}" fill="{colors["context"]}"/>'
        f'<path d="{context["water"]}" fill="{colors["water"]}"/>'
        + "".join(
            f'<path d="{b["d"]}" fill="{colors["land"]}" stroke="{colors["shore"]}" stroke-width="1"/>'
            for b in boroughs
        )
        + f'<path d="{park_d}" fill="{colors["park"]}"/>'
        f'<path d="{water_d}" fill="{colors["water"]}"/>'
        f'<g fill="none" stroke-width="1.1" stroke-linejoin="round" stroke-linecap="round">{line_paths}</g>'
        f'<path d="{marks_d}" fill="none" stroke="{colors["mark"]}" stroke-width="2.4" stroke-linecap="round"/>'
        f'<path d="{marks_d}" fill="none" stroke="#fff" stroke-width="1.4" stroke-linecap="round"/>'
        f'<g font-family="sans-serif" font-size="11" font-weight="600" letter-spacing="1.5" fill="{colors["label"]}">{labels}</g>'
        "</svg>\n"
    )
    kb = lambda text: f"{len(text.encode()) / 1024:.0f} KB"  # noqa: E731
    print(
        f"layers: boroughs {kb(''.join(b['d'] for b in boroughs))}, "
        f"context {kb(context['d'])} + rivers {kb(context['water'])}, "
        f"parks {kb(park_d)} ({len(park_labels)} named), lakes {kb(water_d)}, "
        f"subway {kb(''.join(line['d'] for line in subway_lines))} in {len(subway_lines)} colours, "
        f"{len(stations)} stations {kb(json.dumps(stations) + marks_d)}"
    )
    print(f"wrote {OUT} ({OUT.stat().st_size // 1024} KB, {WIDTH}x{HEIGHT})")
    print(f"wrote {SVG_OUT} ({SVG_OUT.stat().st_size // 1024} KB)")


if __name__ == "__main__":
    main()
