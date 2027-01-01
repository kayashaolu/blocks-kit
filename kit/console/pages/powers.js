// "What powers this" in the drawer of a block: what it runs on, and what of it can be seen now.
// All of it is GET /observe/powers. It is asked for when a drawer is open, and again when it is older than STALE.
import { el } from './page.js';

const STALE = 10_000;       // milliseconds

export function powersSection(found) {
  if (!found) return el('section.powers', el('h3', 'What powers this'), el('p.fine', 'Reading…'));
  if (found.failed) return el('section.powers', el('h3', 'What powers this'), el('p.fine', found.failed));
  const list = (pairs) => (pairs.length ? el('dl', pairs.map(([label, value]) => [el('dt', label), el('dd', String(value))])) : null);
  const seen = [
    found.missing.map((sentence) => el('p.wrong', sentence)),
    (found.says || []).map((sentence) => el('p.says', sentence)),
    list(found.facts),
    found.tables.length ? el('div.scroll', el('table', el('tr', el('th', 'Table it owns'), el('th', 'Rows now')),
      found.tables.map(([name, rows]) => el('tr', el('td', name), el('td', String(rows)))))) : null,
    found.notes.map((sentence) => el('p.fine', sentence)),
  ];
  if (!found.cloud) return el('section.powers', el('h3', 'What powers this'), seen);
  // Laptop mode: what is here, and what it is in the cloud.
  return el('section.powers', el('h3', 'What powers this'), el('h4', 'On this laptop:'), seen,
    el('h4', 'In the cloud this is:'), list(found.cloud) || el('p.fine', 'design.json does not say what it runs on.'));
}

export function createPowers({ read, busy, redraw }) {
  const kept = new Map();   // block -> { found, at, asking }
  return (block) => {
    const one = kept.get(block) || { found: null, at: 0, asking: false };
    kept.set(block, one);
    // Nothing is asked of the system while a simulation runs.
    if (!one.asking && !busy() && Date.now() - one.at > STALE) {
      one.asking = true;
      read('powers', { block })
        .then((found) => { one.found = found; })
        .catch((e) => { one.found = one.found || { failed: e.message }; })
        .finally(() => { one.asking = false; one.at = Date.now(); redraw(); });
    }
    return powersSection(one.found);
  };
}
