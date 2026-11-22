"""Seamless woven melange fabric texture (IKEA GUNNARED-like), generated.

    python scripts/13_fabric_texture.py OUT BASE_HEX
Image 1024×1024 covers 200 × 200 mm (set texture_size_mm accordingly).
Melange = mix of lighter and darker threads; plain weave = alternating over/under cells. All periodic → seamless.
"""
import sys, cv2, numpy as np
out, base = sys.argv[1], sys.argv[2]
N, THREADS = 1024, 128                       # 128 threads per 200 mm ≈ 1.6 mm/thread
rng = np.random.default_rng(205)
cell = N // THREADS
# per-thread tone (melange): warp threads (columns) and weft threads (rows) get random light/dark values
warp = rng.choice([-1.0, -0.4, 0.2, 0.9], THREADS, p=[0.3, 0.3, 0.25, 0.15])
weft = rng.choice([-1.0, -0.4, 0.2, 0.9], THREADS, p=[0.3, 0.3, 0.25, 0.15])
y, x = np.mgrid[0:N, 0:N]
ix, iy = x // cell, y // cell
over = (ix + iy) % 2 == 0                    # plain weave: which thread is on top in this cell
tone = np.where(over, warp[ix], weft[iy])
# thread shading: rounded across the thread, darker at the cell edges
fx, fy = (x % cell) / cell, (y % cell) / cell
shade = np.where(over, np.sin(np.pi * fx), np.sin(np.pi * fy)) ** 0.6
# slow periodic variation (fabric is never perfectly even)
slow = 0.5 * np.sin(2 * np.pi * (3 * x / N + 2 * y / N)) + 0.5 * np.sin(2 * np.pi * (-2 * x / N + 5 * y / N))
t = 0.13 * tone + 0.10 * (shade - 0.7) + 0.02 * slow
h = base.lstrip("#"); rgb = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float)
img = np.clip(rgb[None, None, :] * (1 + t[..., None]), 0, 255).astype(np.uint8)[..., ::-1]
img = cv2.GaussianBlur(img, (0, 0), 0.6)
cv2.imwrite(out, img)
cv2.imwrite(out.replace(".png", "_zoom.jpg"), cv2.resize(img[:256, :256], (512, 512), interpolation=cv2.INTER_NEAREST))
m = img.reshape(-1, 3).mean(0); print(f"saved {out}: 1024x1024 = 200x200 mm, mean #{int(m[2]):02X}{int(m[1]):02X}{int(m[0]):02X}")
