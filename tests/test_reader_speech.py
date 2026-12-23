"""Silent listening integration checks against the real Reader UI/controller glue."""
import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'

import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
import reader


APP = QApplication.instance() or QApplication([])
APP.setQuitOnLastWindowClosed(False)


class FakeSpeech(QObject):
    statusChanged = Signal(str)
    positionChanged = Signal(int)
    errorOccurred = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.status = 'stopped'
        self.error = ''
        self.cursor = 0
        self.is_preview = False
        self.calls = []

    def set_state(self, state):
        self.status = state
        self.statusChanged.emit(state)

    def start(self, text, offset=0):
        self.calls.append(('start', text, offset))
        self.cursor = offset
        self.is_preview = False
        self.set_state('playing')
        self.positionChanged.emit(offset)

    def pause(self):
        self.calls.append(('pause',))
        self.is_preview = False
        self.set_state('paused')

    def resume(self):
        self.calls.append(('resume',))
        self.set_state('playing')

    def stop(self):
        self.calls.append(('stop',))
        self.is_preview = False
        self.set_state('stopped')

    def set_rate(self, value):
        self.calls.append(('rate', value))

    def set_volume(self, value):
        self.calls.append(('volume', value))

    def set_voice(self, value):
        self.calls.append(('voice', value))

    def position(self, cursor):
        self.cursor = cursor
        self.positionChanged.emit(cursor)


class ReaderSpeechIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.data = Path(self.temp.name) / 'data'
        self.module = types.ModuleType('speech')
        self.module.SpeechController = FakeSpeech
        self.patches = [
            patch.object(reader, 'DATA_DIR', self.data),
            patch.object(reader.QTimer, 'singleShot'),
            patch.object(reader.QSystemTrayIcon, 'show'),
            patch.object(reader.QSystemTrayIcon, 'hide'),
            patch.object(reader.QSystemTrayIcon, 'showMessage'),
            patch.object(reader.QSystemTrayIcon, 'isSystemTrayAvailable', return_value=True),
            patch.object(reader.ctypes.windll.user32, 'RegisterHotKey', return_value=0),
            patch.dict(sys.modules, {'speech': self.module}),
        ]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)
        self.window = reader.Reader()
        self.window.save_timer.stop()
        self.window.reflow_timer.stop()
        self.addCleanup(self.dispose_window)
        self.window.text = '\n\n'.join(f'第{i}段。风吹过窗前的树，故事还没有结束。' for i in range(200))
        self.window.offset = 100
        self.window.reflow()

    def dispose_window(self):
        self.window.save_timer.stop()
        self.window.reflow_timer.stop()
        APP.removeNativeEventFilter(self.window.hotkey)
        self.window.hide()
        self.window.speech = None
        self.window.deleteLater()
        APP.sendPostedEvents()

    def play(self):
        self.window.toggle_speech()
        return self.window.speech

    def test_controller_is_lazy_and_opening_it_does_not_start_audio(self):
        self.assertIsNone(self.window.speech)
        self.window.cfg.update(speech_rate=2, speech_volume=35, speech_voice='中文声音')
        speech = self.window.get_speech()
        self.assertIs(self.window.get_speech(), speech)
        self.assertEqual(speech.status, 'stopped')
        self.assertEqual(speech.calls, [('rate', 2), ('volume', 35), ('voice', '中文声音')])

    def test_play_pause_resume_and_stop_preserve_the_heard_position(self):
        start = self.window.offset
        speech = self.play()
        self.assertEqual(speech.calls[-1], ('start', self.window.text, start))
        self.assertEqual(self.window.listen_button.text(), 'Ⅱ')
        speech.position(start+9)
        self.window.toggle_speech()
        self.assertEqual(speech.status, 'paused')
        self.assertEqual(self.window.offset, start)
        self.window.toggle_speech()
        self.assertEqual(speech.status, 'playing')
        self.assertEqual(speech.calls[-1], ('resume',))
        self.window.stop_speech()
        self.assertEqual(speech.status, 'stopped')
        self.assertEqual(self.window.offset, start+9)
        self.assertEqual(self.window.page_data.start, start+9)

    def test_listening_progress_follows_pages_without_restarting_speech(self):
        speech = self.play()
        start, end = self.window.offset, self.window.page_data.end
        speech.position(end-1)
        self.assertEqual(self.window.offset, start)
        self.window.history = [0, 40]
        speech.position(end+3)
        self.assertEqual(self.window.offset, end+3)
        self.assertEqual(self.window.page_data.start, end+3)
        self.assertEqual(self.window.history, [])
        self.assertEqual(sum(call[0] == 'start' for call in speech.calls), 1)

    def test_pausing_a_voice_preview_does_not_restart_the_book_at_the_page_start(self):
        speech = self.play()
        heard = self.window.offset + 9
        speech.position(heard)
        speech.is_preview = True
        self.window.toggle_speech()
        self.assertEqual(speech.calls[-1], ('pause',))
        self.assertEqual(speech.status, 'paused')
        self.assertEqual(speech.cursor, heard)
        self.assertEqual(sum(call[0] == 'start' for call in speech.calls), 1)

    def test_manual_page_turn_repositions_playing_speech_but_does_not_restart_paused_speech(self):
        speech = self.play()
        next_start = self.window.page_data.end
        self.window.turn_page(1)
        self.assertEqual(self.window.offset, next_start)
        self.assertEqual(speech.calls[-2:], [('stop',), ('start', self.window.text, next_start)])
        self.window.toggle_speech()
        self.assertEqual(speech.status, 'paused')
        count = sum(call[0] == 'start' for call in speech.calls)
        self.window.turn_page(-1)
        self.assertEqual(speech.status, 'stopped')
        self.assertEqual(sum(call[0] == 'start' for call in speech.calls), count)
        self.window.toggle_speech()
        self.assertEqual(speech.calls[-1], ('start', self.window.text, self.window.offset))

    def test_import_failure_preserves_audio_and_success_stops_the_old_book(self):
        speech = self.play()
        before = list(speech.calls)
        with patch.object(reader.QMessageBox, 'warning'):
            self.window.import_path(str(Path(self.temp.name) / 'missing.txt'))
        self.assertEqual(speech.status, 'playing')
        self.assertEqual(speech.calls, before)
        incoming = Path(self.temp.name) / '新小说.txt'
        incoming.write_text('新的一页。\n\n' * 60, encoding='utf-8')
        self.window.import_path(str(incoming))
        self.assertEqual(speech.status, 'stopped')
        self.assertEqual(speech.calls[-1], ('stop',))
        self.assertIsNone(self.window.speech_text)
        self.assertEqual(self.window.book_path, str(incoming.resolve()))

    def test_save_uses_listening_cursor_and_restart_restores_it(self):
        book = Path(self.temp.name) / '正在听的书.txt'
        book.write_text(self.window.text, encoding='utf-8')
        self.window.book_path = str(book.resolve())
        speech = self.play()
        heard = self.window.offset + 8
        speech.position(heard)
        self.window.save_settings()
        saved = json.loads((self.data / 'settings.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['progress'][str(book.resolve())], heard)
        self.window.stop_speech()
        self.window.import_path(str(book))
        self.assertEqual(self.window.offset, heard)

    def test_hide_can_continue_or_pause_and_hides_the_audio_dialog(self):
        speech = self.play()
        audio = types.SimpleNamespace(hide=lambda: hidden.append(True))
        hidden = []
        self.window.audio_dialog = audio
        self.window.cfg['speech_continue_hidden'] = True
        self.window.hide_reader()
        self.assertEqual(speech.status, 'playing')
        self.assertEqual(hidden, [True])
        self.window.cfg['speech_continue_hidden'] = False
        self.window.hide_reader()
        self.assertEqual(speech.status, 'paused')
        self.assertEqual(hidden, [True, True])
        self.window.audio_dialog = None

    def test_exit_stops_speech_and_saves_the_last_heard_position(self):
        book_path = str(Path(self.temp.name) / '当前书.txt')
        self.window.book_path = book_path
        speech = self.play()
        heard = self.window.offset + 12
        speech.position(heard)
        with patch.object(APP, 'quit') as quit_app:
            self.window.quit_app()
        quit_app.assert_called_once()
        self.assertEqual(speech.status, 'stopped')
        saved = json.loads((self.data / 'settings.json').read_text(encoding='utf-8'))
        self.assertEqual(saved['progress'][book_path], heard)


if __name__ == '__main__':
    unittest.main()
