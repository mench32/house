"""Stage 4 helper: detect axis-aligned line segments in apartment 205, express in cm from grid 1A / A."""
import sys, json, pathlib, cv2, numpy as np
d = pathlib.Path(sys.argv[1]); out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
g = cv2.imread(str(d / "02_crop_gray.png"), 0)
# Grid calibration (crop px) measured by projection; labelled distances in cm
GX = {"1A": 1198, "2A": 1581, "3A": 1969, "4": 2423}; GXcm = {"1A": 0, "2A": 325, "3A": 655, "4": 1040}
GY = {"A": 765, "B": 1301, "Γ": 1781};               GYcm = {"A": 0, "B": 450, "Γ": 855}
px2cmx = lambda x: float(np.interp(x, list(GX.values()), list(GXcm.values()), left=None, right=None)) if True else 0
def ix(x):  # piecewise-linear with extrapolation
    xs, cs = np.array(list(GX.values())), np.array(list(GXcm.values()))
    if x < xs[0]: return cs[0] + (x - xs[0]) * (cs[1] - cs[0]) / (xs[1] - xs[0])
    if x > xs[-1]: return cs[-1] + (x - xs[-1]) * (cs[-1] - cs[-2]) / (xs[-1] - xs[-2])
    return float(np.interp(x, xs, cs))
def iy(y):
    ys, cs = np.array(list(GY.values())), np.array(list(GYcm.values()))
    if y < ys[0]: return cs[0] + (y - ys[0]) * (cs[1] - cs[0]) / (ys[1] - ys[0])
    if y > ys[-1]: return cs[-1] + (y - ys[-1]) * (cs[-1] - cs[-2]) / (ys[-1] - ys[-2])
    return float(np.interp(y, ys, cs))
X0, Y0, X1, Y1 = 1140, 640, 2480, 1810
b = (g < 140).astype(np.uint8) * 255
roi = b[Y0:Y1, X0:X1]
segs = []
for axis, k in (("H", (61, 1)), ("V", (1, 61))):
    m = cv2.morphologyEx(roi, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, k))
    n, lab, st, _ = cv2.connectedComponentsWithStats(m)
    for i in range(1, n):
        x, y, w, h, a = st[i]
        if axis == "H" and h > 6: continue   # skip filled blobs; keep thin lines
        if axis == "V" and w > 6: continue
        segs.append({"axis": axis, "x0": int(x + X0), "y0": int(y + Y0), "x1": int(x + w + X0), "y1": int(y + h + Y0)})
for s in segs:
    if s["axis"] == "H":
        s["pos_cm"] = round(iy((s["y0"] + s["y1"]) / 2), 1); s["from_cm"] = round(ix(s["x0"]), 1); s["to_cm"] = round(ix(s["x1"]), 1)
    else:
        s["pos_cm"] = round(ix((s["x0"] + s["x1"]) / 2), 1); s["from_cm"] = round(iy(s["y0"]), 1); s["to_cm"] = round(iy(s["y1"]), 1)
segs.sort(key=lambda s: (s["axis"], s["pos_cm"], s["from_cm"]))
for i, s in enumerate(segs): s["id"] = f'{s["axis"]}{i}'
(out / "lines.json").write_text(json.dumps(segs, indent=1, ensure_ascii=False))
for s in segs: print(s["id"], s["pos_cm"], s["from_cm"], "→", s["to_cm"], f'len {s["to_cm"]-s["from_cm"]:.0f}')
# overlay
c = cv2.cvtColor(g, cv2.COLOR_GRAY2BGR)[Y0-40:Y1+40, X0-40:X1+40].copy()
for s in segs:
    col = (0, 0, 255) if s["axis"] == "H" else (255, 0, 0)
    cv2.rectangle(c, (s["x0"]-X0+40, s["y0"]-Y0+40), (s["x1"]-X0+40, s["y1"]-Y0+40), col, 2)
    tx, ty = (s["x0"]-X0+44, s["y0"]-Y0+36) if s["axis"] == "H" else (s["x0"]-X0+44, (s["y0"]+s["y1"])//2-Y0+40)
    cv2.putText(c, s["id"], (tx, ty), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
cv2.imwrite(str(out / "lines_overlay.png"), c)
