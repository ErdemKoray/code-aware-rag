"""The answer of a trace as text, written from its links and not by the model (S31)."""

from coderag.tracer.chain import TraceLink
from coderag.tracer.loop import Ending, Trace

_WHY = {
    Ending.STEPS: "the limit of steps was reached",
    Ending.PROMPT_TOKENS: "the limit of tokens of one request was reached",
    Ending.TOTAL_TOKENS: "the limit of tokens of the trace was reached",
    Ending.TIME: "the time limit was reached",
    Ending.COST: "the cost limit was reached",
    Ending.SPEND_LIMIT: "the spend limit of the day or the month was reached",
    Ending.CANCELLED: "it was cancelled",
    Ending.MODEL: "the model could not go on",
}


def stopped(trace: Trace) -> str | None:
    """Why a trace ended before the model said it was done; None when it did."""
    return _WHY.get(trace.ending)


def plain(trace: Trace) -> str:
    """The chain alone: what happens in each step and where, and what was not found."""
    blocks = [trace.summary] if trace.summary else []
    if trace.links:
        blocks.append("\n".join(_line(number, one) for number, one in enumerate(trace.links, 1)))
    if trace.missing:
        gaps = [f"- {one.layer}: {one.what}" for one in trace.missing]
        blocks.append("\n".join(["Not found:", *gaps]))
    return "\n\n".join(blocks) or "No step of the chain was found."


def _line(number: int, link: TraceLink) -> str:
    said = " ".join(text for text in (link.explanation, link.rules) if text)
    return f"{number}. **{link.layer}**: {said} [{link.citation}]"


def written(trace: Trace) -> str:
    """The same with everything the reader should know of it: how sure each connection is, where a
    missing step was looked for, and why the trace ended."""
    blocks = [trace.summary] if trace.summary else []
    if trace.links:
        blocks.append("\n".join(_with_connection(link) for link in trace.links))
    else:
        blocks.append("No step of the chain was found.")
    if trace.missing:
        gaps = ["Not found:"]
        for one in trace.missing:
            gaps.append(f"- {one.layer}: {one.what}")
            gaps.append(f"  looked for with: {'; '.join(one.looked)}")
        blocks.append("\n".join(gaps))
    if trace.open:
        blocks.append("\n".join(["Not followed up:", *(f"- {point}" for point in trace.open)]))
    why = stopped(trace)
    if why is not None:
        note = f"The trace ended early: {why}. The chain may have more steps."
        if trace.looked and not trace.missing:
            note += f"\nLooked for so far with: {'; '.join(trace.looked)}"
        blocks.append(note)
    return "\n\n".join(blocks)


def _with_connection(link: TraceLink) -> str:
    line = _line(link.id, link)
    if link.previous is None:
        return line
    words = [text for text in (link.relation, link.edge) if text]
    return f"{line}\n   from {link.previous} ({link.certainty})" + "".join(f"; {w}" for w in words)
