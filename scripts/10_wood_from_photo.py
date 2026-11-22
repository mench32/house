"""Make a seamless door-wood texture from the user's real photo (photos/wood_door_sample.png).

    python scripts/10_wood_from_photo.py SRC OUT
- the photo is a wide, short strip with VERTICAL grain → keep orientation, stretch along the grain (×3)
- flatten slow brightness gradients of the photo (lighting), keep grain and colour
- horizontal seam: crossfade strip ends; vertical: stack shifted/flipped copies with crossfades, wrapped
Result 1024×1024 ≈ 900 × 1200 mm (texture_size_mm in 50_finish.yaml; scale is an estimate).
"""
import sys, cv2, numpy as np

src, out = sys.argv[1], sys.argv[2]
im = cv2.imread(src).astype(np.float32)                       # 650 w × 142 h, grain vertical
mean = im.reshape(-1, 3).mean(0)
im = im / np.maximum(cv2.GaussianBlur(im, (0, 0), 35), 1) * mean   # flatten lighting
im = cv2.resize(im, (im.shape[1], im.shape[0] * 3), interpolation=cv2.INTER_CUBIC)   # elongate grain


def seam_x(a, ov):
    """Make horizontally seamless: blend the right ov columns into the left ones, drop them."""
    w = a.shape[1]; r = np.linspace(0, 1, ov)[None, :, None]
    left = a[:, :ov] * r + a[:, w - ov:] * (1 - r)
    return np.hstack([left, a[:, ov:w - ov]])


strip = seam_x(im, 70)
W, h = strip.shape[1], strip.shape[0]

# vertical: 3 copies (shifted / flipped, grain stays vertical), crossfaded, wrapping top↔bottom
copies = [strip, np.roll(strip[:, ::-1], W // 3, axis=1), np.roll(strip[::-1], 2 * W // 3, axis=1)]
B = 60
step = h - B
H = step * len(copies)
img = np.zeros((H, W, 3), np.float32); wsum = np.zeros((H, 1, 1), np.float32)
ramp = np.ones(h, np.float32); ramp[:B] = np.linspace(0, 1, B); ramp[-B:] = np.linspace(1, 0, B)
for i, c in enumerate(copies):
    for k in range(h):
        y = (i * step + k) % H
        img[y] += c[k] * ramp[k]; wsum[y] += ramp[k]
img /= np.maximum(wsum, 1e-6)

tex = np.clip(cv2.resize(img, (1024, 1024), interpolation=cv2.INTER_CUBIC), 0, 255).astype(np.uint8)
cv2.imwrite(out, tex)
cv2.imwrite(out.replace(".png", "_repeat2x2.jpg"), cv2.resize(np.tile(tex, (2, 2, 1)), (800, 800), interpolation=cv2.INTER_AREA))
m = tex.reshape(-1, 3).mean(0)
print(f"saved {out}: 1024x1024 (from {W}x{H}), mean #{int(m[2]):02X}{int(m[1]):02X}{int(m[0]):02X}")
