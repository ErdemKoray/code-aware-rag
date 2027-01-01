"""A model that needs no network: it gives the turns it was told to give (S31).

A turn of the script is a list of tool calls `(name, input)`, a text, an exception to raise, or a
function that gets the request and returns one of these. Tokens are estimated, not counted.
"""

import time
from collections.abc import Callable, Sequence
from typing import Any

from coderag.embed.tokens import budget_tokens
from coderag.generate.base import Usage
from coderag.tracer.model import Allowance, Block, OnEvent, Turn, TurnRequest

Reply = Sequence[tuple[str, Any]] | str | BaseException
Scripted = Reply | Callable[[TurnRequest], Reply]


class ScriptedTurns:
    def __init__(
        self,
        *script: Scripted,
        model: str = "fake-generator",
        stop_reason: str | None = None,
        wait: float = 0.0,
    ) -> None:
        self._script = list(script)
        self._model = model
        self._stop_reason = stop_reason
        self._wait = wait  # seconds of every turn
        self.requests: list[TurnRequest] = []  # what it was asked, for the tests
        self.allowed: list[Allowance] = []

    @property
    def model(self) -> str:
        return self._model

    def turn(self, request: TurnRequest, allowed: Allowance, on_event: OnEvent) -> Turn:
        number = len(self.requests)
        self.requests.append(request)
        self.allowed.append(allowed)
        reply: Any = self._script[min(number, len(self._script) - 1)]
        if callable(reply):
            reply = reply(request)
        if isinstance(reply, BaseException):
            raise reply
        on_event()
        if self._wait:
            time.sleep(self._wait)
            on_event()
        content: list[Block]
        if isinstance(reply, str):
            content = [{"type": "text", "text": reply}] if reply else []
        else:
            content = [
                {"type": "tool_use", "id": f"use_{number}_{at}", "name": name, "input": given}
                for at, (name, given) in enumerate(reply)
            ]
        reason = self._stop_reason or ("end_turn" if isinstance(reply, str) else "tool_use")
        told = budget_tokens(request.system + str(request.tools) + str(request.messages))
        usage = Usage(input_tokens=told, output_tokens=budget_tokens(str(content)))
        return Turn(content, usage, reason, self._wait)
