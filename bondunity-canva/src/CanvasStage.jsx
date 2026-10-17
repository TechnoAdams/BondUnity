import { useEffect, useRef, useState } from 'react';
import Konva from 'konva';
import {
  Stage, Layer, Rect, Ellipse, Line, Text, Group, Circle,
  Image as KImage, Transformer,
} from 'react-konva';
import { ART, fillOf, strokeOf, strokeWOf, frameOffset, subtreeIds, shiftSubtree, absorbFrameTransform } from './store';

/* ---------- view helpers (used by toolbar) ---------- */
export function zoomStage(stage, factor, onZoom) {
  if (!stage) return;
  const old = stage.scaleX();
  const next = Math.max(0.1, Math.min(5, old * factor));
  const ptr = { x: stage.width() / 2, y: stage.height() / 2 };
  const world = { x: (ptr.x - stage.x()) / old, y: (ptr.y - stage.y()) / old };
  stage.scale({ x: next, y: next });
  stage.position({ x: ptr.x - world.x * next, y: ptr.y - world.y * next });
  stage.batchDraw();
  if (onZoom) onZoom(Math.round(next * 100));
}

export function zoomFit(stage, onZoom, art) {
  if (!stage) return;
  const A = art || ART;
  const pad = 80;
  const s = Math.max(
    0.1,
    Math.min(3, (stage.width() - pad) / A.w, (stage.height() - pad) / A.h)
  );
  stage.scale({ x: s, y: s });
  stage.position({
    x: (stage.width() - A.w * s) / 2 - A.x * s,
    y: (stage.height() - A.h * s) / 2 - A.y * s,
  });
  stage.batchDraw();
  if (onZoom) onZoom(Math.round(s * 100));
}

export function zoomToSelection(stage, bbox, onZoom) {
  if (!stage || !bbox) return;
  const pad = 120;
  const s = Math.max(
    0.1,
    Math.min(4, (stage.width() - pad) / Math.max(bbox.w, 40), (stage.height() - pad) / Math.max(bbox.h, 40))
  );
  const cx = bbox.x + bbox.w / 2, cy = bbox.y + bbox.h / 2;
  stage.scale({ x: s, y: s });
  stage.position({ x: stage.width() / 2 - cx * s, y: stage.height() / 2 - cy * s });
  stage.batchDraw();
  if (onZoom) onZoom(Math.round(s * 100));
}

export function stageCenter(stage) {
  const s = stage.scaleX();
  return {
    x: (stage.width() / 2 - stage.x()) / s,
    y: (stage.height() / 2 - stage.y()) / s,
    scale: s,
  };
}

export function nodeBBox(s) {
  if (!s) return null;
  if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
    const pts = Array.isArray(s.points) ? s.points : [];
    if (pts.length < 4) return null;
    const xs = pts.filter((_, i) => i % 2 === 0), ys = pts.filter((_, i) => i % 2 === 1);
    const x0 = Math.min(...xs), y0 = Math.min(...ys);
    return { x: x0, y: y0, w: Math.max(...xs) - x0, h: Math.max(...ys) - y0 };
  }
  return { x: s.transform?.x || 0, y: s.transform?.y || 0, w: s.size?.width || 0, h: s.size?.height || 0 };
}

/* ---------- tiny image loader ---------- */
function useKonvaImage(src) {
  const [img, setImg] = useState(null);
  useEffect(() => {
    if (!src) return;
    const im = new window.Image();
    im.crossOrigin = 'anonymous';
    im.src = src;
    im.onload = () => setImg(im);
    im.onerror = () => setImg(null);
  }, [src]);
  return img;
}

function PlacedImage({ s, ox, oy, ...rest }) {
  const img = useKonvaImage(s.src);
  const nodeRef = useRef(null);
  const adj = s.imgAdj || {};
  const wantFilters = !!(adj.b || adj.c || adj.s);
  useEffect(() => {
    const n = nodeRef.current;
    if (n && img) {
      if (wantFilters) n.cache();
      else n.clearCache();
      n.getLayer()?.batchDraw();
    }
  }, [img, wantFilters, adj.b, adj.c, adj.s]);
  if (!img) return null;
  const filters = [];
  if (adj.b) filters.push(Konva.Filters.Brighten);
  if (adj.c) filters.push(Konva.Filters.Contrast);
  if (adj.s) filters.push(Konva.Filters.HSL);
  const { ref: parentRef, ...pass } = rest;
  return (
    <KImage
      image={img}
      x={s.transform.x - (ox || 0)} y={s.transform.y - (oy || 0)} width={s.size.width} height={s.size.height}
      filters={filters}
      brightness={adj.b || 0} contrast={adj.c || 0} saturation={adj.s || 0}
      ref={(n) => { nodeRef.current = n; if (parentRef) parentRef(n); }}
      {...pass}
    />
  );
}

/** Extra stroke/shadow props shared by every shaped node. */
function decoProps(s) {
  const out = {};
  if (Array.isArray(s.dash) && s.dash.length >= 2) out.dash = s.dash;
  const sh = s.shadow;
  if (sh && sh.on) {
    out.shadowColor = sh.color || '#000000';
    out.shadowBlur = sh.blur ?? 12;
    out.shadowOffsetX = sh.ox || 0;
    out.shadowOffsetY = sh.oy ?? 8;
    out.shadowOpacity = 0.45;
  }
  return out;
}

const DRAW_TOOLS = ['rect', 'ellipse', 'line', 'pen', 'text', 'frame'];
const GUIDE_COLOR = '#f85149';

export default function CanvasStage({
  shapes, selectedId, selectedIds, onSelect, onToggleSelect, tool,
  onCommitAdd, onCommitChange, onCommitMany, onLiveChange,
  onMarqueeSelect, onErase, onEditPoints,
  stageRef, spaceDown, onTextDblClick, imageRequest, onImagePlaced, editingId, editingPoints, setZoom, bg,
  snapGrid, apiRef, art,
}) {
  const A = art || ART;
  const selIds = selectedIds && selectedIds.length ? selectedIds : (selectedId ? [selectedId] : []);
  const wrapRef = useRef(null);
  const layerRef = useRef(null);
  const trRef = useRef(null);
  const nodeMap = useRef(new Map());
  const [size, setSize] = useState({ w: 800, h: 600 });
  const [drawing, setDrawing] = useState(null); // temp shape while dragging
  const [marq, setMarq] = useState(null); // lasso marquee in stage coords
  const [guides, setGuides] = useState({ v: [], h: [] }); // smart alignment guides (stage coords)
  const downAt = useRef(null);
  const dragRef = useRef(null); // { ids, startX, startY, off } for unified drag
  const shapeById = useRef(new Map());
  shapeById.current = new Map(shapes.map((s) => [s.id, s]));

  /* container size */
  useEffect(() => {
    const el = wrapRef.current;
    if (!el) return;
    const ro = new ResizeObserver(() => {
      setSize({ w: el.clientWidth, h: el.clientHeight });
    });
    ro.observe(el);
    setSize({ w: el.clientWidth, h: el.clientHeight });
    return () => ro.disconnect();
  }, []);

  /* fit artboard on first real size */
  const fitted = useRef(false);
  useEffect(() => {
    if (!fitted.current && size.w > 10 && stageRef.current) {
      fitted.current = true;
      zoomFit(stageRef.current, setZoom);
    }
  }, [size, stageRef, setZoom]);

  /* incoming image -> place at view center */
  useEffect(() => {
    if (!imageRequest || !stageRef.current) return;
    const c = stageCenter(stageRef.current);
    const maxW = 480;
    const k = Math.min(1, maxW / imageRequest.w);
    onCommitAdd({
      type: 'image',
      name: 'Image',
      x: c.x - (imageRequest.w * k) / 2,
      y: c.y - (imageRequest.h * k) / 2,
      width: imageRequest.w * k,
      height: imageRequest.h * k,
      src: imageRequest.src,
      opacity: 1, rotation: 0,
    });
    onImagePlaced();
  }, [imageRequest, stageRef, onCommitAdd, onImagePlaced]);

  /* expose node/stage access for animation + export */
  useEffect(() => {
    if (!apiRef) return;
    apiRef.current.getNode = (id) => nodeMap.current.get(id);
    apiRef.current.stage = () => stageRef.current;
    apiRef.current.layer = () => layerRef.current;
  });

  /* transformer binding (locked layers can't transform) */
  useEffect(() => {
    const tr = trRef.current;
    if (!tr) return;
    const ids = (selectedIds && selectedIds.length ? selectedIds : (selectedId ? [selectedId] : []))
      .filter((id) => id !== editingId)
      .filter((id) => { const sh = shapeById.current.get(id); return sh && !sh.locked; });
    tr.nodes(ids.map((id) => nodeMap.current.get(id)).filter(Boolean));
    tr.getLayer()?.batchDraw();
  });

  const stagePoint = () => {
    const st = stageRef.current;
    const p = st.getPointerPosition();
    const sc = st.scaleX();
    return { x: (p.x - st.x()) / sc, y: (p.y - st.y()) / sc };
  };

  /* ---------- pointer handlers ---------- */
  const onMouseDown = (e) => {
    downAt.current = { x: e.evt.clientX, y: e.evt.clientY };
    if (e.evt.button === 1) return;
    const onEmpty = e.target === e.target.getStage();
    if (tool === 'lasso' && onEmpty) {
      const p = stagePoint();
      setMarq({ x0: p.x, y0: p.y, x1: p.x, y1: p.y, additive: !!e.evt.shiftKey });
      return;
    }
    if (!DRAW_TOOLS.includes(tool)) return;
    if (!onEmpty) return; // draw only on empty canvas
    const p = stagePoint();
    if (tool === 'text') {
      onCommitAdd({
        type: 'text', name: 'Text', x: p.x, y: p.y, width: 320,
        text: 'Double-click to edit', fontSize: 32, fontFamily: 'Inter, system-ui, sans-serif',
        fill: '#111111', opacity: 1, rotation: 0,
      });
      return;
    }
    setDrawing(tool === 'pen'
      ? { type: 'pen', points: [p.x, p.y], stroke: '#111111', strokeWidth: 4, opacity: 1 }
      : { type: tool, x0: p.x, y0: p.y, x1: p.x, y1: p.y });
  };

  const onMouseMove = () => {
    if (marq) {
      const p = stagePoint();
      setMarq({ ...marq, x1: p.x, y1: p.y });
      return;
    }
    if (!drawing) return;
    const st = stageRef.current;
    if (!st) return;
    const p = stagePoint();
    if (drawing.type === 'pen') {
      setDrawing({ ...drawing, points: [...drawing.points, p.x, p.y] });
    } else {
      setDrawing({ ...drawing, x1: p.x, y1: p.y });
    }
  };

  const onMouseUp = (e) => {
    if (marq) {
      const m = marq;
      setMarq(null);
      const x = Math.min(m.x0, m.x1), y = Math.min(m.y0, m.y1);
      const w = Math.abs(m.x1 - m.x0), h = Math.abs(m.y1 - m.y0);
      if (w < 5 && h < 5) { if (!m.additive) onSelect(null); return; }
      const st = stageRef.current;
      const hits = [];
      for (const [id, nd] of nodeMap.current) {
        if (id.includes('::')) continue; // synthetic instance children: selected via their instance
        const sh = shapeById.current.get(id);
        if (!sh || sh.locked || sh.visible === false) continue;
        try {
          const r = nd.getClientRect({ relativeTo: st });
          if (r.x < x + w && r.x + r.width > x && r.y < y + h && r.y + r.height > y) hits.push(id);
        } catch { /* skip unmeasurable nodes */ }
      }
      onMarqueeSelect(hits, m.additive);
      return;
    }
    if (!drawing) return;
    const d = drawing;
    setDrawing(null);
    if (d.type === 'pen') {
      if (d.points.length < 4) return;
      onCommitAdd({
        type: 'pen', name: 'Drawing', x: 0, y: 0, points: d.points,
        stroke: d.stroke, strokeWidth: d.strokeWidth, opacity: 1, rotation: 0,
      });
      return;
    }
    const x = Math.min(d.x0, d.x1), y = Math.min(d.y0, d.y1);
    const w = Math.abs(d.x1 - d.x0), h = Math.abs(d.y1 - d.y0);
    if (d.type === 'line') {
      if (w < 4 && h < 4) return;
      onCommitAdd({
        type: 'line', name: 'Line', x: 0, y: 0,
        points: [d.x0, d.y0, d.x1, d.y1],
        stroke: '#111111', strokeWidth: 4, opacity: 1, rotation: 0,
      });
    } else {
      if (w < 4 || h < 4) return;
      if (d.type === 'frame') {
        onCommitAdd({
          type: 'frame', name: 'Frame', x, y, width: w, height: h,
          fill: '#ffffff', opacity: 1, rotation: 0, clip: true,
        });
        return;
      }
      onCommitAdd(d.type === 'rect'
        ? { type: 'rect', name: 'Rectangle', x, y, width: w, height: h, fill: '#2f81f7', stroke: '#1b4fa0', strokeWidth: 0, cornerRadius: 8, opacity: 1, rotation: 0 }
        : { type: 'ellipse', name: 'Ellipse', x, y, width: w, height: h, fill: '#a371f7', stroke: '#5b3fa0', strokeWidth: 0, opacity: 1, rotation: 0 });
    }
  };

  const onStageClick = (e) => {
    if (e.target !== e.target.getStage()) return;
    if (downAt.current) {
      const dx = e.evt.clientX - downAt.current.x;
      const dy = e.evt.clientY - downAt.current.y;
      if (dx * dx + dy * dy > 16) return; // was a pan drag, not a click
    }
    onSelect(null);
  };

  const onWheel = (e) => {
    e.evt.preventDefault();
    const st = stageRef.current;
    if (e.evt.ctrlKey || e.evt.metaKey) {
      const old = st.scaleX();
      const ptr = st.getPointerPosition();
      const next = Math.max(0.1, Math.min(5, old * (e.evt.deltaY > 0 ? 0.92 : 1.087)));
      const world = { x: (ptr.x - st.x()) / old, y: (ptr.y - st.y()) / old };
      st.scale({ x: next, y: next });
      st.position({ x: ptr.x - world.x * next, y: ptr.y - world.y * next });
      st.batchDraw();
      setZoom(Math.round(next * 100));
    } else {
      st.x(st.x() - (e.evt.shiftKey ? e.evt.deltaY : e.evt.deltaX));
      st.y(st.y() - (e.evt.shiftKey ? 0 : e.evt.deltaY));
      st.batchDraw();
    }
  };

  /* ---------- transform bake (nested-aware: Konva space is parent-relative) ---------- */
  const bakeTransform = (node, s) => {
    const off = frameOffset(shapes, s);
    const sx = node.scaleX(), sy = node.scaleY();
    const rot = node.rotation();
    const nx = node.x(), ny = node.y();
    node.scaleX(1); node.scaleY(1); node.rotation(0);
    if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
      // rendered points are relative (abs - off); node at rel pos
      const rel = (s.points || []).map((p, i) => (i % 2 === 0 ? p - off.x : p - off.y));
      let pts = rel.map((p, i) => (i % 2 === 0 ? p * sx + nx : p * sy + ny));
      const ang = (rot * Math.PI) / 180;
      if (ang) {
        const xs = pts.filter((_, i) => i % 2 === 0), ys = pts.filter((_, i) => i % 2 === 1);
        const cx = (Math.min(...xs) + Math.max(...xs)) / 2;
        const cy = (Math.min(...ys) + Math.max(...ys)) / 2;
        const cos = Math.cos(ang), sin = Math.sin(ang);
        pts = pts.map((p, i) => (i % 2 === 0
          ? cx + (p - cx) * cos - (pts[i + 1] - cy) * sin
          : cy + (pts[i - 1] - cx) * sin + (p - cy) * cos));
      }
      pts = pts.map((p, i) => (i % 2 === 0 ? p + off.x : p + off.y));
      node.x(0); node.y(0);
      return { points: pts, x: 0, y: 0, rotation: 0 };
    }
    const w = Math.max(4, s.size.width * sx), h = Math.max(4, s.size.height * sy);
    if (s.type === 'ellipse') {
      return { x: nx + off.x - w / 2, y: ny + off.y - h / 2, width: w, height: h, rotation: rot };
    }
    return { x: nx + off.x, y: ny + off.y, width: w, height: h, rotation: rot };
  };

  const dragIdsFor = (s) => (selIds.includes(s.id) && selIds.length > 1 ? selIds : [s.id]);

  const common = (s) => ({
    id: s.id,
    ref: (n) => { if (n) nodeMap.current.set(s.id, n); else nodeMap.current.delete(s.id); },
    opacity: s.opacity ?? 1,
    rotation: s.transform.rotation || 0,
    visible: s.visible !== false,
    draggable: (tool === 'select' || tool === 'lasso') && !s.locked,
    onClick: (e) => {
      e.cancelBubble = true;
      if (tool === 'eraser') { onErase(s.id); return; }
      if (tool !== 'select' && tool !== 'lasso') return;
      if (e.evt.shiftKey) onToggleSelect(s.id);
      else onSelect(s.id);
    },
    onTap: (e) => {
      e.cancelBubble = true;
      if (tool === 'eraser') { onErase(s.id); return; }
      if (tool !== 'select' && tool !== 'lasso') return;
      onSelect(s.id);
    },
    onDblClick: (e) => {
      if (s.type === 'line' || s.type === 'pen' || s.type === 'poly') {
        e.cancelBubble = true;
        onEditPoints(s.id);
      }
    },
    onDragStart: () => {
      const ids = dragIdsFor(s);
      const snap = {};
      for (const sid of ids) {
        const nd = nodeMap.current.get(sid);
        if (nd) snap[sid] = { nd, x: nd.x(), y: nd.y() };
      }
      dragRef.current = { ids, snap, active: s.id };
      setGuides({ v: [], h: [] });
    },
    onDragMove: () => {
      const g = dragRef.current;
      if (!g || g.active !== s.id) return;
      const me = g.snap[s.id];
      if (!me) return;
      let dx = me.nd.x() - me.x, dy = me.nd.y() - me.y;
      if (snapGrid > 0) {
        dx = Math.round(dx / snapGrid) * snapGrid;
        dy = Math.round(dy / snapGrid) * snapGrid;
        me.nd.x(me.x + dx);
        me.nd.y(me.y + dy);
      }
      // smart guides: snap active bbox edges/centers to other nodes
      const sc = stageRef.current?.scaleX() || 1;
      const thr = 6 / sc;
      const myBox = nodeBBox(s);
      const gv = [], gh = [];
      if (myBox && (myBox.w > 0 || myBox.h > 0)) {
        const moved = { x: myBox.x + dx, y: myBox.y + dy, w: myBox.w, h: myBox.h };
        const skip = new Set(subtreeIds(shapes, g.ids));
        const ax = [moved.x, moved.x + moved.w / 2, moved.x + moved.w];
        const ay = [moved.y, moved.y + moved.h / 2, moved.y + moved.h];
        let bestX = null, bestY = null;
        for (const o of shapes) {
          if (skip.has(o.id) || o.visible === false) continue;
          const ob = nodeBBox(o);
          if (!ob || ob.w <= 0 || ob.h <= 0) continue;
          const ox = [ob.x, ob.x + ob.w / 2, ob.x + ob.w];
          const oy = [ob.y, ob.y + ob.h / 2, ob.y + ob.h];
          for (let i = 0; i < 3; i++) {
            for (let j = 0; j < 3; j++) {
              const ddx = ox[j] - ax[i];
              if (Math.abs(ddx) < thr && (!bestX || Math.abs(ddx) < Math.abs(bestX.ddx))) bestX = { ddx, line: ox[j] };
              const ddy = oy[j] - ay[i];
              if (Math.abs(ddy) < thr && (!bestY || Math.abs(ddy) < Math.abs(bestY.ddy))) bestY = { ddy, line: oy[j] };
            }
          }
        }
        if (bestX) { dx += bestX.ddx; me.nd.x(me.nd.x() + bestX.ddx); gv.push(bestX.line); }
        if (bestY) { dy += bestY.ddy; me.nd.y(me.nd.y() + bestY.ddy); gh.push(bestY.line); }
      }
      setGuides({ v: gv, h: gh });
      for (const sid of Object.keys(g.snap)) {
        if (sid === s.id) continue;
        const o = g.snap[sid];
        o.nd.x(o.x + dx);
        o.nd.y(o.y + dy);
      }
      trRef.current?.getLayer()?.batchDraw();
    },
    onDragEnd: () => {
      const g = dragRef.current;
      dragRef.current = null;
      setGuides({ v: [], h: [] });
      if (!g) return;
      const me = nodeMap.current.get(s.id);
      if (!me) return;
      const base = g.snap[s.id];
      const dx = me.x() - (base ? base.x : me.x());
      const dy = me.y() - (base ? base.y : me.y());
      if (!dx && !dy) return;
      onCommitMany(shiftSubtree(shapes, g.ids, dx, dy), g.ids.length > 1 ? 'Move layers' : 'Move layer', { reparent: true });
    },
    onTransformEnd: () => {
      const ids = selIds.includes(s.id) && selIds.length > 1 ? selIds : [s.id];
      const skip = new Set();
      ids.forEach((id) => subtreeIds(shapes, [id]).forEach((k) => { if (k !== id) skip.add(k); }));
      const top = ids.filter((id) => !skip.has(id));
      const patches = {};
      for (const sid of top) {
        const sh = shapeById.current.get(sid);
        const nd = nodeMap.current.get(sid);
        if (!sh || !nd) continue;
        if (sh.type === 'frame') {
          const off = frameOffset(shapes, sh);
          const relX = (sh.transform?.x || 0) - off.x, relY = (sh.transform?.y || 0) - off.y;
          const t = {
            sx: nd.scaleX(), sy: nd.scaleY(), rot: nd.rotation(),
            dx: nd.x() - relX, dy: nd.y() - relY,
          };
          nd.scaleX(1); nd.scaleY(1); nd.rotation(0);
          nd.x(relX); nd.y(relY);
          Object.assign(patches, absorbFrameTransform(shapes, sid, t));
        } else {
          patches[sid] = bakeTransform(nd, sh);
        }
      }
      if (Object.keys(patches).length) onCommitMany(patches, top.length > 1 ? 'Transform layers' : 'Transform layer');
    },
  });

  const relPts = (s, off) => (s.points || []).map((p, i) => (i % 2 === 0 ? p - off.x : p - off.y));

  const renderShape = (s) => {
    if (s.id === editingId && s.type === 'text') return null; // hidden while overlay editing
    if (s._broken) {
      const t = s.transform || { x: 0, y: 0 }, z = s.size || { width: 120, height: 60 };
      return (
        <Rect key={s.id} x={t.x} y={t.y} width={z.width || 120} height={z.height || 60}
          fill="rgba(248,81,73,.08)" stroke="#f85149" strokeWidth={1.5} dash={[6, 5]}
          {...common(s)} />
      );
    }
    const off = frameOffset(shapes, s);
    const t = s.transform, z = s.size;
    const rx = t.x - off.x, ry = t.y - off.y;
    const sw = strokeWOf(s);
    switch (s.type) {
      case 'rect':
        return <Rect key={s.id} x={rx} y={ry} width={z.width} height={z.height}
          fill={fillOf(s)} stroke={sw ? strokeOf(s) : undefined} strokeWidth={sw}
          cornerRadius={s.cornerRadius || 0} {...common(s)} {...decoProps(s)} />;
      case 'ellipse':
        return <Ellipse key={s.id} x={rx + z.width / 2} y={ry + z.height / 2}
          radiusX={z.width / 2} radiusY={z.height / 2}
          fill={fillOf(s)} stroke={sw ? strokeOf(s) : undefined} strokeWidth={sw} {...common(s)} {...decoProps(s)} />;
      case 'line':
      case 'pen':
      case 'poly':
        return <Line key={s.id} points={relPts(s, off)} x={0} y={0} closed={!!s.closed}
          stroke={strokeOf(s)} strokeWidth={sw || 4} lineCap="round" lineJoin="round"
          tension={!s.closed && s.type === 'pen' ? 0.4 : 0}
          fill={s.closed ? fillOf(s) : undefined} {...common(s)} {...decoProps(s)} />;
      case 'text':
        return <Text key={s.id} x={rx} y={ry} width={z.width} text={s.text}
          fontSize={s.fontSize} fontFamily={s.fontFamily} fill={fillOf(s)}
          align={s.align || 'left'} lineHeight={s.lineHeight || 1.2} letterSpacing={s.letterSpacing || 0}
          {...common(s)} {...decoProps(s)}
          onDblClick={(e) => { e.cancelBubble = true; onTextDblClick(s.id); }} />;
      case 'image':
        return <PlacedImage key={s.id} s={s} ox={off.x} oy={off.y} {...common(s)} />;
      default:
        return null;
    }
  };

  const renderNode = (s) => {
    if (s.type !== 'frame') return renderShape(s);
    const t = s.transform, z = s.size;
    const off = frameOffset(shapes, s);
    const kids = (s.children || [])
      .map((id) => shapeById.current.get(id))
      .filter((k) => k && k.visible !== false);
    const hasFill = s.fills && s.fills.length > 0;
    return (
      <Group
        key={s.id}
        x={t.x - off.x} y={t.y - off.y}
        {...(s.clip === false ? {} : {
          clipX: 0, clipY: 0,
          clipWidth: Math.max(z.width, 1), clipHeight: Math.max(z.height, 1),
        })}
        {...common(s)}
      >
        {hasFill && (
          <Rect x={0} y={0} width={z.width} height={z.height} fill={fillOf(s)} opacity={1} listening={false} />
        )}
        {kids.map(renderNode)}
      </Group>
    );
  };

  /* vector point editing anchors (absolute layer space) */
  const renderAnchors = () => {
    if (!editingPoints) return null;
    const s = shapeById.current.get(editingPoints);
    if (!s || !Array.isArray(s.points)) return null;
    const sc = stageRef.current?.scaleX() || 1;
    const r = 5 / sc;
    const dots = [];
    for (let i = 0; i + 1 < s.points.length; i += 2) dots.push([s.points[i], s.points[i + 1], i]);
    return dots.map(([px, py, i]) => (
      <Circle
        key={editingPoints + ':' + i}
        x={px} y={py} radius={r} fill="#fff" stroke="#2f81f7" strokeWidth={2 / sc}
        draggable
        onMouseDown={(e) => { e.cancelBubble = true; }}
        onDragMove={(e) => {
          const cur = shapeById.current.get(editingPoints);
          if (!cur) return;
          const st = stageRef.current;
          const sp = st.scaleX();
          const ax = (e.target.x() - st.x()) / sp, ay = (e.target.y() - st.y()) / sp;
          const next = [...cur.points];
          next[i] = Math.round(ax * 10) / 10;
          next[i + 1] = Math.round(ay * 10) / 10;
          onLiveChange(editingPoints, { points: next });
        }}
        onDragEnd={() => {
          const cur = shapeById.current.get(editingPoints);
          if (cur) onCommitChange(editingPoints, { points: cur.points }, 'Edit points');
        }}
      />
    ));
  };

  const renderGuides = () => {
    const sc = stageRef.current?.scaleX() || 1;
    const wpx = 1 / sc;
    return (
      <>
        {guides.v.map((x, i) => (
          <Line key={'gv' + i} points={[x, A.y, x, A.y + A.h]} stroke={GUIDE_COLOR} strokeWidth={wpx} listening={false} />
        ))}
        {guides.h.map((y, i) => (
          <Line key={'gh' + i} points={[A.x, y, A.x + A.w, y]} stroke={GUIDE_COLOR} strokeWidth={wpx} listening={false} />
        ))}
      </>
    );
  };

  const renderTemp = () => {
    if (!drawing) return null;
    if (drawing.type === 'pen') {
      return <Line points={drawing.points} stroke={drawing.stroke} strokeWidth={drawing.strokeWidth} lineCap="round" lineJoin="round" tension={0.4} listening={false} />;
    }
    const x = Math.min(drawing.x0, drawing.x1), y = Math.min(drawing.y0, drawing.y1);
    const w = Math.abs(drawing.x1 - drawing.x0), h = Math.abs(drawing.y1 - drawing.y0);
    if (drawing.type === 'line') {
      return <Line points={[drawing.x0, drawing.y0, drawing.x1, drawing.y1]} stroke="#2f81f7" strokeWidth={3} listening={false} />;
    }
    if (drawing.type === 'ellipse') {
      return <Ellipse x={x + w / 2} y={y + h / 2} radiusX={w / 2} radiusY={h / 2} fill="rgba(163,113,247,.45)" listening={false} />;
    }
    if (drawing.type === 'frame') {
      return <Rect x={x} y={y} width={w} height={h} fill="rgba(230,237,243,.25)" stroke="#e6edf3" strokeWidth={1.5} dash={[8, 6]} listening={false} />;
    }
    return <Rect x={x} y={y} width={w} height={h} fill="rgba(47,129,247,.45)" listening={false} />;
  };

  const renderMarquee = () => {
    if (!marq) return null;
    return (
      <Rect
        x={Math.min(marq.x0, marq.x1)} y={Math.min(marq.y0, marq.y1)}
        width={Math.abs(marq.x1 - marq.x0)} height={Math.abs(marq.y1 - marq.y0)}
        fill="rgba(47,129,247,.12)" stroke="#2f81f7" strokeWidth={1 / (stageRef.current?.scaleX() || 1)}
        listening={false}
      />
    );
  };

  const cursorFor = () => {
    if (tool === 'pan' || spaceDown) return 'grab';
    if (tool === 'lasso') return 'crosshair';
    if (tool === 'eraser') return 'cell';
    if (tool === 'select') return 'default';
    return 'crosshair';
  };

  return (
    <div ref={wrapRef} className="canvas-wrap dotted" style={{ cursor: cursorFor() }}>
      <Stage
        ref={stageRef}
        width={size.w} height={size.h}
        draggable={tool === 'pan' || spaceDown}
        onMouseDown={onMouseDown} onMouseMove={onMouseMove} onMouseUp={onMouseUp}
        onClick={onStageClick} onTap={onStageClick}
        onWheel={onWheel}
      >
        <Layer
          ref={layerRef}
          clipX={A.x} clipY={A.y} clipWidth={Math.max(A.w, 1)} clipHeight={Math.max(A.h, 1)}
        >
          <Rect x={A.x} y={A.y} width={A.w} height={A.h}
            fill={bg} shadowBlur={40} shadowOpacity={0.45} shadowColor="black" listening={false} />
          {shapes.filter((s) => !s.parentId && s.visible !== false).map(renderNode)}
          {renderTemp()}
          {renderMarquee()}
          {renderGuides()}
          {renderAnchors()}
          <Transformer
            ref={trRef}
            rotateEnabled
            enabledAnchors={['top-left', 'top-center', 'top-right', 'middle-left', 'middle-right', 'bottom-left', 'bottom-center', 'bottom-right']}
            boundBoxFunc={(oldBox, newBox) => (newBox.width < 5 || newBox.height < 5 ? oldBox : newBox)}
          />
        </Layer>
      </Stage>
    </div>
  );
}
