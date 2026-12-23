"""Compact local audiobook controls for the transparent reader."""
from __future__ import annotations

from PySide6.QtCore import Qt, QLocale
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel,
    QPushButton, QSlider, QVBoxLayout,
)


class AudioDialog(QDialog):
    def __init__(self, reader):
        super().__init__(reader, Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint)
        self.reader = reader
        self.speech = reader.get_speech()
        self.setWindowTitle('隐读 · 听书')
        self.setMinimumWidth(390)
        self.setStyleSheet('''
            QDialog { background: #f5f7f3; color: #253a34; }
            QLabel { color: #45534c; }
            QComboBox { background: white; border: 1px solid #d9e1d9;
                border-radius: 6px; padding: 5px; min-height: 22px; }
            QPushButton { background: #e5ece4; border: 0; border-radius: 6px;
                padding: 9px 12px; }
            QPushButton:hover { background: #d5e1d5; }
            QPushButton:disabled { color: #a7b0a7; background: #ebeeea; }
            QSlider::groove:horizontal { background: #dce4da; height: 4px; border-radius: 2px; }
            QSlider::handle:horizontal { background: #557263; width: 14px;
                margin: -5px 0; border-radius: 7px; }
        ''')
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(12)
        title = QLabel('把故事，听进耳朵里')
        title.setStyleSheet('font-size: 20px; font-weight: 600; color: #2f4c40;')
        layout.addWidget(title)
        subtitle = QLabel('本机语音朗读 · 从当前阅读位置开始')
        subtitle.setStyleSheet('color: #7d887f;')
        layout.addWidget(subtitle)

        self.status_label = QLabel()
        self.status_label.setObjectName('speech_status')
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet('color: #41635b; padding: 4px 0;')
        layout.addWidget(self.status_label)

        actions = QHBoxLayout()
        self.play_button = QPushButton('开始听书')
        self.play_button.setObjectName('speech_play_pause')
        self.play_button.setStyleSheet('background: #41635b; color: white;')
        self.play_button.clicked.connect(lambda: self.reader.toggle_speech())
        self.stop_button = QPushButton('停止')
        self.stop_button.setObjectName('speech_stop')
        self.stop_button.clicked.connect(lambda: self.reader.stop_speech())
        actions.addWidget(self.play_button, 2)
        actions.addWidget(self.stop_button, 1)
        layout.addLayout(actions)

        form = QFormLayout()
        form.setVerticalSpacing(15)
        self.voice_combo = QComboBox()
        self.voice_combo.setObjectName('speech_voice')
        self.voice_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.voice_combo.setMinimumContentsLength(20)
        voices = self.speech.voices()
        for name, locale_name in voices:
            locale = QLocale(locale_name)
            language = locale.nativeLanguageName() or locale_name
            if locale_name.lower().startswith('zh'):
                language = '中文'
            self.voice_combo.addItem(f'{name} · {language}', name)
        if not voices:
            self.voice_combo.addItem('本机没有可用声音', '')
        current_voice = self.speech.voice_name()
        current_index = self.voice_combo.findData(current_voice)
        if current_index >= 0:
            self.voice_combo.setCurrentIndex(current_index)
        self.voice_combo.currentIndexChanged.connect(self.change_voice)
        form.addRow('朗读声音', self.voice_combo)

        self.rate_slider = QSlider(Qt.Orientation.Horizontal)
        self.rate_slider.setObjectName('speech_rate')
        self.rate_slider.setRange(-5, 5)
        self.rate_slider.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.rate_slider.setTickInterval(1)
        self.rate_slider.setValue(reader.cfg.get('speech_rate', 0))
        self.rate_label = QLabel()
        self.rate_label.setFixedWidth(80)
        rate_row = QHBoxLayout()
        rate_row.addWidget(self.rate_slider, 1)
        rate_row.addWidget(self.rate_label)
        self.rate_slider.valueChanged.connect(self.change_rate)
        form.addRow('朗读语速', rate_row)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal)
        self.volume_slider.setObjectName('speech_volume')
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(reader.cfg.get('speech_volume', 70))
        self.volume_label = QLabel()
        self.volume_label.setFixedWidth(80)
        volume_row = QHBoxLayout()
        volume_row.addWidget(self.volume_slider, 1)
        volume_row.addWidget(self.volume_label)
        self.volume_slider.valueChanged.connect(self.change_volume)
        form.addRow('朗读音量', volume_row)

        self.preview_button = QPushButton('试听声音')
        self.preview_button.setObjectName('speech_preview')
        self.preview_button.clicked.connect(self.preview_voice)
        form.addRow('', self.preview_button)
        layout.addLayout(form)

        self.continue_checkbox = QCheckBox('隐藏阅读窗口后继续听书')
        self.continue_checkbox.setObjectName('speech_continue_hidden')
        self.continue_checkbox.setChecked(reader.cfg.get('speech_continue_hidden', True))
        self.continue_checkbox.toggled.connect(self.change_continue)
        layout.addWidget(self.continue_checkbox)

        self.output_label = QLabel('音频输出：系统默认设备。连接耳机后，声音跟随电脑当前的音频输出。')
        self.output_label.setObjectName('speech_output')
        self.output_label.setWordWrap(True)
        self.output_label.setStyleSheet('color: #79877b; font-size: 11px;')
        layout.addWidget(self.output_label)
        instructions = QLabel('自动接着往后朗读；手动翻页后从新位置开始。\nF8 播放 / 暂停　·　F9 停止　·　Esc 隐藏窗口')
        instructions.setWordWrap(True)
        instructions.setStyleSheet('color: #79877b; font-size: 11px;')
        layout.addWidget(instructions)

        self.error_label = QLabel()
        self.error_label.setObjectName('speech_error')
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet('color: #a54d36; font-size: 11px;')
        layout.addWidget(self.error_label)
        done = QPushButton('完成')
        done.clicked.connect(self.close)
        layout.addWidget(done)

        self.speech.statusChanged.connect(lambda *_: self.refresh())
        self.speech.errorOccurred.connect(lambda *_: self.refresh())
        self.refresh()

    def change_voice(self, index):
        name = self.voice_combo.itemData(index)
        if name:
            self.reader.cfg['speech_voice'] = name
            self.speech.set_voice(name)
            self.reader.schedule_save()
            self.refresh()

    def change_rate(self, value):
        self.reader.cfg['speech_rate'] = value
        self.speech.set_rate(value)
        self.reader.schedule_save()
        self.refresh()

    def change_volume(self, value):
        self.reader.cfg['speech_volume'] = value
        self.speech.set_volume(value)
        self.reader.schedule_save()
        self.refresh()

    def change_continue(self, checked):
        self.reader.cfg['speech_continue_hidden'] = checked
        self.reader.schedule_save()

    def preview_voice(self):
        self.speech.preview()
        self.refresh()

    def set_output_description(self, description):
        self.output_label.setText(f'音频输出：{description}。声音跟随系统默认音频输出。')

    def refresh(self):
        status = self.speech.status
        previewing = bool(getattr(self.speech, 'is_preview', False))
        descriptions = {
            'stopped': '准备就绪，点击“开始听书”即可朗读。',
            'playing': '正在试听声音…' if previewing else '正在朗读，故事会自动继续。',
            'paused': '已暂停，点击“继续听书”从暂停处继续。',
            'finished': '已读到结尾，可翻页选择新的阅读位置。',
            'unavailable': '本机语音暂不可用。',
        }
        self.status_label.setText(descriptions.get(status, '准备听书'))
        self.play_button.setText('停止试听' if previewing else '暂停听书' if status == 'playing' else
                                 '继续听书' if status == 'paused' else '开始听书')
        has_voice = bool(self.voice_combo.currentData())
        available = status != 'unavailable' and has_voice
        self.play_button.setEnabled(available)
        self.preview_button.setEnabled(available)
        self.voice_combo.setEnabled(has_voice)
        self.stop_button.setEnabled(status in ('playing', 'paused'))
        self.rate_label.setText('正常' if self.rate_slider.value() == 0 else
                                f"{'慢' if self.rate_slider.value() < 0 else '快'} {abs(self.rate_slider.value())} 档")
        volume = self.volume_slider.value()
        self.volume_label.setText('0%（静音）' if volume == 0 else f'{volume}%')
        error = self.speech.error or ('' if has_voice else '未找到系统声音。请先在 Windows 中安装中文语音包。')
        self.error_label.setText(error)
        self.error_label.setVisible(bool(error))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.reader.hide_reader()
            event.accept()
        elif event.key() == Qt.Key.Key_F8:
            self.reader.toggle_speech()
            event.accept()
        elif event.key() == Qt.Key.Key_F9:
            self.reader.stop_speech()
            event.accept()
        else:
            super().keyPressEvent(event)
