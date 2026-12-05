# SPDX-License-Identifier: GPL-3.0-or-later
"""Manual, transparent system package setup helper for the GUI."""

import shutil
import subprocess

from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from PySide6.QtCore import Qt, QTimer

from zapusk.core import distro


def _installed(pm: str, package: str) -> bool:
    """Ask the native package database, never infer installation from PATH."""
    queries = {
        "pacman": ["pacman", "-Q", package],
        "apt": [
            "dpkg-query",
            "-W",
            "-f=${db:Status-Status}",
            package,
        ],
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
    if result.returncode != 0:
        return False
    if pm == "apt":
        return result.stdout.strip() == "installed"
    return True


def _commands(pm: str, packages: list[str]) -> list[str]:
    """Return readable commands for the detected native package manager."""
    if not packages:
        return []
    joined = " ".join(packages)
    commands = {
        # Avoid partial upgrades on Arch: refresh, upgrade and install together.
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
    commands = _commands(pm, missing)
    return name, pm, states, commands, ""


class SetupAssistantDialog(QDialog):
    """Shows package database results and copy-only install commands."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Zapusk · Настройка системы")
        self.resize(680, 620)
        self.root = QVBoxLayout(self)

        intro = QLabel(
            "Zapusk проверяет системные пакеты через пакетный менеджер. "
            "Он не устанавливает их самостоятельно. Скопируй команды и "
            "запусти их в терминале, когда будешь готов."
        )
        intro.setWordWrap(True)
        self.root.addWidget(intro)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        self.root.addWidget(self.summary)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.rows = QWidget()
        self.rows_layout = QVBoxLayout(self.rows)
        self.scroll.setWidget(self.rows)
        self.root.addWidget(self.scroll, 1)

        bottom = QHBoxLayout()
        refresh = QPushButton("↻ Проверить снова")
        refresh.clicked.connect(self.refresh)
        close = QPushButton("Закрыть")
        close.clicked.connect(self.accept)
        bottom.addWidget(refresh)
        bottom.addStretch(1)
        bottom.addWidget(close)
        self.root.addLayout(bottom)
        self.refresh()

    def refresh(self):
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        name, pm, states, commands, error = setup_plan()
        if error:
            self.summary.setText(f"{name}: {error}")
            return

        installed = sum(1 for _, ok in states if ok)
        self.summary.setText(
            f"Система: {name} · пакетный менеджер: {pm}\n"
            f"Найдено: {installed} из {len(states)} компонентов. "
            f"Отсутствует: {len(states) - installed}."
        )

        for package, ok in states:
            row = QLabel(
                f"{'✓' if ok else '○'}  {package}  "
                f"{'Установлен' if ok else 'Не установлен'}"
            )
            row.setWordWrap(True)
            self.rows_layout.addWidget(row)

        if not commands:
            done = QLabel("Все компоненты из списка уже установлены 🎉")
            self.rows_layout.addWidget(done)
        else:
            title = QLabel("Команды для терминала")
            title.setStyleSheet("font-weight: 700; margin-top: 12px;")
            self.rows_layout.addWidget(title)
            for index, command in enumerate(commands, 1):
                line = QHBoxLayout()
                label = QLabel(f"{index}.  {command}")
                label.setTextInteractionFlags(
                    label.textInteractionFlags() | Qt.TextSelectableByMouse
                )
                label.setWordWrap(True)
                copy = QPushButton("Копировать")
                copy.clicked.connect(
                    lambda checked=False, value=command, button=copy: self._copy(
                        value, button
                    )
                )
                line.addWidget(label, 1)
                line.addWidget(copy)
                self.rows_layout.addLayout(line)

        self.rows_layout.addStretch(1)

    @staticmethod
    def _copy(command, button):
        QApplication.clipboard().setText(command)
        old_text = button.text()
        button.setText("Скопировано ✓")
        button.setEnabled(False)
        # Restore the button on the next UI event-loop turn without a timer.
        QTimer.singleShot(
            1200, lambda: (button.setText(old_text), button.setEnabled(True))
        )
