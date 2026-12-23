"""Local-only text extraction for the floating reader."""

from __future__ import annotations

from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
import codecs
import posixpath
import re
from urllib.parse import unquote, urlsplit
import xml.etree.ElementTree as ET
import zipfile


MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_UNPACKED_BYTES = 128 * 1024 * 1024
MAX_TEXT_CHARS = 5_000_000
MAX_PDF_PAGES = 2000


class ImportFailure(Exception):
    """An import problem suitable for display directly to a user."""


@dataclass(frozen=True)
class Book:
    title: str
    text: str
    path: str


def _clean_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    text = "\n".join(line.rstrip() for line in text.split("\n"))
    return re.sub(r"\n{3,}", "\n\n", text).strip("\ufeff \t\n")


def _decode(data: bytes) -> str:
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        return data.decode("utf-32")
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if data.startswith(codecs.BOM_UTF8):
        return data.decode("utf-8-sig")
    sample = data[:4096]
    # ASCII mixed with CJK often exposes UTF-16 through alternating NUL bytes.
    if len(sample) >= 8 and sample.count(b"\0") / len(sample) > 0.12:
        even = sample[::2].count(b"\0")
        odd = sample[1::2].count(b"\0")
        encoding = "utf-16-le" if odd >= even else "utf-16-be"
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ImportFailure("无法识别文件编码，请另存为 UTF-8 文本后重新导入。")


class _ReadableHTML(HTMLParser):
    BLOCKS = {"p", "div", "section", "article", "blockquote", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6"}
    HIDDEN = {"script", "style", "head", "noscript"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self.HIDDEN:
            self.hidden += 1
        elif not self.hidden:
            if tag in self.BLOCKS:
                self.parts.append("\n\n")
            elif tag == "br":
                self.parts.append("\n")
            elif tag in {"td", "th"}:
                self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in self.HIDDEN:
            self.hidden = max(0, self.hidden - 1)
        elif not self.hidden and tag in self.BLOCKS:
            self.parts.append("\n\n")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data: str) -> None:
        if not self.hidden:
            self.parts.append(re.sub(r"\s+", " ", data))

    def text(self) -> str:
        return _clean_text("".join(self.parts))


def _open_archive(path: Path) -> zipfile.ZipFile:
    archive = zipfile.ZipFile(path)
    if sum(info.file_size for info in archive.infolist()) > MAX_UNPACKED_BYTES:
        archive.close()
        raise ImportFailure("文件解压后的内容过大，请拆分文件后再导入（最多 128 MB）。")
    return archive


def _zip_path(base: str, href: str) -> str:
    parsed = urlsplit(href)
    if parsed.scheme or parsed.netloc:
        raise ImportFailure("这本 EPUB 包含外部章节链接，无法作为本地文件读取。")
    result = posixpath.normpath(posixpath.join(base, unquote(parsed.path)))
    if result.startswith(("../", "/")) or result == "..":
        raise ImportFailure("EPUB 中的章节路径无效。")
    return result


def _read_epub(path: Path) -> tuple[str | None, str]:
    with _open_archive(path) as archive:
        try:
            container = ET.fromstring(archive.read("META-INF/container.xml"))
            package_path = next(
                node.attrib["full-path"] for node in container.iter()
                if node.tag.split("}")[-1] == "rootfile" and node.attrib.get("full-path")
            )
            package = ET.fromstring(archive.read(package_path))
        except (KeyError, StopIteration, ET.ParseError) as exc:
            raise ImportFailure("EPUB 目录损坏或缺少书籍内容，无法读取。") from exc
        title = next(
            ("".join(node.itertext()).strip() for node in package.iter()
             if node.tag.split("}")[-1] == "title" and "".join(node.itertext()).strip()),
            None,
        )
        manifest = {
            node.attrib.get("id"): node.attrib
            for node in package.iter() if node.tag.split("}")[-1] == "item"
        }
        sections: list[str] = []
        total = 0
        for node in package.iter():
            if node.tag.split("}")[-1] != "itemref" or node.attrib.get("linear") == "no":
                continue
            item = manifest.get(node.attrib.get("idref"))
            if not item or not item.get("href"):
                raise ImportFailure("EPUB 的章节索引不完整，无法读取。")
            media_type = item.get("media-type", "")
            if media_type not in {"application/xhtml+xml", "text/html", ""}:
                continue
            chapter_path = _zip_path(posixpath.dirname(package_path), item["href"])
            try:
                raw = archive.read(chapter_path)
            except KeyError as exc:
                raise ImportFailure("EPUB 缺少某个章节文件，无法完整读取。") from exc
            parser = _ReadableHTML()
            parser.feed(_decode(raw))
            parser.close()
            section = parser.text()
            total += len(section)
            if total > MAX_TEXT_CHARS:
                raise ImportFailure("书籍文字超过 500 万字，请拆分后导入。")
            if section:
                sections.append(section)
        return title, "\n\n".join(sections)


def _read_docx(path: Path) -> str:
    namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    with _open_archive(path) as archive:
        try:
            document = ET.fromstring(archive.read("word/document.xml"))
        except (KeyError, ET.ParseError) as exc:
            raise ImportFailure("Word 文档损坏或不包含可读取的正文。") from exc
        paragraphs = []
        for paragraph in document.iter(namespace + "p"):
            parts = []
            for node in paragraph.iter():
                if node.tag == namespace + "t":
                    parts.append(node.text or "")
                elif node.tag in {namespace + "br", namespace + "cr"}:
                    parts.append("\n")
                elif node.tag == namespace + "tab":
                    parts.append("\t")
            paragraphs.append("".join(parts))
        return "\n\n".join(paragraphs)


def _read_pdf(path: Path) -> tuple[str | None, str]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ImportFailure("当前版本未安装 PDF 读取组件，请使用完整版或先转为 TXT。") from exc
    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ImportFailure("这份 PDF 有打开密码，请先解除密码后再导入。")
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ImportFailure("PDF 超过 2000 页，请拆分后再导入。")
        paragraphs = []
        total = 0
        for page in reader.pages:
            text = page.extract_text() or ""
            total += len(text)
            if total > MAX_TEXT_CHARS:
                raise ImportFailure("书籍文字超过 500 万字，请拆分后导入。")
            paragraphs.append(text)
        content = "\n\n".join(paragraphs)
        if not content.strip():
            raise ImportFailure("这份 PDF 没有可提取的文字，可能是扫描图片。请先做文字识别后再导入。")
        title = str(reader.metadata.title).strip() if reader.metadata and reader.metadata.title else None
        return title, content
    except ImportFailure:
        raise
    except Exception as exc:
        raise ImportFailure("PDF 读取失败，文件可能损坏、加密或使用了不支持的字体。") from exc


def load_book(path: str | Path) -> Book:
    """Read a supported book locally; never follows links or modifies its file."""
    file_path = Path(path).expanduser().resolve()
    try:
        if not file_path.is_file():
            raise ImportFailure("找不到这本书，请确认文件仍在原来的位置。")
        if file_path.stat().st_size > MAX_FILE_BYTES:
            raise ImportFailure("文件超过 64 MB，请拆分或转换为较小的文本文件后导入。")
        suffix = file_path.suffix.lower()
        title = None
        if suffix in {".txt", ".md", ".markdown"}:
            content = _decode(file_path.read_bytes())
        elif suffix == ".epub":
            title, content = _read_epub(file_path)
        elif suffix == ".docx":
            content = _read_docx(file_path)
        elif suffix == ".pdf":
            title, content = _read_pdf(file_path)
        else:
            raise ImportFailure("暂不支持这个格式。请选择 TXT、MD、EPUB、DOCX 或文字版 PDF 文件。")
        content = _clean_text(content)
        if not content:
            raise ImportFailure("文件中没有可读取的文字。")
        if len(content) > MAX_TEXT_CHARS:
            raise ImportFailure("书籍文字超过 500 万字，请拆分后导入。")
        return Book(title=title or file_path.stem, text=content, path=str(file_path))
    except ImportFailure:
        raise
    except UnicodeDecodeError as exc:
        raise ImportFailure("文件编码不完整或已损坏，请另存为 UTF-8 后重试。") from exc
    except zipfile.BadZipFile as exc:
        raise ImportFailure("文件不是有效的电子书或 Word 文档，可能已经损坏。") from exc
    except (OSError, PermissionError) as exc:
        raise ImportFailure("无法打开文件，请检查文件权限，或将文件复制到本地后重试。") from exc
    except (ET.ParseError, RuntimeError, ValueError) as exc:
        raise ImportFailure("文件内容损坏或使用了不支持的加密格式，无法读取。") from exc
