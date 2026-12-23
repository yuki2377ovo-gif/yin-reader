import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtGui import QFont, QGuiApplication

from pagination import Paginator


class PaginationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QGuiApplication.instance() or QGuiApplication([])
        cls.font = QFont("Microsoft YaHei", 13)

    def collect(self, text, width=120, height=100):
        paginator = Paginator(text, self.font, width, height)
        pages = []
        cursor = 0
        while cursor < len(text):
            page = paginator.page(cursor)
            self.assertGreater(page.end, cursor)
            self.assertLessEqual(page.end, len(text))
            pages.append(page)
            cursor = page.end
        self.assertEqual("".join(text[p.start:p.end] for p in pages), text)
        return paginator, pages

    def test_cjk_wraps_and_round_trips(self):
        text = "第一章 春日\n" + "今天风很轻，远处的山色渐渐明亮。" * 20 + "\n\n终章。"
        paginator, pages = self.collect(text)
        self.assertGreater(len(pages), 3)
        self.assertEqual(paginator.previous(0), 0)
        for index in range(1, len(pages)):
            self.assertEqual(paginator.previous(pages[index].start), pages[index - 1].start)

    def test_utf16_offsets_do_not_drop_or_duplicate_emoji(self):
        text = "天地😀玄黄𠀀宇宙🌙洪荒。" * 45
        _, pages = self.collect(text, width=95, height=85)
        painted = "".join(value for page in pages for value, _ in page.lines)
        self.assertEqual(painted, text)

    def test_whitespace_blank_lines_and_long_words(self):
        text = "  hello   world  \n\n\n" + "a" * 150 + "\n最后一行  "
        _, pages = self.collect(text)
        painted = "".join(value for page in pages for value, _ in page.lines)
        self.assertEqual(painted, text.replace("\n", ""))

    def test_tiny_viewport_always_makes_progress(self):
        self.collect("😀\n中\n\nword", width=1, height=1)

    def test_empty_and_end_of_book(self):
        paginator = Paginator("", self.font, 100, 100)
        self.assertEqual(paginator.page(0).lines, [])
        self.assertEqual(paginator.page(90).end, 0)
        paginator = Paginator("end", self.font, 100, 100)
        self.assertEqual(paginator.page(3).lines, [])

    def test_arbitrary_restored_anchor_has_previous_page(self):
        text = "山河湖海，风雨星辰。" * 200
        restored = Paginator(text, self.font, 130, 110)
        start = 619
        previous = restored.previous(start)
        self.assertLess(previous, start)
        self.assertEqual(restored.page(previous).end, start)

    def test_previous_after_late_restore_only_caches_one_preceding_page(self):
        text = "山河湖海，风雨星辰。" * 100000
        restored = Paginator(text, self.font, 130, 110)
        start = 800000
        previous = restored.previous(start)
        self.assertEqual(restored.page(previous).end, start)
        self.assertEqual(len(restored._pages), 1)
        self.assertGreater(previous, start - 1000)

    def test_repeated_previous_reaches_start_without_gaps(self):
        text = "河流😀穿过山谷。\r\n\r\n" * 50
        restored = Paginator(text, self.font, 130, 110)
        cursor = 397
        ranges = []
        while cursor:
            previous = restored.previous(cursor)
            page = restored.page(previous)
            self.assertEqual(page.end, cursor)
            self.assertLess(previous, cursor)
            ranges.append(text[previous:cursor])
            cursor = previous
        self.assertEqual("".join(reversed(ranges)), text[:397])

    def test_huge_single_paragraph_is_not_truncated(self):
        text = "一二三四五六七八九十" * 1000
        _, pages = self.collect(text, width=900, height=800)
        self.assertEqual("".join(v for p in pages for v, _ in p.lines), text)

    def test_rows_fit_viewport_except_minimum_single_line(self):
        paginator, pages = self.collect("测试每行的高度。" * 100, height=100)
        from PySide6.QtGui import QFontMetricsF
        text_height = QFontMetricsF(self.font).height()
        for page in pages:
            self.assertLessEqual(page.lines[-1][1] + text_height, 100.01)


if __name__ == "__main__":
    unittest.main()
