"""Стеллаж на настенных шинах (Element System и подобные): поле shelving предмета мебели → детали (parts).

Описание в YAML (40_furniture.yaml, у предмета мебели):

  shelving:
    rail:    {width, depth, length, top, pitch, material}
             шина: ширина вдоль стены, выступ от стены, длина; top — высота верха шины от пола; pitch — шаг прорезей
    bracket: {length, height, tip, width, material, shelf?}
             кронштейн по умолчанию: вылет от шины, высота у шины, высота на конце, ширина (поперёк);
             shelf — глубина полки под него (по умолчанию board.depth)
    brackets: {имя: {то же, что bracket}, …}     другие кронштейны (разной длины); у полки — bracket: имя
    board:   {depth, thickness, material}        полка по умолчанию: глубина, толщина
    gap:     {wall, rail, shelf}                 зазоры у торцов полки: до голой стены, до шин соседней стены, до полки на соседней стене
    walls:   [{id, side: n|s|e|w, face, span: [a0, a1], rails: [a, …]}, …]
             стена с шинами: side — где стена относительно помещения (w — слева, x мин.), face — координата её
             внутренней грани (x у w|e, y у n|s), span — от и до вдоль стены (y у w|e, x у n|s); rails — центры шин вдоль стены:
             число или {at: центр, z0: низ} — шина, обрезанная снизу (верх у всех — rail.top)
    shelves: [полка, …]                          полки, видимые всегда
    variants: [{id, label, shelves: [полка, …]}, …]   ≥ 2 варианта → переключатель в просмотрщике (option, default — первый)
    option:  {id, label}                         id и подпись переключателя вариантов (по умолчанию <id предмета>_v, «Стеллаж»)

  полка = {wall, z, bracket?, depth?, thickness?, from?, to?, rails?, name?, material?}
    bracket — имя из brackets (по умолчанию bracket); depth — по умолчанию shelf кронштейна или board.depth;
    wall — id стены из walls; z — желаемая высота низа полки: ставится на ближайшую прорезь не ниже z
    (верх кронштейна = верх шины − k × pitch); from / to — края полки вдоль стены вместо вычисленных;
    rails — центры шин, на которые ставить кронштейны (по умолчанию — все шины стены под полкой).

Края полки вдоль стены считаются сами: у торца — соседняя стена (её грань совпадает с краем span). Если у той стены
есть шина в полосе глубины полки — зазор gap.rail от выступа шины, иначе gap.wall от стены. Если на соседней стене
есть полка, описанная раньше, на той же высоте (с кронштейнами) и в общем варианте — край на gap.shelf перед её передним
краем (угол занимает полка, описанная первой). Одинаковые детали в нескольких вариантах — одна деталь с when из всех.
Сборка проверяет, что детали одного варианта не пересекаются (шина с кронштейном и кронштейн с полкой только касаются).
"""
from __future__ import annotations
import math

SIDES = ("n", "s", "e", "w")
NAMES = {"n": "С", "s": "Ю", "e": "В", "w": "З"}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _rect(w, a0, a1, n0, n1):
    """Прямоугольник на плане: a0…a1 — вдоль стены w, n0…n1 — расстояние от её грани в помещение."""
    f = w["face"]
    if w["side"] == "w":  return [f + n0, a0, f + n1, a1]
    if w["side"] == "e":  return [f - n1, a0, f - n0, a1]
    if w["side"] == "s":  return [a0, f + n0, a1, f + n1]
    return [a0, f - n1, a1, f - n0]                                        # n


def _profile(w, n0, n1, zt, h, tip):
    """Контур кронштейна сбоку: у шины (n0) от zt − h до zt, верх ровный, низ поднимается к концу (n1) до zt − tip.
    Для n|s — точки [y, z] (вытянуть по x), для w|e — [x, z] (вытянуть по y, profile_axis: y)."""
    f = w["face"]
    c = {"w": lambda n: f + n, "e": lambda n: f - n, "s": lambda n: f + n, "n": lambda n: f - n}[w["side"]]
    return [[c(n0), zt - h], [c(n1), zt - tip], [c(n1), zt], [c(n0), zt]]


def _overlap(a, b, tol=0.5):
    """Пересечение двух коробок (rect + z0, z1) больше tol по всем трём осям (касание — не пересечение)."""
    ra, rb = a["rect"], b["rect"]
    return (min(ra[2], rb[2]) - max(ra[0], rb[0]) > tol and min(ra[3], rb[3]) - max(ra[1], rb[1]) > tol
            and min(a["z1"], b["z1"]) - max(a["z0"], b["z0"]) > tol)


def expand_shelving(f: dict, errors: list) -> None:
    fid = f.get("id")
    sh = f["shelving"]
    where = f"мебель {fid}: shelving"
    if not isinstance(sh, dict):
        errors.append(f"{where} = {{rail, bracket, board, gap, walls, shelves?, variants?}}"); return
    rail, br, board, gap = (sh.get(k) or {} for k in ("rail", "bracket", "board", "gap"))
    bad = [f"rail.{k}" for k in ("width", "depth", "length", "top", "pitch") if not (_num(rail.get(k)) and rail[k] > 0)]
    bad += [f"bracket.{k}" for k in ("length", "height", "tip", "width") if not (_num(br.get(k)) and br[k] > 0)]
    bad += [f"board.{k}" for k in ("depth", "thickness") if not (_num(board.get(k)) and board[k] > 0)]
    bad += [f"gap.{k}" for k in ("wall", "rail", "shelf") if not (_num(gap.get(k)) and gap[k] >= 0)]
    bad += [f"{k}.material" for k, d in (("rail", rail), ("bracket", br), ("board", board)) if not d.get("material")]
    if not bad and br["tip"] > br["height"]:
        bad.append("bracket.tip ≤ bracket.height")
    named = sh.get("brackets") or {}
    if not isinstance(named, dict):
        bad.append("brackets = {имя: {length, height, tip, width, material}}"); named = {}
    for nm, b in named.items():
        if not (isinstance(b, dict) and all(_num(b.get(k)) and b[k] > 0 for k in ("length", "height", "tip", "width"))
                and b["tip"] <= b["height"] and b.get("material") and (b.get("shelf") is None or _num(b["shelf"]))):
            bad.append(f"brackets.{nm} = {{length, height, tip ≤ height, width > 0, material, shelf?}}")
    if bad:
        errors.append(f"{where}: нужны числа > 0 и материалы: {', '.join(bad)}"); return
    rz0, rz1 = rail["top"] - rail["length"], rail["top"]

    walls = {}
    for w in sh.get("walls") or []:
        rl = w.get("rails", []) if isinstance(w, dict) else None
        low = {}                                   # центр шины → её низ
        if isinstance(rl, list):
            for r in rl:
                c, z = (r.get("at"), r.get("z0", rz0)) if isinstance(r, dict) else (r, rz0)
                if not (_num(c) and _num(z) and rz0 <= z < rz1 - br["height"]):
                    low = None; break
                low[c] = z
        ok = (isinstance(w, dict) and w.get("id") and w.get("side") in SIDES and _num(w.get("face"))
              and isinstance(w.get("span"), list) and len(w["span"]) == 2 and all(_num(v) for v in w["span"])
              and w["span"][0] < w["span"][1] and low is not None and len(low) == len(rl)
              and all(w["span"][0] + rail["width"] / 2 <= c <= w["span"][1] - rail["width"] / 2 for c in low))
        if not ok or w["id"] in walls:
            errors.append(f"{where}/walls: {{id (разные), side: n|s|e|w, face, span: [a0 < a1], rails: [центр | {{at, z0}} — "
                          f"центры внутри span, разные; z0 от низа шины до верха минус кронштейн]}} — "
                          f"{w.get('id') if isinstance(w, dict) else w}"); continue
        walls[w["id"]] = {**w, "rails": sorted(low), "low": low}
    if not walls:
        errors.append(f"{where}: walls — хотя бы одна стена"); return

    parts = list(f.get("parts", []) or [])
    for w in walls.values():                       # шины — всегда
        for k, c in enumerate(w["rails"], 1):
            parts.append({"name": f"Шина_{w['id']}{k}", "rect": _rect(w, c - rail["width"] / 2, c + rail["width"] / 2, 0, rail["depth"]),
                          "z0": w["low"][c], "z1": rz1, "material": rail["material"]})

    variants = sh.get("variants")
    if variants is not None:
        vids = [v.get("id") for v in variants if isinstance(v, dict)] if isinstance(variants, list) else []
        if not (len(vids) == len(variants) >= 2 and all(isinstance(v, str) and v for v in vids) and len(set(vids)) == len(vids)
                and all(isinstance(v.get("shelves", []), list) for v in variants)):
            errors.append(f"{where}: variants = [{{id (строка, разные), label, shelves: [полки]}}, …] — не меньше 2"); return
        op = sh.get("option") or {}
        f["option"] = {"id": op.get("id", f"{fid}_v"), "label": op.get("label", "Стеллаж"), "default": vids[0],
                       "choices": [{"id": v["id"], "label": v.get("label", v["id"])} for v in variants]}
        groups = [(None, sh.get("shelves") or [])] + [(v["id"], v.get("shelves") or []) for v in variants]
    else:
        vids = [None]
        groups = [(None, sh.get("shelves") or [])]

    # по вариантам: полки раскладываются в порядке описания (общие — первыми), каждая знает уже поставленные
    made = {}                                      # ключ геометрии → деталь (общие для нескольких вариантов)
    for vid in vids:
        placed = []                                # полки этого варианта: {wall, a0, a1, n1, z0, z1}
        boxes = []                                 # детали этого варианта для проверки пересечений
        seq = [(g, s) for g, ss in groups if g is None or g == vid for s in ss]
        for k, (g, s) in enumerate(seq, 1):
            sw = f"{where}/{'shelves' if g is None else g}[{s.get('name', k) if isinstance(s, dict) else k}]"
            if not (isinstance(s, dict) and s.get("wall") in walls and _num(s.get("z"))):
                errors.append(f"{sw} = {{wall: id из walls, z, depth?, thickness?, from?, to?, rails?}}"); continue
            w = walls[s["wall"]]
            if s.get("bracket") is not None and s["bracket"] not in named:
                errors.append(f"{sw}: bracket {s['bracket']} — нет в brackets ({', '.join(named) or 'пусто'})"); continue
            b = named[s["bracket"]] if s.get("bracket") is not None else br
            depth, th = s.get("depth", b.get("shelf", board["depth"])), s.get("thickness", board["thickness"])
            if not (_num(depth) and depth > 0 and _num(th) and th > 0):
                errors.append(f"{sw}: depth и thickness — числа > 0"); continue
            n0, n1 = rail["depth"], rail["depth"] + depth          # полка лежит на кронштейнах, задом — к выступу шин
            kk = math.floor((rail["top"] - s["z"]) / rail["pitch"] + 1e-9)
            zb = rail["top"] - kk * rail["pitch"]                   # низ полки = верх кронштейна, на прорези
            if kk < 0 or zb - b["height"] < rz0:
                errors.append(f"{sw}: z {s['z']} — кронштейн выходит за шину ({rz0:g}…{rz1:g})"); continue
            zlo = zb - b["height"]                                  # низ узла полки (с кронштейнами)

            def end_gap(at):
                """Отступ края полки от конца span: соседняя стена (грань = at), её шины, её полки."""
                g0 = 0
                for o in walls.values():
                    if o is w or (o["side"] in ("n", "s")) == (w["side"] in ("n", "s")) or abs(o["face"] - at) > 0.5:
                        continue
                    band = (w["face"] + n0, w["face"] + n1) if w["side"] in ("w", "s") else (w["face"] - n1, w["face"] - n0)
                    hit = any(c + rail["width"] / 2 > band[0] and c - rail["width"] / 2 < band[1]
                              and o["low"][c] < zb + th for c in o["rails"])                # шина доходит до высоты полки
                    g0 = max(g0, rail["depth"] + gap["rail"] if hit else gap["wall"])
                    for p in placed:                               # полка на соседней стене, описанная раньше
                        if p["wall"] is o and p["z1"] > zlo and p["z0"] < zb + th:
                            g0 = max(g0, p["n1"] + gap["shelf"])
                    return g0
                return gap["wall"]
            a0 = s["from"] if _num(s.get("from")) else w["span"][0] + end_gap(w["span"][0])
            a1 = s["to"] if _num(s.get("to")) else w["span"][1] - end_gap(w["span"][1])
            if a1 - a0 < 50:
                errors.append(f"{sw}: полка вдоль стены {a0:g}…{a1:g} — слишком короткая"); continue
            use = s.get("rails", w["rails"])
            if not (isinstance(use, list) and all(c in w["rails"] for c in use)):
                errors.append(f"{sw}: rails — центры шин стены {w['id']}: {w['rails']}"); continue
            use = [c for c in use if a0 + b["width"] / 2 <= c <= a1 - b["width"] / 2]
            short = [c for c in use if zlo < w["low"][c]]
            if short:
                errors.append(f"{sw}: кронштейн (низ {zlo:g}) ниже низа шин {short} стены {w['id']}"); continue
            if len(use) < 2:
                errors.append(f"{sw}: под полкой {a0:g}…{a1:g} меньше двух шин ({w['rails']})"); continue
            placed.append({"wall": w, "n1": n1, "z0": zlo, "z1": zb + th})

            tag = f"{w['id']}{zb:g}"
            new = [{"name": s.get("name", f"Полка_{tag}"), "rect": _rect(w, a0, a1, n0, n1), "z0": zb, "z1": zb + th,
                    "material": s.get("material", board["material"]), "grain": "y" if w["side"] in ("w", "e") else "x"}]
            for j, c in enumerate(use, 1):
                b0, b1 = c - b["width"] / 2, c + b["width"] / 2
                new.append({"name": f"Кронштейн_{tag}_{j}", "rect": _rect(w, b0, b1, rail["depth"], rail["depth"] + b["length"]),
                            "z0": zlo, "z1": zb, "material": b["material"],
                            "profile": _profile(w, rail["depth"], rail["depth"] + b["length"], zb, b["height"], b["tip"]),
                            **({"profile_axis": "y"} if w["side"] in ("w", "e") else {})})
            for p in new:
                p["rect"] = [round(v, 2) for v in p["rect"]]
                key = (p["name"], tuple(p["rect"]), p["z0"], p["z1"])
                if key in made:
                    if vid is not None and "when" in made[key]: made[key]["when"].append(vid)
                else:
                    if vid is not None: p["when"] = [vid]
                    made[key] = p
                boxes.append(made[key])
        rails_ = [p for p in parts if p["name"].startswith("Шина_")]
        for i, a in enumerate(boxes):              # пересечения внутри варианта (касание допустимо)
            for b in boxes[i + 1:] + rails_:
                if a is not b and _overlap(a, b):
                    errors.append(f"{where}{'' if vid is None else ' вариант ' + vid}: {a['name']} пересекается с {b['name']}")
    parts += list(made.values())
    f["parts"] = parts
