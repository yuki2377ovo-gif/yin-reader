"""Transport tests use a silent injected engine; no audio device is opened."""
import sys
from pathlib import Path
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import QObject, Signal, QCoreApplication, QLocale
from PySide6.QtTextToSpeech import QTextToSpeech
from speech import SpeechController


APP = QCoreApplication.instance() or QCoreApplication([])


class FakeVoice:
    def __init__(self, name):
        self._name = name

    def name(self):
        return self._name

    def locale(self):
        return QLocale('zh_CN')


class FakeEngine(QObject):
    stateChanged = Signal(object)
    errorOccurred = Signal(object, str)
    sayingWord = Signal(str, int, int, int)

    def __init__(self, pause_supported=True):
        super().__init__()
        self.sent = []
        self.stops = 0
        self._state = QTextToSpeech.State.Ready
        self.pause_supported = pause_supported
        self._voice = FakeVoice('测试声音')

    def availableLocales(self):
        return []

    def availableVoices(self):
        return [FakeVoice('测试声音'), FakeVoice('另一声音')]

    def voice(self):
        return self._voice

    def setVoice(self, voice):
        self._voice = voice

    def state(self):
        return self._state

    def errorString(self):
        return 'test error'

    def engineCapabilities(self):
        return (QTextToSpeech.Capability.Speak | QTextToSpeech.Capability.PauseResume
                if self.pause_supported else QTextToSpeech.Capability.Speak)

    def change(self, value):
        self._state = value
        self.stateChanged.emit(value)

    def say(self, text):
        self.sent.append(text)
        self.change(QTextToSpeech.State.Speaking)

    def finish(self):
        self.change(QTextToSpeech.State.Ready)

    def stop(self, boundary):
        self.stops += 1
        self.change(QTextToSpeech.State.Ready)

    def pause(self, boundary):
        self.change(QTextToSpeech.State.Paused)

    def resume(self):
        self.change(QTextToSpeech.State.Speaking)

    def setRate(self, value):
        self.rate = value

    def setVolume(self, value):
        self.volume = value


class SpeechTests(unittest.TestCase):
    def new(self, pause_supported=True):
        engine = FakeEngine(pause_supported)
        controller = SpeechController(engine=engine)
        self.addCleanup(controller.stop)
        return controller, engine

    def test_continuous_chunks_boundaries_and_end(self):
        controller, engine = self.new()
        text = '跳过的前文。\n\n' + ('故事继续，风轻轻吹过。' * 120) + '\n末尾。'
        positions = []
        controller.positionChanged.connect(positions.append)
        controller.start(text, 9)
        while controller.status == 'playing':
            engine.finish()
            APP.processEvents()
            self.assertLess(len(engine.sent), 500)
        self.assertEqual(controller.status, 'finished')
        self.assertEqual(controller.cursor, len(text))
        self.assertTrue(all(0 < len(chunk) <= controller.CHUNK_SIZE for chunk in engine.sent))
        self.assertEqual(''.join(engine.sent).replace('\n', ''), text[9:].replace('\n', ''))
        self.assertEqual(positions, sorted(positions))

    def test_stop_cancels_pending_next_chunk(self):
        controller, engine = self.new()
        controller.start('长故事。' * 300)
        engine.finish()
        sent = len(engine.sent)
        controller.stop()
        APP.processEvents()
        self.assertEqual(len(engine.sent), sent)
        self.assertEqual(controller.status, 'stopped')

    def test_new_start_cancels_previous_queue(self):
        controller, engine = self.new()
        controller.start('旧故事。' * 300)
        engine.finish()
        controller.start('新故事。')
        APP.processEvents()
        self.assertEqual(engine.sent[-1], '新故事。')
        self.assertEqual(len(engine.sent), 2)

    def test_pause_and_resume_native(self):
        controller, engine = self.new()
        controller.start('开始听故事。' * 50)
        count = len(engine.sent)
        controller.pause()
        self.assertEqual(controller.status, 'paused')
        APP.processEvents()
        controller.resume()
        self.assertEqual(controller.status, 'playing')
        self.assertEqual(len(engine.sent), count)

    def test_pause_without_native_support_restarts_at_word_position(self):
        controller, engine = self.new(False)
        text = '甲乙丙丁戊己庚辛。' * 20
        controller.start(text)
        engine.sayingWord.emit('丁', 0, 3, 1)
        controller.pause()
        self.assertEqual(controller.cursor, 3)
        controller.resume()
        self.assertTrue(engine.sent[-1].startswith(text[3:10]))

    def test_utf16_word_offsets_are_python_character_offsets(self):
        controller, engine = self.new()
        controller.start('前文。😀甲乙丙。', 3)
        engine.sayingWord.emit('乙', 0, 3, 1)
        self.assertEqual(controller.cursor, 5)

    def test_preview_preserves_book_progress_and_returns_paused(self):
        controller, engine = self.new()
        positions = []
        controller.positionChanged.connect(positions.append)
        controller.start('甲乙丙丁的故事。' * 20, 2)
        engine.sayingWord.emit('丁', 0, 1, 1)
        cursor = controller.cursor
        before = positions.copy()
        controller.preview()
        self.assertTrue(controller.is_preview)
        engine.sayingWord.emit('你好', 0, 5, 2)
        engine.finish()
        APP.processEvents()
        self.assertFalse(controller.is_preview)
        self.assertEqual(controller.cursor, cursor)
        self.assertEqual(positions, before)
        self.assertEqual(controller.status, 'paused')
        controller.resume()
        self.assertTrue(engine.sent[-1].startswith(('甲乙丙丁的故事。' * 20)[cursor:cursor+6]))

    def test_settings_are_clamped_and_voice_switch_pauses(self):
        controller, engine = self.new()
        controller.set_rate(20)
        controller.set_volume(-20)
        self.assertEqual(engine.rate, 1)
        self.assertEqual(engine.volume, 0)
        controller.start('故事继续。' * 20)
        controller.set_voice('另一声音')
        self.assertEqual(controller.voice_name(), '另一声音')
        self.assertEqual(controller.status, 'paused')
        controller.resume()
        self.assertEqual(controller.status, 'playing')

    def test_error_cancels_queue_and_exposes_chinese_message(self):
        controller, engine = self.new()
        errors = []
        controller.errorOccurred.connect(errors.append)
        controller.start('故事继续。' * 100)
        engine.finish()
        count = len(engine.sent)
        engine.errorOccurred.emit(None, '设备不可用')
        APP.processEvents()
        self.assertEqual(controller.status, 'unavailable')
        self.assertIn('语音播放失败', controller.error)
        self.assertIn('设备不可用', errors[-1])
        self.assertEqual(len(engine.sent), count)

    def test_user_can_retry_after_a_temporary_engine_error(self):
        controller, engine = self.new()
        controller.start('短故事。')
        engine.errorOccurred.emit(None, '临时设备错误')
        self.assertEqual(controller.status, 'unavailable')
        controller.start('重试故事。')
        self.assertEqual(controller.status, 'playing')
        self.assertEqual(engine.sent[-1], '重试故事。')
        self.assertEqual(controller.error, '')

    def test_reselecting_voice_after_error_recovers_controls(self):
        controller, engine = self.new()
        controller.start('短故事。')
        engine.errorOccurred.emit(None, '临时设备错误')
        controller.set_voice(controller.voice_name())
        self.assertEqual(controller.status, 'stopped')
        self.assertEqual(controller.error, '')

    def test_persistent_voice_error_stays_unavailable_with_recovery_instructions(self):
        controller, engine = self.new()
        engine.errorOccurred.emit(None, '设备错误')
        engine.setVoice = lambda voice: engine.change(QTextToSpeech.State.Error)
        controller.set_voice('另一声音')
        self.assertEqual(controller.status, 'unavailable')
        self.assertIn('退出并重新打开', controller.error)

    def test_obsolete_ready_signal_cannot_finish_current_utterance(self):
        controller, engine = self.new()
        controller.start('当前故事。' * 30)
        engine.stateChanged.emit(QTextToSpeech.State.Ready)
        APP.processEvents()
        self.assertEqual(len(engine.sent), 1)
        self.assertEqual(controller.cursor, 0)
        self.assertEqual(controller.status, 'playing')

    def test_obsolete_or_out_of_order_word_cannot_move_cursor_backwards(self):
        controller, engine = self.new()
        controller.start('甲乙丙丁戊己庚辛。' * 20)
        engine.sayingWord.emit('己', 0, 5, 1)
        self.assertEqual(controller.cursor, 5)
        engine.sayingWord.emit('乙', 0, 1, 1)
        engine.sayingWord.emit('旧文字', 0, 999, 3)
        self.assertEqual(controller.cursor, 5)
        engine.finish()
        end = controller.cursor
        engine.sayingWord.emit('迟到的字', 0, 3, 1)
        self.assertEqual(controller.cursor, end)


if __name__ == '__main__':
    unittest.main()
