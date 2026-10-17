/* Mini-plugin system. A plugin is { id, name, run(nodes, ctx) -> { nodes, label } | null }.
   Third-party code can register more at runtime via window.buCanvaPlugins.push(...).
   ctx = { center: {x, y} } — the current view center, for plugins that add content.
   Layout plugins move ROOT nodes only; nested children ride with their frames. */

import { nid, shiftSubtree } from './store.js';

const PALETTE = ['#2f81f7', '#a371f7', '#3fb950', '#f0883e', '#f85149', '#58a6ff', '#d2a8ff', '#7ee787'];

function cloneNodes(nodes) {
  return JSON.parse(JSON.stringify(nodes));
}

function nodeBox(n) {
  if (n.type === 'line' || n.type === 'pen' || n.type === 'poly') {
    const pts = n.points || [];
    if (pts.length < 4) return { x: 0, y: 0, w: 0, h: 0 };
    const xs = pts.filter((_, k) => k % 2 === 0), ys = pts.filter((_, k) => k % 2 === 1);
    const x0 = Math.min(...xs), y0 = Math.min(...ys);
    return { x: x0, y: y0, w: Math.max(...xs) - x0, h: Math.max(...ys) - y0 };
  }
  return { x: n.transform?.x || 0, y: n.transform?.y || 0, w: n.size?.width || 0, h: n.size?.height || 0 };
}

/** Move roots to targets; carry each moved subtree along by the same delta. */
function placeRoots(nodes, targets) {
  // targets: { id, x, y } desired top-left in absolute space
  const byId = new Map(nodes.map((n) => [n.id, n]));
  let out = cloneNodes(nodes);
  const byId2 = new Map(out.map((n) => [n.id, n]));
  for (const t of targets) {
    const cur = byId2.get(t.id);
    if (!cur || cur.parentId) continue;
    const bb = nodeBox(cur);
    const dx = t.x - bb.x, dy = t.y - bb.y;
    if (!dx && !dy) continue;
    const patches = shiftSubtree(out, [t.id], dx, dy);
    out = out.map((n) => {
      const p = patches[n.id];
      if (p === undefined) return n;
      const merged = { ...n };
      if (p.points) merged.points = p.points;
      if (p.x !== undefined) merged.transform = { ...merged.transform, x: p.x };
      if (p.y !== undefined) merged.transform = { ...merged.transform, y: p.y };
      return merged;
    });
    void byId;
  }
  return out;
}

export const BUILTIN_PLUGINS = [
  {
    id: 'grid', name: 'Arrange in grid',
    run(nodes) {
      const roots = nodes.filter((n) => !n.parentId);
      if (roots.length < 2) return null;
      const cols = Math.ceil(Math.sqrt(roots.length));
      const cell = 220;
      const targets = roots.map((n, i) => ({
        id: n.id,
        x: 60 + (i % cols) * cell,
        y: 60 + Math.floor(i / cols) * cell,
      }));
      return { nodes: placeRoots(nodes, targets), label: 'Plugin: arrange in grid' };
    },
  },
  {
    id: 'distribute', name: 'Distribute horizontally',
    run(nodes) {
      const roots = nodes.filter((n) => !n.parentId);
      if (roots.length < 3) return null;
      const boxes = roots.map((n) => ({ n, ...nodeBox(n) }));
      boxes.sort((a, b) => a.x - b.x);
      const first = boxes[0].x;
      const last = boxes[boxes.length - 1].x + boxes[boxes.length - 1].w;
      const totalW = boxes.reduce((s, b) => s + b.w, 0);
      const gap = boxes.length > 1 ? (last - first - totalW) / (boxes.length - 1) : 0;
      let cursor = first;
      const targets = boxes.map((b) => {
        const t = { id: b.n.id, x: cursor, y: b.y };
        cursor += b.w + Math.max(gap, 24);
        return t;
      });
      return { nodes: placeRoots(nodes, targets), label: 'Plugin: distribute horizontally' };
    },
  },
  {
    id: 'palette', name: 'Shuffle palette',
    run(nodes) {
      const out = cloneNodes(nodes);
      let i = Math.floor(Math.random() * PALETTE.length);
      let changed = false;
      for (const n of out) {
        if (Array.isArray(n.fills) && n.fills.length) {
          n.fills = [{ color: PALETTE[i % PALETTE.length] }];
          i++;
          changed = true;
        }
      }
      return changed ? { nodes: out, label: 'Plugin: shuffle palette' } : null;
    },
  },
  {
    id: 'lorem', name: 'Insert lorem text',
    run(nodes, ctx) {
      const c = (ctx && ctx.center) || { x: 600, y: 400 };
      const out = cloneNodes(nodes);
      out.push({
        id: nid('n'), type: 'text', name: 'Lorem ipsum', parentId: null, children: [],
        transform: { x: c.x - 220, y: c.y - 60, rotation: 0, scaleX: 1, scaleY: 1 },
        size: { width: 440, height: 0 },
        fills: [{ color: '#333333' }], strokes: [{ color: '#000000', width: 0 }],
        effects: [], opacity: 1, blendMode: 'normal',
        constraints: { horizontal: 'left', vertical: 'top' },
        locked: false, visible: true,
        text: 'Lorem ipsum dolor sit amet, consectetur adipiscing elit. Sed do eiusmod tempor incididunt.',
        fontSize: 20, fontFamily: 'Inter, system-ui, sans-serif', align: 'left',
      });
      return { nodes: out, label: 'Plugin: insert lorem' };
    },
  },
];

export function getPlugins() {
  const extra = (typeof window !== 'undefined' && Array.isArray(window.buCanvaPlugins))
    ? window.buCanvaPlugins
    : [];
  return [...BUILTIN_PLUGINS, ...extra];
}
