import io

import pymupdf
import pytest
from docx import Document
from docx.enum.text import WD_BREAK

from app.ingest.chunker import chunk_document, token_estimate
from app.ingest.parsers import SCANNED, ParseError, parse_document


def test_pdf_table_page_and_section():
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text((50, 40), "4 Data retention", fontsize=20)
        for x in (50, 155, 265):
            page.draw_line((x, 60), (x, 120))
        for y in (60, 90, 120):
            page.draw_line((50, y), (265, y))
        for x, y, text in [(60, 80, "Record"), (160, 80, "Retention"),
                           (60, 110, "Audit log"), (160, 110, "90 days")]:
            page.insert_text((x, y), text)
        doc = pdf.tobytes()
    chunks = chunk_document("policy.pdf", parse_document("policy.pdf", doc))
    table = next(chunk for chunk in chunks if "| --- | --- |" in chunk.text)
    assert table.page == 1
    assert table.section_path == "4 Data retention"
    assert "| Audit log | 90 days |" in table.text
    assert sum("Audit log" in chunk.text for chunk in chunks) == 1


def test_docx_headings_and_page_break():
    document = Document()
    document.add_heading("Security", level=1)
    document.add_heading("Access", level=2)
    paragraph = document.add_paragraph("First rule.")
    paragraph.add_run().add_break(WD_BREAK.PAGE)
    paragraph.add_run("Second rule.")
    stream = io.BytesIO()
    document.save(stream)
    chunks = chunk_document("policy.docx", parse_document("policy.docx", stream.getvalue()))
    assert next(c for c in chunks if "First rule." in c.text).page == 1
    assert chunks[-1].page == 2
    assert chunks[-1].section_path == "Security > Access"


def test_scanned_encrypted_and_page_limits():
    with pymupdf.open() as pdf:
        pdf.new_page()
        with pytest.raises(ParseError, match="scanned PDF") as scanned:
            parse_document("policy.pdf", pdf.tobytes())
        assert str(scanned.value) == SCANNED
        encrypted = pdf.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret")
        with pytest.raises(ParseError, match="Encrypted"):
            parse_document("policy.pdf", encrypted)
    with pytest.raises(ParseError, match="at most 1"):
        parse_document("policy.txt", b"first\fsecond", max_pages=1)


def test_markdown_heading_overlap_and_search_prefix():
    text = "# Guide\n## Retention\n" + " ".join(f"term{n:02d}" for n in range(100))
    chunks = chunk_document("guide.md", parse_document("guide.md", text.encode()), 30, 8)
    body = [chunk for chunk in chunks if "term" in chunk.text]
    assert all(chunk.section_path == "Guide > Retention" for chunk in body)
    assert all(token_estimate(chunk.text) <= 30 for chunk in body)
    assert set(body[0].text.split()) & set(body[1].text.split())
    assert body[0].index_text.startswith("guide.md > Guide > Retention\n")
