"""Seamless countertop texture from the user's photo (photos/countertop.png).

The photo HEIGHT = the countertop depth (wall → front edge, 600 mm); photo width ≈ 600 * w/h mm along the wall.
- flatten the lighting gradient (photo is darker towards the front edge)
- rotate so that image X = depth, wall side at image x = 0 (the slab gets local UVs: u = distance from wall)
- along the wall: photo + its mirror → seamless repetition along the countertop (no repeat across the depth)
    python scripts/12_countertop_texture.py SRC OUT
Prints texture_size_mm for 50_finish.yaml.
"""
import sys, cv2, numpy as np
src, out = sys.argv[1], sys.argv[2]
im = cv2.imread(src).astype(np.float32)
h, w = im.shape[:2]
mean = im.reshape(-1, 3).mean(0)
im = im / np.maximum(cv2.GaussianBlur(im, (0, 0), 120), 1) * mean       # flatten lighting
im = cv2.rotate(im, cv2.ROTATE_90_COUNTERCLOCKWISE)                     # photo top (wall) → image left
tile = np.vstack([im, im[::-1]])
tile = np.clip(tile, 0, 255).astype(np.uint8)
H, W = tile.shape[:2]
scale = 1792 / W
tile = cv2.resize(tile, (1792, int(round(H * scale))), interpolation=cv2.INTER_AREA)
cv2.imwrite(out, tile)
along = 600 * w / h
print(f"saved {out}: {tile.shape[1]}x{tile.shape[0]}  texture_size_mm: [600, {2 * along:.0f}]")
m = tile.reshape(-1, 3).mean(0); print(f"mean #{int(m[2]):02X}{int(m[1]):02X}{int(m[0]):02X}")
