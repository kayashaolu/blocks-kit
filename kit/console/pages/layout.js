// Where each block goes. Works from the blocks and their arrows alone; a design may add "position": [column, row].
// It tries many arrangements on a grid and keeps the one with the fewest crossings, no arrow through a block,
// short arrows, and work that flows from left to right.

export const CELL = { w: 204, h: 184 };
export const BOX = { left: 84, right: 84, up: 50, down: 92 };   // a shape and its label, measured from the shape's centre
const CAPTION = 38;     // Time has two more lines under its label
export const downOf = (type) => BOX.down + (type === 'Time' ? CAPTION : 0);

// The User calls every block that says so ("user": true). If none does: every Service nobody else calls.
export function arrowsOf(blocks) {
  const names = new Set(blocks.map((b) => b.name));
  const arrows = blocks.flatMap((b) => (b.talks_to || []).filter((t) => names.has(t)).map((to) => ({ from: b.name, to })));
  const timers = new Set(blocks.filter((b) => b.type === 'Time').map((b) => b.name));
  const called = new Set(arrows.filter((a) => !timers.has(a.from)).map((a) => a.to));
  const said = blocks.filter((b) => b.user);
  const services = blocks.filter((b) => b.type === 'Service');
  const alone = services.filter((b) => !called.has(b.name));
  const entries = said.length ? said : alone.length ? alone : services.slice(0, 1);
  return [...entries.map((b) => ({ from: 'User', to: b.name })), ...arrows];
}

const side = (a, b, c) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
const cross = (a, b, c, d) => side(a, b, c) * side(a, b, d) < 0 && side(c, d, a) * side(c, d, b) < 0;

function throughBox(a, b, c, down) {     // does the line a to b touch the box around c?
  let from = 0;
  let to = 1;
  for (const [axis, low, high] of [[0, c[0] - BOX.left, c[0] + BOX.right], [1, c[1] - BOX.up, c[1] + down]]) {
    const d = b[axis] - a[axis];
    if (Math.abs(d) < 1e-9) { if (a[axis] < low || a[axis] > high) return false; continue; }
    const one = (low - a[axis]) / d;
    const two = (high - a[axis]) / d;
    from = Math.max(from, Math.min(one, two));
    to = Math.min(to, Math.max(one, two));
  }
  return from < to;
}

export function layout(blocks, narrow) {
  const arrows = arrowsOf(blocks);
  const names = ['User', ...blocks.map((b) => b.name)];
  const index = new Map(names.map((n, i) => [n, i]));
  const type = new Map(blocks.map((b) => [b.name, b.type]));
  const count = names.length;
  // On a phone: rows of two, or of one in the middle, so that names stay readable and an arrow can pass beside a block.
  const wide = narrow ? CELL.w / 2 : CELL.w;
  const high = (narrow ? 172 : CELL.h) + (blocks.some((b) => b.type === 'Time') ? 24 : 0);
  const down = names.map((n) => downOf(type.get(n)));
  let rows = narrow ? Math.ceil(count * 0.75) : count <= 4 ? 2 : count <= 9 ? 3 : 4;
  let cols = narrow ? 3 : Math.max(3, Math.min(Math.ceil(count / rows) + 2, count <= 15 ? 5 : 7));
  const fixed = new Array(count).fill(null);
  if (!narrow) {
    blocks.forEach((b, i) => {
      if (!Array.isArray(b.position)) return;
      fixed[i + 1] = b.position;
      cols = Math.max(cols, b.position[0] + 1);
      rows = Math.max(rows, b.position[1] + 1);
    });
  }
  while (cols * rows < count) rows++;
  const lines = arrows.map((a) => [index.get(a.from), index.get(a.to)]);
  // Work leaves a Queue towards the Worker, although it is the Worker that asks.
  const flow = arrows.map((a, i) => (type.get(a.to) === 'Queue' && type.get(a.from) === 'Worker' ? [lines[i][1], lines[i][0]] : lines[i]));
  const at = (cell) => [(cell % cols) * wide, Math.floor(cell / cols) * high];

  function cost(places) {
    const p = places.map(at);
    let sum = 0;
    lines.forEach(([a, b], i) => {
      const dx = (p[b][0] - p[a][0]) / CELL.w;
      const dy = (p[b][1] - p[a][1]) / CELL.h;
      const long = Math.hypot(dx, dy);
      sum += (a === 0 && !narrow ? Math.abs(long - 2) * 2 : long) * 2;    // room to see a crowd arrive
      if (dy < 0 && Math.abs(dx) < 0.5) sum += 1;             // it would meet the label below the shape
      if (dy > 0 && type.get(names[a]) === 'Time') sum += 12;  // it would have to start below the lines under Time
      for (let c = 0; c < count; c++) if (c !== a && c !== b && throughBox(p[a], p[b], p[c], down[c])) sum += 60;
      for (let j = i + 1; j < lines.length; j++) {
        const [c, d] = lines[j];
        if (a !== c && a !== d && b !== c && b !== d) { if (cross(p[a], p[b], p[c], p[d])) sum += 14; continue; }
        const hub = a === c || a === d ? a : b;                // two arrows leaving one block almost together
        const one = p[a === hub ? b : a];
        const two = p[c === hub ? d : c];
        const angle = Math.abs(Math.atan2(one[1] - p[hub][1], one[0] - p[hub][0]) - Math.atan2(two[1] - p[hub][1], two[0] - p[hub][0]));
        if (Math.min(angle, 2 * Math.PI - angle) < 0.3) sum += 10;
      }
    });
    if (narrow) {
      for (let a = 0; a < count; a++) for (let b = a + 1; b < count; b++) if (p[a][1] === p[b][1] && Math.abs(p[a][0] - p[b][0]) < CELL.w) sum += 300;
      sum += Math.max(...p.map((q) => q[1])) / high * 3;
      for (let a = 1; a < count; a++) if (p[a][1] <= p[0][1]) sum += 25;      // people read from the top: the User comes first
    }
    for (const [a, b] of flow) {
      const forward = narrow ? (p[b][1] - p[a][1]) / CELL.h : (p[b][0] - p[a][0]) / CELL.w;
      if (forward < 0) sum += 4 - forward; else if (forward === 0) sum += 1.5;
    }
    if (!fixed[0]) sum += (narrow ? p[0][1] / CELL.h : p[0][0] / CELL.w) * 8;
    if (!fixed[0] && !narrow) sum += p[0][1] / CELL.h * 3;     // people read from the top left
    return sum;
  }

  let seed = 7;                      // the same design always gets the same drawing
  const random = () => { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; };
  let best = null;
  let least = Infinity;
  function search(attempts, turns, cooling) {
    for (let attempt = 0; attempt < attempts; attempt++) {
      const cells = Array.from({ length: cols * rows }, (_, i) => i);
      for (let i = cells.length - 1; i > 0; i--) { const j = Math.floor(random() * (i + 1)); [cells[i], cells[j]] = [cells[j], cells[i]]; }
      fixed.forEach((f, i) => { if (f) { const j = cells.indexOf(f[1] * cols + f[0]); [cells[i], cells[j]] = [cells[j], cells[i]]; } });
      let now = cost(cells.slice(0, count));
      for (let turn = 0, heat = 20; turn < turns; turn++, heat *= cooling) {
        const i = Math.floor(random() * count);
        const j = Math.floor(random() * cells.length);
        if (i === j || fixed[i] || (j < count && fixed[j])) continue;
        [cells[i], cells[j]] = [cells[j], cells[i]];
        const then = cost(cells.slice(0, count));
        if (then <= now || random() < Math.exp((now - then) / heat)) now = then;
        else [cells[i], cells[j]] = [cells[j], cells[i]];
        if (now < least - 1e-9) { least = now; best = cells.slice(0, count); }
      }
    }
  }
  const blocked = (places) => {          // does an arrow pass through a block?
    const p = places.map(at);
    return lines.some(([a, b]) => p.some((c, i) => i !== a && i !== b && throughBox(p[a], p[b], c, down[i])));
  };
  search(10, 4000, 0.9985);
  // A phone has few places, and a quick search can miss the clean drawing. Only then is it looked for longer.
  if (narrow && blocked(best)) search(5, 12000, 0.9995);
  const places = best.map(at);
  const xs = places.map((p) => p[0]);
  const ys = places.map((p) => p[1]);
  const left = Math.min(...xs) - CELL.w / 2;
  const top = Math.min(...ys) - BOX.up - 16;
  return {
    arrows, cost: least,
    at: new Map(names.map((n, i) => [n, { x: places[i][0] - left, y: places[i][1] - top }])),
    width: Math.max(...xs) - left + CELL.w / 2,
    height: Math.max(...ys.map((y, i) => y + down[i])) - top + 12,
  };
}
