// Small helpers for making the page.
import './home.js';

// el('p.small', {title: 'x'}, 'text', node, ...). Text is always set as text, never as HTML.
export function el(what, ...inside) {
  const [tag, ...classes] = what.split('.');
  const node = document.createElement(tag);
  if (classes.length) node.className = classes.join(' ');
  for (const part of inside.flat(3)) {
    if (part === null || part === undefined || part === false) continue;
    if (typeof part === 'object' && !(part instanceof Node)) {
      for (const [key, value] of Object.entries(part)) {
        if (key.startsWith('on')) node.addEventListener(key.slice(2), value);
        else if (value !== null && value !== undefined && value !== false) node.setAttribute(key, value);
      }
    } else node.append(part);
  }
  return node;
}
export const clock = (at) => globalThis.homeTime.time(at);                    // in the home zone
export function ago(at) {
  const s = Math.max(0, Date.now() / 1000 - at);
  return s < 60 ? 'just now' : s < 3600 ? `${Math.floor(s / 60)} min ago` : `${Math.floor(s / 3600)} h ago`;
}
// The stretch of live work that is kept, in words. hours: "keep_hours" of design.json. The same as the_last in kit/console/api.py.
export function theLast(hours = 24) {
  const kept = Math.min(hours, 31 * 24);
  return kept === 24 ? 'the last day' : kept > 24 && kept % 24 === 0 ? `the last ${kept / 24} days` : `the last ${kept} hours`;
}
export const cap = (text) => text[0].toUpperCase() + text.slice(1);
