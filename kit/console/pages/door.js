// The owner's key: asked for once, kept in this browser for a day like the keys of runs, and sent as a header, never
// in an address. On the server: kit/console/owner.py.
//   createDoor({ ask, opened }) gives { ready, header, refused, learn, isOwner, mayStart, isShut }.
import { el } from './page.js';

const KEPT = 'kit-owner-key';
const DAY = 86400000;
const $ = (selector) => document.querySelector(selector);

export function createDoor({ ask, opened }) {
  let given = null;                 // laptop mode gives it to this page
  let here = null;                  // for a browser that keeps nothing
  let you = { owner: false, may_start: true };          // what the system last said of this browser
  let shut = null;                  // why the page is shut: 'key', 'unset', or 'asked' when a watcher wants to give the key

  function key() {
    if (given) return given;
    try {
      const kept = JSON.parse(localStorage.getItem(KEPT));
      if (kept && Date.now() - kept.at < DAY) return kept.key;
      if (kept) localStorage.removeItem(KEPT);
    } catch (_) { /* a browser that keeps nothing */ }
    return here;
  }
  function keep(text) {
    try { localStorage.setItem(KEPT, JSON.stringify({ key: text, at: Date.now() })); } catch (_) { here = text; }
  }
  // Only the console's own addresses are given the key. The product's are not.
  const header = (path) => (key() && /^\/(observe|support)\//.test(path) ? { 'X-Owner-Key': key() } : {});

  function show(why, text) {
    if (shut === why) return;
    shut = why;
    document.body.classList.toggle('shut', Boolean(why));
    $('#door').hidden = !why;
    $('#notice').hidden = true;
    drawButton();
    if (!why) { $('#door').replaceChildren(); return; }
    if (why === 'unset') { $('#door').replaceChildren(el('h2', 'This console is shut'), el('p', text)); return; }
    const field = el('input', { id: 'owner-key', type: 'password', autocomplete: 'current-password', spellcheck: 'false', required: '' });
    const said = el('p.wrong', { role: 'status' });
    const button = el('button.primary', { type: 'submit' }, 'Open the console');
    $('#door').replaceChildren(el('h2', why === 'asked' ? 'Are you the owner?' : 'This console is closed'),
      el('p', 'It shows a real system, so it opens with the owner’s key. The key is in the environment of the Service, under the name OWNER_KEY.'),
      el('form', { onsubmit: (event) => { event.preventDefault(); tryKey(field.value.trim(), said, button); } },
        el('label', { for: 'owner-key' }, 'Owner’s key'), field, button,
        why === 'asked' ? el('button', { type: 'button', onclick: () => show(null) }, 'Go back') : null),
      said, el('p.fine', 'This browser keeps it for a day.'));
    field.focus();
  }
  async function tryKey(text, said, button) {
    if (!text) return;
    button.disabled = true;
    said.textContent = '';
    try {
      const data = await ask('/observe/runs', /^[\x21-\x7e]+$/.test(text) ? { 'X-Owner-Key': text } : {});
      if (!data.you?.owner) throw Object.assign(new Error(), { status: 401 });
      keep(text);
      learn(data.you);
      show(null);
      opened();
    } catch (e) {
      if (e.door === 'unset') show('unset', e.message);
      else if (e.status === 429) said.textContent = e.message;          // too many wrong keys: it says how long
      else said.textContent = e.status === 401 ? 'That is not the owner’s key.' : `It could not be tried: ${e.message}.`;
    }
    button.disabled = false;
  }

  function drawButton() {
    $('#owner').hidden = Boolean(given || shut);
    $('#owner button').textContent = you.owner ? 'Forget the key' : 'I am the owner';
  }
  function learn(said) {            // "you" of GET /observe/runs. An older Service says nothing
    if (!said) return;
    you = said;
    drawButton();
  }
  $('#owner button').addEventListener('click', () => {
    if (!you.owner) { show('asked'); return; }
    here = null;
    try { localStorage.removeItem(KEPT); } catch (_) { /* nothing was kept */ }
    window.location.reload();       // so that nothing already read stays on the screen
  });

  return {
    header, learn, isOwner: () => you.owner, mayStart: () => you.may_start !== false, isShut: () => Boolean(shut),
    refused: (e) => { if (e.door) show(e.door, e.message); },
    // Laptop mode writes the key beside the page, where only this page can read it.
    ready: async () => { if (window.CONFIG.laptop) given = (await (await fetch('owner.json')).json().catch(() => ({}))).key || null; },
  };
}
