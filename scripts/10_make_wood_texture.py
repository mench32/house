"""Generate a seamless light-oak wood texture (vertical grain).

    python scripts/10_make_wood_texture.py OUT BASE_HEX [SEED]
Image 1024×1024 covers 600 × 1200 mm (texture_size_mm in 50_finish.yaml): grain runs along the image height.
Seamless: all noise is built from periodic functions of the pixel coordinates.
"""
import sys, numpy as np, cv2
out, base = sys.argv[1], sys.argv[2]
rng = np.random.default_rng(int(sys.argv[3]) if len(sys.argv) > 3 else 7)
N = 1024
y, x = np.mgrid[0:N, 0:N] / N                       # 0..1, periodic domain

def pnoise(fx, fy, octaves):
    """Periodic value noise: sum of random-phase sinusoids with integer frequencies (tiles seamlessly)."""
    v = np.zeros((N, N))
    for k in range(octaves):
        a, b = rng.integers(1, fx * 2 ** k + 1), rng.integers(0, fy * 2 ** k + 1)
        v += np.sin(2 * np.pi * (a * x + b * y) + rng.uniform(0, 2 * np.pi)) / (1.6 ** k)
    return v / np.abs(v).max()

warp = 0.006 * pnoise(2, 1, 3)                       # very gentle waviness (straight veneer)
grain = np.sin(2 * np.pi * (26 * (x + warp)) + 1.2 * pnoise(6, 1, 2))
fine = np.sin(2 * np.pi * (110 * (x + 0.7 * warp)) + 0.8 * pnoise(12, 1, 2))
streak = np.clip(pnoise(9, 1, 3), 0, None) ** 3       # occasional darker streaks
plank = pnoise(1, 1, 2)                              # slow tone variation
t = 0.35 * grain + 0.15 * fine - 0.45 * streak + 0.25 * plank
t = (t - t.min()) / (t.max() - t.min()) - 0.5       # −0.5 … 0.5

h = base.lstrip("#"); rgb = np.array([int(h[i:i + 2], 16) for i in (0, 2, 4)], float)
dark = rgb * np.array([0.80, 0.76, 0.72])            # darker, slightly redder streaks
light = np.minimum(rgb * 1.06, 255)
img = np.where(t[..., None] < 0, rgb + (dark - rgb) * (-t[..., None] * 2), rgb + (light - rgb) * (t[..., None] * 2))
img = np.clip(img, 0, 255).astype(np.uint8)[..., ::-1]   # RGB → BGR
cv2.imwrite(out, img)
cv2.imwrite(out.replace(".png", "_repeat2x2.jpg"), cv2.resize(np.tile(img, (2, 2, 1)), (800, 800), interpolation=cv2.INTER_AREA))
print(f"saved {out} ({N}x{N}, 600x1200 mm, base {base})")
