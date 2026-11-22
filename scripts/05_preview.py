"""Stage 5: render DXF files to PNG for visual check (re-reads the saved DXF)."""
import sys, pathlib, ezdxf, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from ezdxf.addons.drawing import RenderContext, Frontend
from ezdxf.addons.drawing.matplotlib import MatplotlibBackend
from ezdxf.addons.drawing.config import Configuration, BackgroundPolicy, ColorPolicy
d = pathlib.Path(sys.argv[1])
for name, hide in (("apt205_plan.dxf", set()), ("apt205_plan_with_scan.dxf", {"A-WALL-HATCH", "A-AREA-IDEN", "A-OPEN"})):
    doc = ezdxf.readfile(d / name)
    fig = plt.figure(figsize=(14, 13)); ax = fig.add_axes([0, 0, 1, 1])
    for ln in hide: doc.layers.get(ln).off()
    ctx = RenderContext(doc)
    cfg = Configuration(background_policy=BackgroundPolicy.WHITE, color_policy=ColorPolicy.COLOR,
                        lineweight_scaling=1.5)
    Frontend(ctx, MatplotlibBackend(ax), config=cfg).draw_layout(doc.modelspace())
    ax.set_aspect("equal")
    fig.savefig(d / name.replace(".dxf", "_preview.png"), dpi=220); plt.close(fig)
    print("ok", name)
