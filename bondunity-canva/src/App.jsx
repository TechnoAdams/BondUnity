import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import CanvasStage, { zoomStage, zoomFit, zoomToSelection, stageCenter, nodeBBox } from './CanvasStage.jsx';
import Viewport3D, { MODEL_KINDS, isModelKind } from './Viewport3D.jsx';
import { Toolbar, LayersPanel, PropsPanel, SettingsModal, List3D, Panel3D } from './panels.jsx';
import Timeline from './Timeline.jsx';
import { ART, nid, makeNode, patchNode, fillOf, absXY, subtreeIds, shiftSubtree, cloneSubtrees, deleteSubtrees, moveNode, applyPatches, diffIds, applyReparent, affectedFrames, enforceLayout, materializeInstances, applyStyles, emptyStyles, validStyles, resolveInstance, useHistory, loadSaved, saveLocal, normalizeDoc } from './store.js';
import { booleanOp, BOOL_LABEL } from './ops.js';
import { totalDuration, EASINGS, applyFrame, restoreNode, recordLayer, parseAnimText } from './anim.js';
import { ASSETS } from './assets.js';
import { getPlugins } from './plugins.js';

export default function App() {
  const saved = useRef(null);
  if (saved.current === null) saved.current = loadSaved();
  const freshBoot = typeof window !== 'undefined' && window.location.hash === '#new';

  const hist = useHistory(freshBoot ? [] : (saved.current?.nodes || []));
  const { nodes: shapes, commit, setLive, beginTransient, endTransient, undo, redo, replaceAll, canUndo, canRedo } = hist;
  const [tool, setTool] = useState('select');
  const [selectedIds, setSelectedIds] = useState([]);
  const selectedId = selectedIds[0] || null;
  const setSelectedId = useCallback((id) => setSelectedIds(id ? [id] : []), []);
  const onToggleSelect = useCallback((id) => {
    setSelectedIds((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  }, []);
  const onMarqueeSelect = useCallback((ids, additive) => {
    setSelectedIds((prev) => (additive ? [...new Set([...prev, ...ids])] : ids));
  }, []);
  const [art, setArt] = useState(freshBoot ? { x: 0, y: 0, w: 1200, h: 800 } : (saved.current?.art || { x: 0, y: 0, w: 1200, h: 800 }));
  const [leftW, setLeftW] = useState(() => {
    try { return Math.min(440, Math.max(180, +(localStorage.getItem('bucanva_leftw') || 236))); }
    catch { return 236; }
  });
  /* ---------- 3D environment ---------- */
  const [mode3d, setMode3d] = useState(false);
  const [models3d, setModels3d] = useState(
    freshBoot
      ? [{ id: nid('m'), kind: 'box', name: 'Cube', color: '#2f81f7', scale: 1 }]
      : (saved.current?.models || [{ id: nid('n'), kind: 'box', name: 'Cube', color: '#2f81f7', scale: 1 }])
  );
  const [sel3d, setSel3d] = useState(null);
  const [autoRotate, setAutoRotate] = useState(false);
  const api3d = useRef({});
  const startResizeLeft = (e) => {
    e.preventDefault();
    const x0 = e.clientX, w0 = leftW;
    const mv = (ev) => {
      const w = Math.min(440, Math.max(180, w0 + ev.clientX - x0));
      setLeftW(w);
      try { localStorage.setItem('bucanva_leftw', String(w)); } catch { /* noop */ }
    };
    const up = () => {
      window.removeEventListener('mousemove', mv);
      window.removeEventListener('mouseup', up);
    };
    window.addEventListener('mousemove', mv);
    window.addEventListener('mouseup', up);
  };
  const [bg, setBg] = useState(freshBoot ? '#ffffff' : (saved.current?.bg || '#ffffff'));
  const [docName, setDocName] = useState(freshBoot ? 'Untitled design' : (saved.current?.name || 'Untitled design'));
  const [styles, setStyles] = useState(() => validStyles(freshBoot ? null : saved.current?.styles));
  // render view: instances resolved live, shared styles applied (geometry untouched)
  const viewNodes = useMemo(
    () => applyStyles(materializeInstances(shapes), styles),
    [shapes, styles]
  );
  const [zoom, setZoom] = useState(100);
  const [spaceDown, setSpaceDown] = useState(false);
  const [editing, setEditing] = useState(null); // {id,x,y,w,fontSize,fontFamily,fill,rotation,text}
  const [saveState, setSaveState] = useState('Saved');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [settings, setSettingsState] = useState(() => {
    try {
      return {
        autosave: true, snap: false, grid: 8, workspace: 'dark',
        font: 'Inter, system-ui, sans-serif',
        ...(JSON.parse(localStorage.getItem('bucanva_settings') || '{}')),
      };
    } catch { return { autosave: true, snap: false, grid: 8, workspace: 'dark', font: 'Inter, system-ui, sans-serif' }; }
  });
  const setSettings = (patch) => {
    setSettingsState((prev) => {
      const next = { ...prev, ...patch };
      try { localStorage.setItem('bucanva_settings', JSON.stringify(next)); } catch { /* noop */ }
      return next;
    });
  };
  /* ---------- animation timeline ---------- */
  const [tlOpen, setTlOpen] = useState(false);
  const [tlMode, setTlMode] = useState('normal'); // normal | software | type
  const [anims, setAnims] = useState({});
  const [tlState, setTlState] = useState('stopped'); // stopped | playing | paused
  const [easing, setEasing] = useState('smooth');
  const [tlTime, setTlTime] = useState('');
  const [busy, setBusy] = useState('');
  const barRef = useRef(null);
  const engRef = useRef({ raf: 0, t0: 0, pausedAt: 0, bases: {} });
  const stageApi = useRef({});
  const lastTimeShown = useRef('');
  const stageRef = useRef(null);
  const [imageRequest, setImageRequest] = useState(null);
  const imgInputRef = useRef(null);
  const jsonInputRef = useRef(null);
  const shapesRef = useRef(shapes);
  shapesRef.current = shapes;

  const selected = viewNodes.find((s) => s.id === selectedId) || null;

  /* ---------- shape ops (every mutation is one labelled command) ---------- */
  const onCommitAdd = useCallback((attrs) => {
    const node = makeNode(attrs.type, attrs);
    commitNodes('Add ' + (node.name || node.type), (prev) => [...prev, node], { reparent: [node.id] });
    setSelectedIds([node.id]);
    setTool('select');
  }, [commitNodes]);

  /* ---------- centralized commit: patches + reparent + auto-layout, one entry ---------- */
  const commitNodes = useCallback((label, fn, opts = {}) => {
    commit(label, (prev) => {
      let next = fn(prev);
      if (next === prev) return prev;
      if (opts.reparent) next = applyReparent(next, opts.reparent === true ? diffIds(prev, next) : opts.reparent);
      const frames = affectedFrames(next, diffIds(prev, next));
      if (frames.length) {
        const lp = enforceLayout(next, frames);
        if (Object.keys(lp).length) next = applyPatches(next, lp);
      }
      return next;
    }, opts.mergeKey ? { mergeKey: opts.mergeKey } : undefined);
  }, [commit]);

  /** Batch commit for multi-node gestures (group drag / multi-transform): one entry. */
  const onCommitMany = useCallback((patches, label, opts = {}) => {
    const ids = Object.keys(patches || {});
    if (!ids.length) return;
    commitNodes(label || 'Edit layers', (prev) => applyPatches(prev, patches), opts);
  }, [commitNodes]);

  const onCommitChange = useCallback((id, patch, label) => {
    onCommitMany({ [id]: patch }, label || 'Edit layer');
  }, [onCommitMany]);

  const onLiveChange = useCallback((id, patch) => {
    setLive((prev) => applyPatches(prev, { [id]: patch }));
  }, [setLive]);

  const [editingPoints, setEditingPoints] = useState(null);
  const onEditPoints = useCallback((id) => {
    setEditingPoints((cur) => (cur === id ? null : id));
  }, []);

  const TEXT_STYLE_KEYS = ['text', 'fontSize', 'fontFamily', 'align', 'lineHeight', 'letterSpacing'];
  const withDetach = (patch) => {
    const full = { ...patch };
    if (patch.fill !== undefined) full.fillStyleId = null;
    if (TEXT_STYLE_KEYS.some((k) => patch[k] !== undefined)) full.textStyleId = null;
    if (patch.shadow !== undefined) full.effectStyleId = null;
    return full;
  };

  const patchSelected = useCallback((patch, label) => {
    if (!selectedId) return;
    onCommitMany({ [selectedId]: withDetach(patch) }, label || 'Edit layer');
  }, [onCommitMany, selectedId]);

  const livePatchSelected = useCallback((patch) => {
    if (!selectedId) return;
    setLive((prev) => applyPatches(prev, { [selectedId]: withDetach(patch) }));
  }, [setLive, selectedId]);

  const deleteSelected = useCallback(() => {
    if (!selectedIds.length) return;
    const n = selectedIds.length;
    commitNodes(n > 1 ? `Delete ${n} layers` : 'Delete layer',
      (prev) => deleteSubtrees(prev, selectedIds).nodes);
    setSelectedIds([]);
  }, [commit, selectedIds]);

  const duplicateSelected = useCallback(() => {
    const sel = shapesRef.current.filter((x) => selectedIds.includes(x.id));
    if (!sel.length) return;
    const { clones, rootClones } = cloneSubtrees(shapesRef.current, sel.map((x) => x.id));
    commitNodes(sel.length > 1 ? `Duplicate ${sel.length} layers` : 'Duplicate layer', (prev) => [...prev, ...clones]);
    setSelectedIds(rootClones.map((c) => c.id));
  }, [commit, selectedIds]);

  const groupSelection = useCallback(() => {
    const sel = shapesRef.current.filter((x) => selectedIds.includes(x.id));
    if (sel.length < 2) return;
    let gx0 = Infinity, gy0 = Infinity, gx1 = -Infinity, gy1 = -Infinity;
    for (const s of sel) {
      const bb = nodeBBox(s);
      if (!bb) continue;
      gx0 = Math.min(gx0, bb.x); gy0 = Math.min(gy0, bb.y);
      gx1 = Math.max(gx1, bb.x + bb.w); gy1 = Math.max(gy1, bb.y + bb.h);
    }
    if (!isFinite(gx0)) return;
    const frame = makeNode('frame', {
      name: 'Group',
      x: gx0, y: gy0, width: Math.max(gx1 - gx0, 4), height: Math.max(gy1 - gy0, 4),
    });
    frame.fills = [];
    frame.clip = false;
    frame.children = sel.map((x) => x.id);
    commitNodes('Group layers', (prev) => {
      const has = new Set(sel.map((x) => x.id));
      const arr = prev.map((n) => (has.has(n.id) ? { ...n, parentId: frame.id } : n));
      let at = arr.findIndex((n) => has.has(n.id));
      if (at < 0) at = arr.length;
      arr.splice(at, 0, frame);
      return arr;
    });
    setSelectedIds([frame.id]);
  }, [commit, selectedIds]);

  const ungroupSelection = useCallback(() => {
    const frames = shapesRef.current.filter((x) => selectedIds.includes(x.id) && x.type === 'frame');
    if (!frames.length) return;
    commitNodes('Ungroup', (prev) => {
      const byId = new Map(prev.map((n) => [n.id, n]));
      let arr = [...prev];
      for (const f of frames) {
        const i = arr.findIndex((n) => n.id === f.id);
        if (i < 0) continue;
        const kids = (byId.get(f.id)?.children || [])
          .map((cid) => byId.get(cid))
          .filter(Boolean)
          .map((k) => ({ ...k, parentId: null }));
        arr = [...arr.slice(0, i), ...kids, ...arr.slice(i + 1)];
      }
      return arr;
    });
    setSelectedIds(frames.flatMap((f) => f.children || []));
  }, [commit, selectedIds]);

  const flashNotice = (msg) => {
    setSaveState(msg);
    setTimeout(() => setSaveState('Saved'), 2600);
  };

  const onBoolOp = useCallback((op) => {
    const raw = shapesRef.current;
    // instances participate via their resolved (flattened) geometry
    const work = raw.map((n) => (n.type === 'instance' ? { ...resolveInstance(raw, n) } : n));
    const r = booleanOp(work, selectedIds, op);
    if (r.error) {
      flashNotice(r.error);
      return;
    }
    commitNodes(r.label, () => r.nodes);
    setSelectedIds(r.selectId ? [r.selectId] : []);
  }, [commitNodes, selectedIds]);

  const arrangeSelected = useCallback((mode) => {
    if (!selectedId) return;
    commitNodes('Arrange layer', (prev) => {
      const node = prev.find((s) => s.id === selectedId);
      if (!node) return prev;
      if (node.parentId) {
        // reorder within the parent frame's children (array order = paint order)
        const parent = prev.find((s) => s.id === node.parentId);
        if (!parent) return prev;
        const kids = (parent.children || []).filter((c) => c !== selectedId);
        const from = (parent.children || []).indexOf(selectedId);
        let arr;
        if (mode === 'front') arr = [...kids, selectedId];
        else if (mode === 'back') arr = [selectedId, ...kids];
        else if (mode === 'forward') {
          arr = [...kids];
          arr.splice(Math.min(from + 1, arr.length), 0, selectedId);
        } else {
          arr = [...kids];
          arr.splice(Math.max((from < 0 ? kids.length : from) - 1, 0), 0, selectedId);
        }
        return prev.map((s) => (s.id === parent.id ? { ...s, children: arr } : s));
      }
      const i = prev.findIndex((s) => s.id === selectedId);
      if (i < 0) return prev;
      const arr = [...prev];
      const [item] = arr.splice(i, 1);
      if (mode === 'front') arr.push(item);
      else if (mode === 'back') arr.unshift(item);
      else if (mode === 'forward') arr.splice(Math.min(i + 1, arr.length), 0, item);
      else arr.splice(Math.max(i - 1, 0), 0, item);
      return arr;
    });
  }, [commitNodes, selectedId]);

  const alignSelected = useCallback((mode) => {
    const sel = shapesRef.current.filter((x) => selectedIds.includes(x.id));
    if (!sel.length) return;
    // group bbox across whole subtrees, then shift everything by one delta
    const all = subtreeIds(shapesRef.current, sel.map((x) => x.id));
    const byId = new Map(shapesRef.current.map((x) => [x.id, x]));
    let gx0 = Infinity, gy0 = Infinity, gx1 = -Infinity, gy1 = -Infinity;
    for (const id of all) {
      const bb = nodeBBox(byId.get(id));
      if (!bb) continue;
      gx0 = Math.min(gx0, bb.x); gy0 = Math.min(gy0, bb.y);
      gx1 = Math.max(gx1, bb.x + bb.w); gy1 = Math.max(gy1, bb.y + bb.h);
    }
    if (!isFinite(gx0)) return;
    const gw = gx1 - gx0, gh = gy1 - gy0;
    let dx = 0, dy = 0;
    if (mode === 'left') dx = art.x - gx0;
    if (mode === 'right') dx = art.x + art.w - gx1;
    if (mode === 'center') dx = art.x + (art.w - gw) / 2 - gx0;
    if (mode === 'top') dy = art.y - gy0;
    if (mode === 'bottom') dy = art.y + art.h - gy1;
    if (mode === 'middle') dy = art.y + (art.h - gh) / 2 - gy0;
    if (!dx && !dy) return;
    onCommitMany(shiftSubtree(shapesRef.current, sel.map((x) => x.id), dx, dy),
      sel.length > 1 ? `Align ${sel.length} layers` : 'Align layer');
  }, [onCommitMany, selectedIds, art]);

  const moveLayer = useCallback((dragId, targetId) => {
    commitNodes('Reorder layer', (prev) => moveNode(prev, dragId, targetId));
  }, [commit]);

  /* ---------- text overlay editing ---------- */
  const onTextDblClick = useCallback((id) => {
    const s = shapesRef.current.find((x) => x.id === id);
    const st = stageRef.current;
    if (!s || !st) return;
    const sc = st.scaleX();
    const a = absXY(shapesRef.current, s);
    const t = s.transform, z = s.size;
    setEditing({
      id,
      x: st.container().getBoundingClientRect().left + (a.x * sc + st.x()),
      y: st.container().getBoundingClientRect().top + (a.y * sc + st.y()),
      w: (z.width || 320) * sc,
      rotation: t.rotation || 0,
      fontSize: (s.fontSize || 32) * sc,
      fontFamily: s.fontFamily,
      fill: fillOf(s),
      text: s.text,
    });
  }, []);

  const commitEditing = useCallback((save) => {
    setEditing((ed) => {
      if (ed && save) onCommitChange(ed.id, { text: ed.text }, 'Edit text');
      return null;
    });
  }, [onCommitChange]);

  /* ---------- new document ---------- */
  const onNewDoc = () => {
    if (!window.confirm('Start a new empty canvas? The current design will be cleared.')) return;
    try {
      if (window.location.hash === '#new') window.location.hash = '';
    } catch { /* noop */ }
    replaceAll([]);
    setSelectedId(null);
    setDocName('Untitled design');
    setBg('#ffffff');
  };
  const onPickImage = () => imgInputRef.current?.click();
  const onImageFile = (file) => {
    if (!file) return;
    const rd = new FileReader();
    rd.onload = () => {
      const im = new window.Image();
      im.onload = () => setImageRequest({ src: rd.result, w: im.naturalWidth, h: im.naturalHeight });
      im.src = rd.result;
    };
    rd.readAsDataURL(file);
  };

  /* ---------- export / save / load ---------- */
  const onExportPng = () => {
    const st = stageRef.current;
    if (!st) return;
    const sc = st.scaleX();
    const url = st.toDataURL({
      x: art.x * sc + st.x(), y: art.y * sc + st.y(),
      width: art.w * sc, height: art.h * sc,
      pixelRatio: 2 / sc,
    });
    const a = document.createElement('a');
    a.download = (docName || 'design').replace(/[^\w\- ]+/g, '') + '.png';
    a.href = url;
    a.click();
  };

  const onSaveJson = () => {
    const blob = new Blob([JSON.stringify({ app: 'bondunity-canva', version: 2, name: docName, bg, art, models: models3d, nodes: shapesRef.current }, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.download = (docName || 'design').replace(/[^\w\- ]+/g, '') + '.bucanva.json';
    a.href = URL.createObjectURL(blob);
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  };

  const onLoadJsonFile = (file) => {
    if (!file) return;
    const rd = new FileReader();
    rd.onload = () => {
      try {
        const doc = normalizeDoc(JSON.parse(rd.result));
        replaceAll(doc.nodes);
        if (doc.bg) setBg(doc.bg);
        if (doc.name) setDocName(doc.name);
        if (doc.art && doc.art.w > 50 && doc.art.h > 50) setArt({ x: 0, y: 0, w: Math.round(doc.art.w), h: Math.round(doc.art.h) });
        if (doc.models) setModels3d(doc.models);
        setSelectedIds([]);
      } catch { alert('Could not open that file.'); }
    };
    rd.readAsText(file);
  };

  /* ---------- autosave ---------- */
  useEffect(() => {
    if (!settings.autosave) { setSaveState('Autosave off'); return; }
    setSaveState('Saving…');
    const t = setTimeout(() => {
      saveLocal({ name: docName, bg, art, models: models3d, nodes: shapesRef.current });
      setSaveState('Saved ' + new Date().toLocaleTimeString());
    }, 900);
    return () => clearTimeout(t);
  }, [shapes, bg, docName, art, models3d, settings.autosave]);

  /* ---------- zoom helpers ---------- */
  const zoomBy = (f) => zoomStage(stageRef.current, f, setZoom);
  const zoomFit = () => zoomFit(stageRef.current, setZoom);
  const zoomSel = () => {
    const s = shapesRef.current.find((x) => x.id === selectedId);
    const bb = nodeBBox(s);
    if (bb) zoomToSelection(stageRef.current, bb, setZoom);
  };

  /* ---------- animation engine (transient Konva mutation, state untouched) ---------- */
  const totalMs = totalDuration(anims);
  const setAnim = (id, patch) => {
    setAnims((prev) => ({ ...prev, [id]: { type: 'none', dur: 800, delay: 0, ...(prev[id] || {}), ...patch } }));
  };
  const onApplyAnimText = (text) => {
    if (!selectedId) { alert('Select a layer first, then describe its motion.'); return; }
    setAnim(selectedId, parseAnimText(text));
  };
  const captureBases = () => {
    const bases = {};
    for (const id of Object.keys(anims)) {
      const a = anims[id];
      if (!a || a.type === 'none') continue;
      const node = stageApi.current.getNode?.(id);
      if (!node) continue;
      bases[id] = { x: node.x(), y: node.y(), opacity: node.opacity(), rotation: node.rotation() };
    }
    engRef.current.bases = bases;
    return bases;
  };
  const driveFrame = (t) => {
    const easeFn = EASINGS[easing] || EASINGS.smooth;
    const { bases } = engRef.current;
    for (const id of Object.keys(bases)) {
      const node = stageApi.current.getNode?.(id);
      if (node) applyFrame(node, bases[id], anims[id], t, easeFn);
    }
    stageApi.current.layer?.()?.batchDraw();
    if (barRef.current) barRef.current.style.width = Math.min(100, (t / totalMs) * 100) + '%';
    const label = (t / 1000).toFixed(1) + 's / ' + (totalMs / 1000).toFixed(1) + 's';
    if (label !== lastTimeShown.current) { lastTimeShown.current = label; setTlTime(label); }
  };
  const restoreAll = () => {
    const { bases } = engRef.current;
    for (const id of Object.keys(bases)) {
      restoreNode(stageApi.current.getNode?.(id), bases[id]);
    }
    stageApi.current.layer?.()?.batchDraw();
    if (barRef.current) barRef.current.style.width = '0%';
    setTlTime('');
  };
  const stopLoop = () => {
    cancelAnimationFrame(engRef.current.raf);
    engRef.current.raf = 0;
  };
  const tlPlay = () => {
    if (tlState === 'playing') return;
    if (tlState !== 'paused') {
      captureBases();
      engRef.current.t0 = performance.now();
      engRef.current.pausedAt = 0;
    } else {
      engRef.current.t0 = performance.now() - engRef.current.pausedAt;
    }
    setTlState('playing');
    const loop = () => {
      const t = performance.now() - engRef.current.t0;
      if (t >= totalMs) {
        driveFrame(totalMs);
        setTimeout(() => { stopLoop(); restoreAll(); setTlState('stopped'); engRef.current.pausedAt = 0; }, 450);
        return;
      }
      driveFrame(t);
      engRef.current.raf = requestAnimationFrame(loop);
    };
    engRef.current.raf = requestAnimationFrame(loop);
  };
  const tlPause = () => {
    if (tlState !== 'playing') return;
    stopLoop();
    engRef.current.pausedAt = performance.now() - engRef.current.t0;
    setTlState('paused');
  };
  const tlStop = () => {
    stopLoop();
    restoreAll();
    engRef.current.pausedAt = 0;
    setTlState('stopped');
  };
  const tlExportVideo = () => {
    const st = stageRef.current;
    const layer = stageApi.current.layer?.();
    if (!st || !layer) return;
    zoomFit(st, setZoom);
    captureBases();
    setTlState('playing');
    recordLayer(layer, totalMs, driveFrame, (blob) => {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = (docName || 'design').replace(/[^\w\- ]+/g, '') + '.webm';
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 5000);
      restoreAll();
      setTlState('stopped');
    }, (e) => {
      alert('Video export failed: ' + (e?.message || e));
      restoreAll();
      setTlState('stopped');
    });
  };

  const onAddModel = (kind) => {
    if (!isModelKind(kind)) return;
    const label = (MODEL_KINDS.find((k) => k.id === kind) || {}).name || kind;
    const m = { id: nid('m'), kind, name: label, color: '#2f81f7', scale: 1 };
    setModels3d((prev) => [...prev, m]);
    setSel3d(m.id);
  };
  const onPatchModel = (id, patch) => {
    setModels3d((prev) => prev.map((m) => (m.id === id ? { ...m, ...patch } : m)));
  };
  const onDeleteModel = (id) => {
    setModels3d((prev) => prev.filter((m) => m.id !== id));
    setSel3d((cur) => (cur === id ? null : cur));
  };
  const onToggle3d = () => {
    setMode3d((v) => {
      if (!v) { try { tlStop(); } catch { /* noop */ } setTlOpen(false); }
      return !v;
    });
  };
  /* ---------- copy / paste ---------- */
  const clipRef = useRef(null);
  const pasteCount = useRef(0);
  const copySelected = () => {
    const sel = shapesRef.current.filter((x) => selectedIds.includes(x.id));
    if (sel.length) clipRef.current = sel.map((x) => x.id);
  };
  const pasteClipboard = () => {
    const c = clipRef.current;
    if (!c || !c.length) return;
    const off = 24 + ((pasteCount.current++ * 24) % 240);
    const { clones, rootClones } = cloneSubtrees(shapesRef.current, c, off, off);
    if (!clones.length) return;
    commitNodes(rootClones.length > 1 ? `Paste ${rootClones.length} layers` : 'Paste layer', (prev) => [...prev, ...clones]);
    setSelectedIds(rootClones.map((x) => x.id));
  };

  /* ---------- eraser / external images / stock ---------- */
  const onErase = (id) => {
    commitNodes('Erase layer', (prev) => deleteSubtrees(prev, [id]).nodes);
    setSelectedIds((prev) => prev.filter((x) => x !== id));
  };
  const placeExternalImage = (src) => {
    const im = new window.Image();
    im.crossOrigin = 'anonymous';
    im.onload = () => setImageRequest({ src, w: im.naturalWidth || 800, h: im.naturalHeight || 600 });
    im.onerror = () => alert('Could not load that image (the host may block hotlinking). Try downloading it, then use Image upload.');
    im.src = src;
  };
  const onImportUrl = (url) => {
    const u = String(url || '').trim();
    if (!u) return;
    if (!/^https?:\/\//i.test(u)) { alert('Paste a full https:// image URL.'); return; }
    placeExternalImage(u);
  };
  const onDropFiles = (e) => {
    e.preventDefault();
    const files = [...(e.dataTransfer?.files || [])].filter((f) => f.type.startsWith('image/'));
    if (!files.length) return;
    setTool('select');
    let i = 0;
    const next = () => {
      if (i >= files.length) return;
      const rd = new FileReader();
      rd.onload = () => {
        const im = new window.Image();
        im.onload = () => {
          setImageRequest({ src: rd.result, w: im.naturalWidth, h: im.naturalHeight });
          i++;
          setTimeout(next, 150);
        };
        im.onerror = () => { i++; next(); };
        im.src = rd.result;
      };
      rd.readAsDataURL(files[i]);
    };
    next();
  };

  /* ---------- plugins / assets / image AI ---------- */
  const plugins = getPlugins();
  const onRunPlugin = (id) => {
    const plug = getPlugins().find((g) => g.id === id);
    if (!plug) return;
    try {
      const st = stageRef.current;
      const center = st ? stageCenter(st) : { x: 600, y: 400 };
      const r = plug.run(shapesRef.current, { center });
      if (r && Array.isArray(r.nodes)) {
        commitNodes(r.label || plug.name, () => r.nodes);
        flashNotice('Plugin ran: ' + (r.label || plug.name));
      }
    } catch (e) {
      console.warn('plugin failed:', e);
    }
  };
  const onAddAsset = (assetId) => {
    const a = ASSETS.find((x) => x.id === assetId);
    const st = stageRef.current;
    if (!a || !st) return;
    const c = stageCenter(st);
    onCommitAdd(a.make(c.x, c.y));
  };
  const onEnhance = () => {
    if (!selectedId) return;
    onCommitChange(selectedId, { imgAdj: { b: 0.06, c: 14, s: 0.25 } }, 'Enhance image');
  };
  const onRemoveBg = async () => {
    const s = shapesRef.current.find((x) => x.id === selectedId);
    if (!s || s.type !== 'image') return;
    setBusy('Loading AI model (one-time download)…');
    try {
      const { removeBackground } = await import('@imgly/background-removal');
      setBusy('Removing background…');
      const blob = await fetch(s.src).then((r) => r.blob());
      const out = await removeBackground(blob);
      const url = await new Promise((res, rej) => {
        const fr = new FileReader();
        fr.onload = () => res(fr.result);
        fr.onerror = rej;
        fr.readAsDataURL(out);
      });
      onCommitChange(s.id, { src: url }, 'Remove background');
      setBusy('');
    } catch (e) {
      console.warn('bg remove failed:', e);
      setBusy('');
      alert('Background removal failed (' + (e?.message || e) + '). Check your connection and retry — the AI model downloads once.');
    }
  };
  const onClearSave = () => {
    if (!window.confirm('Delete all locally saved BondUnity Canva data?')) return;
    try {
      localStorage.removeItem('bucanva_save_v2');
      localStorage.removeItem('bucanva_save_v1');
    } catch { /* noop */ }
    window.location.hash = '#new';
    window.location.reload();
  };

  /* ---------- keyboard ---------- */
  useEffect(() => {
    const down = (e) => {
      const tag = (e.target.tagName || '').toLowerCase();
      const typing = tag === 'input' || tag === 'textarea' || tag === 'select' || e.target.isContentEditable;
      if (e.code === 'Space' && !typing) { setSpaceDown(true); e.preventDefault(); return; }
      if (typing || editing) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === 'z' && !e.shiftKey) { e.preventDefault(); undo(); }
      else if (mod && (e.key.toLowerCase() === 'y' || (e.key.toLowerCase() === 'z' && e.shiftKey))) { e.preventDefault(); redo(); }
      else if (mod && e.key.toLowerCase() === 'd') { e.preventDefault(); duplicateSelected(); }
      else if (mod && e.key.toLowerCase() === 'c') { e.preventDefault(); copySelected(); }
      else if (mod && e.key.toLowerCase() === 'v') { e.preventDefault(); pasteClipboard(); }
      else if ((e.key === 'Delete' || e.key === 'Backspace') && selectedId) { e.preventDefault(); deleteSelected(); }
      else if (e.key === 'Escape') { setSelectedId(null); setTool('select'); }
      else if (e.key.toLowerCase() === 'r' && !mod) setTool('rect');
      else if (e.key.toLowerCase() === 'o' && !mod) setTool('ellipse');
      else if (e.key.toLowerCase() === 't' && !mod) setTool('text');
      else if (e.key.toLowerCase() === 'l' && !mod) setTool('line');
      else if (e.key.toLowerCase() === 'p' && !mod) setTool('pen');
      else if (e.key.toLowerCase() === 'm' && !mod) setTool('lasso');
      else if (e.key.toLowerCase() === 'e' && !mod) setTool('eraser');
      else if (e.key.toLowerCase() === 'f' && !mod) setTool('frame');
      else if (e.key.toLowerCase() === 'v' && !mod) setTool('select');
      else if (e.key.toLowerCase() === 'h' && !mod) setTool('pan');
      else if (mod && e.key.toLowerCase() === 'g' && !e.shiftKey) { e.preventDefault(); groupSelection(); }
      else if (mod && e.key.toLowerCase() === 'g' && e.shiftKey) { e.preventDefault(); ungroupSelection(); }
      else if (e.key === 'Escape') { setEditingPoints(null); setSelectedIds([]); setTool('select'); }
      else if (selectedIds.length && e.key.startsWith('Arrow')) {
        e.preventDefault();
        const d = e.shiftKey ? 10 : 1;
        const dx = e.key === 'ArrowLeft' ? -d : e.key === 'ArrowRight' ? d : 0;
        const dy = e.key === 'ArrowUp' ? -d : e.key === 'ArrowDown' ? d : 0;
        const patches = shiftSubtree(shapesRef.current, selectedIds, dx, dy);
        if (Object.keys(patches).length) {
          onCommitMany(patches, 'Nudge layers', { mergeKey: 'nudge' });
        }
      }
    };
    const up = (e) => { if (e.code === 'Space') setSpaceDown(false); };
    window.addEventListener('keydown', down);
    window.addEventListener('keyup', up);
    return () => { window.removeEventListener('keydown', down); window.removeEventListener('keyup', up); };
  }, [editing, selectedId, undo, redo, duplicateSelected, deleteSelected, onCommitChange]);

  return (
    <div className={'studio' + (settings.workspace === 'light' ? ' light' : '')}>
      <Toolbar
        docName={docName} setDocName={setDocName}
        canUndo={canUndo} canRedo={canRedo} undo={undo} redo={redo}
        zoom={zoom} zoomBy={zoomBy} zoomFit={zoomFit} zoomSel={zoomSel}
        onExportPng={onExportPng} onSaveJson={onSaveJson} onPickImage={onPickImage}
        onLoadJson={() => jsonInputRef.current?.click()} onNewDoc={onNewDoc}
        plugins={plugins} onRunPlugin={onRunPlugin}
        tlOpen={tlOpen} onToggleTimeline={() => setTlOpen((v) => !v)}
        onOpenSettings={() => setSettingsOpen(true)}
        mode3d={mode3d} onToggle3d={onToggle3d}
      />
      <div className="workbench" onDragOver={(e) => e.preventDefault()} onDrop={onDropFiles}>
        {mode3d ? (
          <List3D models={models3d} selectedId={sel3d} onSelect={setSel3d} onDelete={onDeleteModel} width={leftW} />
        ) : (
        <LayersPanel
          shapes={shapes} selectedIds={selectedIds} selectedId={selectedId} onSelect={setSelectedId}
          onToggleSelect={onToggleSelect}
          tool={tool} setTool={setTool} width={leftW}
          onToggleVis={(id) => onCommitChange(id, { visible: !(shapes.find((s) => s.id === id)?.visible !== false) })}
          onToggleLock={(id) => onCommitChange(id, { locked: !shapes.find((s) => s.id === id)?.locked })}
          onDelete={(id) => { commitNodes('Delete layer', (prev) => deleteSubtrees(prev, [id]).nodes); setSelectedIds((prev) => prev.filter((x) => x !== id)); }}
          onMove={moveLayer}
          onRename={(id, name) => onCommitChange(id, { name })}
          assets={ASSETS} onAddAsset={onAddAsset}
          onUploadFile={(f) => onImageFile(f)} onImportUrl={onImportUrl}
          onGroup={groupSelection} onUngroup={ungroupSelection}
        />
        )}
        <div className="resizer" onMouseDown={startResizeLeft} title="Drag to resize panel" />
        {mode3d ? (
          <Viewport3D
            models={models3d} selectedId={sel3d} onSelect={setSel3d}
            apiRef={api3d} autoRotate={autoRotate}
          />
        ) : (
        <CanvasStage
          shapes={shapes} selectedId={selectedId} selectedIds={selectedIds}
          onSelect={setSelectedId} onToggleSelect={onToggleSelect}
          onMarqueeSelect={onMarqueeSelect} onErase={onErase}
          tool={tool} onCommitAdd={onCommitAdd} onCommitChange={onCommitChange} onCommitMany={onCommitMany}
          onLiveChange={onLiveChange} onEditPoints={onEditPoints} editingPoints={editingPoints}
          stageRef={stageRef} spaceDown={spaceDown}
          onTextDblClick={onTextDblClick} editingId={editing?.id}
          imageRequest={imageRequest} onImagePlaced={() => setImageRequest(null)}
          setZoom={setZoom} bg={bg} art={art}
          snapGrid={settings.snap ? (settings.grid || 8) : 0} apiRef={stageApi}
        />
        )}
        {mode3d ? (
          <Panel3D
            models={models3d} selectedId={sel3d}
            onSelect3d={setSel3d} onAddModel={onAddModel} onPatchModel={onPatchModel}
            onDeleteModel={onDeleteModel} autoRotate={autoRotate} setAutoRotate={setAutoRotate}
            onSnapshot={() => api3d.current.snapshot?.(docName)} onFit={() => api3d.current.fit?.()}
            kinds={MODEL_KINDS}
          />
        ) : (
        <PropsPanel
          shape={selected} bg={bg} setBg={setBg} art={art} setArt={setArt}
          onPatch={patchSelected} onLivePatch={livePatchSelected}
          onBegin={beginTransient} onEnd={endTransient}
          onAlign={alignSelected} onArrange={arrangeSelected}
          onDuplicate={duplicateSelected} onDelete={deleteSelected}
          onEnhance={onEnhance} onRemoveBg={onRemoveBg} busy={busy}
          onBoolOp={onBoolOp} selCount={selectedIds.length}
        />
        )}
      </div>
      {tlOpen && !mode3d && (
        <Timeline
          shapes={shapes} anims={anims} onAnimChange={setAnim}
          totalMs={totalMs} tlState={tlState}
          onPlay={tlPlay} onPause={tlPause} onStop={tlStop} onExport={tlExportVideo}
          onClose={() => { tlStop(); setTlOpen(false); }}
          barRef={barRef} timeLabel={tlTime} easing={easing} setEasing={setEasing}
          tlMode={tlMode} setTlMode={setTlMode} onApplyText={onApplyAnimText}
        />
      )}
      <SettingsModal
        open={settingsOpen} onClose={() => setSettingsOpen(false)}
        settings={settings} onSettings={setSettings} onClearSave={onClearSave}
      />
      <div className="statusbar">
        <span><span className="dotok" />{busy || saveState}</span>
        <span>{shapes.length} layers{selectedIds.length > 1 ? ` · ${selectedIds.length} selected` : ''}</span>
        <span>{tool}{settings.snap ? ' · snap' : ''}</span>
        <span className="right">
          <span>{zoom}%</span>
          <span>{selected ? (selected.name || selected.type) : 'nothing selected'}</span>
        </span>
      </div>

      {editing && (
        <textarea
          className="text-edit-overlay"
          autoFocus
          value={editing.text}
          onChange={(e) => setEditing({ ...editing, text: e.target.value })}
          onBlur={() => commitEditing(true)}
          onKeyDown={(e) => {
            e.stopPropagation();
            if (e.key === 'Escape') commitEditing(false);
            if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') commitEditing(true);
          }}
          style={{
            left: editing.x, top: editing.y, width: Math.max(editing.w, 60),
            fontSize: editing.fontSize, fontFamily: editing.fontFamily,
            color: editing.fill, transform: `rotate(${editing.rotation}deg)`,
            lineHeight: 1.2,
          }}
        />
      )}

      <input ref={imgInputRef} type="file" accept="image/*" style={{ display: 'none' }} onChange={(e) => { onImageFile(e.target.files?.[0]); e.target.value = ''; }} />
      <input ref={jsonInputRef} type="file" accept="application/json" style={{ display: 'none' }} onChange={(e) => { onLoadJsonFile(e.target.files?.[0]); e.target.value = ''; }} />
    </div>
  );
}
