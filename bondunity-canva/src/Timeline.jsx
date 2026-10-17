import { useState } from 'react';
import { ANIM_TYPES } from './anim';

const TYPE_CHIPS = ['fly up', 'fly down', 'fly left', 'fly right', 'zoom in', 'zoom out', 'fade in', 'fade out', 'spin'];

/* Timeline with three modes:
   normal   — per-layer rows (effect, duration, delay)
   software — Blender/Maya-style tracks with keyframe bars on a time ruler
   type     — describe motion in words ("fly up in 2s") and apply to selection */
export default function Timeline({
  shapes, anims, onAnimChange, totalMs, tlState,
  onPlay, onPause, onStop, onExport, onClose, barRef, timeLabel, easing, setEasing,
  tlMode, setTlMode, onApplyText,
}) {
  const [typeText, setTypeText] = useState('');
  const rows = [...shapes].reverse().slice(0, 60);
  const fmt = (ms) => (ms / 1000).toFixed(1) + 's';
  const active = rows.filter((s) => anims[s.id] && anims[s.id].type !== 'none');

  const ruler = [];
  const step = totalMs > 8000 ? 2000 : totalMs > 4000 ? 1000 : 500;
  for (let t = 0; t <= totalMs; t += step) ruler.push(t);

  const applyType = () => {
    if (!typeText.trim()) return;
    onApplyText(typeText.trim());
    setTypeText('');
  };

  return (
    <div className="timeline">
      <div className="tl-head">
        <strong>Timeline</strong>
        <span className="tl-total">{fmt(totalMs)}</span>
        <div className="tl-transport">
          {tlState !== 'playing'
            ? <button className="tbtn accent" onClick={onPlay} title="Play preview">▶</button>
            : <button className="tbtn accent" onClick={onPause} title="Pause">⏸</button>}
          <button className="tbtn" onClick={onStop} title="Stop and reset">⏹</button>
          <button className="tbtn" onClick={onExport} title="Record preview to WebM video">Export video</button>
        </div>
        <div className="tl-modes">
          {[['normal', 'Normal'], ['software', 'Software'], ['type', 'Type']].map(([id, label]) => (
            <button key={id} className={'tbtn' + (tlMode === id ? ' active' : '')} onClick={() => setTlMode(id)}>{label}</button>
          ))}
        </div>
        <label className="tl-ease">Easing
          <select value={easing} onChange={(e) => setEasing(e.target.value)}>
            <option value="smooth">Smooth</option>
            <option value="linear">Linear</option>
            <option value="snappy">Snappy</option>
          </select>
        </label>
        <span className="tl-time">{timeLabel}</span>
        <button className="licon" onClick={onClose} title="Close timeline">×</button>
      </div>
      <div className="tl-track">
        <div className="tl-playhead" ref={barRef} />
      </div>

      {tlMode === 'type' && (
        <div className="tl-type">
          <input
            type="text" placeholder='Describe motion — e.g. "fly up in 2 seconds" or "zoom in fast"'
            value={typeText} onChange={(e) => setTypeText(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') applyType(); e.stopPropagation(); }}
          />
          <button className="tbtn accent" onClick={applyType}>Animate selected</button>
          <div className="tl-chips">
            {TYPE_CHIPS.map((c) => (
              <button key={c} className="tbtn" onClick={() => onApplyText(c)}>{c}</button>
            ))}
          </div>
        </div>
      )}

      {tlMode === 'software' && (
        <div className="tl-rows sw">
          <div className="sw-ruler">
            <span className="tl-name" />
            <div className="sw-lane">
              {ruler.map((t) => (
                <span key={t} className="sw-tick" style={{ left: (t / totalMs) * 100 + '%' }}>{fmt(t)}</span>
              ))}
            </div>
          </div>
          {rows.length === 0 && <div className="empty-note">Add layers, then give them motion.</div>}
          {rows.map((s) => {
            const a = anims[s.id] || { type: 'none', dur: 800, delay: 0 };
            const on = a.type !== 'none';
            const left = ((a.delay || 0) / totalMs) * 100;
            const width = Math.max(((a.dur || 800) / totalMs) * 100, 1.5);
            return (
              <div className="tl-row sw-row" key={s.id}>
                <span className="tl-name" title={s.name || s.type}>{s.name || s.type}</span>
                <div className="sw-lane">
                  {on && (
                    <div className="sw-bar" style={{ left: left + '%', width: width + '%' }} title={`${a.type} · ${fmt(a.delay || 0)} → ${fmt((a.delay || 0) + (a.dur || 800))}`}>
                      <span className="sw-key l" />
                      <span className="sw-label">{a.type}</span>
                      <span className="sw-key r" />
                    </div>
                  )}
                </div>
                <select value={a.type} onChange={(e) => onAnimChange(s.id, { type: e.target.value })}>
                  {ANIM_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
              </div>
            );
          })}
        </div>
      )}

      {tlMode === 'normal' && (
        <div className="tl-rows">
          {rows.length === 0 && <div className="empty-note">Add layers, then give them motion here.</div>}
          {rows.map((s) => {
            const a = anims[s.id] || { type: 'none', dur: 800, delay: 0 };
            return (
              <div className="tl-row" key={s.id}>
                <span className="tl-name" title={s.name || s.type}>{s.name || s.type}</span>
                <select value={a.type} onChange={(e) => onAnimChange(s.id, { type: e.target.value })}>
                  {ANIM_TYPES.map((t) => <option key={t.id} value={t.id}>{t.label}</option>)}
                </select>
                <label>dur <input type="number" min="120" max="10000" step="100" value={a.dur || 800}
                  onChange={(e) => onAnimChange(s.id, { dur: Math.max(120, +e.target.value || 800) })} /></label>
                <label>delay <input type="number" min="0" max="20000" step="100" value={a.delay || 0}
                  onChange={(e) => onAnimChange(s.id, { delay: Math.max(0, +e.target.value || 0) })} /></label>
                <span className="tl-span">{a.type !== 'none' ? `${((a.delay || 0) / 1000).toFixed(1)}s → ${(((a.delay || 0) + (a.dur || 800)) / 1000).toFixed(1)}s` : '—'}</span>
              </div>
            );
          })}
        </div>
      )}
      {tlMode !== 'type' && active.length === 0 && rows.length > 0 && (
        <div className="hint" style={{ padding: '4px 12px 8px' }}>Nothing animated yet — set an effect on any row above, or use Type mode.</div>
      )}
    </div>
  );
}
