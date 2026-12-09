# -*- coding: utf-8 -*-
"""Раскрой ЛДСП 2800×2070: двухстадийный гильотинный (полосы вдоль листа → поперечные резы).
Длина детали — вдоль волокон (вдоль 2800). Серый — без рисунка, можно поворачивать."""
import json, sys

SHEET_L, SHEET_W = 2800, 2070
TRIM = 10            # обрез заводской кромки с каждой стороны
KERF = 4             # пропил
UL, UW = SHEET_L - 2 * TRIM, SHEET_W - 2 * TRIM

# (название, изделие, длина вдоль волокон, ширина, шт, кромка, волокна в изделии) — размеры для распила
WOOD = [
    ("Боковина", "Шкаф", 2238.5, 710.5, 2, "перед + верх", "вертикально"),
    ("Дверь правая", "Шкаф", 2231, 380, 1, "4 стороны", "вертикально"),
    ("Дверь левая", "Шкаф", 2231, 381, 1, "4 стороны", "вертикально"),
    ("Верх", "Обувница", 717, 168.5, 1, "перед + 2 торца", "вдоль длины"),
    ("Боковина", "Обувница", 789.5, 168.5, 2, "перед + низ", "вертикально"),
    ("Полка", "Обувница", 684, 168.5, 1, "перед", "вдоль длины"),
    ("Дверь", "Обувница", 677, 327, 2, "4 стороны + скос 40×40", "горизонтально"),
    ("Фасад", "Посудомойка", 774, 606, 1, "4 стороны", "вертикально (774 — высота)"),
]
GREY = [
    ("Задняя стенка", "Шкаф", 2222, 740, 1, "нет", "—"),
    ("Верх", "Шкаф", 740, 710.5, 1, "перед (740), дерево", "—"),
    ("Дно", "Шкаф", 740, 682.5, 1, "перед (740), дерево", "—"),
    ("Полка-ребро", "Шкаф", 740, 662.5, 1, "перед (740), серая", "—"),
    ("Перегородка", "Шкаф", 1986, 662.5, 1, "перед (1986), серая", "—"),
    ("Полка", "Шкаф", 361, 662.5, 6, "перед (361), серая", "—"),
    ("Дно", "Обувница", 684, 167, 1, "перед + зад, дерево", "—"),
]

def expand(parts):
    out = []
    for name, item, l, w, n, edge, grain in parts:
        for i in range(n):
            out.append({"name": name, "item": item, "l": l, "w": w, "edge": edge, "grain": grain,
                        "tag": f"{name}{' ' + str(i + 1) if n > 1 else ''}"})
    return out

def pack(parts, rotate):
    sheets = []                      # sheet: {strips: [{y, w, x_used, parts:[...]}], y_used}
    order = sorted(parts, key=lambda p: (-max(p["w"], p["l"] if rotate else p["w"]), -p["l"]))
    for p in order:
        opts = [(p["l"], p["w"], False)] + ([(p["w"], p["l"], True)] if rotate and p["l"] != p["w"] else [])
        opts = [o for o in opts if o[0] <= UL and o[1] <= UW]
        best = None
        for si, sh in enumerate(sheets):
            for st in sh["strips"]:
                for L, W, rot in opts:
                    x = st["x_used"] + (KERF if st["parts"] else 0)
                    if W <= st["w"] and x + L <= UL:
                        score = (st["w"] - W, -L)
                        if best is None or score < best[0]:
                            best = (score, st, x, L, W, rot)
        if best:
            _, st, x, L, W, rot = best
        else:
            # новая полоса: ориентация с меньшей шириной полосы
            L, W, rot = min(opts, key=lambda o: o[1])
            sh = next((s for s in sheets if s["y_used"] + (KERF if s["strips"] else 0) + W <= UW), None)
            if sh is None:
                sh = {"strips": [], "y_used": 0}; sheets.append(sh)
            y = sh["y_used"] + (KERF if sh["strips"] else 0)
            st = {"y": y, "w": W, "x_used": 0, "parts": []}
            sh["strips"].append(st); sh["y_used"] = y + W
            x = 0
        st["parts"].append({**p, "x": x, "y": st["y"], "L": L, "W": W, "rot": rot})
        st["x_used"] = x + L
    return sheets

def summary(sheets):
    out = []
    for sh in sheets:
        parts = [q for st in sh["strips"] for q in st["parts"]]
        area = sum(q["L"] * q["W"] for q in parts)
        out.append({"strips": [{"y": st["y"], "w": st["w"], "len": st["x_used"],
                                "parts": [{k: q[k] for k in ("tag", "name", "item", "l", "w", "edge", "grain", "x", "y", "L", "W", "rot")}
                                          for q in st["parts"]]} for st in sh["strips"]],
                    "used_w": sh["y_used"], "fill": round(area / (SHEET_L * SHEET_W) * 100, 1)})
    return out

res = {"sheet": [SHEET_L, SHEET_W], "trim": TRIM, "kerf": KERF,
       "wood": summary(pack(expand(WOOD), False)), "grey": summary(pack(expand(GREY), True)),
       "parts": {"wood": WOOD, "grey": GREY}}
json.dump(res, open(sys.argv[1], "w"), ensure_ascii=False, indent=1)
for mat in ("wood", "grey"):
    print(mat, len(res[mat]), "лист(а)")
    for i, sh in enumerate(res[mat], 1):
        print(f"  лист {i}: заполнение {sh['fill']}%, занято по ширине {sh['used_w']} из {UW}")
        for st in sh["strips"]:
            print(f"    полоса y={st['y']} ширина {st['w']} длина {st['len']}: " +
                  ", ".join(f"{q['item']}/{q['tag']} {q['L']}×{q['W']}{' ↻' if q['rot'] else ''}" for q in st["parts"]))
