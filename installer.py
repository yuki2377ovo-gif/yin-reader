"""A small Windows installer for the portable 隐读 release package."""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile

from PySide6.QtCore import Qt, QStandardPaths
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QVBoxLayout,
)


APP_NAME = '隐读'
PAYLOAD_NAME = 'yin-reader-windows-x64.zip'


def bundled_path(name):
    return Path(getattr(sys, '_MEIPASS', Path(__file__).parent)) / name


def default_install_dir():
    base = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData' / 'Local'))
    return base / APP_NAME


def install_package(package_path, destination):
    """Install program files while deliberately retaining destination/data."""
    package_path = Path(package_path)
    destination = Path(destination)
    with tempfile.TemporaryDirectory(prefix='yin-reader-install-') as staging:
        with zipfile.ZipFile(package_path) as archive:
            archive.extractall(staging)
        source = Path(staging) / APP_NAME
        if not (source / '隐读.exe').is_file():
            raise ValueError('安装包不完整，未找到隐读.exe。')
        destination.mkdir(parents=True, exist_ok=True)
        for item in source.iterdir():
            if item.name.casefold() == 'data':
                continue
            target = destination / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            else:
                shutil.copy2(item, target)
    return destination / '隐读.exe'


def create_desktop_shortcut(executable):
    desktop = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DesktopLocation))
    if not desktop:
        return
    shortcut = desktop / '隐读.lnk'
    script = (
        "$shell = New-Object -ComObject WScript.Shell; "
        "$link = $shell.CreateShortcut($env:YIN_READER_SHORTCUT); "
        "$link.TargetPath = $env:YIN_READER_EXE; "
        "$link.WorkingDirectory = Split-Path $env:YIN_READER_EXE; "
        "$link.IconLocation = $env:YIN_READER_EXE + ',0'; $link.Save()"
    )
    environment = os.environ.copy()
    environment['YIN_READER_EXE'] = str(executable)
    environment['YIN_READER_SHORTCUT'] = str(shortcut)
    subprocess.run(['powershell.exe', '-NoProfile', '-Command', script],
                   env=environment, capture_output=True, text=True, check=False)


class Installer(QDialog):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('安装 隐读')
        self.setMinimumWidth(470)
        self.setWindowIcon(QIcon(str(bundled_path('icon.ico'))))
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        heading = QLabel('隐读 · 透明桌面读书器')
        heading.setStyleSheet('font-size: 20px; font-weight: 600; color: #254e3c;')
        layout.addWidget(heading)
        intro = QLabel('安装后可从桌面快捷方式启动。重新安装或更新不会删除你的阅读进度。')
        intro.setWordWrap(True)
        layout.addWidget(intro)
        layout.addWidget(QLabel('安装位置'))
        path_row = QHBoxLayout()
        self.location = QLineEdit(str(default_install_dir()))
        browse = QPushButton('选择…')
        browse.clicked.connect(self.choose_location)
        path_row.addWidget(self.location, 1)
        path_row.addWidget(browse)
        layout.addLayout(path_row)
        self.desktop_shortcut = QCheckBox('创建桌面快捷方式')
        self.desktop_shortcut.setChecked(True)
        layout.addWidget(self.desktop_shortcut)
        layout.addStretch(1)
        buttons = QHBoxLayout()
        cancel = QPushButton('取消')
        cancel.clicked.connect(self.reject)
        self.install_button = QPushButton('安装')
        self.install_button.setDefault(True)
        self.install_button.setStyleSheet('background:#41635b;color:white;padding:7px 22px;font-weight:600;')
        self.install_button.clicked.connect(self.install)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(self.install_button)
        layout.addLayout(buttons)

    def choose_location(self):
        selected = QFileDialog.getExistingDirectory(self, '选择安装文件夹', self.location.text())
        if selected:
            self.location.setText(str(Path(selected) / APP_NAME))

    def install(self):
        destination = Path(self.location.text()).expanduser()
        if not destination.name or destination == destination.anchor:
            QMessageBox.warning(self, '安装位置无效', '请选择一个具体的安装文件夹。')
            return
        self.install_button.setEnabled(False)
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            executable = install_package(bundled_path(PAYLOAD_NAME), destination)
            if self.desktop_shortcut.isChecked():
                create_desktop_shortcut(executable)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            QMessageBox.critical(self, '安装失败', f'无法完成安装：\n{error}\n\n请先关闭正在运行的隐读后重试。')
            return
        finally:
            QApplication.restoreOverrideCursor()
            self.install_button.setEnabled(True)
        answer = QMessageBox.question(
            self, '安装完成', '隐读已安装完成。现在启动吗？',
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            subprocess.Popen([str(executable)], cwd=str(executable.parent))
        self.accept()


def main():
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    dialog = Installer()
    dialog.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
