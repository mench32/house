# Stage 3 report — crop & straighten

Script: `scripts/03_crop.py` (re-runnable).

## What was done
1. Extracted the **raw embedded JPEG scan** (7016×5006, 300 dpi) — it has no green overlay or labels,
   since those are PDF annotations. No colour removal needed.
2. Skew measured from 37 long grid/wall lines: **0.382°** (clockwise). Page rotated to compensate.
   Residual skew after correction: **−0.04°** (< 1 mm over the apartment width). Lines are consistent
   in X and Y → pure rotation, no perspective correction needed (flatbed/roll scan).
3. Cropped apartment 205 + margins so that grid bubbles (1A, 2A, 3A, 4 / A, B, Γ) and
   dimension chains (top: 325 / 330 / 385; left: 450 / 405) are included.
4. Enhanced: background flattening + CLAHE (gray) and Otsu binarisation (b/w).

## Files
| File | Content |
|---|---|
| `00_scan_raw.png` | Full clean scan (no annotations), not rotated |
| `01_crop_color.png` | Deskewed colour crop, 2693×2010 px |
| `02_crop_gray.png` | Enhanced grayscale — **main working image for stage 4** |
| `03_crop_bw.png` | Black/white version (for line detection in stage 5–6) |
| `preview.jpg` | 1600 px preview, green box = approx. apartment bounds |
| `meta.json` | Skew, crop window, apartment box in crop px, nominal scale |

## Notes for next stages
- Nominal scale: 1 px = 8.47 mm (1:100 @ 300 dpi) — to be calibrated against grid dimensions in stage 4.
- Small dimension numbers inside rooms are readable (e.g. 165, 170, 240, 205, 163, 315, 305, 335, 390, 572, 715).
