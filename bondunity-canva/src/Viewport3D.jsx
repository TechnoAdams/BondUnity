import { useEffect, useRef } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

const GEOS = {
  box: () => new THREE.BoxGeometry(2, 2, 2),
  sphere: () => new THREE.SphereGeometry(1.2, 48, 32),
  cylinder: () => new THREE.CylinderGeometry(1, 1, 2, 48),
  cone: () => new THREE.ConeGeometry(1.2, 2.2, 48),
  torus: () => new THREE.TorusGeometry(1.1, 0.42, 24, 64),
};

export const MODEL_KINDS = [
  { id: 'box', name: 'Cube', sw: '#2f81f7' },
  { id: 'sphere', name: 'Sphere', sw: '#a371f7' },
  { id: 'cylinder', name: 'Cylinder', sw: '#3fb950' },
  { id: 'cone', name: 'Cone', sw: '#f0883e' },
  { id: 'torus', name: 'Torus', sw: '#58a6ff' },
];

export function isModelKind(k) {
  return Object.prototype.hasOwnProperty.call(GEOS, k);
}

/* Imperative three.js viewport. React owns the models array; three owns pixels. */
export default function Viewport3D({ models, selectedId, onSelect, apiRef, autoRotate }) {
  const mountRef = useRef(null);
  const stateRef = useRef({});
  const onSelectRef = useRef(onSelect);
  onSelectRef.current = onSelect;
  const downPos = useRef(null);

  useEffect(() => {
    const el = mountRef.current;
    if (!el) return;
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    el.appendChild(renderer.domElement);
    const scene = new THREE.Scene();
    scene.background = new THREE.Color(0x05070c);
    const camera = new THREE.PerspectiveCamera(50, 1, 0.1, 1000);
    camera.position.set(6, 5, 9);
    const ctl = new OrbitControls(camera, renderer.domElement);
    ctl.enableDamping = true;
    ctl.target.set(0, 1, 0);
    const grid = new THREE.GridHelper(30, 30, 0x2f81f7, 0x1e2635);
    scene.add(grid);
    scene.add(new THREE.AmbientLight(0xffffff, 0.75));
    const key = new THREE.DirectionalLight(0xffffff, 1.6);
    key.position.set(6, 10, 7);
    scene.add(key);
    const group = new THREE.Group();
    scene.add(group);
    const ray = new THREE.Raycaster();
    const ptr = new THREE.Vector2();
    const resize = () => {
      const w = el.clientWidth || 2, h = el.clientHeight || 2;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
    };
    resize();
    const ro = new ResizeObserver(resize);
    ro.observe(el);
    let raf = 0;
    const loop = () => {
      raf = requestAnimationFrame(loop);
      ctl.update();
      renderer.render(scene, camera);
    };
    loop();
    const onDown = (e) => { downPos.current = { x: e.clientX, y: e.clientY }; };
    const onClick = (e) => {
      const d = downPos.current;
      if (d) {
        const dx = e.clientX - d.x, dy = e.clientY - d.y;
        if (dx * dx + dy * dy > 25) return; // was an orbit drag
      }
      const r = renderer.domElement.getBoundingClientRect();
      ptr.x = ((e.clientX - r.left) / r.width) * 2 - 1;
      ptr.y = -((e.clientY - r.top) / r.height) * 2 + 1;
      ray.setFromCamera(ptr, camera);
      const hits = ray.intersectObjects(group.children, false);
      onSelectRef.current(hits.length ? hits[0].object.userData.mid : null);
    };
    renderer.domElement.addEventListener('pointerdown', onDown);
    renderer.domElement.addEventListener('click', onClick);
    stateRef.current = { renderer, scene, camera, ctl, group, ro, raf };
    if (apiRef) {
      apiRef.current.snapshot = (name) => {
        renderer.render(scene, camera);
        const a = document.createElement('a');
        a.download = String(name || 'bondunity-3d').replace(/[^\w\- ]+/g, '') + '.png';
        a.href = renderer.domElement.toDataURL('image/png');
        a.click();
      };
      apiRef.current.fit = () => {
        camera.position.set(6, 5, 9);
        ctl.target.set(0, 1, 0);
      };
    }
    return () => {
      cancelAnimationFrame(raf);
      ro.disconnect();
      renderer.domElement.removeEventListener('pointerdown', onDown);
      renderer.domElement.removeEventListener('click', onClick);
      ctl.dispose();
      renderer.dispose();
      if (renderer.domElement.parentElement === el) el.removeChild(renderer.domElement);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    const { group } = stateRef.current;
    if (!group) return;
    for (let i = group.children.length - 1; i >= 0; i--) {
      const m = group.children[i];
      if (!models.find((x) => x.id === m.userData.mid)) {
        group.remove(m);
        m.geometry?.dispose();
        const mt = m.material;
        if (Array.isArray(mt)) mt.forEach((x) => x.dispose());
        else mt?.dispose();
      }
    }
    models.forEach((def, k) => {
      let mesh = group.children.find((m) => m.userData.mid === def.id);
      if (!mesh) {
        const geo = GEOS[def.kind] ? GEOS[def.kind]() : GEOS.box();
        mesh = new THREE.Mesh(
          geo,
          new THREE.MeshStandardMaterial({ color: def.color || '#2f81f7', roughness: 0.45, metalness: 0.15 })
        );
        mesh.userData.mid = def.id;
        mesh.position.set(((k % 3) - 1) * 3.2, def.pos?.y ?? 1.2, (Math.floor(k / 3) % 3 - 1) * 3.2);
        group.add(mesh);
      }
      mesh.material.color.set(def.color || '#2f81f7');
      const sc = def.scale || 1;
      mesh.scale.set(sc, sc, sc);
      if (def.pos) mesh.position.set(def.pos.x, def.pos.y, def.pos.z);
      const isSel = def.id === selectedId;
      if (isSel && !mesh.userData.ring) {
        const ring = new THREE.Mesh(
          new THREE.TorusGeometry(2.1, 0.05, 8, 64),
          new THREE.MeshBasicMaterial({ color: 0x2f81f7 })
        );
        ring.rotation.x = Math.PI / 2;
        ring.position.y = -1.2;
        mesh.add(ring);
        mesh.userData.ring = ring;
      } else if (!isSel && mesh.userData.ring) {
        const ring = mesh.userData.ring;
        mesh.remove(ring);
        ring.geometry.dispose();
        ring.material.dispose();
        mesh.userData.ring = null;
      }
    });
  }, [models, selectedId]);

  useEffect(() => {
    if (stateRef.current.ctl) stateRef.current.ctl.autoRotate = !!autoRotate;
  }, [autoRotate]);

  return <div ref={mountRef} className="viewport3d" />;
}
