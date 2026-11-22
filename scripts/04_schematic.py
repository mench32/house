"""Stage 4: draw takeoff (data/apt205_takeoff.json) over the scan for visual check."""
import json, cv2, numpy as np, sys
T = json.load(open("data/apt205_takeoff.json"))
g = cv2.imread("stages/03_crop/02_crop_gray.png", 0)
GX, GXc = [1198, 1581, 1969, 2423], [0, 325, 655, 1040]
GY, GYc = [765, 1301, 1781], [0, 450, 855]
def lin(v, P, C):
    P, C = np.array(P, float), np.array(C, float)
    if v < P[0]: return C[0] + (v-P[0])*(C[1]-C[0])/(P[1]-P[0])
    if v > P[-1]: return C[-1] + (v-P[-1])*(C[-1]-C[-2])/(P[-1]-P[-2])
    return float(np.interp(v, P, C))
X0, Y0 = int(lin(-80, GXc, GX)), int(lin(-160, GYc, GY)); X1, Y1 = int(lin(1110, GXc, GX)), int(lin(900, GYc, GY))
S = 1.2
P = lambda xc, yc: (int((lin(xc, GXc, GX)-X0)*S), int((lin(yc, GYc, GY)-Y0)*S))
base = cv2.cvtColor(cv2.resize(g[Y0:Y1, X0:X1], None, fx=S, fy=S), cv2.COLOR_GRAY2BGR)
base = cv2.addWeighted(base, 0.55, np.full_like(base, 255), 0.45, 0)
ov = base.copy()
col = {"ext": (60, 60, 200), "int": (200, 120, 40), "party": (120, 60, 160)}
for w in T["walls"]:
    cv2.rectangle(ov, P(w["x"][0], w["y"][0]), P(w["x"][1], w["y"][1]), col[w["type"]], -1)
for e in T["open_edges"]:
    cv2.rectangle(ov, P(e["x"][0], e["y"][0]), P(e["x"][1], e["y"][1]), (0, 170, 255), -1)
img = cv2.addWeighted(ov, 0.55, base, 0.45, 0)
wall = {w["id"]: w for w in T["walls"]}
for o in T["openings"]:
    w = wall[o["wall"]]
    if o["along"] == "x": a, b = P(o["from"], w["y"][0]), P(o["to"], w["y"][1])
    else: a, b = P(w["x"][0], o["from"]), P(w["x"][1], o["to"])
    c = (0, 200, 0) if o["type"].startswith("window") else (0, 140, 255) if "sliding" in o["type"] else (0, 0, 0)
    cv2.rectangle(img, a, b, (255, 255, 255), -1); cv2.rectangle(img, a, b, c, 3)
    cv2.putText(img, o["id"], (min(a[0], b[0]) + 2, min(a[1], b[1]) - 4), cv2.FONT_HERSHEY_SIMPLEX, 0.6, c, 2)
for r in T["rooms"]:
    rects = r.get("rects") or [[r["x"][0], r["y"][0], r["x"][1], r["y"][1]]]
    for x0c, y0c, x1c, y1c in rects:
        cv2.rectangle(img, P(x0c, y0c), P(x1c, y1c), (0, 150, 0), 1)
    x0c, y0c, x1c, y1c = rects[0]
    (x0, y0), (x1, y1) = P(x0c, y0c), P(x1c, y1c)
    cx, cy = (x0 + x1)//2, (y0 + y1)//2
    lines = [r["id"], r["label"].replace("×", "x").replace("—", "-").split(" (")[0], f'{r.get("area_m2", "")} m2']
    for i, t in enumerate(lines):
        cv2.putText(img, t, (cx - 60, cy - 14 + 24*i), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 0) if i == 0 else (0, 110, 0), 2)
for n, xc in T["grid"]["x"].items():
    cv2.putText(img, n, (P(xc, 0)[0]-12, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
for n, yc in T["grid"]["y"].items():
    cv2.putText(img, {"Γ": "G"}.get(n, n), (4, P(0, yc)[1]+8), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2)
cv2.imwrite("stages/04_dims/schematic.png", img)
print(img.shape)
