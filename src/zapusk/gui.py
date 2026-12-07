# SPDX-License-Identifier: GPL-3.0-or-later
"""Slint desktop interface for ZapuskP."""

import asyncio
import json
import os
import pathlib
import shutil
import subprocess
import sys

os.environ.setdefault("SLINT_STYLE", "fluent-light")

import slint

from zapusk.core import library
from zapusk.core.presets import PRESETS
from zapusk.core.runner import launch
from zapusk.core.prefix import game_prefix
from zapusk.core.util import DATA_DIR, LOGS_DIR, ensure_dirs

UI_FILE = pathlib.Path(__file__).with_name("ui.slint")
THEMES = (
    "Windows 11",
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
    log = LOGS_DIR / f"{game['slug']}.log"
    platform_key = game.get("platform", "windows")

    if platform_key in ("ps3", "ps4", "x360"):
        from zapusk.core import consoles

        if platform_key == "x360":
            if not consoles.emu_binary("x360"):
                raise RuntimeError(
                    "Xenia не найдена. Сначала установи Xenia Canary; подсказка показана в мастере."
                )
            from zapusk.core.prefix import install_dxvk, wineboot

            prefix = game_prefix(game)
            wineboot(prefix, str(log))
            if not install_dxvk(prefix, str(log)):
                raise RuntimeError(
                    "Не удалось подготовить DXVK для Xenia в выбранном Wine prefix."
                )
        elif not consoles.emu_binary(platform_key):
            raise RuntimeError(
                f"{consoles.PLATFORMS[platform_key]['emu']} не установлен. "
                "Сначала выполни команду установки из мастера."
            )
        if platform_key == "ps3" and not consoles.rpcs3_firmware_ok():
            raise RuntimeError(
                "RPCS3 установлен, но нужна официальная прошивка PS3 от Sony."
            )
        return

    prefix = game_prefix(game)

    if game.get("runner") == "proton":
        from zapusk.core.runner import find_proton, proton_env
        from zapusk.core.util import run

        proton = find_proton()
        if not proton:
            raise RuntimeError(
                "Proton не найден. Установи Steam и Proton, затем повтори подготовку."
            )
        code, _output = run(
            [proton, "run", "wineboot", "-u"],
            env=proton_env(game, prefix),
            log=str(log),
        )
        if code:
            raise RuntimeError(f"Proton не смог подготовить prefix (код {code}).")
        return

    from zapusk.core.deps import fix_game
    from zapusk.core.prefix import set_winver, wineboot

    dx_version = int(game.get("dx_version", 11))
    renderer = game.get("renderer", "Авто")
    if dx_version <= 7 or renderer == "WineD3D":
        wineboot(prefix, str(log))
        set_winver(prefix, "winxp" if dx_version <= 7 else "win10", str(log))
        return
    if dx_version == 12 and renderer == "DXVK":
        raise RuntimeError("DirectX 12 требует VKD3D-Proton, а не DXVK.")
    if dx_version < 12 and renderer == "VKD3D-Proton":
        raise RuntimeError("VKD3D-Proton предназначен для DirectX 12.")
    preset = PRESETS["dx12"] if dx_version == 12 else PRESETS["dx11"]
    if renderer == "VKD3D-Proton":
        preset = dict(preset, vkd3d=True)
    fix_game(prefix, preset, log=str(log), progress=lambda _message: None)


def run_gui():
    ensure_dirs()
    components = slint.load_file(str(UI_FILE))

    class ZapuskWindow(components.MainWindow):
        def __init__(self):
            super().__init__()
            self.games = slint.ListModel([])
            self.browser_items = slint.ListModel([])
            self.theme = _config().get("theme", "Windows 11")
            if self.theme not in THEMES:
                self.theme = "Cyber"
            self.browser_path = str(pathlib.Path.home())
            self.game_prefix = ""
            self.steam_appid = ""
            self.browser_open = False
            self.add_open = False
            self.dx_choice = "DirectX 11"
            self.runner_choice = "Wine"
            self.renderer_choice = "Авто"
            self.platform_choice = "Windows / EXE"
            self.install_command = "Нажми «Проверить систему», чтобы получить команды для твоего дистрибутива."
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
                            allowed = (".exe", ".iso", ".pkg", ".chd", ".xex")
                            is_exe = entry.is_file(
                                follow_symlinks=True
                            ) and entry.name.lower().endswith(allowed)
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
        def open_add(self):
            self.add_open = True
            self.status = "Выбери тип игры, DirectX и способ запуска."
            self._load_browser_directory(pathlib.Path(self.browser_path).expanduser())

        @slint.callback
        def close_add(self):
            self.add_open = False

        @slint.callback
        def inspect_system(self):
            from zapusk.core.system import install_suggestions
            platform_map = {
                "Windows / EXE": "windows",
                "PlayStation 3": "ps3",
                "PlayStation 4": "ps4",
                "Xbox 360": "x360",
                "Xbox Series X|S": "xbox_series",
            }
            host, commands, notes = install_suggestions(
                self.runner_choice,
                self.renderer_choice,
                platform_map.get(self.platform_choice, "windows"),
                int(self.dx_choice.rsplit(" ", 1)[-1]),
            )
            lines = [
                f"Система: {host['system']} · {host['distro']}",
                f"Пакетный менеджер: {host['manager'] or 'не распознан'}",
                "Найдено: "
                + ", ".join(name for name, ok in host["found"].items() if ok),
            ]
            lines.extend(
                commands
                or ["Дополнительные команды установки не требуются или не найдены."]
            )
            lines.extend(notes)
            self.install_command = "\n".join(lines)
            self.status = "Проверка завершена. Команды показаны в окне добавления."

        @slint.callback
        def copy_install_command(self):
            command_text = str(self.install_command or "").strip()
            if not command_text:
                self.status = "Сначала сформируй команды кнопкой «Проверить систему»."
                return
            try:
                if sys.platform == "win32":
                    subprocess.run(
                        ["clip"], input=command_text, text=True, check=True
                    )
                elif sys.platform == "darwin":
                    subprocess.run(
                        ["pbcopy"], input=command_text, text=True, check=True
                    )
                else:
                    clipboard = shutil.which("wl-copy") or shutil.which("xclip")
                    if not clipboard:
                        raise RuntimeError(
                            "Не найден wl-copy или xclip. Установи wl-clipboard либо xclip."
                        )
                    args = [clipboard] if clipboard.endswith("wl-copy") else [
                        clipboard, "-selection", "clipboard"
                    ]
                    subprocess.run(args, input=command_text, text=True, check=True)
                self.status = "Команды скопированы в буфер обмена."
            except (OSError, subprocess.SubprocessError, RuntimeError) as error:
                self.status = f"Не удалось скопировать команды: {error}"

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
            elif target.is_file() and target.suffix.lower() in (
                ".exe",
                ".iso",
                ".pkg",
                ".chd",
                ".xex",
            ):
                self.game_exe = str(target)
                if not self.game_name:
                    self.game_name = target.stem
                self.browser_open = False
                self.status = f"Выбран файл: {target.name}"

        @slint.callback
        def browser_close(self):
            self.browser_open = False

        @slint.callback
        def add_game(self):
            name = self.game_name.strip()
            raw_exe = self.game_exe.strip()
            exe = str(pathlib.Path(raw_exe).expanduser()) if raw_exe else ""
            if not name or not exe:
                self.status = "Укажи название игры и путь к файлу игры."
                return
            platform_map = {
                "Windows / EXE": ("windows", (".exe",)),
                "PlayStation 3": ("ps3", (".iso", ".pkg", ".chd")),
                "PlayStation 4": ("ps4", (".pkg",)),
                "Xbox 360": ("x360", (".iso", ".xex")),
                "Xbox Series X|S": ("xbox_series", ()),
            }
            platform_key, extensions = platform_map.get(
                self.platform_choice, ("windows", (".exe",))
            )
            if platform_key == "xbox_series":
                self.status = "Xbox Series X|S: публичного эмулятора для запуска игр на ПК пока нет."
                return
            if (
                not pathlib.Path(exe).is_file()
                or pathlib.Path(exe).suffix.lower() not in extensions
            ):
                self.status = (
                    "Файл не найден или расширение не подходит выбранной платформе."
                )
                return
            if self.runner_choice == "Proton" and platform_key != "windows":
                self.status = "Proton выбирается только для Windows-игр. Для консолей нужен эмулятор."
                return
            dx_version = int(self.dx_choice.rsplit(" ", 1)[-1])
            if dx_version == 12 and self.renderer_choice in ("DXVK", "WineD3D"):
                self.status = "DirectX 12 требует VKD3D-Proton или Авто."
                return
            if dx_version <= 7 and self.renderer_choice in ("DXVK", "VKD3D-Proton"):
                self.status = "Для DirectX 1–7 используй WineD3D или Авто."
                return
            if 8 <= dx_version <= 11 and self.renderer_choice == "VKD3D-Proton":
                self.status = "Для DirectX 8–11 используй DXVK или Авто."
                return
            try:
                preset = (
                    "dx12"
                    if dx_version == 12
                    else ("old" if dx_version <= 7 else "dx11")
                )
                game = library.add(name, exe, preset, shared_prefix=False)
                fields = {
                    "install_once": True,
                    "setup_done": False,
                    "installed_exe": exe,
                    "dx_version": dx_version,
                    "runner": self.runner_choice.lower(),
                    "renderer": self.renderer_choice,
                    "platform": platform_key,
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
            self.add_open = False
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
