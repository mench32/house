"""Build all outputs from data/model/*.yaml.

    .venv/bin/python -I scripts/build.py [OUT_DIR]      (default: build/)

Outputs: apt205_plan.dxf, apt205_plan_with_scan.dxf (+ scan_underlay.png), geometry.json, summary.txt
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gen.model import load_model, walls_by_type, ModelError, ROOT
from gen.export_dxf import export_dxf
from gen.export_geometry import export_geometry


def main():
    out = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "build"
    out.mkdir(parents=True, exist_ok=True)
    try:
        m = load_model()
    except ModelError as e:
        print(e); sys.exit(1)
    e1 = export_dxf(m, out / "apt205_plan.dxf")
    from gen.export_dxf import SCAN
    e2 = export_dxf(m, out / "apt205_plan_with_scan.dxf", with_scan=True) if SCAN.exists() else "нет скана (пропущено)"
    hashes = export_geometry(m, out / "geometry.json")

    lines = ["Квартира 205 — сводка сборки", ""]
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
