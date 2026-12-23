"""Live appearance and size examples for the reader's settings."""
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen, QPainterPath
from PySide6.QtWidgets import QWidget, QLabel, QVBoxLayout, QComboBox, QApplication

from pagination import Paginator


SAMPLE_TEXT = ('雨停以后，巷子里渐渐安静下来。\n\n'
               '她把书翻到下一页，窗外的风轻轻拂过树梢。那封等了很久的信，终于在今天寄到了。\n\n'
               '“不着急，”她想，“故事才刚刚开始。”')


class TextSample(QWidget):
    def __init__(self, reader, parent=None):
        super().__init__(parent)
        self.reader = reader
        self.dark = False
        self.setMinimumSize(250, 260)
        self.setAccessibleName('实时阅读示例')
        self.setAccessibleDescription('文字按实际字体、字号、行距、颜色和透明度显示；棋盘格表示后方桌面。')

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        frame = QRectF(0.5, 0.5, self.width()-1, self.height()-1)
        clip = QPainterPath()
        clip.addRoundedRect(frame, 9, 9)
        painter.setClipPath(clip)
        colors = ('#303940', '#39434a') if self.dark else ('#ffffff', '#e8edeb')
        for y in range(0, self.height(), 14):
            for x in range(0, self.width(), 14):
                painter.fillRect(x, y, 14, 14, QColor(colors[(x//14 + y//14) % 2]))
        background = QColor(self.reader.cfg['bg_color'])
        background.setAlpha(round(self.reader.cfg['bg_opacity'] * 2.55))
        painter.fillRect(self.rect(), background)
        font = self.reader.reading_font()
        painter.setFont(font)
        text_color = QColor(self.reader.cfg['color'])
        text_color.setAlpha(round(self.reader.cfg['text_opacity'] * 2.55))
        painter.setPen(text_color)
        margin = 18
        painter.setClipRect(QRectF(margin, margin, self.width()-2*margin, self.height()-2*margin))
        page = Paginator(SAMPLE_TEXT, font, self.width()-2*margin, self.height()-2*margin,
                         self.reader.cfg['line_spacing']/100).page(0)
        ascent = QFontMetricsF(font).ascent()
        for text, top in page.lines:
            painter.drawText(QPointF(margin, round(margin+top+ascent)), text)
        painter.setClipping(False)
        painter.setPen(QPen(QColor('#cdd9d2'), 1))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(frame, 9, 9)


class WindowSample(QWidget):
    def __init__(self, reader, parent=None):
        super().__init__(parent)
        self.reader = reader
        self.setFixedHeight(112)
        self.setMinimumWidth(250)
        self.setAccessibleName('窗口比例与大小示意')

    def window_rect(self):
        screen = QApplication.screenAt(self.reader.frameGeometry().center()) or QApplication.primaryScreen()
        available = screen.availableGeometry()
        area = QRectF(12, 8, self.width()-24, self.height()-16)
        scale = min(area.width()/available.width(), area.height()/available.height())
        desktop = QRectF(0, 0, available.width()*scale, available.height()*scale)
        desktop.moveCenter(area.center())
        window = QRectF(0, 0, self.reader.width()*scale, self.reader.height()*scale)
        window.moveBottomRight(desktop.bottomRight()-QPointF(8, 8))
        return desktop, window

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), QColor('#edf1ec'))
        desktop, window = self.window_rect()
        painter.setPen(QPen(QColor('#cdd9d0'), 1))
        painter.setBrush(QColor('#ffffff'))
        painter.drawRoundedRect(desktop, 4, 4)
        painter.setPen(QPen(QColor('#e0e6e1'), 3))
        for row in range(4):
            y = desktop.top()+16+row*13
            if y < desktop.bottom()-6:
                painter.drawLine(QPointF(desktop.left()+12, y), QPointF(desktop.right()-14, y))
        painter.setPen(QPen(QColor('#41635b'), 1.5))
        painter.setBrush(QColor(92, 137, 113, 65))
        painter.drawRoundedRect(window, 2, 2)


class SettingsPreview(QWidget):
    def __init__(self, reader, parent=None):
        super().__init__(parent)
        self.reader = reader
        self.setMinimumWidth(270)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        title = QLabel('实时阅读示例')
        title.setStyleSheet('color: #355748; font-weight: 600; font-size: 14px;')
        layout.addWidget(title)
        self.backdrop = QComboBox()
        self.backdrop.setObjectName('preview_backdrop')
        self.backdrop.addItems(['浅色桌面', '深色桌面'])
        self.backdrop.setToolTip('切换示例底色，查看透明文字在不同桌面上的效果')
        layout.addWidget(self.backdrop)
        self.appearance = TextSample(reader, self)
        self.backdrop.currentIndexChanged.connect(self.change_backdrop)
        layout.addWidget(self.appearance, 1)
        note = QLabel('文字按实际字号显示，棋盘格代表后方桌面。\n背景 0% 时透明，100% 时完全遮住桌面。')
        note.setWordWrap(True)
        note.setStyleSheet('color: #79877b; font-size: 11px;')
        layout.addWidget(note)
        self.size_label = QLabel()
        self.size_label.setStyleSheet('color: #355748; font-weight: 600; margin-top: 6px;')
        layout.addWidget(self.size_label)
        self.shape = WindowSample(reader, self)
        layout.addWidget(self.shape)
        footer = QLabel('绿色小框为阅读窗口在屏幕中的大小示意。')
        footer.setWordWrap(True)
        footer.setStyleSheet('color: #79877b; font-size: 11px;')
        layout.addWidget(footer)
        self.refresh()

    def change_backdrop(self, index):
        self.appearance.dark = index == 1
        self.appearance.update()

    def refresh(self):
        self.size_label.setText(f"窗口示意　{self.reader.cfg['ratio']} · {self.reader.width()} × {self.reader.height()} px")
        self.shape.setAccessibleDescription(self.size_label.text())
        self.appearance.update()
        self.shape.update()
