"""Stage 3: extract clean scan (no annotations), deskew, crop apartment 205, enhance."""
import sys, pathlib, json, fitz, cv2, numpy as np

pdf, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
out.mkdir(parents=True, exist_ok=True)
doc = fitz.open(pdf); page = doc[0]

# 1. Raw embedded scan (annotations = green box + "205" labels are NOT in it)
xref = page.get_images(full=True)[0][0]
raw = doc.extract_image(xref)
img = cv2.imdecode(np.frombuffer(raw["image"], np.uint8), cv2.IMREAD_COLOR)
H, W = img.shape[:2]
cv2.imwrite(str(out / "00_scan_raw.png"), img)

# Green annotation rect (PDF points) -> scan pixels; used to locate the apartment
annot = next(a for a in page.annots() if a.type[1] == "Square")
sx, sy = W / page.rect.width, H / page.rect.height
ax0, ay0, ax1, ay1 = (annot.rect.x0 * sx, annot.rect.y0 * sy, annot.rect.x1 * sx, annot.rect.y1 * sy)

# 2. Skew from long horizontal/vertical lines
gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
L = cv2.HoughLinesP(((gray < 160) * 255).astype(np.uint8), 1, np.pi / 7200, 200,
                    minLineLength=600, maxLineGap=5).reshape(-1, 4)
angs, wts = [], []
for x1, y1, x2, y2 in L:
    a = np.degrees(np.arctan2(y2 - y1, x2 - x1))
    if abs(a) < 3: angs.append(a)
    elif abs(abs(a) - 90) < 3: angs.append(a - np.sign(a) * 90)
    else: continue
    wts.append(np.hypot(x2 - x1, y2 - y1))
skew = float(np.average(angs, weights=wts))

# 3. Rotate whole page around centre to remove skew
M = cv2.getRotationMatrix2D((W / 2, H / 2), skew, 1.0)
rot = cv2.warpAffine(img, M, (W, H), flags=cv2.INTER_CUBIC, borderValue=(255, 255, 255))
def tf(x, y): return M @ np.array([x, y, 1.0])

# 4. Crop: apartment box + margin to include grid bubbles and dimension chains (top & left)
c = np.array([tf(ax0, ay0), tf(ax1, ay0), tf(ax0, ay1), tf(ax1, ay1)])
pad_l, pad_t, pad_r, pad_b = 1150, 620, 250, 250   # px; left/top hold dims + axis bubbles
x0 = int(max(c[:, 0].min() - pad_l, 0)); y0 = int(max(c[:, 1].min() - pad_t, 0))
x1 = int(min(c[:, 0].max() + pad_r, W)); y1 = int(min(c[:, 1].max() + pad_b, H))
crop = rot[y0:y1, x0:x1]
cv2.imwrite(str(out / "01_crop_color.png"), crop)

# 5. Enhance: gray, background flatten, contrast
g = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
bg = cv2.medianBlur(cv2.dilate(g, np.ones((7, 7), np.uint8)), 31)
flat = cv2.divide(g, bg, scale=255)
clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(flat)
cv2.imwrite(str(out / "02_crop_gray.png"), clahe)
_, bw = cv2.threshold(flat, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
cv2.imwrite(str(out / "03_crop_bw.png"), bw)

# Apartment boundary in crop coords (for later stages)
apt = [[float(p[0] - x0), float(p[1] - y0)] for p in c]
meta = {"scan_px": [W, H], "dpi": 300, "skew_deg": skew, "lines_used": len(angs),
        "crop_in_rotated_page_px": [x0, y0, x1, y1], "crop_size_px": [x1 - x0, y1 - y0],
        "apartment_box_corners_in_crop_px": apt,
        "nominal_mm_per_px_at_1_100": 25.4 / 300 * 100}
(out / "meta.json").write_text(json.dumps(meta, indent=2))
print(json.dumps(meta, indent=2))

# Small preview with apartment box outlined
pv = crop.copy()
xs, ys = [p[0] for p in apt], [p[1] for p in apt]
cv2.rectangle(pv, (int(min(xs)), int(min(ys))), (int(max(xs)), int(max(ys))), (0, 160, 0), 6)
s = 1600 / pv.shape[1]
cv2.imwrite(str(out / "preview.jpg"), cv2.resize(pv, None, fx=s, fy=s, interpolation=cv2.INTER_AREA))
