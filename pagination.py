"""Lazy, character-anchored pagination for the transparent reader."""

from __future__ import annotations

from bisect import bisect_left
from collections import deque
from dataclasses import dataclass
from math import floor

from PySide6.QtGui import QFont, QFontMetricsF, QTextLayout, QTextOption


@dataclass(frozen=True)
class Page:
    start: int
    end: int
    lines: list[tuple[str, float]]


class Paginator:
    """Lay out only the requested page and remember visited page boundaries.

    Source offsets are Python character offsets. Newlines and trailing spaces
    are consumed with their visual line, so turning pages never skips words.
    """

    CHUNK_SIZE = 8192

    def __init__(
        self,
        text: str,
        font: QFont,
        width: int,
        height: int,
        line_spacing: float = 1.65,
    ):
        self.text = text
        self.font = QFont(font)
        self.width = max(1, int(width))
        self.height = max(1, int(height))
        self.line_spacing = max(1.0, float(line_spacing))
        metrics = QFontMetricsF(self.font)
        self.line_height = max(1.0, metrics.height() * self.line_spacing)
        self.rows = max(
            1, 1 + floor((self.height - metrics.height()) / self.line_height)
        )
        self._pages: dict[int, Page] = {}
        self._previous: dict[int, int] = {}
        self._line_starts: dict[int, list[int]] = {}

    @staticmethod
    def _utf16_offsets(text: str) -> list[int] | None:
        """QTextLine uses UTF-16 units; Python uses Unicode code points."""
        if not any(ord(char) > 0xFFFF for char in text):
            return None
        offsets = [0]
        for char in text:
            offsets.append(offsets[-1] + (2 if ord(char) > 0xFFFF else 1))
        return offsets

    def page(self, start: int) -> Page:
        start = max(0, min(len(self.text), int(start)))
        if start in self._pages:
            page = self._pages[start]
            if page.end > page.start:
                self._previous[page.end] = page.start
            return page
        cursor = start
        lines: list[tuple[str, float]] = []
        line_starts: list[int] = []
        while cursor < len(self.text) and len(lines) < self.rows:
            newline = self.text.find("\n", cursor)
            paragraph_end = len(self.text) if newline < 0 else newline
            if cursor == paragraph_end:
                line_starts.append(cursor)
                lines.append(("", len(lines) * self.line_height))
                cursor += 1
                continue

            chunk_end = min(paragraph_end, cursor + self.CHUNK_SIZE)
            chunk = self.text[cursor:chunk_end]
            utf16_offsets = self._utf16_offsets(chunk)
            layout = QTextLayout(chunk, self.font)
            option = QTextOption()
            option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            layout.setTextOption(option)
            layout.beginLayout()
            consumed = 0
            while len(lines) < self.rows:
                line = layout.createLine()
                if not line.isValid():
                    break
                line.setLineWidth(self.width)
                utf16_end = line.textStart() + line.textLength()
                line_end = (
                    utf16_end
                    if utf16_offsets is None
                    else bisect_left(utf16_offsets, utf16_end)
                )
                # A minimum-size viewport must still advance at least one
                # complete Unicode character, even for a very wide glyph.
                line_end = min(len(chunk), max(consumed + 1, line_end))
                value = chunk[consumed:line_end]
                line_starts.append(cursor + consumed)
                lines.append((value.rstrip("\r"), len(lines) * self.line_height))
                consumed = line_end
                if consumed >= len(chunk):
                    break
            layout.endLayout()
            if consumed == 0:
                # Defensive fallback for an unusual font/layout engine failure.
                consumed = 1
                line_starts.append(cursor)
                lines.append((chunk[0], len(lines) * self.line_height))
            cursor += consumed
            if cursor == paragraph_end and newline >= 0:
                cursor += 1
        result = Page(start, cursor, lines)
        self._pages[start] = result
        self._line_starts[start] = line_starts
        if result.end > start:
            self._previous[result.end] = start
        return result

    def previous(self, start: int) -> int:
        start = max(0, min(len(self.text), int(start)))
        if start <= 0:
            return 0
        if start in self._previous:
            return self._previous[start]
        # A restored or resized anchor may be millions of characters into the
        # book. Lay out a bounded preceding excerpt rather than the book prefix.
        # Its last page ends exactly at the anchor, preserving a seamless
        # previous/next round trip even if that anchor is mid-paragraph.
        window = self.CHUNK_SIZE
        while True:
            lower = max(0, start - window)
            preceding = Paginator(
                self.text[lower:start], self.font, self.width, self.height,
                self.line_spacing,
            )
            tail: deque[tuple[int, str]] = deque(maxlen=self.rows)
            line_count = 0
            cursor = 0
            while cursor < len(preceding.text):
                current = preceding.page(cursor)
                for offset, (value, _) in zip(
                    preceding._line_starts[current.start], current.lines
                ):
                    tail.append((lower + offset, value))
                    line_count += 1
                if current.end <= cursor:
                    break
                cursor = current.end
            if lower == 0 or line_count >= self.rows:
                break
            window *= 2
        previous = tail[0][0] if tail else 0
        result = Page(
            previous, start,
            [(value, index * self.line_height) for index, (_, value) in enumerate(tail)],
        )
        self._pages[previous] = result
        self._line_starts[previous] = [offset for offset, _ in tail]
        self._previous[start] = previous
        return previous
