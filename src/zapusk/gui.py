# SPDX-License-Identifier: GPL-3.0-or-later
"""Slint desktop interface for ZapuskP."""

import asyncio
import json
import os
import pathlib

import slint

from zapusk.core import library
from zapusk.core.presets import PRESETS
from zapusk.core.runner import launch
from zapusk.core.prefix import game_prefix
from zapusk.core.util import DATA_DIR, LOGS_DIR, ensure_dirs

UI_FILE = pathlib.Path(__file__).with_name("ui.slint")
THEMES = (
    "Cyber",
    "Matrix",
    "Sunset",
    "Sakura",
    "Xbox 360",
    "Windows XP",
    "Windows 95",
    "Rust",
)


def _config():
    try:
        return json.loads((DATA_DIR / "config.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _save_config(values):
    config = _config()
    config.update(values)
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    (DATA_DIR / "config.json").write_text(
        json.dumps(config, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _prepare_game(game):
    from zapusk.core.deps import fix_game

    preset = PRESETS.get(game.get("preset"), PRESETS["dx11"])
    prefix = game_prefix(game)
    log = LOGS_DIR / f"{game['slug']}.log"
    fix_game(prefix, preset, log=str(log), progress=lambda _message: None)


def run_gui():
    ensure_dirs()
    components = slint.load_file(str(UI_FILE))

    class ZapuskWindow(components.MainWindow):
        def __init__(self):
            super().__init__()
            self.games = slint.ListModel([])
            self.browser_items = slint.ListModel([])
            self.theme = _config().get("theme", "Cyber")
            if self.theme not in THEMES:
                self.theme = "Cyber"
            self.browser_path = str(pathlib.Path.home())
            self.game_prefix = ""
            self.steam_appid = ""
            self.browser_open = False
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

        def _load_browser_directory(self, directory):
            path = pathlib.Path(directory).expanduser()
            try:
                path = path.resolve(strict=True)
                if not path.is_dir():
                    raise NotADirectoryError(str(path))
                entries = []
                with os.scandir(path) as iterator:
                    for entry in iterator:
                        try:
                            is_dir = entry.is_dir(follow_symlinks=False)
                            is_exe = entry.is_file(
                                follow_symlinks=True
                            ) and entry.name.lower().endswith(".exe")
                            if is_dir or is_exe:
                                entries.append(
                                    {
                                        "name": entry.name,
                                        "path": entry.path,
                                        "is_dir": is_dir,
                                    }
                                )
                        except OSError:
                            continue
                entries.sort(
                    key=lambda item: (not item["is_dir"], item["name"].casefold())
                )
                self.browser_path = str(path)
                self.browser_items = slint.ListModel(entries)
                self.status = f"Папка: {path}  ·  Показаны папки и EXE-файлы."
            except (OSError, RuntimeError) as error:
                self.status = f"Не удалось открыть папку: {error}"

        @slint.callback
        def select_game(self, name):
            self.selected_game = name
            game = library.get(name)
            if game:
                state = (
                    "подготовлена" if game.get("setup_done") else "ещё не подготовлена"
                )
                self.status = f"{game['name']}: {state}. Путь сохранён в библиотеке."

        @slint.callback
        def set_theme(self, name):
            if name in THEMES:
                self.theme = name
                _save_config({"theme": name})

        @slint.callback
        def browse_exe(self):
            self.browser_open = True
            self._load_browser_directory(pathlib.Path(self.browser_path).expanduser())

        @slint.callback
        def browser_go(self, path):
            self._load_browser_directory(path)

        @slint.callback
        def browser_up(self):
            current = pathlib.Path(self.browser_path)
            self._load_browser_directory(current.parent)

        @slint.callback
        def browser_open_item(self, path):
            target = pathlib.Path(path)
            if target.is_dir():
                self._load_browser_directory(target)
            elif target.is_file() and target.suffix.lower() == ".exe":
                self.game_exe = str(target)
                if not self.game_name:
                    self.game_name = target.stem
                self.browser_open = False
                self.status = f"Выбран EXE: {target.name}"

        @slint.callback
        def browser_close(self):
            self.browser_open = False

        @slint.callback
        def add_game(self):
            name = self.game_name.strip()
            raw_exe = self.game_exe.strip()
            exe = str(pathlib.Path(raw_exe).expanduser()) if raw_exe else ""
            if not name or not exe:
                self.status = "Укажи название игры и путь к её EXE."
                return
            if (
                not pathlib.Path(exe).is_file()
                or pathlib.Path(exe).suffix.lower() != ".exe"
            ):
                self.status = "EXE не найден. Нужен путь к исполняемому файлу уже установленной игры."
                return
            try:
                game = library.add(name, exe, "dx11")
                fields = {
                    "install_once": True,
                    "setup_done": False,
                    "installed_exe": exe,
                }
                custom_prefix = self.game_prefix.strip()
                app_id = self.steam_appid.strip()
                if custom_prefix:
                    fields["prefix_path"] = str(
                        pathlib.Path(custom_prefix).expanduser()
                    )
                if app_id:
                    if not app_id.isdigit():
                        self.status = "Steam AppID должен содержать только цифры."
                        library.remove(name)
                        return
                    fields["steam_appid"] = app_id
                library.update(name, fields)
            except ValueError as error:
                self.status = str(error)
                return
            self.selected_game = game["name"]
            self.game_name = ""
            self.game_exe = ""
            self.game_prefix = ""
            self.steam_appid = ""
            self.refresh_games()
            self.status = f"{name} добавлена. Путь сохранён в библиотеке."

        @slint.callback
        def launch_game(self):
            game = self._selected()
            if not game:
                self.status = "Сначала выбери игру в библиотеке."
                return
            if not pathlib.Path(game["exe"]).is_file():
                self.status = (
                    "Файл игры перемещён или удалён. Укажи актуальный EXE заново."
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
                    f"{game['name']} уже подготовлена. Повторять настройку не нужно."
                )
                return
            self.status = f"Подготавливаем {game['name']}…"
            asyncio.create_task(self._prepare_selected(game["name"]))

        async def _prepare_selected(self, name):
            game = library.get(name)
            if not game:
                self.status = "Игра больше не найдена в библиотеке."
                return
            try:
                await asyncio.to_thread(_prepare_game, game)
                library.update(name, {"setup_done": True})
                self.status = f"{name} подготовлена. Настройки сохранены."
            except Exception as error:
                self.status = f"Подготовка не завершилась: {error}"

        @slint.callback
        def check_protondb(self):
            game = self._selected()
            if not game:
                self.status = "Сначала выбери игру в библиотеке."
                return
            app_id = str(game.get("steam_appid") or "").strip()
            if not app_id:
                self.status = (
                    "Для ProtonDB нужен Steam AppID. Добавь его в карточку игры."
                )
                return
            self.status = f"Читаем ProtonDB для AppID {app_id}…"
            asyncio.create_task(self._check_protondb(app_id, game["name"]))

        async def _check_protondb(self, app_id, name):
            try:
                from zapusk.core.protondb import get_summary
                data = await asyncio.to_thread(get_summary, app_id)
                tier = str(data.get("tier", "unknown")).capitalize()
                confidence = str(data.get("confidence", "unknown"))
                reports = data.get("total", data.get("totalReports", "?"))
                library.update(
                    name,
                    {
                        "protondb_tier": data.get("tier", "unknown"),
                        "protondb_confidence": confidence,
                    },
                )
                self.status = (
                    f"ProtonDB: {tier} · уверенность: {confidence} · "
                    f"отчётов: {reports}. Это рейтинг совместимости, не гарантия запуска."
                )
            except Exception as error:
                self.status = f"ProtonDB: {error}"

        @slint.callback
        def remove_game(self):
            game = self._selected()
            if not game:
                self.status = "Сначала выбери игру."
                return
            library.remove(game["name"])
            self.selected_game = ""
            self.refresh_games()
            self.status = (
                f"{game['name']} удалена из библиотеки. Файлы игры не удалялись."
            )

    app = ZapuskWindow()
    app.run()
    return 0
