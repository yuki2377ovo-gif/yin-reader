from pathlib import Path
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from book_import import ImportFailure, load_book


class BookImportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def test_text_encodings_and_newlines(self):
        expected = "第一章\n\n窗外的雨停了。\n下一行。"
        for encoding in ("utf-8-sig", "utf-16", "utf-16-le", "gb18030"):
            with self.subTest(encoding=encoding):
                path = self.root / "故事.txt"
                path.write_bytes(("第一章\r\n\r\n窗外的雨停了。\r\n下一行。" ).encode(encoding))
                book = load_book(path)
                self.assertEqual(book.title, "故事")
                self.assertEqual(book.text, expected)
                self.assertEqual(book.path, str(path.resolve()))

    def test_epub_spine_order_escaping_and_hidden_content(self):
        path = self.root / "book.epub"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
            archive.writestr("OPS/book.opf", '''<package xmlns="http://www.idpf.org/2007/opf"><metadata><title xmlns="http://purl.org/dc/elements/1.1/">雨夜</title></metadata><manifest><item id="b" href="chapter%202.xhtml#start" media-type="application/xhtml+xml"/><item id="a" href="first.xhtml" media-type="application/xhtml+xml"/></manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>''')
            archive.writestr("OPS/chapter 2.xhtml", '<html><body><h2>第二章</h2><p>终于到了。</p></body></html>')
            archive.writestr("OPS/first.xhtml", '<html><head><title>不要显示</title><style>CSS秘密</style></head><body><h1>第一章</h1><p>你好<em>世界</em> &amp; 月亮。<br/>下一行</p><script>脚本秘密</script></body></html>')
        book = load_book(path)
        self.assertEqual(book.title, "雨夜")
        self.assertLess(book.text.index("第一章"), book.text.index("第二章"))
        self.assertIn("你好世界 & 月亮。\n下一行", book.text)
        self.assertNotIn("秘密", book.text)
        self.assertNotIn("不要显示", book.text)

    def test_docx_preserves_paragraphs_linebreaks_and_tables(self):
        path = self.root / "book.docx"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("word/document.xml", '''<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>第一段</w:t><w:br/><w:t>下一行</w:t></w:r></w:p><w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格正文</w:t></w:r></w:p></w:tc></w:tr></w:tbl><w:p><w:r><w:t>最后一段</w:t></w:r></w:p></w:body></w:document>''')
        self.assertEqual(load_book(path).text, "第一段\n下一行\n\n表格正文\n\n最后一段")

    def test_missing_empty_unknown_and_corrupt_file_messages(self):
        with self.assertRaisesRegex(ImportFailure, "找不到"):
            load_book(self.root / "missing.txt")
        path = self.root / "empty.txt"
        path.write_text(" \n\n", encoding="utf-8")
        with self.assertRaisesRegex(ImportFailure, "没有可读取"):
            load_book(path)
        path = self.root / "book.exe"
        path.write_bytes(b"not an ebook")
        with self.assertRaisesRegex(ImportFailure, "暂不支持"):
            load_book(path)
        path = self.root / "broken.epub"
        path.write_bytes(b"broken")
        with self.assertRaisesRegex(ImportFailure, "不是有效"):
            load_book(path)

    def test_epub_missing_chapter_is_error(self):
        path = self.root / "missing.epub"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("META-INF/container.xml", '<container><rootfile full-path="book.opf"/></container>')
            archive.writestr("book.opf", '<package><manifest><item id="a" href="missing.xhtml"/></manifest><spine><itemref idref="a"/></spine></package>')
        with self.assertRaisesRegex(ImportFailure, "缺少某个章节"):
            load_book(path)

    def test_pdf_extracts_actual_text_and_metadata(self):
        from pypdf import PdfWriter
        from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

        path = self.root / "readable.pdf"
        writer = PdfWriter()
        page = writer.add_blank_page(width=300, height=300)
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})
        })
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 20 250 Td (Hello from the reader.) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(stream)
        writer.add_metadata({"/Title": "PDF demo"})
        writer.write(path)
        book = load_book(path)
        self.assertEqual(book.title, "PDF demo")
        self.assertEqual(book.text, "Hello from the reader.")

    def test_blank_pdf_has_scan_guidance(self):
        from pypdf import PdfWriter

        path = self.root / "blank.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        writer.write(path)
        with self.assertRaisesRegex(ImportFailure, "扫描图片.*文字识别"):
            load_book(path)

    def test_password_protected_pdf_has_password_guidance(self):
        from pypdf import PdfWriter

        path = self.root / "locked.pdf"
        writer = PdfWriter()
        writer.add_blank_page(width=300, height=300)
        writer.encrypt("secret-password")
        writer.write(path)
        with self.assertRaisesRegex(ImportFailure, "有打开密码"):
            load_book(path)


if __name__ == "__main__":
    unittest.main()
