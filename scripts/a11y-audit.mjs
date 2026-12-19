// Accessibility scan: axe-core (WCAG 2.0/2.1/2.2, levels A and AA) over every
// kind of page the site has, in the states that matter — cards open, the map
// box open, the phone map, the day picker, the no-JS fallback, and the same
// pages with the clock set to mid-morning and mid-afternoon, because "on now"
// colours only exist while a session is running and a scan at night misses
// them (that is how the green "On now" text went unnoticed).
//
//   npm run build && npm run preview      # in one terminal
//   npm run audit:a11y                    # in another; exits 1 on any violation
//
// BASE=<url> scans another host; OUT=<file> saves the full results as JSON;
// CHROME=<path> points at a Chrome that isn't in /Applications.
//
// What this cannot see, and was checked by hand on 2026-12-18 (HANDOFF.md,
// "Accessibility"): keyboard operation and focus order, focus visibility,
// reflow at 320px, motion, and the map's SVG labels, whose contrast axe can't
// compute — scripts/make_map.py enforces those instead.
import { spawn } from 'node:child_process'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
const ROOT = path.dirname(path.dirname(fileURLToPath(import.meta.url)))
const AXE = fs.readFileSync(path.join(ROOT, 'node_modules/axe-core/axe.min.js'), 'utf8')
const BASE = process.env.BASE || 'http://localhost:4173'
const port = 9400 + Math.floor(Math.random() * 400)
const chrome = spawn(process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless=new', '--disable-gpu', '--hide-scrollbars', `--remote-debugging-port=${port}`, `--user-data-dir=${fs.mkdtempSync(path.join(os.tmpdir(), 'a11y-audit-'))}`, 'about:blank'], { stdio: 'ignore' })
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
let target
for (let i = 0; i < 40 && !target; i++) { await sleep(250); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find((t) => t.type === 'page') } catch {} }
const ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise((r) => (ws.onopen = r))
let id = 0; const pending = new Map()
ws.onmessage = (m) => { const d = JSON.parse(m.data); if (d.id && pending.has(d.id)) { pending.get(d.id)(d.result ?? d.error); pending.delete(d.id) } }
const send = (method, params = {}) => new Promise((r) => { pending.set(++id, r); ws.send(JSON.stringify({ id, method, params })) })
await send('Runtime.enable'); await send('Page.enable')
const ev = async (expression) => { const r = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true }); return r.result?.value ?? r }
const click = (sel, re) => `(()=>{const el=[...document.querySelectorAll(${JSON.stringify(sel)})].find(e=>${re ? `/${re}/.test(e.textContent+" "+(e.getAttribute("aria-label")||""))` : 'true'});if(!el)return "MISSING ${sel}";const r=el.getBoundingClientRect();for(const t of ["pointerdown","pointerup","click"])el.dispatchEvent(new PointerEvent(t,{bubbles:true,clientX:r.x+4,clientY:r.y+4,pointerId:1}));return "ok"})()`
const D = [1400, 1000], M = [390, 844]
const pools = fs.readdirSync(path.join(ROOT, 'dist/pool'))
const nyToday = new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' })
const AM = Date.parse(nyToday + 'T12:15:00Z'), PM = Date.parse(nyToday + 'T19:10:00Z')
const tomorrow = new Date(Date.now() + 864e5).toLocaleDateString('en-CA', { timeZone: 'America/New_York' })
const S = [
  ['home desktop default', '/', D],
  ['home desktop all cards open', '/', D, click('button', 'Expand all')],
  ['home desktop map box open', `/?day=${tomorrow}`, D, click('aside[aria-label=Map] svg g[role=button]', 'Chelsea')],
  ['home desktop open swim tomorrow, expanded', `/?activity=open-swim&day=${tomorrow}&borough=all-boroughs`, D, click('button', 'Expand all')],
  ['home desktop all activities today', '/?activity=all-activities&borough=all-boroughs', D, click('button', 'Expand all')],
  ['home desktop empty state (Bronx)', '/?borough=bronx', D],
  ['home desktop day picker open', '/', D, click('button', 'Pick a day')],
  ['home desktop 7:15am (sessions on now), expanded', '/?activity=all-activities&borough=all-boroughs', D, click('button', 'Expand all'), false, AM],
  ['home desktop 7:15am lap swim', '/', D, null, false, AM],
  ['home desktop 7:15am map box', '/', D, click('aside[aria-label=Map] svg g[role=button]', 'Chelsea'), false, AM],
  ['home mobile 7:15am', '/', M, null, false, AM],
  ['pool page chelsea 7:15am desktop', '/pool/chelsea-pool/', D, null, false, AM],
  ['pool page asser levy 7:15am mobile', '/pool/asser-levy-pool/', M, null, false, AM],
  ['pool page flushing 2:10pm desktop', '/pool/flushing-meadows-corona-park-pool-rink/', D, null, false, PM],
  ['home mobile default', '/', M],
  ['home mobile all cards open', `/?day=${tomorrow}`, M, click('button', 'Expand all')],
  ['home mobile map open', '/', M, click('button', '^\\s*Map')],
  ['home no-JS fallback', '/', D, null, true],
  ['privacy desktop', '/privacy/', D], ['privacy mobile', '/privacy/', M],
  ['news article desktop', '/news/st-marys-reopening/', D], ['news article mobile', '/news/st-marys-reopening/', M],
  ...pools.map((p) => [`pool page ${p} desktop`, `/pool/${p}/`, D]),
  ['pool page asser-levy-pool mobile', '/pool/asser-levy-pool/', M], ['pool page riverbank mobile', '/pool/riverbank-state-park-pool/', M],
]
const out = []
let shim = null
for (const [name, path, [w, h], setup, nojs, clock] of S) {
  if (shim) { await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: shim }); shim = null }
  if (clock) shim = (await send('Page.addScriptToEvaluateOnNewDocument', { source: `(()=>{const R=Date,off=${clock}-R.now();class D extends R{constructor(...a){if(a.length)super(...a);else super(R.now()+off)}static now(){return R.now()+off}}window.Date=D})()` })).identifier
  await send('Emulation.setDeviceMetricsOverride', { width: w, height: h, deviceScaleFactor: 1, mobile: w < 600 })
  await send('Emulation.setScriptExecutionDisabled', { value: !!nojs })
  await send('Page.navigate', { url: BASE + path }); await sleep(nojs ? 1200 : 2200)
  let note = ''
  if (setup) { note = await ev(setup); await sleep(700) }
  if (nojs) await send('Emulation.setScriptExecutionDisabled', { value: false })
  await ev(AXE + ';0')
  const res = await ev(`axe.run(document,{runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa","wcag22aa"]},resultTypes:["violations","incomplete"]}).then(r=>({v:r.violations.map(x=>({id:x.id,impact:x.impact,help:x.help,nodes:x.nodes.map(n=>({t:n.target.join(" "),html:n.html.slice(0,160),s:(n.any[0]||n.all[0]||n.none[0]||{}).message||n.failureSummary,d:(n.any[0]||{}).data}))})),i:r.incomplete.map(x=>({id:x.id,n:x.nodes.length,ex:x.nodes.slice(0,3).map(n=>({t:n.target.join(" "),html:n.html.slice(0,120),s:(n.any[0]||n.all[0]||n.none[0]||{}).message}))}))}))`)
  if (!res.v) { console.log('FAILED', name, JSON.stringify(res).slice(0, 300)); continue }
  out.push({ name, note, ...res })
  console.log(`${name}${note && note !== 'ok' ? ' [' + note + ']' : ''}: ${res.v.map((x) => `${x.id}×${x.nodes.length}`).join(', ') || 'no violations'}  | review: ${res.i.map((x) => `${x.id}×${x.n}`).join(', ') || '-'}`)
}
if (process.env.OUT) fs.writeFileSync(process.env.OUT, JSON.stringify(out, null, 1))
const total = out.reduce((n, p) => n + p.v.reduce((m, v) => m + v.nodes.length, 0), 0)
console.log(`\n${out.length} page states, ${total} WCAG A/AA violations`)
process.exitCode = total ? 1 : 0
ws.close(); chrome.kill()
