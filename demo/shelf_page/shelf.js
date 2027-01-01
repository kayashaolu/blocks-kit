// The shelf's page: it shows what is there, hears what changes, and sends a photo straight to the File Store.
const run = new URLSearchParams(location.search).get('run_id') || 'live';
const $ = (selector) => document.querySelector(selector);
const shown = new Map();          // photo id -> its card

function put({ what, id, words, url }) {
  shown.get(id)?.remove();
  shown.delete(id);
  if (what === 'removed') return;
  const card = document.createElement('li');
  const picture = document.createElement('img');
  Object.assign(picture, { src: url || '', alt: words });
  const caption = document.createElement('p');
  caption.textContent = words;
  card.append(picture, caption);
  shown.set(id, card);
  $('#shelf').prepend(card);
}

async function ask(path, body) {
  const response = await fetch(path, body === undefined ? {} :
    { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ run_id: run, ...body }) });
  const said = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(said.error || `the answer was ${response.status}`);
  return said;
}

async function add(file, words) {
  const id = `p-${Date.now().toString(36)}-${Math.floor(Math.random() * 1296).toString(36)}`;
  const { path, ticket } = await ask('../photos/ticket', { id, kind: file.type });
  if (file.size > ticket.most) throw new Error(`a photo may have at most ${Math.floor(ticket.most / 1048576)} MB`);
  const sent = await fetch(ticket.url, { method: ticket.method, headers: ticket.headers, body: file });
  if (!sent.ok) throw new Error((await sent.json().catch(() => ({}))).error || 'the photo did not go through');
  await ask('../photos/arrived', { id, path, words });
}

$('#add').addEventListener('submit', async (event) => {
  event.preventDefault();
  const button = $('#add button');
  button.disabled = true;
  $('#said').textContent = 'Sending…';
  try {
    await add($('#file').files[0], $('#words').value);
    $('#add').reset();
    $('#said').textContent = 'It is on the shelf.';
  } catch (e) {
    $('#said').textContent = `Not saved: ${e.message}`;
  }
  button.disabled = false;
});

(async () => {
  const where = `?run_id=${encodeURIComponent(run)}`;
  const { photos, number } = await ask(`photos${where}`);
  photos.reverse().forEach(put);
  // From here the page does not ask again: it is told, and after a lost connection sent what it missed.
  listen(`live${where}`, put, { after: number, onState: (on) => {
    $('#state').textContent = on ? 'Up to date, live' : 'Reconnecting…';
    $('#state').className = on ? 'on' : '';
  } });
})().catch((e) => { $('#state').textContent = `Not loaded: ${e.message}`; });
