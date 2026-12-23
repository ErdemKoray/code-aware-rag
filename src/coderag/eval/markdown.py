"""Small helpers shared by the generated reports (reports/*.md)."""

TIMINGS_START = "<!-- timings:start -->"
TIMINGS_END = "<!-- timings:end -->"


def number(value: int) -> str:
    return f"{value:,}"


def percent(part: int, whole: int) -> str:
    return f"{100 * part / whole:.1f}%" if whole else "0.0%"


def table(headers: list[str], rows: list[list[str]], left: tuple[int, ...] = (0,)) -> str:
    """A markdown table; the columns in `left` are left-aligned, the others right-aligned."""
    lines = [
        "| " + " | ".join(headers) + " |",
        "|" + "|".join("---" if i in left else "---:" for i in range(len(headers))) + "|",
    ]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return "\n".join(lines)


def strip_timings(text: str) -> str:
    """The report without its timings block: the part that does not change from run to run."""
    start = text.find(TIMINGS_START)
    end = text.find(TIMINGS_END)
    if start < 0 or end < 0:
        return text
    return text[:start] + text[end + len(TIMINGS_END) :]
