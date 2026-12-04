"""Скачать плитки высот для рельефа вокруг дома (слой 60_site.yaml: location, terrain.rings).

    .venv/bin/python -I scripts/fetch_terrain.py

Плитки — AWS Terrain Tiles (terrarium, открытые данные, без ключа) → data/site/terrarium/{z}/{x}/{y}.png.
Уже скачанные пропускаются. Сборка (scripts/build.py) читает только эти файлы и в сеть не ходит.
"""
import sys, pathlib, urllib.request
import yaml
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from gen.terrain import ROOT, TILES, URL, ring_tiles, check_rings


def main():
    site = yaml.safe_load((ROOT / "data" / "model" / "60_site.yaml").read_text())["site"]
    lat, lon = site["location"]["lat"], site["location"]["lon"]
    rings = site["terrain"]["rings"]; check_rings(rings)
    got = new = 0
    for r in rings:
        for (z, x, y) in ring_tiles(lat, lon, r):
            p = TILES / str(z) / str(x) / f"{y}.png"
            got += 1
            if p.exists():
                continue
            p.parent.mkdir(parents=True, exist_ok=True)
            req = urllib.request.Request(URL.format(z=z, x=x, y=y), headers={"User-Agent": "apt205-terrain/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            if not data.startswith(b"\x89PNG"):
                sys.exit(f"не PNG: {z}/{x}/{y}")
            p.write_bytes(data); new += 1
    print(f"плиток высот: {got}, скачано новых: {new} → {TILES.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
