import { downOf } from './layout.js';

// The ten shapes of the course, and their colours. Each is drawn around 0,0, about 150 wide and 92 high.

export const KIND = {
  'Service': 'task', 'Worker': 'task',
  'Key-Value Store': 'storage', 'File Store': 'storage', 'Queue': 'storage', 'Relational Database': 'storage', 'Vector Database': 'storage',
  'User': 'outside', 'External Service': 'outside', 'Time': 'outside',
};

const NS = 'http://www.w3.org/2000/svg';
export function svg(tag, attributes = {}, ...inside) {
  const node = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attributes)) if (v !== null && v !== undefined) node.setAttribute(k, v);
  node.append(...inside.flat(4));
  return node;
}
const path = (d, more = {}) => svg('path', { d, ...more });
const line = (d) => path(d, { class: 'inner' });

const SHAPES = {
  // rectangle
  'Service': () => [svg('rect', { x: -75, y: -46, width: 150, height: 92, rx: 5 })],
  // trapezoid
  'Worker': () => [path('M-56,-46 H56 L80,46 H-80 Z')],
  // diamond
  'Key-Value Store': () => [path('M0,-54 L84,0 L0,54 L-84,0 Z')],
  // pentagon
  'File Store': () => [path('M0,-54 L76,-10 L48,48 H-48 L-76,-10 Z')],
  // stacked rectangles: the lower two hold the line, fifteen places each
  'Queue': () => [svg('rect', { x: -78, y: -46, width: 156, height: 44, rx: 3 }), svg('rect', { x: -78, y: -2, width: 156, height: 24, rx: 3 }),
    svg('rect', { x: -78, y: 22, width: 156, height: 24, rx: 3 })],
  // cylinder
  'Relational Database': () => [path('M-68,-36 V36 A68,13 0 0 0 68,36 V-36 A68,13 0 0 0 -68,-36 Z'), line('M-68,-36 A68,13 0 0 0 68,-36')],
  // cube
  'Vector Database': () => [path('M-62,-26 L-38,-50 H62 V26 L38,50 H-62 Z'), line('M-62,-26 H38 V50 M38,-26 L62,-50')],
  // smiley
  'User': () => [svg('circle', { r: 46 }), svg('circle', { cx: -16, cy: -12, r: 5, class: 'dark' }), svg('circle', { cx: 16, cy: -12, r: 5, class: 'dark' }),
    path('M-23,10 Q0,36 23,10', { class: 'smile' })],
  // cloud
  'External Service': () => [path('M-50,42 C-90,42 -92,2 -58,-4 C-62,-36 -20,-52 0,-32 C18,-58 64,-46 60,-10 C92,-6 90,42 52,42 Z')],
  // hourglass
  'Time': () => [path('M-40,-48 H40 C40,-18 8,-8 8,0 C8,8 40,18 40,48 H-40 C-40,18 -8,8 -8,0 C-8,-8 -40,-18 -40,-48 Z'), line('M-46,-48 H46 M-46,48 H46')],
};

export const shape = (type) => svg('g', { class: 'shape ' + (KIND[type] || 'task') }, (SHAPES[type] || SHAPES.Service)());

// How far from the centre an arrow in the direction x,y stops, for the shape and the label below it.
export function edgeOf(type, x, y, labelWidth) {
  const ax = Math.abs(x);
  const ay = Math.abs(y);
  let out;
  if (type === 'Key-Value Store') out = 1 / (ax / 84 + ay / 54);
  else if (type === 'User') out = 46;
  else if (type === 'External Service') out = 1 / Math.hypot(ax / 82, ay / 46);
  else if (type === 'Time') out = Math.min(44 / (ax || 1e-9), 48 / (ay || 1e-9));
  else out = Math.min((type === 'Relational Database' ? 68 : 76) / (ax || 1e-9), (y < 0 ? 47 : 50) / (ay || 1e-9));
  if (y > 0) {
    const half = labelWidth / 2 + 13;
    const enters = 50 / y;
    if (ax * enters < half) out = Math.max(out, Math.min(downOf(type) / y, half / (ax || 1e-9)));
  }
  return out;
}
