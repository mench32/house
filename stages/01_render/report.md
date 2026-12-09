# Stage 1 report

Source: `Appendix_C_ΣΧΕΔΙΑ_ΑΔΕΙΑΣ_ΟΙΚΟΔΟΜΗΣ_BUILDING_PERMIT_PLANS (2).pdf`  
Pages: 1

| Page | Size (mm) | Embedded images (px) | Img DPI | Vector paths | Text chars | Render |
|---|---|---|---|---|---|---|
| 1 | 594×424 | 7016×5006 | 300 | 2 | 14 | 7016×5006 @ 300dpi |

## Findings
- 1 page, A2 sheet, scanned on RICOH MP W6700 at 300 dpi (raster image + overlaid text "205", "Appendix C").
- Sheet: **ΠΟΛΥΚΑΤΟΙΚΙΑ — SECOND FLOOR PLAN**, scale **1:100**, project 1317 "Parekklisia Project", sheet 03.
- At 1:100 and 300 dpi: 1 px ≈ 0.0847 mm on paper ≈ **8.47 mm real** (to be verified in stage 4 via dimensions).
- Apartment 205 is at the top-left (grid axes 1A–4 / A–Γ), already highlighted with a green overlay.
- Rooms in 205: ΥΠΝΟΔΩΜΑΤΙΟ 1, ΥΠΝΟΔΩΜΑΤΙΟ 2, 2× WC, ΚΟΥΖΙΝΑ, ΚΑΘΙΣΤΙΚΟ, ΤΡΑΠΕΖΑΡΙΑ, 2× ΚΑΛΥΜΜΕΝΗ ΒΕΡΑΝΤΑ.
- **No sections/elevations in this PDF** → heights (stage 7) must come from another source or standard values.
- Green overlay tints the lines inside 205 — stage 3 must neutralise it before contrast enhancement.

## Files
- `pages/page_01.png` — full-resolution render 7016×5006 (300 dpi)
- `previews/page_01.png` — 40 dpi thumbnail
- `previews/page_01_overview.jpg` — 1800 px overview
- Script: `scripts/01_render.py`
