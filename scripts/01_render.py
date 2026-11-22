"""Stage 1: inspect PDF and render pages to PNG."""
import sys, pathlib, fitz

pdf = pathlib.Path(sys.argv[1])
out = pathlib.Path(sys.argv[2]); out.mkdir(parents=True, exist_ok=True)
(out / "pages").mkdir(exist_ok=True); (out / "previews").mkdir(exist_ok=True)
doc = fitz.open(pdf)
lines = [f"# Stage 1 report\n", f"Source: `{pdf.name}`  ", f"Pages: {len(doc)}\n",
         "| Page | Size (mm) | Embedded images (px) | Img DPI | Vector paths | Text chars | Render |",
         "|---|---|---|---|---|---|---|"]
for i, page in enumerate(doc, 1):
    w_mm, h_mm = page.rect.width / 72 * 25.4, page.rect.height / 72 * 25.4
    imgs = []
    for info in page.get_image_info():
        bw, bh = info["width"], info["height"]
        bbox_w_in = (info["bbox"][2] - info["bbox"][0]) / 72
        imgs.append((bw, bh, round(bw / bbox_w_in) if bbox_w_in else 0))
    max_dpi = max((d for *_, d in imgs), default=300)
    dpi = min(max(max_dpi, 150), 400)  # render at native resolution, capped
    pix = page.get_pixmap(dpi=dpi)
    pix.save(out / "pages" / f"page_{i:02d}.png")
    page.get_pixmap(dpi=40).save(out / "previews" / f"page_{i:02d}.png")
    txt = len(page.get_text().strip())
    paths = len(page.get_drawings())
    img_s = ", ".join(f"{a}×{b}" for a, b, _ in imgs) or "—"
    dpi_s = ", ".join(str(d) for *_, d in imgs) or "—"
    lines.append(f"| {i} | {w_mm:.0f}×{h_mm:.0f} | {img_s} | {dpi_s} | {paths} | {txt} | {pix.width}×{pix.height} @ {dpi}dpi |")
    print(lines[-1])
(out / "report.md").write_text("\n".join(lines) + "\n")
