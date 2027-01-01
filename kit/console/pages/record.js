// The record, made ready to play. Nothing here touches the page.
//   prepare(events, blocks)       puts the events in order, and works out what each one means
//   schedule(record, pace, only)  gives every event a moment on the screen
//   State                         what every block holds after the first n events
//   say(event, state)             one event as one plain sentence
import { kindsOf, labels, short } from './kinds.js';
import './home.js';
export { short };

export const GAP = 3;            // seconds with nothing happening that are skipped, and said so
const FAIL = new Set(['refused', 'failed', 'retrying']);
const PUT = new Set(['put on', 'put']);       // put_once() writes "put"

// How fast the record is played. slower: how many times slower than it happened. flight: seconds a dot takes
// along an arrow. follow: a booking's next step waits until the dot has arrived, so cause comes before effect.
export const PACES = {
  narrate: { label: 'Narrate', about: 'One step at a time, slow enough to talk over', slower: 20, flight: 1.1, follow: true, beat: 0.9 },
  slow: { label: 'Slow', about: 'Slow enough to see every step', slower: 4, flight: 0.5, follow: true, beat: 0 },
  half: { label: '½ speed', about: 'Half the speed it really happened', slower: 2, flight: 0.35 },
  real: { label: 'True speed', about: 'As fast as it really happened', slower: 1, flight: 0.25 },
};

export const workOf = (trace) => (trace ? trace.split('~').slice(1).join('~') : '');
// kinds: kindsOf(design). Without it, all work is of one kind.
export function prepare(events, blocks, kinds = kindsOf({ blocks })) {
  const names = new Map(blocks.map((b) => [b.name, b]));
  const seen = new Set();
  // A line with a count is a summary of many quiet requests, written a minute later. It is not a moment.
  const list = events.filter((e) => !e.detail.times && !seen.has(e.id) && seen.add(e.id))
    .map((e) => ({ ...e, when: e.at })).sort((a, b) => a.at - b.at || a.id - b.id);

  // Two programs have two clocks. A message is never taken before it was put on.
  const inLine = new Map();
  const early = new Map();
  for (const e of list) {
    if (e.block_type !== 'Queue' || !e.trace_id || e.action === 'refused') continue;
    const key = e.block + ' ' + e.trace_id;
    if (e.action === 'taken') {
      if (inLine.get(key) > 0) inLine.set(key, inLine.get(key) - 1); else early.set(key, e);
    } else if (early.has(key) && e.at - early.get(key).at < 1) {
      early.get(key).when = e.at + 1e-6;
      early.delete(key);
    } else inLine.set(key, (inLine.get(key) || 0) + 1);
  }
  list.sort((a, b) => a.when - b.when || a.id - b.id);

  const lastOf = new Map();
  const copyOf = new Map();
  for (const e of list) {
    const d = e.detail;
    e.from = names.has(e.actor) ? e.actor : 'User';
    e.to = names.has(e.block) ? e.block : null;
    // Time sends something: the line is about Time, and the dot goes to the program that was told.
    if (e.block_type === 'Time' && e.action === 'fired' && names.has(d.to)) e.to = d.to;
    e.work = workOf(e.trace_id);
    // Red is for the design's own work going wrong, not for a stranger asking for a page that is not there.
    const status = e.block_type === 'Service' || e.block_type === 'External Service' ? d.status || 0 : 0;
    // "unmet": a condition that was not met (put_if and the like). It is an answer, not a failure.
    e.bad = (FAIL.has(e.action) && !d.unmet) || Boolean(d.problem) || status >= (e.trace_id ? 400 : 500);
    e.refused = e.bad && (e.action === 'refused' || (status >= 400 && status < 500));
    e.moves = Boolean(e.to) && e.from !== e.to
      && (e.from === 'User' || (names.get(e.from).talks_to || []).includes(e.to));
    // Time putting on a Queue is two lines, fired and put. The put is the dot.
    if (e.block_type === 'Time' && d.tick && names.get(e.to)?.type === 'Queue') e.moves = false;
    e.back = e.action === 'taken';      // the message comes off the Queue, towards the one who took it
    // A push that reached open pages goes from the Service to the User, along the arrow the User calls it by.
    if (e.block_type === 'Service' && e.action === 'delivered' && e.to) { e.from = 'User'; e.back = true; e.moves = true; }
    e.step = true;
    // What a check said of a model's answer: the call beside it was the dot.
    if (e.block_type === 'External Service' && (e.action === 'accepted' || e.action === 'refused')) e.moves = false;
    // The other side of a call that the caller has written already: one call, one dot.
    if (d.echo) { e.step = false; e.moves = false; }
    // Some lines say again what the line beside them says. They count, but they are not steps of their own.
    const before = lastOf.get(e.trace_id || e.id);
    if (e.action === 'running' && before && before.action === 'taken' && before.block_type === 'Queue') e.step = false;
    if (before && before.action === 'waiting' && before.block_type === 'Worker' && PUT.has(e.action)) before.step = false;
    if (before && before.action === 'refused' && !before.detail.unmet && e.action === 'update' && d.status === undefined) e.step = false;
    if (e.action === 'retrying' && before && before.action === 'put back') e.step = false;
    if (e.trace_id) lastOf.set(e.trace_id, e);
    if (d.copy && e.block_type === 'Worker') copyOf.set(e.block, (copyOf.get(e.block) || new Set()).add(d.copy));
  }
  list.forEach((e, i) => { e.n = i; });
  const copies = new Map([...names.values()].filter((b) => b.type === 'Worker').map((b) => [b.name,
    [...new Set([...Array.from({ length: b.copies || 0 }, (_, i) => String(i + 1)), ...(copyOf.get(b.name) || [])])].sort()]));
  const traces = new Map();
  for (const e of list) {
    if (!e.trace_id) continue;
    if (!traces.has(e.trace_id)) traces.set(e.trace_id, []);
    traces.get(e.trace_id).push(e);
  }
  // Each piece of work has a kind, and a short label that tells it from the others of its kind on the screen.
  const byKind = new Map();
  for (const [trace, events_] of traces) {
    const kind = kinds.of(workOf(trace), events_);
    if (!byKind.has(kind)) byKind.set(kind, []);
    byKind.get(kind).push(trace);
  }
  const kindOfTrace = new Map();
  for (const [kind, found] of byKind) {
    const shown = labels(found.map(workOf), kind.short);
    for (const trace of found) {
      kindOfTrace.set(trace, kind);
      for (const e of traces.get(trace)) { e.kind = kind.name; e.short = shown.get(e.work); }
    }
  }
  for (const e of list) if (!e.trace_id) e.short = e.work;
  return { list, traces, copies, blocks: names, kindOfTrace, marks: findMarks(list, traces) };
}

function findMarks(list, traces) {
  const marks = [];
  const starts = [...traces.values()].map((t) => t[0]).sort((a, b) => a.n - b.n);
  for (let i = 0; i < starts.length;) {      // five or more beginning almost together are a burst
    let j = i;
    while (j + 1 < starts.length && starts[j + 1].when - starts[j].when < 0.25 && starts[j + 1].when - starts[i].when < 3) j++;
    if (j - i >= 4) marks.push({ kind: 'burst', e: starts[i], count: j - i + 1, last: starts[j].n });
    i = j + 1;
  }
  for (const e of list) {
    if (!e.trace_id || !e.step) continue;
    if (e.action === 'retrying' || e.action === 'put back') marks.push({ kind: 'retry', e });
    else if (e.refused) marks.push({ kind: 'refused', e });
    else if (e.bad) marks.push({ kind: 'failed', e });
  }
  return marks.sort((a, b) => a.e.n - b.e.n);
}

// Every event gets s, the moment (in seconds of playback) its dot arrives. The order is always the order of the
// record; only the distances change. gaps are the quiet stretches that were skipped.
export function schedule(record, paceName, only) {
  const pace = PACES[paceName];
  const list = only ? record.traces.get(only) || [] : record.list;
  const skip = only ? 1 : GAP;
  const items = [];
  const gaps = [];
  const lastOf = new Map();
  const freeAt = new Map();
  const onArrow = new Map();
  let s = pace.flight + 0.4;
  let previous = null;
  let lastStep = -Infinity;
  for (const e of list) {
    if (previous) {
      const passed = e.when - previous.e.when;
      if (passed >= skip) {
        gaps.push({ from: s + 0.25, to: s + 1.9, seconds: passed });
        s += 1.95 + pace.flight;
      } else s += pace.follow ? Math.min(passed * pace.slower, 1) : passed * pace.slower;
    }
    const arrow = e.moves ? (e.back ? e.to + '>' + e.from : e.from + '>' + e.to) : null;
    if (pace.follow) {
      const before = lastOf.get(e.trace_id);
      if (before && e.step) {
        const at = before.e.back ? before.e.from : before.e.to || before.e.from;
        const start = e.back ? e.to : e.from;
        s = Math.max(s, before.s + (e.moves && at === start ? pace.flight + 0.04 : pace.flight * 0.2));
      }
      const copy = e.detail.copy && e.from + ' ' + e.detail.copy;
      if (e.back && freeAt.has(copy)) s = Math.max(s, freeAt.get(copy) + pace.flight * 0.7);
      if (copy) freeAt.set(copy, s);
    }
    if (arrow && e.step) {      // two dots on one arrow keep a dot's width between them
      s = Math.max(s, (onArrow.get(arrow) ?? -Infinity) + pace.flight * (pace.follow ? 0.16 : 0.04));
      onArrow.set(arrow, s);
    }
    if (pace.beat && e.step) { s = Math.max(s, lastStep + pace.beat); lastStep = s; }
    const item = { e, s };
    items.push(item);
    if (e.step && e.trace_id) lastOf.set(e.trace_id, item);
    previous = item;
  }
  return { pace, items, gaps, end: items.length ? s + 0.6 : 1 };
}

// How many items have arrived at moment p.
export function arrived(items, p) {
  let low = 0;
  let high = items.length;
  while (low < high) {
    const middle = (low + high) >> 1;
    if (items[middle].s <= p + 1e-9) low = middle + 1; else high = middle;
  }
  return low;
}

// "D01 to D12" with 12 values: the twelve names.
function spread(subject, count) {
  const m = /^(.*?)(\d+) to \1(\d+)$/.exec(subject);
  if (m && Number(m[3]) - Number(m[2]) + 1 === count) {
    return Array.from({ length: count }, (_, i) => m[1] + String(Number(m[2]) + i).padStart(m[2].length, '0'));
  }
  return subject.split(' to ').concat(Array.from({ length: Math.max(0, count - 2) }, (_, i) => `${subject} (${i + 2})`)).slice(0, count);
}

// What a Key-Value Store holds is known by the key it is under (<more> in kit/blocks/key_value.py, "" for the key with none)
// and, for a named value in that key, the name.
const fieldId = (under, field) => `${under}\u0000${field}`;
export const keyName = (id) => id.replace('\u0000', ': ').replace(/^: /, '') || '(the key itself)';
function dropFields(keys, under) {
  for (const id of [...keys.keys()]) if (id.startsWith(fieldId(under, ''))) keys.delete(id);
}
// The same names, from what /observe/key-value gives. base: "<block name>:<run_id>".
// held: every name the store counts, also those whose values were not sent.
export function heldKeys(keys, base, held = { fields: [], keys: [] }) {
  const under = (key) => key.slice(base.length + 1);
  const sent = new Set(keys.map((k) => k.key));
  return [...new Set([
    ...keys.flatMap((k) => (k.kind === 'hash' ? Object.keys(k.values).map((field) => fieldId(under(k.key), field)) : [under(k.key)])),
    ...held.fields.map((field) => fieldId('', field)),
    ...held.keys.filter((key) => !sent.has(key)).map(under),
  ])];
}
// How many it holds, counted as the support desk counts (held_in in kit/console/support.py): each named value of the key with
// no <more>, and each other key once, whatever is in it.
export const heldCount = (keys) => new Set([...keys.keys()].map((id) => (id.indexOf('\u0000') > 0 ? id.split('\u0000')[0] : id))).size;
// over: the store holds more than this, so not all of it is known.
export const heldShown = (keys, over) => (over ? `${Math.min(heldCount(keys), over)}+` : String(heldCount(keys)));

export class State {
  constructor(record, held = {}) {
    this.record = record;
    this.held = held;       // {block: names} a Key-Value Store already holds before the record begins
    this.clear();
  }

  clear() {
    this.n = 0;
    this.now = -Infinity;
    this.of = {};
    for (const b of this.record.blocks.values()) {
      this.of[b.name] = {
        line: [], jobs: new Map(), busy: new Map(), open: [], asked: 0, called: 0, failed: 0,
        rows: new Map(), writes: 0, refused: 0, put: 0, taken: 0,
        expires: new Map(),          // key -> the moment the store lets go of it
        keys: new Map((this.held[b.name] || []).map((k) => (b.type === 'File Store' ? [k[0], { bytes: k[1], kind: k[2] }]
          : b.type === 'Time' ? [] : [k, null]))),
        searches: [], schedules: new Map(), fired: null, fires: 0,
        listening: new Map(),        // copy and channel -> {listeners, at}
      };
      if (b.type === 'Time') {        // schedules that fired before the record begins
        for (const s of this.held[b.name] || []) {
          if (this.record.list.some((e) => e.block === b.name && e.action === 'fired' && e.subject === s.name)) continue;
          const last = { subject: s.name, detail: { due: s.due, by_clock: s.by_clock } };
          this.of[b.name].schedules.set(s.name, last);
          this.of[b.name].fires += s.times || 1;
          if (!this.of[b.name].fired || this.of[b.name].fired.detail.by_clock < s.by_clock) this.of[b.name].fired = last;
        }
      }
    }
  }

  // Everything as it was once the first n events had happened. Going back starts again from nothing.
  // quiet: a long time has passed since, so every request has been answered.
  to(n, quiet = false) {
    if (n < this.n) this.clear();
    for (; this.n < n; this.n++) this.add(this.record.list[this.n]);
    if (n > 0) this.now = quiet ? Infinity : this.record.list[n - 1].when;
    this.expire(quiet ? Date.now() / 1000 : this.now);
    return this;
  }

  // A key that has expired by this moment is not held any more: no event says so.
  expire(at) {
    for (const b of Object.values(this.of)) {
      for (const [key, moment_] of b.expires) {
        if (moment_ > at) continue;
        b.expires.delete(key);
        b.keys.delete(key);
      }
    }
  }

  // Requests that had come in and were not answered yet.
  inFlight(name) {
    const b = this.of[name];
    return b.open.filter((e) => e.when + (e.detail.ms || 0) / 1000 > this.now);
  }

  add(e) {
    const b = this.of[e.block];
    if (!b || e.detail.echo) return;
    const d = e.detail;
    const id = e.work || e.subject;
    if (e.block_type === 'File Store') {
      if (e.action === 'saved') b.keys.set(e.subject, { bytes: d.bytes, kind: d.kind });
      else if (e.action === 'deleted') b.keys.delete(e.subject);
      else if (e.action === 'refused' && !d.unmet) b.refused++;
      return;
    }
    if (e.block_type === 'Vector Database') {
      if (e.action === 'stored') b.keys.set(e.subject, d.about ?? null);
      else if (e.action === 'deleted') b.keys.delete(e.subject);
      else if (e.action === 'searched') b.searches.push(e);
      return;
    }
    if (e.block_type === 'Time') {
      if (e.action === 'fired') { b.schedules.set(e.subject, e); b.fired = e; b.fires++; }
      return;
    }
    if (e.block_type === 'Key-Value Store') {
      if (e.action === 'counted' && d.in === undefined) {
        // The first add sets the expiry, and later ones do not move it.
        if ((b.expires.get(e.subject) ?? Infinity) <= e.when) b.expires.delete(e.subject);
        if (d.expires_in !== undefined && !b.expires.has(e.subject)) b.expires.set(e.subject, e.when + d.expires_in);
      } else if (['deleted', 'taken'].includes(e.action) || (e.action === 'stored' && d.in === undefined)) {
        if (e.action === 'stored' && d.expires_in !== undefined) b.expires.set(e.subject, e.when + d.expires_in);
        else b.expires.delete(e.subject);
      }
    }
    switch (e.action) {
      case 'listening':
        b.listening.set(`${d.copy} ${e.subject}`, { listeners: d.listeners, at: e.when });
        break;
      case 'request': case 'called':
        b.asked++;
        if (e.bad) b.failed++;
        b.open.push(e);
        if (b.open.length > 200) b.open.splice(0, 100);
        break;
      case 'put on': case 'put': case 'put back':
        b.line.push(e);
        b.put++;
        break;
      case 'taken': {
        if (e.block_type === 'Key-Value Store') {        // the key, or all it held, is gone
          b.keys.delete(e.subject);
          dropFields(b.keys, e.subject);
          break;
        }
        const i = b.line.findIndex((x) => x.subject === e.subject);
        if (i >= 0) b.line.splice(i, 1);
        b.taken++;
        break;
      }
      case 'cleared': b.line = []; break;
      case 'waiting': case 'running': case 'done': case 'retrying': case 'failed':
        if (e.block_type !== 'Worker') break;
        if (d.copy) {
          if (e.action === 'running') b.busy.set(d.copy, e); else b.busy.delete(d.copy);
        }
        b.jobs.delete(id);
        b.jobs.set(id, e);
        break;
      case 'refused': if (!d.unmet) b.refused++; break;
      case 'insert': case 'update': {
        b.writes += d.rows || 1;
        const table = d.table || 'rows';
        const key = e.subject.replace(table + ' ', '');
        if (!b.rows.has(table)) b.rows.set(table, new Map());
        const { table: _t, rows: _r, ...note } = d;
        b.rows.get(table).set(key, { ...b.rows.get(table).get(key), ...note, _trace: e.trace_id });
        break;
      }
      case 'delete': {
        b.writes += d.rows || 1;
        if (!d.table) break;
        // One row, named: that row alone goes. Many, or none named: the table is shown empty, as a clearing of the run is.
        const key = e.subject.startsWith(d.table + ' ') ? e.subject.slice(d.table.length + 1) : '';
        if (key && !d.rows) b.rows.get(d.table)?.delete(key); else b.rows.delete(d.table);
        break;
      }
      case 'counted':
        b.keys.set(d.in === undefined ? e.subject : fieldId(d.in, e.subject), d.number);
        break;
      case 'stored': case 'saved':
        if (d.number !== undefined) {      // put_if_higher: the number and its value are two named values of the key
          dropFields(b.keys, e.subject);
          b.keys.delete(e.subject);
          b.keys.set(fieldId(e.subject, 'number'), d.number);
          if (d.value !== undefined) b.keys.set(fieldId(e.subject, 'value'), d.value);
        } else if (d.in === undefined) {       // the whole key was written, over whatever it held
          dropFields(b.keys, e.subject);
          b.keys.set(e.subject, d.value ?? null);
        } else if (d.how_many) for (const k of spread(e.subject, d.how_many)) b.keys.set(fieldId(d.in, k), null);
        else b.keys.set(fieldId(d.in, e.subject), d.value ?? null);
        break;
      case 'deleted':                   // one key, with everything in it, and no other
        b.keys.delete(e.subject);
        dropFields(b.keys, e.subject);
        break;
      default:
    }
  }

  // The pages a Service holds open: the last word of each copy about each channel. A copy says it again every minute
  // while anyone listens, so one that was not heard for longer (it was stopped) is not counted. at: seconds.
  listeners(name, at) {
    let n = 0;
    for (const one of this.of[name].listening.values()) if (at - one.at < 150) n += one.listeners;
    return n;
  }

  waitingJobs(name) {      // work a Worker has not begun, and work it will try again
    let waiting = 0;
    let again = 0;
    for (const j of this.of[name].jobs.values()) {
      if (j.action === 'waiting') waiting++;
      if (j.action === 'retrying') again++;
    }
    return { waiting, again };
  }
}

// What the Time shape shows. The hourglass is too narrow in the middle for words: only the count and one short word go
// inside it, one in each half. The last schedule and when it fired go under its labels.
export function timeShows(b) {
  const inside = [{ y: -20, text: String(b.fires), name: 'big' }, { y: 38, text: 'fired', name: 'words' }];
  const last = b.fired;
  if (!last) return inside;
  const name = last.subject.length > 18 ? `${last.subject.slice(0, 17)}…` : last.subject;
  return [...inside, { y: 106, text: name, name: 'words strong' }, { y: 124, text: moment(last.detail.by_clock, {}), name: 'words' }];
}

// ---------- one event in plain words ----------

export const plural = (n, one, many = one + 's') => `${n} ${n === 1 ? one : many}`;
export const time = (ms) => (ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} s`);
export function duration(s) {
  if (s < 10) return `${s.toFixed(1).replace(/\.0$/, '')} ${s.toFixed(1) === '1.0' ? 'second' : 'seconds'}`;
  if (s < 90) return `${Math.round(s)} seconds`;
  if (s < 5400) return `${Math.round(s / 60)} minutes`;
  return `${Math.round(s / 3600)} hours`;
}
const HIDE = ['in', 'copy', 'table', 'visitor', 'ms', 'waiting', 'tries', 'attempt', 'attempts', 'waited_ms', 'why', 'in_seconds', 'rows',
  'rule', 'tried', 'result', 'how_many', 'problem', 'unmet'];
const rest = (d) => Object.entries(d).filter(([k]) => !HIDE.includes(k)).map(([k, v]) => `${k.replaceAll('_', ' ')} ${v}`);

export const size = (n) => (n < 1000 ? `${n} bytes` : n < 999500 ? `${Math.round(n / 1000)} kB` : `${(n / 1e6).toFixed(1)} MB`);
// A moment, in the home zone (home.js). The page says the zone once, so it is not said here.
export const moment = (iso, more) => globalThis.homeTime.dayTime(iso, more);
export const span = (s) => (Math.abs(s) >= 129600 ? plural(Math.round(Math.abs(s) / 86400), 'day') : duration(Math.abs(s)));

// left: how many are in line after the event, so that the words and the picture agree. null: do not say.
export function say(e, one = 'piece of work', left = e.detail.waiting) {
  const d = e.detail;
  const it = e.work ? `${one} ${e.short}` : e.subject;
  const about = e.work ? ` about ${it}` : '';
  const copy = d.copy ? `, copy ${d.copy},` : '';
  const row = d.table && e.work ? `the ${d.table} row of ${it}` : e.subject;
  const failed = d.status === 409 ? 'not possible at that moment, ' : 'failed, ';        // a clash is a normal answer
  const answer = d.problem ? `failed, no usable answer: ${d.problem}` : `${e.bad ? failed : ''}answered ${d.status} in ${time(d.ms || 0)}`;
  const waits = left === null || left === undefined ? '' : `${left} waiting`;
  const join = (...parts) => parts.filter(Boolean).join(', ');
  switch (`${e.block_type}/${e.action}`) {
    case 'Service/pushed': return `${e.actor} pushed ${e.work ? it : `number ${d.number}`} on ${e.subject}`;
    case 'Service/delivered': return `${e.block} sent ${e.work ? it : `number ${d.number} on ${e.subject}`} to ${plural(d.listeners, 'open page')}, ${time(d.ms || 0)} after the push`;
    case 'Service/listening': return `${plural(d.listeners, 'page')} ${d.listeners === 1 ? 'listens' : 'listen'} to ${e.block} on ${e.subject}`;
    case 'Service/caught up': return `${plural(d.listeners, 'page')} came back to ${e.block} and ${d.listeners === 1 ? 'was' : 'were'} sent what ${d.listeners === 1 ? 'it' : 'they'} missed, ${plural(d.missed, 'message')}`;
    case 'Service/deaf': return `A copy of ${e.block} cannot hear the others: its pub/sub connection is down`;
    case 'Service/hearing': return `A copy of ${e.block} hears the others again`;
    case 'Service/request': return `${e.actor} asked ${e.block}${about}: ${e.subject.split('/').slice(0, 2).join('/')}${/\/finish$/.test(e.subject) ? ' (finish)' : ''}, ${answer}`;
    case 'External Service/accepted': return `${e.block}’s answer${about} passed the check, ${plural(d.tries, 'try', 'tries')}, cost ${d.cost}`;
    case 'External Service/refused': return `${e.block}’s answer${about} was not used: ${d.rule}, ${plural(d.tries, 'try', 'tries')}, cost ${d.cost}`;
    case 'Service/called': case 'External Service/called': return `${e.actor} called ${e.block}${about}: ${e.subject}, ${answer}`;
    case 'Queue/refused': return `${e.actor} did not put ${it} on ${e.block}: the same was asked for already, so nothing changed`;
    case 'Queue/put on': case 'Queue/put': return join(`${e.actor} put ${it} on ${e.block}`, waits, d.why);
    case 'Queue/taken': return join(`${e.actor}${copy} took ${it} off ${e.block}`, d.tries > 1 ? `try ${d.tries}` : '', waits.replace(' ', ' left '));
    case 'Queue/put back': return join(`${e.actor} put ${it} back on ${e.block}`, d.why, waits);
    case 'Queue/cleared': return `${e.actor} cleared ${e.block}`;
    case 'Worker/waiting': return `A job for ${e.block} is waiting: ${it}`;
    case 'Worker/running': return `${e.block}${copy} started on ${it}${d.attempt > 1 ? `, try ${d.attempt}` : ''}`;
    case 'Worker/done': return join(`${e.block}${copy} finished ${it}`, d.result, d.attempt > 1 ? `on try ${d.attempt}` : '');
    case 'Worker/failed': return join(`${e.block}${copy} failed on ${it}`, d.why);
    case 'Worker/retrying': return join(`${e.block}${copy} will try ${it} again`, d.why, d.in_seconds ? `next in ${duration(d.in_seconds)}` : '');
    case 'Key-Value Store/counted': return `${e.actor} ${d.amount < 0 ? `took ${-d.amount} off` : `added ${d.amount} to`} ${e.subject || 'a number'} in ${e.block}, now ${d.number}`;
    case 'Key-Value Store/taken': return d.how_many ? `${e.actor} took all ${e.subject ? `of ${e.subject}` : 'it held'} out of ${e.block}, ${plural(d.how_many, 'value')}`
      : join(`${e.actor} took ${e.subject || 'a value'} out of ${e.block}`, `value ${d.value}`);
    case 'Key-Value Store/refused': return `${e.actor} ${d.unmet === 'not higher' ? `offered ${d.number} for ${e.subject || 'a number'} in ${e.block}: it was not higher`
      : `tried to write ${e.subject || 'a value'} in ${e.block}: ${d.unmet === 'already there' ? 'something was there already' : 'it was not what was expected'}`}, so nothing changed`;
    case 'Key-Value Store/stored': if (d.number !== undefined) return join(`${e.actor} stored ${e.subject || 'a number'} in ${e.block}`, `number ${d.number}`, d.value === undefined ? '' : `value ${d.value}`);
      return join(`${e.actor} stored ${e.subject || 'a value'} in ${e.block}`, d.how_many ? plural(d.how_many, 'value') : `value ${d.value}`);
    case 'Key-Value Store/deleted': return `${e.actor} deleted ${e.subject || 'the key itself'} from ${e.block}`;
    case 'Relational Database/refused': return join(`${e.block} refused ${e.actor}${about}: the rule is ${String(d.rule).replaceAll('_', ' ')}`, ...rest(d).filter((t) => !t.startsWith('status ')));
    case 'Relational Database/insert': return join(`${e.actor} added ${row} to ${e.block}`, ...rest(d));
    case 'Relational Database/update': return join(`${e.actor} changed ${row} in ${e.block}`, ...rest(d));
    case 'Relational Database/delete': return `${e.actor} deleted ${plural(d.rows || 1, 'row')} from ${e.block}`;
    case 'File Store/ticket': return `${e.actor} gave a page a ticket to send ${e.subject} straight to ${e.block}`;
    case 'File Store/saved': if (d.ticket) return join(`A page sent ${e.subject} straight to ${e.block}`, size(d.bytes || 0)); return join(`${e.actor} saved ${e.subject} in ${e.block}`, size(d.bytes || 0));
    case 'File Store/read': return join(`${e.actor} read ${e.subject} from ${e.block}`, size(d.bytes || 0));
    case 'File Store/deleted': return `${e.actor} deleted ${e.subject} from ${e.block}`;
    case 'File Store/refused': if (d.ticket) return `${e.block} did not take ${e.subject} from a page: ${d.rule}`;
      if (d.unmet) return `${e.actor} did not save ${e.subject} in ${e.block}: ${d.unmet === 'already there' ? 'a file was there already' : 'it had changed'}, so nothing changed`;
      return `${e.block} did not take ${e.subject} from ${e.actor}: ${d.rule}`;
    case 'File Store/started': return `${e.block} started`;
    case 'Vector Database/stored': return join(`${e.actor} stored ${e.subject} in ${e.block}`, d.about);
    case 'Vector Database/searched': return `${e.actor} searched ${e.block}${e.subject ? ` for “${e.subject}”` : ''}: `
      + (d.found ? `${d.found} found, the nearest ${d.nearest} at ${Number(d.distance).toFixed(2)}` : 'nothing found');
    case 'Vector Database/deleted': return `${e.actor} deleted ${e.subject} from ${e.block}`;
    case 'Time/fired': if (d.tick) return `It was time for ${e.subject}. It was due ${moment(d.due)}`;
      return `It was time for ${e.subject}: ${e.block} told ${d.to}. It was due ${moment(d.due)}`;
    case 'Time/finishing': return `${e.actor} took up ${it} again, which had stopped, try ${d.attempt} of ${d.of}`;
    case 'Time/could not finish': return `${e.actor} could not finish ${it}, try ${d.attempt} of ${d.of}`;
    case 'Time/finished': return `After try ${d.attempt} of ${d.of} the system no longer found ${it} halfway`;
    case 'Time/tries given back': return `A person pressed Try again: ${e.actor} has its tries for ${it} back`;
    case 'Time/moved': return `${e.actor} moved the run’s clock ${span(d.seconds)} ${d.seconds < 0 ? 'back' : 'forward'}, to ${moment(d.by_clock)}`;
    case 'Service/support': return `A support person stepped in${about}: ${d.said || e.subject}`;
    default: return join(`${e.actor}: ${e.action} ${e.subject} (${e.block})`, ...rest(d));
  }
}
