"""Page-bounded chunks with hierarchical headings and table preservation."""

import re
from collections.abc import Iterable
from dataclasses import dataclass
from uuid import uuid4

from app.ingest.parsers import Page

TOKEN_ESTIMATE = re.compile(r"\w{1,4}|[^\w\s]")


@dataclass(frozen=True)
class Chunk:
    """A source passage and its citation coordinates."""

    chunk_id: str
    doc_name: str
    page: int
    section_path: str
    text: str
    doc_id: str = ""

    @property
    def index_text(self) -> str:
        """Return the passage with its searchable title and section."""
        prefix = " > ".join(filter(None, (self.doc_name, self.section_path)))
        return f"{prefix}\n{self.text}"


def token_estimate(text: str) -> int:
    """Estimate tokenizer length without downloading a model."""
    return sum(1 for _ in TOKEN_ESTIMATE.finditer(text))


def _windows(text: str, size: int, overlap: int):
    positions = list(TOKEN_ESTIMATE.finditer(text))
    start = 0
    while start < len(positions):
        end = min(start + size, len(positions))
        if end < len(positions):
            floor = max(start + overlap + 1, start + size * 4 // 5)
            while end > floor and positions[end - 1].end() == positions[end].start():
                end -= 1
        yield text[positions[start].start():positions[end - 1].end()]
        if end == len(positions):
            break
        start = end - overlap
        while positions[start - 1].end() == positions[start].start() and start < end - 1:
            start += 1


def _table_windows(text: str, size: int, overlap: int):
    lines = text.splitlines()
    if token_estimate(text) <= size:
        yield text
        return
    header = "\n".join(lines[:2])
    header_size = token_estimate(header)
    if header_size >= size:
        yield from _windows(text, size, overlap)
        return
    group = [header]
    used = header_size
    for row in lines[2:]:
        count = token_estimate(row)
        if used + count > size and len(group) > 1:
            yield "\n".join(group)
            group, used = [header], header_size
        if header_size + count > size:
            yield from _windows(f"{header}\n{row}", size, overlap)
        else:
            group.append(row)
            used += count
    if len(group) > 1:
        yield "\n".join(group)


def chunk_document(
    doc_name: str, pages: list[Page], size: int = 500, overlap: int = 80, doc_id: str = ""
) -> list[Chunk]:
    """Split within each page and section, using overlap for long passages."""
    if size < 1 or not 0 <= overlap < size:
        raise ValueError("Chunk size must be positive and greater than overlap.")
    chunks: list[Chunk] = []
    headings: dict[int, str] = {}

    def append(page_number: int, texts: Iterable[str]) -> None:
        path = " > ".join(headings[level] for level in sorted(headings))
        chunks.extend(
            Chunk(uuid4().hex, doc_name, page_number, path, text, doc_id) for text in texts
        )

    for page in pages:
        pending: list[str] = []
        for block in page.blocks:
            if block.level or block.table:
                append(page.number, _windows("\n".join(pending), size, overlap))
                pending.clear()
            if block.level:
                headings = {level: text for level, text in headings.items() if level < block.level}
                headings[block.level] = block.text
            if block.table:
                append(page.number, _table_windows(block.text, size, overlap))
            else:
                pending.append(block.text)
        append(page.number, _windows("\n".join(pending), size, overlap))
    return chunks
