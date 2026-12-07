# SPDX-License-Identifier: GPL-3.0-or-later
"""Host detection and user-reviewed installation suggestions."""

import pathlib
import platform
import shutil

from zapusk.core import distro


def detect_host():
    name, manager = distro.detect()
    system = "FreeBSD" if platform.system() == "FreeBSD" else "Linux"
    home = pathlib.Path.home()
    proton_paths = (
        home.glob(".steam/steam/steamapps/common/Proton*/proton"),
        home.glob(".local/share/Steam/steamapps/common/Proton*/proton"),
        home.glob(".steam/root/compatibilitytools.d/*/proton"),
        home.glob(
            ".var/app/com.valvesoftware.Steam/.steam/steam/steamapps/common/Proton*/proton"
        ),
    )
    proton_found = any(any(p.is_file() for p in paths) for paths in proton_paths)
    return {
        "system": system,
        "distro": name,
        "manager": manager,
        "found": {
            "wine": bool(shutil.which("wine")),
            "winetricks": bool(shutil.which("winetricks")),
            "flatpak": bool(shutil.which("flatpak")),
            "steam": bool(shutil.which("steam")),
            "proton": proton_found,
        },
    }


def install_suggestions(
    runner="Wine", renderer="Авто", platform_key="windows", dx_version=11
):
    """Return distro-aware commands as suggestions; never execute them."""
    host = detect_host()
    manager = host["manager"]
    commands = []
    notes = []

    needs_wine = platform_key in ("windows", "x360") and runner == "Wine"
    if host["system"] == "FreeBSD":
        if runner == "Proton":
            notes.append(
                "Proton рассчитан на Linux + Steam Runtime. На FreeBSD выбери Wine."
            )
        if needs_wine and not host["found"]["wine"]:
            commands.append("sudo pkg install wine-devel winetricks")
        if platform_key in ("ps3", "ps4", "x360"):
            notes.append(
                "Доступность эмуляторов на FreeBSD зависит от портов и сборок."
            )
    elif needs_wine:
        packages = {
            "pacman": ["wine", "winetricks", "vulkan-icd-loader", "vulkan-tools"],
            "apt": ["wine", "winetricks", "vulkan-tools"],
            "dnf": ["wine", "winetricks", "vulkan-tools"],
            "zypper": ["wine", "winetricks", "vulkan-tools"],
            "apk": ["wine", "winetricks", "vulkan-tools"],
            "xbps": ["wine", "winetricks", "vulkan-tools"],
            "emerge": ["app-emulation/wine-staging", "app-emulation/winetricks"],
        }.get(manager)
        if not host["found"]["wine"] or not host["found"]["winetricks"]:
            if packages:
                cmd = distro.pm_install_cmd(manager, packages)
                if cmd:
                    commands.append(" ".join(cmd))
            else:
                notes.append(
                    "Не удалось распознать пакетный менеджер. Установи Wine и Winetricks вручную."
                )
        if (renderer == "DXVK" or platform_key == "x360") and manager == "pacman":
            commands.append("sudo pacman -S --needed dxvk")
        if renderer == "VKD3D-Proton" or (dx_version == 12 and renderer == "Авто"):
            if manager == "pacman":
                commands.append("sudo pacman -S --needed vkd3d-proton")
            notes.append(
                "Для DirectX 12 нужен VKD3D-Proton. Если пакет недоступен в репозиториях, "
                "выбери Proton: VKD3D-Proton уже входит в него."
            )
    if runner == "Proton" and not host["found"]["proton"]:
        if host["found"]["flatpak"]:
            commands.append("flatpak install flathub com.valvesoftware.Steam")
        else:
            steam_packages = {
                "pacman": ["steam"],
                "apt": ["steam-installer"],
                "dnf": ["steam"],
                "zypper": ["steam"],
            }.get(manager)
            if steam_packages:
                cmd = distro.pm_install_cmd(manager, steam_packages)
                if cmd:
                    commands.append(" ".join(cmd))
            notes.append(
                "После установки Steam включи Proton в настройках совместимости "
                "и установи одну из версий Proton."
            )
    if platform_key == "ps3":
        commands.append("flatpak install flathub net.rpcs3.RPCS3")
        notes.append("RPCS3 требует официальную прошивку PS3 от Sony.")
    elif platform_key == "ps4":
        commands.append("flatpak install flathub net.shadps4.shadPS4")
        notes.append(
            "shadPS4 экспериментален, поддержка игр ограничена. "
            "Если Flatpak-пакет недоступен, используй официальный Linux-релиз проекта."
        )
    elif platform_key == "x360":
        notes.append(
            "Xenia Canary использует Windows-сборку под Wine. Установи Wine + DXVK; "
            "сам эмулятор скачивается отдельно с официальных релизов Xenia Canary."
        )
    elif platform_key == "xbox_series":
        notes.append(
            "Полноценного публичного эмулятора Xbox Series X|S для запуска игр на ПК нет. "
            "Этот режим пока недоступен."
        )
    return host, commands, notes
