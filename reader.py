"""隐读 — a small, local, transparent Windows reader."""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import sys
import time

from PySide6.QtCore import Qt, QTimer, QRectF, QPoint, QAbstractNativeEventFilter, QUrl
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QIcon, QPixmap, QAction, QShortcut, QKeySequence, QDesktopServices
from PySide6.QtWidgets import (
    QApplication, QWidget, QToolButton, QMenu, QFileDialog, QMessageBox,
    QSystemTrayIcon, QDialog, QVBoxLayout, QFormLayout, QHBoxLayout,
    QLabel, QPushButton, QComboBox, QSpinBox, QSlider, QCheckBox,
    QColorDialog, QFontComboBox,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from book_import import load_book, ImportFailure
from pagination import Paginator
from settings_preview import SettingsPreview
from update_service import UpdateCheckThread

APP_DIR = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
DATA_DIR = APP_DIR / 'data'
WELCOME = '''隐读

把故事，轻轻放在桌面上。

将 TXT、EPUB、DOCX 或文字 PDF 拖到这里，即可开始阅读。也可以移入鼠标，点顶部的「＋」导入文件。

滚轮向下或按 → 翻到下一页；滚轮向上或按 ← 返回。

顶部空白处可以拖动窗口，右下角可以拉伸大小。点「🖊」吸取屏幕颜色，点「⚙」选择比例、字体和颜色。

背景默认透明。移开鼠标后，工具栏会自动消失。

Ctrl + Alt + 空格：随时隐藏或恢复。
Esc：立即隐藏。

隐藏后，也可从系统托盘的「隐读」图标找回。

阅读位置会自动保存在本机。所有书籍只在本地打开。
'''

DEFAULTS = dict(width=250, height=320, x=None, y=None, ratio='自由', font='Microsoft YaHei',
                font_size=15, color='#50565e', text_opacity=90, bg_color='#ffffff',
                bg_opacity=0, line_spacing=165, topmost=True, last_path='', progress={},
                speech_rate=0, speech_volume=70, speech_voice='', speech_continue_hidden=True,
                last_update_check=0)
APP_VERSION = '1.1.1'


def make_icon():
    pix = QPixmap(64, 64)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor('#41635b'))
    p.drawRoundedRect(2, 2, 60, 60, 16, 16)
    p.setPen(QPen(QColor('#f0f4ed'), 3))
    p.drawRoundedRect(15, 16, 34, 33, 4, 4)
    p.drawLine(32, 17, 32, 47)
    p.drawLine(21, 25, 26, 25)
    p.drawLine(38, 25, 43, 25)
    p.end()
    return QIcon(pix)


class HotkeyFilter(QAbstractNativeEventFilter):
    def __init__(self, reader):
        super().__init__()
        self.reader = reader

    def nativeEventFilter(self, event_type, message):
        if sys.platform == 'win32' and event_type in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x0312 and msg.wParam == 0x4931:
                self.reader.toggle_visible()
                return True, 0
        return False, 0


class EyedropperOverlay(QWidget):
    """Transparent full-desktop picker used to sample the color under the cursor."""

    def __init__(self, on_color, on_cancel):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.on_color = on_color
        self.on_cancel = on_cancel
        self.position = QPoint()
        self.sampled = QColor('#ffffff')
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        screens = QApplication.screens()
        if screens:
            bounds = screens[0].geometry()
            for screen in screens[1:]:
                bounds = bounds.united(screen.geometry())
            self.setGeometry(bounds)

    @staticmethod
    def sample_screen_color(global_pos):
        screen = QApplication.screenAt(global_pos) or QApplication.primaryScreen()
        if screen is None:
            return QColor()
        local = global_pos - screen.geometry().topLeft()
        image = screen.grabWindow(0, local.x(), local.y(), 1, 1).toImage()
        return image.pixelColor(0, 0) if not image.isNull() else QColor()

    def update_sample(self, global_pos):
        self.position = global_pos
        color = self.sample_screen_color(global_pos)
        if color.isValid():
            self.sampled = color
        self.update()

    def mouseMoveEvent(self, event):
        self.update_sample(event.globalPosition().toPoint())
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.update_sample(event.globalPosition().toPoint())
            color = self.sampled
            self.close()
            self.on_color(color.name())
        elif event.button() == Qt.MouseButton.RightButton:
            self.cancel()
        event.accept()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancel()
        else:
            super().keyPressEvent(event)

    def cancel(self):
        self.close()
        self.on_cancel()

    def paintEvent(self, event):
        if not self.position:
            return
        painter = QPainter(self)
        point = self.position - self.geometry().topLeft()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(255, 255, 255, 220), 1))
        painter.drawLine(point.x() - 10, point.y(), point.x() + 10, point.y())
        painter.drawLine(point.x(), point.y() - 10, point.x(), point.y() + 10)
        box = QRectF(point.x() + 14, point.y() + 14, 100, 48)
        painter.setPen(QPen(QColor(255, 255, 255, 210), 1))
        painter.setBrush(self.sampled)
        painter.drawRoundedRect(box, 8, 8)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor(30, 35, 40, 230), 1))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.sampled.name().upper())


class SettingsDialog(QDialog):
    def __init__(self, reader):
        super().__init__(reader, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.reader = reader
        self.setWindowTitle('隐读 · 阅读设置')
        self.setMinimumWidth(720)
        self.setStyleSheet('''
            QDialog { background: #f5f7f3; color: #253a34; }
            QLabel { color: #45534c; }
            QComboBox, QSpinBox { background: white; border: 1px solid #d9e1d9;
                border-radius: 6px; padding: 5px; min-height: 22px; }
            QPushButton { background: #e5ece4; border: 0; border-radius: 6px; padding: 8px 12px; }
            QPushButton:hover { background: #d5e1d5; }
            QSlider::groove:horizontal { background: #dce4da; height: 4px; border-radius: 2px; }
            QSlider::handle:horizontal { background: #557263; width: 14px; margin: -5px 0; border-radius: 7px; }
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        title = QLabel('让阅读，轻一点')
        title.setStyleSheet('font-size: 21px; font-weight: 600; color: #2f4c40;')
        layout.addWidget(title)
        sub = QLabel('即时生效 · 右侧预览调整效果 · 自动保存到本机')
        sub.setStyleSheet('color: #7d887f; margin-bottom: 12px;')
        layout.addWidget(sub)
        body = QHBoxLayout()
        body.setSpacing(24)
        controls = QVBoxLayout()
        form = QFormLayout()
        form.setVerticalSpacing(12)
        self.ratio = QComboBox()
        self.ratio.addItems(['自由', '9:16', '4:3', '1:1', '3:4', '16:9'])
        self.ratio.setCurrentText(reader.cfg['ratio'])
        self.ratio.currentTextChanged.connect(reader.set_ratio)
        form.addRow('窗口比例', self.ratio)
        size_row = QHBoxLayout()
        self.wspin, self.hspin = QSpinBox(), QSpinBox()
        for spin, value in [(self.wspin, reader.width()), (self.hspin, reader.height())]:
            spin.setRange(160, 1600)
            spin.setValue(value)
            spin.setSuffix(' px')
            size_row.addWidget(spin)
        self.wspin.valueChanged.connect(self.change_width)
        self.hspin.valueChanged.connect(self.change_height)
        form.addRow('宽度 / 高度', size_row)
        self.fontbox = QFontComboBox()
        self.fontbox.setCurrentFont(QFont(reader.cfg['font']))
        self.fontbox.currentFontChanged.connect(lambda font: reader.change('font', font.family()))
        form.addRow('阅读字体', self.fontbox)
        font_size = QSpinBox()
        font_size.setRange(10, 48)
        font_size.setValue(reader.cfg['font_size'])
        font_size.setSuffix(' px')
        font_size.valueChanged.connect(lambda v: reader.change('font_size', v))
        form.addRow('文字大小', font_size)
        self.fg = QPushButton('选择文字颜色')
        self.fg.clicked.connect(lambda: self.choose_color('color', self.fg))
        self.color_button(self.fg, reader.cfg['color'])
        form.addRow('文字颜色', self.fg)
        self.slider(form, '文字不透明度', 'text_opacity', 10, 100, '%')
        self.bg = QPushButton('选择背景颜色')
        self.bg.clicked.connect(lambda: self.choose_color('bg_color', self.bg))
        self.color_button(self.bg, reader.cfg['bg_color'])
        form.addRow('背景颜色', self.bg)
        self.slider(form, '背景不透明度', 'bg_opacity', 0, 100, '%')
        self.slider(form, '行距', 'line_spacing', 120, 220, '%')
        top = QCheckBox('保持在其他窗口上方')
        top.setChecked(reader.cfg['topmost'])
        top.toggled.connect(lambda value: reader.change('topmost', value))
        form.addRow('', top)
        controls.addLayout(form)
        hint = QLabel('← → / 滚轮翻页　·　Esc 隐藏\nCtrl + Alt + 空格 隐藏 / 恢复\n拖动顶部移动 · 拖动右下角缩放 · 右键更多操作')
        hint.setWordWrap(True)
        hint.setStyleSheet('color: #79877b; font-size: 11px; padding-top: 8px;')
        controls.addWidget(hint)
        controls.addStretch()
        body.addLayout(controls, 1)
        self.preview = SettingsPreview(reader, self)
        body.addWidget(self.preview, 1)
        layout.addLayout(body)
        bottom = QHBoxLayout()
        listen = QPushButton('听书设置…')
        listen.clicked.connect(reader.open_audio)
        bottom.addWidget(listen)
        done = QPushButton('完成')
        done.setStyleSheet('background: #41635b; color: white; margin-top: 5px;')
        done.clicked.connect(self.close)
        bottom.addWidget(done, 1)
        layout.addLayout(bottom)

    def color_button(self, button, color):
        button.setText(color.upper() + '　选择颜色')

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reader.hide_reader()
            event.accept()
        else:
            super().keyPressEvent(event)

    def choose_color(self, key, button):
        color = QColorDialog.getColor(QColor(self.reader.cfg[key]), self, '选择颜色')
        if color.isValid():
            self.reader.change(key, color.name())
            self.color_button(button, color.name())

    def slider(self, form, label, key, low, high, suffix):
        row = QHBoxLayout()
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setObjectName(key)
        slider.setRange(low, high)
        slider.setValue(self.reader.cfg[key])
        number = QLabel(str(slider.value()) + suffix)
        number.setFixedWidth(40)
        slider.valueChanged.connect(lambda v: (number.setText(str(v) + suffix), self.reader.change(key, v)))
        row.addWidget(slider)
        row.addWidget(number)
        form.addRow(label, row)

    def change_width(self, value):
        self.reader.apply_size(value, None)
        self.sync_size()

    def change_height(self, value):
        self.reader.apply_size(None, value)
        self.sync_size()

    def sync_size(self):
        for spin, value in [(self.wspin, self.reader.width()), (self.hspin, self.reader.height())]:
            spin.blockSignals(True)
            spin.setValue(value)
            spin.blockSignals(False)
        if hasattr(self, 'preview'):
            self.preview.refresh()


class Reader(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = DEFAULTS.copy()
        self.cfg['progress'] = {}
        self.load_settings()
        self.setWindowTitle('隐读 · 透明读书器')
        self.setWindowIcon(make_icon())
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window |
                            (Qt.WindowType.WindowStaysOnTopHint if self.cfg['topmost'] else Qt.WindowType.Widget))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        # A frameless QWidget defaults to NoFocus.  Without an explicit policy the
        # arrow-key page controls are easily delivered to whichever app was active
        # before the reader was restored from the tray.
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setMinimumSize(160, 160)
        self.resize(self.cfg['width'], self.cfg['height'])
        available = QApplication.primaryScreen().availableGeometry()
        x, y = self.cfg['x'], self.cfg['y']
        if not isinstance(x, int) or not isinstance(y, int):
            x, y = available.right() - self.width() - 30, available.bottom() - self.height() - 28
        self.move(x, y)
        if not any(screen.availableGeometry().intersects(self.frameGeometry()) for screen in QApplication.screens()):
            self.move(available.right() - self.width() - 30, available.bottom() - self.height() - 28)
        self.text, self.book_path, self.book_title = WELCOME, '', '隐读'
        self.offset = 0
        self.history = []
        self.engine = None
        self.page_data = None
        self.hovered = True
        self.drag_start = None
        self.resize_start = None
        self.wheel_delta = 0
        self.last_wheel = 0
        self.settings = None
        self.audio_dialog = None
        self.media_devices = None
        self.speech = None
        self.speech_text = None
        self.update_thread = None
        self.update_check_silent = False
        self.busy = False
        self.eyedropper = None
        self.eyedropper_restore_reader = False
        self.eyedropper_restore_settings = False
        self.buttons = []
        for label, tip, callback in [('+', '导入文件 · Ctrl+O', self.open_file), ('▶', '开始 / 暂停听书 · F8', self.toggle_speech), ('🖊', '吸取屏幕颜色', self.start_eyedropper), ('⚙', '阅读设置', self.open_settings),
                                      ('−', '隐藏 · Esc', self.hide_reader), ('×', '退出读书器', self.quit_app)]:
            button = QToolButton(self)
            button.setText(label)
            button.setToolTip(tip)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            button.setStyleSheet('QToolButton {background: transparent; color: #53655d; border: none; font-size: 17px; border-radius: 5px;} QToolButton:hover {background: #dce7de; color: #254e3c;}')
            button.clicked.connect(callback)
            self.buttons.append(button)
        self.listen_button = self.buttons[1]
        self.speech_shortcuts = []
        for key, callback in [('F8', self.toggle_speech), ('F9', self.stop_speech)]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.ApplicationShortcut)
            shortcut.activated.connect(callback)
            self.speech_shortcuts.append(shortcut)
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.save_settings)
        self.reflow_timer = QTimer(self)
        self.reflow_timer.setSingleShot(True)
        self.reflow_timer.setInterval(90)
        self.reflow_timer.timeout.connect(self.reflow)
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.tray.setToolTip('隐读 · Ctrl+Alt+空格 显示 / 隐藏')
        menu = QMenu()
        for label, callback in [('显示 / 隐藏', self.toggle_visible), ('导入文件…', self.open_file),
                                 ('吸取屏幕颜色', self.start_eyedropper), ('阅读设置…', self.open_settings), ('听书：播放 / 暂停', self.toggle_speech),
                                 ('听书：停止', self.stop_speech), ('听书设置…', self.open_audio),
                                 ('检查更新…', self.check_for_updates), ('退出', self.quit_app)]:
            menu.addAction(label, callback)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(lambda reason: self.toggle_visible() if reason in
                                  (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
        self.tray.show()
        self.hotkey = HotkeyFilter(self)
        QApplication.instance().installNativeEventFilter(self.hotkey)
        self.hotkey_registered = False
        if sys.platform == 'win32':
            self.hotkey_registered = bool(ctypes.windll.user32.RegisterHotKey(None, 0x4931, 0x4003, 0x20))
        self.reflow()
        self.layout_buttons()
        QTimer.singleShot(6000, self.clear_initial_hover)
        if self.cfg['last_path'] and Path(self.cfg['last_path']).is_file():
            QTimer.singleShot(0, lambda: self.import_path(self.cfg['last_path'], quiet=True))
        QTimer.singleShot(1800, self.check_for_updates_if_due)

    def load_settings(self):
        try:
            saved = json.loads((DATA_DIR / 'settings.json').read_text(encoding='utf-8'))
            if isinstance(saved, dict):
                for key, value in saved.items():
                    if key in self.cfg and (self.cfg[key] is None or isinstance(value, type(self.cfg[key]))):
                        self.cfg[key] = value
            for key, low, high in [('width', 160, 1600), ('height', 160, 1600), ('font_size', 10, 48),
                                  ('bg_opacity', 0, 100), ('text_opacity', 10, 100), ('line_spacing', 120, 220),
                                  ('speech_rate', -5, 5), ('speech_volume', 0, 100)]:
                self.cfg[key] = max(low, min(high, self.cfg[key]))
            for key in ['color', 'bg_color']:
                if not QColor(self.cfg[key]).isValid():
                    self.cfg[key] = DEFAULTS[key]
        except (OSError, ValueError, TypeError):
            pass

    def save_settings(self):
        self.cfg.update(width=self.width(), height=self.height(), x=self.x(), y=self.y(), last_path=self.book_path)
        if self.book_path:
            position = self.offset
            if self.speech and self.speech_text == self.text and self.speech.status in ('playing', 'paused'):
                position = self.speech.cursor
            self.cfg['progress'][self.book_path] = position
        try:
            DATA_DIR.mkdir(exist_ok=True)
            temp = DATA_DIR / 'settings.tmp'
            temp.write_text(json.dumps(self.cfg, ensure_ascii=False, indent=2), encoding='utf-8')
            temp.replace(DATA_DIR / 'settings.json')
        except OSError:
            pass

    def schedule_save(self):
        if hasattr(self, 'save_timer'):
            self.save_timer.start(500)

    def reading_font(self):
        font = QFont(self.cfg['font'])
        font.setPixelSize(self.cfg['font_size'])
        return font

    def reflow(self):
        self.engine = Paginator(self.text, self.reading_font(), max(80, self.width() - 36),
                                max(50, self.height() - 70), self.cfg['line_spacing'] / 100)
        self.offset = min(self.offset, max(0, len(self.text) - 1))
        self.history = []
        self.page_data = self.engine.page(self.offset)
        self.update()

    def layout_buttons(self):
        if not hasattr(self, 'buttons'):
            return
        for i, button in enumerate(self.buttons):
            button.setGeometry(self.width() - 176 + i * 28, 5, 26, 26)
            button.setVisible(self.hovered)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        bg = QColor(self.cfg['bg_color'])
        # Alpha 1 keeps the transparent pane available for wheel / drag hit testing on Windows.
        bg.setAlpha(max(1, round(self.cfg['bg_opacity'] * 2.55)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(self.rect()), 9, 9)
        if self.hovered:
            p.setBrush(QColor(242, 246, 241, 238))
            p.drawRoundedRect(QRectF(0, 0, self.width(), 36), 8, 8)
            p.setPen(QColor('#6b7b71'))
            small = QFont('Microsoft YaHei', 8)
            p.setFont(small)
            if self.width() > 200:
                title_width = self.width() - 166
                p.drawText(QRectF(12, 5, title_width, 26), Qt.AlignmentFlag.AlignVCenter,
                           QFontMetricsF(small).elidedText(self.book_title, Qt.TextElideMode.ElideRight, title_width))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(95, 125, 104, 95), 1))
            p.drawRoundedRect(QRectF(0.5, 0.5, self.width()-1, self.height()-1), 8, 8)
        if self.page_data:
            p.save()
            p.setClipRect(QRectF(18, 42, self.width() - 36, self.height() - 70))
            p.setFont(self.reading_font())
            fg = QColor(self.cfg['color'])
            fg.setAlpha(round(self.cfg['text_opacity'] * 2.55))
            p.setPen(fg)
            baseline = QFontMetricsF(self.reading_font()).ascent()
            for text, y in self.page_data.lines:
                p.drawText(QPoint(18, round(42 + y + baseline)), text)
            p.restore()
        if self.hovered:
            progress = 100 * (self.page_data.end if self.page_data else 0) / max(1, len(self.text))
            p.setFont(QFont('Microsoft YaHei', 8))
            p.setPen(QColor('#738477'))
            p.drawText(QRectF(12, self.height()-25, self.width()-30, 18), Qt.AlignmentFlag.AlignVCenter,
                       f'←  → 翻页   ·   {progress:.1f}%')
            for n in [0, 4, 8]:
                p.drawLine(self.width()-5-n, self.height()-5, self.width()-5, self.height()-5-n)
        p.end()

    def turn_page(self, direction):
        if self.busy or not self.page_data:
            return
        if direction > 0:
            if self.page_data.end >= len(self.text):
                return
            self.history.append(self.offset)
            self.offset = self.page_data.end
        elif self.history:
            self.offset = self.history.pop()
        else:
            self.offset = self.engine.previous(self.offset)
        self.page_data = self.engine.page(self.offset)
        self.update()
        self.restart_speech_after_navigation()
        self.schedule_save()

    def wheelEvent(self, event):
        now = time.monotonic()
        if now - self.last_wheel > 0.4:
            self.wheel_delta = 0
        self.last_wheel = now
        self.wheel_delta += event.angleDelta().y() or event.pixelDelta().y() * 4
        if abs(self.wheel_delta) >= 100:
            self.turn_page(1 if self.wheel_delta < 0 else -1)
            self.wheel_delta = 0
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.hide_reader()
        elif key == Qt.Key.Key_F8:
            self.toggle_speech()
        elif key == Qt.Key.Key_F9:
            self.stop_speech()
        elif key == Qt.Key.Key_O and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.open_file()
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageDown, Qt.Key.Key_Space):
            self.turn_page(1)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_PageUp):
            self.turn_page(-1)
        elif key == Qt.Key.Key_Home:
            self.offset = 0
            self.reflow()
            self.restart_speech_after_navigation()
            self.schedule_save()
        else:
            super().keyPressEvent(event)

    def enterEvent(self, event):
        self.hovered = True
        self.layout_buttons()
        self.update()

    def leaveEvent(self, event):
        if not self.drag_start and not self.resize_start:
            self.hovered = False
            self.layout_buttons()
            self.update()

    def clear_initial_hover(self):
        if not self.underMouse():
            self.hovered = False
            self.layout_buttons()
            self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setFocus(Qt.FocusReason.MouseFocusReason)
            pos = event.position()
            if pos.x() > self.width()-20 and pos.y() > self.height()-20:
                self.resize_start = (event.globalPosition().toPoint(), self.size())
            elif pos.y() < 38 or event.modifiers() & Qt.KeyboardModifier.AltModifier:
                self.drag_start = event.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, event):
        if self.drag_start is not None:
            self.move(event.globalPosition().toPoint() - self.drag_start)
        elif self.resize_start is not None:
            point, size = self.resize_start
            diff = event.globalPosition().toPoint() - point
            self.apply_size(size.width() + diff.x(), size.height() + diff.y())
        else:
            corner = event.position().x() > self.width()-20 and event.position().y() > self.height()-20
            self.setCursor(Qt.CursorShape.SizeFDiagCursor if corner else Qt.CursorShape.ArrowCursor)

    def mouseReleaseEvent(self, event):
        self.drag_start = self.resize_start = None
        self.schedule_save()
        if self.settings:
            self.settings.sync_size()

    def resizeEvent(self, event):
        self.layout_buttons()
        if getattr(self, 'settings', None):
            self.settings.sync_size()
        if hasattr(self, 'reflow_timer'):
            self.reflow_timer.start()
            self.schedule_save()

    def contextMenuEvent(self, event):
        menu = QMenu(self)
        for label, callback in [('导入文件…', self.open_file), ('吸取屏幕颜色', self.start_eyedropper), ('阅读设置…', self.open_settings),
                                 ('开始 / 暂停听书（F8）', self.toggle_speech), ('停止听书（F9）', self.stop_speech),
                                 ('听书设置…', self.open_audio),
                                 ('上一页', lambda: self.turn_page(-1)), ('下一页', lambda: self.turn_page(1)),
                                 ('跳转进度…', self.jump_to), ('检查更新…', self.check_for_updates),
                                 ('隐藏（Esc）', self.hide_reader), ('退出', self.quit_app)]:
            menu.addAction(label, callback)
        menu.exec(event.globalPos())

    def check_for_updates_if_due(self):
        try:
            due = time.time() - float(self.cfg.get('last_update_check', 0)) >= 24 * 60 * 60
        except (TypeError, ValueError):
            due = True
        if due:
            self.check_for_updates(silent=True)

    def check_for_updates(self, silent=False):
        if self.update_thread and self.update_thread.isRunning():
            if not silent:
                self.tray.showMessage('隐读', '正在检查更新，请稍候。')
            return
        self.update_check_silent = silent
        self.update_thread = UpdateCheckThread(APP_VERSION, self)
        self.update_thread.result_ready.connect(self.handle_update_result)
        self.update_thread.check_failed.connect(self.handle_update_error)
        self.update_thread.finished.connect(self.update_thread.deleteLater)
        self.update_thread.start()
        if not silent:
            self.tray.showMessage('隐读', '正在检查更新…')

    def finish_update_check(self):
        self.cfg['last_update_check'] = time.time()
        self.schedule_save()
        self.update_thread = None

    def handle_update_result(self, result):
        silent = self.update_check_silent
        self.finish_update_check()
        if result.update_available:
            release = result.release
            answer = QMessageBox.question(
                self, '发现新版本',
                f'发现 隐读 v{release.version}。\n\n点击“下载”会打开 GitHub 下载完整更新包。\n'
                '解压覆盖程序文件即可，data 文件夹中的阅读进度会保留。',
                QMessageBox.StandardButton.Open | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Open,
            )
            if answer == QMessageBox.StandardButton.Open:
                QDesktopServices.openUrl(QUrl(release.download_url))
        elif not silent:
            message = '当前已是最新版本。' if result.status == 'latest' else '目前还没有公开发布包。'
            QMessageBox.information(self, '检查更新', message)

    def handle_update_error(self, message):
        silent = self.update_check_silent
        self.finish_update_check()
        if not silent:
            QMessageBox.warning(self, '检查更新', message)

    def jump_to(self):
        from PySide6.QtWidgets import QInputDialog
        pct, ok = QInputDialog.getDouble(self, '跳转阅读进度', '进度（%）',
                                         self.offset * 100 / max(1, len(self.text)), 0, 100, 1)
        if ok:
            self.offset = min(max(0, len(self.text)-1), int(len(self.text) * pct / 100))
            self.reflow()
            self.restart_speech_after_navigation()
            self.schedule_save()

    def ratio_value(self):
        try:
            a, b = self.cfg['ratio'].split(':')
            return float(a) / float(b)
        except (ValueError, ZeroDivisionError):
            return None

    def apply_size(self, width, height):
        ratio = self.ratio_value()
        if ratio:
            if width is not None:
                width = max(160, min(1200, width))
                height = round(width / ratio)
                if height > 1200:
                    height, width = 1200, round(1200 * ratio)
                if height < 160:
                    height, width = 160, round(160 * ratio)
            else:
                height = max(160, min(1200, height))
                width = round(height * ratio)
                if width > 1200:
                    width, height = 1200, round(1200 / ratio)
                if width < 160:
                    width, height = 160, round(160 / ratio)
        else:
            width = max(160, min(1600, width if width is not None else self.width()))
            height = max(160, min(1600, height if height is not None else self.height()))
        self.resize(width, height)
        self.schedule_save()

    def set_ratio(self, value):
        self.cfg['ratio'] = value
        self.apply_size(self.width(), None)
        if self.settings:
            self.settings.sync_size()

    def change(self, key, value):
        self.cfg[key] = value
        if key == 'topmost':
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, value)
            self.show()
        if key in ('font', 'font_size', 'line_spacing'):
            self.reflow()
        else:
            self.update()
        if self.settings:
            self.settings.preview.refresh()
        self.schedule_save()

    def open_settings(self):
        self.restore_reader()
        if not self.settings:
            self.settings = SettingsDialog(self)
        self.settings.sync_size()
        self.settings.show()
        self.settings.raise_()
        self.settings.activateWindow()

    def start_eyedropper(self):
        """Open the screen picker from the toolbar without forcing settings open."""
        if self.eyedropper is not None:
            return
        if not self.settings:
            self.settings = SettingsDialog(self)
        self.eyedropper_restore_reader = self.isVisible()
        self.eyedropper_restore_settings = self.settings.isVisible()
        if self.eyedropper_restore_settings:
            self.settings.hide()
        if self.eyedropper_restore_reader:
            self.hide()
        self.eyedropper = EyedropperOverlay(self.apply_picked_color, self.cancel_eyedropper)
        self.eyedropper.show()
        self.eyedropper.raise_()
        self.eyedropper.activateWindow()

    def apply_picked_color(self, color_name):
        self.change('bg_color', color_name)
        if self.settings:
            self.settings.color_button(self.settings.bg, color_name)
        self.finish_eyedropper()

    def cancel_eyedropper(self):
        self.finish_eyedropper()

    def finish_eyedropper(self):
        self.eyedropper = None
        if self.eyedropper_restore_reader:
            self.show()
            self.raise_()
        if self.eyedropper_restore_settings:
            self.settings.show()
            self.settings.raise_()
            self.settings.activateWindow()
        self.eyedropper_restore_reader = False
        self.eyedropper_restore_settings = False

    def open_file(self):
        self.restore_reader()
        path, _ = QFileDialog.getOpenFileName(self, '导入阅读文件', '',
                                            '阅读文件 (*.txt *.md *.epub *.docx *.pdf);;所有文件 (*)')
        if path:
            self.import_path(path)

    def get_speech(self):
        if self.speech is None:
            from speech import SpeechController
            self.speech = SpeechController(self)
            self.speech.set_rate(self.cfg['speech_rate'])
            self.speech.set_volume(self.cfg['speech_volume'])
            if self.cfg['speech_voice']:
                self.speech.set_voice(self.cfg['speech_voice'])
            self.speech.statusChanged.connect(self.speech_status_changed)
            self.speech.positionChanged.connect(self.speech_position_changed)
            self.speech.errorOccurred.connect(self.speech_error)
        return self.speech

    def open_audio(self):
        from audio_dialog import AudioDialog
        from PySide6.QtMultimedia import QMediaDevices
        self.restore_reader()
        if not self.audio_dialog:
            self.audio_dialog = AudioDialog(self)
        if self.media_devices is None:
            self.media_devices = QMediaDevices(self)
            self.media_devices.audioOutputsChanged.connect(self.update_audio_output_label)
        self.update_audio_output_label()
        self.audio_dialog.refresh()
        self.audio_dialog.show()
        self.audio_dialog.raise_()
        self.audio_dialog.activateWindow()

    def update_audio_output_label(self):
        from PySide6.QtMultimedia import QMediaDevices
        if self.audio_dialog:
            description = QMediaDevices.defaultAudioOutput().description() or '未检测到音频设备'
            self.audio_dialog.set_output_description(description)

    def toggle_speech(self):
        if self.busy:
            return
        speech = self.get_speech()
        if speech.status == 'unavailable':
            self.open_audio()
            return
        if getattr(speech, 'is_preview', False):
            speech.pause()
            return
        elif speech.status == 'playing':
            speech.pause()
            return
        elif speech.status == 'paused' and self.speech_text == self.text:
            speech.resume()
            return
        self.speech_text = self.text
        speech.start(self.text, self.offset)

    def stop_speech(self):
        if not self.speech:
            return
        anchor = self.speech.cursor
        keep_anchor = (self.speech_text == self.text and self.speech.status in ('playing', 'paused', 'finished'))
        self.speech.stop()
        if keep_anchor:
            self.offset = max(0, min(anchor, max(0, len(self.text)-1)))
            self.reflow()
        self.schedule_save()

    def restart_speech_after_navigation(self):
        if not self.speech or self.speech.status not in ('playing', 'paused'):
            return
        was_playing = self.speech.status == 'playing' and not getattr(self.speech, 'is_preview', False)
        self.speech.stop()
        if was_playing:
            self.speech_text = self.text
            self.speech.start(self.text, self.offset)

    def speech_status_changed(self, status):
        self.listen_button.setText('Ⅱ' if status == 'playing' else '▶')
        self.listen_button.setToolTip('暂停听书 · F8' if status == 'playing' else '开始 / 继续听书 · F8')
        if status in ('paused', 'finished'):
            self.schedule_save()

    def speech_position_changed(self, position):
        if self.speech_text != self.text or not self.page_data:
            return
        if position >= self.page_data.end or position < self.offset:
            self.offset = max(0, min(position, max(0, len(self.text)-1)))
            self.history = []
            self.page_data = self.engine.page(self.offset)
            self.update()
        self.schedule_save()

    def speech_error(self, message):
        self.tray.showMessage('听书暂不可用', message, QSystemTrayIcon.MessageIcon.Warning)

    def import_path(self, path, quiet=False):
        if self.busy:
            return
        self.busy = True
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            book = load_book(path)
            self.save_settings()
            if self.speech:
                self.speech.stop()
                self.speech_text = None
            self.text, self.book_title = book.text, book.title
            self.book_path = str(Path(path).resolve())
            saved = self.cfg['progress'].get(self.book_path, 0)
            self.offset = saved if isinstance(saved, int) else 0
            self.reflow()
            self.setWindowTitle('隐读 · ' + self.book_title)
            self.schedule_save()
        except Exception as exc:
            if not quiet:
                QMessageBox.warning(self, '未能导入', str(exc))
        finally:
            QApplication.restoreOverrideCursor()
            self.busy = False

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            if url.isLocalFile():
                self.import_path(url.toLocalFile())
                event.acceptProposedAction()
                break

    def hide_reader(self):
        if self.audio_dialog:
            self.audio_dialog.hide()
        if self.speech and self.speech.status == 'playing' and not self.cfg['speech_continue_hidden']:
            self.speech.pause()
        if self.settings:
            self.settings.hide()
        self.save_settings()
        if QSystemTrayIcon.isSystemTrayAvailable() or self.hotkey_registered:
            self.hide()
        else:
            self.showMinimized()

    def restore_reader(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.setFocus(Qt.FocusReason.ActiveWindowFocusReason)
        # Windows can grant activation after activateWindow() returns. Repeat the
        # focus request on the next event-loop turn so arrow keys work immediately.
        QTimer.singleShot(0, lambda: self.setFocus(Qt.FocusReason.ActiveWindowFocusReason))

    def toggle_visible(self):
        self.hide_reader() if self.isVisible() and not self.isMinimized() else self.restore_reader()

    def quit_app(self):
        self.stop_speech()
        self.save_settings()
        if self.hotkey_registered:
            ctypes.windll.user32.UnregisterHotKey(None, 0x4931)
        self.tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event):
        self.quit_app()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('隐读')
    app.setOrganizationName('LocalReader')
    app.setQuitOnLastWindowClosed(False)
    app.setFont(QFont('Microsoft YaHei', 9))
    socket = QLocalSocket()
    socket.connectToServer('YinDu_LocalReader_v1')
    if socket.waitForConnected(250):
        message = sys.argv[1] if len(sys.argv) > 1 else '__show__'
        socket.write(message.encode('utf-8'))
        socket.waitForBytesWritten(500)
        socket.disconnectFromServer()
        return 0
    server = QLocalServer()
    QLocalServer.removeServer('YinDu_LocalReader_v1')
    server.listen('YinDu_LocalReader_v1')
    reader = Reader()
    connections = []

    def accept_connection():
        client = server.nextPendingConnection()
        if not client:
            return
        connections.append(client)
        def read_message():
            message = bytes(client.readAll()).decode('utf-8', errors='replace')
            reader.restore_reader()
            if message and message != '__show__':
                reader.import_path(message)
        client.readyRead.connect(read_message)
        client.disconnected.connect(client.deleteLater)
        if client.bytesAvailable():
            read_message()

    server.newConnection.connect(accept_connection)
    app.aboutToQuit.connect(reader.save_settings)
    reader.show()
    if len(sys.argv) > 1 and Path(sys.argv[1]).is_file():
        QTimer.singleShot(0, lambda: reader.import_path(sys.argv[1]))
    if not reader.hotkey_registered:
        QTimer.singleShot(1500, lambda: reader.tray.showMessage('隐读', '全局快捷键暂不可用（可能被占用）。可按 Esc 隐藏，并从托盘图标恢复。'))
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
