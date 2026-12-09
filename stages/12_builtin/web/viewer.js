// Квартира 205 — браузерный просмотрщик. Загружает apt205.glb (собирается ./rebuild.sh).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { PointerLockControls } from 'three/addons/controls/PointerLockControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';

const EYE = 1.6;          // высота глаз, м
const SPEED = 1.8;        // скорость ходьбы, м/с (Shift — ×2)
const RADIUS = 0.25;      // «толщина» человека для столкновений, м

// Порядок и подписи групп (коллекции Blender)
const GROUP_ORDER = ['Стены', 'Пол', 'Потолок', 'Ограждения', 'Рамы', 'Полотна', 'Стёкла', 'Шкафы', 'Кухня'];

const hint = document.getElementById('hint');
const cross = document.getElementById('cross');

// ── сцена ───────────────────────────────────────────────
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.AgXToneMapping;           // мягкие, естественные переходы, не выжигает белое
renderer.toneMappingExposure = 0.85;
renderer.shadowMap.enabled = true;                       // тени используются только в режиме «Только из окон»
renderer.shadowMap.type = THREE.PCFShadowMap;            // + radius → размытые края теней
document.body.appendChild(renderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xe9ecf1);
const camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, 0.05, 300);

const hemi = new THREE.HemisphereLight(0xf4f6fa, 0xc9bfae, 1.3); scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff8ee, 0.9); sun.position.set(-8, 14, 10); scene.add(sun);
const fill = new THREE.DirectionalLight(0xffffff, 0.4); fill.position.set(9, 7, -8); scene.add(fill);
const indoor = new THREE.Group(); scene.add(indoor);       // мягкий свет в комнатах (для режима «Ходить»)
const daylight = new THREE.Group(); scene.add(daylight);   // свет из окон (режим «Только из окон»)
const glassPanes = [];                                     // стёкла окон и балконных дверей
let lightMode = 'lamps';

const orbit = new OrbitControls(camera, renderer.domElement);
orbit.enableDamping = true; orbit.maxPolarAngle = Math.PI * 0.495;
const walk = new PointerLockControls(camera, document.body);

const groups = new Map();      // имя группы → [meshes]
const rooms = [];              // {name, area, outdoor, box}
const colliders = [];          // стены и ограждения
let center = new THREE.Vector3(), size = 10, mode = 'orbit';

// userData лежит на узле; у стен с двумя материалами меш — дочерний объект узла
const dataOf = (o) => (o.userData && o.userData.kind) ? o.userData : (o.parent ? o.parent.userData : {});

// ── загрузка ────────────────────────────────────────────
new GLTFLoader().load('apt205.glb?v=' + Date.now(), (gltf) => {
  const root = gltf.scene; scene.add(root);
  root.traverse((o) => {
    if (!o.isMesh) return;
    const u = dataOf(o);
    const g = u.group || 'Прочее';
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(o);
    if (u.kind === 'wall' || u.kind === 'railing_glass' || (u.kind || '').startsWith('builtin')) colliders.push(o);
    o.castShadow = u.kind !== 'glass' && u.kind !== 'railing_glass'; o.receiveShadow = true;
    if (u.kind === 'railing_glass' && o.material) { o.material.transparent = true; o.material.depthWrite = false; o.renderOrder = 2; }
    if (u.kind === 'glass') glassPanes.push(o);
    if (o.material && o.material.transparent) { o.material.depthWrite = false; o.renderOrder = 2; }
    if (o.material && o.material.map) o.material.map.anisotropy = renderer.capabilities.getMaxAnisotropy();
    if (u.kind === 'floor') {
      const box = new THREE.Box3().setFromObject(o);
      rooms.push({ id: u.id, name: u.name || u.id, area: u.area_m2, outdoor: u.id && u.id.startsWith('VER'), box, mesh: o });
    }
  });
  const box = new THREE.Box3().setFromObject(root);
  box.getCenter(center); size = box.getSize(new THREE.Vector3()).length();

  for (const r of rooms) if (!r.outdoor) {                    // по одной лампе на комнату
    const c = r.box.getCenter(new THREE.Vector3());
    const l = new THREE.PointLight(0xfff1e0, 3.5, 7, 1.6); l.position.set(c.x, 2.6, c.z); indoor.add(l);
  }
  buildDaylight();
  buildUI();
  // параметры адреса: ?mode=orbit|top|walk&room=WC1
  const qs = new URLSearchParams(location.search);
  setMode(qs.get('mode') || 'orbit');
  setLight(qs.get('light') === 'windows' ? 'windows' : 'lamps');
  const rq = qs.get('room'); const r = rq && rooms.find((x) => x.id === rq);
  if (r) goToRoom(r);
  const cam = qs.get('cam');
  if (cam) { const v = cam.split(',').map(Number); camera.position.set(v[0], v[1], v[2]); camera.lookAt(v[3], v[4], v[5]); }
}, undefined, (err) => { hint.textContent = 'Не удалось загрузить apt205.glb — откройте через ./view.sh'; console.error(err); });

// ── дневной свет: по прожектору с тенями снаружи каждого стекла, светит внутрь ──
function buildDaylight() {
  for (const g of glassPanes) {
    const b = new THREE.Box3().setFromObject(g);
    const c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3());
    // нормаль стекла — самая тонкая сторона; внутрь — в сторону центра квартиры
    const n = s.x < s.z ? new THREE.Vector3(Math.sign(center.x - c.x) || 1, 0, 0)
                        : new THREE.Vector3(0, 0, Math.sign(center.z - c.z) || 1);
    const area = Math.max(s.x, s.z) * s.y;                 // площадь проёма, м²
    // прямой свет неба: прожектор снаружи, мягкий край, с тенями (стены не пропускают)
    const spot = new THREE.SpotLight(0xfff4e8, 26 * area, 16, THREE.MathUtils.degToRad(58), 1.0, 1.4);
    spot.position.copy(c).addScaledVector(n, -2.6).add(new THREE.Vector3(0, 1.2, 0));
    spot.target.position.copy(c).addScaledVector(n, 3).add(new THREE.Vector3(0, -1.0, 0));
    spot.castShadow = true;
    spot.shadow.mapSize.set(1024, 1024); spot.shadow.camera.near = 0.3; spot.shadow.camera.far = 14;
    spot.shadow.bias = -0.0004; spot.shadow.normalBias = 0.02; spot.shadow.radius = 7;   // мягкий край тени
    daylight.add(spot, spot.target);
    // отражённый свет: мягкое свечение внутри у окна (от освещённого пола и откосов), без теней, недалеко
    const bounce = new THREE.PointLight(0xfff3e6, 6 * area, 6, 1.5);
    bounce.position.copy(c).addScaledVector(n, 1.0).add(new THREE.Vector3(0, -0.2, 0));
    daylight.add(bounce);
  }
}

function setLight(m) {
  lightMode = m;
  document.getElementById('l-lamps').classList.toggle('on', m === 'lamps');
  document.getElementById('l-windows').classList.toggle('on', m === 'windows');
  const win = m === 'windows';
  daylight.visible = win;
  sun.visible = fill.visible = !win;
  hemi.intensity = win ? 0.55 : 1.3;                         // общий рассеянный фон
  indoor.visible = !win && mode === 'walk';
  scene.background.set(win ? 0xcfd8e3 : 0xe9ecf1);
}

// ── интерфейс ──────────────────────────────────────────
function setVisible(name, on) { for (const m of groups.get(name) || []) m.visible = on; }

function buildUI() {
  const box = document.getElementById('layers');
  const names = [...groups.keys()].sort((a, b) => (GROUP_ORDER.indexOf(a) + 99) % 99 - (GROUP_ORDER.indexOf(b) + 99) % 99);
  for (const n of names) {
    const id = 'g-' + n;
    const lab = document.createElement('label');
    lab.innerHTML = `<input type="checkbox" id="${id}" checked> ${n}`;
    box.appendChild(lab);
    lab.querySelector('input').addEventListener('change', (e) => setVisible(n, e.target.checked));
  }
  const list = document.getElementById('rooms');
  let inside = 0, out = 0;
  for (const r of rooms.sort((a, b) => b.area - a.area)) {
    const b = document.createElement('button');
    b.innerHTML = `<span>${r.name}</span><span>${(r.area ?? 0).toFixed(2)} м²</span>`;
    b.addEventListener('click', () => goToRoom(r));
    list.appendChild(b);
    if (r.outdoor) out += r.area; else inside += r.area;
  }
  document.getElementById('total').textContent = `Жилая ${inside.toFixed(2)} м² · балконы ${out.toFixed(2)} м²`;
  document.getElementById('toggle').addEventListener('click', () => document.getElementById('ui').classList.toggle('hidden'));
}

function setCheckbox(name, on) { const el = document.getElementById('g-' + name); if (el) el.checked = on; setVisible(name, on); }

function setMode(m) {
  mode = m;
  for (const id of ['orbit', 'top', 'walk']) document.getElementById('m-' + id).classList.toggle('on', id === m);
  const ceil = m === 'walk';
  setCheckbox('Потолок', ceil);
  indoor.visible = m === 'walk' && lightMode === 'lamps';
  cross.style.display = 'none';
  frame();
  if (m === 'walk') {
    orbit.enabled = false;
    const r = rooms.find((x) => x.name.startsWith('Гостиная')) || rooms[0];
    if (!walk.isLocked) placeIn(r);
    hint.textContent = 'Клик — начать · WASD/стрелки — идти · мышь — смотреть · Shift — быстрее · Esc — выйти';
    return;
  }
  if (walk.isLocked) walk.unlock();
  orbit.enabled = true;
  orbit.target.copy(center);
  if (m === 'top') camera.position.set(center.x, center.y + size * 1.15, center.z + 0.001);
  else camera.position.set(center.x - size * 0.55, center.y + size * 0.75, center.z + size * 0.7);
  camera.lookAt(center); orbit.update();
  hint.textContent = 'Левая кнопка — вращать · правая — сдвигать · колесо — приближать';
}

// встать в угол комнаты (в 30 см от стен) и смотреть в противоположный угол — видно всю комнату
function placeIn(r) {
  const b = r.box, inset = 0.3, y = b.min.y + EYE;
  const corners = [[b.min.x + inset, b.min.z + inset], [b.max.x - inset, b.min.z + inset],
                   [b.min.x + inset, b.max.z - inset], [b.max.x - inset, b.max.z - inset]];
  corners.sort((p, q) => Math.hypot(p[0] - center.x, p[1] - center.z) - Math.hypot(q[0] - center.x, q[1] - center.z));
  const down = new THREE.Raycaster();
  const onFloor = (x, z) => { down.set(new THREE.Vector3(x, y + 1, z), new THREE.Vector3(0, -1, 0)); return down.intersectObject(r.mesh, false).length > 0; };
  let [x, z] = corners.find(([cx, cz]) => onFloor(cx, cz)) || [(b.min.x + b.max.x) / 2, (b.min.z + b.max.z) / 2];
  const tx = b.min.x + b.max.x - x, tz = b.min.z + b.max.z - z;
  camera.position.set(x, y, z);
  camera.lookAt(tx, y - 0.25, tz);
}

function goToRoom(r) {
  if (mode !== 'walk') setMode('walk');
  placeIn(r);
}

document.getElementById('m-orbit').onclick = () => setMode('orbit');
document.getElementById('m-top').onclick = () => setMode('top');
document.getElementById('m-walk').onclick = () => setMode('walk');
document.getElementById('l-lamps').onclick = () => setLight('lamps');
document.getElementById('l-windows').onclick = () => setLight('windows');
const exp = document.getElementById('exposure');                     // ползунок яркости (запоминается в браузере)
try { const v = localStorage.getItem('apt205.exposure'); if (v) exp.value = v; } catch (e) {}
const applyExposure = () => { renderer.toneMappingExposure = +exp.value; try { localStorage.setItem('apt205.exposure', exp.value); } catch (e) {} };
exp.addEventListener('input', applyExposure); applyExposure();
renderer.domElement.addEventListener('click', () => { if (mode === 'walk' && !walk.isLocked) walk.lock(); });
walk.addEventListener('lock', () => { cross.style.display = 'block'; });
walk.addEventListener('unlock', () => { cross.style.display = 'none'; });

// ── ходьба со столкновениями ───────────────────────────
const keys = {};
addEventListener('keydown', (e) => { keys[e.code] = true; });
addEventListener('keyup', (e) => { keys[e.code] = false; });
const ray = new THREE.Raycaster();

function blocked(from, dir, dist) {
  for (const h of [0.3, 1.0, 1.5]) {           // проверяем на трёх высотах (пороги, подоконники)
    ray.set(new THREE.Vector3(from.x, from.y - EYE + h, from.z), dir);
    ray.far = dist + RADIUS;
    if (ray.intersectObjects(colliders, false).length) return true;
  }
  return false;
}

function stepWalk(dt) {
  const f = (keys.KeyW || keys.ArrowUp ? 1 : 0) - (keys.KeyS || keys.ArrowDown ? 1 : 0);
  const s = (keys.KeyD || keys.ArrowRight ? 1 : 0) - (keys.KeyA || keys.ArrowLeft ? 1 : 0);
  if (!f && !s) return;
  const fwd = new THREE.Vector3(); camera.getWorldDirection(fwd); fwd.y = 0; fwd.normalize();
  const right = new THREE.Vector3().crossVectors(fwd, camera.up).normalize();
  const move = fwd.multiplyScalar(f).add(right.multiplyScalar(s)).normalize();
  const dist = SPEED * (keys.ShiftLeft || keys.ShiftRight ? 2 : 1) * dt;
  for (const axis of [new THREE.Vector3(move.x, 0, 0), new THREE.Vector3(0, 0, move.z)]) {   // скольжение вдоль стен
    const len = axis.length(); if (len < 1e-4) continue;
    const d = axis.clone().normalize();
    if (!blocked(camera.position, d, dist * len)) camera.position.addScaledVector(d, dist * len);
  }
}

// ── цикл ───────────────────────────────────────────────
const clock = new THREE.Clock();
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.05);
  if (mode === 'walk' && walk.isLocked) stepWalk(dt);
  if (orbit.enabled) orbit.update();
  renderer.render(scene, camera);
});
// в режимах обзора сдвигаем картинку вправо, чтобы модель не пряталась под панелью
function frame() {
  const W = window.innerWidth, H = window.innerHeight;
  camera.aspect = W / H;
  if (mode !== 'walk' && W > 640) camera.setViewOffset(W, H, -135, 0, W, H); else camera.clearViewOffset();
  camera.updateProjectionMatrix();
  renderer.setSize(W, H);
}
addEventListener('resize', frame);
