import { useEffect, useState } from 'react';
import { ART, fillOf, strokeOf, strokeWOf } from './store';
import { searchPool } from './stock.js';

const SPARK = (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <path d="M12 2l2.2 6.6L21 11l-6.8 2.4L12 20l-2.2-6.6L3 11l6.8-2.4L12 2z" />
    <path d="M19 15l1 2.8 2.8 1-2.8 1-1 2.8-1-2.8-2.8-1 2.8-1 1-2.8z" opacity=".7" />
  </svg>
);

export const GEAR = (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
  </svg>
);

const SWATCHES = [
  '#111111', '#ffffff', '#e6edf3', '#6e7681', '#f85149', '#f0883e',
  '#d2a8ff', '#a371f7', '#2f81f7', '#58a6ff', '#3fb950', '#7ee787',
];
const FONTS = [
  'Inter, system-ui, sans-serif',
  'Georgia, serif',
  'ui-monospace, Consolas, monospace',
  'Arial, sans-serif',
  'Verdana, sans-serif',
  'Trebuchet MS, sans-serif',
];

export const TOOLS = [
  { id: 'select', label: 'Select' },
  { id: 'pan', label: 'Pan' },
  { id: 'lasso', label: 'Lasso' },
  { id: 'rect', label: 'Rectangle' },
  { id: 'ellipse', label: 'Ellipse' },
  { id: 'frame', label: 'Frame' },
  { id: 'line', label: 'Line' },
  { id: 'text', label: 'Text' },
  { id: 'pen', label: 'Pen' },
  { id: 'eraser', label: 'Eraser' },
];

const TYPE_LABEL = { frame: 'FRM', rect: 'RECT', ellipse: 'ELPS', line: 'LINE', text: 'TEXT', image: 'IMG', pen: 'PEN', poly: 'POLY' };

/* ================= toolbar ================= */
export function Toolbar(p) {
  const plugs = p.plugins || [];
  return (
    <div className="topbar">
      <div className="logo">BondUnity <span>Canva</span></div>
      <input className="docname" value={p.docName} onChange={(e) => p.setDocName(e.target.value)} />
      <div className="tsep" />
      <button className="tbtn" disabled={!p.canUndo} onClick={p.undo} title="Undo (Ctrl+Z)">Undo</button>
      <button className="tbtn" disabled={!p.canRedo} onClick={p.redo} title="Redo (Ctrl+Y)">Redo</button>
      <div className="tsep" />
      <button className="tbtn" onClick={() => p.zoomBy(1 / 1.2)} title="Zoom out">−</button>
      <button className="tbtn" onClick={p.zoomFit} title="Fit to screen" style={{ minWidth: 58 }}>{p.zoom}%</button>
      <button className="tbtn" onClick={() => p.zoomBy(1.2)} title="Zoom in">+</button>
      <button className="tbtn" onClick={p.zoomSel} title="Zoom to selection">Sel</button>
      <button className="tbtn" onClick={p.onPickImage} title="Upload image">Image</button>
      <button className={'tbtn' + (p.mode3d ? ' active' : '')} onClick={p.onToggle3d} title="Toggle 3D environment">3D</button>
      <div className="tsep" />
      <details className="plugmenu">
        <summary className="tbtn" title="One-click design actions">Plugins</summary>
        <div className="plugdrop">
          {plugs.length === 0 && <div className="empty-note">No plugins</div>}
          {plugs.map((g) => (
            <button key={g.id} className="plugitem" onClick={(e) => { e.currentTarget.parentElement.parentElement.removeAttribute('open'); p.onRunPlugin(g.id); }}>
              {g.name}
            </button>
          ))}
        </div>
      </details>
      <button className={'tbtn' + (p.tlOpen ? ' active' : '')} onClick={p.onToggleTimeline} title="Animation timeline">Timeline</button>
      <div className="tsep" />
      <button className="tbtn" onClick={p.onExportPng} title="Download PNG">Export PNG</button>
      <button className="tbtn" onClick={p.onSaveJson} title="Download design JSON">Save</button>
      <button className="tbtn" onClick={p.onLoadJson} title="Open design JSON">Open</button>
      <button className="tbtn" onClick={p.onOpenSettings} title="Settings">{GEAR}</button>
    </div>
  );
}

/* ================= 3D environment ================= */
export function List3D({ models, selectedId, onSelect, onDelete, width }) {
  return (
    <div className="side" style={width ? { width } : undefined}>
      <div className="sidetabs">
        <button className="sidetab on">Objects ({models.length})</button>
      </div>
      <div className="scroll">
        {models.length === 0 && <div className="empty-note">Empty scene.<br />Add a model from the right panel.</div>}
        {[...models].reverse().map((m) => (
          <div
            key={m.id}
            className={'layer' + (m.id === selectedId ? ' sel' : '')}
            onClick={() => onSelect(m.id)}
          >
            <span className="ltype">3D</span>
            <span className="nm">{m.name || m.kind}</span>
            <button className="licon" title="Delete"
              onClick={(e) => { e.stopPropagation(); onDelete(m.id); }}>×</button>
          </div>
        ))}
      </div>
      <div className="hint">Drag to orbit · scroll to zoom · click a model to select it.</div>
    </div>
  );
}

export function Panel3D({ models, selectedId, onAddModel, onPatchModel, onDeleteModel, autoRotate, setAutoRotate, onSnapshot, onFit, kinds }) {
  const sel = models.find((m) => m.id === selectedId) || null;
  return (
    <div className="side right">
      <h4>3D toolbox</h4>
      <div className="asset-grid" style={{ padding: '0 12px 12px' }}>
        {(kinds || []).map((k) => (
          <button key={k.id} className="asset-cell" onClick={() => onAddModel(k.id)} title={'Add ' + k.name}>
            <span className="asset-sw" style={{ background: k.sw }} />
            <span>{k.name}</span>
          </button>
        ))}
      </div>
      <h4>Scene</h4>
      <div className="prow">
        <div className="btnrow">
          <button className="tbtn" onClick={onSnapshot} title="Download PNG snapshot">Snapshot</button>
          <button className="tbtn" onClick={onFit} title="Reset camera">Refit</button>
        </div>
      </div>
      <div className="prow">
        <label className="setrow" style={{ margin: 0 }}>
          <input type="checkbox" checked={!!autoRotate} onChange={(e) => setAutoRotate(e.target.checked)} /> Auto-rotate
        </label>
      </div>
      {sel ? (
        <>
          <h4>{sel.name || sel.kind}</h4>
          <div className="prow">
            <label>Color</label>
            <div className="colorrow">
              <input type="color" value={sel.color || '#2f81f7'} onChange={(e) => onPatchModel(sel.id, { color: e.target.value })} />
              <input type="text" value={sel.color || ''} onChange={(e) => onPatchModel(sel.id, { color: e.target.value })} />
            </div>
            <div className="swatches">
              {SWATCHES.map((c) => (
                <div key={c} className={'sw' + (sel.color === c ? ' on' : '')} style={{ background: c }} onClick={() => onPatchModel(sel.id, { color: c })} />
              ))}
            </div>
          </div>
          <div className="prow">
            <label>Scale · {(sel.scale || 1).toFixed(2)}×</label>
            <input type="range" min="0.2" max="3" step="0.05" value={sel.scale || 1}
              onChange={(e) => onPatchModel(sel.id, { scale: +e.target.value })} />
          </div>
          <div className="prow">
            <div className="btnrow">
              <button className="tbtn danger" onClick={() => onDeleteModel(sel.id)}>Delete</button>
            </div>
          </div>
        </>
      ) : (
        <div className="hint">Select a model to edit its color and scale.</div>
      )}
    </div>
  );
}
/* ================= settings ================= */
export function SettingsModal({ open, onClose, settings, onSettings, onClearSave }) {
  if (!open) return null;
  return (
    <div className="modal-veil" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="modal-card">
        <div className="modal-head"><strong>Settings</strong>
          <button className="licon" onClick={onClose}>×</button>
        </div>
        <label className="setrow"><input type="checkbox" checked={!!settings.autosave} onChange={(e) => onSettings({ autosave: e.target.checked })} /> Autosave to this browser</label>
        <label className="setrow"><input type="checkbox" checked={!!settings.snap} onChange={(e) => onSettings({ snap: e.target.checked })} /> Snap dragging to grid</label>
        <div className="setrow"><span>Grid size</span>
          <input type="number" min="2" max="64" value={settings.grid || 8} onChange={(e) => onSettings({ grid: Math.max(2, +e.target.value || 8) })} style={{ width: 70 }} />
        </div>
        <div className="setrow"><span>Workspace</span>
          <select value={settings.workspace || 'dark'} onChange={(e) => onSettings({ workspace: e.target.value })}>
            <option value="dark">Dark</option>
            <option value="light">Light</option>
          </select>
        </div>
        <div className="setrow"><span>Default font</span>
          <select value={settings.font || FONTS[0]} onChange={(e) => onSettings({ font: e.target.value })}>
            {FONTS.map((f) => <option key={f} value={f}>{f.split(',')[0]}</option>)}
          </select>
        </div>
        <div className="setrow danger-zone">
          <button className="tbtn danger" onClick={onClearSave}>Clear saved data</button>
        </div>
        <div className="hint">BondUnity Canva · Phase 0 + motion build · saves locally in your browser.</div>
      </div>
    </div>
  );
}

/* ================= layers + assets + stock ================= */
export function LayersPanel({ shapes, selectedId, selectedIds, onSelect, onToggleSelect, onToggleVis, onToggleLock, onDelete, onMove, onRename, onGroup, onUngroup, tool, setTool, assets, onAddAsset, onUploadFile, onImportUrl, width }) {
  const [renaming, setRenaming] = useState(null);
  const [nameDraft, setNameDraft] = useState('');
  const [dragId, setDragId] = useState(null);
  const [tab, setTab] = useState('layers');
  const [urlDraft, setUrlDraft] = useState('');
  const [collapsed, setCollapsed] = useState({});
  const rows = [...shapes].reverse();
  const byId = new Map(shapes.map((s) => [s.id, s]));
  const roots = shapes.filter((s) => !s.parentId);
  const sel = selectedIds && selectedIds.length ? selectedIds : (selectedId ? [selectedId] : []);

  const commitRename = (id) => {
    if (nameDraft.trim()) onRename(id, nameDraft.trim());
    setRenaming(null);
  };

  const renderRow = (s, depth) => {
    const kids = (s.children || []).map((id) => byId.get(id)).filter(Boolean);
    const isFrame = s.type === 'frame';
    const shut = !!collapsed[s.id];
    return (
      <div key={s.id + ':' + depth}>
        <div
          className={'layer' + (sel.includes(s.id) ? ' sel' : '') + (s.visible === false ? ' hiddenly' : '')}
          style={{ paddingLeft: 8 + depth * 16 }}
          onClick={(e) => { if (e.shiftKey && onToggleSelect) onToggleSelect(s.id); else onSelect(s.id); }}
          draggable={renaming !== s.id}
          onDragStart={() => setDragId(s.id)}
          onDragOver={(e) => e.preventDefault()}
          onDrop={() => { if (dragId && dragId !== s.id) onMove(dragId, s.id); setDragId(null); }}
          onDoubleClick={() => { setRenaming(s.id); setNameDraft(s.name || ''); }}
          title={isFrame ? 'Double-click to rename · drop layers here to nest inside' : 'Double-click to rename · drag onto a frame to nest'}
        >
          {isFrame ? (
            <button className="licon" title={shut ? 'Expand' : 'Collapse'}
              onClick={(e) => { e.stopPropagation(); setCollapsed((c) => ({ ...c, [s.id]: !c[s.id] })); }}>
              {shut ? '▸' : '▾'}
            </button>
          ) : <span style={{ width: 18, flexShrink: 0 }} />}
          <span className="ltype">{TYPE_LABEL[s.type] || '?'}</span>
          <span className="nm">
            {renaming === s.id ? (
              <input
                autoFocus value={nameDraft}
                onChange={(e) => setNameDraft(e.target.value)}
                onBlur={() => commitRename(s.id)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') commitRename(s.id);
                  if (e.key === 'Escape') setRenaming(null);
                  e.stopPropagation();
                }}
                onClick={(e) => e.stopPropagation()}
              />
            ) : (s.name || s.type)}
          </span>
          <button className="licon" title={s.visible === false ? 'Show' : 'Hide'}
            onClick={(e) => { e.stopPropagation(); onToggleVis(s.id); }}>
            {s.visible === false ? '○' : '●'}
          </button>
          <button className="licon" title={s.locked ? 'Unlock' : 'Lock'}
            onClick={(e) => { e.stopPropagation(); onToggleLock(s.id); }}>
            {s.locked ? '▪' : '▫'}
          </button>
          <button className="licon" title="Delete"
            onClick={(e) => { e.stopPropagation(); onDelete(s.id); }}>×</button>
        </div>
        {isFrame && !shut && kids.map((k) => renderRow(k, depth + 1))}
      </div>
    );
  };

  return (
    <div className="side" style={width ? { width } : undefined}>
      <div className="sidetabs">
        <button className={'sidetab' + (tab === 'layers' ? ' on' : '')} onClick={() => setTab('layers')}>Layers ({shapes.length})</button>
        <button className={'sidetab' + (tab === 'assets' ? ' on' : '')} onClick={() => setTab('assets')}>Assets</button>
        <button className={'sidetab' + (tab === 'stock' ? ' on' : '')} onClick={() => setTab('stock')}>Stock</button>
      </div>
      {tab === 'stock' ? (
        <StockPanel onPick={onImportUrl} />
      ) : tab === 'assets' ? (
        <div className="scroll">
          <div className="prow" style={{ marginTop: 8 }}>
            <label>Upload image</label>
            <div className="btnrow">
              <button className="tbtn" onClick={onUploadFile}>Choose file</button>
            </div>
            <div className="colorrow" style={{ marginTop: 6 }}>
              <input type="text" placeholder="Paste image URL…" value={urlDraft} onChange={(e) => setUrlDraft(e.target.value)}
                onKeyDown={(e) => { if (e.key === 'Enter' && urlDraft.trim()) { onImportUrl(urlDraft.trim()); setUrlDraft(''); } e.stopPropagation(); }} />
              <button className="tbtn" onClick={() => { if (urlDraft.trim()) { onImportUrl(urlDraft.trim()); setUrlDraft(''); } }}>Add</button>
            </div>
            <div className="hint">…or just drag image files straight onto the canvas.</div>
          </div>
          <div className="asset-grid">
            {(assets || []).map((a) => (
              <button key={a.id} className="asset-cell" onClick={() => onAddAsset(a.id)} title={'Add ' + a.name}>
                <span className="asset-sw" style={{ background: a.sw }} />
                <span>{a.name}</span>
              </button>
            ))}
          </div>
          <div className="hint">Click an asset to drop it at the center of your view.</div>
        </div>
      ) : (
      <>
      <div className="toolgrid">
        <ToolButtons tool={tool} setTool={setTool} />
      </div>
      <h4>Stack</h4>
      <div className="btnrow" style={{ padding: '0 8px 8px' }}>
        <button className="tbtn" onClick={onGroup} title="Group selection (Ctrl+G)">Group</button>
        <button className="tbtn" onClick={onUngroup} title="Ungroup (Ctrl+Shift+G)">Ungroup</button>
      </div>
      <div className="scroll">
        {roots.length === 0 && <div className="empty-note">Empty canvas.<br />Pick a tool above, or press R for rectangle, T for text.</div>}
        {[...roots].reverse().map((s) => renderRow(s, 0))}
      </div>
      </>
      )}
    </div>
  );
}

export function ToolButtons({ tool, setTool }) {
  return (
    <>
      {TOOLS.map((t) => (
        <button
          key={t.id}
          className={'tbtn' + (tool === t.id ? ' active' : '')}
          onClick={() => setTool(t.id)}
        >{t.label}</button>
      ))}
    </>
  );
}

/* ================= image generator (free-licensed pool, keyless) ================= */
const ART_PRESETS = [
  { label: 'Post 1080', w: 1080, h: 1080 },
  { label: 'Story', w: 1080, h: 1920 },
  { label: 'HD 16:9', w: 1920, h: 1080 },
  { label: 'Phone', w: 390, h: 844 },
  { label: 'A4', w: 794, h: 1123 },
  { label: 'Default', w: 1200, h: 800 },
];

export function StockPanel({ onPick }) {
  const [q, setQ] = useState('');
  const [count, setCount] = useState(20);
  const [page, setPage] = useState(1);
  const [results, setResults] = useState([]);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');
  const [hasMore, setHasMore] = useState(false);

  const runGenerate = async (pg) => {
    const query = q.trim();
    if (!query || busy) return;
    setBusy(true); setErr('');
    try {
      const r = await searchPool(query, { count, page: pg });
      setResults(r.items);
      setHasMore(r.hasMore);
      setPage(pg);
      if (!r.items.length) setErr('Nothing safe found — try different words.');
    } catch (e) {
      setResults([]);
      setHasMore(false);
      setErr(e?.message || 'Generation failed.');
    }
    setBusy(false);
  };

  return (
    <div className="scroll">
      <div className="prow" style={{ marginTop: 8 }}>
        <label>Describe the image</label>
        <div className="colorrow">
          <input
            type="text" placeholder="Sunset over mountains…" value={q}
            onChange={(e) => setQ(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') runGenerate(1); e.stopPropagation(); }}
          />
          <button className="tbtn accent genbtn" disabled={busy} onClick={() => runGenerate(1)} title="Generate">{SPARK}</button>
        </div>
        <div className="genrow">
          <select value={count} onChange={(e) => setCount(+e.target.value)} title="Results per page">
            <option value={20}>20</option>
            <option value={50}>50</option>
            <option value={100}>100</option>
          </select>
          <button className="tbtn" disabled={busy || page <= 1} onClick={() => runGenerate(page - 1)}>‹</button>
          <span className="pgnum">pg {page}</span>
          <button className="tbtn" disabled={busy || !hasMore} onClick={() => runGenerate(page + 1)}>›</button>
        </div>
        {err && <div className="hint" style={{ color: 'var(--red)' }}>{err}</div>}
      </div>
      <div className="stock-grid">
        {results.map((r) => (
          <button key={r.id} className="stock-cell" onClick={() => onPick(r.full)} title={`${r.title} — ${r.credit}`}>
            <img src={r.thumb} alt="" loading="lazy" crossOrigin="anonymous" draggable={false} />
          </button>
        ))}
      </div>
      <div className="hint">Free-to-use licensed photos · explicit content filtered.</div>
    </div>
  );
}

/* ================= properties =================
   Continuous inputs (numbers, ranges, text, colors) preview live and
   collapse into ONE history entry per gesture (focus→blur / press→release).
   Discrete controls (swatches, buttons, selects) commit immediately. */
function useEndGestureOnRelease(onEnd) {
  useEffect(() => {
    const h = () => onEnd();
    window.addEventListener('pointerup', h);
    return () => window.removeEventListener('pointerup', h);
  }, [onEnd]);
}

function NField({ value, min, max, apply, G, style }) {
  return (
    <input
      type="number" min={min} max={max} style={style}
      value={Math.round(value ?? 0)}
      onFocus={() => G.begin('Edit layer')}
      onChange={(e) => {
        if (e.target.value === '' || isNaN(+e.target.value)) return;
        let v = +e.target.value;
        if (min != null) v = Math.max(min, v);
        if (max != null) v = Math.min(max, v);
        apply(v);
      }}
      onBlur={() => G.end()}
      onKeyDown={(e) => { if (e.key === 'Enter') e.target.blur(); e.stopPropagation(); }}
    />
  );
}

function RField({ value, min, max, apply, G }) {
  return (
    <input
      type="range" min={min} max={max} value={value}
      onPointerDown={() => G.begin('Edit layer')}
      onFocus={() => G.begin('Edit layer')}
      onChange={(e) => apply(+e.target.value)}
      onPointerUp={() => G.end()}
      onBlur={() => G.end()}
    />
  );
}

function TField({ value, apply, G, textarea, style }) {
  const Tag = textarea ? 'textarea' : 'input';
  return (
    <Tag
      type={textarea ? undefined : 'text'}
      value={value ?? ''} style={style}
      onFocus={() => G.begin('Edit layer')}
      onChange={(e) => apply(e.target.value)}
      onBlur={() => G.end()}
      onKeyDown={(e) => { if (!textarea && e.key === 'Enter') e.target.blur(); e.stopPropagation(); }}
    />
  );
}

export function PropsPanel({ shape, onPatch, onLivePatch, onBegin, onEnd, onAlign, onArrange, onDuplicate, onDelete, onEnhance, onRemoveBg, busy, onBoolOp, selCount, bg, setBg, art, setArt }) {
  useEndGestureOnRelease(onEnd || (() => {}));
  const G = {
    live: onLivePatch || onPatch,
    begin: onBegin || (() => {}),
    end: onEnd || (() => {}),
  };
  if (!shape) {
    return (
      <div className="side right">
        <h4>Canvas</h4>
        <div className="prow">
          <label>Artboard background</label>
          <div className="colorrow">
            <input type="color" value={bg} onChange={(e) => setBg(e.target.value)} />
            <input type="text" value={bg} onChange={(e) => setBg(e.target.value)} />
          </div>
          <div className="swatches">
            {['#ffffff', '#0d1117', '#f6f0e6', '#e8f0fe', '#fef3c7', '#dcfce7', '#fee2e2'].map((c) => (
              <div key={c} className={'sw' + (bg === c ? ' on' : '')} style={{ background: c }} onClick={() => setBg(c)} />
            ))}
          </div>
        </div>
        <div className="prow">
          <label>Artboard</label>
          <div style={{ color: 'var(--muted)', fontSize: 12, marginBottom: 6 }}>{(art?.w || 1200)} × {(art?.h || 800)} px</div>
          {setArt && (
            <>
              <div className="colorrow">
                <NField value={art?.w || 1200} min={50} max={4000} apply={(v) => setArt((a) => ({ ...a, w: Math.round(v) }))} G={{ begin() {}, end() {}, live(v) { return v; } }} />
                <NField value={art?.h || 800} min={50} max={4000} apply={(v) => setArt((a) => ({ ...a, h: Math.round(v) }))} G={{ begin() {}, end() {}, live(v) { return v; } }} />
              </div>
              <div className="btnrow" style={{ marginTop: 6 }}>
                {ART_PRESETS.map((p) => (
                  <button key={p.label} className="tbtn" title={`${p.w}×${p.h}`} onClick={() => setArt({ x: 0, y: 0, w: p.w, h: p.h })}>{p.label}</button>
                ))}
              </div>
              <div className="hint">Objects dragged outside the artboard are hidden, like Figma.</div>
            </>
          )}
        </div>
        <div className="hint">
          Select a layer to edit it.<br /><br />
          <span className="kbd">Ctrl+wheel</span> zoom · <span className="kbd">Space</span> pan ·
          <span className="kbd">M</span> lasso · <span className="kbd">Shift+click</span> multi-select ·
          <span className="kbd">R</span>/<span className="kbd">O</span>/<span className="kbd">T</span> shapes ·
          <span className="kbd">Del</span> delete · <span className="kbd">Ctrl+D</span> duplicate
        </div>
      </div>
    );
  }

  const isText = shape.type === 'text';
  const isLine = shape.type === 'line' || shape.type === 'pen';
  const hasFill = !isLine;
  const t = shape.transform || { x: 0, y: 0, rotation: 0 };
  const z = shape.size || { width: 0, height: 0 };
  const fill = fillOf(shape), stroke = strokeOf(shape), sw = strokeWOf(shape);

  return (
    <div className="side right">
      <h4>{shape.name || shape.type}</h4>
      <div className="scroll" style={{ padding: 0 }}>
        {!isLine && (
          <div className="prow">
            <label>Position (x · y)</label>
            <div className="colorrow">
              <NField value={t.x} apply={(v) => G.live({ x: Math.round(v) })} G={G} />
              <NField value={t.y} apply={(v) => G.live({ y: Math.round(v) })} G={G} />
            </div>
          </div>
        )}
        {hasFill && (
          <div className="prow">
            <label>Fill</label>
            <div className="colorrow">
              <input type="color" value={fill} onFocus={() => G.begin('Edit layer')} onChange={(e) => G.live({ fill: e.target.value })} onBlur={() => G.end()} />
              <TField value={fill} apply={(v) => G.live({ fill: v })} G={G} />
            </div>
            <div className="swatches">
              {SWATCHES.map((c) => (
                <div key={c} className={'sw' + (fill === c ? ' on' : '')} style={{ background: c }} onClick={() => onPatch({ fill: c }, 'Edit fill')} />
              ))}
            </div>
          </div>
        )}
        <div className="prow">
          <label>{isText ? 'Text color' : 'Stroke'} {shape.type === 'rect' || shape.type === 'ellipse' ? '(0 = none)' : ''}</label>
          <div className="colorrow">
            <input type="color" value={stroke} onFocus={() => G.begin('Edit layer')} onChange={(e) => G.live({ stroke: e.target.value })} onBlur={() => G.end()} />
            <NField value={sw} min={0} max={60} apply={(v) => G.live({ strokeWidth: v })} G={G} />
          </div>
        </div>
        {isText && (
          <>
            <div className="prow">
              <label>Text</label>
              <TField textarea value={shape.text || ''} apply={(v) => G.live({ text: v })} G={G} />
            </div>
            <div className="prow">
              <label>Font</label>
              <select value={shape.fontFamily} onChange={(e) => onPatch({ fontFamily: e.target.value }, 'Edit font')}>
                {FONTS.map((f) => <option key={f} value={f}>{f.split(',')[0]}</option>)}
              </select>
            </div>
            <div className="prow">
              <label>Size · <NField value={shape.fontSize || 32} min={6} max={400} apply={(v) => G.live({ fontSize: v })} G={G} style={{ width: 70 }} /></label>
              <RField value={shape.fontSize || 32} min={6} max={200} apply={(v) => G.live({ fontSize: v })} G={G} />
            </div>
            <div className="prow">
              <label>Align</label>
              <div className="btnrow">
                {['left', 'center', 'right'].map((a) => (
                  <button key={a} className={'tbtn' + ((shape.align || 'left') === a ? ' active' : '')} onClick={() => onPatch({ align: a }, 'Edit text align')}>{a}</button>
                ))}
              </div>
            </div>
            <div className="prow">
              <label>Line height · {(shape.lineHeight || 1.2).toFixed(2)}</label>
              <RField value={(shape.lineHeight || 1.2) * 100} min={60} max={300} apply={(v) => G.live({ lineHeight: v / 100 })} G={G} />
            </div>
            <div className="prow">
              <label>Letter spacing · {shape.letterSpacing || 0}px</label>
              <RField value={shape.letterSpacing || 0} min={-5} max={40} apply={(v) => G.live({ letterSpacing: v })} G={G} />
            </div>
          </>
        )}
        {shape.type === 'image' && (
          <div className="prow">
            <label>Image tools</label>
            <div className="btnrow">
              <button className="tbtn" disabled={!!busy} onClick={onEnhance} title="Auto brightness + contrast">Enhance</button>
              <button className="tbtn" disabled={!!busy} onClick={onRemoveBg} title="AI background removal (downloads model once)">Cut bg</button>
            </div>
            {busy && <div className="hint">{busy}</div>}
            <label style={{ marginTop: 8 }}>Brightness · {Math.round(((shape.imgAdj?.b || 0) + 1) * 50)}%</label>
            <RField value={Math.round(((shape.imgAdj?.b || 0) + 1) * 50)} min={0} max={100} apply={(v) => G.live({ imgAdj: { ...(shape.imgAdj || {}), b: v / 50 - 1 } })} G={G} />
            <label style={{ marginTop: 8 }}>Contrast · {Math.round(shape.imgAdj?.c || 0)}</label>
            <RField value={Math.round(shape.imgAdj?.c || 0)} min={-100} max={100} apply={(v) => G.live({ imgAdj: { ...(shape.imgAdj || {}), c: v } })} G={G} />
            <label style={{ marginTop: 8 }}>Saturation · {Math.round((shape.imgAdj?.s || 0) * 100)}</label>
            <RField value={Math.round((shape.imgAdj?.s || 0) * 100)} min={-100} max={200} apply={(v) => G.live({ imgAdj: { ...(shape.imgAdj || {}), s: v / 100 } })} G={G} />
            <div className="btnrow" style={{ marginTop: 8 }}>
              <button className="tbtn" onClick={() => onPatch({ imgAdj: { b: 0, c: 0, s: 0 } }, 'Reset image filters')}>Reset filters</button>
            </div>
          </div>
        )}
        {!isLine && !isText && (
          <div className="prow">
            <label>Size (w × h)</label>
            <div className="colorrow">
              <NField value={z.width} min={4} apply={(v) => G.live({ width: v })} G={G} />
              <NField value={z.height} min={4} apply={(v) => G.live({ height: v })} G={G} />
            </div>
          </div>
        )}
        {shape.type === 'rect' && (
          <div className="prow">
            <label>Corner radius · {shape.cornerRadius || 0}</label>
            <RField value={shape.cornerRadius || 0} min={0} max={200} apply={(v) => G.live({ cornerRadius: v })} G={G} />
          </div>
        )}
        <div className="prow">
          <label>Opacity · {Math.round((shape.opacity ?? 1) * 100)}%</label>
          <RField value={Math.round((shape.opacity ?? 1) * 100)} min={5} max={100} apply={(v) => G.live({ opacity: v / 100 })} G={G} />
        </div>
        <div className="prow">
          <label>Rotation · {Math.round(t.rotation || 0)}°</label>
          <RField value={Math.round(t.rotation || 0)} min={-180} max={180} apply={(v) => G.live({ rotation: v })} G={G} />
        </div>
        {(shape.type === 'rect' || shape.type === 'ellipse' || shape.type === 'line' || shape.type === 'pen') && (
          <div className="prow">
            <label>Stroke style</label>
            <div className="btnrow">
              <button className={'tbtn' + (!shape.dash ? ' active' : '')} onClick={() => onPatch({ dash: null }, 'Edit stroke style')}>Solid</button>
              <button className={'tbtn' + (shape.dash && shape.dash[0] === 10 ? ' active' : '')} onClick={() => onPatch({ dash: [10, 8] }, 'Edit stroke style')}>Dashed</button>
              <button className={'tbtn' + (shape.dash && shape.dash[0] === 3 ? ' active' : '')} onClick={() => onPatch({ dash: [3, 5] }, 'Edit stroke style')}>Dotted</button>
            </div>
          </div>
        )}
        <div className="prow">
          <label>Shadow</label>
          <div className="btnrow">
            <button className={'tbtn' + (shape.shadow?.on ? ' active' : '')} onClick={() => onPatch({ shadow: { on: !(shape.shadow?.on), color: shape.shadow?.color || '#000000', blur: shape.shadow?.blur ?? 12, ox: shape.shadow?.ox || 0, oy: shape.shadow?.oy ?? 8 } }, 'Edit shadow')}>
              {shape.shadow?.on ? 'On' : 'Off'}
            </button>
            {shape.shadow?.on && (
              <input type="color" value={shape.shadow.color || '#000000'} onChange={(e) => onPatch({ shadow: { ...shape.shadow, color: e.target.value } }, 'Edit shadow')} style={{ width: 34, height: 28 }} />
            )}
          </div>
          {shape.shadow?.on && (
            <>
              <label style={{ marginTop: 8 }}>Blur · {shape.shadow.blur ?? 12}</label>
              <RField value={shape.shadow.blur ?? 12} min={0} max={60} apply={(v) => G.live({ shadow: { ...shape.shadow, blur: v } })} G={G} />
              <label style={{ marginTop: 8 }}>Offset Y · {shape.shadow.oy ?? 8}</label>
              <RField value={shape.shadow.oy ?? 8} min={-60} max={60} apply={(v) => G.live({ shadow: { ...shape.shadow, oy: v } })} G={G} />
            </>
          )}
        </div>
        <div className="prow">
          <label>Align to artboard</label>
          <div className="align-grid">
            <button className="tbtn" onClick={() => onAlign('left')} title="Align left">⇤</button>
            <button className="tbtn" onClick={() => onAlign('center')} title="Center">⇔</button>
            <button className="tbtn" onClick={() => onAlign('right')} title="Align right">⇥</button>
            <button className="tbtn" onClick={() => onAlign('top')} title="Align top">⇡</button>
            <button className="tbtn" onClick={() => onAlign('middle')} title="Middle">⇕</button>
            <button className="tbtn" onClick={() => onAlign('bottom')} title="Align bottom">⇣</button>
          </div>
        </div>
        <div className="prow">
          <label>Arrange</label>
          <div className="btnrow">
            <button className="tbtn" onClick={() => onArrange('front')}>Front</button>
            <button className="tbtn" onClick={() => onArrange('forward')}>+1</button>
            <button className="tbtn" onClick={() => onArrange('backward')}>−1</button>
            <button className="tbtn" onClick={() => onArrange('back')}>Back</button>
          </div>
        </div>
        {(selCount || 0) >= 2 && (
          <div className="prow">
            <label>Boolean ({selCount} selected)</label>
            <div className="btnrow">
              <button className="tbtn" onClick={() => onBoolOp('union')} title="Merge into one shape">Union</button>
              <button className="tbtn" onClick={() => onBoolOp('subtract')} title="Cut others out of the first">Subtract</button>
              <button className="tbtn" onClick={() => onBoolOp('intersect')} title="Keep only overlap">Intersect</button>
              <button className="tbtn" onClick={() => onBoolOp('exclude')} title="Keep non-overlapping parts">Exclude</button>
            </div>
            <div className="hint">Closed shapes only (rect, ellipse, closed paths).</div>
          </div>
        )}
        <div className="prow">
          <div className="btnrow">
            <button className="tbtn" onClick={onDuplicate}>Duplicate</button>
            <button className="tbtn danger" onClick={onDelete}>Delete</button>
          </div>
        </div>
      </div>
    </div>
  );
}
