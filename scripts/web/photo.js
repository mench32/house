// Режим «Фото»: неподвижный кадр досчитывается лучами с настоящим светом — отскоки от стен, мягкие тени, точные отражения.
// Загружается из viewer.js только по кнопке. Сцена — те же детали, что видны сейчас; источники — лампочки, подсветка, небо в окнах, солнце.
//   1. collect — видимые детали складываются в одну сетку, строится дерево поиска (three-mesh-bvh);
//   2. traceMat — по одному лучу на точку за проход, полосами (видеокарта не зависает); проходы складываются в accum;
//   3. denoise — шум убирается по цвету, наклону и расстоянию поверхностей; чем больше проходов, тем слабее.
import * as THREE from 'three';
import { MeshBVH, SAH } from 'three-mesh-bvh';

const PASSES = 300, PASSES_MIN = 48, LIMIT_S = 90;          // проходов на готовый кадр; на медленной видеокарте — сколько успеет за LIMIT_S секунд, но не меньше PASSES_MIN
const MAX_PIXELS = 5.5e6;                                  // больше точек не считаем (потом растянется)
const BATCH_MS = 40, QUEUE = 3;                            // сколько видеокарта занята за один раз; полос в очереди
const SHOW_MS = 2000;                                      // как часто обновлять картинку (в начале — чаще)
const TEX = 1024;                                          // сторона текстуры в общем наборе
const KIND = { solid: 0, mirror: 1, glass: 2, frosted: 3, cloth: 4, lamp: 5, ghost: 6 }   // ghost — скрытый в «Обзоре» потолок: держит только солнце;
const MAX_LAMPS = 12, MAX_STRIPS = 8, MAX_PORTALS = 12;

// передышка для страницы: не таймером — в скрытой вкладке таймеры срабатывают раз в секунду и реже
const pause = () => new Promise((r) => { const c = new MessageChannel(); c.port1.onmessage = () => { c.port1.close(); r(); }; c.port2.postMessage(0); });

// ── сцена → одна сетка, таблица материалов, набор текстур ──
function kindOf(mesh, info) {
  const m = mesh.material, n = m.name || '';
  if (info.mirrors.has(mesh)) return KIND.mirror;
  if (info.ghosts.has(mesh)) return KIND.ghost;
  if (/lamp_bulb|lamp_diffuser|led_on/i.test(n)) return KIND.lamp;
  if (/frosted/i.test(n)) return KIND.frosted;
  if (/tulle/i.test(n)) return KIND.cloth;
  if (n === 'M_glass' || m.transparent && m.opacity < 0.5 && !m.map) return KIND.glass;
  return KIND.solid;
}
async function collect(info) {
  const mats = [], matId = new Map(), layers = [], layerId = new Map();
  const layer = (t) => {                                   // картинка → номер слоя в общем наборе
    if (!t || !t.image) return -1;
    if (!layerId.has(t.source)) { layerId.set(t.source, layers.length); layers.push(t); }
    return layerId.get(t.source);
  };
  let nv = 0, ni = 0;
  for (const o of info.meshes) { const g = o.geometry; nv += g.attributes.position.count; ni += g.index ? g.index.count : g.attributes.position.count; }
  const pos = new Float32Array(nv * 3), nor = new Float32Array(nv * 4), uv = new Float32Array(nv * 2), idx = new Uint32Array(ni);
  const v = new THREE.Vector3(), nm = new THREE.Matrix3();
  let a = 0, b = 0, done = 0;
  for (const o of info.meshes) {
    const g = o.geometry, P = g.attributes.position, N = g.attributes.normal, U = g.attributes.uv, m = o.material, kind = kindOf(o, info), key = m.uuid + kind;
    if (!matId.has(key)) { matId.set(key, mats.length); mats.push({ m, kind }); }
    const id = matId.get(key), flip = o.matrixWorld.determinant() < 0;
    nm.getNormalMatrix(o.matrixWorld);
    for (let i = 0; i < P.count; i++) {
      v.fromBufferAttribute(P, i).applyMatrix4(o.matrixWorld); pos.set([v.x, v.y, v.z], (a + i) * 3);
      if (N) v.fromBufferAttribute(N, i).applyMatrix3(nm).normalize(); else v.set(0, 0, 0);
      nor.set([v.x, v.y, v.z, id], (a + i) * 4);
      if (U) { uv[(a + i) * 2] = U.getX(i); uv[(a + i) * 2 + 1] = U.getY(i); }
    }
    const n = g.index ? g.index.count : P.count;
    for (let i = 0; i < n; i += 3) for (let k = 0; k < 3; k++) { const q = i + (flip ? [0, 2, 1][k] : k); idx[b + i + k] = a + (g.index ? g.index.getX(q) : q); }
    a += P.count; b += n;
    if (++done % 400 === 0) await pause();
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3)); geo.setIndex(new THREE.BufferAttribute(idx, 1));
  // материалы: 6 точек на каждый — цвет+прозрачность, свечение+вид, шероховатость/металл/рельеф/сквозной, номера картинок, сдвиг картинки
  const data = new Float32Array(mats.length * 24);
  mats.forEach(({ m, kind }, i) => {
    const c = m.color || new THREE.Color(1, 1, 1), e = m.emissive || new THREE.Color(0, 0, 0), ei = m.emissiveIntensity ?? 1, t = m.map || m.emissiveMap || m.normalMap;
    const mir = kind === KIND.mirror;
    let u = [1, 0, 0, 0, 1, 0];
    if (t) { if (t.matrixAutoUpdate) t.updateMatrix(); const q = t.matrix.elements; u = [q[0], q[3], q[6], q[1], q[4], q[7]]; }
    const off = kind === KIND.lamp && info.bulbsOff && /lamp/i.test(m.name) ? 0 : 1;
    data.set([...(mir ? [0.8, 0.84, 0.86] : [c.r, c.g, c.b]), m.opacity ?? 1,
      e.r * ei * off, e.g * ei * off, e.b * ei * off, kind,
      mir ? 0 : m.roughness ?? 1, mir ? 1 : m.metalness ?? 0, m.normalMap ? m.normalScale.x : 0, m.transparent ? 1 : 0,
      mir ? -1 : layer(m.map), layer(m.normalMap), mir ? -1 : layer(m.roughnessMap || m.metalnessMap), layer(m.emissiveMap),
      u[0], u[1], u[2], 0, u[3], u[4], u[5], 0], i * 24);
  });
  const matTex = new THREE.DataTexture(data, 6, mats.length, THREE.RGBAFormat, THREE.FloatType); matTex.needsUpdate = true;
  const maps = copyMaps(info.renderer, layers);
  await pause();
  const bvh = new MeshBVH(geo, { strategy: SAH, maxLeafTris: 4 });
  await pause();
  const T = pack(bvh._roots[0], geo.index.array, pos, nor, uv, (id) => mats[id].kind);
  const all = [T.nodes, T.tris, T.attrs, matTex, maps];
  return { ...T, matTex, maps, stats: { triangles: ni / 3, materials: mats.length, textures: layers.length }, dispose() { for (const t of all) t.dispose(); } };
}
// все картинки — слои одного набора; копирует видеокарта, в обычной памяти ничего не остаётся. Цвет — как в файле (sRGB), lin() раскодирует
const copyFragment = `precision highp float; in vec2 vUv; uniform sampler2D t; uniform bool srgb; out vec4 o;
  void main() { vec4 c = texture(t, vUv); if (srgb) c.rgb = mix(c.rgb * 12.92, 1.055 * pow(c.rgb, vec3(1.0 / 2.4)) - 0.055, step(0.0031308, c.rgb)); o = c; }`;
function copyMaps(r, layers) {
  const rt = new THREE.WebGLArrayRenderTarget(TEX, TEX, Math.max(1, layers.length), { depthBuffer: false });
  rt.texture.wrapS = rt.texture.wrapT = THREE.RepeatWrapping; rt.texture.minFilter = rt.texture.magFilter = THREE.LinearFilter;   // через параметры не передаётся
  const mat = flat(copyFragment, { t: { value: null }, srgb: { value: false } }), quad = new THREE.Mesh(new THREE.PlaneGeometry(2, 2), mat), cam = new THREE.Camera(); quad.frustumCulled = false;
  layers.forEach((t, i) => { mat.uniforms.t.value = t; mat.uniforms.srgb.value = t.colorSpace === THREE.SRGBColorSpace; mat.uniformsNeedUpdate = true; r.setRenderTarget(rt, i); r.render(quad, cam); });
  r.setRenderTarget(null); mat.dispose(); quad.geometry.dispose();
  return rt;
}
// дерево и треугольники — в картинки шириной 2048, как удобно видеокарте:
//   узел — 4 точки: границы левой и правой ветки (xyz), их номера (w первых двух) и сколько там треугольников (w последних двух; 0 — это узел);
//   треугольник — 3 точки: вершина + номер материала, две стороны (+ вид); наклон (2 числа) и место на картинке (2) — по точке на вершину
const WIDE = 2048;
function table(data) {
  const t = new THREE.DataTexture(data, WIDE, data.length / 4 / WIDE, THREE.RGBAFormat, THREE.FloatType); t.needsUpdate = true;
  t.onUpdate = () => { t.image.data = null; t.onUpdate = null; };   // ушло в видеокарту — в обычной памяти больше не нужно
  return t;
}
const rowsOf = (n) => new Float32Array(Math.ceil(n / WIDE) * WIDE * 4);
function pack(root, idx, pos, nor, uv, kindById) {
  const F = new Float32Array(root), U = new Uint32Array(root), S = new Uint16Array(root), total = root.byteLength / 32;
  const leaf = (n) => S[n * 16 + 15] === 0xffff, right = (n) => U[n * 8 + 6] / 8;            // запись three-mesh-bvh: 32 байта, левая ветка — следом
  const num = new Int32Array(total); let inner = 0;
  for (let n = 0; n < total; n++) if (!leaf(n)) num[n] = inner++;
  const nodes = rowsOf(Math.max(1, inner) * 4);
  for (let n = 0; n < total; n++) {
    if (leaf(n)) continue;
    const o = num[n] * 16;
    [n + 1, right(n)].forEach((c, k) => {
      for (let i = 0; i < 3; i++) { nodes[o + k * 8 + i] = F[c * 8 + i]; nodes[o + k * 8 + 4 + i] = F[c * 8 + 3 + i]; }
      nodes[o + k * 8 + 3] = leaf(c) ? U[c * 8 + 6] : num[c]; nodes[o + k * 8 + 7] = leaf(c) ? S[c * 16 + 14] : 0;
    });
  }
  const n = idx.length, tris = rowsOf(n), attrs = rowsOf(n);
  for (let i = 0; i < n; i += 3) {
    const a = idx[i], id = nor[a * 4 + 3];
    for (let k = 0; k < 3; k++) {
      const v = idx[i + k], o = (i + k) * 4;
      for (let c = 0; c < 3; c++) tris[o + c] = k ? pos[v * 3 + c] - pos[a * 3 + c] : pos[a * 3 + c];
      let x = nor[v * 4], y = nor[v * 4 + 1]; const z = nor[v * 4 + 2], l = Math.abs(x) + Math.abs(y) + Math.abs(z);
      if (l < 1e-6) { x = 9; y = 0; } else { x /= l; y /= l; if (z < 0) [x, y] = [(1 - Math.abs(y)) * (x < 0 ? -1 : 1), (1 - Math.abs(x)) * (y < 0 ? -1 : 1)]; }
      attrs.set([x, y, uv[v * 2], uv[v * 2 + 1]], o);
    }
    tris[i * 4 + 3] = id; tris[i * 4 + 7] = kindById(id);
  }
  return { nodes: table(nodes), tris: table(tris), attrs: table(attrs) };
}

// ── трассировка ──
const traceFragment = `
precision highp float; precision highp int; precision highp isampler2D; precision highp usampler2D; precision highp sampler2DArray; precision highp samplerCube;
layout(location = 0) out vec4 oColor; layout(location = 1) out vec4 oAlbedo; layout(location = 2) out vec4 oGuide;
const float INFINITY = 1e20;
uniform sampler2D tNode, tTri, tAttr, tMat, tBack; uniform sampler2DArray tMaps; uniform samplerCube tSky;
uniform mat4 camWorld, projInv; uniform vec2 size; uniform uint pass;
uniform bool hasSky; uniform vec3 flatSky; uniform float skyK, seeK, outDim, cap; uniform bool meter; uniform int nOut; uniform vec4 outRect[4];   // балконы: x0, z0, x1, z1; cap — предел яркости редких точек
uniform int nLamps, nStrips, nPortals;
uniform vec4 lampAt[${MAX_LAMPS}]; uniform vec3 lampI[${MAX_LAMPS}];                    // место + радиус; сила света
uniform vec3 stripC[${MAX_STRIPS}], stripU[${MAX_STRIPS}], stripV[${MAX_STRIPS}], stripL[${MAX_STRIPS}];          // центр, полуоси, яркость
uniform vec3 portC[${MAX_PORTALS}], portU[${MAX_PORTALS}], portV[${MAX_PORTALS}], portN[${MAX_PORTALS}];          // проёмы окон: центр, полуоси, внутрь
uniform vec3 sunDir, sunE;
const float PI = 3.14159265;

// случайные числа: первые 20 на луч — ровные последовательности (меньше шума), дальше — обычные
uint seed, pixelHash; int dim = 0;
const uint STEP[20] = uint[20](1779033703u, 3144134277u, 1013904243u, 2773480763u, 1359893119u, 2600822925u, 528734635u, 1541459225u, 3418070365u, 1654270251u,
  2438529371u, 355462361u, 1731405415u, 2394180231u, 3675008525u, 1203062813u, 3204075429u, 3624381081u, 2240740375u, 1856431235u);
uint hash(uint x) { uint s = x * 747796405u + 2891336453u; uint w = ((s >> ((s >> 28u) + 4u)) ^ s) * 277803737u; return (w >> 22u) ^ w; }
float rnd() {
  if (dim < 20) { uint h = hash(pixelHash + uint(dim) * 7919u); h += pass * STEP[dim]; dim++; return float(h >> 8u) / 16777216.0; }
  seed = hash(seed); return float(seed >> 8u) / 16777216.0;
}
float lum(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
mat3 basis(vec3 n) { float s = n.z >= 0.0 ? 1.0 : -1.0, a = -1.0 / (s + n.z), b = n.x * n.y * a; return mat3(vec3(1.0 + s * n.x * n.x * a, s * b, -s * n.x), vec3(b, s + n.y * n.y * a, -n.y), n); }
vec3 cosDir(vec3 n) { float r = sqrt(rnd()), p = 2.0 * PI * rnd(); return normalize(basis(n) * vec3(r * cos(p), r * sin(p), sqrt(max(0.0, 1.0 - r * r)))); }
vec3 ball() { float z = rnd() * 2.0 - 1.0, p = 2.0 * PI * rnd(), r = sqrt(max(0.0, 1.0 - z * z)); return vec3(r * cos(p), r * sin(p), z); }

struct Hit { vec3 p, ng, n; vec2 uv; int mat; float t, side; };
struct Mat { vec3 base, glow; float alpha, rough, metal; int kind; };
vec4 mt(int m, int k) { return texelFetch(tMat, ivec2(k, m), 0); }
vec2 mapUv(int m, vec2 uv) { vec3 q = vec3(uv, 1.0); return vec2(dot(mt(m, 4).xyz, q), dot(mt(m, 5).xyz, q)); }
vec3 lin(vec3 c) { return mix(c / 12.92, pow((c + 0.055) / 1.055, vec3(2.4)), step(0.04045, c)); }

ivec2 at(int i) { return ivec2(i & 2047, i >> 11); }
// обход дерева: сначала ближняя ветка; LEAF(i) — что делать с треугольником i; best — дальше этого не ищем
#define WALK(LEAF) { \
  vec3 inv = 1.0 / mix(rd, vec3(1e-9), lessThan(abs(rd), vec3(1e-9))), oi = ro * inv; int st[44], sn[44]; float sd[44]; int sp = 0, cur = 0, cnt = 0; \
  for (int guard = 0; guard < 4000; guard++) { \
    bool pop = true; \
    if (cnt == 0) { \
      int o = cur * 4; vec4 a = texelFetch(tNode, at(o), 0), b = texelFetch(tNode, at(o + 1), 0), c = texelFetch(tNode, at(o + 2), 0), d = texelFetch(tNode, at(o + 3), 0); \
      vec3 p0 = a.xyz * inv - oi, p1 = b.xyz * inv - oi, q0 = c.xyz * inv - oi, q1 = d.xyz * inv - oi, x0 = min(p0, p1), x1 = max(p0, p1), y0 = min(q0, q1), y1 = max(q0, q1); \
      float l0 = max(max(x0.x, x0.y), max(x0.z, 0.0)), l1 = min(min(x1.x, x1.y), min(x1.z, best)), r0 = max(max(y0.x, y0.y), max(y0.z, 0.0)), r1 = min(min(y1.x, y1.y), min(y1.z, best)); \
      bool hl = l0 <= l1 * 1.0000004, hr = r0 <= r1 * 1.0000004; int li = int(a.w), ln = int(b.w), ri = int(c.w), rn = int(d.w); \
      if (hl || hr) { \
        pop = false; bool left = hl && (!hr || l0 <= r0); \
        if (hl && hr) { st[sp] = left ? ri : li; sn[sp] = left ? rn : ln; sd[sp] = left ? r0 : l0; sp++; } \
        cur = left ? li : ri; cnt = left ? ln : rn; \
      } \
    } else for (int i = cur; i < cur + cnt; i++) LEAF(i) \
    if (pop) { do sp--; while (sp >= 0 && sd[sp] > best); if (sp < 0) break; cur = st[sp]; cnt = sn[sp]; } \
  } }
// пересечение с треугольником: t, доли вершин, с какой стороны
#define TRI(i) int o = i * 3; vec4 v0 = texelFetch(tTri, at(o), 0), e1 = texelFetch(tTri, at(o + 1), 0), e2 = texelFetch(tTri, at(o + 2), 0); \
  vec3 pv = cross(rd, e2.xyz); float det = dot(e1.xyz, pv), iv = 1.0 / det; vec3 tv = ro - v0.xyz; float u = dot(tv, pv) * iv; vec3 qv = cross(tv, e1.xyz); \
  float w = dot(rd, qv) * iv, t = dot(e2.xyz, qv) * iv; bool ok = det != 0.0 && u >= 0.0 && w >= 0.0 && u + w <= 1.0 && t > 0.0 && t < best;
vec3 unOct(vec2 e) { vec3 v = vec3(e, 1.0 - abs(e.x) - abs(e.y)); if (v.z < 0.0) v.xy = (1.0 - abs(v.yx)) * vec2(v.x < 0.0 ? -1.0 : 1.0, v.y < 0.0 ? -1.0 : 1.0); return normalize(v); }

bool trace(vec3 ro, vec3 rd, out Hit h) {
  float best = INFINITY, side = 1.0; int f = -1; vec2 uw = vec2(0.0);
#define NEAREST(i) { TRI(i) if (ok) { best = t; f = i; uw = vec2(u, w); side = sign(det); } }
  WALK(NEAREST)
  if (f < 0) return false;
  vec4 v0 = texelFetch(tTri, at(f * 3), 0); vec3 e1 = texelFetch(tTri, at(f * 3 + 1), 0).xyz, e2 = texelFetch(tTri, at(f * 3 + 2), 0).xyz;
  vec4 A = texelFetch(tAttr, at(f * 3), 0), B = texelFetch(tAttr, at(f * 3 + 1), 0), C = texelFetch(tAttr, at(f * 3 + 2), 0);
  vec3 bc = vec3(1.0 - uw.x - uw.y, uw), fn = side * normalize(cross(e1, e2));
  h.mat = int(v0.w + 0.5); h.t = best; h.side = side; h.p = ro + rd * best; h.ng = fn;
  h.uv = bc.x * A.zw + bc.y * B.zw + bc.z * C.zw;
  vec3 n = A.x > 5.0 ? fn : normalize(bc.x * unOct(A.xy) + bc.y * unOct(B.xy) + bc.z * unOct(C.xy));
  if (dot(n, fn) < 0.0) n = -n;
  float bump = mt(h.mat, 2).z, lay = mt(h.mat, 3).y;
  if (bump > 0.0 && lay >= 0.0) {                          // рельеф ткани: оси картинки — из треугольника
    vec2 ua = mapUv(h.mat, A.zw), d1 = mapUv(h.mat, B.zw) - ua, d2 = mapUv(h.mat, C.zw) - ua;
    float det = d1.x * d2.y - d2.x * d1.y;
    if (abs(det) > 1e-12) {
      vec3 T = (e1 * d2.y - e2 * d1.y) / det, W = (e2 * d1.x - e1 * d2.x) / det;
      vec3 s = textureLod(tMaps, vec3(mapUv(h.mat, h.uv), lay), 0.0).xyz * 2.0 - 1.0; s.xy *= bump;
      T = normalize(T - n * dot(n, T)); W = normalize(W - n * dot(n, W));
      n = normalize(T * s.x + W * s.y + n * max(s.z, 0.05));
    }
  }
  h.n = dot(n, rd) < -1e-3 ? n : fn;
  return true;
}
Mat material(Hit h) {
  vec4 a = mt(h.mat, 0), b = mt(h.mat, 1), c = mt(h.mat, 2), d = mt(h.mat, 3); vec2 uv = mapUv(h.mat, h.uv); Mat m;
  m.base = a.rgb; m.alpha = c.w > 0.5 ? a.w : 1.0; m.glow = b.rgb; m.kind = int(b.w + 0.5); m.rough = c.x; m.metal = c.y;
  if (d.x >= 0.0) { vec4 t = textureLod(tMaps, vec3(uv, d.x), 0.0); m.base *= lin(t.rgb); if (c.w > 0.5) m.alpha *= t.a; }
  if (d.z >= 0.0) { vec4 t = textureLod(tMaps, vec3(uv, d.z), 0.0); m.rough *= t.g; m.metal *= t.b; }
  if (d.w >= 0.0) m.glow *= lin(textureLod(tMaps, vec3(uv, d.w), 0.0).rgb);
  m.base *= 0.92;                                          // краска в жизни отражает чуть меньше, чем её цвет на экране
  return m;
}
const vec3 GLASS = vec3(0.94, 0.955, 0.95);                 // сколько света пропускает оконное стекло
float glassF(float c) { return 0.07 + 0.93 * pow(1.0 - c, 5.0); }
vec3 off(vec3 p, vec3 ng) { return p + ng * (1e-4 + 2e-5 * max(abs(p.x), max(abs(p.y), abs(p.z)))); }

bool sunRay = false;
vec3 seen(vec3 ro, vec3 rd, float best) {                  // сколько света дойдёт по прямой: стекло и тюль пропускают, остальное — нет; всё за один обход
  vec3 k = vec3(1.0);
#define SHADE(i) { TRI(i) if (ok) { int kind = int(e1.w + 0.5); \
    if (kind == ${KIND.glass}) { if (det > 0.0) k *= GLASS * (1.0 - glassF(abs(dot(rd, normalize(cross(e1.xyz, e2.xyz)))))); } \
    else if (kind == ${KIND.frosted}) { if (det > 0.0) k *= 0.75 * mt(int(v0.w + 0.5), 0).rgb; } \
    else if (kind == ${KIND.cloth}) k *= 1.0 - mt(int(v0.w + 0.5), 0).a; \
    else if (kind != ${KIND.lamp} && (kind != ${KIND.ghost} || sunRay)) return vec3(0.0); } }
  WALK(SHADE)
  return k;
}
bool outdoors(vec3 p) { for (int i = 0; i < nOut; i++) if (p.x > outRect[i].x && p.z > outRect[i].y && p.x < outRect[i].z && p.z < outRect[i].w) return true; return false; }
vec3 sky(vec3 d) { return hasSky ? textureLod(tSky, d, 0.0).rgb : flatSky; }
vec3 skyLight(vec3 d) { vec3 c = sky(d); return mix(vec3(lum(c)), c, 0.45) * skyK; }          // свет неба: синева приглушена, как баланс белого у камеры

float D(float nh, float a) { float a2 = a * a, d = nh * nh * (a2 - 1.0) + 1.0; return a2 / (PI * d * d); }
float G1(float nv, float a) { float a2 = a * a; return 2.0 * nv / (nv + sqrt(a2 + (1.0 - a2) * nv * nv)); }
vec3 fres(vec3 f0, float c) { return f0 + (1.0 - f0) * pow(1.0 - c, 5.0); }
// доля света из l в сторону v (с косинусом) и плотность выбора этого направления
vec3 bsdf(vec3 n, vec3 v, vec3 l, vec3 dif, vec3 f0, float a, bool sharp, float ps, out float pdf) {
  float nl = dot(n, l), nv = max(dot(n, v), 1e-3); pdf = 0.0;
  if (nl <= 0.0) return vec3(0.0);
  pdf = (1.0 - ps) * nl / PI;
  vec3 hv = normalize(l + v), F = fres(f0, max(dot(hv, v), 0.0)), r = dif * (1.0 - fres(f0, nv)) / PI * nl;
  if (!sharp) { float nh = max(dot(n, hv), 0.0), d = D(nh, a), g = G1(nv, a); r += F * d * g * G1(nl, a) / (4.0 * nv); pdf += ps * d * g / (4.0 * nv); }
  return r;
}
vec3 ggx(vec3 n, vec3 v, float a) {                        // видимый наклон микрограни (VNDF)
  mat3 b = basis(n); vec3 ve = v * b, vh = normalize(vec3(a * ve.xy, ve.z));
  float l2 = dot(vh.xy, vh.xy); vec3 t1 = l2 > 0.0 ? vec3(-vh.y, vh.x, 0.0) / sqrt(l2) : vec3(1.0, 0.0, 0.0), t2 = cross(vh, t1);
  float r = sqrt(rnd()), p = 2.0 * PI * rnd(), x = r * cos(p), y = r * sin(p), s = 0.5 * (1.0 + vh.z);
  y = (1.0 - s) * sqrt(max(0.0, 1.0 - x * x)) + s * y;
  vec3 h = x * t1 + y * t2 + sqrt(max(0.0, 1.0 - x * x - y * y)) * vh;
  return b * normalize(vec3(a * h.xy, max(1e-6, h.z)));
}

// окна: выбираем проём по его видимому размеру; вес нужен и для лучей, которые попали в небо сами
float portW[${MAX_PORTALS}];
float portalWeights(vec3 p) {
  float sum = 0.0;
  for (int i = 0; i < nPortals; i++) {
    vec3 d = p - portC[i]; float c = dot(d, portN[i]), d2 = dot(d, d), area = 4.0 * length(portU[i]) * length(portV[i]);
    portW[i] = c > 0.02 ? area * (0.05 + c / sqrt(d2)) / (d2 + area * 0.25) : 0.0; sum += portW[i];
  }
  return sum;
}
float portalPdf(vec3 p, vec3 d, float sum) {
  float pdf = 0.0;
  if (sum <= 0.0) return 0.0;
  for (int i = 0; i < nPortals; i++) {
    float c = -dot(d, portN[i]); if (portW[i] <= 0.0 || c < 1e-3) continue;
    float t = dot(p - portC[i], portN[i]) / c; vec3 q = p + d * t - portC[i];
    if (abs(dot(q, portU[i])) <= dot(portU[i], portU[i]) && abs(dot(q, portV[i])) <= dot(portV[i], portV[i]))
      pdf += portW[i] / sum * t * t / (c * 4.0 * length(portU[i]) * length(portV[i]));
  }
  return pdf;
}

vec3 direct(vec3 p, vec3 n, vec3 v, vec3 dif, vec3 f0, float a, bool sharp, float ps, bool one) {
  vec3 L = vec3(0.0); float pdf;
  // лампа или лента подсветки: одна на луч, чаще — та, что светит сюда сильнее
  float w[${MAX_LAMPS + MAX_STRIPS}], sum = 0.0;
  for (int i = 0; i < nLamps; i++) { vec3 d = lampAt[i].xyz - p; float d2 = dot(d, d); w[i] = lum(lampI[i]) / (d2 + 0.01) * max(dot(n, d) / sqrt(d2) + 0.05, 0.0); sum += w[i]; }
  for (int i = 0; i < nStrips; i++) {
    vec3 d = stripC[i] - p, sn = normalize(cross(stripU[i], stripV[i])); float d2 = dot(d, d);
    w[nLamps + i] = dot(-d, sn) > 0.0 ? lum(stripL[i]) * 4.0 * length(stripU[i]) * length(stripV[i]) / (d2 + 0.05) : 0.0; sum += w[nLamps + i];
  }
  // на дальних отскоках проверяем только один вид света (лампы, небо или солнце) — втрое меньше лучей
  float ws = portalWeights(p); vec3 est = vec3(sum, ws * 0.5 * skyK, lum(sunE) * max(dot(n, sunDir), 0.0) * 0.3), pick = vec3(1.0);
  float every = est.x + est.y + est.z; if (every <= 0.0) return L;
  if (one) {
    vec3 c = max(est / every, vec3(est.x > 0.0 ? 0.15 : 0.0, est.y > 0.0 ? 0.15 : 0.0, est.z > 0.0 ? 0.15 : 0.0)); c /= c.x + c.y + c.z;
    float z = rnd(); pick = z < c.x ? vec3(1.0 / c.x, 0.0, 0.0) : z < c.x + c.y ? vec3(0.0, 1.0 / c.y, 0.0) : c.z > 0.0 ? vec3(0.0, 0.0, 1.0 / c.z) : vec3(0.0);
  }
  float r = rnd() * sum, r1 = rnd(), r2 = rnd();
  if (sum > 0.0 && pick.x > 0.0) {
    int k = 0; for (; k < nLamps + nStrips - 1; k++) { if (r < w[k]) break; r -= w[k]; }
    vec3 q, E;
    if (k < nLamps) {
      float z = r1 * 2.0 - 1.0, ph = 2.0 * PI * r2, s = sqrt(max(0.0, 1.0 - z * z));
      q = lampAt[k].xyz + lampAt[k].w * vec3(s * cos(ph), s * sin(ph), z); vec3 d = q - p; E = lampI[k] / max(dot(d, d), 0.0025);
    } else {
      int i = k - nLamps; q = stripC[i] + stripU[i] * (r1 * 2.0 - 1.0) + stripV[i] * (r2 * 2.0 - 1.0);
      vec3 d = q - p, sn = normalize(cross(stripU[i], stripV[i])); float d2 = max(dot(d, d), 1e-4);
      E = stripL[i] * 4.0 * length(stripU[i]) * length(stripV[i]) * max(dot(-d, sn), 0.0) / (d2 * sqrt(d2));
    }
    vec3 d = q - p; float dist = length(d); d /= dist;
    vec3 f = bsdf(n, v, d, dif, f0, a, sharp, ps, pdf) * E * sum / max(w[k], 1e-9) * pick.x;
    if (lum(f) > 1e-6) L += f * seen(p, d, dist - 1e-3);
  }
  // небо через окно
  float rp = rnd() * ws, p1 = rnd(), p2 = rnd();
  if (ws > 0.0 && pick.y > 0.0) {
    int k = 0; for (; k < nPortals - 1; k++) { if (rp < portW[k]) break; rp -= portW[k]; }
    vec3 d = normalize(portC[k] + portU[k] * (p1 * 2.0 - 1.0) + portV[k] * (p2 * 2.0 - 1.0) - p);
    float pp = portalPdf(p, d, ws); vec3 f = bsdf(n, v, d, dif, f0, a, sharp, ps, pdf);
    if (pp > 0.0 && lum(f) > 1e-6) L += pick.y * f * skyLight(d) / pp * (pp * pp / (pp * pp + pdf * pdf)) * seen(p, d, INFINITY);
  }
  if (sunE.x > 0.0 && pick.z > 0.0) {                                      // солнце: диск чуть шире настоящего — край тени мягкий
    vec3 d = normalize(sunDir + ball() * 0.006), f = bsdf(n, v, d, dif, f0, a, sharp, ps, pdf) * sunE * pick.z;
    sunRay = true; if (lum(f) > 1e-6) L += f * seen(p, d, INFINITY); sunRay = false;
  }
  return L;
}

void main() {
  uvec2 px = uvec2(gl_FragCoord.xy); pixelHash = hash(px.x + hash(px.y)); seed = hash(pixelHash ^ (pass * 2654435769u));
  vec2 uv = (gl_FragCoord.xy - 0.5 + vec2(rnd(), rnd())) / size;
  vec4 q = projInv * vec4(uv * 2.0 - 1.0, 1.0, 1.0);
  vec3 ro = camWorld[3].xyz, rd = normalize(mat3(camWorld) * (q.xyz / q.w)), T = vec3(1.0), L = vec3(0.0);
  bool straight = true, clear = true, sharpRay = true, marked = false;   // луч ещё не отклонялся; только зеркала; последний отскок — зеркальный
  float pdf = 0.0, way = 0.0; vec3 from = ro; int bounce = 0;
  vec3 gA = vec3(1.0), gN = vec3(0.0); bool inside = false; float gD = 1000.0;
  for (int i = 0; i < 22; i++) {
    Hit h;
    if (!trace(ro, rd, h)) {
      vec3 s = straight ? textureLod(tBack, uv, 0.0).rgb * seeK : clear ? sky(rd) * seeK : sharpRay ? sky(rd) * skyK : skyLight(rd);
      if (!sharpRay) { float pp = portalPdf(from, rd, portalWeights(from)); s *= pdf * pdf / (pdf * pdf + pp * pp); }
      if (straight && !marked) gA = clamp(s, 0.03, 1.0);   // улица за стеклом: сглаживаются только отблески на стекле, сама она остаётся резкой
      s *= T; L += clear ? s : s * min(1.0, 1.5 * cap / max(lum(s), 1e-4));
      break;
    }
    way += h.t; Mat m = material(h); bool front = h.side > 0.0;
    if (m.kind == ${KIND.ghost}) { ro = off(h.p, -h.ng); continue; }
    if (m.kind == ${KIND.lamp}) {
      if (clear) L += T * m.glow * 1.5;                    // сама лампочка в кадре
      else if (sharpRay) { vec3 s = T * m.glow * 8.0; L += s * min(1.0, 1.5 * cap / max(lum(s), 1e-4)); }
      if (!marked) { marked = true; gN = h.n; gD = way; }
      break;
    }
    if (m.kind == ${KIND.glass}) {
      if (front) {
        if (rnd() < glassF(abs(dot(rd, h.ng)))) { rd = reflect(rd, h.ng); ro = off(h.p, h.ng); straight = false; sharpRay = true; continue; }
        T *= GLASS;
      }
      ro = off(h.p, -h.ng); continue;
    }
    if (m.kind == ${KIND.frosted}) {
      if (!front) { ro = off(h.p, -h.ng); continue; }
      if (!marked) { marked = true; gA = min(T, vec3(1.0)) * m.base; gN = h.n; gD = way; }   // шум убирается по самому стеклу, а не по тому, что за ним
      if (rnd() < 0.75) { T *= m.base / 0.92; if (clear) { rd = normalize(rd + ball() * 0.35 * rnd()); straight = false; } ro = off(h.p, -h.ng); continue; }
      m.metal = 0.0;
    } else if (m.alpha < 1.0 && rnd() > m.alpha) { ro = off(h.p, -h.ng); continue; }
    L += T * m.glow;
    vec3 v = -rd, n = h.n;
    if (m.kind == ${KIND.cloth} && rnd() < 0.5) { n = -n; h.ng = -h.ng; v = reflect(rd, h.ng); if (dot(v, n) < 0.0) v = n; }   // тюль светится и с обратной стороны
    vec3 f0 = mix(vec3(0.04), m.base, m.metal), dif = m.base * (1.0 - m.metal); float nv = max(dot(n, v), 1e-3);
    vec3 F = fres(f0, nv); bool sharp = m.rough < 0.1; float a = max(m.rough * m.rough, 0.01);
    float ps = clamp(lum(F) / max(lum(F) + lum(dif), 1e-4), 0.08, 1.0); if (m.metal > 0.99) ps = 1.0;
    if (!marked && !(sharp && m.metal > 0.5)) { marked = true; gA = min(T, vec3(1.0)) * (dif + F); gN = n; gD = way; }
    vec3 p = off(h.p, h.ng); if (bounce == 0) inside = !outdoors(p);
    if (bounce == 0 && outdoors(p)) T *= outDim;           // балкон за окном снят со своей выдержкой, иначе он белый рядом с комнатой
    if (!(sharp && ps == 1.0)) {
      vec3 s = T * direct(p, n, v, dif, f0, a, sharp, ps, bounce > 0);
      L += bounce == 0 ? s * min(1.0, 8.0 * cap / max(lum(s), 1e-4)) : s * min(1.0, cap / max(lum(s), 1e-4));   // редкие слишком яркие точки гасим
    }
    if (++bounce > 8) break;
    bool spec = rnd() < ps; vec3 l;
    if (spec && sharp) { l = reflect(rd, n); if (dot(l, h.ng) <= 0.0) l = reflect(rd, h.ng); T *= F / ps; sharpRay = true; }
    else {
      l = spec ? reflect(-v, ggx(n, v, a)) : cosDir(n);
      if (dot(l, h.ng) <= 0.0) break;
      vec3 f = bsdf(n, v, l, dif, f0, a, sharp, ps, pdf); if (pdf <= 0.0) break;
      T *= f / pdf; sharpRay = false; clear = false; from = p;
    }
    straight = false;
    if (spec && sharp && m.metal < 0.5) clear = clear && bounce < 3;
    ro = p; rd = l;
    if (bounce > 1) { float k = clamp(max(T.r, max(T.g, T.b)), 0.05, 0.95); if (rnd() > k) break; T /= k; }
  }
  if (any(isnan(L)) || any(isinf(L))) L = vec3(0.0);
  float y = lum(L / max(gA, 0.03));
  if (meter) { oColor = inside ? vec4(y, 0.0, 0.0, 1.0) : vec4(0.0); oAlbedo = oGuide = vec4(0.0); return; }   // замер выдержки: освещённость точек комнаты
  oColor = vec4(L, 1.0); oAlbedo = vec4(gA, y * y); oGuide = vec4(gN, gD);
}`;
const QUAD_VERTEX = 'out vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0.0, 1.0); }';

// ── шумоподавление: сглаживаем свет (цвет ÷ окраска поверхности) по соседям с той же поверхности, в 6 заходов всё шире ──
const splitFragment = `precision highp float; in vec2 vUv; uniform sampler2D tC, tA, tG; out vec4 o;
  float lum(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
  void main() {
    ivec2 q = ivec2(gl_FragCoord.xy); vec4 c = texelFetch(tC, q, 0); float n = max(c.a, 1.0);
    vec3 al = texelFetch(tA, q, 0).rgb / n; vec3 l = c.rgb / n / max(al, 0.03);
    float m1 = 0.0, m2 = 0.0, k = 0.0;                     // разброс — по квадрату 3 × 3
    for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
      ivec2 p = clamp(q + ivec2(i, j), ivec2(0), textureSize(tC, 0) - 1); vec4 a = texelFetch(tC, p, 0), b = texelFetch(tA, p, 0); float w = max(a.a, 1.0);
      m1 += lum(a.rgb / w / max(b.rgb / w, 0.03)); m2 += b.a / w; k += 1.0;
    }
    m1 /= k; m2 /= k;
    o = vec4(l, max(m2 - m1 * m1, 0.0) / n + (n < 4.0 ? m1 * m1 * 0.5 : 0.0));
  }`;
const blurFragment = `precision highp float; in vec2 vUv; uniform sampler2D tL, tC, tG; uniform int stepPx; out vec4 o;
  float lum(vec3 c) { return dot(c, vec3(0.2126, 0.7152, 0.0722)); }
  void main() {
    ivec2 q = ivec2(gl_FragCoord.xy), top = textureSize(tL, 0) - 1; vec4 c = texelFetch(tL, q, 0); float cnt = max(texelFetch(tC, q, 0).a, 1.0);
    vec4 g = texelFetch(tG, q, 0) / cnt; float gl = length(g.xyz), y = lum(c.rgb), var = 0.0, vk = 0.0;
    for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) { float w = (i == 0 ? 2.0 : 1.0) * (j == 0 ? 2.0 : 1.0); var += w * texelFetch(tL, clamp(q + ivec2(i, j), ivec2(0), top), 0).a; vk += w; }
    float sig = (4.0 + 2.0 * log2(float(stepPx))) * sqrt(var / vk) + 1e-4; const float K[3] = float[3](0.375, 0.25, 0.0625);
    vec3 sum = c.rgb * K[0] * K[0]; float all = K[0] * K[0], vs = c.a * all * all;
    for (int j = -2; j <= 2; j++) for (int i = -2; i <= 2; i++) {
      if (i == 0 && j == 0) continue;
      ivec2 p = q + ivec2(i, j) * stepPx; if (p.x < 0 || p.y < 0 || p.x > top.x || p.y > top.y) continue;
      vec4 s = texelFetch(tL, p, 0), h = texelFetch(tG, p, 0) / max(texelFetch(tC, p, 0).a, 1.0); float hl = length(h.xyz);
      float wn = gl < 0.05 || hl < 0.05 ? (gl < 0.05 && hl < 0.05 ? 1.0 : 0.0) : pow(max(dot(g.xyz, h.xyz) / (gl * hl), 0.0), 64.0);
      float wd = exp(-abs(h.w - g.w) / (0.006 * g.w * float(stepPx) * length(vec2(i, j)) + 1e-4)), wl = exp(-abs(lum(s.rgb) - y) / sig);
      float w = K[abs(i)] * K[abs(j)] * wn * wd * wl; sum += s.rgb * w; all += w; vs += s.a * w * w;
    }
    o = vec4(sum / all, vs / (all * all));
  }`;
const showFragment = `precision highp float; in vec2 vUv; uniform sampler2D tL, tA, tC; out vec4 o;
  #define gl_FragColor o
  void main() {
    float n = max(texture(tC, vUv).a, 1.0);
    o = vec4(texture(tL, vUv).rgb * max(texture(tA, vUv).rgb / n, 0.03), 1.0);
    #include <tonemapping_fragment>
    #include <colorspace_fragment>
    o.rgb += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
  }`;
const flat = (fragmentShader, uniforms, extra) => new THREE.ShaderMaterial({ glslVersion: THREE.GLSL3, vertexShader: QUAD_VERTEX, fragmentShader, uniforms,
  depthTest: false, depthWrite: false, blending: THREE.NoBlending, ...extra });

export class Photo {
  // info — что снимаем (viewer.js, photoInfo): renderer, camera, meshes, mirrors, lamps, strips, portals, sun, skyK, seeK, drawOutdoor, background
  static supported(renderer) {
    const gl = renderer.getContext();
    return !!(gl.getExtension('EXT_color_buffer_float') && gl.getExtension('EXT_float_blend') && gl.getExtension('OES_texture_float_linear'));
  }
  constructor(info) { Object.assign(this, { info, r: info.renderer, passes: 0, goal: PASSES, row: 0, rows: 24, fences: [], ms: 0, shownAt: 0, trash: [] }); }
  async start() {
    const { info, r } = this, buf = r.getDrawingBufferSize(new THREE.Vector2()), k = Math.min(1, Math.sqrt(MAX_PIXELS / (buf.x * buf.y)));
    const W = this.W = Math.round(buf.x * k), H = this.H = Math.round(buf.y * k);
    this.scene = await collect(info);
    if (this.dead) { this.scene.dispose(); return; }
    const keep = (t) => { this.trash.push(t); return t; };
    const near = { minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter, type: THREE.FloatType, depthBuffer: false };
    this.accum = keep(new THREE.WebGLRenderTarget(W, H, { ...near, count: 3 }));
    for (const t of this.accum.textures) t.minFilter = t.magFilter = THREE.LinearFilter;
    this.work = [0, 1].map(() => keep(new THREE.WebGLRenderTarget(W, H, { ...near, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter })));
    // улица: кадр этой же камерой (видно прямо в окно) и круговая картинка (свет неба и отражения)
    const q = Math.min(1.5, 4096 / Math.max(W, H)), back = keep(new THREE.WebGLRenderTarget(Math.round(W * q), Math.round(H * q), { type: THREE.HalfFloatType }));   // крупнее кадра — вместо сглаживания
    const cube = keep(new THREE.WebGLCubeRenderTarget(1024, { type: THREE.HalfFloatType }));
    if (info.drawOutdoor) {
      r.setRenderTarget(back); r.clear(); info.drawOutdoor(info.camera);
      const c = new THREE.PerspectiveCamera(-90, 1, 0.1, 100), at = info.camera.position;
      [[1, 0, 0, 0, 1, 0], [-1, 0, 0, 0, 1, 0], [0, 1, 0, 0, 0, -1], [0, -1, 0, 0, 0, 1], [0, 0, 1, 0, 1, 0], [0, 0, -1, 0, 1, 0]].forEach(([x, y, z, ux, uy, uz], i) => {
        c.position.copy(at); c.up.set(ux, uy, uz); c.lookAt(at.x + x, at.y + y, at.z + z); c.updateMatrixWorld();
        r.setRenderTarget(cube, i); r.clear(); info.drawOutdoor(c);
      });
    } else { const c = r.getClearColor(new THREE.Color()), a = r.getClearAlpha(); r.setRenderTarget(back); r.setClearColor(info.background, 1); r.clear(); r.setClearColor(c, a); }
    r.setRenderTarget(null);
    const V = (n, list, f) => Array.from({ length: n }, (_, i) => list[i] ? f(list[i]) : new THREE.Vector3());
    const S = this.scene, { lamps, strips, portals, sun } = info;
    const u = this.u = { tNode: { value: S.nodes }, tTri: { value: S.tris }, tAttr: { value: S.attrs }, tMat: { value: S.matTex }, tMaps: { value: S.maps.texture },
      tBack: { value: back.texture }, tSky: { value: cube.texture }, hasSky: { value: !!info.drawOutdoor }, flatSky: { value: info.background }, skyK: { value: info.skyK }, seeK: { value: info.seeK }, outDim: { value: info.outDim }, cap: { value: 8 + info.skyK * 0.25 },
      nOut: { value: Math.min(4, info.balconies.length) }, outRect: { value: Array.from({ length: 4 }, (_, i) => info.balconies[i] || new THREE.Vector4()) },
      camWorld: { value: info.camera.matrixWorld.clone() }, projInv: { value: info.camera.projectionMatrixInverse.clone() }, size: { value: new THREE.Vector2(W, H) }, pass: { value: 0 },
      nLamps: { value: Math.min(lamps.length, MAX_LAMPS) }, nStrips: { value: Math.min(strips.length, MAX_STRIPS) }, nPortals: { value: Math.min(portals.length, MAX_PORTALS) },
      lampAt: { value: Array.from({ length: MAX_LAMPS }, (_, i) => lamps[i] ? new THREE.Vector4(...lamps[i].at.toArray(), lamps[i].radius) : new THREE.Vector4()) }, lampI: { value: V(MAX_LAMPS, lamps, (l) => l.power) },
      stripC: { value: V(MAX_STRIPS, strips, (s) => s.at) }, stripU: { value: V(MAX_STRIPS, strips, (s) => s.u) }, stripV: { value: V(MAX_STRIPS, strips, (s) => s.v) }, stripL: { value: V(MAX_STRIPS, strips, (s) => s.glow) },
      portC: { value: V(MAX_PORTALS, portals, (s) => s.at) }, portU: { value: V(MAX_PORTALS, portals, (s) => s.u) }, portV: { value: V(MAX_PORTALS, portals, (s) => s.v) }, portN: { value: V(MAX_PORTALS, portals, (s) => s.n) },
      sunDir: { value: sun ? sun.dir : new THREE.Vector3(0, 1, 0) }, sunE: { value: sun ? sun.power : new THREE.Vector3() }, meter: { value: false } };
    this.traceMat = keep(flat(traceFragment, u, { blending: THREE.CustomBlending, blendSrc: THREE.OneFactor, blendDst: THREE.OneFactor, blendSrcAlpha: THREE.OneFactor, blendDstAlpha: THREE.OneFactor, transparent: true }));
    const [tC, tA, tG] = this.accum.textures.map((value) => ({ value }));
    this.splitMat = keep(flat(splitFragment, { tC, tA, tG }));
    this.blurMat = keep(flat(blurFragment, { tL: { value: null }, tC, tG, stepPx: { value: 1 } }));
    this.showMat = keep(flat(showFragment, { tL: { value: null }, tA, tC }));
    this.quad = new THREE.Mesh(keep(new THREE.PlaneGeometry(2, 2)), this.traceMat); this.quad.frustumCulled = false;
    this.cam = new THREE.Camera();
    this.compiling = true;
    await r.compileAsync(this.quad, this.cam);             // шейдер большой: собирается, не вешая страницу
    this.compiling = false;
    if (this.dead) { this.free(); return; }
    if (info.auto) this.expose(...info.auto);
    this.wipe(this.accum);
    this.ready = !this.dead; this.startedAt = performance.now();
  }
  wipe(target) {
    const r = this.r, c = r.getClearColor(new THREE.Color()), a = r.getClearAlpha();
    r.setRenderTarget(target); r.setClearColor(0, 0); r.clear(); r.setClearColor(c, a); r.setRenderTarget(null);
  }
  // выдержка, как у камеры: по пробному кадру 80 × 60 свет в комнате усиливается или ослабляется (в пределах min…max); улица в окне — прежняя
  expose(min, max) {
    const w = 80, h = 60, u = this.u, t = new THREE.WebGLRenderTarget(w, h, { count: 3, type: THREE.FloatType, depthBuffer: false, minFilter: THREE.NearestFilter, magFilter: THREE.NearestFilter });
    this.wipe(t); u.meter.value = true; u.size.value.set(w, h);
    for (let i = 0; i < 32; i++) { u.pass.value = i; this.pass(this.traceMat, t); }
    const px = new Float32Array(w * h * 4); this.r.readRenderTargetPixels(t, 0, 0, w, h, px); t.dispose();
    u.meter.value = false; u.size.value.set(this.W, this.H); u.pass.value = 0;
    const seen = []; for (let i = 0; i < px.length; i += 4) if (px[i + 3] > 16) seen.push(px[i] / px[i + 3]);
    if (seen.length < 200) return;                         // в кадре почти одна улица
    seen.sort((a, b) => a - b); this.metered = seen[seen.length >> 1];
    const k = this.exposure = THREE.MathUtils.clamp(Math.pow(0.75 / Math.max(this.metered, 1e-4), 0.85), min, max);
    for (const list of [u.lampI, u.stripL]) for (const v of list.value) v.multiplyScalar(k);
    u.sunE.value.multiplyScalar(k); u.skyK.value *= k; u.outDim.value /= k; u.cap.value = 8 + (u.cap.value - 8) * k;
  }
  pass(mat, target) {
    const auto = this.r.autoClear; this.r.autoClear = false;
    this.quad.material = mat; this.r.setRenderTarget(target); this.r.render(this.quad, this.cam); this.r.setRenderTarget(null); this.r.autoClear = auto;
  }
  trace() {                                                // одна полоса одного прохода
    const rows = Math.min(Math.round(this.rows), this.H - this.row), t = this.accum;
    t.scissorTest = true; t.scissor.set(0, this.row, this.W, rows);
    this.u.pass.value = this.passes; this.pass(this.traceMat, t); t.scissorTest = false;
    this.row += rows;
    if (this.row >= this.H) { this.row = 0; this.passes++; }
    return rows;
  }
  step(now) {                                              // из цикла: досыпаем видеокарте работы, очередь короткая — страница отвечает
    if (!this.ready || this.lost) return;
    const gl = this.r.getContext();
    while (this.fences.length) {
      const f = this.fences[0], s = gl.clientWaitSync(f.sync, 0, 0);
      if (s === gl.TIMEOUT_EXPIRED) break;
      gl.deleteSync(f.sync); this.fences.shift();
      const ms = now - Math.max(f.at, this.lastDone || 0); this.lastDone = now;
      if (f.full) this.rows = THREE.MathUtils.clamp(this.rows * THREE.MathUtils.clamp(BATCH_MS / Math.max(ms, 4), 0.5, 1.5), 8, this.H);
    }
    while (this.fences.length < QUEUE && this.passes < this.goal) {
      const want = Math.round(this.rows), rows = this.trace();
      this.fences.push({ sync: gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0), at: now, full: rows === want }); gl.flush();
    }
    const sec = (now - this.startedAt) / 1000;
    if (this.passes >= 4 && !this.finished) this.goal = THREE.MathUtils.clamp(Math.round(this.passes * LIMIT_S / sec), Math.max(PASSES_MIN, this.passes), PASSES);
    const over = this.passes >= this.goal;
    if (over && !this.finished) { this.finished = true; this.took = sec; this.show(); }
    else if (!over && this.passes > 0 && now - this.shownAt > Math.min(SHOW_MS, 300 + this.passes * 100)) { this.show(); this.shownAt = now; }
  }
  show() {
    if (!this.ready) return;
    let [a, b] = this.work;
    this.pass(this.splitMat, a);
    for (const s of [1, 2, 4, 8, 16, 32]) { this.blurMat.uniforms.tL.value = a.texture; this.blurMat.uniforms.stepPx.value = s; this.pass(this.blurMat, b); [a, b] = [b, a]; }
    this.showMat.uniforms.tL.value = a.texture; this.pass(this.showMat, null);
  }
  get progress() { return Math.min(1, (this.passes + this.row / (this.H || 1)) / this.goal); }
  dispose() {
    this.dead = true; this.ready = false;
    if (!this.compiling) this.free();                      // удалить шейдер во время сборки нельзя: three опрашивал бы его без конца
  }
  free() {
    const gl = this.r.getContext(); for (const f of this.fences) gl.deleteSync(f.sync);
    this.fences = []; for (const t of this.trash) t.dispose(); this.scene?.dispose(); this.trash = [];
  }
}
