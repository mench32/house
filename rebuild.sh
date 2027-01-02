#!/bin/sh
# Полная пересборка: YAML → DXF + geometry.json → Blender (.blend) + рендеры → 3D для браузера (build/web)
#   квартира: data/model   → build/          (apt205.blend, renders/)   → build/web/apt205.glb  + index.html
#   кладовка: data/storage → build/storage/  (storage.blend, renders/)  → build/web/storage.glb + storage.html
# Пересобираются только изменённые слои 3D (и те, что выше).
set -e
cd "$(dirname "$0")"

# build_model <папка YAML> <папка сборки> <имя .blend и .glb>
build_model() {
  .venv/bin/python -I scripts/build.py "$2" "$1"
  blender --background --python scripts/blender/build_3d.py -- "$2/geometry.json" "$2/$3.blend" "$2/renders" 2>&1 \
    | grep -E "REBUILT|OBJECTS|RENDERS|Error|Traceback" || true
  mkdir -p build/web
  blender --background "$2/$3.blend" --python scripts/blender/export_web.py -- "build/web/$3.glb" 2>&1 \
    | grep -E "WEB EXPORT|Error|Traceback" || true
}

build_model data/model build apt205
build_model data/storage build/storage storage

WEB="index.html storage.html viewer.js photo.js viewer.css raskroj.html"
for f in $WEB; do cp "scripts/web/$f" build/web/; done
cp build/site.json build/terrain.bin build/dims.json build/web/
# страница для GitHub Pages (папка docs/ в репозитории)
mkdir -p docs
cd build/web && cp $WEB apt205.glb storage.glb site.json terrain.bin dims.json ../../docs/ && cd ../..
# метка версии у скрипта и стилей: телефон/браузер не возьмёт старые из кэша (GitHub Pages кэширует на 10 мин)
V=$(date +%Y%m%d%H%M%S)
for f in docs/index.html docs/storage.html; do      # -i.bak: работает и в macOS, и в Linux
  sed -i.bak -e "s|src=\"viewer.js[^\"]*\"|src=\"viewer.js?v=$V\"|" -e "s|href=\"viewer.css[^\"]*\"|href=\"viewer.css?v=$V\"|" "$f" && rm -f "$f.bak"
done
touch docs/.nojekyll
