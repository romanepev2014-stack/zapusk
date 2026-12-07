# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only package setup inspection helpers (no GUI toolkit dependency)."""

import shutil
import subprocess

from zapusk.core import distro


def _installed(pm: str, package: str) -> bool:
    """Check the native package database instead of guessing from PATH."""
    queries = {
        "pacman": ["pacman", "-Q", package],
        "apt": ["dpkg-query", "-W", "-f=${db:Status-Status}", package],
        "dnf": ["rpm", "-q", package],
        "zypper": ["rpm", "-q", package],
        "apk": ["apk", "info", "-e", package],
        "xbps": ["xbps-query", "-p", "pkgver", package],
        "pkg": ["pkg", "info", "-e", package],
        "emerge": ["qlist", "-IC", package],
    }
    command = queries.get(pm)
    if not command or not shutil.which(command[0]):
        return False
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=8, check=False
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode:
        return False
    return result.stdout.strip() == "installed" if pm == "apt" else True


def _commands(pm: str, packages: list[str]) -> list[str]:
    """Build copyable commands; this helper never executes package installs."""
    if not packages:
        return []
    joined = " ".join(packages)
    commands = {
        "pacman": [f"sudo pacman -Syu --needed {joined}"],
        "apt": [
            "sudo dpkg --add-architecture i386",
            "sudo apt update",
            f"sudo apt install {joined}",
        ],
        "dnf": [f"sudo dnf install {joined}"],
        "zypper": ["sudo zypper refresh", f"sudo zypper install {joined}"],
        "apk": ["sudo apk update", f"sudo apk add {joined}"],
        "xbps": [f"sudo xbps-install -S {joined}"],
        "pkg": ["sudo pkg update", f"sudo pkg install {joined}"],
        "emerge": [f"sudo emerge --ask {joined}"],
    }
    return commands.get(pm, [])


def setup_plan():
    """Return distro, package manager, package states and manual commands."""
    name, pm = distro.detect()
    if not pm:
        return name, None, [], [], "Пакетный менеджер не распознан."
    packages = list(distro.PKGS.get(pm, []))
    if not packages:
        return name, pm, [], [], "Для этой системы пока нет списка компонентов."
    states = [(package, _installed(pm, package)) for package in packages]
    missing = [package for package, installed in states if not installed]
    return name, pm, states, _commands(pm, missing), ""
