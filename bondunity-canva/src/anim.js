/* Animation engine: transient Konva-node animation for timeline preview.
   React state is NEVER touched during playback — nodes mutate directly and
   are restored from captured bases on stop. History stays clean. */

export const EASINGS = {
  smooth: (t) => 1 - Math.pow(1 - t, 3),
  linear: (t) => t,
  snappy: (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
};

export const ANIM_TYPES = [
  { id: 'none', label: 'None' },
  { id: 'rise', label: 'Fly up' },
  { id: 'fly-down', label: 'Fly down' },
  { id: 'fly-left', label: 'Fly left' },
  { id: 'fly-right', label: 'Fly right' },
  { id: 'fade', label: 'Fade in' },
  { id: 'fade-out', label: 'Fade out' },
  { id: 'zoom', label: 'Zoom in' },
  { id: 'zoom-out', label: 'Zoom out' },
  { id: 'spin', label: 'Spin' },
];

/** Natural-language → animation. "fly up in 2s", "zoom in", "fade out slowly". */
export function parseAnimText(str) {
  const s = String(str || '').toLowerCase();
  let type = 'rise';
  if (s.includes('zoom out')) type = 'zoom-out';
  else if (s.includes('zoom')) type = 'zoom';
  else if (s.includes('fade out') || s.includes('disappear') || s.includes('fade away')) type = 'fade-out';
  else if (s.includes('fade') || s.includes('appear')) type = 'fade';
  else if (s.includes('spin') || s.includes('rotate')) type = 'spin';
  else if (s.includes('down')) type = 'fly-down';
  else if (s.includes('left')) type = 'fly-left';
  else if (s.includes('right')) type = 'fly-right';
  else if (s.includes('up') || s.includes('rise') || s.includes('fly')) type = 'rise';
  let dur = 800;
  const sec = s.match(/(\d+(?:\.\d+)?)\s*(s|sec|second)/);
  const ms = s.match(/(\d+)\s*ms/);
  if (sec) dur = Math.min(10000, Math.max(120, parseFloat(sec[1]) * 1000));
  else if (ms) dur = Math.min(10000, Math.max(120, parseInt(ms[1], 10)));
  else if (s.includes('slow')) dur = 1600;
  else if (s.includes('fast') || s.includes('quick')) dur = 400;
  return { type, dur };
}

export function totalDuration(anims) {
  let m = 600;
  for (const id of Object.keys(anims || {})) {
    const a = anims[id];
    if (a && a.type && a.type !== 'none') m = Math.max(m, (a.delay || 0) + (a.dur || 800));
  }
  return m;
}

/** Apply one frame. base = {x,y,opacity,rotation} captured at play(). */
export function applyFrame(node, base, anim, tGlobal, easeFn) {
  if (!node || !anim || anim.type === 'none') return;
  const dur = Math.max(120, anim.dur || 800);
  const delay = Math.max(0, anim.delay || 0);
  const raw = Math.min(1, Math.max(0, (tGlobal - delay) / dur));
  const p = easeFn(raw);
  const DIST = 70;
  switch (anim.type) {
    case 'rise':
      node.x(base.x);
      node.y(base.y + (1 - p) * DIST);
      node.opacity(p);
      break;
    case 'fly-down':
      node.x(base.x);
      node.y(base.y - (1 - p) * DIST);
      node.opacity(p);
      break;
    case 'fly-left':
      node.y(base.y);
      node.x(base.x + (1 - p) * DIST);
      node.opacity(p);
      break;
    case 'fly-right':
      node.y(base.y);
      node.x(base.x - (1 - p) * DIST);
      node.opacity(p);
      break;
    case 'fade':
      node.opacity(p);
      break;
    case 'fade-out':
      node.opacity(1 - p);
      break;
    case 'zoom':
      node.scaleX(0.5 + 0.5 * p);
      node.scaleY(0.5 + 0.5 * p);
      node.opacity(p);
      break;
    case 'zoom-out':
      node.scaleX(1.5 - 0.5 * p);
      node.scaleY(1.5 - 0.5 * p);
      node.opacity(p);
      break;
    case 'spin':
      node.rotation(base.rotation + p * 360);
      node.opacity(Math.min(1, p * 2));
      break;
    default:
      break;
  }
}

export function restoreNode(node, base) {
  if (!node || !base) return;
  node.x(base.x);
  node.y(base.y);
  node.opacity(base.opacity);
  node.rotation(base.rotation);
  node.scaleX(1);
  node.scaleY(1);
}

/** Record the live Konva layer canvas to WebM while `driver(msElapsed)` plays frames. */
export function recordLayer(layer, totalMs, driver, onDone, onError) {
  try {
    const canvas = layer.getCanvas()._canvas;
    const stream = canvas.captureStream(30);
    const mime = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm']
      .find((m) => window.MediaRecorder && window.MediaRecorder.isTypeSupported(m));
    if (!mime) throw new Error('WebM recording not supported in this browser');
    const rec = new window.MediaRecorder(stream, { mimeType: mime, videoBitsPerSecond: 8_000_000 });
    const chunks = [];
    rec.ondataavailable = (e) => { if (e.data && e.data.size) chunks.push(e.data); };
    rec.onstop = () => onDone(new Blob(chunks, { type: 'video/webm' }));
    rec.start(200);
    const t0 = performance.now();
    const tick = () => {
      const t = performance.now() - t0;
      if (t >= totalMs) {
        driver(totalMs);
        setTimeout(() => rec.stop(), 250);
        return;
      }
      driver(t);
      requestAnimationFrame(tick);
    };
    requestAnimationFrame(tick);
    return rec;
  } catch (e) {
    if (onError) onError(e);
    return null;
  }
}
