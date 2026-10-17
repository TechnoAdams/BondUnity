/* Boolean operations on closed vector shapes (rect / ellipse / closed
   line-pen-poly), powered by martinez-polygon-clipping. Ellipses become
   48-gons; rectangle corner radius is approximated away (documented).
   Result keeps the FIRST selected node's fill/stroke. */

import { union, intersection, diff, xor } from 'martinez-polygon-clipping';
import { nid, fillOf, strokeOf, strokeWOf } from './store.js';

const ringArea = (ring) => {
  let a = 0;
  for (let i = 0; i + 1 < ring.length; i++) a += ring[i][0] * ring[i + 1][1] - ring[i + 1][0] * ring[i][1];
  return a / 2;
};
// GeoJSON wants outer rings counter-clockwise.
const ccw = (ring) => (ringArea(ring) < 0 ? [...ring].reverse() : ring);

function nodeRing(s) {
  if (s.type === 'rect') {
    const { x = 0, y = 0 } = s.transform || {};
    const w = s.size?.width || 0, h = s.size?.height || 0;
    if (w < 2 || h < 2) return null;
    return ccw([[x, y], [x + w, y], [x + w, y + h], [x, y + h], [x, y]]);
  }
  if (s.type === 'ellipse') {
    const w = s.size?.width || 0, h = s.size?.height || 0;
    if (w < 2 || h < 2) return null;
    const cx = (s.transform?.x || 0) + w / 2, cy = (s.transform?.y || 0) + h / 2;
    const pts = [];
    for (let i = 0; i < 48; i++) {
      const a = (Math.PI * 2 * i) / 48;
      pts.push([cx + (w / 2) * Math.cos(a), cy + (h / 2) * Math.sin(a)]);
    }
    pts.push([...pts[0]]);
    return ccw(pts);
  }
  if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
    if (!s.closed) return null;
    const src = s.points || [];
    if (src.length < 6) return null;
    const ring = [];
    for (let i = 0; i + 1 < src.length; i += 2) ring.push([src[i], src[i + 1]]);
    ring.push([...ring[0]]);
    if (Math.abs(ringArea(ring)) < 4) return null;
    return ccw(ring);
  }
  return null; // text / image / open paths can't participate
}

const OPS = { union, subtract: diff, intersect: intersection, exclude: xor };
export const BOOL_LABEL = { union: 'Union', subtract: 'Subtract', intersect: 'Intersect', exclude: 'Exclude' };

/**
 * Combine selected closed shapes. Returns { nodes, label, selectId }
 * or { error } when fewer than 2 eligible shapes are selected.
 */
export function booleanOp(nodes, ids, op) {
  const fn = OPS[op];
  if (!fn) return { error: 'Unknown operation' };
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const sel = (ids || []).map((id) => byId.get(id)).filter(Boolean);
  const eligible = sel.filter((s) => !s.locked && nodeRing(s));
  if (eligible.length < 2) {
    return { error: 'Select 2+ unlocked closed shapes (rect, ellipse, or closed path).' };
  }
  try {
    let acc = [nodeRing(eligible[0])];
    for (let i = 1; i < eligible.length; i++) {
      acc = fn(acc, [nodeRing(eligible[i])]) || [];
      if (!acc.length) break;
    }
    if (!acc.length) return { error: 'Operation erased everything.' };
    // largest outer ring wins (holes are dropped — documented limit)
    let best = acc[0][0], bestA = 0;
    for (const poly of acc) {
      const a = Math.abs(ringArea(poly[0]));
      if (a > bestA) { bestA = a; best = poly[0]; }
    }
    const flat = [];
    for (const [px, py] of best) flat.push(Math.round(px * 100) / 100, Math.round(py * 100) / 100);
    const first = eligible[0];
    const out = {
      id: nid('n'), type: 'poly', name: BOOL_LABEL[op] || op,
      parentId: first.parentId ?? null, children: [],
      transform: { x: 0, y: 0, rotation: 0, scaleX: 1, scaleY: 1 },
      size: { width: 0, height: 0 },
      fills: [{ color: fillOf(first) }], strokes: [{ color: strokeOf(first), width: strokeWOf(first) }],
      effects: [], opacity: first.opacity ?? 1, blendMode: 'normal',
      constraints: { horizontal: 'left', vertical: 'top' },
      locked: false, visible: true, closed: true, points: flat,
    };
    const gone = new Set(eligible.map((s) => s.id));
    const kept = nodes
      .filter((n) => !gone.has(n.id))
      .map((n) => (n.children?.length ? { ...n, children: n.children.filter((c) => !gone.has(c)) } : n));
    // insert result where the first consumed node was
    const at = Math.max(0, nodes.findIndex((n) => n.id === eligible[0].id));
    kept.splice(Math.min(at, kept.length), 0, out);
    if (out.parentId) {
      const pi = kept.findIndex((n) => n.id === out.parentId);
      if (pi >= 0 && !kept[pi].children.includes(out.id)) {
        kept[pi] = { ...kept[pi], children: [...kept[pi].children, out.id] };
      }
    }
    return { nodes: kept, label: 'Boolean ' + (BOOL_LABEL[op] || op), selectId: out.id };
  } catch (e) {
    return { error: 'Boolean failed: ' + (e?.message || e) };
  }
}
