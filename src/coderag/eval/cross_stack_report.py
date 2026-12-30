"""reports/cross_stack.md: the baseline of the cross-stack questions, from the records (S27)."""

import json
from collections.abc import Callable, Sequence
from pathlib import Path

from coderag.adapters.registry import Layer as ReadBy
from coderag.adapters.registry import reader_for
from coderag.eval.answers import AnswerRecord, section_from_data
from coderag.eval.cross_stack import REPOS, Flow, Layer
from coderag.eval.cross_stack_run import (
    ARMS,
    FIRST_NAME,
    JUDGE_REPEATS,
    NAMES,
    ArmRecord,
    ContextRecord,
    MemoryRecord,
    PlaceFound,
    connected_chain,
    full_chain,
)
from coderag.eval.markdown import table
from coderag.eval.stats import mean

COMMENTARY = Path("eval/cross_stack_commentary.md")
TODAY, ON_TOP, IN_BUDGET = ARMS
KNOWN = 3  # correctness from memory at or over this: the question is possibly known
Records = Sequence[ContextRecord]


def load_contexts(path: Path) -> list[ContextRecord]:
    def places(data: list[dict]) -> tuple[PlaceFound, ...]:
        return tuple(PlaceFound(**item) for item in data)

    return [
        ContextRecord(
            item["id"],
            item["repo"],
            item["flow"],
            {
                name: ArmRecord(
                    arm["tokens"],
                    places(arm["required"]),
                    places(arm["helpful"]),
                    tuple((path, start, end) for path, start, end in arm["blocks"]),
                )
                for name, arm in item["arms"].items()
            },
        )
        for item in json.loads(path.read_text(encoding="utf-8"))
    ]


def load_memory(path: Path) -> list[MemoryRecord]:
    return [
        MemoryRecord(**{**item, "points_mentioned": tuple(item["points_mentioned"])})
        for item in json.loads(path.read_text(encoding="utf-8"))
    ]


# --- numbers -------------------------------------------------------------------------------------


def share(part: int, whole: int) -> str:
    return f"{part}/{whole} ({100 * part / whole:.0f}%)" if whole else "–"


def _score(values: Sequence[float | None]) -> str:
    made = mean([value for value in values if value is not None])
    return "–" if made is None else f"{made:.2f}"


def chains(records: Records, arm: str, by_lines: bool = False) -> tuple[int, int]:
    """How many questions have their full chain, and how many a connected one."""
    found = [record.arms[arm].required for record in records]
    return (
        sum(full_chain(item, by_lines) for item in found),
        sum(connected_chain(item, by_lines) for item in found),
    )


def files_in(
    records: Records, arm: str, layer: str | None = None, by_lines: bool = False, helpful=False
) -> tuple[int, int]:
    """Expected files found, and expected files, of one layer or of all (each file once)."""
    found = total = 0
    for record in records:
        places = record.arms[arm].helpful if helpful else record.arms[arm].required
        held: dict[str, bool] = {}
        for place in places:
            if layer is None or place.layer == layer:
                there = place.in_lines if by_lines else place.in_file
                held[place.file] = held.get(place.file, False) or there
        found += sum(held.values())
        total += len(held)
    return found, total


def only_in_sections(records: Records) -> list[tuple[str, str]]:
    """The required files that no search of today can find: they are in the sections collection."""
    return [
        (record.id, file)
        for record in records
        for file in dict.fromkeys(place.file for place in record.arms[TODAY].required)
        if reader_for(file)[0] is ReadBy.SECTIONS
    ]


def changed(records: Records, arm: str) -> tuple[list[str], list[str]]:
    """The required files an arm has and today's context has not, and the other way round."""
    gained, lost = [], []
    for record in records:
        for now, then in zip(record.arms[TODAY].required, record.arms[arm].required, strict=True):
            if then.in_file and not now.in_file:
                gained.append(f"{record.id} `{then.file}`")
            if now.in_file and not then.in_file:
                lost.append(f"{record.id} `{now.file}`")
    return list(dict.fromkeys(gained)), list(dict.fromkeys(lost))


# --- the parts of the report ---------------------------------------------------------------------


def _groups(records: Records) -> list[tuple[str, Records]]:
    return [
        *((NAMES[repo], [r for r in records if r.repo == repo]) for repo in REPOS),
        ("**All**", records),
    ]


def _chain_table(records: Records) -> str:
    rows = []
    for name, group in _groups(records):
        whole = len(group)
        full, connected = chains(group, TODAY)
        full_lines, connected_lines = chains(group, TODAY, by_lines=True)
        cells = [share(n, whole) for n in (full, connected, full_lines, connected_lines)]
        rows.append([name, *cells, _score([r.arms[TODAY].tokens for r in group]).split(".")[0]])
    headers = [
        "Repository",
        "**Full chain**",
        "Connected chain",
        "Full, by lines",
        "Connected, by lines",
        "Context tokens",
    ]
    return table(headers, rows)


def _layer_table(records: Records, by_lines: bool = False) -> str:
    rows = []
    for name, group in _groups(records):
        cells = []
        for layer in (*Layer, None):
            found, total = files_in(group, TODAY, layer.value if layer else None, by_lines)
            cells.append(f"{share(found, total)}, {total - found} missed")
        rows.append([name, *cells])
    return table(["Repository", *(layer.value for layer in Layer), "All"], rows)


def _arm_table(records: Records) -> str:
    rows = []
    for arm in (FIRST_NAME, *ARMS):
        full, connected = chains(records, arm)
        full_lines, _ = chains(records, arm, by_lines=True)
        layers = [share(*files_in(records, arm, layer.value)) for layer in Layer]
        tokens = _score([r.arms[arm].tokens for r in records]).split(".")[0]
        whole = len(records)
        chain = [share(n, whole) for n in (full, connected, full_lines)]
        rows.append([arm, *chain, *layers, share(*files_in(records, arm)), tokens])
    headers = ["Context", "Full chain", "Connected", "Full, by lines"]
    return table([*headers, *(layer.value for layer in Layer), "All files", "Tokens"], rows)


def _flow_table(records: Records) -> str:
    rows = []
    for flow in Flow:
        group = [r for r in records if r.flow == flow.value]
        if group:
            full, connected = chains(group, TODAY)
            found = share(*files_in(group, TODAY))
            rows.append([flow.value, str(len(group)), str(full), str(connected), found])
    return table(["Flow", "Questions", "Full chain", "Connected", "Required files found"], rows)


def _question_table(records: Records, scores: dict[str, float | None]) -> str:
    rows = []
    for record in records:
        places = record.arms[TODAY].required
        missing = dict.fromkeys(f"{p.layer}: `{p.file}`" for p in places if not p.in_file)
        found, total = files_in([record], TODAY)
        score = scores.get(record.id)
        rows.append(
            [
                record.id,
                record.flow,
                f"{found}/{total}",
                "yes" if full_chain(places) else "no",
                "yes" if connected_chain(places) else "no",
                "–" if score is None else f"{score:.1f}",
                "<br>".join(missing) or "–",
            ]
        )
    headers = ["Id", "Flow", "Files", "Full", "Connected", "Correctness", "Missing"]
    return table(headers, rows, left=(0, 1, 6))


def _listed(items: Sequence[str]) -> str:
    return ", ".join(items) if items else "none"


def _sections(records: Records) -> str:
    rows = only_in_sections(records)
    lines = [
        f"{len(rows)} required files are in the sections collection only (SQL and the like), so "
        f"today's context cannot hold them: {_listed([f'{i} `{file}`' for i, file in rows])}."
    ]
    for arm in (ON_TOP, IN_BUDGET):
        gained, lost = changed(records, arm)
        lines.append(f"- *{arm}*: gains {_listed(gained)}; loses {_listed(lost)}.")
    return "\n".join([lines[0], "", *lines[1:]])


def _answers(
    records: Records, answers: Sequence[AnswerRecord], memory: Sequence[MemoryRecord]
) -> str:
    repo_of = {record.id: record.repo for record in records}
    recalled = {item.id: item.correctness for item in memory}

    def row(name: str, wanted: Callable[[str], bool]) -> list[str]:
        group = [a for a in answers if wanted(a.id)]
        return [
            name,
            str(len(group)),
            _score([a.mean_score("correctness") for a in group]),
            _score([a.mean_score("groundedness") for a in group]),
            _score([a.mean_score("citations") for a in group]),
            str(sum(a.status == "NOT_FOUND" for a in group)),
            str(sum(a.invalid_citations for a in group)),
            _score([recalled.get(a.id) for a in group]),
        ]

    full = {r.id for r in records if full_chain(r.arms[TODAY].required)}
    connected = {r.id for r in records if connected_chain(r.arms[TODAY].required)}
    known = {name for name, score in recalled.items() if score is not None and score >= KNOWN}
    rows = [row(NAMES[repo], lambda i, repo=repo: repo_of[i] == repo) for repo in REPOS]
    rows += [
        row("**All**", lambda i: True),
        row("full chain in the context", lambda i: i in full),
        row("connected, not full", lambda i: i in connected - full),
        row("not connected", lambda i: i not in connected),
        row("without the possibly known", lambda i: i not in known),
    ]
    headers = [
        "Questions",
        "Count",
        "Correctness",
        "Groundedness",
        "Citations",
        "Not found",
        "Invalid citations",
        "Correctness from memory",
    ]
    causes = [a.cause for a in answers]
    said = (
        f"Of the answers at {KNOWN} or lower at the first scoring, {causes.count('search')} had "
        f"less than half of the key points' code in their context (search) and "
        f"{causes.count('generation')} had it (generation)."
    )
    names = _listed(sorted(known))
    return "\n\n".join(
        [table(headers, rows), said, f"Possibly known ({len(known)} of {len(memory)}): {names}."]
    )


def render(
    records: Records,
    answers: Sequence[AnswerRecord],
    memory: Sequence[MemoryRecord],
    model: str,
    commentary: str,
) -> str:
    scores = {a.id: a.mean_score("correctness") for a in answers}
    helpful = share(*files_in(records, TODAY, helpful=True))
    parts = [
        "# The baseline of the cross-stack questions (sprint 27)",
        f"{len(records)} questions about user flows from the browser to the database, on three "
        "repositories. The measures are defined in [eval/README.md](../eval/README.md), committed "
        "before anything was measured. The settings are the defaults, no setting was chosen from "
        "these numbers, and the held-out questions were not measured. Made by "
        "`python -m coderag.eval.cross_stack_run report` from the records in "
        "[eval/cross_stack/](eval/cross_stack/).",
        commentary.strip(),
        "## The chain in today's context",
        "*Full*: a block of every required file. *Connected*: in every layer at least one required "
        "file. *By lines*: only a block that overlaps the expected lines counts.",
        _chain_table(records),
        "## Required files by layer",
        _layer_table(records),
        "By lines:",
        _layer_table(records, by_lines=True),
        f"Helpful files, which no chain needs: {helpful} found.",
        "## The search alone, and the sections of configuration and SQL",
        f"*{FIRST_NAME}*: the search before the graph and the filling of the budget. The two arms "
        "with sections are measured only; the default is decided in sprint 32.",
        _arm_table(records),
        _sections(records),
        "## By flow",
        _flow_table(records),
        "## Answers",
        f"Written and judged by `{model}`, every answer judged {JUDGE_REPEATS} times; from memory: "
        "the same questions without a context, judged once. A good guess counts as memory, so that "
        "column is an upper bound.",
        _answers(records, answers, memory),
        "## Every question",
        _question_table(records, scores),
    ]
    return "\n\n".join(part for part in parts if part) + "\n"


def write_report(runs: Path, output: Path, commentary: Path = COMMENTARY) -> None:
    section = section_from_data(json.loads((runs / "answers.json").read_text(encoding="utf-8")))
    text = render(
        load_contexts(runs / "contexts.json"),
        section.records,
        load_memory(runs / "memory.json"),
        section.model,
        commentary.read_text(encoding="utf-8") if commentary.is_file() else "",
    )
    output.write_text(text, encoding="utf-8", newline="\n")
