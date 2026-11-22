# Квартира — 3D-модель

3D-просмотрщик: **https://mench32.github.io/house/** (крутить, смотреть сверху, ходить внутри, слои, свет).

Модель собирается автоматически из текстовых данных: YAML → DXF-план → Blender → glTF для браузера.

| Что | Где |
|---|---|
| **Данные квартиры (источник правды)** | `data/model/*.yaml`, правила правки в `data/model/README.md` |
| План этапов и журнал | `PLAN.md` |
| Решения по 3D | `DESIGN_3D.md` |
| Скрипты сборки | `scripts/` (`build.py`, `gen/`, `blender/`, `web/`) |
| Текстуры | `textures/` |
| Страница для GitHub Pages | `docs/` (обновляется `./rebuild.sh`) |

## Команды
```
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt   # один раз
brew install --cask blender                                          # один раз
./rebuild.sh     # пересобрать всё: DXF, Blender (build/apt205.blend), рендеры, 3D для браузера, docs/
./view.sh        # открыть 3D локально
```
После `./rebuild.sh` закоммитить и запушить `docs/` — страница на GitHub Pages обновится сама.

Исходный скан плана, PDF и фото в репозиторий не входят.
