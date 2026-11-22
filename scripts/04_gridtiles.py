"""Stage 4 helper: zoomed tiles with a cm grid (origin = axis 1A / axis A)."""
import sys, cv2, numpy as np, pathlib
g = cv2.imread("stages/03_crop/02_crop_gray.png", 0)
GX, GXc = [1198, 1581, 1969, 2423], [0, 325, 655, 1040]
GY, GYc = [765, 1301, 1781], [0, 450, 855]
def lin(v, P, C):
    P, C = np.array(P, float), np.array(C, float)
    if v < P[0]: return C[0] + (v-P[0])*(C[1]-C[0])/(P[1]-P[0])
    if v > P[-1]: return C[-1] + (v-P[-1])*(C[-1]-C[-2])/(P[-1]-P[-2])
    return float(np.interp(v, P, C))
px = lambda c: lin(c, GXc, GX); py = lambda c: lin(c, GYc, GY)
out = pathlib.Path(sys.argv[1]); out.mkdir(parents=True, exist_ok=True)
import os; S = float(os.environ.get("S", "2.0"))
def tile(name, x0c, y0c, x1c, y1c):
    X0, Y0, X1, Y1 = int(px(x0c)), int(py(y0c)), int(px(x1c)), int(py(y1c))
    t = cv2.cvtColor(cv2.resize(g[Y0:Y1, X0:X1], None, fx=S, fy=S, interpolation=cv2.INTER_CUBIC), cv2.COLOR_GRAY2BGR)
    M = 40; c = np.full((t.shape[0]+M, t.shape[1]+M, 3), 255, np.uint8); c[M:, M:] = t
    for xc in range(int(x0c)//10*10, int(x1c)+1, 10):
        X = int((px(xc)-X0)*S)+M
        if X < M: continue
        major = xc % 50 == 0
        cv2.line(c, (X, M), (X, c.shape[0]), (0, 0, 255) if major else (180, 180, 255), 1)
        if major: cv2.putText(c, str(xc), (X-14, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 200), 1)
    for yc in range(int(y0c)//10*10, int(y1c)+1, 10):
        Y = int((py(yc)-Y0)*S)+M
        if Y < M: continue
        major = yc % 50 == 0
        cv2.line(c, (M, Y), (c.shape[1], Y), (0, 0, 255) if major else (180, 180, 255), 1)
        if major: cv2.putText(c, str(yc), (2, Y+5), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (0, 0, 200), 1)
    cv2.imwrite(str(out / f"{name}.png"), c)
for a in sys.argv[2:]:
    n, *v = a.split(":"); tile(n, *map(float, v))
