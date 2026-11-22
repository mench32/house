"""Stage 4 helper: dark runs along scanlines, in cm from grid 1A (X→east) / A (Y→south)."""
import sys, cv2, numpy as np
g = cv2.imread("stages/03_crop/02_crop_gray.png", 0)
GX, GXc = [1198, 1581, 1969, 2423], [0, 325, 655, 1040]
GY, GYc = [765, 1301, 1781], [0, 450, 855]
def lin(v, P, C):
    P, C = np.array(P, float), np.array(C, float)
    if v < P[0]: return C[0] + (v-P[0])*(C[1]-C[0])/(P[1]-P[0])
    if v > P[-1]: return C[-1] + (v-P[-1])*(C[-1]-C[-2])/(P[-1]-P[-2])
    return float(np.interp(v, P, C))
def inv(c, P, C): return lin(c, C, P)
cx = lambda x: lin(x, GX, GXc); cy = lambda y: lin(y, GY, GYc)
px = lambda c: int(round(inv(c, GX, GXc))); py = lambda c: int(round(inv(c, GY, GYc)))
def runs(arr, thr=140):
    d = arr < thr; out = []; i = 0
    while i < len(d):
        if d[i]:
            j = i
            while j < len(d) and d[j]: j += 1
            out.append((i, j)); i = j
        else: i += 1
    return out
def row(ycm, x0=-40, x1=1080, band=2):
    y = py(ycm); a = g[y-band:y+band+1, px(x0):px(x1)].min(0)
    r = runs(a); base = px(x0)
    return [f"{cx(base+s):.0f}" + (f"–{cx(base+e):.0f}" if e-s > 3 else "") for s, e in r]
def col(xcm, y0=-30, y1=880, band=2):
    x = px(xcm); a = g[py(y0):py(y1), x-band:x+band+1].min(1)
    r = runs(a); base = py(y0)
    return [f"{cy(base+s):.0f}" + (f"–{cy(base+e):.0f}" if e-s > 3 else "") for s, e in r]
for arg in sys.argv[1:]:
    k, v = arg[0], float(arg[1:])
    print(f"{'ROW y' if k=='y' else 'COL x'}={v:g}cm:", " | ".join(row(v) if k == "y" else col(v)))
