/* Click-to-add asset presets. Each factory takes the drop center and
   returns plain node attrs (App wraps them in makeNode + commits). */

function starPoints(cx, cy, rOuter, rInner, tips = 5) {
  const pts = [];
  for (let i = 0; i < tips * 2; i++) {
    const r = i % 2 === 0 ? rOuter : rInner;
    const a = (Math.PI / tips) * i - Math.PI / 2;
    pts.push(cx + r * Math.cos(a), cy + r * Math.sin(a));
  }
  return pts;
}

export const ASSETS = [
  {
    id: 'star', name: 'Star', sw: '#f0883e',
    make: (cx, cy) => ({
      type: 'line', name: 'Star', x: 0, y: 0, closed: true,
      points: starPoints(cx, cy, 70, 30),
      stroke: '#f0883e', strokeWidth: 6, fill: '#f0883e', opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'arrow', name: 'Arrow', sw: '#58a6ff',
    make: (cx, cy) => ({
      type: 'line', name: 'Arrow', x: 0, y: 0, closed: true,
      points: [cx - 70, cy - 16, cx + 20, cy - 16, cx + 20, cy - 34, cx + 70, cy, cx + 20, cy + 34, cx + 20, cy + 16, cx - 70, cy + 16],
      stroke: '#58a6ff', strokeWidth: 4, fill: '#58a6ff', opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'badge', name: 'Badge', sw: '#3fb950',
    make: (cx, cy) => ({
      type: 'ellipse', name: 'Badge', x: cx - 60, y: cy - 60, width: 120, height: 120,
      fill: '#3fb950', stroke: '#1d6b32', strokeWidth: 4, opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'phone', name: 'Phone frame', sw: '#e6edf3',
    make: (cx, cy) => ({
      type: 'rect', name: 'Phone frame', x: cx - 195, y: cy - 422, width: 390, height: 844,
      fill: '#ffffff', stroke: '#30363d', strokeWidth: 3, cornerRadius: 36, opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'post', name: 'Square post', sw: '#a371f7',
    make: (cx, cy) => ({
      type: 'rect', name: 'Square post', x: cx - 270, y: cy - 270, width: 540, height: 540,
      fill: '#161b22', stroke: '#a371f7', strokeWidth: 3, cornerRadius: 12, opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'story', name: 'Story', sw: '#2f81f7',
    make: (cx, cy) => ({
      type: 'rect', name: 'Story', x: cx - 180, y: cy - 320, width: 360, height: 640,
      fill: '#0d1117', stroke: '#2f81f7', strokeWidth: 3, cornerRadius: 20, opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'banner', name: 'Banner', sw: '#f85149',
    make: (cx, cy) => ({
      type: 'rect', name: 'Banner', x: cx - 300, y: cy - 80, width: 600, height: 160,
      fill: '#2f81f7', stroke: '#1b4fa0', strokeWidth: 0, cornerRadius: 24, opacity: 1, rotation: 0,
    }),
  },
  {
    id: 'heading', name: 'Heading text', sw: '#e6edf3',
    make: (cx, cy) => ({
      type: 'text', name: 'Heading', x: cx - 260, y: cy - 30, width: 520,
      text: 'Design something great', fontSize: 56, fontFamily: 'Inter, system-ui, sans-serif',
      fill: '#111111', align: 'center', opacity: 1, rotation: 0,
    }),
  },
];
