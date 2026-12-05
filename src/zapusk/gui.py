# SPDX-License-Identifier: GPL-3.0-or-later
"""Slint-based lightweight desktop interface for Zapusk."""

import asyncio
import json
import pathlib
import subprocess

import slint

from zapusk.core import library
from zapusk.core.presets import PRESETS
from zapusk.core.runner import launch
from zapusk.core.prefix import prefix_path
from zapusk.core.util import DATA_DIR, LOGS_DIR, ensure_dirs

UI_FILE = pathlib.Path(__file__).with_name("ui.slint")
THEMES = ("Cyber", "Matrix", "Sunset", "Sakura", "Xbox 360", "Windows XP", "Windows 95")


def _config():
    path = DATA_DIR / "config.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_config(values):
    config = _config()
    config.update(values)
    (DATA_DIR / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _prepare_game(game):
    from zapusk.core.deps import fix_game

    preset = PRESETS.get(game.get("preset"), PRESETS["dx11"])
    prefix = prefix_path(game["slug"], game.get("shared_prefix", False))
    log = LOGS_DIR / f"{game['slug']}.log"
    fix_game(prefix, preset, log=str(log), progress=lambda _message: None)


def _pick_executable():
    """Use a native desktop picker when available; manual path entry remains supported."""
    if shutil_which("zenity"):
        result = subprocess.run(
            ["zenity", "--file-selection", "--title=Выбери EXE игры",
             "--file-filter=Windows executable | *.exe"],
            capture_output=True, text=True, check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    if shutil_which("kdialog"):
        result = subprocess.run(
            ["kdialog", "--getopenfilename", str(pathlib.Path.home()),
             "*.exe|Windows executable"],
            capture_output=True, text=True, check=False,
        )
        return result.stdout.strip() if result.returncode == 0 else ""
    return ""


def shutil_which(command):
    from shutil import which
    return which(command)


def run_gui():
    ensure_dirs()
    components = slint.load_file(str(UI_FILE))

    class ZapuskWindow(components.MainWindow):
        def __init__(self):
            super().__init__()
            self.games = slint.ListModel([])
            self.theme = _config().get("theme", "Cyber")
            if self.theme not in THEMES:
                self.theme = "Cyber"
            self.refresh_games()

        def refresh_games(self):
            items = [
                {
                    "name": game["name"],
                    "exe": game["exe"],
                    "preset": game.get("preset", "dx11"),
                }
                for game in library.games()
            ]
            self.games = slint.ListModel(items)
            if self.selected_game and not library.get(self.selected_game):
                self.selected_game = ""

        def _selected(self):
            name = self.selected_game
            return library.get(name) if name else None

        @slint.callback
        def select_game(self, name):
            self.selected_game = name
            game = library.get(name)
            if game:
                state = "подготовлена" if game.get("setup_done") else "ещё не подготовлена"
                self.status = f"{game['name']}: {state}. Путь сохранён в библиотеке."

        @slint.callback
        def set_theme(self, name):
            if name not in THEMES:
                return
            self.theme = name
            _save_config({"theme": name})

        @slint.callback
        def browse_exe(self):
            selected = _pick_executable()
            if selected:
                self.game_exe = selected
                if not self.game_name:
                    self.game_name = pathlib.Path(selected).stem
            else:
                self.status = (
                    "Файловый диалог не найден. Вставь полный путь к EXE "
                    "в поле вручную."
                )

        @slint.callback
        def add_game(self):
            name = self.game_name.strip()
            exe = str(pathlib.Path(self.game_exe.strip()).expanduser())
            if not name or not self.game_exe.strip():
                self.status = "Укажи название игры и путь к её EXE."
                return
            if not pathlib.Path(exe).is_file():
                self.status = "Файл не найден. Нужен путь к EXE уже установленной игры."
                return
            try:
                game = library.add(name, exe, "dx11")
                library.update(name, {
                    "install_once": True,
                    "setup_done": False,
                    "installed_exe": exe,
                })
            except ValueError as error:
                self.status = str(error)
                return
            self.selected_game = game["name"]
            self.game_name = ""
            self.game_exe = ""
            self.refresh_games()
            self.status = (
                f"{name} добавлена. Путь сохранён. Установщик повторно запускать "
                "не придётся."
            )

        @slint.callback
        def launch_game(self):
            game = self._selected()
            if not game:
                self.status = "Сначала выбери игру в библиотеке."
                return
            if not pathlib.Path(game["exe"]).is_file():
                self.status = (
                    "Файл игры перемещён или удалён. Добавь актуальный EXE заново."
                )
                return
            try:
                launch(game)
                self.status = f"Запуск отправлен: {game['name']}."
            except (OSError, RuntimeError, ValueError) as error:
                self.status = f"Не удалось запустить игру: {error}"

        @slint.callback
        def prepare_game(self):
            game = self._selected()
            if not game:
                self.status = "Сначала выбери игру в библиотеке."
                return
            if game.get("setup_done"):
                self.status = (
                    f"{game['name']} уже подготовлена. Повторная настройка не нужна."
                )
                return
            self.status = f"Подготавливаем {game['name']} один раз…"
            asyncio.create_task(self._prepare_selected(game["name"]))

        async def _prepare_selected(self, name):
            game = library.get(name)
            if not game:
                self.status = "Игра больше не найдена в библиотеке."
                return
            try:
                await asyncio.to_thread(_prepare_game, game)
                library.update(name, {"setup_done": True})
                self.status = (
                    f"{name} подготовлена. Результат сохранён, повторять настройку "
                    "при следующих запусках не нужно."
                )
            except Exception as error:
                self.status = f"Подготовка не завершилась: {error}"

        @slint.callback
        def remove_game(self):
            game = self._selected()
            if not game:
                self.status = "Сначала выбери игру."
                return
            library.remove(game["name"])
            self.selected_game = ""
            self.refresh_games()
            self.status = f"{game['name']} удалена из библиотеки. Файлы игры не удалялись."

    app = ZapuskWindow()
    app.run()
    return 0
