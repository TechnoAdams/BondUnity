import { useState, useRef, useCallback } from 'react';

let uidCounter = 0;
export const nid = (p = 's') =>
  `${p}_${Date.now().toString(36)}_${uidCounter++}`;

export const ART = { x: 0, y: 0, w: 1200, h: 800 };

const SAVE_KEY = 'bucanva_save_v2';
const LEGACY_KEY = 'bucanva_save_v1';

/* ================= §2 node model =================
   Flat z-ordered array (bottom → top). Phase 0 is flat: every node has
   parentId null + children []. Phase 1 nesting reuses these fields. */
export function makeNode(type, attrs = {}) {
  // Unknown attrs (points, text, src, dash, shadow, …) ride along as extras —
  // never silently dropped (dropping them broke drawing entirely).
  const {
    id, name, x, y, width, height, fill, stroke, strokeWidth, opacity, rotation,
    extra, type: _t, parentId: _p, children: _c, transform: _tr, size: _sz,
    fills: _f, strokes: _st, ...rest
  } = attrs;
  return {
    id: attrs.id || nid('n'),
    type,
    name: attrs.name || type,
    parentId: null,
    children: [],
    transform: {
      x: attrs.x || 0,
      y: attrs.y || 0,
      rotation: attrs.rotation || 0,
      scaleX: 1,
      scaleY: 1,
    },
    size: { width: attrs.width || 0, height: attrs.height || 0 },
    fills: attrs.fill != null ? [{ color: attrs.fill }] : [],
    strokes: [{ color: attrs.stroke || '#000000', width: attrs.strokeWidth || 0 }],
    effects: [],
    opacity: attrs.opacity ?? 1,
    blendMode: 'normal',
    constraints: { horizontal: 'left', vertical: 'top' },
    locked: false,
    visible: true,
    // type-specific extras live alongside the core (points, text, src, dash, shadow …)
    ...rest,
    ...(extra || {}),
  };
}

/* ---- accessors (single choke point for the fills[]/strokes[] shape) ---- */
export const fillOf = (n) => n.fills?.[0]?.color ?? '#111111';
export const strokeOf = (n) => n.strokes?.[0]?.color ?? '#000000';
export const strokeWOf = (n) => n.strokes?.[0]?.width ?? 0;
export const withFill = (n, color) => ({ ...n, fills: [{ color }] });
export const withStroke = (n, patch) => ({
  ...n,
  strokes: [{ color: strokeOf(n), width: strokeWOf(n), ...patch }],
});
export const patchNode = (n, patch) => {
  let out = { ...n };
  if (patch.fill !== undefined) out = withFill(out, patch.fill);
  if (patch.stroke !== undefined || patch.strokeWidth !== undefined) {
    const sp = {};
    if (patch.stroke !== undefined) sp.color = patch.stroke;
    if (patch.strokeWidth !== undefined) sp.width = patch.strokeWidth;
    out = withStroke(out, sp);
  }
  if (patch.x !== undefined || patch.y !== undefined || patch.rotation !== undefined) {
    out.transform = { ...out.transform };
    if (patch.x !== undefined) out.transform.x = patch.x;
    if (patch.y !== undefined) out.transform.y = patch.y;
    if (patch.rotation !== undefined) out.transform.rotation = patch.rotation;
  }
  if (patch.width !== undefined || patch.height !== undefined) {
    out.size = { ...out.size };
    if (patch.width !== undefined) out.size.width = patch.width;
    if (patch.height !== undefined) out.size.height = patch.height;
  }
  const rest = { ...patch };
  delete rest.fill; delete rest.stroke; delete rest.strokeWidth;
  delete rest.x; delete rest.y; delete rest.rotation;
  delete rest.width; delete rest.height;
  return { ...out, ...rest };
};

/* ---- v1 (flat-field shapes) → v2 (nodes) migration ---- */
function migrateShape(s) {  const extra = {};
  for (const k of ['points', 'text', 'fontSize', 'fontFamily', 'align', 'cornerRadius', 'src']) {
    if (s[k] !== undefined) extra[k] = s[k];
  }
  const n = makeNode(s.type, {
    id: s.id,
    name: s.name,
    x: s.x || 0,
    y: s.y || 0,
    width: s.width || 0,
    height: s.height || 0,
    fill: s.fill,
    stroke: s.stroke,
    strokeWidth: s.strokeWidth,
    opacity: s.opacity,
    rotation: s.rotation,
    extra,
  });
  n.locked = !!s.locked;
  n.visible = s.visible !== false;
  return n;
}

const NTYPES = ['frame', 'rect', 'ellipse', 'line', 'text', 'vector', 'component', 'instance', 'image', 'pen', 'poly'];
const fnum = (v, d) => (typeof v === 'number' && isFinite(v) ? v : d);

/** Repair-or-drop: guarantees every loaded node is renderable.
    Fixes the whole class of "cannot read properties of undefined" crashes
    from corrupt/legacy saves (e.g. line nodes without points). */
export function sanitizeNode(raw) {
  if (!raw || typeof raw !== 'object' || !NTYPES.includes(raw.type)) return null;
  const n = { ...raw };
  n.id = typeof n.id === 'string' && n.id ? n.id : nid('n');
  n.name = typeof n.name === 'string' && n.name ? n.name : n.type;
  n.parentId = n.parentId ?? null;
  n.children = Array.isArray(n.children) ? n.children : [];
  const t = n.transform && typeof n.transform === 'object' ? n.transform : {};
  n.transform = {
    x: fnum(t.x, 0), y: fnum(t.y, 0), rotation: fnum(t.rotation, 0),
    scaleX: 1, scaleY: 1,
  };
  const z = n.size && typeof n.size === 'object' ? n.size : {};
  n.size = { width: Math.max(0, fnum(z.width, 0)), height: Math.max(0, fnum(z.height, 0)) };
  if (!Array.isArray(n.fills)) n.fills = n.fill != null ? [{ color: String(n.fill) }] : [];
  delete n.fill;
  const s0 = (Array.isArray(n.strokes) && n.strokes[0]) || {};
  n.strokes = [{
    color: typeof (n.stroke ?? s0.color) === 'string' ? (n.stroke ?? s0.color) : '#000000',
    width: Math.max(0, fnum(n.strokeWidth ?? s0.width, 0)),
  }];
  delete n.stroke; delete n.strokeWidth;
  if (!Array.isArray(n.effects)) n.effects = [];
  n.opacity = Math.min(1, Math.max(0.02, fnum(n.opacity, 1)));
  if (typeof n.blendMode !== 'string') n.blendMode = 'normal';
  if (!n.constraints || typeof n.constraints !== 'object') n.constraints = { horizontal: 'left', vertical: 'top' };
  n.locked = !!n.locked;
  n.visible = n.visible !== false;
  if (n.dash != null && !Array.isArray(n.dash)) delete n.dash;
  if (n.type === 'line' || n.type === 'pen' || n.type === 'poly') {
    const pts = Array.isArray(n.points) ? n.points.filter((p) => typeof p === 'number' && isFinite(p)) : [];
    if (pts.length < 4) return null;
    n.points = pts;
    n.transform.x = 0; n.transform.y = 0;
  }
  if (n.type === 'text') {
    n.text = String(n.text ?? 'Text');
    n.fontSize = Math.min(400, Math.max(6, fnum(n.fontSize, 32)));
  }
  if (n.type === 'image') {
    if (typeof n.src !== 'string' || !n.src) return null;
  }
  return n;
}

export function loadSaved() {
  try {
    const raw2 = localStorage.getItem(SAVE_KEY);
    if (raw2) {
      return normalizeDoc(JSON.parse(raw2));
    }
  } catch { /* fall through to legacy */ }
  try {
    const raw1 = localStorage.getItem(LEGACY_KEY);
    if (raw1) {
      return normalizeDoc(JSON.parse(raw1));
    }
  } catch { /* corrupted save → fresh canvas */ }
  return null;
}

/** Normalize an imported/opened doc → { name, bg, art, models, styles, nodes }. */
export function normalizeDoc(d) {
  if (!d) throw new Error('bad file');
  const art = (d.art && d.art.w > 50 && d.art.h > 50)
    ? { x: 0, y: 0, w: Math.round(d.art.w), h: Math.round(d.art.h) }
    : undefined;
  const models = Array.isArray(d.models)
    ? d.models.filter((m) => m && typeof m.id === 'string' && typeof m.kind === 'string')
    : undefined;
  const styles = d.styles ? validStyles(d.styles) : undefined;
  if (Array.isArray(d.nodes)) {
    return { name: d.name, bg: d.bg, art, models, styles, nodes: repairTree(d.nodes.map(sanitizeNode).filter(Boolean)) };
  }
  if (Array.isArray(d.shapes)) {
    return { name: d.name, bg: d.bg, art, models, styles, nodes: repairTree(d.shapes.map(migrateShape).map(sanitizeNode).filter(Boolean)) };
  }
  throw new Error('bad file');
}

/* ================= tree helpers (frames/groups, Phase 1) ================= */

/** All ids in the given subtrees (roots + descendants), cycle-safe. */
export function subtreeIds(nodes, ids) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const out = [];
  const seen = new Set();
  const stack = [...(ids || [])];
  while (stack.length) {
    const id = stack.pop();
    if (seen.has(id)) continue;
    seen.add(id);
    const n = byId.get(id);
    if (!n) continue;
    out.push(id);
    if (Array.isArray(n.children) && n.children.length) stack.push(...n.children);
  }
  return out;
}

/** Patches shifting whole subtrees by (dx,dy). Lines bake into points. */
export function shiftSubtree(nodes, ids, dx, dy) {
  if (!dx && !dy) return {};
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const patches = {};
  for (const id of subtreeIds(nodes, ids)) {
    const s = byId.get(id);
    if (!s) continue;
    if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
      patches[id] = { points: (s.points || []).map((p, i) => (i % 2 === 0 ? p + dx : p + dy)) };
    } else {
      patches[id] = { x: (s.transform?.x || 0) + dx, y: (s.transform?.y || 0) + dy };
    }
  }
  return patches;
}

/** Absorb a frame's own transform into itself + descendants (scale/rotate/translate). */
export function absorbFrameTransform(nodes, frameId, t) {
  const { sx = 1, sy = 1, rot = 0, dx = 0, dy = 0 } = t || {};
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const frame = byId.get(frameId);
  if (!frame) return {};
  const patches = {};
  const fw = frame.size?.width || 0, fh = frame.size?.height || 0;
  const fx = (frame.transform?.x || 0) + fw / 2, fy = (frame.transform?.y || 0) + fh / 2;
  const ang = ((rot || 0) * Math.PI) / 180;
  const cos = Math.cos(ang), sin = Math.sin(ang);
  const mapPt = (px, py) => {
    let qx = frame.transform.x + (px - frame.transform.x) * sx + dx;
    let qy = frame.transform.y + (py - frame.transform.y) * sy + dy;
    if (ang) {
      const rx = qx - fx, ry = qy - fy;
      qx = fx + rx * cos - ry * sin;
      qy = fy + rx * sin + ry * cos;
    }
    return [qx, qy];
  };
  for (const id of subtreeIds(nodes, [frameId])) {
    const s = byId.get(id);
    if (!s) continue;
    if (id === frameId) {
      patches[id] = {
        x: (frame.transform?.x || 0) + dx,
        y: (frame.transform?.y || 0) + dy,
        width: Math.max(4, fw * sx),
        height: Math.max(4, fh * sy),
        rotation: 0,
      };
      continue;
    }
    if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
      const pts = [];
      const src = s.points || [];
      for (let i = 0; i + 1 < src.length; i += 2) {
        const [qx, qy] = mapPt(src[i], src[i + 1]);
        pts.push(qx, qy);
      }
      patches[id] = { points: pts };
      continue;
    }
    const cx = (s.transform?.x || 0) + (s.size?.width || 0) / 2;
    const cy = (s.transform?.y || 0) + (s.size?.height || 0) / 2;
    const [qx, qy] = mapPt(cx, cy);
    const p = {
      x: qx - ((s.size?.width || 0) * sx) / 2,
      y: qy - ((s.size?.height || 0) * sy) / 2,
      width: Math.max(1, (s.size?.width || 0) * sx),
      height: Math.max(1, (s.size?.height || 0) * sy),
      rotation: ((s.transform?.rotation || 0) + rot) % 360,
    };
    if (s.type === 'text' && Math.abs(sx - 1) > 0.001) p.fontSize = Math.min(400, Math.max(6, (s.fontSize || 32) * sx));
    if (s.strokeWidth) p.strokeWidth = Math.max(0, s.strokeWidth * sx);
    patches[id] = p;
  }
  return patches;
}

/** Deep-clone subtrees with fresh ids, offset, and remapped parent/children. */
export function cloneSubtrees(nodes, ids, dx = 24, dy = 24) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const roots = (ids || []).filter((id) => byId.has(id));
  const idMap = new Map();
  const getNew = (old) => {
    if (!idMap.has(old)) idMap.set(old, nid('n'));
    return idMap.get(old);
  };
  roots.forEach((id) => subtreeIds(nodes, [id]).forEach(getNew));
  const clones = [];
  for (const old of idMap.keys()) {
    const s = byId.get(old);
    const c = JSON.parse(JSON.stringify(s));
    c.id = getNew(old);
    c.name = (s.name || s.type) + ' copy';
    c.parentId = s.parentId && idMap.has(s.parentId) ? getNew(s.parentId) : null;
    c.children = (s.children || []).filter((k) => idMap.has(k)).map(getNew);
    if (c.type === 'line' || c.type === 'pen' || c.type === 'poly') {
      c.points = (c.points || []).map((p, i) => (i % 2 === 0 ? p + dx : p + dy));
    } else {
      c.transform = { ...c.transform, x: (c.transform?.x || 0) + dx, y: (c.transform?.y || 0) + dy };
    }
    clones.push(c);
  }
  const rootClones = roots.map((id) => clones.find((c) => c.id === getNew(id)));
  return { clones, rootClones };
}

/** Remove whole subtrees. Returns { nodes, removed }. */
export function deleteSubtrees(nodes, ids) {
  const gone = new Set(subtreeIds(nodes, ids));
  if (!gone.size) return { nodes, removed: 0 };
  const kept = nodes
    .filter((n) => !gone.has(n.id))
    .map((n) => (n.children && n.children.length
      ? { ...n, children: n.children.filter((c) => !gone.has(c)) }
      : n));
  return { nodes: kept, removed: gone.size };
}

/** Tree-aware move: onto a frame reparents inside; otherwise reorder within target's level. */
export function moveNode(nodes, dragId, targetId) {
  if (dragId === targetId) return nodes;
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const drag = byId.get(dragId), target = byId.get(targetId);
  if (!drag || !target) return nodes;
  if (subtreeIds(nodes, [dragId]).includes(targetId)) return nodes; // no dropping into own descendant
  const strip = (arr, id) => arr.filter((n) => n.id !== id);
  let rest = strip(nodes, dragId).map((n) => ({
    ...n,
    children: (n.children || []).filter((c) => c !== dragId),
  }));
  const moved = { ...drag, parentId: target.parentId ?? null };
  if (target.type === 'frame') {
    rest = rest.map((n) => (n.id === targetId
      ? { ...n, children: [...(n.children || []), dragId] }
      : n));
    moved.parentId = targetId;
    const ti = rest.findIndex((n) => n.id === targetId);
    rest.splice(ti + 1, 0, moved);
    return rest;
  }
  const ti = rest.findIndex((n) => n.id === targetId);
  rest.splice(ti < 0 ? rest.length : ti, 0, moved);
  if (target.parentId) {
    rest = rest.map((n) => (n.id === target.parentId && !(n.children || []).includes(dragId)
      ? { ...n, children: [...(n.children || []), dragId] }
      : n));
  }
  return rest;
}

/** Sum of ancestor frame positions (model space). Ancestors never move mid-gesture. */
export function frameOffset(nodes, node) {
  if (!node) return { x: 0, y: 0 };
  const byId = new Map(nodes.map((n) => [n.id, n]));
  let x = 0, y = 0;
  let cur = node;
  const seen = new Set();
  while (cur && cur.parentId && !seen.has(cur.parentId)) {
    seen.add(cur.parentId);
    const p = byId.get(cur.parentId);
    if (!p) break;
    x += p.transform?.x || 0;
    y += p.transform?.y || 0;
    cur = p;
  }
  return { x, y };
}

/** Absolute canvas position of a (possibly nested) node. */
export function absXY(nodes, node) {
  if (!node) return { x: 0, y: 0 };
  const o = frameOffset(nodes, node);
  return { x: (node.transform?.x || 0) + o.x, y: (node.transform?.y || 0) + o.y };
}

/** Repair parent/children consistency after load. */export function repairTree(nodes) {
  const ids = new Set(nodes.map((n) => n.id));
  return nodes.map((n) => {
    const kids = (n.children || []).filter((c) => ids.has(c) && c !== n.id);
    const inKids = nodes.some((p) => (p.children || []).includes(n.id));
    return { ...n, children: kids, parentId: inKids ? (n.parentId ?? null) : null };
  });
}

/* ================= shared styles / components / layout (Phase 2) ================= */

export const emptyStyles = () => ({ colors: [], texts: [], effects: [] });

export function validStyles(st) {
  if (!st || typeof st !== 'object') return emptyStyles();
  const arr = (v) => (Array.isArray(v) ? v : []);
  return { colors: arr(st.colors), texts: arr(st.texts), effects: arr(st.effects) };
}

/** Apply a {id: patch} map with instance-override routing. Returns new array. */
export function applyPatches(nodes, patches) {
  if (!patches) return nodes;
  let changed = false;
  const out = nodes.map((n) => {
    const p = patches[n.id];
    if (p === undefined) return n;
    changed = true;
    if (n.type === 'instance') return { ...n, overrides: { ...(n.overrides || {}), ...p } };
    return patchNode(n, p);
  });
  return changed ? out : nodes;
}

/** Ids whose references changed between two immutable states. */
export function diffIds(prev, next) {
  const pm = new Map(prev.map((n) => [n.id, n]));
  const out = [];
  for (const n of next) {
    if (pm.get(n.id) !== n) out.push(n.id);
  }
  return out;
}

/** Reparent dropped root nodes into the topmost frame under their center. */
export function applyReparent(nodes, movedIds) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  let next = nodes;
  let changed = false;
  for (const id of movedIds || []) {
    const n = byId.get(id);
    if (!n || n.parentId) continue;
    const bb = bboxOf(n);
    if (!bb) continue;
    const cx = bb.x + bb.w / 2, cy = bb.y + bb.h / 2;
    let host = null;
    for (let i = next.length - 1; i >= 0; i--) {
      const f = next[i];
      if (f.type !== 'frame' || f.id === id || f.visible === false) continue;
      if (subtreeIds(next, [id]).includes(f.id)) continue;
      const fx = f.transform?.x || 0, fy = f.transform?.y || 0;
      if (cx >= fx && cx <= fx + (f.size?.width || 0) && cy >= fy && cy <= fy + (f.size?.height || 0)) {
        host = f;
        break;
      }
    }
    if (!host) continue;
    changed = true;
    next = next.map((m) => {
      if (m.id === id) return { ...m, parentId: host.id };
      if (m.id === host.id) return { ...m, children: [...(m.children || []), id] };
      return m;
    });
  }
  return changed ? next : nodes;
}

/** Effective fill honoring a linked color style. */
export function effFill(n, styles) {
  if (n.fillStyleId && styles) {
    const st = styles.colors.find((c) => c.id === n.fillStyleId);
    if (st) return st.color;
  }
  return n.fills?.[0]?.color ?? '#111111';
}

/** Resolve an instance → effective node (component + variant patch + overrides). */
export function resolveInstance(nodes, inst, depth = 0) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const comp = byId.get(inst.componentId);
  if (!comp || comp.type !== 'component' || depth > 3) {
    return { ...inst, _broken: true };
  }
  const variant = (comp.variants || []).find((v) => v.id === inst.variant) || null;
  const merged = {
    ...JSON.parse(JSON.stringify(comp)),
    ...(variant ? JSON.parse(JSON.stringify(variant.patch || {})) : {}),
    ...(inst.overrides || {}),
  };
  merged.id = inst.id;
  merged.name = inst.name || comp.name;
  merged.type = 'instance';
  merged.componentId = inst.componentId;
  merged.variant = inst.variant;
  merged.parentId = inst.parentId;
  merged.children = [];
  merged._from = comp.id;
  delete merged.variants;
  return merged;
}

/** Materialize synthetic children for instances so nested trees render live. */
export function materializeInstances(nodes) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const out = [...nodes];
  const synth = [];
  const walk = (compChildren, instId, depth) => {
    if (depth > 3) return [];
    const ids = [];
    for (const cid of compChildren || []) {
      const c = byId.get(cid);
      if (!c) continue;
      const sid = instId + '::' + c.id;
      ids.push(sid);
      synth.push({ ...JSON.parse(JSON.stringify(c)), id: sid, parentId: instId, _synthetic: true });
      if (c.type === 'component' || c.type === 'instance' || c.type === 'frame') {
        const sub = c.type === 'instance'
          ? (resolveInstance(nodes, { ...c, id: sid, parentId: instId }, depth + 1).children || [])
          : (c.children || []);
        void sub;
      }
      if ((c.children || []).length && c.type !== 'instance') {
        for (const gc of c.children) {
          const g = byId.get(gc);
          if (!g) continue;
          const gsid = instId + '::' + g.id;
          ids.push(gsid);
          synth.push({ ...JSON.parse(JSON.stringify(g)), id: gsid, parentId: sid, _synthetic: true });
        }
      }
    }
    return ids;
  };
  for (const n of nodes) {
    if (n.type !== 'instance') continue;
    const comp = byId.get(n.componentId);
    if (!comp) continue;
    const resolved = resolveInstance(nodes, n);
    const idx = out.findIndex((x) => x.id === n.id);
    if (idx >= 0) out[idx] = { ...resolved, children: walk(comp.children, n.id, 0) };
  }
  return [...out, ...synth];
}

/** Apply shared styles → render-ready copies (geometry untouched). */
export function applyStyles(nodes, styles) {
  if (!styles) return nodes;
  let touched = false;
  const out = nodes.map((n) => {
    let c = n;
    if (n.fillStyleId) {
      const st = styles.colors.find((x) => x.id === n.fillStyleId);
      if (st && n.fills?.[0]?.color !== st.color) {
        c = { ...c, fills: [{ ...(c.fills?.[0] || {}), color: st.color }] };
        touched = true;
      }
    }
    if (n.textStyleId) {
      const st = styles.texts.find((x) => x.id === n.textStyleId);
      if (st) {
        const patch = {};
        for (const k of ['fontFamily', 'fontSize', 'align', 'lineHeight', 'letterSpacing']) {
          if (st[k] !== undefined && c[k] !== st[k]) patch[k] = st[k];
        }
        if (st.fill && fillOfNode(c) !== st.fill) patch._fillColor = st.fill;
        if (Object.keys(patch).length) {
          c = { ...c, ...patch };
          if (patch._fillColor) { c = { ...c, fills: [{ color: patch._fillColor }] }; delete c._fillColor; }
          touched = true;
        }
      }
    }
    if (n.effectStyleId) {
      const st = styles.effects.find((x) => x.id === n.effectStyleId);
      if (st && st.shadow && JSON.stringify(c.shadow) !== JSON.stringify(st.shadow)) {
        c = { ...c, shadow: { ...st.shadow } };
        touched = true;
      }
    }
    return c;
  });
  return touched ? out : nodes;
}

function fillOfNode(n) {
  return n.fills?.[0]?.color;
}

/* ---------- auto layout (flexbox-like stack pass) ---------- */
export function layoutFrame(nodes, frameId) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const frame = byId.get(frameId);
  if (!frame || frame.type !== 'frame' || !frame.layout || !frame.layout.mode) return {};
  const L = frame.layout;
  const gap = Math.max(0, L.gap || 0);
  const pad = { t: 0, r: 0, b: 0, l: 0, ...(L.pad || {}) };
  const kids = (frame.children || []).map((id) => byId.get(id)).filter((k) => k && k.visible !== false);
  if (!kids.length) return {};
  const fx = frame.transform?.x || 0, fy = frame.transform?.y || 0;
  const fw = frame.size?.width || 0, fh = frame.size?.height || 0;
  const horizontal = L.mode === 'h';
  const patches = {};
  let cursor = horizontal ? fx + pad.l : fy + pad.t;
  // cross size = frame inner box (fixed frames don't hug in v1)
  const innerCross = horizontal ? fh - pad.t - pad.b : fw - pad.l - pad.r;
  for (const k of kids) {
    const bb = bboxOf(k);
    const main = horizontal ? bb.w : bb.h;
    const cross = horizontal ? bb.h : bb.w;
    let cr = 0;
    if (L.align === 'center') cr = Math.max(0, (innerCross - cross) / 2);
    else if (L.align === 'end') cr = Math.max(0, innerCross - cross);
    if (horizontal) {
      patches[k.id] = linePatch(k, cursor, fy + pad.t + cr);
      cursor += main + gap;
    } else {
      patches[k.id] = linePatch(k, fx + pad.l + cr, cursor);
      cursor += main + gap;
    }
  }
  return patches;
}

function bboxOf(s) {
  if (!s) return { x: 0, y: 0, w: 0, h: 0 };
  if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
    const pts = s.points || [];
    if (pts.length < 4) return { x: 0, y: 0, w: 0, h: 0 };
    const xs = pts.filter((_, i) => i % 2 === 0), ys = pts.filter((_, i) => i % 2 === 1);
    const x0 = Math.min(...xs), y0 = Math.min(...ys);
    return { x: x0, y: y0, w: Math.max(...xs) - x0, h: Math.max(...ys) - y0 };
  }
  return { x: s.transform?.x || 0, y: s.transform?.y || 0, w: s.size?.width || 0, h: s.size?.height || 0 };
}

function linePatch(s, x, y) {
  if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
    const bb = bboxOf(s);
    return { points: (s.points || []).map((p, i) => (i % 2 === 0 ? p + (x - bb.x) : p + (y - bb.y))) };
  }
  return { x, y };
}

/** Run layout for every auto frame in the set (call after structural commits). */
export function enforceLayout(nodes, frameIds) {
  let patches = {};
  const seen = new Set();
  for (const fid of frameIds || []) {
    if (seen.has(fid)) continue;
    seen.add(fid);
    Object.assign(patches, layoutFrame(nodes, fid));
  }
  return patches;
}

/** Frames affected by a change set: changed frames + parents of changed nodes. */
export function affectedFrames(nodes, changedIds) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const out = new Set();
  for (const id of changedIds || []) {
    const n = byId.get(id);
    if (!n) continue;
    if (n.type === 'frame' && n.layout?.mode) out.add(id);
    if (n.parentId) {
      const p = byId.get(n.parentId);
      if (p && p.type === 'frame' && p.layout?.mode) out.add(p.id);
    }
  }
  return [...out];
}

/* ---------- constraints (applied on frame resize) ---------- */
export function constrainResize(nodes, frameId, newW, newH) {
  const byId = new Map(nodes.map((n) => [n.id, n]));
  const frame = byId.get(frameId);
  if (!frame) return {};
  const fx = frame.transform?.x || 0, fy = frame.transform?.y || 0;
  const ow = frame.size?.width || 0, oh = frame.size?.height || 0;
  const patches = { [frameId]: { width: Math.max(4, newW), height: Math.max(4, newH) } };
  for (const cid of frame.children || []) {
    const c = byId.get(cid);
    if (!c) continue;
    const con = c.constraints || { horizontal: 'left', vertical: 'top' };
    const bb = bboxOf(c);
    const p = {};
    // horizontal
    if (con.horizontal === 'right') {
      const mR = fx + ow - (bb.x + bb.w);
      p.x = fx + newW - mR - bb.w;
    } else if (con.horizontal === 'center') {
      const r = ow ? (bb.x + bb.w / 2 - fx) / ow : 0.5;
      p.x = fx + r * newW - bb.w / 2;
    } else if (con.horizontal === 'scale' && ow) {
      const k = newW / ow;
      Object.assign(p, scaleChild(c, bb, fx, fy, k, 1));
    } else if (con.horizontal === 'stretch') {
      const mL = bb.x - fx, mR = fx + ow - (bb.x + bb.w);
      p.x = fx + mL;
      if (c.type !== 'line' && c.type !== 'pen' && c.type !== 'poly') p.width = Math.max(1, newW - mL - mR);
    }
    // vertical
    if (con.vertical === 'bottom') {
      const mB = fy + oh - (bb.y + bb.h);
      p.y = fy + newH - mB - bb.h;
    } else if (con.vertical === 'center') {
      const r = oh ? (bb.y + bb.h / 2 - fy) / oh : 0.5;
      p.y = fy + r * newH - bb.h / 2;
    } else if (con.vertical === 'scale' && oh) {
      const k = newH / oh;
      Object.assign(p, scaleChild(c, bb, fx, fy, 1, k));
    } else if (con.vertical === 'stretch') {
      const mT = bb.y - fy, mB = fy + oh - (bb.y + bb.h);
      p.y = fy + mT;
      if (c.type !== 'line' && c.type !== 'pen' && c.type !== 'poly') p.height = Math.max(1, newH - mT - mB);
    }
    if (c.type === 'line' || c.type === 'pen' || c.type === 'poly') {
      // translate-only fallback already covered; scale handled above
      if (p.x === undefined && p.y === undefined) continue;
      const dx = (p.x ?? bb.x) - bb.x, dy = (p.y ?? bb.y) - bb.y;
      p.points = (c.points || []).map((v, i) => (i % 2 === 0 ? v + dx : v + dy));
      delete p.x; delete p.y; delete p.width; delete p.height;
    }
    if (Object.keys(p).length) patches[cid] = p;
  }
  return patches;
}

function scaleChild(c, bb, fx, fy, kx, ky) {
  const p = {};
  if (c.type === 'line' || c.type === 'pen' || c.type === 'poly') {
    p.points = (c.points || []).map((v, i) => (i % 2 === 0
      ? fx + (v - fx) * kx
      : fy + (v - fy) * ky));
    return p;
  }
  p.x = fx + (bb.x - fx) * kx;
  p.y = fy + (bb.y - fy) * ky;
  p.width = Math.max(1, bb.w * kx);
  p.height = Math.max(1, bb.h * ky);
  return p;
}

/* ================= §3 command history =================
   Entries are { label, before, after } holding immutable array REFERENCES.
   Structural sharing means an entry costs only the nodes it changed —
   unchanged nodes are shared, never copied. No full-document snapshots. */
const MAX_HISTORY = 100;

export function useHistory(initial) {
  const ref = useRef(initial);
  const [nodes, setNodes] = useState(initial);
  const past = useRef([]);
  const future = useRef([]);
  const transient = useRef(null); // { label, before } while a continuous gesture runs
  const [clock, setClock] = useState(0);
  const tick = () => setClock((c) => c + 1);

  const push = useCallback((label, before, after, mergeKey) => {
    if (before === after) return;
    const last = past.current[past.current.length - 1];
    if (
      mergeKey && last && last.mergeKey === mergeKey &&
      Date.now() - last.at < 1200
    ) {
      last.after = after; // coalesce rapid repeats (arrow nudges)
    } else {
      past.current.push({ label, before, after, mergeKey, at: Date.now() });
      if (past.current.length > MAX_HISTORY) past.current.shift();
    }
    future.current = [];
  }, []);

  /** Discrete command: exactly one history entry. */
  const commit = useCallback((label, next, opts = {}) => {
    transient.current = null; // a discrete command always closes any open gesture
    const before = ref.current;
    const val = typeof next === 'function' ? next(before) : next;
    if (val === before) return;
    push(label, before, val, opts.mergeKey);
    ref.current = val;
    setNodes(val);
    tick();
  }, [push]);

  /** Live preview during a continuous gesture (slider drag, typing): no entry yet. */
  const setLive = useCallback((next) => {
    const val = typeof next === 'function' ? next(ref.current) : next;
    ref.current = val;
    setNodes(val);
  }, []);

  /** Mark gesture start — captures the before-state once. */
  const beginTransient = useCallback((label) => {
    transient.current = { label, before: ref.current };
  }, []);

  /** Mark gesture end — collapses the whole gesture into one entry. */
  const endTransient = useCallback(() => {
    const t = transient.current;
    transient.current = null;
    if (!t) return;
    push(t.label, t.before, ref.current);
    tick();
  }, [push]);

  const undo = useCallback(() => {
    transient.current = null;
    if (!past.current.length) return;
    const e = past.current.pop();
    future.current.push(e);
    ref.current = e.before;
    setNodes(e.before);
    tick();
  }, []);

  const redo = useCallback(() => {
    if (!future.current.length) return;
    const e = future.current.pop();
    past.current.push(e);
    ref.current = e.after;
    setNodes(e.after);
    tick();
  }, []);

  const replaceAll = useCallback((val) => {
    transient.current = null;
    past.current = [];
    future.current = [];
    ref.current = val;
    setNodes(val);
    tick();
  }, []);

  return {
    nodes,
    commit,
    setLive,
    beginTransient,
    endTransient,
    undo,
    redo,
    replaceAll,
    canUndo: past.current.length > 0,
    canRedo: future.current.length > 0,
    // eslint-disable-next-line no-unused-vars
    _clock: clock,
  };
}

export function saveLocal(payload) {
  try {
    localStorage.setItem(SAVE_KEY, JSON.stringify({ ...payload, savedAt: Date.now() }));
    return true;
  } catch {
    return false;
  }
}
