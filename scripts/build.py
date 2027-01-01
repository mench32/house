"""Build all outputs from data/model/*.yaml (or another model folder).

    .venv/bin/python -I scripts/build.py [OUT_DIR] [MODEL_DIR]
        OUT_DIR   default: build/
        MODEL_DIR default: data/model (квартира 205); data/storage — кладовка (сборка в build/storage)

Outputs: <slug>_plan.dxf, <slug>_plan_with_scan.dxf (+ scan_underlay.png; только если project.scan_underlay),
         geometry.json, summary.txt, dims.json (размеры стен и проёмов для просмотрщика), site.json (слой 60 — участок/пейзаж, только для просмотрщика; если есть 60_site.yaml)
         slug — project: slug в 00_project.yaml (по умолчанию apt205)
"""
import sys, pathlib, json
import yaml
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gen.model import load_model, walls_by_type, ModelError, ROOT, MODEL_DIR
from gen.export_dxf import export_dxf
from gen.export_geometry import export_geometry
from gen.export_dims import export_dims


def export_site(path, model_dir):
    """Слой 60 (участок, пейзаж): YAML → JSON для просмотрщика; {value, src} → value.
    Рельеф (site.terrain) → terrain.bin рядом: кольца высот Int16 в дециметрах, подряд.
    Нет 60_site.yaml (кладовка) — site.json не пишется."""
    src = model_dir / "60_site.yaml"
    if not src.exists():
        path.unlink(missing_ok=True); return
    data = yaml.safe_load(src.read_text()) or {}
    def flat(v):                                   # убрать src; {value: x} → x
        if not isinstance(v, dict): return v
        v = {k: x for k, x in v.items() if k != "src"}
        return v["value"] if set(v) == {"value"} else v
    site = {k: flat(v) for k, v in (data.get("site") or {}).items()}
    t = site.get("terrain")
    if t:
        import numpy as np
        from gen.terrain import build_rings
        try:
            h0, rings = build_rings(site["location"]["lat"], site["location"]["lon"], t)
        except FileNotFoundError as e:
            print("Рельеф пропущен:", e); site.pop("terrain")
        else:
            blob, off = [], 0
            for r, h in zip(t["rings"], rings):
                a = np.round(h * 10).astype("<i2"); blob.append(a.tobytes())
                r.update(n=int(a.shape[0]), offset=off); off += a.size
            (path.parent / "terrain.bin").write_bytes(b"".join(blob))
            t.update(h0=round(h0, 2), scale=0.1, file="terrain.bin")
            print(f"Рельеф: высота земли у дома {h0:.1f} м, колец {len(rings)}, точек {off}, "
                  f"мин/макс {min(float(h.min()) for h in rings):.0f}/{max(float(h.max()) for h in rings):.0f} м")
    path.write_text(json.dumps({"site": site}, ensure_ascii=False, indent=1))


def main():
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build"
    model_dir = pathlib.Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else MODEL_DIR
    out.mkdir(parents=True, exist_ok=True)
    try:
        m = load_model(model_dir)
    except ModelError as e:
        print(e); sys.exit(1)
    P = m.project.get("project") or {}                 # 00_project.yaml → project: {name, slug, scan_underlay, …}
    slug = P.get("slug", "apt205")
    e1 = export_dxf(m, out / f"{slug}_plan.dxf")
    from gen.export_dxf import SCAN
    if not P.get("scan_underlay", True):        # подложка — скан листа квартиры; у кладовки её нет
        e2 = "без подложки (project.scan_underlay: false)"
    else:
        e2 = export_dxf(m, out / f"{slug}_plan_with_scan.dxf", with_scan=True) if SCAN.exists() else "нет скана (пропущено)"
    hashes = export_geometry(m, out / "geometry.json")
    export_dims(m, out / "dims.json")
    export_site(out / "site.json", model_dir)

    lines = [f"{P.get('name', slug)} — сводка сборки", ""]
    indoor = sum(r.poly.area for r in m.rooms.values() if not r.outdoor) / 1e6
    outdoor = sum(r.poly.area for r in m.rooms.values() if r.outdoor) / 1e6
    lines.append("Помещения (м²):")
    for r in m.rooms.values():
        lines.append(f"  {r.id:7} {r.name:30} {r.poly.area / 1e6:6.2f}")
    lines += [f"  жилая: {indoor:.2f}   балконы: {outdoor:.2f}", ""]
    wt = walls_by_type(m, cut=False)
    lines.append("Стены (площадь в плане, без вырезов, м²): " + ", ".join(f"{k} {v.area / 1e6:.2f}" for k, v in wt.items()))
    lines.append(f"Стен: {len(m.walls)}, проёмов: {len(m.openings)}, помещений: {len(m.rooms)}")
    assumed = [f"{o.id}:{'/'.join(o.assumed)}" for o in m.openings.values() if o.assumed]
    hs = [k for k, v in m.project["heights"].items() if isinstance(v, dict) and v.get("src") == "assumed"]
    lines.append("Допущения: высоты " + ", ".join(hs) + "; проёмы " + ", ".join(assumed))
    lines.append(f"DXF audit: ошибок {e1} / {e2}")
    lines.append("Хэши слоёв: " + ", ".join(f"{k}={v}" for k, v in hashes.items()))
    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
