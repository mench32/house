# -*- coding: utf-8 -*-
"""Раскрой ЛДСП 2800×2070×18, v12 (шкаф 814: слева 340, справа 420, под общей полкой 1258, наверху две переставные полки; внутри белый): раскладка задана вручную деревом гильотинных резов,
цель — всё, что можно, на первый лист, чтобы на втором остался один большой цельный кусок.
Координаты: x — вдоль 2800 (волокна), y — вдоль 2070; 0 — угол после обреза кромки листа.
Дерево: S(dir, [(размер, узел), ...]) — dir 'y': продольные резы (полосы вдоль листа),
'x': поперечные резы; остаток после последнего куска — обрезок. P(ключ) — деталь; если
кусок больше детали, её доводят резами (поперёк, потом вдоль). Белый (в данных ключ grey — как раньше) можно поворачивать."""
import json, sys

SHEET_L, SHEET_W = 2800, 2070
TRIM, KERF = 10, 4
UL, UW = SHEET_L - 2 * TRIM, SHEET_W - 2 * TRIM

# (название, изделие, длина вдоль волокон, ширина, шт, кромка, волокна в изделии) — размеры для распила
WOOD = [
    ("Боковина", "Шкаф", 2238.5, 710.5, 2, "перед + верх", "вертикально"),
    ("Дверь правая", "Шкаф", 2231, 399, 1, "4 стороны", "вертикально"),
    ("Дверь левая", "Шкаф", 2231, 400, 1, "4 стороны", "вертикально"),
    ("Верх", "Обувница", 717, 168.5, 1, "перед + 2 торца", "вдоль длины"),
    ("Боковина", "Обувница", 789.5, 168.5, 2, "перед + низ", "вертикально"),
    ("Полка", "Обувница", 684, 168.5, 1, "перед", "вдоль длины"),
    ("Дно", "Обувница", 684, 167, 1, "перед + зад", "вдоль длины"),
    ("Дверь", "Обувница", 677, 327, 2, "4 стороны + скос 40×40", "горизонтально"),
    ("Фасад", "Посудомойка", 774, 606, 1, "4 стороны", "вертикально (774 — высота)"),
]
GREY = [
    ("Задняя стенка", "Шкаф", 2222, 778, 1, "нет", "—"),
    ("Верх", "Шкаф", 778, 710.5, 1, "перед (778), дерево", "—"),
    ("Дно", "Шкаф", 778, 682.5, 1, "перед (778), дерево", "—"),
    ("Полка общая", "Шкаф", 778, 662.5, 1, "перед (778), белая", "—"),
    ("Перегородка", "Шкаф", 1258, 662.5, 1, "перед (1258), белая", "—"),
    ("Полка подвижная", "Шкаф", 338, 662.5, 4, "перед (338), белая", "—"),
    ("Полка верхняя", "Шкаф", 776, 662.5, 2, "перед (776), белая", "—"),
]

def S(d, items): return {"split": d, "items": items}
def P(key): return {"part": key}

X, Y = "x", "y"
LAYOUT = {
    "wood": [
        # лист 1: обе боковины шкафа + полоса 606: фасад посудомойки, за ним двери обувницы и её боковины
        S(Y, [(710.5, P("Шкаф/Боковина 1")),
              (710.5, P("Шкаф/Боковина 2")),
              (606, S(X, [(774, P("Посудомойка/Фасад")),
                          (2002, S(Y, [(327, S(X, [(677, P("Обувница/Дверь 1")), (677, P("Обувница/Дверь 2"))])),
                                       (168.5, S(X, [(789.5, P("Обувница/Боковина 1")), (789.5, P("Обувница/Боковина 2"))]))]))]))]),
        # лист 2: двери шкафа + верх, полка и дно обувницы; ниже — цельный остаток
        S(Y, [(400, P("Шкаф/Дверь левая")),
              (399, P("Шкаф/Дверь правая")),
              (168.5, S(X, [(717, P("Обувница/Верх")), (684, P("Обувница/Полка")), (684, P("Обувница/Дно"))]))]),
    ],
    "grey": [
        # лист 1: всё, кроме верхних полок (перегородка не длиннее 1268, см. ../15_raskroj_v9/one_sheet_check.py)
        S(Y, [(778, S(X, [(2222, P("Шкаф/Задняя стенка")), (338, P("Шкаф/Полка подвижная 1"))])),
              (1268, S(X, [(710.5, S(Y, [(778, P("Шкаф/Верх")), (338, P("Шкаф/Полка подвижная 2"))])),
                           (682.5, S(Y, [(778, P("Шкаф/Дно")), (338, P("Шкаф/Полка подвижная 3"))])),
                           (662.5, S(Y, [(778, P("Шкаф/Полка общая")), (338, P("Шкаф/Полка подвижная 4"))])),
                           (662.5, P("Шкаф/Перегородка"))]))]),
        # лист 2: две верхние полки столбиком у края, остальное — цельный остаток
        S(X, [(662.5, S(Y, [(776, P("Шкаф/Полка верхняя 1")), (776, P("Шкаф/Полка верхняя 2"))]))]),
    ],
}

def expand(parts, mat):
    out = {}
    for name, item, l, w, n, edge, grain in parts:
        for i in range(n):
            tag = f"{name}{' ' + str(i + 1) if n > 1 else ''}"
            out[f"{item}/{tag}"] = {"name": name, "item": item, "tag": tag, "l": l, "w": w,
                                    "edge": edge, "grain": grain, "mat": mat}
    return out

def f(v): return (f"{v:.1f}".rstrip("0").rstrip(".")).replace(".", ",")

class Sheet:
    def __init__(self, parts, rotate):
        self.parts, self.rotate = parts, rotate
        self.placed, self.cuts, self.offcuts = [], [], []

    def cut(self, d, at, a0, a1, stage):          # d 'y': линия вдоль x на y=at+KERF/2
        self.cuts.append({"dir": d, "at": at + KERF / 2, "from": a0, "to": a1, "stage": stage})

    def rest(self, x, y, w, h):
        if w > 0.5 and h > 0.5:
            self.offcuts.append({"x": x, "y": y, "L": round(w, 1), "W": round(h, 1)})

    def leaf(self, key, x, y, w, h, stage):
        p = self.parts.pop(key)                    # KeyError — детали нет или поставлена дважды
        if p["l"] <= w + 1e-6 and p["w"] <= h + 1e-6:
            L, W, rot = p["l"], p["w"], False
        elif self.rotate and p["w"] <= w + 1e-6 and p["l"] <= h + 1e-6:
            L, W, rot = p["w"], p["l"], True
        else:
            raise ValueError(f"{key} {p['l']}×{p['w']} не влезает в {w}×{h}")
        self.placed.append({**p, "x": x, "y": y, "L": L, "W": W, "rot": rot})
        trims = []
        if w - L > 0.5:
            self.cut("x", x + L, y, y + h, stage); self.rest(x + L + KERF, y, w - L - KERF, h); trims.append("поперёк")
        if h - W > 0.5:
            self.cut("y", y + W, x, x + L, stage + (1 if trims else 0)); self.rest(x, y + W + KERF, L, h - W - KERF); trims.append("вдоль")
        dims = f"{f(L)} × {f(W)}" if not rot else f"{f(W)} × {f(L)} (повёрнута)"
        txt = f"{p['item']} · {p['tag']}, {f(p['l'])} × {f(p['w'])}"
        if trims:
            txt += f" — довести до {f(L)} × {f(W)}" if not rot else f" — довести (лежит повёрнутой)"
        return {"text": txt}

    def node(self, n, x, y, w, h, stage):
        if "part" in n:
            return self.leaf(n["part"], x, y, w, h, stage)
        d, items = n["split"], n["items"]
        span = h if d == "y" else w
        cur, kids = 0.0, []
        for i, (size, child) in enumerate(items):
            if cur + size > span + 1e-6:
                raise ValueError(f"не влезает: {cur}+{size} > {span}")
            cx, cy, cw, ch = (x, y + cur, w, size) if d == "y" else (x + cur, y, size, h)
            sub = self.node(child, cx, cy, cw, ch, stage + 1)
            label = (f"полоса {f(size)}" if d == "y" else f"кусок {f(size)}")
            kids.append({"text": f"{label}: {sub['text']}" if "children" not in sub else f"{label}, дальше:",
                         "children": sub.get("children")})
            end = cur + size
            if span - end > 0.5:
                self.cut(d, (y if d == "y" else x) + end, (x if d == "y" else y), (x + w if d == "y" else y + h), stage)
            cur = end + KERF
        if span - cur > 0.5:
            if d == "y": self.rest(x, y + cur, w, span - cur)
            else: self.rest(x + cur, y, span - cur, h)
        head = "Продольные резы (вдоль листа)" if d == "y" else "Поперечные резы"
        return {"text": head, "children": kids}

def build(mat, parts_def, rotate):
    pool = expand(parts_def, mat)
    sheets = []
    for tree in LAYOUT[mat]:
        sh = Sheet(pool, rotate)
        steps = sh.node(tree, 0, 0, UL, UW, 1)
        area = sum(q["L"] * q["W"] for q in sh.placed)
        big = max(sh.offcuts, key=lambda o: o["L"] * o["W"])
        sheets.append({"parts": sh.placed, "cuts": sh.cuts, "offcuts": sh.offcuts, "steps": steps,
                       "fill": round(area / (SHEET_L * SHEET_W) * 100, 1), "biggest": big})
    if pool:
        raise ValueError(f"не размещены: {list(pool)}")
    return sheets

def check(sheets):
    for si, sh in enumerate(sheets, 1):
        ps = sh["parts"]
        for q in ps:
            assert q["x"] >= 0 and q["y"] >= 0 and q["x"] + q["L"] <= UL + 1e-6 and q["y"] + q["W"] <= UW + 1e-6, q
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                gap_x = max(b["x"] - (a["x"] + a["L"]), a["x"] - (b["x"] + b["L"]))
                gap_y = max(b["y"] - (a["y"] + a["W"]), a["y"] - (b["y"] + b["W"]))
                assert max(gap_x, gap_y) >= KERF - 1e-6, (si, a["tag"], b["tag"], gap_x, gap_y)

res = {"sheet": [SHEET_L, SHEET_W], "trim": TRIM, "kerf": KERF,
       "wood": build("wood", WOOD, False), "grey": build("grey", GREY, True),
       "parts": {"wood": WOOD, "grey": GREY}}
check(res["wood"]); check(res["grey"])
json.dump(res, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
for mat in ("wood", "grey"):
    for i, sh in enumerate(res[mat], 1):
        b = sh["biggest"]
        print(f"{mat} лист {i}: заполнение {sh['fill']} %, деталей {len(sh['parts'])}, "
              f"самый большой остаток {f(b['L'])} × {f(b['W'])} ({b['L'] * b['W'] / 1e6:.2f} м²)")
