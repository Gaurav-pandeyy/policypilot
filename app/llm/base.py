"""Provider-neutral chat interface."""

from collections.abc import Iterator
from typing import Literal, Protocol, TypedDict, overload


class Message(TypedDict):
    """A provider chat message."""

    role: Literal["system", "user", "assistant"]
    content: str


class LLMError(RuntimeError):
    """A safe error that can be sent to the visitor."""

    def __init__(self) -> None:
        super().__init__("The answer service is unavailable. Try again later or supply your own key.")


class LLMClient(Protocol):
    """Generate a complete response or an iterator of text fragments."""

    @overload
    def chat(self, messages: list[Message], stream: Literal[False]) -> str: ...

    @overload
    def chat(self, messages: list[Message], stream: Literal[True]) -> Iterator[str]: ...

    def chat(self, messages: list[Message], stream: bool) -> str | Iterator[str]: ...
