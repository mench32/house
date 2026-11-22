"""Stage 9: make a seamless tile texture from the user's generated albedo.

- crop the clean 2×4 tile block (rows 272..768, x 0..556 of the source) → square 1024 px = 2.4 × 2.4 m
  (2 tiles × 4 rows of 1200 × 600 mm)
- equalise per-tile brightness (removes the checkerboard), keep marble veins, tiny deterministic variation
- shift mean colour to TARGET (hex), draw thin grout lines on tile borders (wrapping → seamless)
    python scripts/09_make_tile_texture.py SRC OUT TARGET_HEX
"""
import sys, cv2, numpy as np
src, out, target = sys.argv[1], sys.argv[2], sys.argv[3]
N, COLS, ROWS = 1024, 2, 4
crop = cv2.imread(src)[272:768, 0:556]
tex = cv2.resize(crop, (N, N), interpolation=cv2.INTER_CUBIC)
lab = cv2.cvtColor(tex, cv2.COLOR_BGR2LAB).astype(np.float32)
tw, th = N // COLS, N // ROWS
glob = lab.reshape(-1, 3).mean(0)
rng = np.random.default_rng(205)
for r in range(ROWS):
    for c in range(COLS):
        t = lab[r * th:(r + 1) * th, c * tw:(c + 1) * tw]
        m = t.reshape(-1, 3).mean(0)
        t += (glob - m) + np.array([rng.uniform(-1.5, 1.5), 0, 0])   # same mean ± small L variation
h = target.lstrip("#"); tgt_bgr = np.uint8([[[int(h[4:6], 16), int(h[2:4], 16), int(h[0:2], 16)]]])
tgt = cv2.cvtColor(tgt_bgr, cv2.COLOR_BGR2LAB)[0, 0].astype(np.float32)
lab += tgt - lab.reshape(-1, 3).mean(0)
tex = cv2.cvtColor(np.clip(lab, 0, 255).astype(np.uint8), cv2.COLOR_LAB2BGR).astype(np.float32)
grout = tex.reshape(-1, 3).mean(0) * 0.88
for x in range(0, N, tw): tex[:, x] = grout; tex[:, (x - 1) % N] = grout
for y in range(0, N, th): tex[y, :] = grout; tex[(y - 1) % N, :] = grout
tex = np.clip(tex, 0, 255).astype(np.uint8)
cv2.imwrite(out, tex)
cv2.imwrite(out.replace(".png", "_repeat3x3.jpg"), cv2.resize(np.tile(tex, (3, 3, 1)), (1200, 1200), interpolation=cv2.INTER_AREA))
print(f"saved {out}: {N}x{N} px = 2400x2400 mm ({COLS}x{ROWS} tiles 1200x600), mean colour {target}")
