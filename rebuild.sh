#!/bin/sh
# Полная пересборка: YAML (data/model) → DXF + geometry.json → Blender (build/apt205.blend) + рендеры
#                    → 3D для браузера (build/web: apt205.glb + просмотрщик)
# Пересобираются только изменённые слои 3D (и те, что выше).
set -e
cd "$(dirname "$0")"
.venv/bin/python -I scripts/build.py build
blender --background --python scripts/blender/build_3d.py -- build/geometry.json build/apt205.blend build/renders 2>&1 \
  | grep -E "REBUILT|OBJECTS|RENDERS|Error|Traceback" || true
mkdir -p build/web
cp scripts/web/index.html scripts/web/viewer.js scripts/web/raskroj.html build/site.json build/terrain.bin build/web/
blender --background build/apt205.blend --python scripts/blender/export_web.py -- build/web/apt205.glb 2>&1 \
  | grep -E "WEB EXPORT|Error|Traceback" || true
# страница для GitHub Pages (папка docs/ в репозитории)
mkdir -p docs
cp build/web/index.html build/web/viewer.js build/web/raskroj.html build/web/apt205.glb build/web/site.json build/web/terrain.bin docs/
# метка версии у скрипта: телефон/браузер не возьмёт старый viewer.js из кэша (GitHub Pages кэширует на 10 мин)
V=$(date +%Y%m%d%H%M%S)
sed -i.bak "s|src=\"viewer.js[^\"]*\"|src=\"viewer.js?v=$V\"|" docs/index.html && rm -f docs/index.html.bak   # -i.bak: работает и в macOS, и в Linux
touch docs/.nojekyll
