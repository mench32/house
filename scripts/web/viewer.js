// Квартира 205 (и кладовка) — браузерный просмотрщик. Загружает apt205.glb (собирается ./rebuild.sh).
// Другая модель — своя страница задаёт window.VIEWER до загрузки этого скрипта (storage.html → storage.glb).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { PointerLockControls } from 'three/addons/controls/PointerLockControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { Reflector } from 'three/addons/objects/Reflector.js';
import { RoomEnvironment } from 'three/addons/environments/RoomEnvironment.js';
import { RectAreaLightUniformsLib } from 'three/addons/lights/RectAreaLightUniformsLib.js';

// Какая модель: window.VIEWER = {glb, key, site, lampY, hints} со страницы; по умолчанию — квартира.
//   key — префикс того, что запоминается в браузере (вид, яркость, варианты): у каждой модели своё;
//   site — грузить ли пейзаж (site.json); lampY — высота условной лампы в комнате, м (ниже потолка);
//   hints — свои подсказки внизу экрана {orbit, orbitTouch, walk, walkTouch} (нет — квартирные).
const CFG = { glb: 'apt205.glb', key: 'apt205', site: true, lampY: 2.6, ...(window.VIEWER || {}) };
const KEY = CFG.key;

const EYE = 1.7;          // высота камеры в режиме «Ходить», м (со слов: на уровне человека 170 см)
const EYE_LOW = 0.7;      // Shift — присесть: глаза на 0,7 м
const EYE_HIGH = 2.5;     // Пробел — вытянуться: глаза на 2,5 м
const EYE_RATE = 4;       // скорость приседания / подъёма, м/с
const SPEED = 1.8;        // скорость ходьбы, м/с
const RADIUS = 0.25;      // «толщина» человека для столкновений, м

// Порядок и подписи групп (коллекции Blender)
const GROUP_ORDER = ['Стены', 'Пол', 'Плинтус', 'Потолок', 'Ограждения', 'Рамы', 'Полотна', 'Стёкла', 'Шкафы', 'Кухня', 'Мебель', 'Техника'];

const hint = document.getElementById('hint');
// сенсорный экран (телефон / планшет): pointer lock нет → джойстик + взгляд пальцем
const TOUCH = matchMedia('(pointer: coarse)').matches || navigator.maxTouchPoints > 0 && !matchMedia('(pointer: fine)').matches;
const LOOK_SENS = 0.0045;  // поворот взгляда, рад на пиксель движения пальца
const cross = document.getElementById('cross');

// ── сцена ───────────────────────────────────────────────
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setSize(window.innerWidth, window.innerHeight);
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.NeutralToneMapping;       // Khronos PBR Neutral: цвета материалов как есть (белая краска остаётся белой), мягко гасит только пересветы
renderer.toneMappingExposure = 1.0;
renderer.shadowMap.enabled = true;                       // тени: солнце в «Только из окон», лампы на «Максимальном»
renderer.shadowMap.type = THREE.PCFShadowMap;            // + radius → размытые края теней
renderer.shadowMap.autoUpdate = false;                   // квартира неподвижна: тени считаются заново только после изменений (sceneChanged)
document.body.appendChild(renderer.domElement);

// ── качество графики (список «Качество»; запоминается на устройстве, общее для квартиры и кладовки) ──
//   px — предел точек на пиксель экрана; mirror — чёткость живых отражений (0 — без них, просто блестящая панель);
//   mirrorSkip — чего нет в отражении: предметы меньше этой доли расстояния до зеркала (0 — отражается всё);
//   terrain — шаг сетки рельефа (1 — весь, 2 — вчетверо меньше треугольников, 0 — только небо); shadow — карта тени солнца;
//   idleStrips — считать ли выключенную подсветку (нет — легче, но при первом включении короткая задержка);
//   lamps — сколько ближайших ламп и окон светит в «Ходить» (0 — все); fps — предел кадров в секунду (0 — как у экрана);
//   fine — только «Максимальное»: затенение углов, отражения на глянце, тени от ламп, зеркала с чёткостью экрана
const QUALITY = {
  max: { label: 'Максимальное', px: 2, mirror: 1, mirrorSkip: 0, terrain: 1, shadow: 6144, idleStrips: true, lamps: 0, fps: 0, fine: true },
  high: { label: 'Высокое', px: 2, mirror: 1, mirrorSkip: 0, terrain: 1, shadow: 4096, idleStrips: true, lamps: 0, fps: 0 },
  medium: { label: 'Среднее', px: 1.5, mirror: 0.5, mirrorSkip: 0.03, terrain: 2, shadow: 2048, idleStrips: false, lamps: 0, fps: 60 },
  low: { label: 'Низкое', px: 1, mirror: 0, mirrorSkip: 0, terrain: 0, shadow: 1024, idleStrips: false, lamps: 2, fps: 30 },
};
const AUTO_ORDER = ['high', 'medium', 'low'];              // «Авто» только опускается по этому списку
const AUTO_FPS = 60, AUTO_SLOW = 24, AUTO_FRAMES = 45;     // «Авто»: предел кадров; медленно — кадр дольше 24 мс (по 45 кадрам движения)
const AUTO_KEEP = 7 * 864e5;                               // найденный «Авто» уровень помним неделю, потом пробуем заново
if (TOUCH || !renderer.extensions.has('EXT_color_buffer_float')) delete QUALITY.max;   // телефону не хватит памяти; без дробных картинок не построить кадр
const QUALITY_KEY = 'house.quality', AUTO_KEY = 'house.quality_auto';
let qualityChoice = 'auto', qualityLevel = 'high', Q = QUALITY.high;   // выбор в списке; уровень, который действует; его числа
function autoStart() {                                     // с чего начинает «Авто»: найденное раньше, иначе по видеокарте
  try { const v = JSON.parse(localStorage.getItem(AUTO_KEY)); if (v && QUALITY[v.level] && Date.now() - v.at < AUTO_KEEP) return v.level; } catch (e) {}
  return gpuLevel();
}
function gpuLevel() {                                      // уровень по названию видеокарты
  const gl = renderer.getContext(), ext = gl.getExtension('WEBGL_debug_renderer_info');
  const gpu = String(gl.getParameter(ext ? ext.UNMASKED_RENDERER_WEBGL : gl.RENDERER));
  if (/swiftshader|llvmpipe|software|basic render/i.test(gpu)) return 'low';   // видеокарты нет, рисует процессор
  return /intel/i.test(gpu) && !/\barc\b/i.test(gpu) ? 'medium' : 'high';       // встроенная Intel
}

// ── рисуем только когда что-то изменилось (меньше нагрев): камера сдвинулась или вызван invalidate / sceneChanged ──
const reflectors = [];                                     // живые зеркала: {ref, w, h, live, pts: точки на зеркале (мир), small: мелочь вне отражения}
let itemsStale = true;                                     // предметы сдвинулись или сменился вариант: габариты для «Размеров» посчитать заново
let needsRender = true, hoverDirty = true;                // hoverDirty — сдвинулись камера / мышь или поменялась сцена: проверить дверь под курсором
function invalidate() { needsRender = true; }                                    // картинка изменилась, тени — нет (яркость, размер окна)
function sceneChanged() { itemsStale = true; for (const R of reflectors) R.small = null; syncStripLights(); probesStale(); renderer.shadowMap.needsUpdate = true; needsRender = true; hoverDirty = true; }   // двери, слои, варианты, свет

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xe9ecf1);
const NEAR = 0.05;                                         // ближняя граница видимого, м
const camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, NEAR, 300);
window.apt205 = { camera, scene };                                // для отладки из консоли браузера

const hemi = new THREE.HemisphereLight(0xffffff, 0xf2eee8, 1.3); scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff8ee, 0.9); sun.position.set(-8, 14, 10); scene.add(sun);
const fill = new THREE.DirectionalLight(0xffffff, 0.4); fill.position.set(9, 7, -8); scene.add(fill);
const indoor = new THREE.Group(); scene.add(indoor);       // мягкий свет в комнатах (для режима «Ходить»)
const daylight = new THREE.Group(); scene.add(daylight);   // свет из окон (режим «Только из окон»)
const glassPanes = [];                                     // стёкла окон и балконных дверей
let lightMode = 'lamps';
// подсветка кухни (LED1) — см. buildStripLights
const STRIP_IN = 40;                                       // яркость ленты (RectAreaLight) — подобрано по скриншотам
const STRIP_W = 0.03;                                      // ширина светящего прямоугольника, м (шире рассеивателя 12 мм — мягче)
const stripLights = [];                                    // [деталь, свет]
const LAMP_IN = 4, LAMP_DIST = 6;                          // светильник (деталь с light: point): яркость и дальность точечного света

const orbit = new OrbitControls(camera, renderer.domElement);
orbit.enableDamping = true; orbit.maxPolarAngle = Math.PI * 0.495;
const walk = new PointerLockControls(camera, document.body);

const groups = new Map();      // имя группы → [meshes]
const rooms = [];              // {name, area, outdoor, box}
const colliders = [];          // стены и ограждения
const options = new Map();     // варианты: id → {label, value, choices, parts: [mesh]}
                               //   галочка (choices null): value true|false, деталь видна, если value == userData.when
                               //   выбор (choices [[id, подпись]…]): value — id, деталь видна, если он в userData.when («a,b»)
const groupOn = new Map();     // имя группы → включена ли галочка слоя
const doors = new Map();       // двери и створки: state_key («D2», «WN1:1») → {state: 'open'|'closed', parts: [mesh]}
const itemOption = new Map();  // id предмета мебели → id его галочки (стол, кушетка): клик по любой детали переключает её
let center = new THREE.Vector3(), size = 10, mode = 'orbit';

// userData лежит на узле; у стен с двумя материалами меш — дочерний объект узла
const dataOf = (o) => (o.userData && o.userData.kind) ? o.userData : (o.parent ? o.parent.userData : {});
// need — условие на другие переключатели: «id=вариант,вариант;id=1» → [[id, [значения]]]
const needOf = (u) => u.need ? String(u.need).split(';').map((t) => { const [k, v] = t.split('='); return [k, v.split(',')]; }) : [];
const needOk = (u) => needOf(u).every(([k, vs]) => {
  const opt = options.get(k); if (!opt) return true;
  return opt.choices ? vs.includes(opt.value) : opt.value === (vs[0] === '1');
});
// деталь подходит к текущему состоянию своей галочки-варианта (без варианта — всегда)
const variantOk = (o) => {
  const u = dataOf(o), opt = u.option && options.get(u.option);
  if (u.state_key && doors.has(u.state_key) && doors.get(u.state_key).state !== u.state) return false;   // другое положение двери
  if (!needOk(u)) return false;                            // другой переключатель (размер телевизора)
  if (!opt) return true;
  return opt.choices ? String(u.when).split(',').includes(opt.value) : opt.value === !!u.when;
};

// ── загрузка ────────────────────────────────────────────
new GLTFLoader().load(CFG.glb + '?v=' + Date.now(), (gltf) => {
  const root = gltf.scene; scene.add(root); modelRoot = root;
  root.traverse((o) => {
    if (!o.isMesh) return;
    const u = dataOf(o);
    const g = u.group || 'Прочее';
    if (!groups.has(g)) groups.set(g, []);
    groups.get(g).push(o);
    if (u.option) {
      if (!options.has(u.option)) {
        const choices = u.option_choices ? String(u.option_choices).split('|').map((c) => c.split('=')) : null;
        options.set(u.option, { label: u.option_label || u.option, choices, parts: [],
                                value: choices ? String(u.option_default) : !!u.option_default });
      }
      options.get(u.option).parts.push(o);
      if (u.kind === 'furniture' && !u.option_choices && !u.soft && !u.noclick) itemOption.set(u.id, u.option);   // клик по предмету — его галочка
    }
    // несколько переключателей у предмета (options): «id~подпись~по умолчанию~id=подпись|…» через «;»; деталь — через need
    if (u.options_meta) for (const t of String(u.options_meta).split(';')) {
      const [id, label, dflt, ch] = t.split('~');
      if (!options.has(id)) options.set(id, { label, choices: ch.split('|').map((c) => c.split('=')), parts: [], value: dflt });
    }
    if (u.recolor && o.material) {                         // переключатель цвета: материал → цвет варианта (recolor)
      const [id, label, dflt, ch, cols, flat] = String(u.recolor).split('~');
      if (!options.has(id)) options.set(id, { label, choices: ch.split('|').map((c) => c.split('=')), parts: [], value: dflt,
                                              colors: new Map(cols.split('|').map((c) => c.split('='))), materials: new Map(), flat: !!flat });
      options.get(id).materials.set(o.material, { color: o.material.color.clone(), map: o.material.map });   // свой цвет — у варианта по умолчанию
    }
    if ((u.kind === 'wall' || u.kind === 'railing_glass' || u.kind === 'furniture' || (u.kind || '').startsWith('builtin')) && !u.soft) colliders.push(o);   // soft — шторы: сквозь них можно пройти
    o.castShadow = u.kind !== 'glass' && u.kind !== 'railing_glass' && !(o.material && o.material.transparent); o.receiveShadow = true;
    if (u.kind === 'railing_glass' && o.material) { o.material.transparent = true; o.material.depthWrite = false; o.renderOrder = 2; }
    if (u.kind === 'glass' && (!u.state || u.state === 'closed')) glassPanes.push(o);   // свет — от стёкол в закрытом положении
    if (u.state_key) {
      if (!doors.has(u.state_key)) doors.set(u.state_key, { state: u.state_default || 'closed', parts: [] });
      doors.get(u.state_key).parts.push(o);
    }
    if (o.material && o.material.transparent) { o.material.depthWrite = false; o.renderOrder = 2; }
    if (o.material && o.material.map) o.material.map.anisotropy = renderer.capabilities.getMaxAnisotropy();
    if (u.kind === 'floor') {
      const box = new THREE.Box3().setFromObject(o);
      rooms.push({ id: u.id, name: u.name || u.id, area: u.area_m2, outdoor: u.id && u.id.startsWith('VER'), box, mesh: o });
    }
  });
  root.traverse((o) => {                                   // need: деталь пересчитывается и при смене чужого переключателя
    if (!o.isMesh) return;
    for (const [k] of needOf(dataOf(o))) if (options.has(k) && !options.get(k).parts.includes(o)) options.get(k).parts.push(o);
  });
  // модель неподвижна: матрицы деталей не пересчитываются каждый кадр (едущие предметы — updateFollow сам вызывает updateMatrix)
  root.traverse((o) => { o.updateMatrix(); o.matrixAutoUpdate = false; });
  const box = new THREE.Box3().setFromObject(root);
  box.getCenter(center); size = box.getSize(new THREE.Vector3()).length();

  const lampAt = [];                                       // светильники модели (деталь с light: point) — центры
  root.traverse((o) => { if (o.isMesh && dataOf(o).light_dir === 'point') lampAt.push(new THREE.Box3().setFromObject(o).getCenter(new THREE.Vector3())); });
  for (const r of rooms) if (!r.outdoor) {                    // по одной лампе на комнату (если в ней нет своего светильника)
    if (lampAt.some((p) => p.x >= r.box.min.x && p.x <= r.box.max.x && p.z >= r.box.min.z && p.z <= r.box.max.z)) continue;
    const c = r.box.getCenter(new THREE.Vector3());
    const l = new THREE.PointLight(0xfff1e0, 3.5, 7, 1.6); l.position.set(c.x, CFG.lampY, c.z); indoor.add(l);
  }
  buildDaylight();
  buildStripLights(root);                                  // подсветка под шкафами кухни (LED1)
  if (CFG.site) fetch('site.json?v=' + Date.now()).then((r) => r.ok ? r.json() : null)   // пейзаж: нет файла — нет пейзажа
    .then((j) => { if (j && j.site) buildLandscape(j.site); }).catch((e) => console.warn('site.json', e));
  buildMirrors(root);                                     // живое отражение + серая глянцевая подложка
  initSlats(root);                                         // перегородка: ламели пересчитываются по толщине
  initFollow(root);                                        // стол со стульями едет вслед за диваном и ламелями
  buildUI();
  initIkea();                                              // настоящая мебель IKEA: свой компьютер или пароль
  for (const k of doors.keys()) setDoor(k, doors.get(k).state);
  Object.assign(window.apt205, { doors, setDoor, doorAt, toggleDoorAt });   // для отладки из консоли
  // параметры адреса: ?mode=orbit|top|walk&room=WC1
  const qs = new URLSearchParams(location.search);
  const fromUrl = qs.has('mode') || qs.has('room') || qs.has('cam');   // адрес важнее запомненного
  const saved = fromUrl ? null : loadView();
  setMode(qs.get('mode') || saved?.mode || 'orbit');
  if (saved) restoreView(saved);
  setLight(qs.get('light') === 'windows' ? 'windows' : 'lamps');
  const rq = qs.get('room'); const r = rq && rooms.find((x) => x.id === rq);
  if (r) goToRoom(r);
  viewReady = true;
  if (qs.has('debug')) setInterval(() => {                 // ?debug — координаты камеры и «свободно ли»
    const p = camera.position;
    hint.textContent = `x ${p.x.toFixed(2)}  z ${p.z.toFixed(2)}  ` + (isFree(p.x, p.z, p.y - eye, 0) ? 'свободно' : 'ВНУТРИ ПРЕДМЕТА') + (isFree(p.x, p.z, p.y - eye, CLEAR) ? '' : ' · ближе 40 см к препятствию');
  }, 300);
  const cam = qs.get('cam');
  if (cam) { const v = cam.split(',').map(Number); camera.position.set(v[0], v[1], v[2]); camera.lookAt(v[3], v[4], v[5]); }
  sceneChanged();
}, undefined, (err) => { hint.textContent = 'Не удалось загрузить ' + CFG.glb + ' — откройте через ./view.sh'; console.error(err); });

// ── настоящая мебель IKEA вместо блоков: диваны, кровати, стол, стулья ─────────
// ikea/sofa_<вариант>.glb делает scripts/blender/living_scene.py (в координатах квартиры). Открыто модели IKEA не публикуем:
// на своём компьютере они лежат как есть, на сайте — зашифрованные (private/*.bin, scripts/web/encrypt_models.mjs) и
// расшифровываются в браузере после ввода пароля. Без пароля остаются блоки. С моделью блоки невидимы, но по ним
// считаются столкновения и место стола.
// Цвет чехла: ткань в моделях одинаково развёрнута, поэтому вместо второго набора диванов — одна ткань
// fabric_<цвет> (living_scene.py up7:none:dark_grey), она подставляется всем диванам сразу.
const ikeaFabric = [];                                     // [{mesh, own: своя ткань модели}]
const ikeaCovers = new Map();                              // цвет → материал (null — грузится)
const ikeaSofas = new Set();                               // варианты, которые уже загружены или грузятся
let ikeaBytes = null;                                      // имя → Promise<ArrayBuffer .glb>; null — моделей нет или заперты
let ikeaLazy = false;                                      // сайт: грузить только выбранный диван (~3 МБ), а не все
const parseGlb = async (name) => new GLTFLoader().parseAsync(await ikeaBytes(name), '');
function recolorIkea() {
  if (!ikeaFabric.length) return;
  const c = options.get('sofa_color').value, std = !options.get('sofa_color').colors.has(c);
  if (!std && !ikeaCovers.has(c)) {
    ikeaCovers.set(c, null);
    parseGlb('fabric_' + c).then((gltf) => {
      gltf.scene.traverse((o) => { if (o.isMesh && o.material.normalMap) ikeaCovers.set(c, o.material); });
      const m = ikeaCovers.get(c); if (m && m.map) m.map.anisotropy = renderer.capabilities.getMaxAnisotropy();
      recolorIkea();
    }).catch((e) => { ikeaCovers.delete(c); console.warn('нет ткани ' + c, e); });
  }
  for (const f of ikeaFabric) f.mesh.material = (!std && ikeaCovers.get(c)) || f.own;
  sceneChanged();
}
function loadIkeaSofa(id) {
  const opt = options.get('sofa');
  if (!ikeaBytes || !id.startsWith('up') || ikeaSofas.has(id)) return Promise.resolve();   // up… — варианты UPPÅKRA
  ikeaSofas.add(id);
  return parseGlb('sofa_' + id).then((gltf) => {
    const blocks = opt.parts.filter((m) => dataOf(m).id === 'SOFA1' && String(dataOf(m).when) === id);
    const none = new THREE.MeshBasicMaterial({ visible: false });
    for (const m of blocks) m.material = none;
    const meshes = [];
    gltf.scene.traverse((o) => { if (o.isMesh) meshes.push(o); });
    for (const o of meshes) {
      o.userData = { kind: 'ikea', id: 'SOFA1', group: 'Мебель', option: 'sofa', when: id };
      groups.get('Мебель').push(o); opt.parts.push(o);
      o.castShadow = o.receiveShadow = true;
      if (o.material.map) o.material.map.anisotropy = renderer.capabilities.getMaxAnisotropy();
      o.visible = groupOn.get('Мебель') !== false && variantOk(o);
      if (o.material.normalMap) ikeaFabric.push({ mesh: o, own: o.material });   // ткань; каркас и ножки — без рельефа
    }
    recolorIkea();
    scene.add(gltf.scene);
    gltf.scene.updateMatrixWorld(true);
    gltf.scene.traverse((o) => { o.matrixAutoUpdate = false; });
    sceneChanged();
  }).catch((e) => { ikeaSofas.delete(id); console.warn('диван ' + id + ' не загружен, остаются блоки', e); });
}
// кровати, стол, стулья, зеркало-шкаф: ikea/item_<id>.glb (scripts/blender/ikea_items.py), сразу в координатах квартиры. when у детали —
// положение галочки предмета (стол раздвинут, кушетка разложена); door + state — дверца шкафа (клик ловит блок). Блоки прозрачны, но держат столкновения и клики.
const IKEA_ITEMS = ['BED1', 'DAYBED1', 'TABLE1', 'CHAIRS1', 'WC2_MIRROR'];
function loadIkeaItem(id) {
  if (!ikeaBytes || ikeaSofas.has(id)) return Promise.resolve();
  ikeaSofas.add(id);
  return parseGlb('item_' + id).then((gltf) => {
    const none = new THREE.MeshBasicMaterial({ visible: false });
    let src = null; const blocks = [];
    modelRoot.traverse((o) => { if (o.isMesh && dataOf(o).id === id) { blocks.push(o); src = src || dataOf(o); } });
    if (!src) return;
    const opt = [...blocks].map((m) => dataOf(m).option).find(Boolean);
    const paint = [...blocks].map((m) => dataOf(m).recolor).find(Boolean), paintOpt = paint && options.get(paint.split('~')[0]);
    gltf.scene.updateMatrixWorld(true);
    for (const node of [...gltf.scene.children]) {         // узел — деталь (у нескольких материалов меши внутри него)
      const w = node.userData.when, own = { kind: 'ikea', id, group: 'Мебель' };
      if (w !== undefined && opt) Object.assign(own, { option: opt, when: w ? 1 : 0 });
      const { door, state } = node.userData, key = id + ':' + door;
      if (door && doors.has(key)) Object.assign(own, { state_key: key, state });
      node.userData = own;
      if (src.follow) followers.push({ node, x0: node.position.x, ids: String(src.follow).split(','), anchor: Number(src.follow_anchor) });
      node.traverse((o) => {
        if (!o.isMesh) return;
        o.userData = own;
        groups.get('Мебель').push(o); if (own.option) options.get(opt).parts.push(o);
        if (own.state_key) {                               // дверца: металл и зеркало без окружения были бы чёрными
          doors.get(own.state_key).parts.push(o);
          if (mirrorEnv) { o.material.envMap = mirrorEnv; o.material.envMapIntensity = 0.8; }
        }
        o.castShadow = o.receiveShadow = true;
        if (o.material.map) o.material.map.anisotropy = renderer.capabilities.getMaxAnisotropy();
        if (paintOpt && paintOpt.flat && o.material.map) paintOpt.materials.set(o.material, { color: o.material.color.clone(), map: o.material.map, ikea: true });
        o.visible = groupOn.get('Мебель') !== false && variantOk(o);
      });
    }
    if (paintOpt) paintOption(paintOpt);                   // выбранный цвет — и на настоящей модели
    for (const m of blocks) m.material = none;
    scene.add(gltf.scene);
    gltf.scene.traverse((o) => { o.updateMatrix(); o.matrixAutoUpdate = false; });
    gltf.scene.updateMatrixWorld(true);
    if (src.follow) updateFollow();
    sceneChanged();
  }).catch((e) => { ikeaSofas.delete(id); console.warn(id + ' не загружен, остаются блоки', e); });
}
async function initIkea() {
  const opt = options.get('sofa');
  if (CFG.key !== 'apt205' || !opt) return;
  if (['localhost', '127.0.0.1'].includes(location.hostname) && !new URLSearchParams(location.search).has('locked')) {
    ikeaBytes = async (n) => { const r = await fetch(`ikea/${n}.glb?v=` + Date.now()); if (!r.ok) throw new Error(r.status); return r.arrayBuffer(); };
    for (const id of IKEA_ITEMS) loadIkeaItem(id);
    for (const [id] of opt.choices) loadIkeaSofa(id);      // свой компьютер: все сразу (?locked=1 — проверить вход как на сайте)
    return;
  }
  const meta = await fetch('private/meta.json?v=' + Date.now()).then((r) => r.ok ? r.json() : null).catch(() => null);
  if (meta && crypto.subtle) buildIkeaLock(meta);
}
function buildIkeaLock(meta) {                             // один пароль на всю мебель — вверху панели
  const STORE = KEY + '.sofakey', enc = new TextEncoder(), bytes = (b) => Uint8Array.from(atob(b), (c) => c.charCodeAt(0));
  const open = (key, name, data) => crypto.subtle.decrypt(
    { name: 'AES-GCM', iv: data.slice(0, 12), additionalData: enc.encode(name) }, key, data.slice(12));
  const unlock = async (raw) => {                          // верный ключ расшифровывает check, неверный — исключение
    const key = await crypto.subtle.importKey('raw', raw, 'AES-GCM', false, ['decrypt']);
    await open(key, 'check', bytes(meta.check));
    ikeaLazy = true;
    ikeaBytes = async (n) => {
      const r = await fetch(`private/${n}.bin?v=${meta.v}`); if (!r.ok) throw new Error(r.status);
      return open(key, n, new Uint8Array(await r.arrayBuffer()));
    };
  };
  const form = document.createElement('form'); form.className = 'ikea-lock';
  form.innerHTML = '<input type="password" placeholder="Пароль: вся мебель" autocomplete="current-password" aria-label="Пароль">'
    + '<button type="submit">Открыть</button><div class="ikea-msg" role="status"></div>';
  const inp = form.querySelector('input'), btn = form.querySelector('button'), msg = form.querySelector('.ikea-msg');
  document.querySelector('#ui .modes').after(form);
  for (const t of ['keydown', 'keyup']) inp.addEventListener(t, (e) => e.stopPropagation());   // буквы пароля — не управление ходьбой
  const opened = async () => {
    inp.hidden = true; btn.textContent = 'Закрыть мебель паролем'; msg.textContent = 'Загружаю мебель…';
    await Promise.all([loadIkeaSofa(options.get('sofa').value), ...IKEA_ITEMS.map(loadIkeaItem)]); msg.textContent = '';
  };
  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (ikeaBytes) { try { localStorage.removeItem(STORE); } catch (x) {} location.reload(); return; }
    btn.disabled = true; msg.textContent = 'Проверяю…';
    try {
      const base = await crypto.subtle.importKey('raw', enc.encode(inp.value.normalize('NFKC').trim()), 'PBKDF2', false, ['deriveBits']);
      const raw = await crypto.subtle.deriveBits({ name: 'PBKDF2', hash: 'SHA-256', salt: bytes(meta.salt), iterations: meta.iterations }, base, 256);
      await unlock(raw);
      inp.value = '';
      try { localStorage.setItem(STORE, btoa(String.fromCharCode(...new Uint8Array(raw)))); } catch (x) {}   // запомнить на этом устройстве
      await opened();
    } catch (x) { msg.textContent = 'Пароль не подошёл'; }
    btn.disabled = false;
  });
  let saved = null; try { saved = localStorage.getItem(STORE); } catch (x) {}
  if (saved) unlock(bytes(saved)).then(opened).catch(() => { try { localStorage.removeItem(STORE); } catch (x) {} });
}

// ── перегородка из ламелей (SLATS1): толщина слайдером, зазор = толщине ─────────
// Ламели из .glb — по толщине по умолчанию; тут они заменяются своими, пересчитанными по формуле
// scripts/gen/model.py: slat_rects. Каждая линия (вариант раскладки) берёт геометрию и материал своей первой ламели.
const MM = 0.001;                                          // план (мм, Z вверх) → three (м): x = X, y = Z, z = −Y
const slatLines = new Map();                               // id:line → {sp, geom, material, data, meshes: []}
let slatRoot = null, slatSpec = null, slatSize = null;
function slatRects(x, y, cover, t) {
  const r = [];
  for (let i = 0; ; i++) {
    const y0 = y + t + 2 * t * i;
    r.push([x, y0, x + t, y0 + t]);
    if (y0 + t >= y + cover) return r;
  }
}
function registerMesh(o) {                                 // как при загрузке: слой, вариант, столкновения, тени
  const u = dataOf(o), g = u.group || 'Прочее';
  if (!groups.has(g)) groups.set(g, []);
  groups.get(g).push(o);
  if (u.option && options.has(u.option)) options.get(u.option).parts.push(o);
  colliders.push(o);
  o.castShadow = o.receiveShadow = true;
  o.visible = groupOn.get(g) !== false && variantOk(o);
}
function unregisterMesh(o) {
  const u = dataOf(o), drop = (arr) => { const i = arr ? arr.indexOf(o) : -1; if (i >= 0) arr.splice(i, 1); };
  drop(groups.get(u.group || 'Прочее'));
  if (u.option && options.has(u.option)) drop(options.get(u.option).parts);
  drop(colliders);
  if (o.parent) o.parent.remove(o);
}
function initSlats(root) {
  const found = [];
  root.traverse((o) => { if (o.isMesh && dataOf(o).slat) found.push(o); });
  for (const o of found) {
    const u = dataOf(o), sp = typeof u.slat === 'string' ? JSON.parse(u.slat) : u.slat;
    const key = u.id + ':' + sp.line;
    if (!slatLines.has(key)) {
      const geom = o.geometry.clone(); geom.computeBoundingBox();
      const c = geom.boundingBox.getCenter(new THREE.Vector3());
      geom.translate(-c.x, -c.y, -c.z);                    // ламель по центру → масштаб по толщине вокруг центра
      slatLines.set(key, { sp, geom, material: o.material, data: { ...u }, meshes: [] });
    }
    slatSpec = slatSpec || sp;
    unregisterMesh(o);
  }
  if (!slatSpec) return;
  slatRoot = root;
  let t = slatSpec.size;
  try { const v = Number(localStorage.getItem(KEY + '.slat_size')); if (v) t = v; } catch (e) {}
  setSlatSize(t);
}
function setSlatSize(t) {
  if (!slatSpec) return;
  t = Math.min(slatSpec.max, Math.max(slatSpec.min, t));
  slatSize = t;
  for (const L of slatLines.values()) {
    for (const m of L.meshes) unregisterMesh(m);
    L.meshes = [];
    const { sp } = L, k = t / sp.size;
    for (const [x0, y0, x1, y1] of slatRects(sp.x, sp.y, sp.cover, t)) {
      const m = new THREE.Mesh(L.geom, L.material);
      m.userData = { ...L.data };
      m.position.set((x0 + x1) / 2 * MM, (sp.z0 + sp.z1) / 2 * MM, -(y0 + y1) / 2 * MM);
      m.scale.set(k, 1, k);
      slatRoot.add(m); m.updateMatrixWorld(true);
      L.meshes.push(m); registerMesh(m);
    }
  }
  colliderBoxes = null;                                    // габариты препятствий пересчитать
  updateFollow();
  sceneChanged();
  try { localStorage.setItem(KEY + '.slat_size', String(t)); } catch (e) {}
}
// ── привязка (follow): предмет едет по x вслед за восточным краем видимых деталей других предметов ─────────
// follow_anchor — тот же край при вариантах по умолчанию (мм, build_3d.py: follow_anchor); сдвиг = край сейчас − он
const followers = [];                                      // {node, x0, ids, anchor}
function initFollow(root) {
  const seen = new Set();
  root.traverse((o) => {
    if (!o.isMesh) return;
    const node = (o.userData && o.userData.kind) ? o : o.parent, u = node.userData;
    if (!u.follow || seen.has(node)) return;
    seen.add(node);
    followers.push({ node, x0: node.position.x, ids: String(u.follow).split(','), anchor: Number(u.follow_anchor) });
  });
  window.apt205.followers = followers;                     // для отладки из консоли
  updateFollow();
}
function updateFollow() {
  if (!followers.length) return;
  const edge = new Map();                                  // список id → восточный край сейчас (м)
  for (const f of followers) {
    const key = f.ids.join(',');
    if (!edge.has(key)) {
      let x = -Infinity;
      for (const m of colliders) {
        const u = dataOf(m);
        if (f.ids.includes(u.id) && variantOk(m)) x = Math.max(x, new THREE.Box3().setFromObject(m).max.x);
      }
      edge.set(key, x);
    }
    const x = edge.get(key);
    f.node.position.x = f.x0 + (isFinite(x) ? x - f.anchor * MM : 0);
    f.node.updateMatrix(); f.node.updateMatrixWorld(true);  // matrixAutoUpdate выключен — матрицу обновляем сами
  }
  colliderBoxes = null;                                    // габариты препятствий пересчитать
  sceneChanged();
}
function addSlatSlider(box) {                              // под переключателем «Перегородка»
  const lab = document.createElement('label');
  lab.className = 'opt-choice';
  lab.innerHTML = `Ламели <input type="range" min="${slatSpec.min}" max="${slatSpec.max}" step="${slatSpec.step}"
    value="${slatSize}" style="flex:1"> <span class="slat-v"></span>`;
  const out = lab.querySelector('.slat-v'), inp = lab.querySelector('input');
  const show = () => { out.textContent = `${slatSize / 10} см`; };
  inp.addEventListener('input', () => { setSlatSize(Number(inp.value)); show(); });
  show(); box.appendChild(lab);
  const note = document.createElement('div');
  note.className = 'opt-choice opt-note'; note.textContent = 'толщина = зазор между ламелями';
  box.appendChild(note);
}

// ── зеркала: материал M_mirror → настоящее отражение (Reflector) на наружной грани ──
let mirrorEnv = null;                                      // окружение для зеркал (работает в любом браузере)
const mirrorWalls = [];                                    // стены — заслоняют зеркала
const sightRay = new THREE.Raycaster();
function updateMirrorSight() {                             // live = из камеры видна хоть одна точка зеркала (сквозь проём, не через стену)
  if (!reflectors.length || !Q.mirror) return;
  const ws = mirrorWalls.filter(shown), from = camera.position, d = new THREE.Vector3();
  for (const R of reflectors) {
    if (!R.ref.visible) { R.live = false; continue; }      // другой вариант зеркала — не считаем
    R.live = !ws.length || R.pts.some((p) => {
      d.subVectors(p, from); const dist = d.length(); if (dist < 1e-3) return true;
      sightRay.set(from, d.divideScalar(dist)); sightRay.far = dist;
      return sightRay.intersectObjects(ws, false).length === 0;
    });
  }
}
const bufferSize = new THREE.Vector2();
function mirrorPixels(w, h) {                              // размер картинки отражения: длинная сторона — 1024 точки на пиксель экрана
  if (Q.fine) { renderer.getDrawingBufferSize(bufferSize); return [bufferSize.x, bufferSize.y]; }   // в картинке весь кадр: точка в точку с экраном
  const k = 1024 * Math.min(window.devicePixelRatio, 2) * (Q.mirror || 0.25) / Math.max(w, h);
  return [Math.max(1, Math.round(k * w)), Math.max(1, Math.round(k * h))];
}
function mirrorQuality(R) {                                // без отражений плоскость не рисуется вовсе (слои), под ней — блестящая панель
  if (Q.mirror) R.ref.layers.set(0); else R.ref.layers.disableAll();
  R.ref.getRenderTarget().setSize(...mirrorPixels(R.w, R.h));
}
// два зеркала в одной плоскости (половины одного) отражают одно и то же: второе берёт готовую картинку первого («Максимальное»: размер у всех одинаков)
let frameNo = 0;
const planeN = new THREE.Vector3(), planeM = new THREE.Vector3(), mirrorInv = new THREE.Matrix4();
function shareMirror(R, cam) {
  const u = R.ref.material.uniforms;
  if (R.borrowed) { u.tDiffuse.value = R.ref.getRenderTarget().texture; u.textureMatrix.value = R.borrowed; R.borrowed = null; }   // снова своя картинка
  if (!Q.fine || cam !== camera) return false;
  planeN.setFromMatrixColumn(R.ref.matrixWorld, 2);
  const from = reflectors.find((S) => S !== R && S.drawnAt === frameNo && planeM.setFromMatrixColumn(S.ref.matrixWorld, 2).dot(planeN) > 0.9999
    && Math.abs(planeM.subVectors(S.ref.position, R.ref.position).dot(planeN)) < 1e-4);
  if (!from) return false;
  const s = from.ref.material.uniforms;
  R.borrowed = u.textureMatrix.value;
  u.tDiffuse.value = s.tDiffuse.value;
  u.textureMatrix.value = s.textureMatrix.value.clone().multiply(mirrorInv.copy(from.ref.matrixWorld).invert()).multiply(R.ref.matrixWorld);
  return true;
}
const ballAt = new THREE.Vector3();
function mirrorSmall(R) {                                  // детали, которые в этом зеркале слишком мелкие (Q.mirrorSkip); список — до изменения сцены
  if (!Q.mirrorSkip) return [];
  if (R.small) return R.small;
  R.small = [];
  scene.traverse((o) => {
    if (!o.isMesh || !o.geometry.attributes.position || reflectors.some((x) => x.ref === o)) return;
    if (!o.geometry.boundingSphere) o.geometry.computeBoundingSphere();
    const b = o.geometry.boundingSphere;
    const d = ballAt.copy(b.center).applyMatrix4(o.matrixWorld).distanceTo(R.ref.position);
    if (b.radius * o.matrixWorld.getMaxScaleOnAxis() < Q.mirrorSkip * d) R.small.push(o);
  });
  return R.small;
}
function buildMirrors(root) {
  if (!mirrorEnv) mirrorEnv = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.02).texture;
  root.traverse((o) => { if (o.isMesh && dataOf(o).kind === 'wall') mirrorWalls.push(o); });
  const mirrors = [];
  root.traverse((o) => { if (o.isMesh && o.material && /mirror/i.test(o.material.name || '')) mirrors.push(o); });
  for (const m of mirrors) {
    const b = new THREE.Box3().setFromObject(m), c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3());
    // центр предмета, к которому относится зеркало (все части с тем же id) → куда «наружу»
    const id = dataOf(m).id, own = new THREE.Box3();
    root.traverse((o) => {                                 // без открытых дверец: они выступают вперёд и сдвигают центр
      const u = dataOf(o); if (o.isMesh && o !== m && u.id === id && !(u.state_key && u.state === 'open')) own.expandByObject(o);
    });
    const oc = own.isEmpty() ? center : own.getCenter(new THREE.Vector3());
    const ax = s.x <= s.y && s.x <= s.z ? 'x' : (s.z <= s.y ? 'z' : 'y');
    const sign = Math.sign(c[ax] - oc[ax]) || 1;
    const w = ax === 'x' ? s.z : s.x, h = ax === 'y' ? s.z : s.y;
    if (new URLSearchParams(location.search).has("noreflector")) continue;   // проверка запасного варианта
    const [tw, th] = mirrorPixels(w, h);
    const ref = new Reflector(new THREE.PlaneGeometry(w, h), {
      textureWidth: tw, textureHeight: th,
      color: 0xa9b6be, clipBias: 0.003 });          // холодный серо-голубой оттенок стекла
    ref.position.copy(c); ref.position[ax] += sign * (s[ax] / 2 + 0.0005);
    if (ax === 'x') ref.rotation.y = sign * Math.PI / 2;
    else if (ax === 'z') ref.rotation.y = sign > 0 ? 0 : Math.PI;
    else ref.rotation.x = -sign * Math.PI / 2;
    ref.userData = { ...dataOf(m) };
    // отражение пересчитываем, только если зеркало видно хоть краем (не закрыто стенами); иначе — прошлое отражение, его всё равно не видно
    ref.updateMatrixWorld(true);
    const R = { ref, w, h, live: true, pts: [] };
    for (const fx of [-0.48, 0, 0.48]) for (const fy of [-0.48, 0, 0.48])
      R.pts.push(new THREE.Vector3(fx * w, fy * h, 0.01).applyMatrix4(ref.matrixWorld));   // сетка 3 × 3 точек в 1 см перед зеркалом
    const update = ref.onBeforeRender;
    ref.onBeforeRender = (...a) => {
      if (!R.live || shareMirror(R, a[2])) return;
      const hide = mirrorSmall(R).filter((o) => o.visible);   // дальняя мелочь: на время отражения прячем
      for (const o of hide) o.visible = false;
      update.apply(ref, a);
      for (const o of hide) o.visible = true;
      if (a[2] === camera) R.drawnAt = frameNo;
    };
    reflectors.push(R); mirrorQuality(R);
    // варианты зеркала (переключатели): отражение видно вместе со своей деталью
    ref.visible = groupOn.get(dataOf(m).group || 'Прочее') !== false && variantOk(ref);
    for (const k of [ref.userData.option, ...needOf(ref.userData).map(([k]) => k)])
      if (k && options.has(k)) options.get(k).parts.push(ref);
    if (doors.has(ref.userData.state_key)) doors.get(ref.userData.state_key).parts.push(ref);   // зеркало на дверце — вместе с ней
    // сама панель тоже зеркальная (запасной вариант, если живое отражение не поддерживается браузером)
    m.material = new THREE.MeshStandardMaterial({ color: 0xc3ccd2, metalness: 0.15, roughness: 0.12, envMap: mirrorEnv, envMapIntensity: 1.2 });
    scene.add(ref);                                          // мировые координаты; галочка слоя скрывает через groups
    const g = groups.get(dataOf(m).group || 'Прочее'); if (g) g.push(ref);
  }
}

// ── дневной свет: солнце (одна тень на всю квартиру) + мягкий свет неба у каждого окна ──
// Солнце светит сквозь стёкла (они тень не дают), стены, рамы, мебель и потолок — дают.
// Направление — по времени суток (слайдер «Время», считается как солнце на небе пейзажа).
const SUN_IN = 3.0;                                        // сила прямого солнца в квартире (при высоте > ~8°)
const SKY_IN = 6.0;                                        // яркость неба в окне (RectAreaLight) днём
const HEMI_DAY = 1.1;                                      // общий рассеянный свет днём (вместо отражений от стен и пола)
const skyLights = [];
let skyK = 1;                                              // доля дневного света неба: 1 — день, меньше — у горизонта
RectAreaLightUniformsLib.init();
const sunIn = new THREE.DirectionalLight(0xfff1dc, SUN_IN);
sunIn.castShadow = true;
function shadowQuality() {                                 // квартира ~20 м: 4096 → ~5 мм на точку тени, 2048 → 1 см (телефон — не больше)
  const n = Math.min(TOUCH ? Math.min(Q.shadow, 2048) : Q.shadow, renderer.capabilities.maxTextureSize), sh = sunIn.shadow;
  if (sh.mapSize.x === n) return;
  sh.mapSize.set(n, n);
  if (sh.map) { sh.map.dispose(); sh.map = null; }         // карта нужного размера создастся при следующем кадре
}
sunIn.shadow.bias = -0.0002; sunIn.shadow.normalBias = 0.03; sunIn.shadow.radius = 3;
daylight.add(sunIn, sunIn.target);
let sunInDir = new THREE.Vector3(-0.4, 0.75, 0.5).normalize();   // пока нет site.json — условно
function placeSunIn() {                                    // ортокамера тени — вокруг всей модели, со стороны солнца
  const r = size / 2 + 0.5;
  sunIn.target.position.copy(center);
  sunIn.position.copy(center).addScaledVector(sunInDir, r + 2);
  const c = sunIn.shadow.camera;
  c.left = c.bottom = -r; c.right = c.top = r; c.near = 0.5; c.far = 2 * r + 4;
  c.updateProjectionMatrix();
  sunIn.target.updateMatrixWorld(); sunIn.updateMatrixWorld();
}
function buildDaylight() {
  // потолок в «Обзоре» скрыт, но солнце сверху он всё равно должен закрывать: его копия, которая видна только тени
  const ghost = new THREE.MeshBasicMaterial({ colorWrite: false, depthWrite: false });
  for (const m of groups.get('Потолок') || []) {
    const g = new THREE.Mesh(m.geometry, ghost);
    g.matrixAutoUpdate = false; g.matrix.copy(m.matrixWorld); g.matrixWorld.copy(m.matrixWorld);
    g.castShadow = true; g.receiveShadow = false;
    daylight.add(g);
  }
  placeSunIn();
  // свет неба: светящийся прямоугольник размером с остекление проёма, светит внутрь (мягко, без пятен, без теней)
  const byOpening = new Map();                             // id проёма → общий габарит его стёкол
  for (const g of glassPanes) {
    const id = dataOf(g).id || g.uuid;
    if (!byOpening.has(id)) byOpening.set(id, new THREE.Box3());
    byOpening.get(id).expandByObject(g);
  }
  for (const b of byOpening.values()) {
    const c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3());
    // нормаль стекла — самая тонкая сторона; внутрь — в сторону центра квартиры
    const n = s.x < s.z ? new THREE.Vector3(Math.sign(center.x - c.x) || 1, 0, 0)
                        : new THREE.Vector3(0, 0, Math.sign(center.z - c.z) || 1);
    const L = new THREE.RectAreaLight(0xeef3ff, SKY_IN, Math.max(s.x, s.z), s.y);
    L.position.copy(c).addScaledVector(n, 0.05);
    L.lookAt(L.position.clone().add(n));
    daylight.add(L); skyLights.push(L);
  }
  window.apt205.skyLights = skyLights;                     // для отладки из консоли
}

// ── подсветка кухни (LED1 под шкафами, LED2 над шкафами): у каждой светящейся детали (userData.light_dir: down | up) —
// прямоугольный свет по всей её длине, вниз или вверх; светит, только когда деталь видна (галочка / клик по выключателю).
// На «Высоком» свет есть всегда, выключенный — с нулевой яркостью: число источников не меняется → шейдеры не пересобираются.
// Ниже выключенный свет не считается (Q.idleStrips).
function buildStripLights(root) {
  root.traverse((o) => {
    const mt = o.material, dir = o.isMesh && dataOf(o).light_dir;
    if (!dir || !mt || !mt.emissive) return;
    if (dir === 'point') {                                 // светильник: точечный свет чуть впереди и ниже рассеивателя
      const b = new THREE.Box3().setFromObject(o), c = b.getCenter(new THREE.Vector3());
      const L = new THREE.PointLight(mt.emissive.getHex(), 0, LAMP_DIST, 1.6);
      const toRoom = new THREE.Vector3(center.x - c.x, 0, center.z - c.z).normalize().multiplyScalar(0.12);
      L.position.set(c.x + toRoom.x, b.min.y - 0.06, c.z + toRoom.z);
      L.userData.on = LAMP_IN;
      scene.add(L); stripLights.push([o, L]);
      return;
    }
    const b = new THREE.Box3().setFromObject(o), c = b.getCenter(new THREE.Vector3()), s = b.getSize(new THREE.Vector3());
    const alongX = s.x > s.z;
    const L = new THREE.RectAreaLight(mt.emissive.getHex(), 0, alongX ? s.x : STRIP_W, alongX ? STRIP_W : s.z);
    const up = dir === 'up';
    L.position.set(c.x, up ? b.max.y + 0.002 : b.min.y - 0.002, c.z);
    L.rotation.x = up ? Math.PI / 2 : -Math.PI / 2;        // светит вверх / вниз (−z света → ±y); ширина — по x, высота — по z
    scene.add(L); stripLights.push([o, L]);
  });
  syncStripLights();
  window.apt205.stripLights = stripLights;                 // для отладки из консоли
}
function syncStripLights() {
  for (const [m, L] of stripLights) {
    let on = true;
    for (let o = m; o; o = o.parent) if (!o.visible) { on = false; break; }
    L.intensity = on ? (L.userData.on ?? STRIP_IN) : 0;
    L.visible = on || Q.idleStrips;
  }
}

// ── пейзаж вокруг (слой 60_site.yaml → site.json + terrain.bin): небо с солнцем, настоящий рельеф, дымка ──
// Сторона света: north — угол по часовой от верха листа (+Y плана = −z в three) до севера.
// Своя сцена и своя камера (видно до ~60 км): рисуется первой, потом глубина сбрасывается и поверх — квартира.
const outdoor = new THREE.Scene();
const farCam = new THREE.PerspectiveCamera();
const landscape = new THREE.Group(); outdoor.add(landscape);
let landscapeOn = true, landscapeShown = false, siteInfo = null;
try { landscapeOn = localStorage.getItem(KEY + '.landscape') !== '0'; } catch (e) {}
const HORIZON = new THREE.Color(0xd9e3ea), ZENITH = new THREE.Color(0x5d93cf);   // цвет неба у горизонта и в зените

function compass(deg) {                                    // направление по компасу (0 — север, 90 — восток) → вектор three
  const a = THREE.MathUtils.degToRad(siteInfo.north + deg);
  return new THREE.Vector3(Math.sin(a), 0, -Math.cos(a));
}
// положение солнца (упрощённо, точность ~1°): азимут от севера по часовой и высота, градусы
function sunPosition(lat, lon, date, hours, tz) {
  const doy = Math.round((Date.UTC(date.getFullYear(), date.getMonth(), date.getDate()) - Date.UTC(date.getFullYear(), 0, 0)) / 864e5);
  const B = 2 * Math.PI * (doy - 81) / 364;
  const eot = 9.87 * Math.sin(2 * B) - 7.53 * Math.cos(B) - 1.5 * Math.sin(B);          // уравнение времени, мин
  const decl = THREE.MathUtils.degToRad(23.44 * Math.sin(2 * Math.PI * (284 + doy) / 365));
  const solar = hours + (4 * (lon - 15 * tz) + eot) / 60;                               // истинное солнечное время, ч
  const H = THREE.MathUtils.degToRad(15 * (solar - 12)), phi = THREE.MathUtils.degToRad(lat);
  const el = Math.asin(Math.sin(phi) * Math.sin(decl) + Math.cos(phi) * Math.cos(decl) * Math.cos(H));
  const az = Math.atan2(-Math.sin(H), Math.tan(decl) * Math.cos(phi) - Math.sin(phi) * Math.cos(H));
  return { az: (THREE.MathUtils.radToDeg(az) + 360) % 360, el: THREE.MathUtils.radToDeg(el) };
}
function sunDate(s) {                                      // s.sun.date: today | "MM-DD"
  const now = new Date(), cfg = s.sun || {};
  return cfg.date && cfg.date !== 'today' ? new Date(now.getFullYear(), +cfg.date.split('-')[0] - 1, +cfg.date.split('-')[1]) : now;
}
function sunAt(s, hours) {                                 // местное время, ч → направление на солнце (dir — не ниже 1° над горизонтом)
  const date = sunDate(s);
  const tz = date.getMonth() >= 3 && date.getMonth() <= 9 ? 3 : 2;                    // Кипр: летнее время ≈ апрель–октябрь
  const p = sunPosition(s.location.lat, s.location.lon, date, hours, tz);
  const el = THREE.MathUtils.degToRad(Math.max(p.el, 1));
  const d = compass(p.az).multiplyScalar(Math.cos(el)); d.y = Math.sin(el);
  return { dir: d.normalize(), az: p.az, el: p.el, hours };
}
function sunDirection(s) {                                 // по времени из 60_site.yaml (s.sun.time "HH:MM")
  const [hh, mm] = String((s.sun || {}).time || '14:00').split(':').map(Number);
  return sunAt(s, hh + mm / 60);
}
function daylightHours(s) {                                // восход и закат (ч), с шагом 5 мин
  let rise = 6, set = 18;
  for (let m = 0; m < 1440; m += 5) if (sunAt(s, m / 60).el > 0) { rise = m / 60; break; }
  for (let m = 1435; m >= 0; m -= 5) if (sunAt(s, m / 60).el > 0) { set = m / 60; break; }
  return { rise, set };
}
// ── время суток (слайдер «Время»): солнце на небе, свет улицы и солнце в квартире ──
let skyMat = null, outSun = null;
const hhmm = (h) => { const m = Math.round(h * 60); return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, '0')}`; };
function setSunTime(hours) {
  if (!siteInfo) return;
  const p = sunAt(siteInfo, hours);
  if (skyMat) skyMat.uniforms.sunDir.value.copy(p.dir);
  if (outSun) outSun.position.copy(p.dir).multiplyScalar(1000);
  sunInDir.copy(p.dir); placeSunIn();
  // у горизонта солнце слабеет и желтеет (толща воздуха); за горизонтом — только свет неба
  const k = THREE.MathUtils.smoothstep(p.el, -0.5, 8);
  sunIn.intensity = SUN_IN * k;
  sunIn.color.setRGB(1.0, 0.86 + 0.1 * k, 0.70 + 0.18 * k);
  // небо: светлеет вместе с подъёмом солнца (у горизонта ~треть дневного)
  skyK = 0.3 + 0.7 * THREE.MathUtils.smoothstep(p.el, 0, 25);
  for (const L of skyLights) L.intensity = SKY_IN * skyK;
  updateHemi();
  window.apt205.sun = p;                                    // для отладки: азимут и высота солнца
  const v = document.getElementById('sun-v');
  if (v) { v.textContent = hhmm(hours); v.parentElement.title = `Солнце: азимут ${p.az.toFixed(0)}°, высота ${p.el.toFixed(0)}° (дата — 60_site.yaml)`; }
  sceneChanged();
}
function initSunSlider(s) {
  const { rise, set } = daylightHours(s), inp = document.getElementById('sun-time');
  inp.min = Math.floor(rise * 12) * 5; inp.max = Math.ceil(set * 12) * 5; inp.step = 5;   // минуты от полуночи
  let m = Math.round(sunDirection(s).hours * 60);
  try { const v = Number(localStorage.getItem(KEY + '.sun_time')); if (v) m = v; } catch (e) {}
  inp.value = Math.min(+inp.max, Math.max(+inp.min, m));
  inp.addEventListener('input', () => {
    setSunTime(+inp.value / 60);
    try { localStorage.setItem(KEY + '.sun_time', inp.value); } catch (e) {}
  });
  setSunTime(+inp.value / 60);
  updateSunRow();
}
function updateSunRow() { document.getElementById('sun-row').style.display = siteInfo && lightMode === 'windows' ? '' : 'none'; }

// цвет рельефа по высоте и уклону (временно, до спутниковой окраски): море, пляж, сухая трава, кустарник, камень, лес в горах
const T_SEA = new THREE.Color(0x3f7391), T_SAND = new THREE.Color(0xcfc09a), T_DRY = new THREE.Color(0xb5a676),
      T_SCRUB = new THREE.Color(0x868654), T_ROCK = new THREE.Color(0x9d907c), T_FOREST = new THREE.Color(0x56633f);
function terrainColor(h, slope, sea, c) {
  if (h < sea - 0.5) return c.copy(T_SEA);
  c.copy(T_DRY).lerp(T_SCRUB, THREE.MathUtils.smoothstep(slope, 0.05, 0.3));
  c.lerp(T_FOREST, THREE.MathUtils.smoothstep(h, 500, 1000));
  c.lerp(T_ROCK, THREE.MathUtils.smoothstep(slope, 0.5, 0.9) * 0.8);
  return c.lerp(T_SAND, 1 - THREE.MathUtils.smoothstep(h, sea + 2, sea + 6));
}
// кольца рельефа: сетки высот вокруг дома (x — восток, строка — север), внутреннее кольцо вырезано из внешнего
let terrainGroup = null;
function terrainQuality() {
  if (terrainGroup) {
    terrainGroup.visible = Q.terrain > 0;
    if (Q.terrain) for (const m of terrainGroup.children) m.geometry.setIndex(m.userData.index[Q.terrain]);
  }
  document.getElementById('credit').style.display = landscapeShown && Q.terrain ? '' : 'none';   // источник рельефа — когда он виден
}
async function loadTerrain(s) {
  const t = s.terrain;
  const all = new Int16Array(await (await fetch(t.file + '?v=' + Date.now())).arrayBuffer());
  const g = new THREE.Group(), sea = t.sea_level || 0, c = new THREE.Color();
  g.rotation.y = -THREE.MathUtils.degToRad(s.north);       // север (−z сетки) → по компасу
  g.position.set(center.x, -t.h0 - (s.floor_above_ground || 3150) * MM, center.z);   // земля у дома — на этаж ниже пола
  const mat = new THREE.MeshLambertMaterial({ vertexColors: true });
  t.rings.forEach((r, k) => {
    const n = r.n, st = r.step, H = (i, j) => all[r.offset + j * n + i] * t.scale, inner = k ? t.rings[k - 1].half : -1;
    const pos = new Float32Array(n * n * 3), col = new Float32Array(n * n * 3);
    for (let j = 0; j < n; j++) for (let i = 0; i < n; i++) {
      const v = j * n + i, h = H(i, j);
      pos[v * 3] = -r.half + i * st; pos[v * 3 + 1] = h; pos[v * 3 + 2] = r.half - j * st;   // z = −север
      const sx = (H(Math.min(i + 1, n - 1), j) - H(Math.max(i - 1, 0), j)) / (2 * st);
      const sy = (H(i, Math.min(j + 1, n - 1)) - H(i, Math.max(j - 1, 0))) / (2 * st);
      terrainColor(h, Math.hypot(sx, sy), sea, c); col[v * 3] = c.r; col[v * 3 + 1] = c.g; col[v * 3 + 2] = c.b;
    }
    const faces = (q) => {                                 // треугольники сетки через q точек (1 — все)
      const idx = [], s = st * q;
      for (let j = 0; j < n - 1; j += q) for (let i = 0; i < n - 1; i += q) {
        const e0 = -r.half + i * st, n0 = -r.half + j * st;
        if (e0 >= -inner && e0 + s <= inner && n0 >= -inner && n0 + s <= inner) continue;   // под внутренним кольцом
        const a = j * n + i, b = a + q, cc = a + n * q, d = cc + q;
        idx.push(a, b, cc, b, d, cc);
      }
      return new THREE.BufferAttribute(new Uint32Array(idx), 1);
    };
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
    const index = { 1: faces(1), 2: faces(2) };            // сторона сетки n − 1 делится на 2
    geo.setIndex(index[1]);
    geo.computeVertexNormals();                            // нормали — по полной сетке: упрощённый рельеф освещён так же
    const mesh = new THREE.Mesh(geo, mat); mesh.userData.index = index;
    g.add(mesh);
  });
  landscape.add(g); terrainGroup = g;
  terrainQuality();
  sceneChanged();
}

function buildLandscape(s) {
  siteInfo = s;
  const sun = sunDirection(s);
  // небо: сфера вокруг камеры, всегда позади всего (глубина = дальняя плоскость)
  const sky = new THREE.Mesh(new THREE.SphereGeometry(1, 48, 24), skyMat = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false,
    uniforms: { sunDir: { value: sun.dir.clone() }, horizon: { value: HORIZON }, zenith: { value: ZENITH } },
    vertexShader: `varying vec3 vDir;
      void main() { vDir = position; gl_Position = projectionMatrix * viewMatrix * vec4(position + cameraPosition, 1.0); gl_Position.z = gl_Position.w * 0.99999; }`,
    fragmentShader: `uniform vec3 sunDir, horizon, zenith; varying vec3 vDir;
      void main() {
        vec3 d = normalize(vDir);
        float up = max(d.y, 0.0);
        vec3 c = mix(horizon, zenith, pow(up, 0.55));
        float cs = max(dot(d, sunDir), 0.0);
        c += vec3(1.0, 0.93, 0.8) * (pow(cs, 12.0) * 0.18 + pow(cs, 200.0) * 0.5);        // ореол вокруг солнца
        c = mix(c, vec3(1.0, 0.98, 0.92) * 4.0, smoothstep(0.99985, 0.9999, cs));          // диск солнца
        gl_FragColor = vec4(c, 1.0);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
      }`,
  }));
  sky.frustumCulled = false; sky.renderOrder = -1;
  landscape.add(sky);
  // свет улицы — свой, от солнца пейзажа; на квартиру не влияет
  outSun = new THREE.DirectionalLight(0xfff2df, 2.6); outSun.position.copy(sun.dir).multiplyScalar(1000);
  outdoor.add(outSun, new THREE.HemisphereLight(0xcfe0f2, 0x8c7c62, 1.1));
  const t = s.terrain || {};
  outdoor.fog = new THREE.Fog(HORIZON, t.haze_from || 800, t.haze_to || 32000);
  if (s.terrain) loadTerrain(s).catch((e) => console.warn('terrain', e));
  initSunSlider(s);
  updateLandscape();
}
function updateLandscape() {
  const on = !!siteInfo && landscapeOn && mode !== 'top';  // на виде сверху (план) — без пейзажа
  landscapeShown = on;
  terrainQuality();
  sceneChanged();
}

// ── «Максимальное» ──────────────────────────────────────
// 1. Кадр рисуется в картинку с глубиной; по глубине считается затенение углов и щелей, потом всё вместе выводится на экран.
// 2. Отражения на глянце: в каждой комнате снимается круговая картинка, глянцевые материалы комнаты отражают её с поправкой на стены
//    (как будто всё стоит на стенах комнаты — приближённо). Рассеянный свет не меняется: цвета материалов прежние.
// 3. Каждая лампа отбрасывает тени. Карты теней считаются один раз, пока ничего не меняется, — ходьбу они не тормозят.
const AO_RADIUS = 0.7, AO_POWER = 1.15;                     // затенение: как далеко ищем соседние поверхности, м; сила
const LAMP_SHADOW = 1024, LAMP_SOFT = 0.022, LAMP_DARK = 0.8;   // карта теней лампы (на каждую из 6 сторон); размытие края, м на 1 м от лампы; густота (остальное — отражённый свет)
// тень лампы: 16 проб в круге вместо 9 по углам, расстояние до поверхности — вдоль каждой пробы (иначе широкое размытие затеняет сами стены)
{
  const src = THREE.ShaderChunk.shadowmap_pars_fragment, from = src.indexOf('vec2 offset = vec2( - 1, 1 ) * shadowRadius * texelSize.y;'), to = src.indexOf('#else', from);
  if (from > 0 && to > 0) THREE.ShaderChunk.shadowmap_pars_fragment = src.slice(0, from) + `
    vec3 flatN = normalize(cross(dFdx(lightToPosition), dFdy(lightToPosition)));
    vec3 sideU = normalize(abs(bd3D.y) < 0.9 ? cross(bd3D, vec3(0.0, 1.0, 0.0)) : cross(bd3D, vec3(1.0, 0.0, 0.0))), sideV = cross(bd3D, sideU);
    float turn = 6.2831853 * fract(52.9829189 * fract(dot(gl_FragCoord.xy, vec2(0.06711056, 0.00583715)))), toPlane = dot(flatN, bd3D);
    #if defined(STANDARD) && !defined(FLAT_SHADED)
      vec3 faceN = vNormal;
      #ifdef DOUBLE_SIDED
        if (!gl_FrontFacing) faceN = -faceN;
      #endif
      if (dot(faceN, mat3(viewMatrix) * bd3D) > 0.0) return 1.0;   // поверхность отвёрнута от лампы: света и так нет
    #endif
    shadow = 0.0;
    for (int i = 0; i < 16; i++) {
      float a = float(i) * 2.3999632 + turn, rr = sqrt((15.5 - float(i)) / 16.0) * shadowRadius;
      vec3 d3 = normalize(bd3D + (sideU * cos(a) + sideV * sin(a)) * rr);
      float k = dot(flatN, d3), len = lightToPositionLength * (abs(k) > 1e-4 ? clamp(toPlane / k, 0.8, 1.25) : 1.0);
      shadow += texture2DCompare(shadowMap, cubeToUV(d3, texelSize.y), (len - shadowCameraNear) / (shadowCameraFar - shadowCameraNear) + shadowBias);
      if (i == 3) {                                        // первые 4 пробы — по краю круга; все одинаковы — это не край тени, дальше не считаем
        if (shadow < 0.5) break;
        if (shadow > 3.5) { shadow = 16.0; break; }
      }
    }
    shadow /= 16.0;
  ` + src.slice(to);
}
const GLOSS_ROUGH = 0.45, GLOSS_METAL = 0.3;               // глянец: шероховатость не больше или металла не меньше
const PROBE = 256, PROBE_Y = 1.5, PROBE_WAIT = 250;        // круговая картинка: точек на сторону, высота съёмки, м; пауза после изменений, мс
let fine = null;                                           // {rt, ao: [две картинки затенения]} — создаётся при первом включении
const fineQuad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2)); fineQuad.frustumCulled = false;
const fineMat = (uniforms, fragmentShader) => new THREE.ShaderMaterial({ depthTest: false, depthWrite: false, blending: THREE.NoBlending, uniforms,
  vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }', fragmentShader });
const projInv = { value: new THREE.Matrix4() }, projK = { value: new THREE.Vector4() };   // projK: near, far и масштаб экрана на 1 м в 1 м от глаз
const VIEW_GLSL = `varying vec2 vUv; uniform mat4 projInv; uniform vec4 projK;
  float viewZ(float d) { return projK.x * projK.y / ((projK.y - projK.x) * d - projK.y); }      // глубина → расстояние вдоль взгляда (< 0)
  vec3 ray(vec2 uv) { vec4 p = projInv * vec4(uv * 2.0 - 1.0, 1.0, 1.0); return p.xyz / -p.z; }
  vec3 viewPos(vec2 uv, float z) { return ray(uv) * -z; }`;
// затенение: в каждой точке смотрим по 3 направлениям в обе стороны, как высоко соседние поверхности закрывают полусферу (GTAO);
// на выходе: доля света, расстояние, наклон поверхности — по ним размытие не смешивает разные предметы
const aoMat = fineMat({ tDepth: { value: null }, projInv, projK }, `precision highp float; uniform highp sampler2D tDepth; ${VIEW_GLSL}
  const int SLICES = 3, STEPS = 6;
  vec3 at(ivec2 q, vec2 size) { return viewPos((vec2(q) + 0.5) / size, viewZ(texelFetch(tDepth, q, 0).x)); }
  void main() {
    vec2 size = vec2(textureSize(tDepth, 0)); ivec2 q = ivec2(vUv * size);
    float d = texelFetch(tDepth, q, 0).x;
    for (int i = 1; i < 4; i++) {                          // попали в щель уже точки — берём соседнюю, что ближе к глазу: иначе швы в крапинку
      ivec2 c = q + ivec2(i & 1, i >> 1); float e = texelFetch(tDepth, c, 0).x;
      if (viewZ(e) > viewZ(d) * 0.997 + 0.002) { d = e; q = c; }
    }
    if (d >= 1.0) { gl_FragColor = vec4(1.0, -1000.0, 0.0, 0.0); return; }
    vec3 P = at(q, size), V = normalize(-P);
    vec3 l = P - at(q - ivec2(1, 0), size), r = at(q + ivec2(1, 0), size) - P, b = P - at(q - ivec2(0, 1), size), t = at(q + ivec2(0, 1), size) - P;
    vec3 N = normalize(cross(abs(l.z) < abs(r.z) ? l : r, abs(b.z) < abs(t.z) ? b : t));
    if (dot(N, V) < 0.0) N = -N;
    P *= 0.9995;                                                                         // чуть к глазу: поверхность не затеняет сама себя
    vec2 reach = vec2(projK.z, projK.w) * ${AO_RADIUS.toFixed(2)} / -P.z * 0.5;
    ivec2 cell = ivec2(gl_FragCoord.xy) % 4; int k = (cell.x + cell.y * 4) * 7 % 16;     // узор 4 × 4: размытие его полностью убирает
    float turn = float(k) / 16.0, shift = fract(float(k) * 0.618);
    float seen = 0.0;
    for (int i = 0; i < SLICES; i++) {
      float phi = (float(i) + turn) * 3.14159265 / float(SLICES); vec3 dir = vec3(cos(phi), sin(phi), 0.0);
      vec3 ortho = dir - dot(dir, V) * V, axis = normalize(cross(ortho, V)), Np = N - axis * dot(N, axis);
      float len = length(Np), cosN = clamp(dot(Np, V) / max(len, 1e-5), 0.0, 1.0), n = sign(dot(ortho, Np)) * acos(cosN);
      vec2 low = vec2(cos(n + 1.5707963), cos(n - 1.5707963)), hor = low;
      for (int j = 0; j < STEPS; j++) {
        float s = (float(j) + shift + 0.15) / float(STEPS); s *= s;
        for (int side = 0; side < 2; side++) {
          vec2 uv = vUv + (dir.xy * reach * s + dir.xy * 2.5 / size) * (side == 0 ? 1.0 : -1.0);   // не ближе 2,5 точек
          if (uv.x < 0.0 || uv.y < 0.0 || uv.x > 1.0 || uv.y > 1.0) continue;
          vec3 D = at(ivec2(uv * size), size) - P; float dist = length(D);
          float w = clamp((${AO_RADIUS.toFixed(2)} - dist) / ${(AO_RADIUS * 0.7).toFixed(3)}, 0.0, 1.0);
          hor[side] = max(hor[side], mix(low[side], dot(D / max(dist, 1e-5), V) - 0.04, w));   // 0,04 — запас на неточность глубины: ровная стена чистая
        }
      }
      float h0 = -acos(clamp(hor.y, -1.0, 1.0)), h1 = acos(clamp(hor.x, -1.0, 1.0));
      seen += len * (cosN + 2.0 * h0 * sin(n) - cos(2.0 * h0 - n) + cosN + 2.0 * h1 * sin(n) - cos(2.0 * h1 - n)) / 4.0;
    }
    gl_FragColor = vec4(pow(clamp(seen / float(SLICES), 0.0, 1.0), ${AO_POWER.toFixed(2)}), P.z, N.xy);
  }`);
const blurMat = fineMat({ tAO: { value: null }, dir: { value: new THREE.Vector2() }, projInv, projK }, `precision highp float; uniform highp sampler2D tAO; uniform vec2 dir; ${VIEW_GLSL}
  void main() {
    vec2 size = vec2(textureSize(tAO, 0)); vec4 c = texture2D(tAO, vUv);
    if (c.y < -900.0) { gl_FragColor = c; return; }
    vec3 P = viewPos(vUv, c.y), N = vec3(c.zw, sqrt(max(0.0, 1.0 - dot(c.zw, c.zw))));
    float sum = c.x, all = 1.0, tol = 0.01 - 0.004 * c.y;
    for (int i = -4; i <= 4; i++) {
      if (i == 0) continue;
      vec2 uv = vUv + dir * float(i) / size; vec4 s = texture2D(tAO, uv);
      float w = exp(-float(i * i) / 9.0) * max(0.0, 1.0 - abs(dot(viewPos(uv, s.y) - P, N)) / tol);   // только та же плоскость
      sum += s.x * w; all += w;
    }
    gl_FragColor = vec4(sum / all, c.yzw);
  }`);
const outMat = fineMat({ tColor: { value: null }, tDepth: { value: null }, tAO: { value: null }, flatBg: { value: false }, projInv, projK },
  `precision highp float; uniform sampler2D tColor; uniform highp sampler2D tAO, tDepth; uniform bool flatBg; ${VIEW_GLSL}
  void main() {
    vec4 color = texture2D(tColor, vUv); float d = texture2D(tDepth, vUv).x, ao = 1.0;
    if (d < 1.0) {                                         // затенение посчитано реже точек экрана: берём соседей с той же плоскости
      vec3 P = viewPos(vUv, viewZ(d)); vec2 size = vec2(textureSize(tAO, 0)), g = vUv * size - 0.5, f = fract(g);
      float sum = 0.0, all = 0.0, tol = 0.01 - 0.004 * P.z;
      for (int j = 0; j <= 1; j++) for (int i = 0; i <= 1; i++) {
        vec2 o = vec2(i, j), uv = (floor(g) + o + 0.5) / size; vec4 s = texture2D(tAO, uv);
        vec3 N = vec3(s.zw, sqrt(max(0.0, 1.0 - dot(s.zw, s.zw))));
        vec2 k = 1.0 - abs(o - f);
        float w = k.x * k.y * (max(0.0, 1.0 - abs(dot(viewPos(uv, s.y) - P, N)) / tol) + 1e-4);
        sum += s.x * w; all += w;
      }
      ao = sum / all;
    }
    gl_FragColor = vec4(color.rgb * ao, 1.0);
    if (!(flatBg && d >= 1.0)) {
      #include <tonemapping_fragment>
    }
    #include <colorspace_fragment>
    gl_FragColor.rgb += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;   // без полос на плавных тенях
  }`);
function fineSize() {
  if (!fine) return;
  renderer.getDrawingBufferSize(bufferSize);
  fine.rt.setSize(bufferSize.x, bufferSize.y);
  for (const t of fine.ao) t.setSize(window.innerWidth, window.innerHeight);   // тени мягкие: точки на пиксель экрана хватает
}
function fineQuality() {                                   // включить / выключить вместе с уровнем
  scene.traverse((o) => { const m = o.isMesh && o.material; if (m && m.transparent && m.opacity > 0.6) m.depthWrite = !!Q.fine; });   // матовое стекло: затеняется само, а не то, что за ним
  for (const L of [...indoor.children, ...stripLights.map(([, l]) => l)]) if (L.isPointLight) {
    L.castShadow = !!Q.fine;
    if (!Q.fine) { if (L.shadow.map) { L.shadow.map.dispose(); L.shadow.map = null; } continue; }
    L.shadow.mapSize.set(LAMP_SHADOW, LAMP_SHADOW); L.shadow.radius = LAMP_SOFT; L.shadow.intensity = LAMP_DARK; L.shadow.bias = -0.002; L.shadow.normalBias = 0.02;
    L.shadow.camera.near = 0.05; L.shadow.camera.far = L.distance; L.shadow.camera.updateProjectionMatrix();
  }
  if (!Q.fine && camera.near !== NEAR) { camera.near = NEAR; camera.updateProjectionMatrix(); }
  if (!Q.fine) { glossOff(); if (fine) { for (const t of [fine.rt, ...fine.ao]) t.dispose(); fine = null; } return; }
  if (fine) return;
  const small = () => new THREE.WebGLRenderTarget(4, 4, { type: THREE.FloatType, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, depthBuffer: false });
  fine = { ao: [small(), small()],
    rt: new THREE.WebGLRenderTarget(4, 4, { type: THREE.HalfFloatType, samples: 4, depthTexture: new THREE.DepthTexture(4, 4, THREE.UnsignedIntType) }) };
  fineSize();
}
function finePass(mat, target) { fineQuad.material = mat; renderer.setRenderTarget(target); renderer.render(fineQuad, camera); }
function renderFine() {
  const { rt, ao } = fine, e = camera.projectionMatrix.elements;
  const near = mode === 'walk' ? NEAR : THREE.MathUtils.clamp(camera.position.distanceTo(orbit.target) * 0.05, NEAR, 1);   // издалека глубина точнее с дальней границей
  if (Math.abs(near - camera.near) > near * 0.1) { camera.near = near; camera.updateProjectionMatrix(); }
  renderer.setRenderTarget(rt); drawView(camera);
  projInv.value.copy(camera.projectionMatrixInverse); projK.value.set(camera.near, camera.far, e[0], e[5]);
  aoMat.uniforms.tDepth.value = rt.depthTexture; finePass(aoMat, ao[0]);
  blurMat.uniforms.tAO.value = ao[0].texture; blurMat.uniforms.dir.value.set(1, 0); finePass(blurMat, ao[1]);
  blurMat.uniforms.tAO.value = ao[1].texture; blurMat.uniforms.dir.value.set(0, 1); finePass(blurMat, ao[0]);
  const u = outMat.uniforms;
  u.tColor.value = rt.texture; u.tDepth.value = rt.depthTexture; u.tAO.value = ao[0].texture; u.flatBg.value = !landscapeShown;
  finePass(outMat, null);
}

// круговые картинки комнат
const probes = new Map();                                  // комната → {r, at, box, env: PMREM, stale}
const glossMade = new Map(), glossOwn = new Map();         // «материал|комната» → материал с отражением; деталь → её обычный материал
let probeCube = null, probeGen = null, probeJob = null, probeFrom = 0;
const probeCam = new THREE.PerspectiveCamera(-90, 1, 0.05, 300);   // −90 — как у CubeCamera: картинка граней перевёрнута
const PROBE_FACES = [[1, 0, 0, 0, 1, 0], [-1, 0, 0, 0, 1, 0], [0, 1, 0, 0, 0, -1], [0, -1, 0, 0, 0, 1], [0, 0, 1, 0, 1, 0], [0, 0, -1, 0, 1, 0]];   // куда смотрит, где верх
function probesStale() { probeFrom = performance.now() + PROBE_WAIT; probeJob = null; for (const P of probes.values()) P.stale = true; }
function roomAt(p) {                                       // комната точки: самая маленькая, в чей прямоугольник она попала, иначе ближайшая
  let best = null, bd = Infinity;
  for (const r of rooms) {
    const dx = Math.max(r.box.min.x - p.x, 0, p.x - r.box.max.x), dz = Math.max(r.box.min.z - p.z, 0, p.z - r.box.max.z);
    const d = Math.hypot(dx, dz) * 1000 + (r.box.max.x - r.box.min.x) * (r.box.max.z - r.box.min.z) * 0.01;
    if (d < bd) { bd = d; best = r; }
  }
  return best;
}
function ceilingHeight(r) {                                // до потолка этой комнаты (нет потолка — 2,85 м)
  const m = (groups.get('Потолок') || []).find((o) => dataOf(o).id === r.id);
  return m ? new THREE.Box3().setFromObject(m).min.y - r.box.min.y : 2.85;
}
function probeOf(r) {
  if (!probes.has(r)) {
    const c = r.box.getCenter(new THREE.Vector3()); c.y = r.box.min.y + PROBE_Y;
    const box = r.box.clone(); box.max.y = box.min.y + ceilingHeight(r);
    probes.set(r, { r, at: c, box: box.expandByScalar(0.02), env: null, stale: true });
  }
  return probes.get(r);
}
function glossMaterial(m, P) {
  const key = m.uuid + '|' + P.r.id;
  if (glossMade.has(key)) return glossMade.get(key);
  const g = m.clone(); g.envMap = P.env.texture; g.envMapIntensity = 1;
  const glass = g.transparent;                             // стекло: прозрачность гасит цвет, но не блик
  if (glass) g.premultipliedAlpha = true;
  g.onBeforeCompile = (s) => {
    s.uniforms.probeMin = { value: P.box.min }; s.uniforms.probeMax = { value: P.box.max }; s.uniforms.probeAt = { value: P.at };
    s.fragmentShader = s.fragmentShader
      .replace('#include <envmap_physical_pars_fragment>', THREE.ShaderChunk.envmap_physical_pars_fragment
        .replace('vec3 getIBLIrradiance(', 'uniform vec3 probeMin, probeMax, probeAt;\n vec3 getIBLIrradiance(')
        .replace('textureCubeUV( envMap, envMapRotation * reflectVec, roughness )', 'textureCubeUV( envMap, probeDir( reflectVec ), roughness )')
        .replace('vec3 getIBLRadiance(', `vec3 probeDir(vec3 d) {                       // луч → точка на стене комнаты → направление от места съёмки
          vec3 p = clamp(cameraPosition + (vec4(-vViewPosition, 0.0) * viewMatrix).xyz, probeMin + 0.001, probeMax - 0.001);
          vec3 t = max((probeMin - p) / d, (probeMax - p) / d);
          return normalize(p + d * min(t.x, min(t.y, t.z)) - probeAt);
        }
        vec3 getIBLRadiance(`))
      .replace('#include <lights_fragment_maps>', `#if defined(USE_ENVMAP) && defined(RE_IndirectSpecular)
        radiance += getIBLRadiance(geometryViewDir, geometryNormal, material.roughness);   // только отражение, без рассеянного света
        #endif`);
    if (glass) s.fragmentShader = s.fragmentShader.replace('#include <premultiplied_alpha_fragment>', 'gl_FragColor.rgb = totalDiffuse * gl_FragColor.a + totalSpecular;');
  };
  g.customProgramCacheKey = () => 'gloss' + glass;
  glossMade.set(key, g);
  return g;
}
const isGloss = (m) => m && m.isMeshStandardMaterial && !m.envMap && (m.roughness <= GLOSS_ROUGH && !m.roughnessMap || m.metalness >= GLOSS_METAL && !m.metalnessMap);
function glossOn(P) {                                      // глянец этой комнаты отражает её картинку
  const c = new THREE.Vector3();
  scene.traverse((o) => {
    if (!o.isMesh || !isGloss(o.material)) return;
    if (!o.geometry.boundingBox) o.geometry.computeBoundingBox();
    if (roomAt(o.geometry.boundingBox.getCenter(c).applyMatrix4(o.matrixWorld)) !== P.r) return;
    glossOwn.set(o, o.material); o.material = glossMaterial(o.material, P);
  });
}
function glossOff() {
  const made = new Set(glossMade.values());
  for (const [o, m] of glossOwn) if (made.has(o.material)) o.material = m;
  for (const g of made) g.dispose();
  for (const P of probes.values()) P.env?.dispose();
  glossOwn.clear(); glossMade.clear(); probes.clear(); probeJob = null;
  probeCube?.dispose(); probeGen?.dispose(); probeCube = probeGen = null;
}
function probeStep() {                                     // за кадр — одна сторона одной комнаты; сначала ближайшая комната
  if (!rooms.length || performance.now() < probeFrom) return;
  if (!probeJob) {
    const wait = rooms.map(probeOf).filter((P) => P.stale);
    if (!wait.length) return;
    probeJob = { P: wait.sort((a, b) => a.at.distanceToSquared(camera.position) - b.at.distanceToSquared(camera.position))[0], face: 0 };
  }
  if (!probeCube) { probeCube = new THREE.WebGLCubeRenderTarget(PROBE, { type: THREE.HalfFloatType }); probeGen = new THREE.PMREMGenerator(renderer); }
  const { P, face } = probeJob, [x, y, z, ux, uy, uz] = PROBE_FACES[face];
  probeCam.position.copy(P.at); probeCam.up.set(ux, uy, uz); probeCam.lookAt(P.at.x + x, P.at.y + y, P.at.z + z); probeCam.updateMatrixWorld();
  const live = reflectors.filter((R) => R.ref.visible);    // зеркала в картинке — просто блестящие
  for (const R of live) R.ref.visible = false;
  renderer.setRenderTarget(probeCube, face); drawView(probeCam); renderer.setRenderTarget(null);
  for (const R of live) R.ref.visible = true;
  if (++probeJob.face < 6) return;
  P.env = probeGen.fromCubemap(probeCube.texture, P.env); P.stale = false; probeJob = null;
  glossOn(P); invalidate();
}

// общий рассеянный фон: при обзоре/сверху ламп нет — фон сильнее, чтобы белые стены были белыми
function updateHemi() { hemi.intensity = lightMode === 'windows' ? HEMI_DAY * skyK : (mode === 'walk' ? 1.3 : 2.2); }

function setLight(m) {
  lightMode = m;
  document.getElementById('l-lamps').classList.toggle('on', m === 'lamps');
  document.getElementById('l-windows').classList.toggle('on', m === 'windows');
  const win = m === 'windows';
  daylight.visible = win;
  sun.visible = fill.visible = !win;
  updateSunRow();
  updateHemi();
  indoor.visible = !win && mode === 'walk';
  scene.background.set(win ? 0xcfd8e3 : 0xe9ecf1);
  sceneChanged();
}

// ── двери и окна: клик — открыть / закрыть (два положения, без анимации; сквозь двери можно ходить, как раньше) ──
function setDoor(key, state) {
  const d = doors.get(key); if (!d) return;
  d.state = state;
  for (const m of d.parts) m.visible = groupOn.get(dataOf(m).group || 'Прочее') !== false && variantOk(m);
  sceneChanged();
}
const shown = (o) => { for (; o; o = o.parent) if (!o.visible) return false; return true; };
const pickRay = new THREE.Raycaster();
// что под точкой экрана (ndc −1…1): ключ двери/створки или null. Берём первое видимое попадание — сквозь стену не кликается
function doorAt(nx, ny) {
  if (!modelRoot) return null;
  pickRay.setFromCamera(new THREE.Vector2(nx, ny), camera);
  for (const hit of pickRay.intersectObject(modelRoot, true)) {
    if (!hit.object.isMesh || !shown(hit.object)) continue;
    const u = dataOf(hit.object);
    if (u.click && u.option && options.has(u.option)) {    // шторы: клик по полотну — следующий вариант; дверь за ними не нажать
      const to = String(u.click).split(',').map((t) => t.split('>')).find(([f]) => f === options.get(u.option).value);
      return to ? 'opt:' + u.option + '=' + to[1] : null;
    }
    if (u.click_option && options.has(u.click_option)) return 'opt:' + u.click_option;   // выключатель → его галочка
    if (u.kind === 'railing_glass' || u.soft) continue;     // сквозь стекло ограждения и карниз — можно
    if (u.toggle === 'door') return doors.has(u.id) ? u.id : null;
    if (u.toggle === 'leaf') return doors.has(u.state_key) ? u.state_key : null;   // дверца мебели (шкаф CAB1)
    if (u.toggle === 'halves') {                           // створки: половина проёма, куда попали (по оси стены, план в мм)
      const [sx, sy, dx, dy, w] = String(u.uframe).split(',').map(Number);
      const along = (hit.point.x / MM - sx) * dx + (-hit.point.z / MM - sy) * dy;
      const key = u.id + ':' + (along < w / 2 ? 1 : 2);
      return doors.has(key) ? key : null;
    }
    if (u.kind === 'furniture' && itemOption.has(u.id)) return 'opt:' + itemOption.get(u.id);   // стол / кушетка → галочка
    return null;
  }
  return null;
}
function toggleDoorAt(nx, ny) {
  const k = doorAt(nx, ny); if (!k) return false;
  if (k.startsWith('opt:') && k.includes('=')) {           // выбор (шторы): поставить вариант и отметить радиокнопку
    const [id, v] = k.slice(4).split('=');
    setOption(id, v);
    const el = document.querySelector(`input[name="o-${id}"][value="${v}"]`); if (el) el.checked = true;
    return true;
  }
  if (k.startsWith('opt:')) {                              // как галочка в «Вариантах»: переключить и отметить
    const id = k.slice(4), v = !options.get(id).value;
    setOption(id, v);
    const el = document.getElementById('o-' + id); if (el) el.checked = v;
    return true;
  }
  setDoor(k, doors.get(k).state === 'open' ? 'closed' : 'open');
  return true;
}
let modelRoot = null;

// ── интерфейс ──────────────────────────────────────────
function setVisible(name, on) { groupOn.set(name, on); for (const m of groups.get(name) || []) m.visible = on && variantOk(m); sceneChanged(); }
// Переключатель цвета (recolor): цвет варианта ложится на рисунок материала (ткань), при flat — вместо рисунка (белый вместо дерева).
// ikea — материал настоящей модели: дерево, металл и свет на одной картинке, перекрашивается только дерево.
function paintOption(opt) {
  if (!opt.materials) return;
  const c = opt.colors.get(opt.value);
  for (const [m, own] of opt.materials) {
    if (c && !own.ikea) m.color.set(c); else m.color.copy(own.color);
    if (!opt.flat) continue;
    const map = !c ? own.map : own.ikea ? woodPainted(own, c) : null;
    if (m.map !== map) { m.map = map; m.needsUpdate = true; }
  }
}
function woodPainted(own, color) {                         // копия картинки: пиксели цвета дерева (красный заметно больше синего) → color
  own.painted = own.painted || new Map();
  if (own.painted.has(color)) return own.painted.get(color);
  const src = own.map, cv = document.createElement('canvas'); cv.width = src.image.width; cv.height = src.image.height;
  const g = cv.getContext('2d', { willReadFrequently: true }); g.drawImage(src.image, 0, 0);
  const im = g.getImageData(0, 0, cv.width, cv.height), d = im.data, to = [1, 3, 5].map((i) => parseInt(color.slice(i, i + 2), 16));
  for (let i = 0; i < d.length; i += 4) {
    const t = Math.min(1, Math.max(0, (d[i] - d[i + 2] - 24) / 24));   // плавно на стыке с металлом и белым
    if (t) for (let k = 0; k < 3; k++) d[i + k] += (to[k] - d[i + k]) * t;
  }
  g.putImageData(im, 0, 0);
  const tex = new THREE.CanvasTexture(cv);
  for (const k of ['flipY', 'colorSpace', 'wrapS', 'wrapT', 'magFilter', 'minFilter', 'anisotropy', 'channel']) tex[k] = src[k];
  own.painted.set(color, tex);
  return tex;
}
function setOption(id, value) {           // value: true|false (галочка) или id варианта (выбор)
  const opt = options.get(id); if (!opt) return;
  opt.value = value;
  paintOption(opt);
  if (id === 'sofa_color') recolorIkea();
  if (id === 'sofa' && ikeaLazy) loadIkeaSofa(value);
  for (const m of opt.parts) m.visible = groupOn.get(dataOf(m).group || 'Прочее') !== false && variantOk(m);
  updateFollow();
  sceneChanged();
  try { localStorage.setItem(KEY + '.opt.' + id, opt.choices ? value : (value ? '1' : '0')); } catch (e) {}
}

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
  const obox = document.getElementById('options');          // варианты: галочка или переключатель (состояние запоминается)
  for (const [id, opt] of options) {
    let v = opt.value, saved = null;
    try { saved = localStorage.getItem(KEY + '.opt.' + id); } catch (e) {}
    if (opt.choices) {
      if (saved !== null && opt.choices.some(([c]) => c === saved)) v = saved;
      const title = document.createElement('div');
      title.className = 'opt-title'; title.textContent = opt.label;
      obox.appendChild(title);
      for (const [c, cl] of opt.choices) {
        const lab = document.createElement('label');
        lab.className = 'opt-choice';
        lab.innerHTML = `<input type="radio" name="o-${id}" value="${c}"${c === v ? ' checked' : ''}> ${cl}`;
        obox.appendChild(lab);
        lab.querySelector('input').addEventListener('change', (e) => { if (e.target.checked) setOption(id, c); });
      }
      if (slatSpec && opt.parts.some((m) => dataOf(m).slat)) addSlatSlider(obox);
    } else {
      if (saved !== null) v = saved === '1';
      const lab = document.createElement('label');
      lab.innerHTML = `<input type="checkbox" id="o-${id}"${v ? ' checked' : ''}> ${opt.label}`;
      obox.appendChild(lab);
      lab.querySelector('input').addEventListener('change', (e) => setOption(id, e.target.checked));
    }
    setOption(id, v);
  }
  document.getElementById('options-h').style.display = options.size ? '' : 'none';
  const list = document.getElementById('rooms');
  let inside = 0, out = 0;
  for (const r of rooms.sort((a, b) => b.area - a.area)) {
    const b = document.createElement('button');
    b.innerHTML = `<span>${r.name}</span><span>${(r.area ?? 0).toFixed(2)} м²</span>`;
    b.addEventListener('click', () => goToRoom(r));
    list.appendChild(b);
    if (r.outdoor) out += r.area; else inside += r.area;
  }
  document.getElementById('total').textContent = rooms.some((r) => r.outdoor)
    ? `Жилая ${inside.toFixed(2)} м² · балконы ${out.toFixed(2)} м²` : `Площадь ${inside.toFixed(2)} м²`;
  document.getElementById('toggle').addEventListener('click', () => document.getElementById('ui').classList.toggle('hidden'));
}

function setCheckbox(name, on) { const el = document.getElementById('g-' + name); if (el) el.checked = on; setVisible(name, on); }

function setMode(m) {
  mode = m; resetSizes();
  for (const id of ['orbit', 'top', 'walk']) document.getElementById('m-' + id).classList.toggle('on', id === m);
  const ceil = m === 'walk';
  setCheckbox('Потолок', ceil);
  indoor.visible = m === 'walk' && lightMode === 'lamps'; updateHemi(); sceneChanged();
  paintCross();
  updateLandscape();
  frame();
  document.body.classList.toggle('touch-walk', TOUCH && m === 'walk');
  if (m === 'walk') {
    orbit.enabled = false;
    const r = rooms.find((x) => x.name.startsWith('Гостиная')) || rooms[0];
    if (!walk.isLocked) placeIn(r);
    const H = CFG.hints || {};
    if (TOUCH) { hidePanelOnPhone(); hint.textContent = H.walkTouch || 'Джойстик — идти · пальцем — смотреть · нажми на дверь, шкаф, стол, кушетку — открыть/закрыть, на выключатели на кухне — подсветка, на экран телевизора — включить'; }
    else hint.textContent = H.walk || 'Клик — начать · WASD/стрелки — идти · мышь — смотреть · Shift — присесть · пробел — вытянуться · клик по двери/окну/шкафу/столу/кушетке/шторам — открыть/закрыть, по выключателям на кухне — подсветка, по экрану телевизора — включить · Esc — выйти';
    return;
  }
  joyReset();
  if (walk.isLocked) walk.unlock();
  orbit.enabled = true;
  orbit.target.copy(center);
  if (m === 'top') camera.position.set(center.x, center.y + size * 1.15, center.z + 0.001);
  else camera.position.set(center.x - size * 0.55, center.y + size * 0.75, center.z + size * 0.7);
  camera.lookAt(center); orbit.update();
  const H = CFG.hints || {};
  hint.textContent = TOUCH ? H.orbitTouch || 'Один палец — вращать · два пальца — сдвигать и приближать · нажми на дверь, шкаф, стол, кушетку — открыть/закрыть, на выключатель — подсветка, на экран телевизора — включить'
                           : H.orbit || 'Левая кнопка — вращать · правая — сдвигать · колесо — приближать · клик по двери, шкафу, столу, кушетке, шторам — открыть/закрыть, по выключателю — подсветка, по экрану телевизора — включить';
}
function hidePanelOnPhone() { if (innerWidth <= 640) document.getElementById('ui').classList.add('hidden'); }

// встать у края комнаты в свободном месте (не в мебели, ≥ CLEAR от стен и предметов) и смотреть через комнату
const CLEAR = 0.4;
// препятствия делим на «предметы» (мебель, шкафы, кухня — прямоугольные, проверяем по габаритам)
// и «стены» (бывают Г-образными — габарит накрыл бы комнату, поэтому проверяем лучами)
let colliderBoxes = null;
const isWallLike = (o) => { const k = dataOf(o).kind; return k === 'wall' || k === 'railing_glass'; };
function obstacleBoxes() {
  if (!colliderBoxes) colliderBoxes = colliders.map((o) => isWallLike(o) ? null : new THREE.Box3().setFromObject(o));
  return colliderBoxes;
}
const DIRS8 = [...Array(8).keys()].map((i) => new THREE.Vector3(Math.cos(i * Math.PI / 4), 0, Math.sin(i * Math.PI / 4)));
const walls = () => colliders.filter(isWallLike);
const probe = new THREE.Raycaster();
function isFree(x, z, footY, clear) {
  const boxes = obstacleBoxes();
  for (let i = 0; i < boxes.length; i++) {
    const b = boxes[i];
    if (!b || !variantOk(colliders[i])) continue;
    if (b.max.y < footY + 0.05 || b.min.y > footY + EYE) continue;   // ниже пола / выше головы (верхние шкафы)
    if (x > b.min.x - clear && x < b.max.x + clear && z > b.min.z - clear && z < b.max.z + clear) return false;
  }
  if (clear > 0) {
    const ws = walls();
    for (const d of DIRS8) {
      probe.set(new THREE.Vector3(x, footY + 0.5, z), d); probe.far = clear;
      if (probe.intersectObjects(ws, false).length) return false;
    }
  }
  return true;
}
function placeIn(r) {
  const b = r.box, y = b.min.y + EYE;
  const down = new THREE.Raycaster();
  const onFloor = (x, z) => { down.set(new THREE.Vector3(x, y + 1, z), new THREE.Vector3(0, -1, 0)); return down.intersectObject(r.mesh, false).length > 0; };
  const c = r.box.getCenter(new THREE.Vector3());
  // перебираем сетку точек 20 см; из свободных берём самую далёкую от центра комнаты (у края → видно всю комнату)
  let best = null, bestD = -1;
  for (let x = b.min.x + 0.1; x < b.max.x; x += 0.2)
    for (let z = b.min.z + 0.1; z < b.max.z; z += 0.2) {
      // пол этой комнаты на CLEAR во все стороны (не в дверном проёме) и нет препятствий ближе CLEAR
      if (!onFloor(x, z) || !onFloor(x + CLEAR, z) || !onFloor(x - CLEAR, z) || !onFloor(x, z + CLEAR) || !onFloor(x, z - CLEAR)) continue;
      if (!isFree(x, z, b.min.y, CLEAR)) continue;
      const d = Math.hypot(x - c.x, z - c.z);
      if (d > bestD) { bestD = d; best = [x, z]; }
    }
  const [x, z] = best || [c.x, c.z];
  camera.position.set(x, y, z); eye = EYE;
  camera.lookAt(2 * c.x - x, y - 0.25, 2 * c.z - z);
}

function goToRoom(r) {
  if (mode !== 'walk') setMode('walk');
  placeIn(r);
  if (TOUCH) hidePanelOnPhone();
}

document.getElementById('m-orbit').onclick = () => setMode('orbit');
document.getElementById('m-top').onclick = () => setMode('top');
document.getElementById('m-walk').onclick = () => setMode('walk');
document.getElementById('l-lamps').onclick = () => setLight('lamps');
document.getElementById('l-windows').onclick = () => setLight('windows');
const exp = document.getElementById('exposure');                     // ползунок яркости (запоминается в браузере)
try { const v = localStorage.getItem(KEY + '.exposure2'); if (v) exp.value = v; } catch (e) {}
const applyExposure = () => { renderer.toneMappingExposure = +exp.value; invalidate(); try { localStorage.setItem(KEY + '.exposure2', exp.value); } catch (e) {} };
exp.addEventListener('input', applyExposure); applyExposure();
const landEl = document.getElementById('landscape');                 // галочка «Пейзаж» (запоминается в браузере)
landEl.checked = landscapeOn;
landEl.addEventListener('change', () => {
  landscapeOn = landEl.checked; updateLandscape();
  try { localStorage.setItem(KEY + '.landscape', landscapeOn ? '1' : '0'); } catch (e) {}
});
// список «Качество»
const qualityEl = document.getElementById('quality'), qualityNote = document.getElementById('quality-note');
function applyQuality(level) {
  qualityLevel = level; Q = QUALITY[level];
  renderer.setPixelRatio(Math.min(window.devicePixelRatio, Q.px));
  for (const R of reflectors) mirrorQuality(R);
  shadowQuality(); terrainQuality(); fineQuality();
  for (const L of [...indoor.children, ...skyLights]) L.visible = true;   // ближайшие (Q.lamps) выберет nearLights
  qualityNote.textContent = qualityChoice === 'auto' ? `Сейчас: ${Q.label.toLowerCase()}. Снизится само, если тормозит` : '';
  sceneChanged();
}
function setQuality(choice) {
  qualityChoice = choice; pace.length = 0;
  applyQuality(choice === 'auto' ? autoStart() : choice);
}
// «Ходить» на «Низком»: светят только ближайшие лампы и окна (их число постоянно — шейдеры не пересобираются)
function nearLights() {
  if (!Q.lamps) return;
  for (const list of [indoor.children, skyLights]) {
    const near = mode === 'walk' ? [...list].sort((a, b) => a.position.distanceToSquared(camera.position) - b.position.distanceToSquared(camera.position)).slice(0, Q.lamps) : list;
    for (const L of list) L.visible = near.includes(L);
  }
}
// «Авто»: пока камера движется, меряем время между кадрами; медленно — на уровень ниже. Сравниваем и с частотой самого экрана
// (промежутки без отрисовки): у экрана на 30 Гц или в режиме экономии энергии снижать качество бесполезно
const pace = [], idlePace = [];
const median = (a) => [...a].sort((x, y) => x - y)[a.length >> 1];
function watchPace(gap, drew) {                            // gap — мс с прошлого кадра экрана; drew — в прошлый раз рисовали
  if (qualityChoice !== 'auto' || gap > 250) return;       // > 250 мс — вкладку сворачивали или шла загрузка
  if (!drew) { idlePace.push(gap); if (idlePace.length > 60) idlePace.shift(); return; }
  pace.push(gap);
  if (pace.length < AUTO_FRAMES) return;
  const t = median(pace), base = idlePace.length > 20 ? median(idlePace) : 16.7; pace.length = 0;
  const next = AUTO_ORDER[AUTO_ORDER.indexOf(qualityLevel) + 1];
  if (!next || t < AUTO_SLOW || t < base * 1.4) return;
  try { localStorage.setItem(AUTO_KEY, JSON.stringify({ level: next, at: Date.now() })); } catch (e) {}
  applyQuality(next);
}
try { const v = localStorage.getItem(QUALITY_KEY); if (v === 'auto' || QUALITY[v]) qualityChoice = v; } catch (e) {}
renderer.domElement.addEventListener('webglcontextlost', () => {   // видеокарта не справилась с «Максимальным»: при следующем открытии — «Авто»
  if (Q.fine) try { localStorage.setItem(QUALITY_KEY, 'auto'); } catch (e) {}
});
if (!QUALITY.max) qualityEl.querySelector('[value=max]').remove();
qualityEl.value = qualityChoice;
qualityEl.addEventListener('change', () => {
  try { localStorage.setItem(QUALITY_KEY, qualityEl.value); localStorage.removeItem(AUTO_KEY); } catch (e) {}   // «Авто» выбрали заново — пробуем с начала
  setQuality(qualityEl.value); qualityEl.blur();           // иначе стрелки листали бы список, а не вели по комнате
});
setQuality(qualityChoice);
Object.assign(window.apt205, { renderer, setQuality, watchPace, quality: () => ({ choice: qualityChoice, level: qualityLevel }) });   // для отладки из консоли

renderer.domElement.addEventListener('click', () => { if (!TOUCH && mode === 'walk' && !walk.isLocked) walk.lock(); });
walk.addEventListener('lock', paintCross);
walk.addEventListener('unlock', () => { paintCross(); cross.classList.remove('act'); });
// мышь захвачена (режим «Ходить»): клик — дверь под прицелом (центр экрана)
document.addEventListener('mousedown', (e) => { if (walk.isLocked && e.button === 0) toggleDoorAt(0, 0); });
// остальное (обзор, сверху, телефон): короткое касание / клик без сдвига — дверь под пальцем / курсором
const tap = { id: null, x: 0, y: 0, t: 0 };
renderer.domElement.addEventListener('pointerdown', (e) => {
  if (photo || walk.isLocked || (mode === 'walk' && e.pointerType === 'mouse') || e.button !== 0) return;   // мышь в «Ходить» — захват
  tap.id = e.pointerId; tap.x = e.clientX; tap.y = e.clientY; tap.t = performance.now();
});
renderer.domElement.addEventListener('pointerup', (e) => {
  if (e.pointerId !== tap.id) return;
  tap.id = null;
  if (Math.hypot(e.clientX - tap.x, e.clientY - tap.y) > 8 || performance.now() - tap.t > 500) return;   // вращали / смотрели
  toggleDoorAt(e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1);
});
// подсказка: прицел / курсор над дверью (проверка ~8 раз в секунду)
let hoverT = 0, mouseNdc = null;
renderer.domElement.addEventListener('pointermove', (e) => {
  hoverDirty = true;
  mouseNdc = e.pointerType === 'mouse' ? [e.clientX / innerWidth * 2 - 1, -(e.clientY / innerHeight) * 2 + 1] : null;
});
renderer.domElement.addEventListener('pointerleave', () => { mouseNdc = null; hoverDirty = true; });
function updateHover() {
  if (!hoverDirty) return;
  const now = performance.now(); if (now - hoverT < 120) return; hoverT = now; hoverDirty = false;
  if (walk.isLocked) { cross.classList.toggle('act', !!doorAt(0, 0)); return; }
  renderer.domElement.style.cursor = (mode !== 'walk' && mouseNdc && doorAt(...mouseNdc)) ? 'pointer' : '';
}

// ── ходьба со столкновениями ───────────────────────────
const keys = {};
const typing = (e) => e.target.matches?.('input[type=text], input:not([type]), textarea, select');
// пробел в «Ходить» — только «вытянуться»: не нажимать кнопку в фокусе (иначе «Ходить» сработает ещё раз) и не листать
const ownSpace = (e) => e.code === 'Space' && mode === 'walk' && !typing(e);
addEventListener('keydown', (e) => { keys[e.code] = true; if (ownSpace(e)) e.preventDefault(); });
addEventListener('keyup', (e) => { keys[e.code] = false; if (ownSpace(e)) e.preventDefault(); });
addEventListener('blur', () => { for (const k in keys) keys[k] = false; });   // отпустили клавишу в другом окне

// ── высота глаз: Shift — присесть (0,7 м), пробел — вытянуться (2,5 м), отпустил — снова 1,7 м ──
let eye = EYE;                                   // текущая высота глаз над полом (плавно догоняет цель)
function stepEye(dt) {
  const target = keys.ShiftLeft || keys.ShiftRight ? EYE_LOW : keys.Space ? EYE_HIGH : EYE;
  if (eye === target) return;
  const foot = camera.position.y - eye;
  eye = target > eye ? Math.min(target, eye + EYE_RATE * dt) : Math.max(target, eye - EYE_RATE * dt);
  camera.position.y = foot + eye;
}
const ray = new THREE.Raycaster();

function blocked(from, dir, dist) {
  const foot = from.y - eye;
  for (const h of [0.3, 1.0, 1.5]) {           // проверяем на трёх высотах (пороги, подоконники)
    ray.set(new THREE.Vector3(from.x, foot + h, from.z), dir);
    ray.far = dist + RADIUS;
    for (const hit of ray.intersectObjects(colliders, false)) {
      if (!variantOk(hit.object)) continue;                        // другой вариант (галочка выключена)
      // если стоим внутри этого предмета (застряли) — он не держит, можно выйти
      const bb = obstacleBoxes()[colliders.indexOf(hit.object)];   // у стен bb = null → держат всегда
      if (bb && from.x > bb.min.x && from.x < bb.max.x && from.z > bb.min.z && from.z < bb.max.z) continue;
      return true;
    }
  }
  return false;
}

// ── сенсорное управление: джойстик (идти) + палец по экрану (смотреть) ──
const joyEl = document.getElementById('joy'), knob = joyEl.querySelector('.knob');
const joy = { id: null, f: 0, s: 0 };
function joyReset() { joy.id = null; joy.f = joy.s = 0; knob.style.transform = ''; }
function joyMove(e) {
  const r = joyEl.getBoundingClientRect(), R = r.width / 2;
  let dx = e.clientX - (r.left + R), dy = e.clientY - (r.top + R);
  const k = Math.hypot(dx, dy); if (k > R) { dx *= R / k; dy *= R / k; }
  knob.style.transform = `translate(${dx}px, ${dy}px)`;
  joy.s = dx / R; joy.f = -dy / R;
  if (Math.hypot(joy.s, joy.f) < 0.12) joy.s = joy.f = 0;                 // мёртвая зона
}
joyEl.addEventListener('pointerdown', (e) => { joy.id = e.pointerId; joyEl.setPointerCapture(e.pointerId); joyMove(e); e.preventDefault(); });
joyEl.addEventListener('pointermove', (e) => { if (e.pointerId === joy.id) joyMove(e); });
for (const ev of ['pointerup', 'pointercancel', 'lostpointercapture']) joyEl.addEventListener(ev, (e) => { if (e.pointerId === joy.id) joyReset(); });

const look = { id: null, x: 0, y: 0 };
const eul = new THREE.Euler(0, 0, 0, 'YXZ');
renderer.domElement.addEventListener('pointerdown', (e) => {
  if (mode !== 'walk' || walk.isLocked || e.pointerType === 'mouse' || look.id !== null) return;
  look.id = e.pointerId; look.x = e.clientX; look.y = e.clientY;
});
addEventListener('pointermove', (e) => {
  if (e.pointerId !== look.id) return;
  const dx = e.clientX - look.x, dy = e.clientY - look.y; look.x = e.clientX; look.y = e.clientY;
  eul.setFromQuaternion(camera.quaternion);
  eul.y -= dx * LOOK_SENS; eul.x = Math.max(-1.5, Math.min(1.5, eul.x - dy * LOOK_SENS));
  camera.quaternion.setFromEuler(eul);
});
for (const ev of ['pointerup', 'pointercancel']) addEventListener(ev, (e) => { if (e.pointerId === look.id) look.id = null; });

function stepWalk(dt) {
  const f = Math.max(-1, Math.min(1, (keys.KeyW || keys.ArrowUp ? 1 : 0) - (keys.KeyS || keys.ArrowDown ? 1 : 0) + joy.f));
  const s = Math.max(-1, Math.min(1, (keys.KeyD || keys.ArrowRight ? 1 : 0) - (keys.KeyA || keys.ArrowLeft ? 1 : 0) + joy.s));
  if (!f && !s) return;
  const fwd = new THREE.Vector3(); camera.getWorldDirection(fwd); fwd.y = 0; fwd.normalize();
  const right = new THREE.Vector3().crossVectors(fwd, camera.up).normalize();
  const mag = Math.min(1, Math.hypot(f, s));                              // джойстик — плавная скорость
  const move = fwd.multiplyScalar(f).add(right.multiplyScalar(s)).normalize().multiplyScalar(mag);
  const dist = SPEED * dt;
  for (const axis of [new THREE.Vector3(move.x, 0, 0), new THREE.Vector3(0, 0, move.z)]) {   // скольжение вдоль стен
    const len = axis.length(); if (len < 1e-4) continue;
    const d = axis.clone().normalize();
    if (!blocked(camera.position, d, dist * len)) camera.position.addScaledVector(d, dist * len);
  }
}

// ── размеры по прицелу (галочка «Размеры») ───────────────────────────────────
// «Ходить» — что под прицелом; «Обзор» и «Сверху» — что под мышью; на телефоне — что в середине экрана.
// dims.json (scripts/gen/export_dims.py): комнаты → грани стен с проёмами, мм. Навёл прицел на стену — длина, высота и
// цепочка по проёмам; на дверь или окно — их ширина, высота и расстояния до краёв стены. «≈» серым — не измерено.
// На мебель, технику, розетку — габариты и расстояния до стен и ближайших предметов (габариты — по видимым деталям модели).
// Рисуется плоским слоем поверх 3D: мебель не закрывает, числа всегда лицом к смотрящему и одного размера.
const sizesEl = document.getElementById('sizes');          // нет галочки на странице (кладовка) — нет и размеров
const sizes = { on: false, data: null, target: null, pinned: false, dirty: false, pickT: 0, seenT: 0, lines: null, side: null };
const sizesCanvas = document.createElement('canvas'), sctx = sizesCanvas.getContext('2d');
sizesCanvas.id = 'sizes-layer'; document.body.prepend(sizesCanvas);
const DIM_EXACT = '#1f5fd0', DIM_APPROX = '#6a737d';
const planV = (x, y, z) => new THREE.Vector3(x * MM, z * MM, -y * MM);                 // план (мм) → сцена (м)
function edgePt(e, s, z, t = 0) {                          // грань: вдоль s, высота z, от стены в комнату t
  const dx = (e.b[0] - e.a[0]) / e.len, dy = (e.b[1] - e.a[1]) / e.len;
  return planV(e.a[0] + dx * s - dy * t, e.a[1] + dy * s + dx * t, z);
}
function edgeST(e, x, y) {                                 // точка плана → [вдоль грани, внутрь комнаты]
  const dx = (e.b[0] - e.a[0]) / e.len, dy = (e.b[1] - e.a[1]) / e.len, px = x - e.a[0], py = y - e.a[1];
  return [px * dx + py * dy, py * dx - px * dy];
}
function inRoom(r, x, y) {
  let c = false;
  for (const { a, b } of r.edges) if ((a[1] > y) !== (b[1] > y) && x < (b[0] - a[0]) * (y - a[1]) / (b[1] - a[1]) + a[0]) c = !c;
  return c;
}
// ── предметы: коробки по видимым деталям. Дверцы берутся закрытыми, ручки и петли не считаются ──
const isItem = (u) => u.kind === 'furniture' || (u.kind || '').startsWith('builtin');
const itemInfo = (id) => sizes.data.items[id] || {};
const itemId = (u) => itemInfo(u.id).same_as || u.id;
// части одной вещи в наборе («Угол_Ножка_ПЛ» → «Угол»), дверцы и люки (они спереди)
const PART = /_(Ножка|Царга|Опора|Низ|Ламель|Подушка|Стойка|Рейка|Сиденье|Спинка|Перекладина)(_|$)/, FACE = /^(Двер|Фасад|Люк)/;
const touch = (a, b, g) => a.min.every((v, i) => v < b.max[i] + g && b.min[i] < a.max[i] + g);
function joinBoxes(list, gap) {                            // касающиеся коробки → одна вещь
  const out = [];
  for (let b of list) {
    b = { min: [...b.min], max: [...b.max] };
    for (let i = out.length - 1; i >= 0; i--) if (touch(out[i], b, gap)) {
      const o = out.splice(i, 1)[0];
      b = { min: b.min.map((v, k) => Math.min(v, o.min[k])), max: b.max.map((v, k) => Math.max(v, o.max[k])) };
      i = out.length;                                      // коробка выросла — проверить остальных ещё раз
    }
    out.push(b);
  }
  return out;
}
function allItems() {                                      // [{id, key, room, face, parts, min, max}] — план, мм
  if (!itemsStale && sizes.items) return sizes.items;
  const parts = new Map(), box = new THREE.Box3();
  modelRoot.traverse((m) => {
    if (!m.isMesh) return;
    const u = dataOf(m);
    if (!isItem(u) || u.kind === 'builtin_handle' || itemInfo(u.id).same_as) return;
    const name = u.part || '', info = itemInfo(u.id);
    if (info.body ? !info.body.includes(name) : /ручк|петл/i.test(name) && !info.with_handle) return;
    if (u.state_key ? u.state !== 'closed' || !variantOk({ userData: { ...u, state_key: null } }) : !variantOk(m)) return;
    if (groupOn.get(u.group || 'Прочее') === false) return;
    box.setFromObject(m, !!u.tilt);
    if (!parts.has(u.id)) parts.set(u.id, []);
    parts.get(u.id).push({ name, face: !!u.state_key || u.kind === 'builtin_front' || FACE.test(name), min: [box.min.x / MM, -box.max.z / MM, box.min.y / MM], max: [box.max.x / MM, -box.min.z / MM, box.max.y / MM] });
  });
  sizes.items = [];
  for (const [id, list] of parts) {
    const sets = new Map();                                // набор отдельных вещей: по имени детали, иначе — что касается друг друга
    for (const p of list) {
      const k = itemInfo(id).separate && PART.test(p.name) ? p.name.slice(0, p.name.search(PART)) : '';
      if (!sets.has(k)) sets.set(k, []);
      sets.get(k).push(p);
    }
    for (const [k, ps] of sets) for (const b of joinBoxes(ps, itemInfo(id).separate && !k ? 2 : 1e6)) {
      const c = b.min.map((v, i) => (v + b.max[i]) / 2), own = list.filter((p) => touch(p, b, 0)), fs = own.filter((p) => p.face);
      let face = null;                                     // лицо — где дверцы: сдвиг их середины от середины предмета
      if (fs.length) {
        const d = [0, 1].map((i) => (fs.reduce((a, p) => a + p.min[i] + p.max[i], 0) / fs.length / 2 - c[i]) / (b.max[i] - b.min[i]));
        const i = Math.abs(d[0]) > Math.abs(d[1]) ? 0 : 1;
        if (Math.abs(d[i]) > 0.3) face = i ? [0, Math.sign(d[i])] : [Math.sign(d[i]), 0];
      }
      sizes.items.push({ id, key: id + '@' + c.map((v) => Math.round(v / 20)).join(), room: sizes.data.rooms.find((r) => inRoom(r, c[0], c[1])), face, parts: own, ...b });
    }
  }
  itemsStale = false;
  return sizes.items;
}
function inFrame(e, b) {                                   // коробка плана → вдоль грани s, от стены t, высота z
  const p = edgeST(e, b.min[0], b.min[1]), q = edgeST(e, b.max[0], b.max[1]);
  return { s0: Math.min(p[0], q[0]), s1: Math.max(p[0], q[0]), t0: Math.min(p[1], q[1]), t1: Math.max(p[1], q[1]), z0: b.min[2], z1: b.max[2] };
}
const FRONT = { north: [0, 1], south: [0, -1], east: [1, 0], west: [-1, 0] };
function backEdge(it) {                                    // стена за спиной предмета: лицо известно — противоположная, иначе ближайшая
  const f = FRONT[itemInfo(it.id).front] || it.face;
  let best = null, bestD = Infinity;
  for (const e of it.room.edges) {
    const nx = -(e.b[1] - e.a[1]) / e.len, ny = (e.b[0] - e.a[0]) / e.len, b = inFrame(e, it);
    if (b.s1 < 5 || b.s0 > e.len - 5 || b.t1 < 0) continue;
    if (f && nx * f[0] + ny * f[1] < 0.9) continue;
    const d = Math.max(0, Math.floor(b.t0 / 60)) * 1e4 - (b.s1 - b.s0);   // одинаково близко (угол) — стена, вдоль которой предмет длиннее
    if (d < bestD) { bestD = d; best = e; }
  }
  return best;
}
const spanKnown = (a, ids) => sizes.data.measured_spans.some((p) => p.includes(a) && ids.some((i) => i !== a && p.includes(i)));
const over = (a0, a1, b0, b1) => Math.min(a1, b1) - Math.max(a0, b0) > 5;
// ближайшее к коробке b в сторону dir (+1 / −1) по оси ax ('s' вдоль стены, 't' от стены): {wall, item} — {d, exact, z}
function nearest(room, e, b, id, key, ax, dir) {
  const hang = ax === 's' && b.t0 < 60, t1 = hang ? Math.max(b.t1, 300) : b.t1, tin = Math.min(5, (b.t1 - b.t0) / 4);   // у стены — соседи на 300 от неё
  const gap = (c0, c1) => dir > 0 ? c0 - b[ax + '1'] : b[ax + '0'] - c1;
  let wall = null, item = null;
  for (const w of room.edges) {
    const [s0, tA] = edgeST(e, ...w.a), [s1, tB] = edgeST(e, ...w.b);
    const on = ax === 's' ? Math.abs(s1 - s0) < 1 && Math.min(tA, tB) < b.t1 - tin && Math.max(tA, tB) > b.t0 + tin
                          : Math.abs(tB - tA) < 1 && Math.min(s0, s1) < b.s1 - 5 && Math.max(s0, s1) > b.s0 + 5;
    const d = gap(ax === 's' ? s0 : tA, ax === 's' ? s0 : tA);
    if (on && d > -30 && (!wall || d < wall.d)) wall = { d: Math.max(0, d), exact: spanKnown(id, w.walls) };
  }
  const alone = b.t1 - b.t0 < 150 && hang;                // розетки в ряд: расстояние — от ряда до чужого предмета, не 5 мм до соседней
  for (const o of allItems()) for (const p of o.key === key || o.room !== room || itemInfo(o.id).passive || (alone && o.id === id) ? [] : o.parts) {
    const c = inFrame(e, p), d = gap(c[ax + '0'], c[ax + '1']);
    if (d < -5 || !over(b.z0, b.z1, c.z0, c.z1) || (ax === 's' ? !over(hang ? 0 : b.t0, t1, c.t0, c.t1) : !over(b.s0, b.s1, c.s0, c.s1))) continue;
    if (!item || d < item.d) item = { d: Math.max(0, d), exact: spanKnown(id, [o.id]), z: (Math.max(b.z0, c.z0) + Math.min(b.z1, c.z1)) / 2 };
  }
  if (hang) for (const q of e.openings) {                  // на этой же стене — до края двери или окна
    const d = gap(q.s0, q.s1);
    if (d < -5 || !over(b.z0, b.z1, q.z0, q.z1) || q.id === id) continue;
    if (!item || d < item.d) item = { d: Math.max(0, d), exact: spanKnown(id, [q.id]), z: (Math.max(b.z0, q.z0) + Math.min(b.z1, q.z1)) / 2 };
  }
  if (item && wall && item.d > wall.d) item = null;        // сосед за стеной
  return { wall, item };
}
// что под прицелом или мышью: {e: грань, o: проём | null, key: предмет | null}. В «Ходить» — только комната, где стоит
// смотрящий (в дверях — любая); в «Обзоре» и «Сверху» — любая, пол у стены тоже считается стеной (сверху она тонкая)
function sizesAt(nx, ny) {
  const here = mode === 'walk' && sizes.data.rooms.find((r) => inRoom(r, camera.position.x / MM, -camera.position.z / MM));
  const edges = (here ? [here] : sizes.data.rooms).flatMap((r) => r.edges);
  pickRay.setFromCamera(new THREE.Vector2(nx, ny), camera);
  for (const hit of pickRay.intersectObject(modelRoot, true)) {
    if (!hit.object.isMesh || !shown(hit.object)) continue;
    const u = dataOf(hit.object);
    const X = hit.point.x / MM, Y = -hit.point.z / MM;
    const own = edges.filter((e) => e.openings.some((q) => q.id === u.id));   // дверь видна из двух комнат — берём сторону смотрящего
    if (own.length) {
      const away = (e) => (edgeST(e, camera.position.x / MM, -camera.position.z / MM)[1] > 0 ? 0 : 1e4) + Math.abs(edgeST(e, X, Y)[1]);
      const e = own.sort((a, b) => away(a) - away(b))[0];
      return { e, o: e.openings.find((q) => q.id === u.id) };
    }
    if (isItem(u) && u.kind !== 'builtin_skirting') {
      const id = itemId(u), p = [hit.point.x / MM, -hit.point.z / MM, hit.point.y / MM];
      const far = (i) => Math.hypot(...p.map((v, k) => Math.max(0, i.min[k] - v, v - i.max[k])));
      const it = allItems().filter((i) => i.id === id).sort((a, b) => far(a) - far(b))[0];   // ручка, открытая дверца — их предмет
      if (!it || !it.room || (here && it.room !== here)) return null;
      const e = backEdge(it);
      return e && { e, o: null, key: it.key };
    }
    const wall = u.kind === 'wall' || u.kind === 'railing_glass';
    const floor = u.kind === 'floor' && mode !== 'walk';
    if (!wall && !floor && u.kind !== 'skirting') return null;
    let best = null, bestD = floor ? 700 : wall ? 400 : 40;              // стена: попали и в откос проёма (глубина до 350); плинтус — у самой стены
    for (const e of edges) {
      if (wall && !e.walls.includes(u.id)) continue;
      const [s, t] = edgeST(e, X, Y);
      if (floor && t < -5) continue;
      const d = Math.hypot(Math.max(0, -s, s - e.len), t);
      if (d < bestD) { bestD = d; best = { e, o: t < -5 ? e.openings.find((q) => s > q.s0 - 5 && s < q.s1 + 5) || null : null }; }
    }
    return best;
  }
  return null;
}
// куда на плоскости грани смотрит точка экрана: [вдоль, высота] в мм или null
function onEdgePlane(e, nx, ny, t = 0) {
  const d = new THREE.Vector3(nx, ny, 0.5).unproject(camera).sub(camera.position), c = camera.position;
  const [, t0] = edgeST(e, c.x / MM, -c.z / MM), [, t1] = edgeST(e, (c.x + d.x) / MM, -(c.z + d.z) / MM);
  const k = (t0 - t) / (t0 - t1);
  if (!(k > 0) || !isFinite(k)) return null;
  return [edgeST(e, (c.x + d.x * k) / MM, -(c.z + d.z * k) / MM)[0], (c.y + d.y * k) / MM];
}
function toScreen(v) { const p = v.clone().applyMatrix4(camera.projectionMatrix); return [(p.x + 1) / 2 * innerWidth, (1 - p.y) / 2 * innerHeight]; }
function screenSeg(A, B) {                                 // отрезок сцены → экран; часть за спиной отрезается
  const a = A.clone().applyMatrix4(camera.matrixWorldInverse), b = B.clone().applyMatrix4(camera.matrixWorldInverse), n = -0.06;
  if (a.z > n && b.z > n) return null;
  const cutA = a.z > n, cutB = b.z > n;
  if (cutA) a.lerp(b, (n - a.z) / (b.z - a.z)); else if (cutB) b.lerp(a, (n - b.z) / (a.z - b.z));
  return { p: toScreen(a), q: toScreen(b), cutA, cutB };
}
function clipToView([x0, y0], [x1, y1], box) {             // видимая часть отрезка — там место числу
  let t0 = 0, t1 = 1; const dx = x1 - x0, dy = y1 - y0;
  for (const [p, q] of [[-dx, x0 - box[0]], [dx, box[2] - x0], [-dy, y0 - box[1]], [dy, box[3] - y0]]) {
    if (p === 0) { if (q < 0) return null; continue; }
    const r = q / p; if (p < 0) t0 = Math.max(t0, r); else t1 = Math.min(t1, r);
  }
  return t0 < t1 ? [[x0 + dx * t0, y0 + dy * t0], [x0 + dx * t1, y0 + dy * t1]] : null;
}
function strokeHalo(path, color, w) {
  sctx.strokeStyle = 'rgba(255,255,255,.85)'; sctx.lineWidth = w + 3; sctx.stroke(path);
  sctx.strokeStyle = color; sctx.lineWidth = w; sctx.stroke(path);
}
// размерная линия A—B: засечки, стрелки, число посередине видимой части. labels — занятые места (числа не налезают друг на
// друга); сами числа рисуются в конце, поверх всех линий
function dimLine(A, B, mm, exact, labels, view) {
  if (mm < 1) return;
  const s = screenSeg(A, B); if (!s) return;
  const [p, q] = [s.p, s.q], L = Math.hypot(q[0] - p[0], q[1] - p[1]); if (L < 2) return;
  const ux = (q[0] - p[0]) / L, uy = (q[1] - p[1]) / L, color = exact ? DIM_EXACT : DIM_APPROX;
  const text = (exact ? '' : '≈ ') + Math.round(mm), tw = sctx.measureText(text).width + 12, th = 20;
  const need = Math.abs(ux) * tw + Math.abs(uy) * th, tight = L < need + 20;   // число и стрелки не помещаются
  const path = new Path2D(); path.moveTo(...p); path.lineTo(...q);
  for (const [pt, cut, k] of [[p, s.cutA, 1], [q, s.cutB, -1]]) {
    if (cut) continue;
    path.moveTo(pt[0] - uy * 7, pt[1] + ux * 7); path.lineTo(pt[0] + uy * 7, pt[1] - ux * 7);          // засечка
    const d = L < 24 ? -k : k;                                                     // очень узко — стрелки снаружи
    for (const w of [1, -1]) { path.moveTo(...pt); path.lineTo(pt[0] + d * ux * 9 - w * uy * 4, pt[1] + d * uy * 9 + w * ux * 4); }
    if (d !== k) { path.moveTo(...pt); path.lineTo(pt[0] + d * ux * 16, pt[1] + d * uy * 16); }
  }
  strokeHalo(path, color, 1.6);
  const vis = clipToView(p, q, view); if (!vis) return;
  const cx = (vis[0][0] + vis[1][0]) / 2, cy = (vis[0][1] + vis[1][1]) / 2;
  const nx = Math.abs(ux) > Math.abs(uy) ? 0 : 1, ny = 1 - nx, step = nx ? tw / 2 + 12 : 21;   // сдвиг числа в сторону от линии
  for (const k of tight ? [1, -1, 2, -2, 3] : [0, 1, -1, 2, -2, 3]) {
    const x = cx + nx * k * step, y = cy + ny * k * step, r = [x - tw / 2, y - th / 2, x + tw / 2, y + th / 2];
    if (labels.some((b) => r[0] < b[2] && r[2] > b[0] && r[1] < b[3] && r[3] > b[1])) continue;
    r.draw = () => {
      sctx.fillStyle = 'rgba(255,255,255,.94)'; sctx.beginPath(); sctx.roundRect(r[0], r[1], tw, th, 5); sctx.fill();
      sctx.strokeStyle = color; sctx.lineWidth = 1; sctx.stroke();
      sctx.fillStyle = exact ? '#1f2328' : DIM_APPROX; sctx.fillText(text, x, y + 0.5);
    };
    labels.push(r);
    return;
  }
}
// место вертикальной линии: из кандидатов — видимый, ближе к краю экрана; выбранный держится, пока виден
function pickSide(e, cand, z) {
  const ndcX = (s) => { const v = edgePt(e, s, z).applyMatrix4(camera.matrixWorldInverse); return v.z > -0.06 ? 9 : v.applyMatrix4(camera.projectionMatrix).x; };
  const ok = cand.filter((s) => Math.abs(ndcX(s)) < 0.85);
  if (ok.includes(sizes.side)) return sizes.side;
  return sizes.side = ok.sort((a, b) => Math.abs(ndcX(b)) - Math.abs(ndcX(a)))[0] ?? null;
}
// габариты предмета и расстояния вокруг него
function drawItem(it, e, labels, view) {
  const b = inFrame(e, it), info = itemInfo(it.id), cs = edgeST(e, camera.position.x / MM, -camera.position.z / MM);
  const line = (p, q, mm, exact) => dimLine(edgePt(e, p[0], p[2], p[1]), edgePt(e, q[0], q[2], q[1]), mm, exact, labels, view);
  const w = b.s1 - b.s0, h = b.z1 - b.z0, d = b.t1 - b.t0, near = (q) => nearest(it.room, e, b, it.id, it.key, ...q);
  const thin = d < 150 && b.t0 < 30;                       // розетка, выключатель, щит, телевизор: глубина и проход не нужны
  const side = cs[0] < (b.s0 + b.s1) / 2 ? -1 : 1;         // с какого бока стоит смотрящий
  const sNear = side < 0 ? b.s0 : b.s1, sFar = side < 0 ? b.s1 : b.s0, floor = e.z0;
  // верх предмета выше кадра — линии ширины и глубины опускаются в поле зрения
  const flat = mode === 'top', away = mode === 'walk' ? 0 : spread(e, (b.s0 + b.s1) / 2, b.z1);   // сверху высота не видна
  const top = mode !== 'walk' ? b.z1 + 40 : Math.max(b.z0 + Math.min(40, h / 3), Math.min(b.z1 + 40, onEdgePlane(e, 0, 0.8, b.t1)?.[1] ?? 1e9));
  line([b.s0, b.t1, top], [b.s1, b.t1, top], w, info.width_exact);
  // высота — у дальнего бока; он за краем экрана (телефон) — у ближнего или посередине
  const inView = (q) => { const g = screenSeg(edgePt(e, q, b.z0, b.t1), edgePt(e, q, b.z1, b.t1)); return g && clipToView(g.p, g.q, view); };
  const sh = [sFar - side * 40, sNear + side * 40, (b.s0 + b.s1) / 2].find(inView) ?? sFar - side * 40;
  if (!flat) line([sh, b.t1, b.z0], [sh, b.t1, b.z1], h, info.height_exact);
  if (!flat && b.z0 - floor > 20) line([sh, b.t1, floor], [sh, b.t1, b.z0], b.z0 - floor, info.floor_exact);
  const inside = allItems().some((o) => {                  // стоит в шкафу, врезан в столешницу — расстояния до стен ни к чему
    if (o.id === it.id || itemInfo(o.id).passive) return false;
    const c = inFrame(e, o); return c.s0 < b.s0 + 5 && c.s1 > b.s1 - 5 && c.t0 < b.t0 + 5 && c.t1 > b.t1 - 5 && c.z0 < b.z0 + 5 && c.z1 > (b.z0 + b.z1) / 2;
  });
  if (!thin) line([sNear, b.t0, top], [sNear, b.t1, top], d, info.depth_exact);
  if (inside) return;
  if (!thin) {
    const back = near(['t', -1]), bd = back.item && back.item.d >= 1 ? back.item : back.wall;
    if (bd) line([sNear, b.t0 - bd.d, top], [sNear, b.t0, top], bd.d, bd.exact);
    const fr = near(['t', 1]), fd = fr.item || fr.wall, z = Math.max(floor + 40, fr.item ? fr.item.z : (b.z0 + b.z1) / 2), s = (b.s0 + b.s1) / 2;
    if (fd) line([s, b.t1, z], [s, b.t1 + fd.d, z], fd.d, fd.exact);
  }
  for (const dir of [-1, 1]) {
    const { wall, item } = near(['s', dir]), s = dir < 0 ? b.s0 : b.s1, step = Math.max(60, h * 0.15);
    const has = item && item.d >= 1 && (!wall || wall.d - item.d >= 1), z = has ? item.z : (b.z0 + b.z1) / 2;
    if (has) line([s, b.t1, z], [s + dir * item.d, b.t1, z], item.d, item.exact);
    if (wall && !(thin && item)) { const zw = has ? z - step : z, tw = has ? b.t1 - away : b.t1; line([s, tw, zw], [s + dir * wall.d, tw, zw], wall.d, wall.exact); }
  }
}
// «Обзор», «Сверху»: линии разводятся не по высоте, а от стены в комнату — на столько мм, чтобы между ними было ~26 пикселей
function spread(e, s, z) {
  const g = screenSeg(edgePt(e, s, z, 0), edgePt(e, s, z, 1000));
  const px = g ? Math.hypot(g.q[0] - g.p[0], g.q[1] - g.p[1]) : 0;
  return Math.max(120, Math.min(600, 26000 / Math.max(px, 1)));
}
function itemNow(t) {                                      // предмет цели сейчас; сдвинулся или сменил размер (стол раздвинули) — ближайший с тем же id
  const [id, at] = t.key.split('@'), c = at.split(',').map(Number), all = allItems();
  let it = all.find((i) => i.key === t.key);
  if (it) return it;
  const far = (i) => Math.hypot(...c.map((v, k) => (i.min[k] + i.max[k]) / 40 - v));
  it = all.filter((i) => i.id === id && i.room).sort((a, b) => far(a) - far(b))[0];
  const e = it && backEdge(it);
  if (!e) return null;
  t.key = it.key; t.e = e;
  return it;
}
function drawSizes() {
  const W = innerWidth, H = innerHeight, dpr = Math.min(devicePixelRatio, 2);
  if (sizesCanvas.width !== Math.round(W * dpr) || sizesCanvas.height !== Math.round(H * dpr)) { sizesCanvas.width = Math.round(W * dpr); sizesCanvas.height = Math.round(H * dpr); }
  sctx.setTransform(dpr, 0, 0, dpr, 0, 0); sctx.clearRect(0, 0, W, H);
  const t = sizes.target; if (!sizes.on || !t) return;
  sctx.font = '600 13px -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif'; sctx.textAlign = 'center'; sctx.textBaseline = 'middle';
  sctx.lineCap = 'round';
  const { e, o } = t, labels = [], ui = document.getElementById('ui');
  const view = [W > 640 && !ui.classList.contains('hidden') ? ui.getBoundingClientRect().right + 20 : 20, 20, W - 20, H - 20];
  if (t.key) {
    const it = itemNow(t);
    if (it) drawItem(it, t.e, labels, view);
    finishSizes(labels, W); return;
  }
  // линии — под потолком, над проёмами; потолка не видно (стоим близко, смотрим вниз) — опускаются в поле зрения
  const mid = mode === 'walk' ? onEdgePlane(e, 0, 0) : null, off = mode === 'walk' ? 0 : spread(e, e.len / 2, e.z1);
  if (off) sizes.lines = { total: e.z1, chain: e.z1 };
  else if (!sizes.lines || (mid && mid[0] > -500 && mid[0] < e.len + 500)) {
    const hi = onEdgePlane(e, 0, 0.8)?.[1] ?? 1e9, lo = onEdgePlane(e, 0, 0.62)?.[1] ?? 1e9;
    const total = Math.max(e.z0 + 250, Math.min(e.z1 - 90, hi));
    sizes.lines = { total, chain: Math.max(e.z0 + 120, Math.min(e.z1 - 230, lo, total - 60)) };
  }
  const { total, chain } = sizes.lines, H2 = (s0, s1, z, exact, k = 0.8) => dimLine(edgePt(e, s0, z, off * k), edgePt(e, s1, z, off * k), s1 - s0, exact, labels, view);
  const V = (s, z0, z1, exact) => mode !== 'top' && dimLine(edgePt(e, s, z0), edgePt(e, s, z1), z1 - z0, exact, labels, view);
  const up = new Path2D();                                 // выноски от углов проёма к цепочке
  for (const q of o ? [o] : e.openings) for (const s of [q.s0, q.s1]) {
    const g = chain > q.z1 ? screenSeg(edgePt(e, s, q.z1), edgePt(e, s, chain, off * 0.8)) : chain < q.z0 ? screenSeg(edgePt(e, s, q.z0), edgePt(e, s, chain)) : null;
    if (g) { up.moveTo(...g.p); up.lineTo(...g.q); }
  }
  strokeHalo(up, 'rgba(106,115,125,.8)', 1);
  if (o) {                                                 // дверь / окно
    H2(o.s0, o.s1, chain, o.width_exact); H2(0, o.s0, chain, o.before_exact); H2(o.s1, e.len, chain, o.after_exact);
    const w = o.s1 - o.s0, s = pickSide(e, [o.s0 + w * 0.12, o.s1 - w * 0.12, o.s0 + w / 2], (o.z0 + o.z1) / 2) ?? o.s0 + w / 2;
    V(s, o.z0, o.z1, o.height_exact);
    if (o.z0 - e.z0 > 20) V(s, e.z0, o.z0, o.sill_exact);  // окно: низ от пола
    const room = sizes.data.rooms.find((r) => r.edges.includes(e)), box = { s0: o.s0, s1: o.s1, t0: 0, t1: 200, z0: o.z0, z1: o.z1 };
    for (const dir of [-1, 1]) {                           // до ближайшего предмета у этой стены — на его высоте, ниже цепочки
      const { wall, item } = nearest(room, e, box, o.id, null, 's', dir);
      if (!item || item.d < 1 || !wall || wall.d - item.d < 1) continue;
      const x = dir < 0 ? o.s0 : o.s1, z = Math.min(item.z, chain - 130);
      H2(Math.min(x, x + dir * item.d), Math.max(x, x + dir * item.d), z, item.exact, 1.9);
    }
  } else {                                                 // стена
    H2(0, e.len, total, e.exact, 1.9);
    let x = 0;
    e.openings.forEach((q, i) => { H2(x, q.s0, chain, !i && q.before_exact); H2(q.s0, q.s1, chain, q.width_exact); x = q.s1; });
    if (e.openings.length) H2(x, e.len, chain, e.openings.at(-1).after_exact);
    const free = (s) => s > 30 && s < e.len - 30 && !e.openings.some((q) => s > q.s0 - 20 && s < q.s1 + 20);
    const cand = [150, e.len - 150, ...e.openings.flatMap((q) => [q.s0 - 120, q.s1 + 120])].filter(free);
    let s = pickSide(e, cand, 1400);
    if (s === null) s = Math.max(30, Math.min(e.len - 30, onEdgePlane(e, -0.6, 0)?.[0] ?? e.len / 2));   // края не видны — слева в кадре
    V(s, e.z0, e.z1, e.height_exact);
  }
  finishSizes(labels, W);
}
function finishSizes(labels, W) {                          // числа — поверх всех линий
  for (const r of labels) r.draw();
  if (sizes.pinned) {
    const text = TOUCH ? 'Размеры закреплены' : 'Размеры закреплены · R — снять', w = sctx.measureText(text).width + 24;
    sctx.fillStyle = 'rgba(31,35,40,.82)'; sctx.beginPath(); sctx.roundRect(W / 2 - w / 2, 14, w, 28, 8); sctx.fill();
    sctx.fillStyle = '#fff'; sctx.fillText(text, W / 2, 28.5);
  }
}
function setSizesTarget(t) {
  if (t?.e === sizes.target?.e && t?.o === sizes.target?.o && t?.key === sizes.target?.key) return;
  sizes.target = t; sizes.lines = sizes.side = null; sizes.dirty = true;
  paintPin();
}
const pinEl = document.getElementById('sizes-pin');        // телефон: кнопка вместо клавиши R
function paintPin() {
  if (!pinEl) return;
  pinEl.style.display = TOUCH && sizes.on && (sizes.pinned || sizes.target) ? 'block' : 'none';
  pinEl.textContent = sizes.pinned ? 'Снять размеры' : 'Закрепить размеры';
}
function togglePin() {
  if (!sizes.on || !(sizes.pinned || sizes.target)) return;
  sizes.pinned = !sizes.pinned; sizes.pick = sizes.dirty = true; paintPin();
}
// прицел: мышь захвачена — всегда; с «Размерами» — и без захвата в «Ходить», на телефоне — в любом режиме
function paintCross() { cross.style.display = walk.isLocked || sizes.on && (TOUCH || mode === 'walk') ? 'block' : 'none'; }
function updateSizes(changed) {                            // из цикла: прицел проверяется ~8 раз в секунду, рисуется вместе с кадром
  const aim = TOUCH || mode === 'walk' ? CENTER : mouseNdc;
  if (changed) sizes.pick = sizes.dirty = true;
  if (aim !== sizes.aim) { sizes.aim = aim; sizes.pick = true; }
  if (sizes.on && sizes.data && modelRoot && !sizes.pinned && !(sizes.drag && !TOUCH)) {   // мышь крутит модель — цель не меняется
    const now = performance.now();
    if (sizes.pick && now - sizes.pickT > 120) {
      sizes.pickT = now; sizes.pick = false;
      sizes.found = aim ? sizesAt(...aim) : null;
      if (sizes.found) { sizes.seenT = now; setSizesTarget(sizes.found); }
    }
    if (!sizes.found && sizes.target && now - sizes.seenT > 300) setSizesTarget(null);   // короткий промах — не мигать
  }
  if (sizes.dirty) { sizes.dirty = false; drawSizes(); }
}
const CENTER = [0, 0];
orbit.addEventListener('start', () => { sizes.drag = true; });
orbit.addEventListener('end', () => { sizes.drag = false; sizes.pick = true; });
function resetSizes() { sizes.pinned = false; sizes.found = null; setSizesTarget(null); sizes.pick = sizes.dirty = true; paintPin(); paintCross(); }
function setSizes(on) {
  sizes.on = on; resetSizes();
  if (on && !sizes.data) fetch('dims.json?v=' + Date.now()).then((r) => { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then((j) => { sizes.data = j; sizes.pick = true; }).catch((err) => console.warn('dims.json', err));
}
Object.assign(window.apt205, { sizes, allItems, backEdge, inFrame, nearest });   // для отладки из консоли
if (sizesEl) {
  try { sizesEl.checked = localStorage.getItem(KEY + '.sizes') === '1'; } catch (e) {}
  sizesEl.addEventListener('change', () => { setSizes(sizesEl.checked); try { localStorage.setItem(KEY + '.sizes', sizesEl.checked ? '1' : '0'); } catch (e) {} });
  addEventListener('keydown', (e) => {                     // R — закрепить / снять
    if (!photo && e.code === 'KeyR' && !e.repeat && !e.metaKey && !e.ctrlKey && !e.altKey && !typing(e)) togglePin();
  });
  pinEl?.addEventListener('click', togglePin);
  const note = document.getElementById('sizes-note');
  if (note && TOUCH) note.textContent = 'Наведи прицел в середине экрана. Закрепить и снять — кнопкой внизу';
  setSizes(sizesEl.checked);
}

// квартира глазами камеры cam — на экран или в текущую картинку
function drawView(cam) {
  if (!landscapeShown) { renderer.render(scene, cam); return; }
  farCam.copy(cam); farCam.near = 1; farCam.far = 70000; farCam.updateProjectionMatrix();   // сначала улица своей камерой (до 70 км), потом квартира поверх
  const bg = scene.background; scene.background = null;    // фон-цвет квартиры стёр бы улицу
  renderer.autoClear = false; renderer.clear();
  renderer.render(outdoor, farCam);
  renderer.clearDepth();
  renderer.render(scene, cam);
  renderer.autoClear = true; scene.background = bg;
}

// ── «Фото»: неподвижный кадр досчитывается с настоящим светом (photo.js загружается только по кнопке) ──
// Силы света подобраны по скриншотам так, чтобы при яркости 1 белые стены были близки к обычному кадру.
const PHOTO = {                                            // lamp — лампочка, кд; sky — небо; sun — солнце; see — улица в окне; out — балкон относительно комнаты
  lampColor: new THREE.Color(0xfff8f0), strip: 1,
  lamps: { lamp: 8, sky: 2, sun: 0, see: 1, out: 1 }, windows: { lamp: 0, sky: 60, sun: 7, see: 1.2, out: 0.1 },   // «Ходить»
  lampsTop: { lamp: 3, sky: 1.6, sun: 0, see: 1, out: 1 }, windowsTop: { lamp: 0, sky: 1.6, sun: 1.3, see: 1, out: 1 },   // «Обзор» и «Сверху»: крыши нет, небо светит в комнаты
};
const photoEl = (id) => document.getElementById('photo-' + id);
let photo = null, photoText = '';
const canPhoto = !!photoEl('on') && !TOUCH && gpuLevel() === 'high'
  && ['EXT_color_buffer_float', 'EXT_float_blend', 'OES_texture_float_linear'].every((n) => renderer.getContext().getExtension(n));
function photoInfo() {                                     // что и при каком свете снимаем: то, что видно сейчас
  const meshes = [], mirrors = new Set(reflectors.map((R) => R.ref)), ghosts = new Set(), win = lightMode === 'windows';
  scene.updateMatrixWorld();
  const take = (o) => o.isMesh && o.geometry.attributes.position && o.material && o.material.visible !== false && o.material.colorWrite !== false;
  scene.traverseVisible((o) => { if (take(o)) meshes.push(o); });
  for (const o of groups.get('Потолок') || []) if (!o.visible && take(o) && variantOk(o)) { ghosts.add(o); meshes.push(o); }   // «Обзор»: потолок скрыт, но солнце держит
  const K = PHOTO[(win ? 'windows' : 'lamps') + (ghosts.size ? 'Top' : '')];
  const box = new THREE.Box3(), lamps = [], strips = [], rgb = (c) => new THREE.Vector3(c.r, c.g, c.b);
  if (!win) {
    for (const o of meshes) if (/lamp_bulb/i.test(o.material.name) && /Колба/i.test(o.name)) {
      const s = box.setFromObject(o).getSize(new THREE.Vector3());
      lamps.push({ at: box.getCenter(new THREE.Vector3()), radius: s.y / 2, power: rgb(PHOTO.lampColor).multiplyScalar(K.lamp) });
    }
    for (const L of indoor.children) {                     // комната без своей лампочки — условная лампа, как в обычном кадре
      const r = roomAt(L.position);
      if (!lamps.some((l) => roomAt(l.at) === r)) lamps.push({ at: L.position.clone(), radius: 0.06, power: rgb(PHOTO.lampColor).multiplyScalar(K.lamp) });
    }
  }
  for (const [o, L] of stripLights) {
    if (!shown(o)) continue;
    if (L.isPointLight) { lamps.push({ at: L.position.clone(), radius: 0.05, power: rgb(PHOTO.lampColor).multiplyScalar(K.lamp) }); continue; }
    L.updateMatrixWorld();
    const e = L.matrixWorld.elements;                      // светит вдоль −z: полуоси в таком порядке, чтобы их произведение смотрело туда же
    strips.push({ at: L.position.clone(), u: new THREE.Vector3(e[4], e[5], e[6]).multiplyScalar(L.height / 2), v: new THREE.Vector3(e[0], e[1], e[2]).multiplyScalar(L.width / 2),
      glow: rgb(L.color).multiplyScalar(STRIP_IN * PHOTO.strip) });
  }
  const portals = skyLights.map((L) => {
    L.updateMatrixWorld(); const e = L.matrixWorld.elements;
    return { at: L.position.clone(), u: new THREE.Vector3(e[0], e[1], e[2]).multiplyScalar(L.width / 2), v: new THREE.Vector3(e[4], e[5], e[6]).multiplyScalar(L.height / 2),
      n: new THREE.Vector3(-e[8], -e[9], -e[10]) };
  });
  return { renderer, camera, meshes, mirrors, ghosts, lamps, strips, portals, background: scene.background,
    sun: win && sunIn.intensity > 0 ? { dir: sunInDir.clone(), power: rgb(sunIn.color).multiplyScalar(sunIn.intensity * K.sun) } : null,
    skyK: K.sky * (win ? skyK : 1), seeK: K.see, auto: ghosts.size ? null : win ? [0.1, 3] : [0.4, 2], outDim: K.out, balconies: rooms.filter((r) => r.outdoor).map((r) => new THREE.Vector4(r.box.min.x, r.box.min.z, r.box.max.x, r.box.max.z)),
    bulbsOff: win,
    drawOutdoor: landscapeShown ? (cam) => {
      farCam.copy(cam); farCam.near = 1; farCam.far = 70000; farCam.updateProjectionMatrix(); farCam.matrixWorld.copy(cam.matrixWorld);
      const a = renderer.autoClear; renderer.autoClear = false; renderer.render(outdoor, farCam); renderer.autoClear = a;
    } : null };
}
function photoSay(t) { if (t !== photoText) photoEl('state').textContent = photoText = t; }
async function photoOn() {
  if (photo || !canPhoto || !modelRoot) return;
  if (walk.isLocked) walk.unlock();
  for (const k in keys) keys[k] = false;
  const job = photo = { shot: null };                      // с этого места обычный цикл стоит
  document.body.classList.add('photo'); photoEl('save').disabled = true; photoEl('line').style.width = '0';
  photoEl('exposure').value = exp.value; photoSay('Готовлю сцену…');
  try {
    const { Photo } = await import('./photo.js' + new URL(import.meta.url).search);
    await new Promise((r) => setTimeout(r, 30));           // надпись успеет появиться
    if (photo !== job) return;
    job.shot = new Photo(photoInfo());
    await job.shot.start();
    if (photo === job) photoSay('Считаю свет…');
  } catch (e) {
    console.warn('photo', e);
    if (photo === job) { photoOff(); hint.textContent = 'Режим «Фото» не запустился на этом устройстве'; }
  }
}
function photoOff() {
  if (!photo) return;
  const { shot } = photo; photo = null;
  if (shot) shot.dispose();
  document.body.classList.remove('photo');
  renderer.toneMappingExposure = +exp.value;
  clock.getDelta(); invalidate();
}
function photoTick(now) {
  const { shot } = photo;
  if (!shot || !shot.ready) return;
  shot.step(now);
  const p = shot.progress; photoEl('line').style.width = p * 100 + '%';
  if (shot.passes > 0) photoEl('save').disabled = false;
  if (shot.finished) { photoSay(`Готово за ${photoTime(shot.took)}`); return; }
  const sec = (now - shot.startedAt) / 1000;
  photoSay(`Считаю свет: ${Math.floor(p * 100)} %` + (p > 0.02 && sec > 2 ? ` · ещё ≈ ${photoTime(Math.ceil(sec * (1 - p) / p / 5) * 5)}` : ''));
}
const photoTime = (s) => s < 60 ? `${Math.max(1, Math.round(s))} с` : `${Math.floor(s / 60)} мин ${Math.round(s % 60)} с`;
function photoSave() {
  if (!photo?.shot?.passes) return;
  photo.shot.show();                                       // картинку экрана браузер хранит только до конца этого же действия
  const d = new Date(), two = (n) => String(n).padStart(2, '0');
  const name = `${KEY}_foto_${d.getFullYear()}-${two(d.getMonth() + 1)}-${two(d.getDate())}_${two(d.getHours())}-${two(d.getMinutes())}-${two(d.getSeconds())}.png`;
  renderer.domElement.toBlob((b) => {
    if (!b) return;
    const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = name; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 10000);
  }, 'image/png');
}
if (!canPhoto) photoEl('on')?.remove();                    // телефон, слабая или неподходящая видеокарта
else {
  photoEl('on').addEventListener('click', () => { photoEl('on').blur(); photoOn(); });
  photoEl('off').addEventListener('click', photoOff);
  photoEl('save').addEventListener('click', photoSave);
  photoEl('exposure').addEventListener('input', () => { renderer.toneMappingExposure = +photoEl('exposure').value; photo?.shot?.show(); });
  addEventListener('keydown', (e) => {
    if (e.repeat || e.metaKey || e.ctrlKey || e.altKey || typing(e)) return;
    if (photo && e.code === 'Escape') photoOff();
    else if (e.code === 'KeyF') { if (photo) photoOff(); else photoOn(); }
  });
  renderer.domElement.addEventListener('webglcontextlost', () => { if (photo) { photoOff(); hint.textContent = 'Видеокарта не справилась с «Фото»'; } });
}

// ── цикл ───────────────────────────────────────────────
const clock = new THREE.Clock();
const lastView = new THREE.Matrix4(), lastProj = new THREE.Matrix4();
let tickAt = 0, frameAt = 0, drew = false;                 // прошлый кадр экрана, прошлый обработанный, рисовали ли в нём
function tick(now) {
  if (photo) { photoTick(now); return; }                   // «Фото»: камера стоит, обычные кадры не рисуются
  const cap = qualityChoice === 'auto' ? Math.min(Q.fps || AUTO_FPS, AUTO_FPS) : Q.fps;
  if (cap && now - frameAt < 1000 / cap - 3) { if (!drew) watchPace(now - tickAt, false); tickAt = now; return; }   // рано: кадр пропускаем
  watchPace(drew ? now - frameAt : now - tickAt, drew);
  tickAt = frameAt = now; drew = false;
  const dt = Math.min(clock.getDelta(), 0.05);
  if (mode === 'walk' && (walk.isLocked || TOUCH)) { stepEye(dt); stepWalk(dt); }
  if (orbit.enabled) orbit.update();
  camera.updateMatrixWorld();
  const moved = !camera.matrixWorld.equals(lastView) || !camera.projectionMatrix.equals(lastProj);
  if (moved) { lastView.copy(camera.matrixWorld); lastProj.copy(camera.projectionMatrix); hoverDirty = true; viewDirty = true; }
  saveViewSoon();
  updateHover();
  updateSizes(moved || needsRender);
  if (Q.fine) probeStep();
  if (!moved && !needsRender) return;                      // ничего не изменилось — прошлый кадр остаётся на экране
  needsRender = false; drew = true;
  nearLights();
  updateMirrorSight();
  frameNo++;
  if (Q.fine) renderFine(); else drawView(camera);
}
renderer.setAnimationLoop(tick);
Object.assign(window.apt205, { tick, photoOn, photoOff, photo: () => photo, PHOTO, fineParts: () => ({ fine, aoMat, blurMat, outMat, indoor }) });                                // для отладки: один кадр без ожидания экрана
// ── режим и вид запоминаются в браузере: при следующем открытии — там же, где ушли ──
// apt205.view = {mode, p: [x,y,z], q: [x,y,z,w] (Ходить) | t: [x,y,z] (цель обзора)}; в «Ходить» y — уровень глаз стоя (без приседания)
const VIEW_KEY = KEY + '.view';
let viewReady = false, viewDirty = false, viewSavedAt = 0;
function loadView() {
  try {
    const v = JSON.parse(localStorage.getItem(VIEW_KEY));
    return v && ['orbit', 'top', 'walk'].includes(v.mode) && v.p?.length === 3 ? v : null;
  } catch (e) { return null; }
}
function restoreView(v) {
  camera.position.fromArray(v.p);
  if (v.mode === 'walk') { if (v.q?.length === 4) camera.quaternion.fromArray(v.q); eye = EYE; }
  else { if (v.t?.length === 3) orbit.target.fromArray(v.t); camera.lookAt(orbit.target); orbit.update(); }
}
function saveView() {
  viewDirty = false; viewSavedAt = performance.now();
  const v = { mode, p: camera.position.toArray().map((x) => +x.toFixed(3)) };
  if (mode === 'walk') { v.p[1] = +(camera.position.y - eye + EYE).toFixed(3); v.q = camera.quaternion.toArray().map((x) => +x.toFixed(4)); }
  else v.t = orbit.target.toArray().map((x) => +x.toFixed(3));
  try { localStorage.setItem(VIEW_KEY, JSON.stringify(v)); } catch (e) {}
}
function saveViewSoon() { if (viewReady && viewDirty && performance.now() - viewSavedAt > 500) saveView(); }   // не чаще 2 раз в секунду
addEventListener('pagehide', () => { if (viewReady) saveView(); });

// в режимах обзора сдвигаем картинку вправо, чтобы модель не пряталась под панелью
function frame() {
  const W = window.innerWidth, H = window.innerHeight;
  camera.aspect = W / H;
  if (mode !== 'walk' && W > 640) camera.setViewOffset(W, H, -135, 0, W, H); else camera.clearViewOffset();
  camera.updateProjectionMatrix();
  renderer.setSize(W, H);
  if (Q.fine) { for (const R of reflectors) mirrorQuality(R); fineSize(); }
  invalidate();
}
addEventListener('resize', () => { if (photo) photoOff(); frame(); });
