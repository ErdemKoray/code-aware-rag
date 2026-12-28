"""A generator that needs no network and always writes the same answer to the same input (G2).

It reads the block headers of the context it is given and answers with the first block cited by
its own lines, so a test sees real citations, status lines and streaming without a model. A
context with no block gets the "not found" answer. `bad_citation` adds a citation of a file that
is not in the context, for the tests of the citation check. Tokens are estimated, not counted.
"""

import re
from collections.abc import Sequence

from coderag.embed.tokens import budget_tokens
from coderag.generate.base import Generation, GenerationRequest, OnText, Usage
from coderag.generate.prompt import STATUS_ANSWERED, STATUS_LINE, STATUS_NOT_FOUND

HEADER = re.compile(r"^### (?P<path>\S+):L?(?P<start>\d+)-(?P<end>\d+)$", re.MULTILINE)
NOT_FOUND_TEXT = "The context does not contain what the question asks."


class FakeGenerator:
    def __init__(
        self,
        model: str = "fake-generator",
        *,
        bad_citation: bool = False,
        reply: str | None = None,
        stop_reason: str = "end_turn",
    ) -> None:
        self._model = model
        self._bad = bad_citation
        self._reply = reply  # the whole reply, status line included, instead of the usual
        self._stop_reason = stop_reason
        self.requests: list[GenerationRequest] = []  # what it was asked, for the tests

    @property
    def model(self) -> str:
        return self._model

    def _write(self, request: GenerationRequest) -> str:
        if self._reply is not None:
            return self._reply
        blocks = HEADER.findall(request.context)
        if not blocks:
            return f"{STATUS_LINE} {STATUS_NOT_FOUND}\n{NOT_FOUND_TEXT}"
        path, start, end = blocks[0]
        text = f"{STATUS_LINE} {STATUS_ANSWERED}\nThe code is in `{path}` [{path}:L{start}-{end}]."
        if self._bad:
            text += " It is also in [no/such_file.py:L1-2]."
        return text

    def generate(self, request: GenerationRequest, on_text: OnText | None = None) -> Generation:
        self.requests.append(request)
        text = self._write(request)
        if on_text is not None:
            for piece in _pieces(text):
                on_text(piece)
        prompt = budget_tokens(request.system + request.context + request.question)
        usage = Usage(input_tokens=prompt, output_tokens=budget_tokens(text))
        return Generation(text, self._model, usage, self._stop_reason)


def _pieces(text: str) -> Sequence[str]:
    """The text in small pieces (a word and the space after it), as a stream would bring it."""
    return re.findall(r"\S+\s*|\s+", text)
