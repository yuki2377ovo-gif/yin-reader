"""Exercise the settings preview's actual painting and connected controls."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtWidgets import QApplication, QSlider
import reader

APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


class SettingsPreviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        for item in [patch.object(reader, 'DATA_DIR', Path(self.temp.name)/'data'),
                     patch.object(reader.QTimer, 'singleShot'),
                     patch.object(reader.QSystemTrayIcon, 'show'),
                     patch.object(reader.QSystemTrayIcon, 'hide'),
                     patch.object(reader.ctypes.windll.user32, 'RegisterHotKey', return_value=0)]:
            item.start()
            self.addCleanup(item.stop)
        self.window = reader.Reader()
        self.window.show()
        self.dialog = reader.SettingsDialog(self.window)
        self.window.settings = self.dialog
        self.preview = self.dialog.preview
        self.preview.appearance.resize(280, 300)
        self.addCleanup(self.dispose)

    def dispose(self):
        self.window.save_timer.stop()
        self.window.reflow_timer.stop()
        APP.removeNativeEventFilter(self.window.hotkey)
        self.dialog.hide()
        self.window.hide()
        self.dialog.deleteLater()
        self.window.deleteLater()
        APP.sendPostedEvents()

    def rendered(self):
        image = self.preview.appearance.grab().toImage()
        return bytes(image.constBits())

    def test_background_composites_over_light_and_dark_examples(self):
        self.window.change('bg_color', '#123456')
        slider = self.dialog.findChild(QSlider, 'bg_opacity')
        slider.setValue(100)
        image = self.preview.appearance.grab().toImage()
        self.assertEqual(image.pixelColor(8, 40).name(), '#123456')
        slider.setValue(0)
        light = self.preview.appearance.grab().toImage()
        self.assertIn(light.pixelColor(8, 40).name(), ('#ffffff', '#e8edeb'))
        self.preview.backdrop.setCurrentIndex(1)
        dark = self.preview.appearance.grab().toImage()
        self.assertIn(dark.pixelColor(8, 40).name(), ('#303940', '#39434a'))
        self.assertEqual(self.window.cfg['bg_opacity'], 0)

    def test_text_controls_change_the_rendered_example_immediately(self):
        original = self.rendered()
        self.window.change('color', '#ee3300')
        red = self.rendered()
        self.assertNotEqual(original, red)
        self.dialog.findChild(QSlider, 'text_opacity').setValue(20)
        faded = self.rendered()
        self.assertNotEqual(red, faded)
        self.window.change('font_size', 27)
        enlarged = self.rendered()
        self.assertNotEqual(faded, enlarged)
        self.dialog.findChild(QSlider, 'line_spacing').setValue(220)
        self.assertNotEqual(enlarged, self.rendered())

    def test_ratio_and_resize_update_shape_and_dimension_label(self):
        for value, ratio in [('9:16', 9/16), ('4:3', 4/3), ('1:1', 1)]:
            self.dialog.ratio.setCurrentText(value)
            self.dialog.wspin.setValue(320)
            APP.processEvents()
            _, frame = self.preview.shape.window_rect()
            self.assertAlmostEqual(frame.width()/frame.height(), ratio, delta=.004)
            self.assertIn(value, self.preview.size_label.text())
            self.assertIn(f'{self.window.width()} × {self.window.height()}', self.preview.size_label.text())
        self.dialog.ratio.setCurrentText('自由')
        self.window.resize(390, 310)
        APP.processEvents()
        self.assertEqual((self.dialog.wspin.value(), self.dialog.hspin.value()), (390, 310))
        self.assertIn('390 × 310', self.preview.size_label.text())

    def test_preview_changes_keep_the_reading_position(self):
        self.window.text = '窗外的雨轻轻落下。\n\n' * 100
        self.window.reflow()
        self.window.turn_page(1)
        self.window.turn_page(1)
        anchor = self.window.offset
        self.preview.backdrop.setCurrentIndex(1)
        self.window.change('font_size', 24)
        self.window.change('line_spacing', 200)
        self.window.change('bg_opacity', 50)
        self.preview.refresh()
        self.rendered()
        self.assertEqual(self.window.offset, anchor)
        self.assertEqual(self.window.page_data.start, anchor)

    def test_eyedropper_applies_screen_color_to_background(self):
        self.window.apply_picked_color('#223344')
        self.assertEqual(self.window.cfg['bg_color'], '#223344')
        self.assertIn('#223344', self.dialog.bg.text())

    def test_toolbar_has_direct_eyedropper_button(self):
        labels = [button.text() for button in self.window.buttons]
        self.assertIn('🖊', labels)
        self.assertNotIn('🖊 吸取屏幕颜色', [button.text() for button in self.dialog.findChildren(reader.QPushButton)])


if __name__ == '__main__':
    unittest.main()
