"""Local, incremental book narration using Windows text-to-speech."""
from __future__ import annotations

from bisect import bisect_right
import re

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtTextToSpeech import QTextToSpeech


class SpeechController(QObject):
    statusChanged = Signal(str)
    positionChanged = Signal(int)
    errorOccurred = Signal(str)
    CHUNK_SIZE = 220
    PREVIEW_TEXT = '你好，这是隐读的听书示例。戴上耳机，让故事慢慢读给你听。'

    def __init__(self, parent=None, engine=None):
        super().__init__(parent)
        self.status = 'stopped'
        self.error = ''
        self.cursor = 0
        self.engine_name = 'injected' if engine is not None else ''
        self._engine = engine
        self._text = ''
        self._generation = 0
        self._chunk_start = 0
        self._chunk_end = 0
        self._chunk_text = ''
        self._word_offsets = []
        self._seen_speaking = False
        self._native_paused = False
        self._preview_return = None
        self.is_preview = False
        self._voices = []
        if self._engine is None:
            self._engine = self._create_engine()
        if self._engine is None:
            self.error = '本机暂时没有可用的语音引擎。请在 Windows 中安装中文语音后重试。'
            self.status = 'unavailable'
            return
        self._collect_voices()
        self._engine.stateChanged.connect(self._state_changed)
        self._engine.errorOccurred.connect(self._engine_error)
        if hasattr(self._engine, 'sayingWord'):
            self._engine.sayingWord.connect(self._saying_word)
        if self._engine.state() == QTextToSpeech.State.Error:
            self._engine_error(None, self._engine.errorString())

    def _create_engine(self):
        available = QTextToSpeech.availableEngines()
        for name in ('winrt', 'sapi'):
            if name not in available:
                continue
            try:
                engine = QTextToSpeech(name, self)
                if engine.state() != QTextToSpeech.State.Error and engine.availableVoices():
                    self.engine_name = name
                    return engine
                engine.deleteLater()
            except RuntimeError:
                continue
        return None

    def _collect_voices(self):
        engine = self._engine
        current = engine.voice()
        seen = set()
        locales = engine.availableLocales() if hasattr(engine, 'availableLocales') else []
        for locale in [None, *locales]:
            if locale is not None:
                engine.setLocale(locale)
            for voice in engine.availableVoices():
                name = voice.name()
                key = (name, voice.locale().name())
                if name and key not in seen:
                    seen.add(key)
                    self._voices.append(voice)
        if current.name():
            engine.setVoice(current)

    def voices(self):
        return [(voice.name(), voice.locale().name()) for voice in self._voices]

    def voice_name(self):
        return self._engine.voice().name() if self._engine is not None else ''

    def _status(self, value):
        if self.status != value:
            self.status = value
            self.statusChanged.emit(value)

    def _invalidate(self):
        self._generation += 1
        self._seen_speaking = False
        self._native_paused = False

    def _stop_transport(self):
        self._invalidate()
        if self._engine is not None:
            self._engine.stop(QTextToSpeech.BoundaryHint.Immediate)

    def start(self, text, offset=0):
        if self._engine is None:
            self.errorOccurred.emit(self.error or '本机没有可用的语音引擎。')
            return
        self._status('stopped')
        self._stop_transport()
        self.is_preview = False
        self._preview_return = None
        self._text = text
        self.cursor = max(0, min(len(text), int(offset)))
        self.error = ''
        self._status('playing')
        self._speak_next(self._generation)

    def _next_chunk(self):
        start = self.cursor
        while start < len(self._text) and self._text[start].isspace():
            start += 1
        if start >= len(self._text):
            return start, start, ''
        end = min(len(self._text), start + self.CHUNK_SIZE)
        sample = self._text[start:end]
        boundaries = list(re.finditer(r'[。！？.!?；;\n]+[”’\"\']?', sample))
        if boundaries:
            # Short sentences still stay together, without building a whole-book queue.
            cut = next((match.end() for match in boundaries if match.end() >= 45), None)
            if cut is None and end == len(self._text):
                cut = len(sample)
            elif cut is None:
                cut = boundaries[-1].end()
            end = start + cut
        return start, end, self._text[start:end]

    def _speak_next(self, generation):
        if generation != self._generation or self.status != 'playing' or self.is_preview:
            return
        start, end, text = self._next_chunk()
        if not text:
            self.cursor = len(self._text)
            self.positionChanged.emit(self.cursor)
            self._status('finished')
            return
        self.cursor = start
        self.positionChanged.emit(start)
        self._chunk_start, self._chunk_end, self._chunk_text = start, end, text
        self._word_offsets = [0]
        for char in text:
            self._word_offsets.append(self._word_offsets[-1] + (2 if ord(char) > 0xffff else 1))
        self._seen_speaking = False
        self._engine.say(text)

    def _state_changed(self, state):
        # A queued notification may arrive after stop() / a new utterance has
        # already changed the engine's current state. Do not finish the new
        # chunk in response to an obsolete Ready notification.
        if state != self._engine.state():
            return
        if state == QTextToSpeech.State.Error:
            self._engine_error(None, self._engine.errorString())
        elif state == QTextToSpeech.State.Speaking:
            if self.status == 'playing':
                self._seen_speaking = True
        elif state == QTextToSpeech.State.Paused:
            if self.status == 'playing':
                self._native_paused = True
                self._status('paused')
        elif state == QTextToSpeech.State.Ready and self.status == 'playing' and self._seen_speaking:
            self._seen_speaking = False
            if self.is_preview:
                self._finish_preview()
                return
            self.cursor = self._chunk_end
            self.positionChanged.emit(self.cursor)
            generation = self._generation
            QTimer.singleShot(0, lambda: self._speak_next(generation))

    def _saying_word(self, word, utterance_id, start, length):
        if (self.status != 'playing' or self.is_preview or not self._chunk_text
                or not self._seen_speaking or self._engine.state() != QTextToSpeech.State.Speaking):
            return
        if int(start) < 0 or int(length) <= 0 or int(start) >= self._word_offsets[-1]:
            return
        # Qt reports UTF-16 code units; the reader's persisted positions are Python indices.
        index = max(0, bisect_right(self._word_offsets, int(start)) - 1)
        value = min(self._chunk_end, self._chunk_start + index)
        if value > self.cursor:
            self.cursor = value
            self.positionChanged.emit(value)

    def pause(self):
        if self.status != 'playing':
            return
        if self.is_preview:
            self._status('paused')
            self._stop_transport()
            self._finish_preview()
            return
        self._status('paused')
        capabilities = self._engine.engineCapabilities()
        if capabilities & QTextToSpeech.Capability.PauseResume and self._seen_speaking:
            self._native_paused = True
            self._engine.pause(QTextToSpeech.BoundaryHint.Immediate)
        else:
            self._stop_transport()

    def resume(self):
        if self.status != 'paused' or self._engine is None:
            return
        self.error = ''
        self._status('playing')
        if self._native_paused:
            self._native_paused = False
            self._engine.resume()
        else:
            self._speak_next(self._generation)

    def stop(self):
        if self._engine is None:
            return
        self._status('stopped')
        self._stop_transport()
        self.is_preview = False
        self._preview_return = None

    def set_rate(self, value):
        if self._engine is not None:
            self._engine.setRate(max(-5, min(5, int(value))) / 5)

    def set_volume(self, value):
        if self._engine is not None:
            self._engine.setVolume(max(0, min(100, int(value))) / 100)

    def set_voice(self, name):
        voice = next((voice for voice in self._voices if voice.name() == name), None)
        recovering = self.status == 'unavailable'
        if voice is None or self._engine is None or (self.voice_name() == name and not recovering):
            return
        if self.is_preview:
            self.pause()
        if self.status in ('playing', 'paused'):
            self._status('paused')
            self._stop_transport()
        elif recovering:
            self._stop_transport()
        self._engine.setVoice(voice)
        if recovering:
            if self._engine.state() == QTextToSpeech.State.Error:
                self._engine_error(None, self._engine.errorString())
            else:
                self.error = ''
                self._status('stopped')

    def preview(self):
        if self._engine is None:
            self.errorOccurred.emit(self.error or '本机没有可用的语音引擎。')
            return
        if self.is_preview:
            saved = self._preview_return
        else:
            saved = (self._text, self.cursor, self.status)
        self._status('stopped')
        self._stop_transport()
        self._preview_return = saved
        self.is_preview = True
        self.error = ''
        self._status('playing')
        self._seen_speaking = False
        self._engine.say(self.PREVIEW_TEXT)

    def _finish_preview(self):
        saved = self._preview_return
        self.is_preview = False
        self._preview_return = None
        if saved is not None:
            self._text, self.cursor, prior = saved
            self._status('paused' if prior in ('playing', 'paused') else prior)
        else:
            self._status('stopped')

    def _engine_error(self, reason=None, detail=''):
        # stateChanged(Error) and errorOccurred can both describe the same failure.
        detail = str(detail or (self._engine.errorString() if self._engine is not None else '')).strip()
        message = ('语音播放失败' + ('：' + detail if detail else '。')
                   + ' 请重新选择声音；若仍不可用，请退出并重新打开读书器。')
        if self.status == 'unavailable' and self.error == message:
            return
        self._invalidate()
        self.is_preview = False
        self._preview_return = None
        self.error = message
        self._status('unavailable')
        self.errorOccurred.emit(message)
