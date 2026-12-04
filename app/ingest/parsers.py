"""Extract page-addressable text and tables from supported documents."""

import io
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import BadZipFile, ZipFile

if TYPE_CHECKING:
    import pymupdf

ALLOWED = {".pdf", ".docx", ".txt", ".md"}
SCANNED = "Looks like a scanned PDF; OCR is disabled in the playground."
NUMBERED = re.compile(r"^(\d+(?:\.\d+)*)(?:[.)])?\s+\S")
MARKDOWN_HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*$")


class ParseError(ValueError):
    """A parsing failure whose message can be shown to the uploader."""


@dataclass(frozen=True)
class Block:
    """Text, a heading, or a Markdown table on one page."""

    text: str
    level: int = 0
    table: bool = False


@dataclass(frozen=True)
class Page:
    """One numbered page and its ordered content."""

    number: int
    blocks: list[Block]


def validate_type(name: str, data: bytes) -> str:
    """Check the extension and the format signature before queueing."""
    suffix = Path(name).suffix.lower()
    if suffix not in ALLOWED:
        raise ParseError("Choose a PDF, DOCX, TXT, or Markdown file.")
    if suffix == ".pdf":
        if re.match(rb"%PDF-\d\.\d", data) is None:
            raise ParseError("This file does not have a valid PDF signature.")
    elif suffix == ".docx":
        if not data.startswith(b"PK\x03\x04"):
            raise ParseError("This file does not have a valid DOCX signature.")
        try:
            with ZipFile(io.BytesIO(data)) as archive:
                entries = archive.infolist()
                if len(entries) > 5000 or sum(item.file_size for item in entries) > 100 * 1024**2:
                    raise ParseError("The expanded DOCX is too large.")
                required = {"[Content_Types].xml", "word/document.xml"}
                if required - set(archive.namelist()) or any(e.flag_bits & 1 for e in entries):
                    raise ParseError("This file is not a readable DOCX document.")
        except BadZipFile as exc:
            raise ParseError("This file is not a readable DOCX document.") from exc
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ParseError("Text files must use UTF-8 encoding.") from exc
        if not data or any(ord(char) < 32 and char not in "\t\n\r\f" for char in text):
            raise ParseError("This file is empty or contains binary data.")
    return suffix


def markdown_table(rows: list[list[str | None]]) -> str:
    """Render a rectangular grid in GitHub-flavored Markdown."""
    width = max(map(len, rows), default=0)
    if not width:
        return ""

    def line(row: list[str | None]) -> str:
        cells = [" ".join((cell or "").split()).replace("|", r"\|") for cell in row]
        return "| " + " | ".join(cells + [""] * (width - len(cells))) + " |"

    return "\n".join([line(rows[0]), line(["---"] * width), *map(line, rows[1:])])


def _numbered_level(text: str) -> int:
    match = NUMBERED.match(text)
    return min(6, match[1].count(".") + 1) if match and len(text) <= 110 else 0


def _pdf_ocr(page: "pymupdf.Page") -> str:
    try:
        import pymupdf
        import pytesseract
        from PIL import Image

        pixmap = page.get_pixmap(dpi=180, colorspace=pymupdf.csRGB)
        image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
        return pytesseract.image_to_string(image, lang="eng", timeout=20).strip()
    except Exception as exc:
        raise ParseError("OCR failed. Check that English Tesseract is installed.") from exc


def _pdf(data: bytes, max_pages: int, ocr: bool) -> list[Page]:
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass or doc.is_encrypted:
            raise ParseError("Encrypted PDFs are not supported. Upload an unlocked copy.")
        if len(doc) > max_pages:
            raise ParseError(f"Documents may have at most {max_pages} pages.")
        pages = []
        for page in doc:
            tables = page.find_tables().tables
            boxes = [pymupdf.Rect(table.bbox) for table in tables]
            items = []
            sizes: Counter[float] = Counter()
            for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                for line in block.get("lines", []):
                    spans = line["spans"]
                    bounds = pymupdf.Rect(line["bbox"])
                    if any(bounds.get_area() and (box & bounds).get_area() /
                           bounds.get_area() > 0.6 for box in boxes):
                        continue
                    text = "".join(span["text"] for span in spans).strip()
                    if text:
                        size = round(max(span["size"] for span in spans), 1)
                        sizes[size] += len(text)
                        items.append((bounds.y0, bounds.x0, text, size, False))
            body = sizes.most_common(1)[0][0] if sizes else 0
            for table in tables:
                text = markdown_table(table.extract())
                if text:
                    items.append((table.bbox[1], table.bbox[0], text, 0, True))
            blocks = []
            for _, _, text, size, table in sorted(items):
                level = 0 if table else _numbered_level(text)
                if not table and not level and size >= body * 1.2 and len(text) < 110:
                    level = 1 if size >= body * 1.45 else 2
                blocks.append(Block(text, level, table))
            if ocr and sum(c.isalnum() for block in blocks for c in block.text) < 12:
                recognized = _pdf_ocr(page)
                if recognized:
                    blocks = [Block(recognized)]
            pages.append(Page(page.number + 1, blocks))
        if sum(c.isalnum() for page in pages for block in page.blocks for c in block.text) < 12:
            raise ParseError("OCR found too little readable text." if ocr else SCANNED)
        return pages


def _docx(data: bytes, max_pages: int) -> list[Page]:
    from docx import Document
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(io.BytesIO(data))
    blocks: list[Block] = []
    pages: list[Page] = []

    def next_page() -> None:
        pages.append(Page(len(pages) + 1, blocks.copy()))
        blocks.clear()
        if len(pages) >= max_pages:
            raise ParseError(f"Documents may have at most {max_pages} pages.")

    for item in document.iter_inner_content():
        if isinstance(item, Table):
            table = markdown_table([[cell.text for cell in row.cells] for row in item.rows])
            if table:
                blocks.append(Block(table, table=True))
        elif isinstance(item, Paragraph):
            if (item.paragraph_format.page_break_before or
                    item.style.paragraph_format.page_break_before) and (blocks or pages):
                next_page()
            style = re.fullmatch(r"Heading (\d+)", item.style.name)
            parts = [""]
            for node in item._p.iter():
                if node.tag == qn("w:t"):
                    parts[-1] += node.text or ""
                elif node.tag == qn("w:tab"):
                    parts[-1] += "\t"
                elif node.tag == qn("w:br"):
                    if node.get(qn("w:type")) == "page":
                        parts.append("")
                    else:
                        parts[-1] += "\n"
                elif node.tag == qn("w:lastRenderedPageBreak") and parts[-1].strip():
                    parts.append("")
            for i, part in enumerate(parts):
                if i:
                    next_page()
                if text := part.strip():
                    blocks.append(Block(text, int(style[1]) if style else 0))
            section = item._p.find("./" + qn("w:pPr") + "/" + qn("w:sectPr"))
            if section is not None:
                kind = section.find(qn("w:type"))
                if kind is None or kind.get(qn("w:val")) in {"nextPage", "oddPage", "evenPage"}:
                    next_page()
    return [*pages, Page(len(pages) + 1, blocks)]


def _plain(data: bytes) -> list[Page]:
    pages = []
    for number, text in enumerate(data.decode("utf-8-sig").split("\f"), 1):
        blocks = []
        for line in text.splitlines():
            if heading := MARKDOWN_HEADING.match(line):
                blocks.append(Block(heading[2], len(heading[1])))
            else:
                blocks.append(Block(line, _numbered_level(line)))
        pages.append(Page(number, blocks))
    return pages


def parse_document(name: str, data: bytes, max_pages: int = 40, ocr: bool = False) -> list[Page]:
    """Validate and extract a supported document."""
    suffix = validate_type(name, data)
    try:
        if suffix == ".pdf":
            pages = _pdf(data, max_pages, ocr)
        elif suffix == ".docx":
            pages = _docx(data, max_pages)
        else:
            pages = _plain(data)
    except ParseError:
        raise
    except Exception as exc:
        raise ParseError("This document could not be read.") from exc
    if len(pages) > max_pages:
        raise ParseError(f"Documents may have at most {max_pages} pages.")
    if not any(block.text.strip() for page in pages for block in page.blocks):
        raise ParseError("This document contains no readable text.")
    return pages
