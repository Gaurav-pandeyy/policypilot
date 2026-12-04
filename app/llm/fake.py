"""Offline chat double with deterministic stream boundaries."""

from collections.abc import Callable, Iterator
from typing import Literal, overload

from app.llm.base import Message


class FakeLLMClient:
    """Return a fixed response or derive one from the supplied messages."""

    def __init__(self, respond: str | Callable[[list[Message]], str]) -> None:
        self.respond = respond
        self.calls: list[tuple[list[Message], bool]] = []

    @overload
    def chat(self, messages: list[Message], stream: Literal[False]) -> str: ...

    @overload
    def chat(self, messages: list[Message], stream: Literal[True]) -> Iterator[str]: ...

    def chat(self, messages: list[Message], stream: bool) -> str | Iterator[str]:
        """Record the request and return the response in seven-character fragments."""
        self.calls.append((messages, stream))
        reply = self.respond(messages) if callable(self.respond) else self.respond
        if stream:
            return (reply[i:i + 7] for i in range(0, len(reply), 7))
        return reply
