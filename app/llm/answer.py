"""Stream grounded answers and validate their citations."""

import json
import re
from collections.abc import Iterator
from time import perf_counter

from app.ingest.chunker import Chunk, token_estimate
from app.llm.base import LLMClient, LLMError, Message
from app.llm.prompts import NO_CITATION, REFUSAL, answer_messages, claim_messages
from app.retrieval.pipeline import Retrieval

MARKER = re.compile(r"\[([0-9]+)\]")
PARTIAL_MARKER = re.compile(r"\[[0-9]*$")


def count_prompt(messages: list[Message]) -> int:
    """Estimate the input tokens in a list of chat messages."""
    return sum(token_estimate(message["content"]) + 4 for message in messages)


def _verified_parts(
    fragments: Iterator[str], count: int, cited: dict[int, None], markers: dict[str, int]
) -> Iterator[str]:
    def validate(match: re.Match) -> str:
        markers["attempted"] += 1
        digits = match[1].lstrip("0")
        if not digits or len(digits) > len(str(count)):
            return ""
        number = int(digits)
        if number > count:
            return ""
        markers["valid"] += 1
        cited[number] = None
        return f"[{number}]"

    pending = ""
    for fragment in fragments:
        pending += fragment
        partial = PARTIAL_MARKER.search(pending)
        end = partial.start() if partial else len(pending)
        text = MARKER.sub(validate, pending[:end])
        if text:
            yield text
        pending = pending[end:]
    if pending:
        yield pending


def _citation(number: int, chunks: list[Chunk]) -> dict:
    chunk = chunks[number - 1]
    return {"n": number, "chunk_id": chunk.chunk_id, "doc_name": chunk.doc_name,
            "page": chunk.page, "section_path": chunk.section_path, "snippet": chunk.text[:240]}


def stream_answer(
    client: LLMClient | None, question: str, retrieval: Retrieval, *, min_score: float,
    claim_check: bool = False,
) -> Iterator[tuple[str, dict]]:
    """Yield sanitized token events and one result with verified source coordinates."""
    trace = retrieval.trace
    chunks = retrieval.chunks
    cited: dict[int, None] = {}
    markers = trace["citation_markers"] = {"attempted": 0, "valid": 0}
    unsupported = []
    start = perf_counter()
    if not chunks or retrieval.best_score < min_score:
        answer = REFUSAL
        yield "token", {"text": answer}
    elif client is None:
        answer = chunks[0].text
        cited[1] = None
        yield "token", {"text": answer}
    else:
        messages = answer_messages(question, chunks)
        trace["prompt_tokens"] = count_prompt(messages)
        pieces = []
        fragments = client.chat(messages, stream=True)
        try:
            for text in _verified_parts(fragments, len(chunks), cited, markers):
                pieces.append(text)
                yield "token", {"text": text}
        finally:
            if callable(close := getattr(fragments, "close", None)):
                close()
        answer = "".join(pieces).strip()
        if not pieces:
            raise LLMError()
        if answer == REFUSAL:
            cited.clear()
        elif not cited:
            answer = (answer + "\n\n" + NO_CITATION).lstrip()
            yield "token", {"text": "\n\n" + NO_CITATION}
    trace["latency_ms"]["generate"] = round((perf_counter() - start) * 1000, 3)
    if claim_check and cited and client is not None:
        start = perf_counter()
        messages = claim_messages(answer, chunks)
        trace["claim_prompt_tokens"] = count_prompt(messages)
        try:
            claims = json.loads(client.chat(messages, stream=False))
            if isinstance(claims, list):
                unsupported = list(dict.fromkeys(
                    item for item in claims if isinstance(item, str) and item and item in answer
                ))
        except (LLMError, ValueError):
            pass
        trace["latency_ms"]["claim_check"] = round((perf_counter() - start) * 1000, 3)
    yield "done", {"answer": answer, "refused": answer == REFUSAL and not cited,
                   "unsupported": unsupported,
                   "passage_only": client is None and bool(cited),
                   "citations": [_citation(number, chunks) for number in cited]}
