"""Audiobook panel contracts without opening an audio device."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QApplication, QWidget
from audio_dialog import AudioDialog


APP = QApplication.instance() or QApplication([])


class FakeSpeech(QObject):
    statusChanged = Signal(str)
    errorOccurred = Signal(str)
    positionChanged = Signal(int)

    def __init__(self, voices=True):
        super().__init__()
        self.status = 'stopped'
        self.error = ''
        self.is_preview = False
        self.calls = []
        self.has_voices = voices

    def voices(self):
        return [('中文声音一', 'zh_CN'), ('中文声音二', 'zh_CN')] if self.has_voices else []

    def voice_name(self):
        return '中文声音一'

    def set_voice(self, value):
        self.calls.append(('voice', value))

    def set_rate(self, value):
        self.calls.append(('rate', value))

    def set_volume(self, value):
        self.calls.append(('volume', value))

    def preview(self):
        self.calls.append(('preview',))
        self.is_preview = True
        self.status = 'playing'
        self.statusChanged.emit(self.status)


class FakeReader(QWidget):
    def __init__(self, voices=True):
        super().__init__()
        self.cfg = dict(speech_rate=0, speech_volume=70, speech_voice='', speech_continue_hidden=True)
        self.speech = FakeSpeech(voices)
        self.saved = 0
        self.hidden = False

    def get_speech(self):
        return self.speech

    def schedule_save(self):
        self.saved += 1

    def toggle_speech(self):
        self.speech.calls.append(('toggle',))
        self.speech.status = 'paused' if self.speech.status == 'playing' else 'playing'
        self.speech.statusChanged.emit(self.speech.status)

    def stop_speech(self):
        self.speech.calls.append(('stop',))
        self.speech.status = 'stopped'
        self.speech.statusChanged.emit(self.speech.status)

    def hide_reader(self):
        self.hidden = True


class AudioDialogTests(unittest.TestCase):
    def setUp(self):
        self.reader = FakeReader()
        self.dialog = AudioDialog(self.reader)

    def tearDown(self):
        self.dialog.deleteLater()
        self.reader.deleteLater()
        APP.sendPostedEvents()

    def test_opening_is_silent_and_play_pause_stop_use_reader_entrypoints(self):
        self.assertEqual(self.reader.speech.calls, [])
        self.assertIn('中文', self.dialog.voice_combo.currentText())
        self.dialog.play_button.click()
        self.assertEqual(self.reader.speech.calls, [('toggle',)])
        self.assertEqual(self.dialog.play_button.text(), '暂停听书')
        self.dialog.play_button.click()
        self.assertEqual(self.dialog.play_button.text(), '继续听书')
        self.dialog.stop_button.click()
        self.assertEqual(self.reader.speech.calls[-1], ('stop',))
        self.assertFalse(self.dialog.stop_button.isEnabled())

    def test_preferences_apply_and_save_without_starting_audio(self):
        self.dialog.voice_combo.setCurrentIndex(1)
        self.dialog.rate_slider.setValue(-2)
        self.dialog.volume_slider.setValue(0)
        self.dialog.continue_checkbox.setChecked(False)
        self.assertEqual(self.reader.cfg, dict(speech_rate=-2, speech_volume=0,
                                              speech_voice='中文声音二', speech_continue_hidden=False))
        self.assertEqual(self.reader.speech.calls, [('voice', '中文声音二'), ('rate', -2), ('volume', 0)])
        self.assertEqual(self.reader.saved, 4)
        self.assertIn('静音', self.dialog.volume_label.text())
        self.assertIn('慢', self.dialog.rate_label.text())
        self.dialog.preview_button.click()
        self.assertEqual(self.reader.speech.calls[-1], ('preview',))
        self.assertIn('试听', self.dialog.status_label.text())

    def test_missing_voice_and_backend_error_are_visible_and_disabled(self):
        missing = FakeReader(False)
        dialog = AudioDialog(missing)
        try:
            self.assertFalse(dialog.play_button.isEnabled())
            self.assertFalse(dialog.preview_button.isEnabled())
            self.assertIn('未找到', dialog.error_label.text())
        finally:
            dialog.deleteLater()
            missing.deleteLater()
        self.reader.speech.status = 'unavailable'
        self.reader.speech.error = '语音引擎不可用，请重试。'
        self.reader.speech.errorOccurred.emit(self.reader.speech.error)
        self.assertEqual(self.dialog.error_label.text(), self.reader.speech.error)
        self.assertFalse(self.dialog.play_button.isEnabled())

    def test_keyboard_controls_and_dialog_fit(self):
        self.dialog.adjustSize()
        self.assertLessEqual(self.dialog.sizeHint().height(), 600)
        for key in [Qt.Key.Key_F8, Qt.Key.Key_F9, Qt.Key.Key_Escape]:
            APP.sendEvent(self.dialog, QKeyEvent(QKeyEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
        self.assertEqual(self.reader.speech.calls, [('toggle',), ('stop',)])
        self.assertTrue(self.reader.hidden)


if __name__ == '__main__':
    unittest.main()
