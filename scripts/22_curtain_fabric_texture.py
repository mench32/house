"""Seamless smooth blackout-curtain fabric (IKEA MAJGULL-like), generated: very fine even weave, no visible stripes.

    python scripts/22_curtain_fabric_texture.py OUT.jpg BASE_HEX
Image 512×512 covers 120 × 120 mm (texture_size_mm). Periodic noise → seamless.
"""
import sys, cv2, numpy as np
out, base = sys.argv[1], sys.argv[2].lstrip("#")
N = 512; rng = np.random.default_rng(205)
def noise(sx, sy):                                       # периодический шум: размытие с переносом через край
    n = np.tile(rng.standard_normal((N, N)), (3, 3)); n = cv2.GaussianBlur(n, (0, 0), sigmaX=sx, sigmaY=sy)[N:2 * N, N:2 * N]
    return (n - n.mean()) / n.std()
y, x = np.mgrid[0:N, 0:N]
weave = np.sin(2 * np.pi * x * 128 / N) * np.sin(2 * np.pi * y * 128 / N)
t = 0.016 * noise(0.8, 5) + 0.016 * noise(5, 0.8) + 0.012 * noise(0.7, 0.7) + 0.012 * weave     # нити вдоль, поперёк, ворс, переплетение
rgb = np.array([int(base[i:i + 2], 16) for i in (0, 2, 4)], float)
img = np.clip(rgb * (1 + t[..., None]), 0, 255).astype(np.uint8)[..., ::-1]
cv2.imwrite(out, img, [cv2.IMWRITE_JPEG_QUALITY, 88]); print("saved", out)
