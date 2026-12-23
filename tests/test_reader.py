"""Reader integration checks, with no windows, user data, or global hotkeys."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt, QPointF, QPoint
from PySide6.QtGui import QKeyEvent, QWheelEvent
from PySide6.QtWidgets import QApplication
import reader


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


class ReaderIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'data'
        self.patches = [
            patch.object(reader, 'DATA_DIR', self.data),
            patch.object(reader.QTimer, 'singleShot'),
            patch.object(reader.QSystemTrayIcon, 'show'),
            patch.object(reader.QSystemTrayIcon, 'hide'),
            patch.object(reader.ctypes.windll.user32, 'RegisterHotKey', return_value=0),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.widgets = []
        self.addCleanup(self.dispose_widgets)
        self.window = self.new_reader()

    def new_reader(self):
        window = reader.Reader()
        window.save_timer.stop()
        window.reflow_timer.stop()
        self.widgets.append(window)
        return window

    def dispose_widgets(self):
        for window in self.widgets:
            window.save_timer.stop()
            window.reflow_timer.stop()
            APP.removeNativeEventFilter(window.hotkey)
            window.hide()
            window.deleteLater()
        APP.sendPostedEvents()

    def long_text(self):
        self.window.text = '\n\n'.join(f'第{i}段：夜色渐深，远处传来钟声。桌上那封信还没有拆开。' for i in range(100))
        self.window.offset = 0
        self.window.reflow()

    def test_keyboard_and_wheel_reverse_exactly(self):
        self.long_text()
        self.assertEqual(self.window.focusPolicy(), Qt.FocusPolicy.StrongFocus)
        first_page = self.window.page_data
        for key in [Qt.Key.Key_Right, Qt.Key.Key_Right, Qt.Key.Key_Left, Qt.Key.Key_Left]:
            APP.sendEvent(self.window, QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(self.window.offset, 0)
        self.assertEqual(self.window.page_data, first_page)
        def wheel(delta):
            event = QWheelEvent(QPointF(80, 90), QPointF(80, 90), QPoint(), QPoint(0, delta),
                                Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier,
                                Qt.ScrollPhase.NoScrollPhase, False)
            APP.sendEvent(self.window, event)
        wheel(-120)
        self.assertGreater(self.window.offset, 0)
        wheel(120)
        self.assertEqual(self.window.offset, 0)

    def test_ratios_and_size_controls_keep_shape(self):
        for name, ratio in [('9:16', 9/16), ('4:3', 4/3), ('1:1', 1)]:
            with self.subTest(ratio=name):
                self.window.set_ratio(name)
                self.window.apply_size(300, None)
                self.assertAlmostEqual(self.window.width()/self.window.height(), ratio, delta=.004)
                self.window.apply_size(None, 420)
                self.assertAlmostEqual(self.window.width()/self.window.height(), ratio, delta=.004)
        self.window.set_ratio('自由')
        self.window.apply_size(271, 333)
        self.assertEqual((self.window.width(), self.window.height()), (271, 333))

    def test_resize_and_typography_keep_reading_anchor(self):
        self.long_text()
        self.window.turn_page(1)
        self.window.turn_page(1)
        anchor = self.window.offset
        self.window.apply_size(400, 500)
        self.window.reflow()
        self.assertEqual(self.window.offset, anchor)
        self.assertEqual(self.window.page_data.start, anchor)
        self.assertGreater(self.window.page_data.end, anchor)
        self.window.change('font_size', 22)
        self.assertEqual(self.window.offset, anchor)
        self.assertEqual(self.window.page_data.start, anchor)

    def test_text_and_background_are_independent(self):
        self.window.change('color', '#334455')
        self.window.change('text_opacity', 65)
        self.window.change('bg_opacity', 0)
        self.window.change('bg_color', '#121212')
        self.assertEqual(self.window.cfg['color'], '#334455')
        self.assertEqual(self.window.cfg['text_opacity'], 65)
        self.assertEqual(self.window.cfg['bg_opacity'], 0)
        # Exercise the actual painter as well as the configuration path.
        image = self.window.grab().toImage()
        self.assertTrue(image.hasAlphaChannel())
        self.assertLess(image.pixelColor(4, self.window.height()//2).alpha(), 5)

    def test_import_and_restart_restore_saved_character_position(self):
        book = Path(self.temp.name) / '夜读.txt'
        book.write_text('小说正文。风吹过门前的树。\n\n' * 200, encoding='utf-8')
        self.window.import_path(str(book))
        self.window.turn_page(1)
        self.window.turn_page(1)
        anchor = self.window.offset
        self.assertGreater(anchor, 0)
        self.window.save_settings()
        saved = json.loads((self.data / 'settings.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['progress'][str(book.resolve())], anchor)
        restored = self.new_reader()
        # QTimer.singleShot is suppressed so the test controls startup import.
        restored.import_path(restored.cfg['last_path'])
        self.assertEqual(restored.offset, anchor)
        self.assertEqual(restored.page_data.start, anchor)
        self.assertEqual(restored.text, self.window.text)

    def test_failed_import_keeps_current_book(self):
        self.long_text()
        self.window.turn_page(1)
        before = (self.window.text, self.window.book_path, self.window.offset, self.window.page_data)
        with patch.object(reader.QMessageBox, 'warning') as warning:
            self.window.import_path(str(Path(self.temp.name) / 'missing.txt'))
        self.assertEqual((self.window.text, self.window.book_path, self.window.offset, self.window.page_data), before)
        warning.assert_called_once()
        self.assertFalse(self.window.busy)
        self.assertIsNone(APP.overrideCursor())


if __name__ == '__main__':
    unittest.main()
