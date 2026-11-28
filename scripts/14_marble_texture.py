"""Seamless marble-look texture (countertop + backsplash) from the user's photo (photos/kitchen_backsplash.png).

The photo shows the backsplash between the countertop (grey strip at the bottom) and the upper cabinets.
- crop the edges: countertop strip at the bottom, dark columns at the sides
- flatten the strong left→right lighting gradient, keep the light (well-lit) colour of the stone
- slightly lift the veins (local contrast)
- make it seamless in both directions: cross-fade with a copy shifted by half (no mirroring → no V-shaped veins)
    python scripts/14_marble_texture.py SRC OUT [photo_height_mm]
Also writes OUT with suffix _top: the same texture turned 90° for the countertop (countertop UVs: image X = depth
from the wall, image Y = along the wall → the long side of the photo runs along the countertop).
Prints texture_size_mm for 50_finish.yaml (photo height ≈ backsplash height, default 550 mm).
"""
import sys, cv2, numpy as np

src, out = sys.argv[1], sys.argv[2]
photo_h_mm = float(sys.argv[3]) if len(sys.argv) > 3 else 550.0
im0 = cv2.imread(src).astype(np.float32)
H0, W0 = im0.shape[:2]
T, B, L, R = 45, 30, 12, 20                                   # crop, px (top: darker band under the cabinets)
im = im0[T:H0 - B, L:W0 - R]
h, w = im.shape[:2]

light = cv2.GaussianBlur(im, (0, 0), 140)                    # lighting = very low frequencies
target = np.percentile(light.reshape(-1, 3), 85, axis=0)      # colour of the well-lit part
im = im / np.maximum(light, 1) * target
for ax in (0, 1):                                             # remaining row / column banding
    prof = im.mean(axis=1 - ax, keepdims=True).mean(2, keepdims=True)
    k = np.ones(61) / 61
    sm = np.convolve(np.pad(prof.ravel(), 30, mode="edge"), k, mode="valid").reshape(prof.shape)
    im = im / sm * sm.mean()

base = cv2.GaussianBlur(im, (0, 0), 6)
im = base + (im - base) * 1.25                                # veins a bit more visible

def seamless(a, axis):
    n = a.shape[axis]
    t = np.abs(np.linspace(-1, 1, n))                         # 1 at the edges, 0 in the middle
    wgt = np.clip((t - 0.55) / 0.45, 0, 1) ** 1.5             # edges come from the shifted copy
    wgt = wgt.reshape((-1, 1, 1) if axis == 0 else (1, -1, 1))
    return a * (1 - wgt) + np.roll(a, n // 2, axis=axis) * wgt

im = seamless(seamless(im, 1), 0)
im = np.clip(im, 0, 255).astype(np.uint8)
OW = 2048
im = cv2.resize(im, (OW, int(round(h * OW / w))), interpolation=cv2.INTER_CUBIC)
cv2.imwrite(out, im)
top = out.rsplit(".", 1)[0] + "_top." + out.rsplit(".", 1)[1]
cv2.imwrite(top, cv2.rotate(im, cv2.ROTATE_90_CLOCKWISE))
mm_per_px = photo_h_mm / H0
print(f"saved {out}: {im.shape[1]}x{im.shape[0]}  texture_size_mm: [{w * mm_per_px:.0f}, {h * mm_per_px:.0f}]")
print(f"saved {top}: texture_size_mm: [{h * mm_per_px:.0f}, {w * mm_per_px:.0f}]")
m = im.reshape(-1, 3).mean(0); print(f"mean #{int(m[2]):02X}{int(m[1]):02X}{int(m[0]):02X}")
