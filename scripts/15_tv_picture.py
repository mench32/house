"""Colourful picture for the switched-on TV screen (generated): sunset over mountains and a lake, 16:9.

    python scripts/15_tv_picture.py OUT
Image 1920×1080 is stretched over the whole screen (material texture_size_mm = screen size, texture_origin_mm = its
lower-left corner). Not seamless: shown once. Deterministic (fixed seed) → rebuilds give the same picture.
"""
import sys, numpy as np
from PIL import Image, ImageFilter

out = sys.argv[1]
W, H = 1920, 1080
HZ = int(H * 0.62)                            # horizon (rows from the top)
y, x = np.mgrid[0:H, 0:W].astype(float)


def lerp_stops(t, stops):
    """t 0…1 → colour along [(t, (r, g, b)), …]."""
    t = np.clip(t, 0, 1)
    ts = np.array([s[0] for s in stops]); cs = np.array([s[1] for s in stops], float)
    return np.stack([np.interp(t, ts, cs[:, k]) for k in range(3)], -1)


# sky: deep violet at the top → magenta → orange → warm yellow at the horizon
sky = lerp_stops(y / HZ, [(0, (28, 20, 78)), (0.35, (120, 40, 140)), (0.62, (236, 82, 112)),
                          (0.85, (255, 150, 70)), (1, (255, 214, 120))])
img = sky.copy()

# sun: bright disc + wide glow, low over the horizon slightly right of centre
sx, sy, sr = W * 0.6, HZ - 120, 95
d = np.hypot(x - sx, y - sy)
glow = np.exp(-(d / 420) ** 2)[..., None]
img = img + glow * (np.array([255, 190, 110]) - img) * 0.55
img = np.where((d < sr)[..., None], np.array([255, 244, 200], float), img)

# a few soft clouds: horizontal streaks lit from below
for cy, cx, cw, ch in [(180, 420, 520, 18), (260, 1380, 640, 22), (330, 760, 420, 14), (120, 1600, 380, 12)]:
    m = np.exp(-((x - cx) / cw) ** 2 - ((y - cy) / ch) ** 2)[..., None]
    img = img + m * (np.array([255, 170, 150]) - img) * 0.7


def ridge(base, amp, octaves, seed):
    """1D fractal ridge line (row of the top of a mountain range for every column)."""
    r = np.random.default_rng(seed); line = np.zeros(W)
    for k in range(octaves):
        f = 2 ** k; ph = r.uniform(0, 2 * np.pi, 3)
        line += amp / f * (np.sin(np.arange(W) / W * 2 * np.pi * f * 1.3 + ph[0])
                           + 0.5 * np.sin(np.arange(W) / W * 2 * np.pi * f * 2.7 + ph[1]))
    return base - np.abs(line)


# mountain ranges: far → near, colours from hazy pink-violet to deep indigo
for base, amp, col, seed in [(HZ - 60, 150, (150, 80, 140), 1), (HZ - 20, 120, (96, 48, 112), 2),
                             (HZ + 4, 80, (52, 30, 82), 3)]:
    top = ridge(base, amp, 6, seed)
    mask = (y >= top[None, :]) & (y < HZ)
    shade = np.clip((y - (base - amp)) / (2 * amp + 60), 0, 1)[..., None]   # a bit darker downwards (by row, no streaks)
    c = np.array(col, float) * (1 - 0.25 * shade)
    img = np.where(mask[..., None], c, img)

# lake: mirrored upper part, darkened and tinted, with horizontal ripples
yy = np.clip(2 * HZ - y, 0, H - 1).astype(int)
refl = img[yy, x.astype(int)]
ripple = 0.85 + 0.15 * np.sin(y * 0.9 + np.sin(x / 37) * 2)[..., None]
water = refl * 0.72 * ripple + np.array([10, 20, 60]) * 0.28
img = np.where((y >= HZ)[..., None], water, img)
# sun path on the water: bright broken strip under the sun
path = np.exp(-((x - sx) / (50 + (y - HZ) * 0.45)) ** 2) * np.exp(-(y - HZ) / 260) * (y >= HZ)
path = (path * (0.55 + 0.45 * np.sin(y * 0.9 + np.sin(x / 23) * 3)) ** 2)[..., None]
img = img + path * (np.array([255, 220, 150]) - img)

# near shore: dark silhouette band with a couple of pine trees on the left
shore = HZ + 300 + 25 * np.sin(np.arange(W) / 140)
img = np.where((y >= shore[None, :])[..., None], np.array([20, 14, 36], float), img)
for tx, th in [(150, 420), (240, 330), (330, 380)]:
    tri = (y > shore[tx] - th) & (y < shore[tx]) & (np.abs(x - tx) < (y - (shore[tx] - th)) * 0.22)
    img = np.where(tri[..., None], np.array([16, 12, 30], float), img)

im = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
im.save(out)
print("saved", out, im.size)
