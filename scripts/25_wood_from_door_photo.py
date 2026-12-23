"""Make a seamless door-wood texture from a photo of the whole door (photos/bedroom_door.jpg).

    python scripts/25_wood_from_door_photo.py SRC OUT [TONE_HEX]
1. straighten the door face (perspective → flat, 0.5 mm/px); corners CORNERS are given for a 1125 px wide photo
2. flatten the lighting (smooth quadratic fit), keep the decor's own light/dark stripes
3. the film's print repeats every PERIOD px along the grain → cut exactly one repeat; the paper label is replaced
   by the same place in the next repeat, the handle — by the decor piece that best continues the grain around it
4. across the grain: seam along the path of least difference; then the mean colour is set to TONE_HEX
   (#C2A37E — average tone of Egger H3331 Natural Nebraska Oak, chosen by the user; the pattern is from the user's door)
Result ≈ 700 × 1300 mm (texture_size_mm in 50_finish.yaml; scale is an estimate), grain along the image height.
For a larger photo of the same shot CORNERS still work; for another shot — set new corners, PERIOD, label and handle boxes.
"""
import sys, cv2, numpy as np

src_path, out = sys.argv[1], sys.argv[2]
tone = (sys.argv[3] if len(sys.argv) > 3 else "#C2A37E").lstrip("#")
CORNERS = [[246, 447], [676, 590], [657, 1574], [303, 1814]]      # TL TR BR BL
W, H = 1640, 4200                                                 # door face, 0.5 mm/px
PERIOD, Y0, X0, X1 = 2544, 40, 30, 1600                           # print repeat; clean part of the face
LABEL = (430, 670, 620, 920)                                      # y0 y1 x0 x1
HANDLE = (2150, 2650, 30, 470)
OUT_SIZE = (1024, 1904)


def small(z, s):
    return cv2.GaussianBlur(z, (0, 0), s)


# 1. straighten
photo = cv2.imread(src_path)
M = cv2.getPerspectiveTransform(np.float32(CORNERS) * (photo.shape[1] / 1125), np.float32([[0, 0], [W, 0], [W, H], [0, H]]))
face = cv2.warpPerspective(photo, M, (W, H), flags=cv2.INTER_CUBIC).astype(np.float32)

# 2. lighting
ok = np.zeros((H, W), bool); ok[30:4170, X0:X1] = True
ok[LABEL[0]:LABEL[1], LABEL[2]:LABEL[3]] = False; ok[HANDLE[0]:HANDLE[1], HANDLE[2]:HANDLE[3]] = False
yy, xx = np.mgrid[0:H, 0:W]; u, v = xx / W * 2 - 1, yy / H * 2 - 1
A = np.stack([np.ones_like(u), u, v, u * u, v * v, u * v], -1)
pick = ok & (np.random.default_rng(1).random(ok.shape) < 0.02)
flat = np.empty_like(face)
for c in range(3):
    k, *_ = np.linalg.lstsq(A[pick], np.log(face[..., c][pick] + 1.0), rcond=None)
    flat[..., c] = face[..., c] / np.exp(np.einsum("ijk,k->ij", A, k)) * face[..., c][ok].mean()

# 3. one repeat: label, wrap, handle
t = flat[Y0:Y0 + PERIOD].copy()
y0, y1, x0, x1 = LABEL
a = np.zeros((y1 - y0, x1 - x0), np.float32); a[25:-25, 25:-25] = 1; a = small(a, 10)[..., None]
t[y0 - Y0:y1 - Y0, x0:x1] = t[y0 - Y0:y1 - Y0, x0:x1] * (1 - a) + flat[y0 + PERIOD:y1 + PERIOD, x0:x1] * a
w = np.linspace(0, 1, 200)[:, None, None]                         # the first rows fade in from the next repeat
t[:200] = flat[Y0 + PERIOD:Y0 + PERIOD + 200] * (1 - w) + t[:200] * w

hx0, hx1 = HANDLE[2], HANDLE[3]
top, bot = HANDLE[0] - Y0, HANDLE[1]
h, wd, K = bot - top, hx1 - hx0, 60
ext = np.vstack([t, t[:300]]); e = small(ext, 2); C = flat[60:2140]; fc = small(C, 2)
above, below, best = e[top:top + K, hx0:hx1], e[bot - K:bot, hx0:hx1], None
for sx in range(X0, X1 - wd, 10):
    for flip in (0, 1):
        G = fc[:, sx:sx + wd]; G = G[:, ::-1] if flip else G
        for y in range(0, len(C) - h, 15):
            if y + 60 < 700 and y + 60 + h > 420 and sx < 930 and sx + wd > 610:      # the label
                continue
            d = np.abs(G[y:y + K] - above).mean() + np.abs(G[y + h - K:y + h] - below).mean()
            if best is None or d < best[0]:
                best = (d, sx, flip, y)
_, sx, flip, y = best
patch = C[y:y + h, sx:sx + wd]; patch = patch[:, ::-1] if flip else patch
r = np.linspace(0, 1, K); a = np.ones((h, wd), np.float32)
a[:K] *= r[:, None]; a[-K:] *= r[::-1][:, None]; a[:, -80:] *= np.linspace(1, 0, 80); a = a[..., None]
ext[top:bot, hx0:hx1] = ext[top:bot, hx0:hx1] * (1 - a) + patch * a
t = ext[:PERIOD].copy(); n = max(0, bot - PERIOD); t[:n] = ext[PERIOD:PERIOD + n]

# leftover tone steps along the grain (very wide blur, periodic)
lf = small(cv2.resize(np.vstack([t] * 3), None, fx=0.1, fy=0.1, interpolation=cv2.INTER_AREA), 18)
lf = cv2.resize(lf, (t.shape[1], 3 * PERIOD), interpolation=cv2.INTER_CUBIC)[PERIOD:2 * PERIOD]
t = t / lf * lf.mean(0, keepdims=True)

# 4. seam across the grain: cheapest path in the overlap, closed top ↔ bottom
t = t[:, X0:X1]; O = 170; w = t.shape[1]; L, R = t[:, :O], t[:, w - O:]
cost = small(np.abs(L - R).sum(2), 3); D = np.vstack([cost, cost])
for i in range(1, len(D)):
    p = D[i - 1]; D[i] += np.minimum(p, np.minimum(np.r_[1e9, p[:-1]], np.r_[p[1:], 1e9]))
j = int(D[-1].argmin()); path = [j]
for i in range(len(D) - 2, -1, -1):
    lo = max(0, j - 1); j = lo + int(D[i][lo:j + 2].argmin()); path.append(j)
path = np.roll(np.array(path[::-1])[PERIOD // 2:PERIOD // 2 + PERIOD], PERIOD // 2)
a = 1 / (1 + np.exp(-(np.arange(O)[None] - path[:, None]) / 6.0)); a = a[..., None]
t = np.hstack([R * (1 - a) + L * a, t[:, O:w - O]])

t = t / t.reshape(-1, 3).mean(0) * np.array([int(tone[i:i + 2], 16) for i in (4, 2, 0)], float)
tex = cv2.resize(np.clip(t, 0, 255).astype(np.uint8), OUT_SIZE, interpolation=cv2.INTER_AREA)
cv2.imwrite(out, tex)
cv2.imwrite(out.rsplit(".", 1)[0] + "_repeat3x2.jpg", cv2.resize(np.tile(tex, (2, 3, 1)), None, fx=0.35, fy=0.35, interpolation=cv2.INTER_AREA))
m = tex.reshape(-1, 3).mean(0)
print(f"saved {out}: {OUT_SIZE[0]}x{OUT_SIZE[1]}, mean #{round(m[2]):02X}{round(m[1]):02X}{round(m[0]):02X}, handle patch {best}")
