#!/bin/sh
# Установка и полная сборка на новом компьютере (macOS или Linux) — один запуск:
#   ./setup.sh
# Что делает: проверяет python3 и Blender (на macOS ставит Blender через Homebrew),
# создаёт .venv и ставит пакеты из requirements.txt, затем запускает ./rebuild.sh.
# Повторный запуск безопасен: уже установленное пропускается.
set -e
cd "$(dirname "$0")"

say() { printf '\n== %s\n' "$1"; }
die() { printf '\nОШИБКА: %s\n' "$1" >&2; exit 1; }

OS=$(uname -s)

say "Python"
command -v python3 >/dev/null 2>&1 || die "нет python3. macOS: xcode-select --install (или brew install python); Linux: sudo apt install python3 python3-venv"
python3 --version

say "Blender"
if ! command -v blender >/dev/null 2>&1; then
  if [ "$OS" = "Darwin" ]; then
    command -v brew >/dev/null 2>&1 || die "нет Homebrew — поставьте его с https://brew.sh и запустите ./setup.sh ещё раз"
    brew install --cask blender
  else
    die "нет blender в PATH. Linux: sudo snap install blender --classic (или скачайте с https://www.blender.org/download/)"
  fi
fi
blender --version 2>/dev/null | head -1
echo "(модель собиралась на Blender 5.3.0; при ошибках сборки сначала проверьте версию)"

say "Python-окружение (.venv)"
[ -x .venv/bin/python ] || python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip -q
.venv/bin/python -m pip install -r requirements.txt -q
echo "пакеты установлены"

say "Сборка (./rebuild.sh)"
./rebuild.sh

say "Готово"
echo "Посмотреть 3D локально: ./view.sh"
