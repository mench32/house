"""Load data/model/*.yaml (or another model folder: data/storage), validate, and compute 2D geometry shared by DXF and 3D exporters.

Coordinates: mm, X right, Y up (as on the sheet), origin grid 1A × A.
"""
from __future__ import annotations
import math, pathlib, re
from dataclasses import dataclass, field
import yaml
from shapely.geometry import LineString, Point, Polygon, MultiPolygon, box
from shapely.ops import unary_union, substring, polylabel
from gen.sneaker import bounds as sneaker_bounds
from gen.shelving import expand_shelving

ROOT = pathlib.Path(__file__).resolve().parents[2]
MODEL_DIR = ROOT / "data/model"
WALL_TYPES = ("ext", "party", "int", "railing")
TEMPLATES = ("door", "door_entrance", "door_sliding", "window")


class ModelError(Exception):
    pass


@dataclass
class Wall:
    id: str; type: str; thickness: float; points: list; align: str; desc: str; src: str
    axis: LineString = None          # centre line
    poly: Polygon = None             # full footprint (no cuts)


@dataclass
class Opening:
    id: str; wall: str; offset: float; width: float; template: str
    height: float; sill: float; hinge: str | None; swing: str | None
    desc: str; src: str; assumed: list; glass: bool = False
    leaf: str = "open"; slide: dict = None
    leaf_angle: float = 90           # swing leaf opening angle, degrees
    leaf_stop: dict = None           # {option, when: [choice ids], angle} — glazed leaf opens less in those furniture variants
    reveal: dict = None              # {side: left|right, depth: mm} — frame set back from that wall face
    windowsill: dict = None          # {protrude, ears, thickness: mm} — board under a recessed window (reveal side)
    sash: dict = None                # {panels: 2, open: 0…1} — sliding window sashes on two tracks
    handle: dict = None              # {type: lever|pull, height, length: mm} — black door hardware + keyhole rose below
    transoms: int = 0                # glazed swing leaf: horizontal sash bars splitting the glass into equal panes
    frame_sill: float = 0            # door: bottom frame bar (threshold) this high above the floor, mm; 0 — no bar
    louver: dict = None              # door: louvered leaf {stile, rail, pitch, blade, angle} — slats instead of a solid leaf
    casing: dict = None              # {side: left|right|both, start, end, top, gap, thickness: mm} — door trim on that wall face (or both)
    cut: Polygon = None              # footprint through the whole wall thickness
    seg: LineString = None           # opening segment on the wall axis


@dataclass
class Room:
    id: str; name: str; seed: tuple; outdoor: bool
    floor: float = 0                 # floor level relative to the apartment floor, mm
    roof: bool = False               # outdoor room covered by a roof slab (outline along the railing glass)
    poly: Polygon = None
    label_pt: tuple = None


@dataclass
class Model:
    project: dict; walls: dict; openings: dict; rooms: dict; blocks: list
    finish: dict; builtin: list; furniture: list
    appliances: list = field(default_factory=list)
    layer_files: dict = field(default_factory=dict)
    skirting: dict = None            # 30_builtin.yaml → skirting: {height, thickness, exclude_rooms}
    measured_spans: list = field(default_factory=list)   # 10_shell.yaml: пары id, расстояние между которыми измерено


def _load(name, model_dir=None):
    """Слой модели: (данные, путь). Нет файла — пустой слой (у кладовки нет мебели и т. п.)."""
    p = (model_dir or MODEL_DIR) / name
    if not p.exists():
        return {}, None
    return yaml.safe_load(p.read_text()) or {}, p


def wall_polygon(points, thickness, align="center"):
    line = LineString(points)
    half = thickness / 2
    if align in ("left", "right"):
        line = line.offset_curve(half if align == "left" else -half, join_style="mitre")
    poly = line.buffer(half, cap_style="flat", join_style="mitre", mitre_limit=10)
    return line, poly


def load_model(model_dir: pathlib.Path = None) -> Model:
    """model_dir — папка с YAML (по умолчанию data/model — квартира; data/storage — кладовка)."""
    if model_dir is not None and not (pathlib.Path(model_dir) / "00_project.yaml").exists():
        raise ModelError(f"В папке {model_dir} нет 00_project.yaml")
    proj, p0 = _load("00_project.yaml", model_dir)
    shell, p1 = _load("10_shell.yaml", model_dir)
    ops, p2 = _load("20_openings.yaml", model_dir)
    bi, p3 = _load("30_builtin.yaml", model_dir)
    fu, p4 = _load("40_furniture.yaml", model_dir)
    fin, p5 = _load("50_finish.yaml", model_dir)
    ap, p6 = _load("45_appliances.yaml", model_dir)
    errors = []
    for f in fu.get("furniture", []) or []:
        if "slats" in f:
            expand_slats(f, errors)
        if "seats" in f:
            expand_seats(f, errors)
        if "panels" in f:
            expand_panels(f, errors)
        if "shelving" in f:
            expand_shelving(f, errors)

    walls = {}
    for w in shell.get("walls", []):
        wid = w.get("id")
        if wid in walls: errors.append(f"стена {wid}: повторяющийся id")
        if w.get("type") not in WALL_TYPES: errors.append(f"стена {wid}: неизвестный type {w.get('type')}")
        if len(w.get("points", [])) < 2: errors.append(f"стена {wid}: нужно минимум 2 точки")
        if not w.get("thickness", 0) > 0: errors.append(f"стена {wid}: thickness должна быть > 0")
        if errors: continue
        W = Wall(wid, w["type"], float(w["thickness"]), w["points"], w.get("align", "center"),
                 w.get("desc", ""), w.get("src", "plan"))
        W.axis, W.poly = wall_polygon(W.points, W.thickness, W.align)
        walls[wid] = W

    dflt = proj.get("opening_defaults", {})
    openings = {}
    for o in ops.get("openings", []):
        oid = o.get("id")
        if oid in openings: errors.append(f"проём {oid}: повторяющийся id"); continue
        if o.get("wall") not in walls: errors.append(f"проём {oid}: нет стены {o.get('wall')}"); continue
        t = o.get("template")
        if t not in TEMPLATES: errors.append(f"проём {oid}: неизвестный template {t}"); continue
        W = walls[o["wall"]]
        s0, s1 = float(o["offset"]), float(o["offset"]) + float(o["width"])
        if s0 < 0 or s1 > W.axis.length + 1e-6:
            errors.append(f"проём {oid}: выходит за стену {W.id} (offset {s0:.0f}…{s1:.0f}, длина стены {W.axis.length:.0f})"); continue
        if t in ("door", "door_entrance") and (o.get("hinge") not in ("start", "end") or o.get("swing") not in ("left", "right")):
            errors.append(f"проём {oid}: у распашной двери нужны hinge (start/end) и swing (left/right)"); continue
        O = Opening(oid, W.id, s0, float(o["width"]), t,
                    float(o.get("height", dflt.get(t, {}).get("height", 2100))),
                    float(o.get("sill", dflt.get(t, {}).get("sill", 0))),
                    o.get("hinge"), o.get("swing"), o.get("desc", ""), o.get("src", "plan"), o.get("assumed", []),
                    bool(o.get("glass", t == "window")), o.get("leaf", "open"), o.get("slide"), reveal=o.get("reveal"),
                    leaf_angle=float(o.get("leaf_angle", 90)), leaf_stop=o.get("leaf_stop"), windowsill=o.get("windowsill"),
                    sash=o.get("sash"), handle=o.get("handle"), transoms=o.get("transoms", 0),
                    frame_sill=o.get("frame_sill", 0), louver=o.get("louver"), casing=o.get("casing"))
        lv = O.louver
        if lv is not None and not (t in ("door", "door_entrance") and not O.glass and O.leaf != "none" and isinstance(lv, dict)
                                   and all(isinstance(lv.get(k), (int, float)) and lv[k] > 0
                                           for k in ("stile", "rail", "pitch", "blade", "angle")) and lv["angle"] < 90):
            errors.append(f"проём {oid}: louver = {{stile, rail, pitch, blade > 0, angle 0…90}} — только у глухой распашной двери с полотном"); continue
        if not (isinstance(O.frame_sill, (int, float)) and not isinstance(O.frame_sill, bool)
                and (O.frame_sill == 0 or t in ("door", "door_entrance") and 5 <= O.frame_sill <= 150)):
            errors.append(f"проём {oid}: frame_sill — высота порога рамы у распашной двери, мм (5…150)"); continue
        O.frame_sill = float(O.frame_sill)
        if O.leaf not in ("open", "closed", "none"):
            errors.append(f"проём {oid}: leaf должно быть open / closed / none"); continue
        if not 0 < O.leaf_angle <= 180:
            errors.append(f"проём {oid}: leaf_angle должен быть 0…180 (градусы)"); continue
        ls = O.leaf_stop
        if ls is not None and not (t in ("door", "door_entrance") and O.glass and O.leaf != "none" and isinstance(ls, dict)
                                   and isinstance(ls.get("option"), str) and isinstance(ls.get("when"), list) and ls["when"]
                                   and isinstance(ls.get("angle"), (int, float)) and 0 < ls["angle"] < O.leaf_angle):
            errors.append(f"проём {oid}: leaf_stop = {{option: id, when: [id вариантов], angle: 0…leaf_angle}} — "
                          f"только у стеклянной распашной двери с полотном"); continue
        if not (isinstance(O.transoms, int) and not isinstance(O.transoms, bool) and 0 <= O.transoms <= 5):
            errors.append(f"проём {oid}: transoms — целое 0…5"); continue
        if O.transoms and not (t in ("door", "door_entrance") and O.glass and O.leaf != "none"):
            errors.append(f"проём {oid}: transoms только у стеклянной распашной двери с полотном"); continue
        if O.slide is not None and (O.slide.get("side") not in ("left", "right") or O.slide.get("to") not in ("start", "end")):
            errors.append(f"проём {oid}: slide нужно {{side: left|right, to: start|end}}"); continue
        rv = O.reveal
        if rv is not None and (rv.get("side") not in ("left", "right") or not isinstance(rv.get("depth"), (int, float))
                               or not 0 <= rv["depth"] <= W.thickness):
            errors.append(f"проём {oid}: reveal нужно {{side: left|right, depth: 0…{W.thickness:.0f}}}"); continue
        cs = O.casing
        if cs is not None:
            cs = {"gap": 5, "thickness": 10, **cs}
            fw = proj.get("frame", {}).get("width", 50)
            if t not in ("door", "door_entrance") or cs.get("side") not in ("left", "right", "both") \
                    or not all(isinstance(cs.get(k), (int, float)) and cs[k] > 0 for k in ("start", "end", "top", "thickness")) \
                    or not isinstance(cs["gap"], (int, float)) or not 0 <= cs["gap"] <= fw:
                errors.append(f"проём {oid}: casing только у распашной двери: {{side: left|right|both, start, end, top, "
                              f"thickness > 0, gap: 0…{fw:.0f}}} (мм)"); continue
            O.casing = {"side": cs["side"], **{k: float(cs[k]) for k in ("start", "end", "top", "gap", "thickness")}}
        ws = O.windowsill
        if ws is not None:
            if rv is None or O.sill <= 0:
                errors.append(f"проём {oid}: windowsill нужен reveal (с какой стороны подоконник) и sill > 0"); continue
            ws = {"protrude": 20, "ears": 50, "thickness": 20, **ws}
            if not all(isinstance(ws[k], (int, float)) and ws[k] >= 0 for k in ("protrude", "ears", "thickness")) \
                    or ws["thickness"] >= O.sill:
                errors.append(f"проём {oid}: windowsill нужно {{protrude, ears, thickness: мм ≥ 0}}, thickness < sill"); continue
            O.windowsill = {k: float(ws[k]) for k in ("protrude", "ears", "thickness")}
        sh = O.sash
        if sh is not None:
            sh = {"panels": 2, "open": 0, **sh}
            if not (t == "window" or t == "door_sliding" and O.glass) or sh["panels"] != 2 \
                    or not isinstance(sh["open"], (int, float)) or not 0 <= sh["open"] <= 1:
                errors.append(f"проём {oid}: sash только у окон и стеклянных door_sliding: {{panels: 2, open: 0…1}}"); continue
            O.sash = {"panels": 2, "open": float(sh["open"])}
        hd = O.handle
        if hd is not None:
            hd = {"type": hd} if isinstance(hd, str) else dict(hd)
            hd = {"height": 1000, "length": 250, **hd}
            ok = (hd["type"] == "lever" and t in ("door", "door_entrance") and O.leaf != "none") \
                or (hd["type"] == "pull" and t == "door_sliding" and O.slide is not None and not O.glass)
            if not ok or not 300 <= float(hd["height"]) <= O.height - 300 or not 80 <= float(hd["length"]) <= 1000:
                errors.append(f"проём {oid}: handle — lever (распашная дверь с полотном) или pull (купе): "
                              f"{{type, height: 300…высота−300, length: 80…1000}}"); continue
            O.handle = {"type": hd["type"], "height": float(hd["height"]), "length": float(hd["length"])}
        O.seg = substring(W.axis, s0, s1)
        O.cut = O.seg.buffer(W.thickness / 2 + 1, cap_style="flat", join_style="mitre")
        openings[oid] = O
    # overlapping openings on the same wall
    ol = list(openings.values())
    for i, a in enumerate(ol):
        for b in ol[i + 1:]:
            if a.wall == b.wall and a.offset < b.offset + b.width and b.offset < a.offset + a.width:
                errors.append(f"проёмы {a.id} и {b.id} перекрываются на стене {a.wall}")

    # rooms = free regions enclosed by walls, picked by seed points
    rooms = {}
    obstacles = unary_union([w.poly for w in walls.values()])
    env = obstacles.envelope.buffer(2000)
    free = env.difference(obstacles)
    regions = list(free.geoms) if isinstance(free, MultiPolygon) else [free]
    owner = {}
    for r in shell.get("rooms", []):
        R = Room(r["id"], r.get("name", r["id"]), tuple(r["seed"]), bool(r.get("outdoor", False)))
        if not isinstance(r.get("floor", 0), (int, float)):
            errors.append(f"помещение {R.id}: floor должен быть числом (мм)"); continue
        R.floor = float(r.get("floor", 0))
        R.roof = bool(r.get("roof", False))
        hit = [i for i, g in enumerate(regions) if g.contains(Point(R.seed))]
        if not hit:
            errors.append(f"помещение {R.id}: seed {R.seed} попадает в стену или вне квартиры"); continue
        i = hit[0]
        if regions[i].intersects(env.exterior.buffer(1)):
            errors.append(f"помещение {R.id}: не замкнуто стенами (область уходит наружу)"); continue
        if i in owner:
            errors.append(f"помещения {owner[i]} и {R.id} оказались одной областью — между ними нет стены"); continue
        owner[i] = R.id
        R.poly = regions[i].simplify(0.5)
        lp = polylabel(R.poly, tolerance=10)
        R.label_pt = (lp.x, lp.y)
        rooms[R.id] = R

    for b in bi.get("builtin", []) or []:
        bid = b.get("id")
        r = b.get("rect")
        if not (isinstance(r, list) and len(r) == 4 and r[2] > r[0] and r[3] > r[1]):
            errors.append(f"встроенное {bid}: rect должен быть [x0, y0, x1, y1] с x1 > x0, y1 > y0"); continue
        if b.get("front") not in ("north", "south", "east", "west"):
            errors.append(f"встроенное {bid}: front = north | south | east | west"); continue
        hs = b.get("handles")
        if hs is not None and (not isinstance(hs, list) or len(hs) != int(b.get("doors", 2))
                               or any(h not in ("left", "right") for h in hs)):
            errors.append(f"встроенное {bid}: handles — список left | right, по одному на каждую из doors створок")
        gg = b.get("grip_gap")
        if gg is not None and not (isinstance(gg, (int, float)) and 0 <= gg < 200):
            errors.append(f"встроенное {bid}: grip_gap — высота щели над фасадами, мм (0…200)")
        hg = b.get("hinges")
        if hg is not None and (not isinstance(hg, list) or len(hg) != int(b.get("doors", 2))
                               or any(h not in ("left", "right", "none") for h in hg)):
            errors.append(f"встроенное {bid}: hinges — список left | right | none, по одному на каждую из doors створок")
        dr = b.get("drawers")
        if dr is not None and (not isinstance(dr, list) or len(dr) != int(b.get("doors", 2))
                               or any(not (isinstance(d, int) and 0 <= d <= 8) for d in dr)):
            errors.append(f"встроенное {bid}: drawers — список чисел 0…8 (0 — створка, N — N ящиков), по одному на каждую из doors створок")
        elif dr and hg and any(d and hg[i] != "none" for i, d in enumerate(dr)):
            errors.append(f"встроенное {bid}: у секции с ящиками (drawers > 0) в hinges должно быть none")
        dg = b.get("drawer_gap")
        if dg is not None and not (isinstance(dg, (int, float)) and 0 < dg < 100):
            errors.append(f"встроенное {bid}: drawer_gap — зазор между ящиками, мм (0…100)")
        sh = b.get("shelves")
        if sh is not None and not (isinstance(sh, int) and 0 <= sh <= 10):
            errors.append(f"встроенное {bid}: shelves — число полок в полом корпусе (0…10)")
        bl = b.get("bottom_layers")
        if bl is not None and not (type(bl) is int and 1 <= bl <= 3 and sh is not None):
            errors.append(f"встроенное {bid}: bottom_layers — число листов дна (1…3), только у полого корпуса (shelves)")
        span = r[2] - r[0] if b["front"] in ("north", "south") else r[3] - r[1]
        dw, nd = b.get("door_widths"), int(b.get("doors", 2))
        if dw is not None and not (isinstance(dw, list) and len(dw) == nd and all(isinstance(w, (int, float)) and w > 20 for w in dw)
                                   and abs(sum(dw) - (span - (36 if b.get("end_panels") else 0))) <= 1):
            errors.append(f"встроенное {bid}: door_widths — ширины секций, мм, по одной на створку, сумма = ширина фасада")
        ns = b.get("no_shelf_doors")
        if ns is not None and not (isinstance(ns, list) and all(isinstance(k, int) and 1 <= k <= nd for k in ns)):
            errors.append(f"встроенное {bid}: no_shelf_doors — номера створок 1…{nd}")
        if b.get("open_top") and sh is None:
            errors.append(f"встроенное {bid}: open_top — только у полого корпуса (shelves)")
        if b.get("type") == "sink":
            nt = b.get("notch")
            if nt is not None and not (isinstance(nt, dict) and 0 < nt.get("width", 0) < span and nt.get("depth", 0) > 0):
                errors.append(f"встроенное {bid}: notch = {{width, depth}} > 0, уже мойки")
            if not any(s.get("type") == "slab" and s["rect"][0] < r[0] and s["rect"][1] < r[1] and s["rect"][2] > r[2]
                       and s["rect"][3] > r[3] for s in bi["builtin"]):
                errors.append(f"встроенное {bid}: мойка должна целиком лежать в столешнице (type: slab)")
        fd = b.get("front_drop")
        if fd is not None and not (isinstance(fd, (int, float)) and 0 <= fd < 100):
            errors.append(f"встроенное {bid}: front_drop — на сколько фасады ниже дна корпуса, мм (0…100)")
        pr = b.get("plinth_recess")
        if pr is not None and not (isinstance(pr, (int, float)) and 0 <= pr < 200):
            errors.append(f"встроенное {bid}: plinth_recess — от лица фасадов до цоколя, мм (0…200)")
        pg = b.get("plinth_gap")
        if pg is not None and not (isinstance(pg, (int, float)) and 0 <= pg <= 50):
            errors.append(f"встроенное {bid}: plinth_gap — зазор от цоколя до фасадов, мм (0…50)")
        if b.get("room") and b["room"] in rooms:
            if not rooms[b["room"]].poly.buffer(5).contains(box(*r)):
                errors.append(f"встроенное {bid}: не помещается в помещение {b['room']} (залезает в стену?)")
        hit = box(*r).intersection(unary_union([w.poly for w in walls.values()])).area
        if hit > 100:
            errors.append(f"встроенное {bid}: пересекается со стеной на {hit / 1e6:.3f} м²")

    sk = bi.get("skirting")
    if sk is not None:
        if not all(isinstance(sk.get(k), (int, float)) and sk[k] > 0 for k in ("height", "thickness")):
            errors.append("плинтус: нужны height и thickness > 0 (мм)")
        for rid in sk.get("exclude_rooms", []) or []:
            if rid not in rooms: errors.append(f"плинтус: exclude_rooms — нет помещения {rid}")

    wall_union = unary_union([w.poly for w in walls.values()])
    seen_opts = {}   # общий переключатель у нескольких предметов (диван + перегородка) — описание должно совпадать
    for f in (fu.get("furniture", []) or []) + (ap.get("appliances", []) or []):
        fid = f.get("id")
        if f.get("collide", True) not in (True, False):
            errors.append(f"мебель {fid}: collide должен быть true|false")
        fw = f.get("follow")
        if fw is not None:
            ids = {g.get("id") for g in (fu.get("furniture", []) or [])}
            if f not in (fu.get("furniture", []) or []) or not (isinstance(fw, list) and fw and all(x in ids and x != fid for x in fw)):
                errors.append(f"мебель {fid}: follow — список id других предметов мебели")
        opt = f.get("option")
        if isinstance(opt, dict) and opt.get("id"):
            first = seen_opts.setdefault(opt["id"], (fid, opt))
            if first[1] != opt:
                errors.append(f"мебель {fid}: option {opt['id']} не совпадает с тем же option у {first[0]} (используйте якорь YAML)")
        choice_ids = [c.get("id") for c in opt["choices"] if isinstance(c, dict)] \
            if isinstance(opt, dict) and isinstance(opt.get("choices"), list) else None
        if opt is not None and choice_ids is not None:
            if not (opt.get("id") and len(choice_ids) >= 2 and all(choice_ids) and len(set(choice_ids)) == len(choice_ids)
                    and opt.get("default") in choice_ids):
                errors.append(f"мебель {fid}: option с choices должен быть {{id, label, choices: [{{id, label}}, …] (≥2, id разные), "
                              f"default: id одного из choices}}")
        elif opt is not None and not (isinstance(opt, dict) and opt.get("id") and isinstance(opt.get("default", False), bool)):
            errors.append(f"мебель {fid}: option должен быть {{id, label, default: true|false}} или с choices")
        if isinstance(opt, dict) and not isinstance(opt.get("click", True), bool):
            errors.append(f"мебель {fid}: option.click должен быть true|false")
        ops = f.get("options")               # несколько переключателей-выборов у предмета; детали — через need
        if ops is not None:
            if not isinstance(ops, list) or not ops:
                errors.append(f"мебель {fid}: options = [{{id, label, default, choices: [{{id, label}}, …]}}, …]"); ops = []
            for o in ops:
                cids = [c.get("id") for c in o["choices"] if isinstance(c, dict)] \
                    if isinstance(o, dict) and isinstance(o.get("choices"), list) else []
                if not (isinstance(o, dict) and o.get("id") and len(cids) >= 2 and all(isinstance(c, str) and c for c in cids)
                        and len(set(cids)) == len(cids) and o.get("default") in cids):
                    errors.append(f"мебель {fid}: options/{(o or {}).get('id') if isinstance(o, dict) else o} = {{id, label, "
                                  f"default: id одного из choices, choices: [{{id: строка, label}}, …] (≥2, id разные)}}"); continue
                if (opt or {}).get("id") == o["id"] or o["id"] in seen_opts:
                    errors.append(f"мебель {fid}: options/{o['id']} — такой переключатель уже есть"); continue
                seen_opts[o["id"]] = (fid, o)
                if "flat" in o and not ("recolor" in o and isinstance(o["flat"], bool)):
                    errors.append(f"мебель {fid}: options/{o['id']}: flat: true|false — только вместе с recolor")
                if "recolor" in o:           # переключатель цвета: материал деталей предмета → color варианта
                    if not any(p.get("material") == o["recolor"] for p in f.get("parts", [])):
                        errors.append(f"мебель {fid}: options/{o['id']}: recolor — нет деталей из материала {o['recolor']}")
                    for c in o["choices"]:
                        if c["id"] == o["default"] and "color" in c or c["id"] != o["default"] and not (
                                isinstance(c.get("color"), str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", c["color"])):
                            errors.append(f"мебель {fid}: options/{o['id']}/{c['id']}: color \"#RRGGBB\" — у всех вариантов, кроме default")
        leaves = {}                                  # дверца → её положения: нужны оба (closed и open)
        for part in f.get("parts", []):
            if isinstance(part.get("door"), str):
                leaves.setdefault(part["door"], set()).add(part.get("state"))
        for k, sts in leaves.items():
            if not {"closed", "open"} <= sts:
                errors.append(f"мебель {fid}: у дверцы door: {k} нужны детали и state: closed, и state: open")
        for part in f.get("parts", []):
            if "when" in part:
                w = part["when"]
                if opt is None:
                    errors.append(f"мебель {fid}/{part.get('name')}: when — только у предмета с option")
                elif choice_ids is not None:
                    ws = w if isinstance(w, list) else [w]
                    if not ws or any(x not in choice_ids for x in ws):
                        errors.append(f"мебель {fid}/{part.get('name')}: when — id варианта или список id из {choice_ids}")
                elif not isinstance(w, bool):
                    errors.append(f"мебель {fid}/{part.get('name')}: when должен быть true|false")
            if "click" in part and choice_ids is None:   # галочка: click: true — клик по детали переключает её (выключатель)
                if not (isinstance(opt, dict) and part["click"] is True):
                    errors.append(f"мебель {fid}/{part.get('name')}: click: true — только у предмета с option-галочкой")
            elif "click" in part:            # клик в просмотрщике: {текущий вариант: следующий} (выбор choices)
                c = part["click"]
                if not (isinstance(c, dict) and c and all(
                        k in choice_ids and v in choice_ids and k in (part_when(part) or []) for k, v in c.items())):
                    errors.append(f"мебель {fid}/{part.get('name')}: click = {{вариант из when: вариант из {choice_ids}}}")
            if ("door" in part) != ("state" in part) or ("door" in part and not (
                    isinstance(part["door"], str) and part["door"] and part["state"] in ("closed", "open"))):
                errors.append(f"мебель {fid}/{part.get('name')}: door: <ключ> и state: closed | open — только вместе")
            expand_path(part, errors, f"мебель {fid}/{part.get('name')}")
            r = part.get("rect")
            if not (isinstance(r, list) and len(r) == 4 and r[2] > r[0] and r[3] > r[1]):
                errors.append(f"мебель {fid}/{part.get('name')}: rect должен быть [x0, y0, x1, y1]"); continue
            dr = part.get("drape")
            if dr is not None and not (isinstance(dr, dict) and all(isinstance(dr.get(k), (int, float)) and dr[k] > 0
                                                                   for k in ("pitch", "thickness"))
                                       and dr["thickness"] < (part["path"]["width"] if "outline" in part
                                                              else min(r[2] - r[0], r[3] - r[1]))):
                errors.append(f"мебель {fid}/{part.get('name')}: drape = {{pitch > 0, thickness > 0 и меньше толщины rect / path.width}}")
            if part.get("cylinder") not in (None, "x", "y", "z"):
                errors.append(f"мебель {fid}/{part.get('name')}: cylinder должен быть x, y или z")
            if part.get("light") not in (None, "down", "up", "point"):   # светящаяся деталь: как светит в просмотрщике
                errors.append(f"мебель {fid}/{part.get('name')}: light должен быть down, up или point")
            fc = part.get("faces")                                 # грани другого цвета (только 3D)
            if fc is not None and not (isinstance(fc, dict) and fc and all(
                    d in ("n", "s", "e", "w", "u", "d") and m in fin.get("materials", {}) for d, m in fc.items())):
                errors.append(f"мебель {fid}/{part.get('name')}: faces — {{n|s|e|w|u|d: материал из 50_finish.yaml}}")
            if part.get("grain") not in (None, "x", "y", "z"):     # направление волокон дерева на детали (только 3D)
                errors.append(f"мебель {fid}/{part.get('name')}: grain должен быть x, y или z")
            pf = part.get("profile")             # контур сбоку [[y, z], …], вытянутый по x на rect (только 3D)
            pa = part.get("profile_axis", "x")   # y — контур [[x, z], …], вытянутый по y
            lo, hi = (r[1], r[3]) if pa == "x" else (r[0], r[2])
            if pa not in ("x", "y") or (pf is None and "profile_axis" in part):
                errors.append(f"мебель {fid}/{part.get('name')}: profile_axis должен быть x или y (вместе с profile)")
            elif pf is not None and not (isinstance(pf, list) and len(pf) >= 3
                                       and all(isinstance(q, list) and len(q) == 2
                                               and all(isinstance(c, (int, float)) for c in q) for q in pf)
                                       and all(lo - 0.5 <= q[0] <= hi + 0.5 and part["z0"] - 0.5 <= q[1] <= part["z1"] + 0.5
                                               for q in pf)):
                errors.append(f"мебель {fid}/{part.get('name')}: profile = [[{'yx'[pa == 'y']}, z], …] "
                              f"(≥ 3 точек, внутри rect по {'yx'[pa == 'y']} и z0…z1)")
            sk = part.get("sneaker")             # условный кроссовок (только 3D; scripts/gen/sneaker.py)
            if sk is not None:
                num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
                ok = (isinstance(sk, dict) and isinstance(sk.get("toe"), list) and len(sk["toe"]) == 2
                      and all(num(c) for c in sk["toe"]) and sk.get("heel") in ("n", "s")
                      and all(num(sk.get(k)) and sk[k] > 0 for k in ("length", "width", "height"))
                      and num(sk.get("angle")) and 0 <= sk["angle"] <= 90
                      and sk.get("side", "r") in ("l", "r") and sk.get("part", "upper") in ("sole", "upper", "lining"))
                if ok:
                    b = sneaker_bounds(sk, (r[0] + r[2]) / 2)
                    ok = (r[0] - 0.5 <= b[0] and b[2] <= r[2] + 0.5 and r[1] - 0.5 <= b[1] and b[3] <= r[3] + 0.5
                          and part["z0"] - 0.5 <= b[4] and b[5] <= part["z1"] + 0.5)
                if not ok:
                    errors.append(f"мебель {fid}/{part.get('name')}: sneaker = {{toe: [y, z], heel: n|s, angle: 0…90, length, "
                                  f"width, height, side: l|r, part: sole|upper|lining}}, кроссовок внутри rect и z0…z1")
            ch = part.get("chamfer")             # срез угла треугольником через всю толщину (только 3D)
            if ch is not None:
                lat = [k for k in ("x", "y") if k in (ch or {})] if isinstance(ch, dict) else []
                thin = "y" if (r[3] - r[1]) < (r[2] - r[0]) else "x"
                ok = (len(lat) == 1 and lat[0] != thin and ch[lat[0]] in ("min", "max") and ch.get("z") in ("min", "max")
                      and isinstance(ch.get("size"), (int, float)) and ch["size"] > 0
                      and ch["size"] < min(part["z1"] - part["z0"], (r[2] - r[0]) if lat[0] == "x" else (r[3] - r[1])))
                if not ok:
                    errors.append(f"мебель {fid}/{part.get('name')}: chamfer = {{x|y: min|max (вдоль ширины детали), z: min|max, size > 0}}")
            if part.get("stadium") and not part.get("cylinder"):
                errors.append(f"мебель {fid}/{part.get('name')}: stadium — только вместе с cylinder")
            lv = part.get("louver")              # дверца-жалюзи: рамка + наклонные ламели (только 3D)
            if lv is not None and not (isinstance(lv, dict) and lv.get("face") in ("e", "w", "n", "s")
                                       and all(isinstance(lv.get(k), (int, float)) and lv[k] > 0
                                               for k in ("stile", "rail", "pitch", "blade", "angle"))
                                       and lv["angle"] < 90):
                errors.append(f"мебель {fid}/{part.get('name')}: louver = {{face: e|w|n|s, stile, rail, pitch, blade > 0, angle 0…90}}")
            tl = part.get("tilt")                # наклон детали (только 3D): верх уходит в сторону to на angle°
            if tl is not None and not (isinstance(tl, dict) and tl.get("to") in DIRS
                                       and isinstance(tl.get("angle"), (int, float)) and 0 < tl["angle"] < 45
                                       and isinstance(tl.get("z", 0), (int, float))
                                       and isinstance(tl.get("at", 0), (int, float))):
                errors.append(f"мебель {fid}/{part.get('name')}: tilt = {{to: n|s|e|w, angle: 0…45, z?: высота оси, at?: ось на плане}}")
            shape = Polygon(part["outline"]) if "outline" in part else box(*r)
            if f.get("room") in rooms and not rooms[f["room"]].poly.buffer(5).contains(shape):
                errors.append(f"мебель {fid}/{part.get('name')}: выходит за помещение {f['room']}")
            if shape.intersection(wall_union).area > 100:
                errors.append(f"мебель {fid}/{part.get('name')}: пересекается со стеной")

    for f in (fu.get("furniture", []) or []) + (ap.get("appliances", []) or []):   # need — условие на другие переключатели
        own = (f.get("option") or {}).get("id") if isinstance(f.get("option"), dict) else None   # свой option — через when
        for part in f.get("parts", []):
            nd = part.get("need")
            if nd is None: continue
            where = f"мебель {f.get('id')}/{part.get('name')}: need"
            if not (isinstance(nd, dict) and nd):
                errors.append(f"{where} = {{id переключателя: вариант | [варианты] | true|false}}"); continue
            for oid, w in nd.items():
                opt = seen_opts.get(oid, (None, None))[1]
                if opt is None or oid == own:
                    errors.append(f"{where}: {oid} — не переключатель другого предмета (свой — через when)"); continue
                ids = [c.get("id") for c in opt["choices"]] if "choices" in opt else None
                ws = [w] if isinstance(w, str) else w
                ok = isinstance(w, bool) if ids is None else (
                    isinstance(ws, list) and ws and all(x in ids for x in ws))
                if not ok:
                    errors.append(f"{where}: {oid} — {'true|false' if ids is None else 'вариант из ' + str(ids)}")

    for O in openings.values():                      # leaf_stop ссылается на переключатель-выбор мебели (40/45)
        ls = O.leaf_stop
        if ls is None: continue
        opt = seen_opts.get(ls["option"], (None, {}))[1]
        ids = [c.get("id") for c in opt.get("choices", []) if isinstance(c, dict)]
        if not ids or any(x not in ids for x in ls["when"]) or set(ids) <= set(ls["when"]):
            errors.append(f"проём {O.id}: leaf_stop.option — переключатель-выбор мебели, when — часть его вариантов"
                          f"{' ' + str(ids) if ids else ''}")

    # блоки (балки, короба): контур + высоты; drop — свисает от потолка → z0/z1 (от пола квартиры, мм)
    ceil = proj["heights"]["ceiling"]["value"]
    blocks = []
    for b in shell.get("blocks") or []:
        bid = b.get("id")
        pts = b.get("points") or []
        if len(pts) < 3: errors.append(f"блок {bid}: нужно минимум 3 точки контура"); continue
        if not Polygon(pts).is_valid or Polygon(pts).area <= 0:
            errors.append(f"блок {bid}: контур points самопересекается или нулевой площади"); continue
        if "drop" in b:
            z0, z1 = ceil - b["drop"], ceil
        else:
            z0, z1 = b.get("z0"), b.get("z1", ceil)
        if not all(isinstance(v, (int, float)) for v in (z0, z1)) or not 0 <= z0 < z1 <= ceil:
            errors.append(f"блок {bid}: высоты z0 {z0} … z1 {z1} — нужно 0 ≤ z0 < z1 ≤ потолок {ceil}"); continue
        blocks.append({**b, "z0": z0, "z1": z1, "assumed": b.get("assumed", [])})

    items = {x.get("id") for x in [*(bi.get("builtin") or []), *(fu.get("furniture") or []), *(ap.get("appliances") or [])]}
    spans = shell.get("measured_spans") or []
    for p in spans:
        if not (isinstance(p, list) and len(p) == 2 and all(q in walls or q in openings or q in items for q in p)):
            errors.append(f"measured_spans: {p} — нужна пара id стен, проёмов или предметов")
    sz = proj.get("sizes") or {}
    for q in [*(sz.get("separate") or []), *(sz.get("passive") or []), *(sz.get("same_as") or {}), *(sz.get("same_as") or {}).values(), *(sz.get("guess") or {}), *(sz.get("body") or {}), *(sz.get("with_handle") or [])]:
        if q not in items: errors.append(f"00_project.yaml, sizes: нет предмета {q}")

    if errors:
        raise ModelError("Ошибки в данных модели:\n  - " + "\n  - ".join(errors))

    return Model(proj, walls, openings, rooms, blocks, fin,
                 bi.get("builtin", []), fu.get("furniture", []), ap.get("appliances", []) or [],
                 {"project": p0, "shell": p1, "openings": p2, "builtin": p3, "furniture": p4, "finish": p5, "appliances": p6},
                 bi.get("skirting"), spans)


def slat_rects(x: float, y: float, cover: float, size: float) -> list:
    """Ламели линии перегородки: квадрат size × size, зазор = size; от y сначала зазор, потом ламели по +y,
    пока последняя не закроет cover. Та же формула — в просмотрщике (scripts/web/viewer.js: slatRects)."""
    rects, i = [], 0
    while True:
        y0 = y + size + 2 * size * i
        rects.append([x, y0, x + size, y0 + size])
        if y0 + size >= y + cover:
            return rects
        i += 1


def expand_slats(f: dict, errors: list) -> None:
    """Параметрическая перегородка (поле slats предмета) → детали-ламели при толщине slats.size.
    В каждой детали — slat: параметры её линии (для пересчёта толщины в просмотрщике)."""
    sl, fid = f["slats"], f.get("id")
    keys = ("size", "min", "max", "step", "z0", "z1")
    if not (isinstance(sl, dict) and all(isinstance(sl.get(k), (int, float)) for k in keys)
            and 0 < sl["min"] <= sl["size"] <= sl["max"] and sl["step"] > 0 and sl["z1"] > sl["z0"]
            and sl.get("material") and isinstance(sl.get("lines"), list) and sl["lines"]):
        errors.append(f"мебель {fid}: slats = {{size, min ≤ size ≤ max, step > 0, z0 < z1, material, lines: [...]}}")
        return
    parts = list(f.get("parts", []) or [])
    for k, ln in enumerate(sl["lines"]):
        if not (isinstance(ln, dict) and all(isinstance(ln.get(c), (int, float)) for c in ("x", "y", "cover"))
                and ln["cover"] > 0):
            errors.append(f"мебель {fid}: slats.lines[{k}] = {{x, y, cover > 0, when?}}"); continue
        meta = {"line": k, "x": ln["x"], "y": ln["y"], "cover": ln["cover"],
                **{c: sl[c] for c in keys}}
        for i, r in enumerate(slat_rects(ln["x"], ln["y"], ln["cover"], sl["size"])):
            part = {"name": f"Ламель_{ln.get('when', k)}_{i + 1:02d}", "rect": r, "z0": sl["z0"], "z1": sl["z1"],
                    "material": sl["material"], "slat": meta}
            if "when" in ln:
                part["when"] = ln["when"]
            parts.append(part)
    f["parts"] = parts


def expand_panels(f: dict, errors: list) -> None:
    """Накладная панель (зеркало) с рамкой, края которой задают переключатели предмета (поле panels) → детали.
    panels: [{name, rect: [x0, y0, x1, y1] — панель на всю возможную площадь (тонкая сторона — толщина),
              material, z0, z1 — высота низа / верха от пола, inset — отступ с каждой стороны по ширине (по умолчанию 0),
              frame?: {name?, width, depth, face: n|s|e|w — наружная сторона, material}}].
    z0, z1, inset — число (мм) или id переключателя из options предмета: тогда id его вариантов — мм ("450").
    Для каждого сочетания вариантов — своя панель и 4 планки рамки с need {переключатель: вариант}."""
    fid = f.get("id")
    ops = {o.get("id"): o for o in (f.get("options") or []) if isinstance(o, dict)}
    parts = list(f.get("parts", []) or [])
    side_name = {"w": "запад", "e": "восток", "s": "юг", "n": "север"}
    for pn in f["panels"] or []:
        where = f"мебель {fid}: panels/{(pn or {}).get('name') if isinstance(pn, dict) else pn}"
        r = (pn or {}).get("rect") if isinstance(pn, dict) else None
        if not (isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) for v in r)
                and r[2] > r[0] and r[3] > r[1] and pn.get("name") and pn.get("material")):
            errors.append(f"{where} = {{name, rect: [x0, y0, x1, y1], material, z0, z1, inset?, frame?}}"); continue
        thin = "y" if (r[3] - r[1]) < (r[2] - r[0]) else "x"       # толщина панели; ширина — по другой оси
        keys, values = [], []                                       # переключатели панели и их варианты (мм)
        fixed = {}
        for k in ("z0", "z1", "inset"):
            v = pn.get(k, 0 if k == "inset" else None)
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                fixed[k] = v
            elif isinstance(v, str) and v in ops:
                try:
                    mm = [float(c["id"]) for c in ops[v]["choices"]]
                except (KeyError, TypeError, ValueError):
                    errors.append(f"{where}: {k}: {v} — id вариантов переключателя должны быть числами (мм)"); break
                keys.append((k, v)); values.append([(c["id"], m) for c, m in zip(ops[v]["choices"], mm)])
            else:
                errors.append(f"{where}: {k} — число (мм) или id переключателя из options предмета"); break
        else:
            fr = pn.get("frame")
            if fr is not None and not (isinstance(fr, dict) and fr.get("face") in DIRS and fr.get("material")
                                       and all(isinstance(fr.get(c), (int, float)) and fr[c] > 0 for c in ("width", "depth"))
                                       and (fr["face"] in ("n", "s")) == (thin == "y")):
                errors.append(f"{where}: frame = {{width > 0, depth > 0, face: n|s|e|w (поперёк толщины), material}}"); continue
            a0, a1 = (r[0], r[2]) if thin == "y" else (r[1], r[3])       # ширина панели вдоль стены
            t0, t1 = (r[1], r[3]) if thin == "y" else (r[0], r[2])       # толщина
            combos = [[]]
            for vs in values:
                combos = [c + [v] for c in combos for v in vs]
            for combo in combos:
                val = dict(fixed, **{k: m for (k, _), (_, m) in zip(keys, combo)})
                need = {oid: cid for (_, oid), (cid, _) in zip(keys, combo)}
                sfx = "".join(f"_{cid}" for cid, _ in combo)
                z0, z1, b0, b1 = val["z0"], val["z1"], a0 + val["inset"], a1 - val["inset"]
                w = fr["width"] if fr else 0
                if not (z1 - z0 > 2 * w and b1 - b0 > 2 * w and val["inset"] >= 0):
                    errors.append(f"{where}: при {need or 'размерах'} панель пустая (низ {z0:g}, верх {z1:g}, отступ {val['inset']:g})"); continue
                plan = (lambda u0, u1, v0, v1: [u0, v0, u1, v1]) if thin == "y" else (lambda u0, u1, v0, v1: [v0, u0, v1, u1])
                extra = {"need": dict(need)} if need else {}
                parts.append({"name": pn["name"] + sfx, "rect": plan(b0, b1, t0, t1), "z0": z0, "z1": z1,
                              "material": pn["material"], **extra})
                if not fr: continue
                f0, f1 = (t0 - fr["depth"], t0) if fr["face"] in ("s", "w") else (t1, t1 + fr["depth"])
                lo, hi = ("w", "e") if thin == "y" else ("s", "n")
                fn = fr.get("name", "Рамка_" + pn["name"])
                for nm, u0, u1, v0, v1 in ((side_name[lo], b0, b0 + w, z0, z1), (side_name[hi], b1 - w, b1, z0, z1),
                                           ("верх", b0 + w, b1 - w, z1 - w, z1), ("низ", b0 + w, b1 - w, z0, z0 + w)):
                    parts.append({"name": f"{fn}_{nm}{sfx}", "rect": plan(u0, u1, f0, f1), "z0": v0, "z1": v1,
                                  "material": fr["material"], **({"need": dict(need)} if need else {})})
    f["parts"] = parts


DIRS = {"n": (0, 1), "s": (0, -1), "e": (1, 0), "w": (-1, 0)}   # стороны света → единичный вектор на плане

SEAT_FACES = {   # куда смотрит сидящий → (lx, ly) шаблона в смещение от точки at (шаблон смотрит на −y)
    "s": lambda lx, ly: (lx, ly), "n": lambda lx, ly: (-lx, -ly),
    "w": lambda lx, ly: (ly, -lx), "e": lambda lx, ly: (-ly, lx)}


def expand_seats(f: dict, errors: list) -> None:
    """Одинаковые предметы в нескольких местах (стулья): поле seats предмета → детали.
    seats.template — детали в своих координатах: x поперёк (−w/2…w/2), y от переднего края (0) назад, лицом к −y;
    seats.places — [{at: [x, y] — середина переднего края, face: n|s|e|w — куда смотрит сидящий, when?}]."""
    st, fid = f["seats"], f.get("id")
    tpl, places = (st or {}).get("template"), (st or {}).get("places")
    if not (isinstance(tpl, list) and tpl and isinstance(places, list) and places):
        errors.append(f"мебель {fid}: seats = {{template: [детали], places: [{{at: [x, y], face, when?}}]}}"); return
    parts = list(f.get("parts", []) or [])
    for k, pl in enumerate(places, 1):
        at, face = (pl or {}).get("at"), (pl or {}).get("face")
        if not (isinstance(at, list) and len(at) == 2 and face in SEAT_FACES):
            errors.append(f"мебель {fid}: seats.places[{k - 1}] = {{at: [x, y], face: n|s|e|w, when?}}"); continue
        rot = SEAT_FACES[face]
        for t in tpl:
            r = t.get("rect")
            if not (isinstance(r, list) and len(r) == 4):
                errors.append(f"мебель {fid}: seats.template/{t.get('name')}: rect = [x0, y0, x1, y1]"); continue
            a, b = rot(r[0], r[1]), rot(r[2], r[3])
            part = {**t, "name": f"{pl.get('name', f'Стул{k}')}_{t.get('name', '')}",
                    "rect": [at[0] + min(a[0], b[0]), at[1] + min(a[1], b[1]),
                             at[0] + max(a[0], b[0]), at[1] + max(a[1], b[1])]}
            if t.get("profile") is not None:
                errors.append(f"мебель {fid}: seats.template/{t.get('name')}: profile в seats не поддерживается")
            if isinstance(t.get("tilt"), dict) and "at" in t["tilt"]:
                errors.append(f"мебель {fid}: seats.template/{t.get('name')}: tilt.at в seats не поддерживается")
            if isinstance(t.get("tilt"), dict) and t["tilt"].get("to") in DIRS:   # наклон поворачивается вместе с предметом
                d = rot(*DIRS[t["tilt"]["to"]])
                part["tilt"] = {**t["tilt"], "to": next(k for k, v in DIRS.items() if v == d)}
            if t.get("grain") in ("x", "y") and rot(1, 0)[0] == 0:          # поворот на 90°: волокна x ↔ y
                part["grain"] = "y" if t["grain"] == "x" else "x"
            if t.get("cylinder") in ("x", "y") and rot(1, 0)[0] == 0:       # поворот на 90°: ось цилиндра x ↔ y
                part["cylinder"] = "y" if t["cylinder"] == "x" else "x"
            if "when" in pl:
                part["when"] = pl["when"]
            parts.append(part)
    f["parts"] = parts


def fillet_path(points: list, r: float, seg: int = 8) -> list:
    """Polyline with every inner corner rounded by an arc of radius r (seg segments per arc); r = 0 → as is."""
    if r <= 0 or len(points) < 3:
        return [list(map(float, p)) for p in points]
    out = [list(map(float, points[0]))]
    for A, P, B in zip(points, points[1:], points[2:]):
        u = (A[0] - P[0], A[1] - P[1]); v = (B[0] - P[0], B[1] - P[1])
        lu, lv = math.hypot(*u), math.hypot(*v)
        u = (u[0] / lu, u[1] / lu); v = (v[0] / lv, v[1] / lv)
        th = math.acos(max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1])))     # angle between the two legs
        if th > math.pi - 1e-6:                                            # straight → no arc
            out.append([float(P[0]), float(P[1])]); continue
        t = r / math.tan(th / 2)                                           # P → tangent points
        if t > min(lu, lv) + 1e-6:                                         # (два скругления на одном отрезке не проверяются)
            raise ValueError(f"скругление {r} не помещается у точки {P}")
        bis = (u[0] + v[0], u[1] + v[1]); lb = math.hypot(*bis); bis = (bis[0] / lb, bis[1] / lb)
        d = r / math.sin(th / 2)
        C = (P[0] + bis[0] * d, P[1] + bis[1] * d)
        T1 = (P[0] + u[0] * t, P[1] + u[1] * t); T2 = (P[0] + v[0] * t, P[1] + v[1] * t)
        a1 = math.atan2(T1[1] - C[1], T1[0] - C[0]); a2 = math.atan2(T2[1] - C[1], T2[0] - C[0])
        da = (a2 - a1 + math.pi) % (2 * math.pi) - math.pi                 # short way round
        out += [[C[0] + r * math.cos(a1 + da * i / seg), C[1] + r * math.sin(a1 + da * i / seg)] for i in range(seg + 1)]
    out.append(list(map(float, points[-1])))
    return [[round(x, 2), round(y, 2)] for x, y in out]


def expand_path(part: dict, errors: list, where: str) -> None:
    """Part laid along a line: path {points: [[x, y], …], fillet: r (0), width: мм поперёк линии}.
    Adds path_pts (corners rounded), outline (контур полосы шириной width — для DXF и 3D) and rect = its bounding box."""
    pa = part.get("path")
    if pa is None:
        return
    pts = pa.get("points") if isinstance(pa, dict) else None
    if not (isinstance(pts, list) and len(pts) >= 2 and all(isinstance(p, list) and len(p) == 2 for p in pts)
            and isinstance(pa.get("width"), (int, float)) and pa["width"] > 0
            and isinstance(pa.get("fillet", 0), (int, float)) and pa.get("fillet", 0) >= 0):
        errors.append(f"{where}: path = {{points: [[x, y], …] (≥2), width > 0, fillet ≥ 0}}"); return
    try:
        pp = fillet_path(pts, pa.get("fillet", 0))
    except ValueError as e:
        errors.append(f"{where}: {e}"); return
    poly = LineString(pp).buffer(pa["width"] / 2, cap_style=2, join_style=2, mitre_limit=3)
    part["path_pts"] = pp
    part["outline"] = [[round(x, 2), round(y, 2)] for x, y in list(poly.exterior.coords)[:-1]]
    part["rect"] = [round(v, 2) for v in poly.bounds]


def part_when(part: dict):
    """`when` of a part as a list of choice ids (choice option) or a bool (checkbox option); None = always shown."""
    w = part.get("when")
    return [w] if isinstance(w, str) else w


def option_defaults(items: list) -> dict:
    """option id → its default (choice id or bool) over all furniture/appliance items (option and options list)."""
    res = {f["option"]["id"]: (f["option"]["default"] if "choices" in f["option"] else bool(f["option"].get("default", False)))
           for f in items if isinstance(f.get("option"), dict) and f["option"].get("id")}
    for f in items:
        for o in f.get("options") or []:
            res[o["id"]] = o["default"]
    return res


def need_ok(need: dict, values: dict) -> bool:
    """Part's `need` {option id: choice id | [ids] | true|false} holds for the option values `values`."""
    for oid, w in (need or {}).items():
        v = values.get(oid)
        if isinstance(w, bool):
            if bool(v) != w: return False
        elif v not in ([w] if isinstance(w, str) else w):
            return False
    return True


def in_default_variant(item: dict, part: dict, defaults: dict = None) -> bool:
    """Part shown in the default variant of its item (option.default); parts without `when` are always shown.
    Checkbox option: when true|false == default. Choice option (choices): default ∈ when (id or list of ids).
    Door parts (door + state): shown by default only closed.
    need — extra condition on other options (defaults: option_defaults of all items; None — need not checked)."""
    if part.get("state") == "open":
        return False
    if defaults is not None and not need_ok(part.get("need"), defaults):
        return False
    if "when" not in part:
        return True
    opt = item.get("option") or {}
    if "choices" in opt:
        return opt.get("default") in part_when(part)
    return part["when"] == bool(opt.get("default", False))


def walls_by_type(m: Model, cut=True):
    """Union per type with priority ext > party > int; railing separate. Optionally cut openings (plan view)."""
    u = {t: unary_union([w.poly for w in m.walls.values() if w.type == t]) for t in WALL_TYPES}
    res = {"ext": u["ext"]}
    res["party"] = u["party"].difference(res["ext"])
    res["int"] = u["int"].difference(res["ext"]).difference(res["party"])
    res["railing"] = u["railing"].difference(res["ext"]).difference(res["party"]).difference(res["int"])
    if cut and m.openings:
        cuts = unary_union([o.cut for o in m.openings.values()])
        res = {k: v.difference(cuts).buffer(0) for k, v in res.items()}
    return res


def wall_frame_at(w: Wall, s: float):
    """Point on wall axis at distance s, unit direction d, left normal n."""
    L = w.axis.length
    a, b = (s, min(s + 1, L)) if s + 1 <= L else (max(s - 1, 0), s)
    p, q = w.axis.interpolate(a), w.axis.interpolate(b)
    dx, dy = q.x - p.x, q.y - p.y; k = math.hypot(dx, dy) or 1
    d = (dx / k, dy / k); n = (-d[1], d[0])
    pt = w.axis.interpolate(s)
    return (pt.x, pt.y), d, n
