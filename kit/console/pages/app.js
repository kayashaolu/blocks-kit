// The console: the design as a living diagram. Everything about the design comes from design.json, simulations.js
// and the observe API. What moves on the screen is always the record, played back; nothing is made up.
import { layout } from './layout.js';
import { createDesk } from './desk.js';
import { createDoor } from './door.js';
import { createPowers } from './powers.js';
import { el, clock, ago, cap, theLast } from './page.js';
import { shape, edgeOf, svg, KIND } from './shapes.js';
import { prepare, schedule, arrived, State, say, short, workOf, plural, time, duration, size, moment, span, PACES, heldKeys, heldCount, heldShown, keyName, timeShows } from './record.js';
import { kindsOf } from './kinds.js';

const SERVICE = window.CONFIG.service;
const LIVE = 'live';
const SETTLED = 2.5;        // seconds: programs write their events in batches, so the newest moment is never whole yet
const STILL_WRITING = 60;   // seconds after a simulation ends in which its last events may still arrive
const $ = (selector) => document.querySelector(selector);
const sleep = (seconds) => new Promise((done) => setTimeout(done, seconds * 1000));
const panel = $('#panel');
const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
let design;
let kinds;                  // the kinds of work of the design, see kinds.js
let work;                   // its word for its work, or "piece of work" if it has several
const recordOf = (events) => prepare(events, design.blocks, kinds);
// The words for one piece of work that is on the screen, and "Order 06".
const wordsOf = (trace) => kinds.words(record?.kindOfTrace.get(trace)?.name);
const labelOf = (trace) => record?.traces.get(trace)?.[0].short || short(workOf(trace));
// The kind picked in the row above the diagram, or null.
const picked = () => (kinds.multi && kinds.named(route.kind)) || null;
let runs = [];              // recent simulations, newest first
let limits = null;
let desk = null;            // the support desk, see desk.js
const blockOf = (name) => design.blocks.find((b) => b.name === name);
const powersOf = createPowers({ read: (path, query) => read(path, query), busy: () => busy(), redraw: () => draw(true) });

// ---------- talking to the system ----------

// The owner's key goes along by itself (door.js). What does the reading of an answer: 'json', or 'blob' for a file.
async function request(path, body, timeout = 90000, { headers = door.header(path), as = 'json' } = {}) {
  const stop = new AbortController();
  const timer = setTimeout(() => stop.abort(), timeout);
  let response;
  try {
    response = await fetch(SERVICE + path, {
      method: body ? 'POST' : 'GET', headers: { ...(body ? { 'Content-Type': 'application/json' } : {}), ...headers },
      body: body ? JSON.stringify(body) : undefined, signal: stop.signal,
    });
  } catch (e) {
    const error = new Error('no answer from the system');
    error.neverAnswered = true;
    throw error;
  } finally {
    clearTimeout(timer);
  }
  if (response.ok && as === 'blob') return response.blob();
  const data = await response.json().catch(() => null);
  if (!response.ok || !data) {
    const error = new Error((data && data.error) || `HTTP ${response.status}`);
    error.status = response.status;
    error.door = path.startsWith('/observe/') && data?.door;
    door.refused(error);
    throw error;
  }
  return data;
}
const door = createDoor({
  ask: (path, headers) => request(path, null, 30000, { headers }),
  opened: () => {                     // read everything again: what was hidden is not any more
    view = { run: null, events: new Map(), ready: false, turn: view.turn + 1 };
    arrive(route, 0);
    patiently(loadRuns, () => true).then(() => draw(true)).catch(() => {});
  },
});
// The key of each run this browser started. Only with it can something be done in that run.
const KEYS = 'kit-run-keys';
function keys() {
  try {
    const all = JSON.parse(localStorage.getItem(KEYS)) || {};
    return Object.fromEntries(Object.entries(all).filter(([, k]) => Date.now() - k.at < 86400000));
  } catch (_) { return keptHere; }
}
let keptHere = {};                  // for a browser that keeps nothing
function keepKeys(started) {
  keptHere = { ...keys(), ...Object.fromEntries(started.runs.map((r) => [r.run_id, { key: started.key, at: Date.now() }])) };
  try { localStorage.setItem(KEYS, JSON.stringify(keptHere)); } catch (_) { /* then only until the page is closed */ }
}
const keyOf = (run) => (keys()[run] || keptHere[run])?.key;
// The verdict of the latest run of each simulation in this browser. It stands beside the title until the next run.
const VERDICTS = 'kit-verdicts';
let verdicts = {};
try { verdicts = JSON.parse(localStorage.getItem(VERDICTS)) || {}; } catch (_) { /* a browser that keeps nothing */ }
function keepVerdicts(change) {             // {simulation id: true, false, null if it could not judge, or undefined to take it away}
  try { verdicts = JSON.parse(localStorage.getItem(VERDICTS)) || verdicts; } catch (_) { /* as above */ }
  for (const [id, held] of Object.entries(change)) {
    if (held !== undefined) verdicts[id] = held; else delete verdicts[id];
  }
  try { localStorage.setItem(VERDICTS, JSON.stringify(verdicts)); } catch (_) { /* then only until the page is closed */ }
}
const verdict = (held) => (held === null ? el('b.unjudged', 'NOT JUDGED') : el(held ? 'b.held' : 'b.broken', held ? 'HELD' : 'BROKEN'));
const read = (path, query = {}) =>
  request(`/observe/${path}?${new URLSearchParams(Object.entries(query).filter(([, v]) => v !== undefined && v !== ''))}`, null, 30000);

function notice(text) {
  $('#notice').textContent = text;
  $('#notice').hidden = !text;
}
// Reading, with patience: a free service may be asleep.
const answers = () => request('/health', null, 5000).then(() => true, (e) => !e.neverAnswered);
async function patiently(work_, stillWanted) {
  // On a laptop nothing sleeps. Elsewhere a system that answers /health is busy, not asleep: that is asked first.
  let waiting = true;
  const slow = setTimeout(async () => {
    if (!stillWanted()) return;
    const laptop = document.body.classList.contains('laptop');
    const awake = laptop || await answers();
    if (waiting && stillWanted()) {
      notice(laptop ? 'The system on this laptop is slow to answer.'
        : awake ? 'The system is busy and slow to answer.' : 'The system is waking up. This can take a minute.');
    }
  }, 5000);
  try {
    for (;;) {
      try {
        const result = await work_();
        if (stillWanted()) notice('');
        return result;
      } catch (e) {
        if (!stillWanted()) return null;
        if (!e.neverAnswered && !(e.status >= 500)) throw e;
        notice('The system is not answering yet. This page keeps trying.');
        await sleep(3);
      }
    }
  } finally {
    waiting = false;
    clearTimeout(slow);
  }
}

// ---------- where the reader is ----------

// Every screen has an address: #/desk/<run>, #/bookings/<run>, #/story/<run>/<id>, #/diagram/<run>, and ?case=<id> while a case is open.
const TABS = ['desk', 'bookings', 'story', 'diagram'];
const wide = () => window.innerWidth >= 760;
const diagramShown = () => wide() || route.tab === 'diagram';
function parse() {
  const [path, query] = location.hash.replace(/^#\/?/, '').split('?');
  const [tab, run, id] = path.split('/').map(decodeURIComponent);
  const q = new URLSearchParams(query || '');
  return { tab: TABS.includes(tab) ? tab : 'desk', run: run || LIVE, id: id || null, caseId: q.get('case'), only: q.get('only'), kind: q.get('kind'), page: Number(q.get('page')) || 1 };
}
function address(r) {
  const q = new URLSearchParams();
  if (r.caseId) q.set('case', r.caseId);
  if (r.tab === 'bookings' && r.only) q.set('only', r.only);
  if ((r.tab === 'bookings' || r.tab === 'diagram') && r.kind) q.set('kind', r.kind);
  if (r.tab === 'bookings' && r.page > 1) q.set('page', r.page);
  return `#/${[r.tab, r.run, ...(r.tab === 'story' && r.id ? [r.id] : [])].map(encodeURIComponent).join('/')}${q.size ? '?' + q : ''}`;
}
let route = parse();
function replace(change) {
  route = { ...route, ...change };
  history.replaceState(history.state, '', address(route));
  showTab();
  if (diagramShown() && view.run !== route.run && !busy()) watch(route.run, { autoplay: false });
}
function goTo(change) {
  const next = { ...route, ...change };
  if (address(next) !== address(route)) {
    history.replaceState({ y: window.scrollY }, '');
    history.pushState({ y: 0 }, '', address(next));
  }
  arrive(next, 0);
}
function arrive(next, y) {
  const before = route;
  route = next;
  const moved = before.tab !== route.tab || before.run !== route.run || before.id !== route.id;
  if (moved) {
    document.activeElement?.blur?.();
    desk.begin();
  }
  if (follow && before.tab === 'story' && route.tab !== 'story') unfollow(false);
  showTab();
  if (diagramShown()) {
    build();
    if (view.run !== route.run || (!view.ready && !view.loading && !busy())) watch(route.run, { autoplay: !route.caseId });
  }
  listRuns();
  loadDesk();
  draw(true);
  if (moved || y) {
    panel.scrollTop = 0;
    if (!wide()) window.scrollTo(0, y);
  }
}
function showTab() {
  document.body.dataset.tab = route.tab;
  for (const b of $('#tabs').children) b.setAttribute('aria-pressed', String(b.dataset.go === (route.tab === 'story' ? 'bookings' : route.tab)));
}
// Nothing is asked of the system while a simulation of this page runs.
const busy = () => Boolean(sims.running || sims.starting);
const loadDesk = () => (busy() || sims.settling || door.isShut() ? null : desk.load());

// ---------- the record being watched ----------

let view = { run: null, events: new Map(), ready: false, turn: 0 };
let record = null;
let state = null;
let plan = null;                      // the schedule at the chosen pace
let pace = 'slow';
let p = 0;                            // the moment of playback, in seconds of screen time
let playing = false;
let follow = null;                    // the trace that is followed alone
let stopAt = null;                    // one step forward plays up to here and pauses
let open = { kind: 'home' };          // what the panel shows: home, block or follow
const seenEnd = new Set();            // runs whose playback has reached the end: only then is the verdict told

const isLive = () => (view.run || route.run) === LIVE;
const runOf = (id) => runs.find((r) => r.run_id === id);
// Is there a verdict to tell? A numbered simulation that ended with null could not judge. An exercise never has a verdict.
const hasVerdict = (run) => Boolean(run) && (run.held !== null || Boolean(run.finished_at) && design.simulations.some((s) => s.id === run.simulation));
const simOf = (id) => [...design.simulations, ...(design.exercises || [])].find((s) => s.id === (/^sim-([A-Za-z0-9]+)-/.exec(id) || [])[1]);
const cursor = () => (plan ? arrived(plan.items, p) : 0);
// How many events of the whole record have happened at this moment, also when only one booking is followed.
function happened(n = cursor()) {
  if (!plan.items.length) return 0;
  return n ? plan.items[n - 1].e.n + 1 : follow ? plan.items[0].e.n : 0;
}

async function watch(run, { then, autoplay = true } = {}) {
  const turn = view.turn + 1;
  view = { run, events: new Map(), ready: false, loading: true, turn };
  if (route.run !== run) replace({ run, id: null, caseId: null, tab: route.tab === 'story' ? 'desk' : route.tab });
  record = recordOf([]);
  state = new State(record);
  follow = null;
  open = { kind: 'home' };
  playing = false;
  stopAt = null;
  plan = schedule(record, pace);
  p = 0;
  drawTimeline();
  draw(true);
  listRuns();
  const wanted = () => view.turn === turn;
  try {
    await patiently(async () => {
      const times = await readTimes(run);
      if (!wanted()) return;
      view.time = times;
      if (run === LIVE) {
        // What the stores hold now, for keys that were stored before the record begins.
        const stores = design.blocks.filter((b) => b.type === 'Key-Value Store');
        const [data, ...found] = await Promise.all([read('events', { limit: 500 }), ...stores.map((b) => read('key-value', { block: b.name }))]);
        if (!wanted()) return;
        const others = await readHeld(run);
        if (!wanted()) return;
        view.held = { ...Object.fromEntries(stores.map((b, i) => [b.name, heldKeys(found[i].keys, `${b.name}:${run}`, found[i].held)])), ...others,
          ...Object.fromEntries(Object.entries(times).map(([name, t]) => [name, t.schedules])) };
        view.over = Object.fromEntries(stores.map((b, i) => [b.name, found[i].more ? found[i].count : 0]));
        data.events.forEach((e) => view.events.set(e.id, e));
      }
      await more(turn);
    }, wanted);
  } catch (e) {
    if (wanted()) { view.loading = false; notice(e.message); }
    return;
  }
  if (!wanted()) return;
  view.ready = true;
  view.loading = false;
  rebuild();
  if (run === LIVE) { p = plan.end; playing = true; } else { p = 0; playing = autoplay && !calm.matches; }
  if (then) then();
  draw(true);
}

// The clock of the run and the schedules that fired in it, for each Time block. The record does not depend on it.
async function readTimes(run) {
  const clocks = design.blocks.filter((b) => b.type === 'Time');
  const found = await Promise.all(clocks.map((b) => read('time', { block: b.name, run_id: run }).catch(() => null)));
  return Object.fromEntries(clocks.map((b, i) => [b.name, found[i]]).filter(([, t]) => t));
}
// What the File Stores and Vector Databases hold now, as for the Key-Value Stores. A store that is silent counts as empty.
async function readHeld(run) {
  const blocks = design.blocks.filter((b) => b.type === 'File Store' || b.type === 'Vector Database');
  const found = await Promise.all(blocks.map((b) => (b.type === 'File Store'
    ? read('files', { block: b.name, run_id: run }).then((d) => d.held)
    : read('vectors', { block: b.name, run_id: run }).then((d) => d.ids)).catch(() => [])));
  return Object.fromEntries(blocks.map((b, i) => [b.name, found[i]]));
}

// Fetch what was written since. The last few seconds are asked for again, because programs write in turns.
async function more(turn) {
  const known = [...view.events.values()];
  const newest = known.reduce((m, e) => Math.max(m, e.at), 0);
  const old = known.filter((e) => e.at < newest - 8);
  let after = known.length && old.length === 0 ? Math.min(...known.map((e) => e.id)) - 1 : old.reduce((m, e) => Math.max(m, e.id), 0);
  let added = 0;
  for (;;) {
    const data = await read('events', { run_id: view.run, after, limit: 500 });
    if (view.turn !== turn) return 0;
    view.serverNow = data.now;
    for (const e of data.events) {
      after = Math.max(after, e.id);
      if (!view.events.has(e.id) && e.at < data.now - SETTLED) { view.events.set(e.id, e); added++; }
    }
    if (!data.more) return added;
  }
}

function rebuild() {
  const n = cursor();
  const last = n && plan.items.length ? { id: plan.items[n - 1].e.id, past: p - plan.items[n - 1].s } : null;
  record = recordOf([...view.events.values()]);
  state = new State(record, view.held);
  replan(last);
  drawTimeline();
}

// A new schedule, with the playback left at the same event.
function replan(last) {
  if (last === undefined) {
    const n = cursor();
    last = n ? { id: plan.items[n - 1].e.id, past: p - plan.items[n - 1].s } : null;
  }
  plan = schedule(record, pace, follow);
  const i = last ? plan.items.findIndex((x) => x.e.id === last.id) : -1;
  if (i < 0) { p = last ? Math.min(p, plan.end) : 0; return; }
  const next = plan.items[i + 1];
  p = plan.items[i].s + Math.max(0, last.past);
  if (next) p = Math.max(plan.items[i].s, Math.min(p, next.s - plan.pace.flight));
}

async function keepUp() {
  for (;;) {
    await sleep(isLive() ? 2 : 4);
    if (document.hidden || !view.ready || sims.running || !diagramShown()) continue;     // nothing extra is asked while a simulation runs
    const run = runOf(view.run);
    if (!isLive() && !(run && run.finished_at && (view.serverNow || 0) < run.finished_at + STILL_WRITING)) continue;
    const { turn } = view;
    try {
      if (await more(turn)) { rebuild(); draw(true); }
      if (view.turn === turn) notice('');
    } catch (e) {
      if (view.turn === turn && isLive()) notice('The system is not answering just now. This page keeps trying.');
    }
  }
}

// Health and the open list or story are read again every few seconds, as long as they can still change.
async function keepDesk() {
  for (;;) {
    await sleep(10);
    const run = runOf(route.run);
    if (!document.hidden && (route.run === LIVE || !run || Date.now() / 1000 - run.created_at < 1200)) await loadDesk();
  }
}

// An answer that never comes is no event: the desk is drawn again when what it shows has grown too old.
function watchAge() {
  let old = false;
  setInterval(() => {
    const now = Boolean(desk.health()?.stale);
    if (now !== old) { old = now; drawHealth(); draw(true); }
  }, 1000);
}

// ---------- moving through time ----------

function go(to, { play: on = false } = {}) {
  p = Math.max(0, Math.min(plan.end, to));
  playing = on;
  stopAt = null;
  draw(true);
}
const steps = () => plan.items.filter((x) => x.e.step);
function forward() {
  const next = steps().find((x) => x.s > p + 1e-6);
  if (!next) { go(plan.end); return; }
  p = Math.max(p, next.s - plan.pace.flight);       // see it arrive, then stop
  stopAt = next.s;
  playing = true;
  if (calm.matches) go(next.s);
  draw(true);
}
function backward() {
  const before = steps().filter((x) => x.s < p - 1e-6);
  go(before.length ? before[before.length - 1].s : 0);
}
function toggle() {
  if (playing) { go(p); return; }
  if (p >= plan.end - 0.01 && !isLive()) p = 0;
  playing = true;
  stopAt = null;
  draw(true);
}
function toEvent(e) {
  if (follow && follow !== e.trace_id) unfollow(false);
  const item = plan.items.find((x) => x.e.id === e.id);
  if (item) go(item.s);
}
// A phone has room for one button: it shows the speed, and a tap takes the next one.
const nextPace = (name) => { const all = Object.keys(PACES); return all[(all.indexOf(name) + 1) % all.length]; };
function setPace(name) {
  pace = name;
  replan();
  drawTimeline();
  draw(true);
}
function followTrace(trace, { fromStart = true, stay = false } = {}) {
  if (!record.traces.has(trace)) return;
  if (!stay && route.tab !== 'diagram') goTo({ tab: 'diagram', id: null });
  const at = happened();
  follow = trace;
  open = { kind: 'follow' };
  plan = schedule(record, pace, trace);
  const n = plan.items.filter((x) => x.e.n < at).length;
  p = fromStart ? 0 : n ? plan.items[n - 1].s : 0;
  playing = !calm.matches;
  stopAt = null;
  drawTimeline();
  draw(true);
}
function unfollow(redraw = true) {
  const n = cursor();
  const last = n ? { id: plan.items[n - 1].e.id, past: 0 } : null;
  follow = null;
  if (open.kind === 'follow') open = { kind: 'home' };
  replan(last);
  drawTimeline();
  if (redraw) draw(true);
}

// One story, played on the diagram. On a phone the diagram is another screen.
function playStory(run, trace) {
  const events = desk.storyOf()?.events || [];
  const show = () => {
    if (!record.traces.has(trace)) { events.forEach((e) => view.events.set(e.id, e)); rebuild(); }     // older than what is watched
    followTrace(trace, { stay: true });
  };
  if (!wide()) goTo({ tab: 'diagram', run });
  if (view.run === run && view.ready) show(); else watch(run, { then: show, autoplay: false });
}

let lastFrame = 0;
function frame(at) {
  const passed = Math.min(0.1, (at - lastFrame) / 1000);
  lastFrame = at;
  if (playing && view.ready) {
    p += passed;
    if (stopAt !== null && p >= stopAt) { p = stopAt; stopAt = null; playing = false; }
    if (p >= plan.end) { p = plan.end; if (!isLive() || follow) playing = false; }
    draw(!playing);
  }
  requestAnimationFrame(frame);
}

// ---------- the diagram ----------

let picture;
const nodes = new Map();
const lines = new Map();
const measure = document.createElement('canvas').getContext('2d');

function build() {
  const narrow = !wide();
  if (picture && picture.narrow === narrow) return;
  picture = Object.assign(layout(design.blocks, narrow), { narrow });
  const root = $('#diagram');
  root.setAttribute('viewBox', `0 0 ${picture.width} ${picture.height}`);
  nodes.clear();
  lines.clear();
  const arrows = svg('g');
  const blocks = svg('g');
  for (const [name, at] of picture.at) {
    const block = blockOf(name);
    const type = block ? block.type : 'User';
    measure.font = '650 18px system-ui, sans-serif';
    const nameWide = measure.measureText(name).width;
    measure.font = '600 15px system-ui, sans-serif';
    const wide = Math.max(nameWide, block ? measure.measureText(type).width : 0, type === 'Time' ? 150 : 60);     // under Time: a schedule
    const ring = svg('g', { class: 'ring' }, shape(type));
    const inside = svg('g', { class: 'inside' });
    const node = svg('g', { class: 'node ' + KIND[type], transform: `translate(${at.x} ${at.y})`,
      ...(block ? { tabindex: 0, role: 'button', 'aria-label': `${name}, ${type}. Open` } : {}) },
    ring, shape(type), inside, svg('g', { class: 'light', transform: `translate(${narrow ? 80 : 78} -46)` }),
    svg('text', { y: 68, class: 'name' }, name === 'User' ? 'User' : name), name === 'User' ? [] : svg('text', { y: 86, class: 'type' }, type));
    if (block) {
      node.addEventListener('click', () => openBlock(name));
      node.addEventListener('keydown', (e) => { if (e.key === 'Enter') openBlock(name); });
    }
    blocks.append(node);
    nodes.set(name, { at, type, wide, node, ring, inside, drawn: '' });
  }
  for (const a of picture.arrows) {
    const [x1, y1, x2, y2] = ends(a.from, a.to);
    const long = Math.hypot(x2 - x1, y2 - y1);
    const [ux, uy] = [(x2 - x1) / long, (y2 - y1) / long];
    const tip = `M${x2},${y2} L${x2 - ux * 13 - uy * 6},${y2 - uy * 13 + ux * 6} L${x2 - ux * 13 + uy * 6},${y2 - uy * 13 - ux * 6} Z`;
    const line = svg('g', { class: 'arrow' }, svg('path', { d: `M${x1},${y1} L${x2 - ux * 9},${y2 - uy * 9}` }), svg('path', { d: tip, class: 'tip' }));
    arrows.append(line);
    lines.set(a.from + '>' + a.to, line);
  }
  root.replaceChildren(arrows, blocks, svg('g', { id: 'dots' }));
  dots.clear();
  drawHealth();
}

// A light on each block: the same as its line in the support desk.
const SIGN = { green: 'M-5,0.500 L-1.500,4 L5.500,-4', amber: 'M0,-6 V1.500 M0,5.500 V5.600', red: 'M-4.500,-4.500 L4.500,4.500 M4.500,-4.500 L-4.500,4.500',
  unknown: 'M-3,-3.500 A3,3 0 1 1 0,0 V1.500 M0,5.500 V5.600' };
function drawHealth() {
  const found = desk.health();
  for (const [name, node] of nodes) {
    const one = found && found.blocks.find((b) => b.block === name);
    const place = node.node.querySelector('.light');
    place.setAttribute('class', `light ${one ? one.colour : ''}`);
    place.replaceChildren(...(one ? [svg('circle', { r: 12 }), svg('path', { d: SIGN[one.colour] }), svg('title', {}, `${one.says} ${one.why || ''}`)] : []));
    if (one) node.node.setAttribute('aria-label', `${name}, ${node.type}. ${one.says} Open`);
  }
}

function ends(from, to) {
  const a = nodes.get(from);
  const b = nodes.get(to);
  const long = Math.hypot(b.at.x - a.at.x, b.at.y - a.at.y);
  const [ux, uy] = [(b.at.x - a.at.x) / long, (b.at.y - a.at.y) / long];
  const one = edgeOf(a.type, ux, uy, a.wide) + 4;
  const two = edgeOf(b.type, -ux, -uy, b.wide) + 5;
  return [a.at.x + ux * one, a.at.y + uy * one, b.at.x - ux * two, b.at.y - uy * two];
}

const words = (y, text, name = 'words') => svg('text', { y, class: name }, text);
const bigText = (y, text) => svg('text', { y, class: 'big' }, String(text));

// A label longer than usual is pressed into its box.
const squeezed = (text, room) => (text.length > 4 ? { textLength: room, lengthAdjust: 'spacingAndGlyphs' } : {});

// What a block holds at this moment, drawn inside its shape.
function insideOf(block) {
  const b = state.of[block.name];
  switch (block.type) {
    case 'Service': return [bigText(4, state.inFlight(block.name).length), words(26, 'in flight')];   // listeners: on the arrow
    case 'Queue': {
      const n = b.line.length;
      const mine = follow && b.line.findIndex((e) => e.trace_id === follow);
      return [svg('text', { y: -14, class: 'big' }, String(n), svg('tspan', { class: 'words', dx: 7 }, 'waiting')),
        b.line.slice(0, 30).map((e, i) => svg('circle', { cx: -67 + (i % 15) * 9.57, cy: i < 15 ? 10 : 34, r: 4, class: i === mine ? 'waiting mine' : 'waiting' })),
        n > 30 ? svg('text', { x: 78, y: 60, class: 'words end' }, `+${n - 30}`) : []];
    }
    case 'Worker': {
      const copies = record.copies.get(block.name);
      const { waiting, again } = state.waitingJobs(block.name);
      const fromQueue = (block.talks_to || []).some((t) => blockOf(t)?.type === 'Queue');
      const left = !fromQueue && waiting + again ? `${waiting + again} waiting` : '';
      if (copies.length > 4 || !copies.length) return [bigText(4, b.busy.size), words(26, copies.length ? `of ${copies.length} busy` : 'busy')];
      const gap = picture.narrow ? 46 : 34;
      const half = picture.narrow ? 21 : 15;
      return [copies.map((c, i) => {
        const job = b.busy.get(c);
        const x = (i - (copies.length - 1) / 2) * gap;
        return svg('g', { class: job ? (job.trace_id === follow ? 'copy busy mine' : 'copy busy') : 'copy', transform: `translate(${x} -22)` },
          svg('rect', { x: -half, y: -13, width: half * 2, height: 26, rx: 5 }), job ? svg('text', { y: 4.5, ...squeezed(job.short, half * 2 - 4) }, job.short) : []);
      }), words(13, `${b.busy.size} of ${copies.length} busy`), left ? words(33, left, 'words strong') : []];
    }
    case 'Relational Database': return [bigText(7, b.writes), words(24, 'rows written'), b.refused ? words(42, `${b.refused} refused`, 'words wrong') : []];
    case 'Key-Value Store': return [bigText(5, heldShown(b.keys, view.over?.[block.name])), words(24, 'keys held')];
    case 'File Store': {
      const bytes = heldBytes(b);
      return [bigText(0, b.keys.size), words(20, b.keys.size === 1 ? 'file' : 'files'), bytes ? words(39, size(bytes)) : []];
    }
    case 'Vector Database': return [svg('g', { transform: 'translate(-12 12)' }, bigText(-6, b.keys.size), words(12, b.keys.size === 1 ? 'item' : 'items'),
      words(31, plural(b.searches.length, 'search', 'searches')))];
    case 'Time': return timeShows(b).map((t) => words(t.y, t.text, t.name));
    case 'External Service': return [bigText(4, b.asked - b.failed), words(20, 'answered'), b.failed ? words(37, `${b.failed} failed`, 'words wrong') : []];
    default: return [];
  }
}

const heldBytes = (b) => [...b.keys.values()].reduce((sum, f) => sum + (f?.bytes || 0), 0);
// The console opens text and images. Other kinds are only listed.
const opens = (kind) => /^(text|image)\/|^application\/json$/.test(kind || '');
const fileLink = (block, path, kind) => (opens(kind) && door.isOwner() ? button(path, () => openFile(block, path, kind)) : path);
// Shown here and not in a tab of its own: a tab can send no key, and what is in a file must never run as a page.
async function openFile(block, path, kind) {
  const mine = open;
  closeFile(mine);
  const file = mine.file = { path, inside: el('p.fine', 'Reading…') };
  draw(true);
  try {
    const data = await request(`/observe/files/one?${new URLSearchParams({ block, run_id: view.run, path })}`, null, 30000, { as: 'blob' });
    if (kind.startsWith('image/')) {
      file.url = URL.createObjectURL(data);
      file.inside = el('img', { src: file.url, alt: path });
    } else file.inside = el('pre', (await data.text()).slice(0, 100000));
  } catch (e) { file.inside = el('p.wrong', e.message); }
  if (open === mine && mine.file === file) draw(true); else if (file.url) URL.revokeObjectURL(file.url);
}
function closeFile(mine) {
  if (mine.file?.url) URL.revokeObjectURL(mine.file.url);
  mine.file = null;
}
const searchTable = (rows) => table(['Looked for', 'Found', 'Nearest', 'Distance'],
  rows.map((r) => [r.asked || '–', r.found, r.nearest, r.distance === undefined || r.distance === null ? null : Number(r.distance).toFixed(3)]));
const clockNote = (t) => (t && Math.abs(t.moved_seconds) >= 60 ? el('p', el('b', `The run’s clock is ${span(t.moved_seconds)} ${t.moved_seconds > 0 ? 'ahead of' : 'behind'} the real one.`),
  ` When this was read it showed ${moment(t.now)}.`) : null);

const dots = new Map();          // event -> the drawn dot

function placeDot(item, x, y, seen) {
  let dot = dots.get(item.e.id);
  if (!dot) {
    const { e } = item;
    const wide_ = e.short ? Math.max(24, 11 + e.short.length * (picture.narrow ? 10 : 8)) : 12;
    const high = e.short ? (picture.narrow ? 27 : 24) : 12;
    dot = svg('g', { class: `dot${e.bad ? ' bad' : ''}${e.short ? '' : ' plain'}` },
      e.short ? svg('rect', { x: -24, y: -24, width: 48, height: 48, fill: 'transparent', stroke: 'none' }) : [],
      svg('rect', { x: -wide_ / 2, y: -high / 2, width: wide_, height: high, rx: high / 2, class: 'body' }),
      e.short ? svg('text', { y: 4.7 }, e.short) : []);
    if (e.trace_id && !follow) dot.addEventListener('pointerdown', (event) => { event.preventDefault(); followTrace(e.trace_id, { fromStart: false }); });
    dots.set(e.id, dot);
    $('#dots').append(dot);
  }
  dot.setAttribute('transform', `translate(${x.toFixed(1)} ${y.toFixed(1)})`);
  dot.style.opacity = seen;
}

function drawDots(n) {
  const { flight } = plan.pace;
  const LINGER = Math.min(0.3, flight * 0.4);
  const wanted = new Set();
  const lit = new Map();
  const rings = new Map();
  let first = n;
  while (first > 0 && plan.items[first - 1].s > p - 0.7) first--;
  let rest = null;             // the followed booking never leaves the screen: it rests where it last arrived
  if (follow) for (let i = n - 1; i >= 0; i--) if (plan.items[i].e.moves) { rest = i; break; }
  if (rest !== null && rest < first) first = rest;
  for (let i = first; i < plan.items.length; i++) {
    const item = plan.items[i];
    const { e, s } = item;
    if (s - flight > p) { if (s - flight - p > 3) break; continue; }
    if (!e.step || !e.to) continue;
    const since = p - s;
    if (since >= 0 && since < 0.7) {
      const at = e.back ? e.from : e.to;
      const strong = 1 - since / 0.7;
      if (!rings.has(at) || e.bad) rings.set(at, { strong, bad: e.bad });
    }
    if (!e.moves) continue;
    const flying = plan.items[i + 1] ? n > i : false;
    const resting = i === rest && !plan.items.slice(n, n + 6).some((x) => x.e.moves && x.s - flight < p);
    if (since > LINGER && !resting) continue;
    const [x1, y1, x2, y2] = e.back ? ends(e.from, e.to).reverse().reduce((r, v, k) => { r[[1, 0, 3, 2][k]] = v; return r; }, []) : ends(e.from, e.to);
    const part = Math.max(0, Math.min(1, since / flight + 1));
    const smooth = follow ? part * part * (3 - 2 * part) : part;      // a crowd moves evenly, or it bunches up at both ends
    const long = Math.hypot(x2 - x1, y2 - y1) || 1;
    const two = e.back || e.action === 'put back';          // both ways on one arrow: each keeps to its own side
    const [ox, oy] = two ? [-(y2 - y1) / long * 10, (x2 - x1) / long * 10] : [0, 0];
    placeDot(item, x1 + (x2 - x1) * smooth + ox, y1 + (y2 - y1) * smooth + oy, since > 0 && !resting ? 1 - since / LINGER : 1);
    wanted.add(e.id);
    if (since <= 0.05 || flying === false) lit.set(e.from + '>' + e.to, e.bad || lit.get(e.from + '>' + e.to));
  }
  for (const [id, dot] of dots) if (!wanted.has(id)) { dot.remove(); dots.delete(id); }
  for (const [key, line] of lines) {
    line.classList.toggle('lit', lit.has(key));
    line.classList.toggle('bad', lit.get(key) === true);
  }
  for (const [name, node] of nodes) {
    const ring = rings.get(name);
    node.ring.style.opacity = ring ? ring.strong : 0;
    node.ring.classList.toggle('bad', Boolean(ring && ring.bad));
  }
}

// ---------- kinds of work ----------

// The blocks and arrows of one kind's path. Work a schedule starts has no path written down: it is what its pieces
// have touched so far, and where its schedule begins.
function pathOf(kind) {
  const blocks = new Set();
  const arrows = new Set();
  const arrow = (a, b) => {
    for (const [from, to] of [[a, b], [b, a]]) {
      if (!lines.has(`${from}>${to}`)) continue;
      arrows.add(`${from}>${to}`);
      blocks.add(from).add(to);
      return;
    }
  };
  for (const step of kind.path) {
    blocks.add(step.block);
    if (nodes.has(step.actor)) { blocks.add(step.actor); arrow(step.actor, step.block); }
    if (lines.has(`User>${step.actor}`)) arrow('User', step.actor);
  }
  if (!kind.path.length) {
    for (const [trace, events] of record.traces) {
      if (record.kindOfTrace.get(trace).name !== kind.name) continue;
      for (const e of events) if (e.moves) arrow(e.from, e.to);
    }
    for (const b of design.blocks.filter((x) => x.type === 'Time')) {
      for (const s of (b.schedules || []).filter((x) => kind.timed(`${(x.message || '{name}-{due}').replaceAll('{name}', x.name).replace('{due}', '2000-01-01')}`))) arrow(b.name, s.put_on || s.worker);
    }
  }
  return { blocks, arrows };
}

// The row above the diagram. Picking a kind shows its path, and lists its pieces.
function drawKinds() {
  const row = $('#kinds');
  row.hidden = !kinds.multi;
  if (row.hidden) return;
  const pick = (text, name) => el('button.chip', { type: 'button', 'aria-pressed': String((picked()?.name || null) === name),
    onclick: () => { if (follow) unfollow(false); open = { kind: 'home' }; goTo({ kind: name }); } }, text);
  const now = JSON.stringify([picked()?.name, follow]);
  if (row.dataset.is === now) return;          // not replaced while a finger is on it
  row.dataset.is = now;
  row.replaceChildren(pick('All', null), ...kinds.all.map((k) => pick(cap(k.many), k.name)));
}

// ---------- drawing the moment ----------

let drawnAt = -1;
let drawnQuiet = false;
let sentenceAt = 0;
let sentenceFrom = 0;
let panelAt = 0;

function draw(everything = false) {
  if (!picture || !record || !diagramShown()) {
    if (everything) drawPanel();
    return;
  }
  const n = cursor();
  const seq = happened(n);
  if (!isLive() && view.ready && !follow && p >= plan.end - 0.01 && !seenEnd.has(view.run)) reachedEnd();
  const gap = plan.gaps.find((g) => p > g.from && p < g.to);
  const quiet = Boolean(gap) || (!follow && p >= plan.end - 0.01);
  const moved = seq !== drawnAt;
  if (moved || quiet !== drawnQuiet || everything) {
    state.to(seq, quiet);
    drawnAt = seq;
    drawnQuiet = quiet;
    for (const [name, node] of nodes) {
      const block = blockOf(name);
      if (!block) continue;
      const fresh = svg('g', { class: 'inside' }, insideOf(block));
      const text = fresh.innerHTML;
      if (text !== node.drawn) { node.drawn = text; node.inside.replaceWith(fresh); node.inside = fresh; }
    }
  }
  if (everything) {
    const kind = follow ? record.kindOfTrace.get(follow) : picked();
    const path = kinds.multi && kind ? pathOf(kind) : null;
    const touched = follow ? new Set([...record.traces.get(follow).flatMap((e) => [e.from, e.to]), ...(path?.blocks || [])]) : path?.blocks;
    const used = follow ? new Set([...record.traces.get(follow).filter((e) => e.moves).map((e) => e.from + '>' + e.to), ...(path?.arrows || [])]) : path?.arrows;
    drawKinds();
    for (const [key, line] of lines) line.classList.toggle('path', Boolean(path?.arrows.has(key)));
    for (const [name, node] of nodes) {
      node.node.classList.toggle('faded', Boolean(touched && !touched.has(name)));
      node.node.classList.toggle('chosen', open.kind === 'block' && open.name === name);
    }
    for (const [key, line] of lines) line.classList.toggle('faded', Boolean(used && !used.has(key)));
    drawControls();
  }
  if (moved || everything) drawHeld();
  drawDots(n);
  if (follow && moved && playing && !wide()) keepInSight(n);
  drawSentence(n, everything);
  $('#gap').hidden = !gap;
  if (gap) $('#gap').textContent = `${duration(gap.seconds)} ${/^1 /.test(duration(gap.seconds)) ? 'passes' : 'pass'}`;
  const part = plan.items.length ? p / plan.end : 0;
  $('#head').style.left = `${(part * 100).toFixed(3)}%`;
  const now = performance.now();
  if (everything || (follow && moved) || now - panelAt > 300) { panelAt = now; drawPanel(); }
}

// The arrow from a Service to the User, held open while pages listen, with how many.
function drawHeld() {
  const last = record.list[state.n - 1];
  const at = isLive() && p >= plan.end - 0.01 ? Date.now() / 1000 : last ? last.when : 0;
  for (const [name, node] of nodes) {
    if (node.type !== 'Service') continue;
    const line = lines.get(`User>${name}`);
    if (!line) continue;
    const n = state.listeners(name, at);
    line.classList.toggle('held', n > 0);
    line.querySelector('text')?.remove();
    if (!n) continue;
    const [x1, y1, x2, y2] = ends('User', name);
    line.append(svg('text', { x: (x1 + x2) / 2, y: (y1 + y2) / 2 - 8 }, `${n} listening`));
  }
}

// On a phone the drawing is taller than the screen: it moves along with the one that is followed.
function keepInSight(n) {
  const e = n && plan.items[n - 1].e;
  const node = e && nodes.get(e.back ? e.from : e.to);
  if (!node) return;
  const box = node.node.getBoundingClientRect();
  const low = $('#bar').getBoundingClientRect().top;
  if (box.top < 0 || box.bottom > low) window.scrollBy({ top: (box.top + box.bottom) / 2 - low / 2, behavior: 'smooth' });
}

const startOf = () => (follow ? record.traces.get(follow)[0].when : record.list.length ? record.list[0].when : 0);

function drawSentence(n, everything) {
  const now = performance.now();
  const box = $('#sentence');
  const item = n ? plan.items[n - 1] : null;
  $('#clock').textContent = !item ? '' : isLive() ? clock(item.e.when) : `${(item.e.when - startOf()).toFixed(2)} s into the ${follow ? wordsOf(follow).one : 'run'}`;
  let text = '';
  let bad = false;
  const run = runOf(view.run);
  const atEnd = !isLive() && view.ready && !follow && p >= plan.end - 0.01 && !route.caseId;      // a case has an answer, not a verdict
  $('#now').classList.toggle('verdict', atEnd && hasVerdict(run));
  if (!view.ready) {
    text = sims.running && sims.running.runId === view.run
      ? 'Running now against the real system. It can be played back here, slowly, as soon as it ends.'
      : 'Reading the record…';
  } else if (atEnd && hasVerdict(run)) {
    if (box.dataset.is !== 'verdict' + view.run) {
      box.dataset.is = 'verdict' + view.run;
      box.replaceChildren(verdict(run.held), ` ${run.numbers}`);
      $('#proof').replaceChildren('See for yourself: ', ...proofLinks(run.run_id));
    }
    return;
  } else if (!plan.items.length) {
    text = isLive() ? `This is the live system. Nothing has happened in ${theLast(design.keep_hours)}. Press a simulation to see it get busy.` : 'Nothing is recorded for this simulation.';
  } else if (isLive() && !follow && p >= plan.end - 0.01 && playing) {
    const last = [...record.list].reverse().find((e) => e.trace_id);
    text = `This is the live system, a few seconds behind. ${last ? `The last ${kinds.words(last.kind).one} moved ${ago(last.when)}.` : 'It is quiet.'} New ${work.many} appear here by themselves.`;
  } else if (n === 0) {
    text = follow ? `${cap(wordsOf(follow).one)} ${workOf(follow)} begins.` : `The beginning. ${runTitle()}`;
  } else {
    // While it plays, a sentence stays long enough to be read, and the most telling event since the last one is told.
    if (!everything && playing && !follow && now - sentenceAt < (plan.pace.beat ? 500 : 1100) && n >= sentenceFrom) return;
    const since = plan.items.slice(Math.min(sentenceFrom, n - 1), n).filter((x) => x.e.step);
    const chosen = (playing && !everything && !follow && (since.find((x) => x.e.bad) || [...since].reverse().find((x) => x.e.block_type === 'Queue'))) || [...plan.items.slice(0, n)].reverse().find((x) => x.e.step);
    if (!chosen) return;
    const burst = playing && !follow && record.marks.find((m) => m.kind === 'burst' && chosen.e.n >= m.e.n && chosen.e.n <= m.last);
    text = burst ? `${burst.count} ${work.many} land almost together` : sentenceOf(chosen.e, playing && !everything && !follow);
    bad = !burst && chosen.e.bad;
    sentenceAt = now;
    sentenceFrom = n;
  }
  if (box.dataset.is !== text) {
    box.dataset.is = text;
    box.textContent = text;
    $('#proof').replaceChildren();
  }
  box.classList.toggle('wrong', bad);
}

let counted = null;
function lineAfter(e) {               // worked out once for each record: how long each Queue was after each event
  if (!counted || counted.record !== record) {
    counted = { record, left: new Map() };
    const walk = new State(record);
    record.list.forEach((x, i) => { walk.to(i + 1); if (x.block_type === 'Queue' && walk.of[x.block]) counted.left.set(x.id, walk.of[x.block].line.length); });
  }
  return counted.left.get(e.id);
}
// The number in the words is the number in the picture.
function sentenceOf(e, moving = false) {
  const { one } = kinds.words(e.kind);
  if (moving) return say(e, one, null);       // a number in the words would fall behind the picture
  let left = e.detail.waiting;
  if (e.block_type === 'Queue' && state.of[e.block]) {
    left = lineAfter(e);
  }
  return say(e, one, left);
}
function runTitle(run = view.run) {
  const sim = simOf(run);
  return sim ? `${sim.title}.` : '';
}

function drawControls() {
  const button = $('#play');
  const label = playing && !(isLive() && !follow && p >= plan.end - 0.01) ? 'Pause' : isLive() && !follow ? (playing ? 'Live' : 'Play') : p >= plan.end - 0.01 && plan.items.length ? 'Play again' : 'Play';
  if (button.textContent !== label) button.textContent = label;
  button.classList.toggle('is-live', label === 'Live');
  for (const b of ['start', 'back', 'play', 'next']) $('#' + b).disabled = !plan.items.length;
  for (const b of $('#paces').children) b.setAttribute('aria-pressed', String(b.dataset.pace === pace));
  $('#line').setAttribute('aria-valuemax', plan.items.length);
  $('#line').setAttribute('aria-valuenow', cursor());
}

const JUMPS = { burst: (m) => `${m.count} land together`, busiest: (m) => `Longest line: ${m.count}`, refused: () => 'First refusal', failed: () => 'First failure', retry: () => 'First retry' };

// The marks: what happened where, and the length of the line behind them.
function drawTimeline() {
  const root = $('#marks');
  const wide = 1000;
  root.setAttribute('viewBox', `0 0 ${wide} 44`);
  const x = (s) => (s / plan.end * wide).toFixed(1);
  const inside = [];
  const queue = design.blocks.find((b) => b.type === 'Queue');
  const sAt = new Map(plan.items.map((i) => [i.e.id, i.s]));
  const jumps = [];
  if (queue && !follow && record.list.length) {
    let d = 'M0,44';
    let n = 0;
    let top = 0;
    let peak = null;
    const levels = [];
    const walk = new State(record);
    plan.items.forEach((item, i) => {
      walk.to(i + 1);
      const now = walk.of[queue.name].line.length;
      if (now !== n) { levels.push([item.s, n], [item.s, now]); n = now; }
      if (now > top) { top = now; peak = item.e; }
    });
    if (top > 2) {
      for (const [s, v] of levels) d += ` L${x(s)},${(44 - v / top * 34).toFixed(1)}`;
      inside.push(svg('path', { d: d + ` L${wide},44 Z`, class: 'crowd' }));
      jumps.push({ kind: 'busiest', e: peak, count: top });
    }
  }
  for (const g of plan.gaps) inside.push(svg('rect', { x: x(g.from), y: 0, width: Math.max(1, x(g.to) - x(g.from)), height: 44, class: 'quiet' }));
  const marks = record.marks.filter((m) => sAt.has(m.e.id) && !(follow && m.kind === 'burst'));
  for (const m of [...marks].sort((a, b) => (a.kind === 'retry' ? 0 : 1) - (b.kind === 'retry' ? 0 : 1))) {
    inside.push(svg('path', { d: `M${x(sAt.get(m.e.id))},${{ retry: 30, refused: 16, failed: 16, burst: 0 }[m.kind]} V44`, class: 'mark ' + m.kind }));
  }
  root.replaceChildren(...inside);
  for (const kind of ['burst', 'refused', 'failed', 'retry']) {
    const m = marks.find((one) => one.kind === kind);
    if (m) jumps.push(m);
  }
  jumps.sort((a, b) => a.e.n - b.e.n);
  $('#jumps').replaceChildren(...jumps.map((m) => el('button.jump', { type: 'button', onclick: () => toEvent(m.e) }, el('i.' + m.kind), JUMPS[m.kind](m))));
}

// ---------- links to the proof ----------

// link: { label, trace } or { label, block, table?, moment? }. moment: "first", "last", "end", "busiest", "failed" or an action.
function momentOf(link) {
  const mine = record.list.filter((e) => e.block === link.block && e.step && (!link.table || e.detail.table === link.table));
  const moment = link.moment || 'first';
  if (moment === 'end') return null;
  if (moment === 'last') return mine[mine.length - 1];
  if (moment === 'failed') return mine.find((e) => e.bad);
  if (moment === 'busiest') {
    const walk = new State(record);
    let top = 0;
    let best = mine[0];
    record.list.forEach((e, i) => {
      const b = walk.to(i + 1).of[link.block];
      const now = blockOf(link.block).type === 'Queue' ? b.line.length : b.busy.size || walk.inFlight(link.block).length;
      if (now > top) { top = now; best = e; }
    });
    return best;
  }
  return mine.find((e) => e.action === moment) || (moment === 'first' ? mine[0] : undefined);
}
function openProof(link, run) {
  cancelNext();
  const show = () => {
    if (follow) unfollow(false);
    if (link.trace) { followTrace(`${run}~${link.trace}`); return; }
    const e = momentOf(link);
    openBlock(link.block, link.table);
    if (e) toEvent(e); else go(plan.end);
  };
  if (view.run === run && view.ready) show(); else watch(run, { then: show, autoplay: false });
}
const proofLinks = (run) => (simOf(run)?.evidence || []).map((link) => el('button.link', { type: 'button', onclick: () => openProof(link, run) }, link.label));

// ---------- simulations ----------

const sims = { running: null, next: [], message: '', lines: [] };

async function call(path, body, { retry = true, timeout = 90000 } = {}) {
  for (let attempt = 1; ; attempt++) {
    try {
      return await request(path, body, timeout);
    } catch (e) {
      if ((e.status >= 400 && e.status < 500) || !retry || attempt >= 4) throw e;
      await sleep(attempt);
    }
  }
}
async function wake() {
  const end = Date.now() + 240000;
  for (;;) {
    let awake = false;          // it answered, but not all is well: that is not being asleep
    try {
      const health = await request('/health', null, 30000);
      if (health.ok && Object.values(health).every(Boolean)) return;
      awake = true;
    } catch (e) { awake = !e.neverAnswered; }
    sims.message = awake ? 'A part of the system is not answering yet. This page keeps trying.' : 'Waking the system. This can take about a minute.';
    draw(true);
    if (Date.now() > end) throw new Error('the system did not wake up');
    await sleep(3);
  }
}

let waitingToPlay = [];           // simulations of this start that have ended and were not played back yet
async function simulate(ids, caseId = null) {
  if (sims.running || sims.starting) return;
  cancelNext();
  waitingToPlay = [];
  Object.assign(sims, { starting: true, message: 'Starting…', lines: [], next: [] });
  open = { kind: 'home' };
  sims.caseId = caseId;
  draw(true);
  if (!wide()) window.scrollTo(0, 0);
  try {
    await wake();
    const started = await request('/observe/runs', { simulations: ids });
    keepKeys(started);
    keepVerdicts(Object.fromEntries(ids.map((id) => [id, undefined])));
    sims.message = '';
    sims.next = started.runs.map((r) => r.simulation);
    let first = true;
    for (const { simulation: id, run_id: runId } of started.runs) {
      sims.next.shift();
      sims.running = { id, runId };
      sims.lines = [];
      if (first) {          // an empty diagram, waiting for the record
        view = { run: runId, events: new Map(), ready: false, turn: view.turn + 1 };
        record = recordOf([]);
        state = new State(record);
        follow = null;
        plan = schedule(record, pace);
        p = 0;
        playing = false;
        open = { kind: 'home' };
        history.pushState({ y: 0 }, '', address({ ...route, run: runId }));
        desk.begin();
        replace({ run: runId, id: null, caseId, only: null, page: 1, tab: caseId ? 'desk' : 'diagram' });
        if (diagramShown()) build();
        drawTimeline();
        drawHealth();
      }
      listRuns();
      draw(true);
      const tell = (text) => { sims.lines.push(text); draw(true); };
      let result;
      try {
        result = await window.SIMULATIONS[id]({ runId, call, say: tell, sleep });
      } catch (e) {
        const exercise = !design.simulations.some((s) => s.id === id);
        result = { held: exercise ? null : false, numbers: e.message };
        if (exercise) sims.message = cap(e.message);
      }
      const now = Date.now() / 1000;
      if (!caseId) keepVerdicts({ [id]: result.held });          // a case has an answer, not a verdict
      runs.unshift({ run_id: runId, simulation: id, created_at: now, finished_at: now, held: result.held, numbers: result.numbers });
      await call(`/observe/runs/${runId}/result`, { key: started.key, ...result }).catch((e) => tell(`could not save the result: ${e.message}`));
      if (first) { first = false; sims.settling = runId; settleAndWatch(runId); } else waitingToPlay.push(runId);
    }
  } catch (e) {
    sims.message = e.message;
  }
  Object.assign(sims, { running: null, starting: false, next: [] });
  loadRuns().catch(() => {});
  loadDesk();
  draw(true);
}
async function settleAndWatch(runId) {
  await sleep(SETTLED + 1);          // let the programs write their last events
  sims.settling = null;
  if (route.run !== runId) return;
  if (diagramShown()) watch(runId, { autoplay: !route.caseId });
  loadDesk();
  draw(true);
}

let nextTimer = null;
function cancelNext() {
  clearTimeout(nextTimer);
  nextTimer = null;
}
function reachedEnd() {
  const run = runOf(view.run);
  if (!hasVerdict(run)) return;
  seenEnd.add(view.run);
  if (waitingToPlay.length) nextTimer = setTimeout(playNext, 9000);
}
function playNext() {
  cancelNext();
  const id = waitingToPlay.shift();
  if (id) goTo({ tab: 'diagram', run: id, id: null, caseId: null });
}

// Laptop mode: a banner that says so, and opens to what a laptop cannot show.
function showLaptop(laptop) {
  $('#laptop ul').replaceChildren(...laptop.cannot.map((line) => el('li', line)));
  $('#laptop').hidden = false;
  document.body.classList.add('laptop');
}

async function loadRuns() {
  const data = await read('runs');
  limits = data.limits;
  door.learn(data.you);
  if (data.laptop) showLaptop(data.laptop);
  const mine = new Map(runs.map((r) => [r.run_id, r]));
  runs = data.runs.map((r) => ({ ...r, ...(!r.finished_at && mine.has(r.run_id) ? mine.get(r.run_id) : {}) }));
  listRuns();
}
function listRuns() {
  const pick = $('#watching');
  if (document.activeElement === pick) return;
  const option = (r) => {
    const s = simOf(r.run_id);
    return el('option', { value: r.run_id }, `${s ? s.title : r.simulation} · ${ago(r.created_at)}`);
  };
  const listed = runs.some((r) => r.run_id === route.run && r.finished_at) || route.run === LIVE;
  pick.replaceChildren(el('option', { value: LIVE }, 'The live system'),
    listed ? '' : el('option', { value: route.run }, `${runTitle(route.run)}${busy() ? ' Running' : ''}`),
    el('optgroup', { label: 'Recent simulations' }, runs.filter((r) => r.finished_at).map(option)));
  pick.value = route.run;
}

// ---------- the panel: simulations, one block, or one booking ----------

let cameFrom = null;              // the screen a block was opened from, to go back to
function openBlock(name, table) {
  if (route.tab !== 'diagram') {
    cameFrom = { tab: route.tab, id: route.id };
    goTo({ tab: 'diagram' });
  }
  open = { kind: 'block', name, table };
  panel.scrollTop = 0;
  draw(true);
  if (!wide()) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
}
const closing = () => el('button.close', { type: 'button', onclick: () => {
  if (follow) unfollow(false);
  open = { kind: 'home' };
  if (cameFrom) goTo(cameFrom);
  cameFrom = null;
  draw(true);
} }, cameFrom ? '← Back' : '← Simulations');

const acted = {};
async function act(action) {
  if (!window.confirm(`${action.title}? ${action.about}`)) return;
  acted[action.path] = 'Working…';
  draw(true);
  try { acted[action.path] = (await request(action.path, {})).message || 'Done.'; } catch (e) { acted[action.path] = e.message; }
  draw(true);
}

const button = (text, onclick) => el('button.link', { type: 'button', onclick }, text);

// Every verdict in one line at the top, so that all are on screen however long the words under them are.
function tally() {
  const known = design.simulations.map((s, i) => ({ s, n: i + 1 })).filter(({ s }) => verdicts[s.id] !== undefined);
  if (known.length < 2) return null;
  return el('p.tally', { 'aria-label': 'Verdicts' }, known.map(({ s, n }) =>
    el('span', { title: s.title }, `${n} `, verdict(verdicts[s.id]))));
}

function home() {
  const working = busy() || !door.mayStart();
  const here = simOf(view.run);
  return [
    el('div.top', el('h2', 'Put it to work'), el('button.primary', { type: 'button', disabled: working ? '' : null, onclick: () => simulate(design.simulations.map((s) => s.id)) }, 'Run all')),
    door.mayStart() ? null : el('p.fine', 'Only the owner can start a simulation here, with the owner’s key.'),
    sims.message ? el('p.message', { role: 'status' }, sims.message) : null,
    tally(),
    design.simulations.map((s) => {
      const now = here === s && !isLive();
      const run = now && runOf(view.run);
      const requirement = design.requirements.find((r) => r.id === s.requirement);
      let note = null;
      if (sims.running?.id === s.id) note = el('p.running', 'Running… ', el('span', sims.lines[sims.lines.length - 1] || ''));
      else if (sims.next.includes(s.id)) note = el('p.running', 'Next in line.');
      else if (now && route.caseId) note = el('p.running', 'This run belongs to the case you took. ', button('Back to the case', () => goTo({ tab: 'desk' })));
      else if (now && hasVerdict(run)) {
        note = seenEnd.has(view.run)
          ? el('div.proof', el('p', verdict(run.held), ' ', run.numbers), proofLinks(view.run))
          : el('p.running', 'Playing back. The numbers and proof come at the end.');
      }
      const clocked = now && desk.health()?.clock;
      return el(now ? 'section.sim.here' : 'section.sim',
        el('button.run', { type: 'button', disabled: working ? '' : null, onclick: () => simulate([s.id]) }, el('i', '▶'), el('span', s.title),
          verdicts[s.id] !== undefined ? verdict(verdicts[s.id]) : null), el('p.ask', { title: requirement.text }, requirement.text), clocked ? el('p.fine', clocked) : null, note);
    }),
    waitingToPlay.length && !isLive() ? el('button.wide', { type: 'button', onclick: playNext },
      `Watch the next one: ${simOf(waitingToPlay[0]).title}`) : null,
    follow ? null : pickOne(),
    isLive() ? (design.actions || []).map((a) => el('div.action', el('button', { type: 'button', onclick: () => act(a) }, a.title),
      acted[a.path] ? el('p', { role: 'status' }, acted[a.path]) : null)) : null,
    limits ? el('p.fine', `Each person can start ${limits.per_person_per_hour} an hour. “Run all” is one start.`) : null,
  ];
}

// A short list: the ones something went wrong with first, because they are the most telling.
function chipsOf(traces) {
  const all = traces.map(([id, list]) => ({ id, wrong: list.filter((e) => e.bad && e.step).length }));
  const shown = isLive() ? all.reverse().slice(0, 12) : all.sort((a, b) => workOf(a.id).localeCompare(workOf(b.id), undefined, { numeric: true })).slice(0, 40);
  return [el('div.chips', shown.map((t) => el(t.wrong ? 'button.chip.red' : 'button.chip',
    { type: 'button', title: `${workOf(t.id)}${t.wrong ? `, ${plural(t.wrong, 'refusal or failure', 'refusals or failures')} on its way` : ''}`, onclick: () => followTrace(t.id) }, labelOf(t.id)))),
  shown.some((t) => t.wrong)];
}
function pickOne() {
  if (!record || record.traces.size < 2) return null;
  const traces = [...record.traces.entries()];
  const groups = (kinds.multi ? (picked() ? [picked()] : [...kinds.all, kinds.nothing]) : [null])
    .map((k) => [k, k ? traces.filter(([id]) => record.kindOfTrace.get(id).name === k.name) : traces]).filter(([, found]) => found.length);
  if (!groups.length) return null;
  const made = groups.map(([k, found]) => [k, ...chipsOf(found)]);
  return el('div.follow', made.map(([k, chips]) => [el('h2', `Follow one ${k ? k.one : work.one}`), chips]),
    made.some(([, , wrong]) => wrong) ? el('p.fine', 'Red outline: something went wrong on its way.') : null);
}

function followPanel() {
  const list = record.traces.get(follow).filter((e) => e.step);
  const n = cursor();
  const at = n ? plan.items[n - 1].e.n : -1;
  const first = list[0].when;
  const last = list[list.length - 1];
  const current = [...list].reverse().find((e) => e.n <= at);
  let before = null;
  return [closing(), el('h2', `${cap(wordsOf(follow).one)} ${workOf(follow)}`),
    el('p.fine', `${plural(list.length, 'step')} in ${duration(last.when - first)}.`),
    el('button.primary', { type: 'button', onclick: () => goTo({ tab: 'story', run: view.run, id: workOf(follow) }) }, 'Read it as a story'),
    el('ol.steps', list.map((e) => {
      const quiet = before && e.when - before.when >= 1 ? el('li.quiet', `${duration(e.when - before.when)} pass`) : null;
      before = e;
      const at_ = e.n > at ? '.later' : e === current ? '.current' : '';
      return [quiet, el(`li${at_}${e.bad ? '.wrong' : ''}`, el('button', { type: 'button', onclick: () => toEvent(e) },
        el('span.when', `${(e.when - first).toFixed(2)} s`), el('span', sentenceOf(e))))];
    }))];
}

const cell = (v) => (v === null || v === undefined ? '–' : String(v));
const table = (heads, rows) => el('div.scroll', el('table', el('tr', heads.map((h) => el('th', h))), rows.map((r) => el('tr', r.map((v) => el('td', v instanceof Node ? v : cell(v)))))));
const followLink = (trace, text = 'Follow') => (trace && record.traces.has(trace) ? el('button.link', { type: 'button', onclick: () => followTrace(trace) }, text) : '');

function healthLine(name) {
  const one = desk.health()?.blocks.find((b) => b.block === name);
  return one ? el(`p.healthline.${one.colour}`, el('b', { green: 'Healthy. ', amber: 'Look at this. ', red: 'Needs help. ', unknown: '' }[one.colour]), one.says, one.why ? ` ${one.why}` : '') : null;
}

function blockPanel() {
  const mine_ = open;
  const { name } = open;
  const block = blockOf(name);
  const b = state.of[name];
  const upTo = record.list.slice(0, state.n);
  const mine = upTo.filter((e) => e.step && (e.block === name || e.actor === name) && (!follow || e.trace_id === follow)).reverse();
  const inside = [];
  if (block.type === 'Queue') {
    inside.push(el('h3', `In line: ${b.line.length}`), b.line.length ? el('ol.inline', b.line.map((e) => el('li', followLink(e.trace_id, e.short || e.subject)))) : el('p.fine', 'Nobody is waiting.'),
      el('p.fine', `So far ${b.put} put on, ${b.taken} taken off.`));
  } else if (block.type === 'Worker') {
    const jobs = [...b.jobs.values()].reverse();
    const count = (s) => jobs.filter((j) => j.action === s).length;
    inside.push(el('h3', `Jobs: ${['running', 'waiting', 'retrying', 'failed', 'done'].filter((s) => count(s)).map((s) => `${count(s)} ${s}`).join(', ') || 'none yet'}`),
      jobs.length ? table([kinds.multi ? 'Work' : cap(work.one), 'State', 'Copy', 'Try', ''], jobs.slice(0, 40).map((j) => [j.short || j.subject, el('span.state.' + j.action, j.action), j.detail.copy, j.detail.attempt, followLink(j.trace_id)])) : null);
  } else if (block.type === 'File Store') {
    const files = [...b.keys].sort(([x], [y]) => x.localeCompare(y));
    inside.push(el('h3', `Held: ${plural(files.length, 'file')}${files.length ? `, ${size(heldBytes(b))}` : ''}`),
      files.length ? table(['Path', 'Size', 'Kind'], files.slice(0, 100).map(([path, f]) => [fileLink(name, path, f?.kind), f ? size(f.bytes) : null, f?.kind])) : el('p.fine', 'No files yet.'),
      open.file ? el('div.file', el('h3', open.file.path), open.file.inside.cloneNode(true), button('Close the file', () => { closeFile(mine_); draw(true); })) : null,
      b.refused ? el('p.wrong', `${plural(b.refused, 'file')} turned down so far.`) : null);
  } else if (block.type === 'Vector Database') {
    inside.push(el('h3', `Held: ${plural(b.keys.size, 'item')}, ${plural(b.searches.length, 'search', 'searches')} made`),
      b.searches.length ? [el('p.fine', 'The last searches, newest first.'),
        searchTable(b.searches.slice(-10).reverse().map((e) => ({ asked: e.subject, ...e.detail })))] : el('p.fine', 'No search yet.'));
  } else if (block.type === 'Time') {
    const schedules = [...b.schedules.values()];
    inside.push(clockNote(view.time?.[name]), el('h3', `Schedules seen: ${schedules.length}`),
      schedules.length ? table(['Schedule', 'Was due', 'Last fired, by the run’s clock'],
        schedules.map((e) => [e.subject, moment(e.detail.due), moment(e.detail.by_clock)])) : el('p.fine', 'No schedule has fired yet.'));
  } else if (block.type === 'Key-Value Store') {
    const keys = [...b.keys].map(([k, v]) => [keyName(k), v]).sort(([x], [y]) => x.localeCompare(y));
    const over = view.over?.[name];
    inside.push(el('h3', `Held: ${heldShown(b.keys, over)} ${heldCount(b.keys) === 1 && !over ? 'key' : 'keys'}`), keys.length ? table(['Key', 'Value'], keys.slice(0, 100).map(([k, v]) => [k, v ?? 'as first stored'])) : null);
  } else if (block.type === 'Relational Database') {
    const names = Object.keys(block.tables || {});
    const chosen = open.table || names[0];
    const rows = [...(b.rows.get(chosen) || [])].reverse();
    const id = block.tables?.[chosen]?.work_id;
    const columns = [...new Set(rows.flatMap(([, r]) => Object.keys(r)))].filter((c) => c !== '_trace');
    inside.push(el('div.chips', names.map((t) => el('button.chip', { type: 'button', 'aria-pressed': String(t === chosen), onclick: () => openBlock(name, t) }, `${t} ${(b.rows.get(t) || new Map()).size}`))),
      rows.length ? table([id || 'row', ...columns].map((c) => c.replaceAll('_', ' ')), rows.slice(0, 40).map(([k, r]) => [followLink(r._trace, k) || k, ...columns.map((c) => r[c])])) : el('p.fine', 'No rows written yet.'),
      b.refused ? el('p.wrong', `${plural(b.refused, 'write')} refused so far.`) : null);
  } else if (block.type === 'Service') {
    const flying = state.inFlight(name);
    inside.push(el('h3', `Requests: ${b.asked} in, ${flying.length} not answered yet`));
    const open_ = state.listeners(name, isLive() && p >= plan.end - 0.01 ? Date.now() / 1000 : record.list[state.n - 1]?.when || 0);
    if (b.listening.size) inside.push(el('p', `${plural(open_, 'page')} ${open_ === 1 ? 'is' : 'are'} held open and listening.`));
  } else inside.push(el('h3', `Calls: ${b.asked - b.failed} answered, ${b.failed} failed`));

  return [closing(), el('div.title', el('h2', name), el('span.type.' + KIND[block.type], block.type)), healthLine(name), el('p', block.what), el('p', block.why), inside, powersOf(name),
    mine.length ? [el('h3', 'What happened here, newest first'), el('ol.steps', mine.slice(0, 30).map((e) => el(e.bad ? 'li.wrong' : 'li',
      el('button', { type: 'button', title: 'Go to this moment', onclick: () => toEvent(e) }, el('span.when', isLive() ? clock(e.when) : `${(e.when - record.list[0].when).toFixed(2)} s`), el('span', sentenceOf(e))))))] : null,
    ['Relational Database', 'Key-Value Store', 'Queue', 'File Store', 'Vector Database', 'Time'].includes(block.type) ? el('details', { 'data-key': 'now', open: open.now ? '' : null }, el('summary', { onclick: (event) => { event.preventDefault(); readNow(); } }, 'Read the block itself, as it is now'), open.now || '') : null];
}

const pages = (mine, page, more, names = ['Newer', 'Older']) => (page > 1 || more ? el('div.chips',
  el('button.chip', { type: 'button', disabled: page > 1 ? null : '', onclick: () => { mine.page = 1; readNow(page - 1); } }, names[0]),
  el('button.chip', { type: 'button', disabled: more ? null : '', onclick: () => { mine.page = 1; readNow(page + 1); } }, names[1])) : null);

// Not from the playback: the block's own contents at this minute, straight from the store.
async function readNow(page = 1) {
  const mine = open;
  if (mine.now && page === 1 && !mine.page) { mine.now = null; draw(true); return; }
  mine.now = el('p.fine', 'Reading…');
  draw(true);
  const block = blockOf(mine.name);
  const q = { block: mine.name, run_id: view.run };
  try {
    if (block.type === 'Queue') {
      const data = await read('queue', q);
      mine.now = el('p', data.waiting ? `${data.waiting} in line: ${data.messages.map((m) => m.id).join(', ')}` : 'Nobody is waiting now.');
    } else if (block.type === 'File Store') {
      const data = await read('files', { ...q, page });
      mine.now = el('div', data.files.length ? table(['Path', 'Size', 'Kind', 'Saved'], data.files.map((f) => [fileLink(mine.name, f.path, f.kind), size(f.bytes), f.kind, moment(new Date(f.at * 1000).toISOString())]))
        : el('p.fine', 'It holds no files now.'), pages(mine, page, data.more, ['Earlier paths', 'Later paths']));
    } else if (block.type === 'Vector Database') {
      const data = await read('vectors', q);
      mine.now = el('div', el('p', `${plural(data.items, 'item')} stored now.`), data.searches.length ? searchTable(data.searches) : null);
    } else if (block.type === 'Time') {
      const data = await read('time', q);
      mine.now = el('div', data.now ? el('p', `The run’s clock shows ${moment(data.now)}.`) : null,
        data.schedules.length ? table(['Schedule', 'Was due', 'Times'], data.schedules.map((s) => [s.name, moment(s.due), s.times])) : el('p.fine', 'No schedule has fired.'));
    } else if (block.type === 'Key-Value Store') {
      const data = await read('key-value', q);
      const rows = data.keys.flatMap((k) => Object.entries(k.values));
      mine.now = rows.length ? table(['Key', 'Value'], rows) : el('p.fine', 'It holds nothing now.');
    } else {
      const chosen = mine.table || Object.keys(block.tables || {})[0];
      const data = await read('tables/' + chosen, { ...q, page });
      const show = (v) => (typeof v === 'string' && /^\d{4}-\d\d-\d\dT.*(Z|[+-]\d\d:\d\d)$/.test(v) ? moment(v) : v);
      mine.now = el('div', table(data.columns.map((c) => c.replaceAll('_', ' ')), data.rows.map((r) => r.values.map(show))),
        pages(mine, page, data.more));
    }
  } catch (e) { mine.now = el('p.wrong', e.message); }
  mine.page = 0;
  if (open === mine) draw(true);
}

let panelText = '';
let held = false;                  // a finger or the mouse is down in the panel: leave it as it is until it is up
panel.addEventListener('pointerdown', () => { held = true; });
for (const up of ['pointerup', 'pointercancel']) window.addEventListener(up, () => setTimeout(() => { held = false; }));
window.addEventListener('click', () => { held = false; }, true);      // a click comes when it is up: what the click changes is drawn at once

function drawPanel() {
  if (held) return;
  const typing = document.activeElement;
  if (typing && typing.tagName === 'INPUT' && panel.contains(typing)) return;       // never take the field from under a finger
  const fresh = el('div', route.tab !== 'diagram' ? desk.view() : !record ? el('p.fine', 'Reading…') : open.kind === 'block' ? blockPanel() : open.kind === 'follow' && follow ? followPanel() : home());
  if (fresh.innerHTML === panelText) return;
  panelText = fresh.innerHTML;
  const list = [...panel.querySelectorAll('button')];
  const focused = list.indexOf(document.activeElement);
  const across = [...panel.querySelectorAll('.scroll')].map((s) => s.scrollLeft);
  const top = panel.scrollTop;
  panel.replaceChildren(...fresh.childNodes);
  panel.scrollTop = top;
  panel.querySelectorAll('.scroll').forEach((s, i) => { s.scrollLeft = across[i] || 0; });
  if (focused >= 0) [...panel.querySelectorAll('button')][focused]?.focus({ preventScroll: true });
  const current = panel.querySelector('.current');
  if (current && wide()) {
    const low = current.offsetTop - panel.clientHeight * 0.6;
    if (playing || current.offsetTop < panel.scrollTop || current.offsetTop > panel.scrollTop + panel.clientHeight - 60) panel.scrollTop = Math.max(0, low);
  }
}

// ---------- begin ----------

function listen() {
  $('#watching').addEventListener('change', (e) => { cancelNext(); const { value } = e.target; e.target.blur(); goTo({ run: value, id: null, caseId: null, page: 1, tab: route.tab === 'story' ? 'desk' : route.tab }); });
  for (const b of $('#tabs').children) b.addEventListener('click', () => { cameFrom = null; goTo({ tab: b.dataset.go, id: null }); });
  window.addEventListener('popstate', (e) => { cancelNext(); cameFrom = null; arrive(parse(), e.state?.y || 0); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) loadDesk(); });
  $('#start').addEventListener('click', () => go(0));
  $('#back').addEventListener('click', backward);
  $('#next').addEventListener('click', forward);
  $('#play').addEventListener('click', toggle);
  for (const [name, one] of Object.entries(PACES)) {
    $('#paces').append(el('button', { type: 'button', 'data-pace': name, title: one.about, onclick: () => setPace(wide() ? name : nextPace(name)) }, one.label));
  }
  const bar = $('#line');
  const drag = (e) => { const r = bar.getBoundingClientRect(); go((e.clientX - r.left) / r.width * plan.end); };
  bar.addEventListener('pointerdown', (e) => { cancelNext(); bar.setPointerCapture(e.pointerId); drag(e); });
  bar.addEventListener('pointermove', (e) => { if (bar.hasPointerCapture(e.pointerId)) drag(e); });
  window.addEventListener('keydown', (e) => {
    if (e.metaKey || e.ctrlKey || e.altKey || !plan || !plan.items.length || !diagramShown() || /^(SELECT|INPUT)$/.test(e.target.tagName)) return;
    if (e.key === 'ArrowRight') forward();
    else if (e.key === 'ArrowLeft') backward();
    else if (e.key === ' ' && e.target.tagName !== 'BUTTON') toggle();
    else return;
    e.preventDefault();
  });
  let wasWide = wide();
  window.addEventListener('resize', () => { if (wide() !== wasWide) { wasWide = wide(); arrive(route, 0); } });
}

async function begin() {
  await door.ready();
  design = await (await fetch('design.json')).json();
  kinds = kindsOf(design);
  work = kinds.words();
  document.title = `${design.name} Admin`;
  $('#title').textContent = `${design.name} Admin`;
  homeTime.use(design.home_zone);
  $('#zone').textContent = `Times are ${homeTime.zone()}`;          // said once, for every screen
  if (window.CONFIG.product) {
    $('#product').href = window.CONFIG.product;
    $('#product').replaceChildren(el('span.wide', `Open ${design.name} ↗`), el('span.narrow', 'Open the app ↗'));
    $('#product').hidden = false;
  }
  $('#many').textContent = kinds.declared.length > 1 ? 'Work' : cap(work.many);
  desk = createDesk({
    design, read, patiently, goTo, replace, wide, busy, openBlock, playStory, live: LIVE, send: request, keyOf, isOwner: door.isOwner, mayStart: door.mayStart,
    route: () => route, runTitle: (run) => runTitle(run) || 'A simulation.', message: () => (busy() ? '' : sims.message),
    redraw: () => { drawHealth(); draw(true); }, startCase: (c) => simulate([c.simulation], c.id), runningHere,
    playedTo: (trace) => (follow === trace && view.ready ? (cursor() ? plan.items[cursor() - 1].e.when : -Infinity) : null),
  });
  listen();
  requestAnimationFrame(frame);
  arrive(route, 0);
  patiently(loadRuns, () => true).then(() => draw(true)).catch(() => {});
  keepUp();
  keepDesk();
  watchAge();
}

// What the desk shows instead of health while the run it is about is being made.
function runningHere() {
  const now = sims.running && sims.running.runId === route.run;
  if (!now && !(sims.starting && sims.caseId && !sims.running) && sims.settling !== route.run) return null;
  const text = sims.settling === route.run ? 'It ended. Reading what happened…' : now ? sims.lines[sims.lines.length - 1] || 'It begins.' : sims.message || 'Starting…';
  return el('section.working', { role: 'status' }, el('i.spin', { 'aria-hidden': 'true' }), el('div', el('b', now || sims.settling ? runTitle(route.run) : 'Getting the case ready.'), el('p', cap(text)),
    el('p.soft', 'This takes less than a minute. Keep this page open.')));
}
begin();
