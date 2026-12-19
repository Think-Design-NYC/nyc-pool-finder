import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Maximize2, Minus, Plus } from 'lucide-react'
import { NYC_MAP, projectToMap } from '../nycMap'
import { formatClock, poolAnchorId, shortPoolName } from '../utils'

// The mockup's map pane. A flat SVG drawn once by scripts/make_map.py — NYC
// Open Data borough outlines, plus parks, lakes, subway lines and the land
// around the city from OpenStreetMap, and the MTA's stations — so there are no
// tiles, no third-party requests and it works offline. No streets — directions
// are a link away on each pool page; parks and the subway are how people place
// a pool anyway ("by the 6 at 110th, top of the park").
//
// The OpenStreetMap credit in the legend is a licence condition (ODbL). It
// stays for as long as any OSM layer does.
//
// Every colour on the base map comes from NYC_MAP.colors and the subway lines'
// own `color`, which make_map.py checks against WCAG AA (3:1 for lines, 4.5:1
// for names, on land, park and water alike) before it will write the file.
// Don't hand-pick a map colour here: quiet comes from size and weight, never
// from a paler grey.
//
// It always covers the whole city: every pool is on it whatever borough the
// list is filtered to. The borough only decides where it starts (`focus`);
// drag to pan, wheel or pinch to zoom, or use the buttons, to reach St.
// John's or Flushing from a Manhattan view. Pins carry the card's lead time
// ("6:30", or "Now") in the card's colours. Hovering or focusing a card
// highlights its pin; clicking a pin selects the card (App scrolls to it and
// opens it).

const PIN = {
  // Darker than the brand green: white 12px text on #10976a is 3.7:1, this is 5.9:1.
  on: { fill: '#0b7350', text: '#fff' },
  soon: { fill: '#1668e3', text: '#fff' },
  later: { fill: '#0b2a4a', text: '#fff' },
  day: { fill: '#0b2a4a', text: '#fff' },
  done: { fill: '#fff', text: '#5a6e85', stroke: '#dce4ec' },
}

// A closed pool's marker says why at a glance: a cone for construction work
// (judged from NYC Parks' closure reason — "for reconstruction", "for
// construction"), a no-entry sign for any other closure. Not from the notice
// prose: Metropolitan's mentions repairs but it is shut for a mechanical fault.
const isWorks = (pool) => /construct|renovat/i.test(pool.closure_reason ?? '')

function ClosedIcon({ works, k }) {
  if (works) {
    return (
      <g>
        <path d={`M0 ${-6 * k}L${4.6 * k} ${5 * k}H${-4.6 * k}Z`} fill="#d97706" />
        <path d={`M${-2.5 * k} ${0}H${2.5 * k}`} stroke="#fff" strokeWidth={1.6 * k} />
        <rect x={-6 * k} y={4.6 * k} width={12 * k} height={1.8 * k} rx={0.6 * k} fill="#92400e" />
      </g>
    )
  }
  return (
    <g>
      <circle r={5.4 * k} fill="#b91c1c" />
      <rect x={-3.4 * k} y={-1 * k} width={6.8 * k} height={2 * k} rx={0.6 * k} fill="#fff" />
    </g>
  )
}

const PAD = 70 // view box units around the framed pins
const MIN_W = 320 // the starting frame never zooms in further than this
const ZOOM_MIN_W = 110 // how far the reader can zoom in
const ZOOM_MAX_W = 1300 // ...and out
const SLACK = NYC_MAP.pan // how far past the frame the view may pan (the land is drawn that far)

// What shows at which zoom, in view box units per screen pixel (`k`: smaller
// is closer). A Manhattan-wide view is about 0.7; the whole city about 2.
const DOTS_K = 1.3 // station dots
const PARK_NAMES_K = 1.3
const STATION_NAMES_K = 0.6
const BOROUGH_NAMES_K = 0.45 // borough names give way once you're inside one

const C = NYC_MAP.colors
// `half` is how far a station's marker reaches sideways (a bar across every
// strand that stops there), so its name starts clear of it.
const STATIONS = NYC_MAP.subway.stations.map(([x, y, name, routes, half]) => ({ x, y, name, routes, half }))

const hits = (a, b) => a[0] < b[2] && b[0] < a[2] && a[1] < b[3] && b[1] < a[3]

// Which park and station names fit at this zoom, and where. Greedy, in a fixed
// order (pools' own labels, then parks biggest first, then stations busiest
// first), over the whole map rather than the visible part — so panning never
// makes a name appear or vanish, only zooming does.
function placeLabels(k, taken) {
  const boxes = [...taken]
  const out = []
  const free = (box) => !boxes.some((b) => hits(box, b))
  if (k < PARK_NAMES_K) {
    for (const { name, at: [x, y] } of NYC_MAP.parks.labels) {
      const w = name.length * 5.6 * k
      const box = [x - w / 2, y - 7 * k, x + w / 2, y + 7 * k]
      if (!free(box)) continue
      boxes.push(box)
      out.push({ kind: 'park', key: `park-${name}`, x, y, name })
    }
  }
  if (k < STATION_NAMES_K) {
    for (const s of STATIONS) {
      const w = (s.name.length * 5.4 + 5 + s.routes.length * 5.2) * k
      const gap = s.half + 6 * k
      const right = [s.x + gap - k, s.y - 6.5 * k, s.x + gap + k + w, s.y + 6.5 * k]
      const left = [s.x - gap - k - w, s.y - 6.5 * k, s.x - gap + k, s.y + 6.5 * k]
      const side = free(right) ? 'right' : free(left) ? 'left' : null
      if (!side) continue
      boxes.push(side === 'right' ? right : left)
      out.push({ kind: 'station', key: `st-${s.x}-${s.y}`, side, ...s })
    }
  }
  return out
}

function pinLabel(pool) {
  if (pool.lead.group === 'on') return 'Now'
  return formatClock(pool.lead.lead.window.start).replace(/ (am|pm)$/, '')
}

// A view box around the pins, padded, at least MIN_W wide, at the pane's
// aspect (height / width, so nothing is letterboxed), and kept inside the
// drawn map.
function frame(points, ASPECT) {
  const { width, height } = NYC_MAP
  if (!points.length) points = [[0, 0], [width, height]]
  const xs = points.map((p) => p[0])
  const ys = points.map((p) => p[1])
  let x0 = Math.min(...xs) - PAD
  let x1 = Math.max(...xs) + PAD
  let y0 = Math.min(...ys) - PAD
  let y1 = Math.max(...ys) + PAD
  let w = Math.max(x1 - x0, MIN_W, (y1 - y0) / ASPECT)
  let h = w * ASPECT
  const cx = (x0 + x1) / 2
  const cy = (y0 + y1) / 2
  if (w > width) {
    w = width
    h = w * ASPECT
  }
  // Kept inside the drawn map where it fits; centred on the pins where it
  // doesn't (a tall phone showing the whole city is taller than the map).
  x0 = w >= width ? cx - w / 2 : Math.min(Math.max(cx - w / 2, 0), width - w)
  y0 = h >= height ? cy - h / 2 : Math.min(Math.max(cy - h / 2, 0), height - h)
  return [x0, y0, w, h]
}

// `caption` names what the pins' times are for ("Lap swim · Thursday, Oct 29"),
// since a bare "6:30" means nothing without the activity and day.
export default function PoolMap({
  pools,
  focus = null,
  closed = [],
  idle = [],
  idleLabel = 'none today',
  caption,
  highlightId,
  onSelectPool,
  you = null,
  youLabel = 'YOU',
  className = '',
}) {
  const placed = pools
    .filter((p) => p.place?.lat != null && p.place?.lng != null && p.lead)
    .map((p) => ({ pool: p, id: poolAnchorId(p), at: projectToMap(p.place.lat, p.place.lng) }))
  // Secondary markers: closed pools, and open pools with nothing matching the
  // filters ("Asser Levy · no lap swim"). Every pool is on the map, as every
  // pool is on the page — a missing pin reads as a missing pool.
  const shut = [
    ...closed.map((p) => ({ pool: p, kind: 'closed' })),
    ...idle.map((p) => ({ pool: p, kind: 'idle' })),
  ]
    .filter(({ pool: p }) => p.place?.lat != null && p.place?.lng != null)
    .map((m) => ({ ...m, id: poolAnchorId(m.pool), at: projectToMap(m.pool.place.lat, m.pool.place.lng) }))
  const youAt = you ? projectToMap(you.lat, you.lng) : null
  // Frame the reader and the closed pools too, so nothing listed is off the edge.
  // The pane's size, so the view matches its shape (a tall phone screen gets a
  // tall view, not a letterboxed square) and pins can be sized in pixels.
  const boxRef = useRef(null)
  const [size, setSize] = useState({ w: 600, h: 660 })
  useEffect(() => {
    const el = boxRef.current
    if (!el || typeof ResizeObserver === 'undefined') return
    const ro = new ResizeObserver(([e]) => {
      const { width, height } = e.contentRect
      if (width > 0 && height > 0) setSize({ w: width, h: height })
    })
    ro.observe(el)
    return () => ro.disconnect()
  }, [])
  const aspect = size.h / size.w

  // Where it starts: the focused borough's pools (or everything), and "You".
  const all = [...placed, ...shut]
  const focusPts = [
    ...(focus ? all.filter((m) => focus.includes(m.id)) : all).map((m) => m.at),
    ...(youAt ? [youAt] : []),
  ]
  const fit = frame(focusPts, aspect)
  const whole = frame([...all.map((m) => m.at), ...(youAt ? [youAt] : [])], aspect)
  const fitKey = fit.map((v) => Math.round(v)).join(',')

  // The reader's pan/zoom, reset whenever the starting frame changes (a new
  // borough, a ZIP, the pane resizing).
  const [view, setView] = useState(null)
  useEffect(() => setView(null), [fitKey])
  const [vx, vy, vw, vh] = view ?? fit
  // View box units per screen pixel. Pins and labels are drawn in multiples of
  // it, so they stay the same size on screen however far it zooms.
  const k = vw / size.w
  // Subway stroke, in view units: the strand spacing less a hairline once
  // zoomed in, clamped to 1.3–3 screen pixels.
  const lineW = Math.min(Math.max(NYC_MAP.subway.gap - 0.25, 1.3 * k), 3 * k)

  // Park and station names, kept clear of the pools' own pins and labels
  // (which always win) and of the borough names while those are showing.
  const takenKey = [...placed, ...shut].map((m) => m.id).join(',') + (youAt ? youAt.join(',') : '')
  const labels = useMemo(() => {
    const taken = [
      ...placed.map(({ pool, at: [x, y] }) => {
        const w = (pinLabel(pool).length * 8 + 18) * k * 1.2
        const nameW = shortPoolName(pool).length * 6.6 * k * 1.2
        return [x - w / 2 - nameW - 6 * k, y - 38 * k, x + w / 2 + nameW + 6 * k, y + 5 * k]
      }),
      ...shut.map(({ pool, at: [x, y] }) => {
        const nameW = (shortPoolName(pool).length + idleLabel.length + 3) * 6.2 * k
        return [x - 14 * k - nameW, y - 12 * k, x + 14 * k + nameW, y + 26 * k]
      }),
      ...(youAt ? [[youAt[0] - 24 * k, youAt[1] - 26 * k, youAt[0] + 24 * k, youAt[1] + 16 * k]] : []),
      ...(k >= BOROUGH_NAMES_K
        ? NYC_MAP.boroughs.map(({ name, label: [x, y] }) => {
            const w = name.length * 9.5 * k
            return [x - w / 2, y - 12 * k, x + w / 2, y + 4 * k]
          })
        : []),
    ]
    return placeLabels(k, taken)
    // Positions only change with the pins themselves; `takenKey` stands in for them.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [k, takenKey, idleLabel])
  // Only what's in the frame goes into the DOM.
  const shown = labels.filter(
    (l) => l.x > vx - 150 * k && l.x < vx + vw + 150 * k && l.y > vy - 20 * k && l.y < vy + vh + 20 * k,
  )

  const clamp = useCallback(
    ([x, y, w]) => {
      const cw = Math.min(Math.max(w, ZOOM_MIN_W), ZOOM_MAX_W)
      const ch = cw * aspect
      return [
        Math.min(Math.max(x, -SLACK), NYC_MAP.width + SLACK - cw),
        Math.min(Math.max(y, -SLACK), NYC_MAP.height + SLACK - ch),
        cw,
        ch,
      ]
    },
    [aspect],
  )
  // The live view, updated synchronously as well as through state, so a burst
  // of pointer moves between renders each builds on the last.
  const current = useRef([vx, vy, vw, vh])
  current.current = [vx, vy, vw, vh]
  const apply = useCallback((v) => {
    current.current = v
    setView(v)
  }, [])

  // Zoom by `f` (<1 zooms in) about a point given in screen pixels within the
  // pane; the centre when none is given.
  const zoomAt = useCallback(
    (f, px = size.w / 2, py = size.h / 2) => {
      const [x, y, w] = current.current
      const ux = x + (px / size.w) * w
      const uy = y + (py / size.w) * w
      const nw = Math.min(Math.max(w * f, ZOOM_MIN_W), ZOOM_MAX_W)
      const r = nw / w
      apply(clamp([ux - (ux - x) * r, uy - (uy - y) * r, nw]))
    },
    [apply, clamp, size],
  )

  // Pointer drag pans; two pointers pinch-zoom. `moved` swallows the click that
  // ends a drag, so dragging across a pin doesn't select it.
  const svgRef = useRef(null)
  const drag = useRef({ pts: new Map(), moved: false, dist: 0 })
  const onPointerDown = (e) => {
    drag.current.pts.set(e.pointerId, { x: e.clientX, y: e.clientY })
    drag.current.moved = false
    if (drag.current.pts.size === 2) {
      const [a, b] = [...drag.current.pts.values()]
      drag.current.dist = Math.hypot(a.x - b.x, a.y - b.y)
    }
  }
  useEffect(() => {
    const move = (e) => {
      const d = drag.current
      const prev = d.pts.get(e.pointerId)
      if (!prev) return
      const box = svgRef.current?.getBoundingClientRect()
      if (!box) return
      if (d.pts.size === 1) {
        const dx = e.clientX - prev.x
        const dy = e.clientY - prev.y
        if (Math.abs(dx) + Math.abs(dy) > 3) d.moved = true
        if (d.moved) {
          const [x, y, w] = current.current
          const upp = w / box.width
          apply(clamp([x - dx * upp, y - dy * upp, w]))
        }
      } else if (d.pts.size === 2) {
        d.pts.set(e.pointerId, { x: e.clientX, y: e.clientY })
        const [a, b] = [...d.pts.values()]
        const dist = Math.hypot(a.x - b.x, a.y - b.y)
        if (d.dist > 0 && dist > 0) {
          d.moved = true
          zoomAt(d.dist / dist, (a.x + b.x) / 2 - box.left, (a.y + b.y) / 2 - box.top)
        }
        d.dist = dist
        return
      }
      d.pts.set(e.pointerId, { x: e.clientX, y: e.clientY })
    }
    const up = (e) => {
      drag.current.pts.delete(e.pointerId)
      drag.current.dist = 0
    }
    window.addEventListener('pointermove', move)
    window.addEventListener('pointerup', up)
    window.addEventListener('pointercancel', up)
    return () => {
      window.removeEventListener('pointermove', move)
      window.removeEventListener('pointerup', up)
      window.removeEventListener('pointercancel', up)
    }
  }, [apply, clamp, zoomAt])
  // Wheel / trackpad zoom, about the cursor. Non-passive so the page doesn't
  // scroll underneath.
  useEffect(() => {
    const el = svgRef.current
    if (!el) return
    const wheel = (e) => {
      e.preventDefault()
      const box = el.getBoundingClientRect()
      zoomAt(Math.exp(e.deltaY * 0.0015), e.clientX - box.left, e.clientY - box.top)
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [zoomAt])
  // Everything the map does with a drag or a wheel it also does without
  // (WCAG 2.1.1 keyboard, 2.5.7 dragging): arrow keys pan and + / - zoom when
  // the map or a pin has focus, 0 shows the whole city, and a double-click
  // zooms in on the spot — so zooming out and double-clicking reaches anywhere.
  const onKeyDown = (e) => {
    const [x, y, w] = current.current
    const step = w * 0.18
    const move = { ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step] }[e.key]
    if (move) apply(clamp([x + move[0], y + move[1], w]))
    else if (e.key === '+' || e.key === '=') zoomAt(0.7)
    else if (e.key === '-' || e.key === '_') zoomAt(1 / 0.7)
    else if (e.key === '0') apply(whole)
    else return
    e.preventDefault()
  }
  const onDoubleClick = (e) => {
    const box = svgRef.current?.getBoundingClientRect()
    if (box) zoomAt(0.6, e.clientX - box.left, e.clientY - box.top)
  }
  // Only pins inside the frame are Tab stops. A pin outside it is clipped
  // from view but still sits somewhere in the page's geometry, so focusing it
  // made the browser scroll the whole page to a spot with nothing to see
  // (WCAG 2.4.7, 2.4.11). To reach a far pin, move the map — arrow keys, or 0
  // for the whole city — and Tab again; every pool is also in the list.
  const tabbable = ([px, py]) => (px >= vx && px <= vx + vw && py >= vy && py <= vy + vh ? 0 : -1)
  // A pin right at the edge is nudged fully into the frame when it takes focus.
  const reveal = ([px, py]) => {
    const [x, y, w] = current.current
    const h = w * aspect
    const pad = 40 * (w / size.w)
    if (px < x + pad || px > x + w - pad || py < y + pad || py > y + h - pad)
      apply(clamp([px - w / 2, py - h / 2, w]))
  }
  const select = (id) => {
    if (!drag.current.moved) onSelectPool(id)
  }

  // Highlighted pin drawn last, so it sits on top of its neighbours.
  const order = [...placed].sort((a, b) => (a.id === highlightId) - (b.id === highlightId))

  return (
    <div ref={boxRef} className={`relative overflow-hidden ${className}`} style={{ background: C.water }}>
      <svg
        ref={svgRef}
        viewBox={`${vx} ${vy} ${vw} ${vh}`}
        preserveAspectRatio="xMidYMid meet"
        onPointerDown={onPointerDown}
        onKeyDown={onKeyDown}
        onDoubleClick={onDoubleClick}
        style={{ touchAction: 'none' }}
        className="block h-full w-full cursor-grab select-none active:cursor-grabbing focus:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-tile-blue"
        // A group, not an image: role="img" would hide the pins inside it
        // from assistive technology, and they are buttons.
        role="group"
        tabIndex={0}
        aria-label={`Map of ${placed.length + shut.length} pools. Arrow keys move the map, plus and minus zoom, zero shows the whole city.`}
      >
        {/* The base map, bottom up: the land around the city and the rivers
            that cut it, the boroughs, parks, lakes, subway. Decorative — the
            pins above carry everything the list says. */}
        <g aria-hidden="true">
          <path d={NYC_MAP.context.d} fill={C.context} />
          <path d={NYC_MAP.context.water} fill={C.water} />
          {NYC_MAP.boroughs.map((b) => (
            <path key={b.name} d={b.d} fill={C.land} stroke={C.shore} strokeWidth={k} />
          ))}
          <path d={NYC_MAP.parks.d} fill={C.park} />
          <path d={NYC_MAP.water} fill={C.water} />
          {/* Subway lines: one strand per trunk colour, side by side where
              colours share a street. The strands are a fixed distance apart
              on the map, so the stroke follows the zoom: never thinner than
              ~1.3px, never so wide that neighbours merge once there's room. */}
          <g fill="none" strokeWidth={lineW} strokeLinejoin="round" strokeLinecap="round">
            {NYC_MAP.subway.lines.map((line) => (
              <path key={line.key} d={line.d} stroke={line.color} />
            ))}
          </g>
          {k < DOTS_K && (
            <>
              <path d={NYC_MAP.subway.marks} fill="none" stroke={C.mark} strokeWidth={lineW + 3 * k} strokeLinecap="round" />
              <path d={NYC_MAP.subway.marks} fill="none" stroke="#fff" strokeWidth={lineW + 0.8 * k} strokeLinecap="round" />
            </>
          )}
          {[
            ...(k >= BOROUGH_NAMES_K ? NYC_MAP.boroughs.map((b) => ({ ...b, anchor: 'middle' })) : []),
            ...NYC_MAP.context.labels.map((c) => ({ name: c.name, label: c.at, anchor: c.anchor })),
          ].map((b) => (
            <text
              key={`${b.name}-label`}
              x={b.label[0]}
              y={b.label[1]}
              textAnchor={b.anchor}
              fontSize={11 * k}
              letterSpacing={1.5 * k}
              fill={C.label}
              fontWeight="600"
              style={{ textTransform: 'uppercase' }}
            >
              {b.name}
            </text>
          ))}
          {shown.map((l) =>
            l.kind === 'park' ? (
              <text
                key={l.key}
                x={l.x}
                y={l.y}
                textAnchor="middle"
                dominantBaseline="central"
                fontSize={10.5 * k}
                fontWeight="600"
                fontStyle="italic"
                fill={C.parkLabel}
                stroke={C.park}
                strokeWidth={3 * k}
                strokeLinejoin="round"
                paintOrder="stroke"
              >
                {l.name}
              </text>
            ) : (
              <text
                key={l.key}
                x={l.side === 'right' ? l.x + l.half + 6 * k : l.x - l.half - 6 * k}
                y={l.y}
                textAnchor={l.side === 'right' ? 'start' : 'end'}
                dominantBaseline="central"
                fontSize={10 * k}
                fill={C.label}
                stroke={C.land}
                strokeWidth={3 * k}
                strokeLinejoin="round"
                paintOrder="stroke"
              >
                {l.name}
                <tspan dx={4 * k} fontSize={9 * k} fontWeight="600" wordSpacing={2.5 * k}>
                  {l.routes}
                </tspan>
              </text>
            ),
          )}
        </g>
        {/* Closed pools first, so open pins sit on top where they crowd. */}
        {shut.map(({ pool, kind, id, at: [x, y] }) => {
          const works = kind === 'closed' && isWorks(pool)
          const name = shortPoolName(pool)
          const suffix = kind === 'closed' ? 'closed' : idleLabel
          const nameW = (name.length + suffix.length + 3) * 6.2 * k
          // Flip left at the frame's edge, or when an open pin (which wins the
          // space) sits where the label would run — Hansborough, just west of
          // St. Mary's.
          // Open pins and the "You"/ZIP dot both count as in the way.
          const others = [...placed.map((p) => p.at), ...(youAt ? [youAt] : [])]
          const near = (side) =>
            others.some(
              ([px, py]) =>
                (side > 0 ? px > x : px < x) &&
                Math.abs(px - x) < nameW + 40 * k &&
                Math.abs(py - y) < 34 * k,
            )
          const rightOk = x + 12 * k + nameW <= vx + vw && !near(1)
          const leftOk = x - 13 * k - nameW > vx && !near(-1)
          // Right by default, else left, else under the icon.
          const side = rightOk ? 'right' : leftOk ? 'left' : 'below'
          return (
            <g
              key={id}
              role="button"
              tabIndex={tabbable([x, y])}
              // Starts with the label as drawn ("Hansborough · closed"), so
              // speech-input users can say what they see (WCAG 2.5.3).
              aria-label={`${name} · ${suffix}${
                kind === 'closed' && pool.closure_reason ? ` ${pool.closure_reason}` : ''
              }`}
              onClick={() => select(id)}
              onFocus={() => reveal([x, y])}
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onSelectPool(id)}
              className="map-pin cursor-pointer"
            >
              {kind === 'closed' ? (
                <>
                  <circle cx={x} cy={y} r={10 * k} fill="#fff" stroke="#dce4ec" strokeWidth={1.2 * k} />
                  <g transform={`translate(${x} ${y})`}>
                    <ClosedIcon works={works} k={k} />
                  </g>
                </>
              ) : (
                <circle cx={x} cy={y} r={5.5 * k} fill="#fff" stroke={C.mark} strokeWidth={2 * k} />
              )}
              <text
                x={
                  side === 'right'
                    ? x + 13 * k
                    : side === 'left'
                      ? x - 13 * k
                      : // Under the icon, nudged inside the frame at either edge.
                        Math.min(Math.max(x - nameW / 2, vx + 4 * k), vx + vw - nameW - 4 * k)
                }
                y={side === 'below' ? y + 20 * k : y}
                dominantBaseline="central"
                textAnchor={side === 'left' ? 'end' : 'start'}
                fontSize={11 * k}
                fontWeight="600"
                fill={C.label}
                stroke="#f4f7fa"
                strokeWidth={3.5 * k}
                strokeLinejoin="round"
                paintOrder="stroke"
              >
                {name} · {suffix}
              </text>
            </g>
          )
        })}
        {youAt && (
          <g aria-label={youLabel === 'YOU' ? 'Your location' : `Centre of ZIP ${youLabel}`}>
            <circle cx={youAt[0]} cy={youAt[1]} r={14 * k} fill="#1668e3" opacity="0.18" />
            <circle
              cx={youAt[0]}
              cy={youAt[1]}
              r={6 * k}
              fill="#1668e3"
              stroke="#fff"
              strokeWidth={2 * k}
            />
            <text
              x={youAt[0]}
              y={youAt[1] - 17 * k}
              dominantBaseline="central"
              textAnchor="middle"
              stroke="#f4f7fa"
              strokeWidth={3.5 * k}
              strokeLinejoin="round"
              paintOrder="stroke"
              fontSize={11 * k}
              fontWeight="700"
              letterSpacing={1 * k}
              fill="#1668e3"
            >
              {youLabel}
            </text>
          </g>
        )}
        {order.map(({ pool, id, at: [x, y] }) => {
          const tone = PIN[pool.lead.group] ?? PIN.day
          const label = pinLabel(pool)
          const on = id === highlightId
          const s = on ? 1.2 : 1
          const w = (label.length * 8 + 18) * k * s
          const h = 24 * k * s
          // Names run right of the pill unless that would cross the frame's
          // right edge (Roy Wilkins, far east in Queens) — then they flip left.
          const name = shortPoolName(pool)
          const nameW = name.length * 6.6 * k * s
          const flip = x + w / 2 + 4 * k + nameW > vx + vw
          return (
            <g
              key={id}
              role="button"
              tabIndex={tabbable([x, y])}
              // Starts with the pin as drawn ("7:00 Chelsea") — WCAG 2.5.3.
              aria-label={`${label} ${name}${pool.lead.status ? ` — ${pool.lead.status}` : ''}`}
              onClick={() => select(id)}
              onFocus={() => reveal([x, y])}
              onKeyDown={(e) => (e.key === 'Enter' || e.key === ' ') && onSelectPool(id)}
              className="map-pin cursor-pointer"
            >
              <circle cx={x} cy={y} r={3 * k} fill={tone.stroke ?? tone.fill} />
              <rect
                x={x - w / 2}
                y={y - h - 7 * k}
                width={w}
                height={h}
                rx={h / 2}
                fill={tone.fill}
                stroke={on ? '#f2542d' : (tone.stroke ?? '#fff')}
                strokeWidth={(on ? 2.5 : 1.5) * k}
              />
              <text
                x={x}
                y={y - 7 * k - h / 2}
                dominantBaseline="central"
                textAnchor="middle"
                fontSize={12 * k * s}
                fontWeight="600"
                fontFamily="'DM Mono', ui-monospace, monospace"
                fill={tone.text}
              >
                {label}
              </text>
              {/* A real space between the two labels, so the pin's text reads
                  "7:00 Chelsea" to software as it does to the eye — the
                  accessible name above has to contain it (WCAG 2.5.3). */}{' '}
              {/* The pool's name beside its pill, haloed so it reads over
                  shorelines and borough labels. */}
              <text
                x={flip ? x - w / 2 - 4 * k : x + w / 2 + 4 * k}
                y={y - 7 * k - h / 2}
                dominantBaseline="central"
                textAnchor={flip ? 'end' : 'start'}
                fontSize={11.5 * k * s}
                fontWeight={on ? '700' : '600'}
                fill="#0b2a4a"
                stroke="#f4f7fa"
                strokeWidth={3.5 * k}
                strokeLinejoin="round"
                paintOrder="stroke"
              >
                {name}
              </text>
            </g>
          )
        })}
      </svg>
      <div className="absolute bottom-24 right-3 flex flex-col overflow-hidden rounded-xl bg-white shadow-sm ring-1 ring-line lg:bottom-3">
        <button
          type="button"
          onClick={() => zoomAt(0.7)}
          aria-label="Zoom in"
          className="p-2 text-deep-end hover:bg-deck"
        >
          <Plus size={16} aria-hidden="true" />
        </button>
        <button
          type="button"
          onClick={() => zoomAt(1 / 0.7)}
          aria-label="Zoom out"
          className="border-t border-line p-2 text-deep-end hover:bg-deck"
        >
          <Minus size={16} aria-hidden="true" />
        </button>
        <button
          type="button"
          onClick={() => apply(whole)}
          aria-label="Show the whole city"
          title="Whole city"
          className="border-t border-line p-2 text-deep-end hover:bg-deck"
        >
          <Maximize2 size={16} aria-hidden="true" />
        </button>
      </div>
      {caption && (
        <p className="absolute left-3 right-3 top-3 w-fit rounded-full bg-deep-end px-3.5 py-1.5 text-xs font-semibold text-white shadow-sm">
          {caption}
        </p>
      )}
      <ul className="absolute left-3 right-3 top-12 flex w-fit max-w-[calc(100%-1.5rem)] flex-wrap gap-x-3 gap-y-1 rounded-2xl bg-white/95 px-3 py-1.5 text-xs text-deep-end shadow-sm ring-1 ring-line lg:bottom-3 lg:top-auto [&>li]:whitespace-nowrap">
        <li className="flex items-center gap-1.5">
          <span className="size-2 rounded-full bg-open" aria-hidden="true" />
          On now
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-2 rounded-full bg-tile-blue" aria-hidden="true" />
          Starts soon
        </li>
        <li className="flex items-center gap-1.5">
          <span className="size-2 rounded-full bg-deep-end" aria-hidden="true" />
          Later
        </li>
        {shut.some((p) => p.kind === 'idle') && (
          <li className="flex items-center gap-1.5">
            <span className="size-2.5 rounded-full border-2 bg-white" style={{ borderColor: C.mark }} aria-hidden="true" />
            {idleLabel.charAt(0).toUpperCase() + idleLabel.slice(1)}
          </li>
        )}
        {shut.some((p) => p.kind === 'closed' && !isWorks(p.pool)) && (
          <li className="flex items-center gap-1.5">
            <svg viewBox="-7 -7 14 14" className="size-3" aria-hidden="true">
              <ClosedIcon works={false} k={1} />
            </svg>
            Closed
          </li>
        )}
        {shut.some((p) => p.kind === 'closed' && isWorks(p.pool)) && (
          <li className="flex items-center gap-1.5">
            <svg viewBox="-7 -7 14 14" className="size-3" aria-hidden="true">
              <ClosedIcon works k={1} />
            </svg>
            Construction
          </li>
        )}
        {/* Required by OpenStreetMap's licence — see the note at the top. */}
        <li className="text-muted">
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noopener noreferrer"
            className="underline-offset-2 hover:underline"
          >
            © OpenStreetMap
          </a>
        </li>
      </ul>
    </div>
  )
}
