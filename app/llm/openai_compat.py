"""OpenAI-compatible chat completions with bounded retries."""

from collections.abc import Iterator
from time import sleep
from typing import Literal, overload

from openai import APIError, APIStatusError, OpenAI

from app.config import Settings
from app.llm.base import LLMError, Message


class OpenAICompatClient:
    """Use server settings or a request-local provider key."""

    def __init__(self, settings: Settings, user_key: str | None = None) -> None:
        self._key = user_key or settings.llm_api_key.get_secret_value()
        self.base_url = settings.llm_base_url
        self.model = settings.llm_model

    def _response(self, messages: list[Message], stream: bool) -> Iterator[str]:
        if not all((self._key, self.base_url, self.model)):
            raise LLMError()
        emitted = False
        for attempt in range(4):
            try:
                with OpenAI(api_key=self._key, base_url=self.base_url,
                            max_retries=0, timeout=30.0) as client:
                    response = client.chat.completions.create(
                        model=self.model, messages=messages, stream=stream,
                        temperature=0, max_tokens=1024,
                    )
                    if stream:
                        with response:
                            for event in response:
                                if event.choices and event.choices[0].delta.content:
                                    emitted = True
                                    yield event.choices[0].delta.content
                    elif response.choices and response.choices[0].message.content:
                        yield response.choices[0].message.content
                    return
            except APIStatusError as exc:
                retriable = exc.status_code == 429 or exc.status_code >= 500
                if not retriable or emitted or attempt == 3:
                    raise LLMError() from None
                sleep(0.5 * 2**attempt)
            except (APIError, ValueError):
                raise LLMError() from None

    @overload
    def chat(self, messages: list[Message], stream: Literal[False]) -> str: ...

    @overload
    def chat(self, messages: list[Message], stream: Literal[True]) -> Iterator[str]: ...

    def chat(self, messages: list[Message], stream: bool) -> str | Iterator[str]:
        """Return provider text, streaming fragments as they arrive."""
        response = self._response(messages, stream)
        if stream:
            return response
        return "".join(response)
