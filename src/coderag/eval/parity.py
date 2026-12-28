"""Are the results the same after a change that should not change any? (S22)

`run` measures from the caches only and keeps everything under one folder: the retrieval runs of
the FastAPI and click golden sets, their context recall, the context text of every golden question
under the default settings, the answers of the ablation (FastAPI) and of the default (click), and
the four held-out configurations. `compare` puts two such folders side by side. Nothing can be
paid for: the API keys are replaced by ones that do not work and every spend limit is 0, so an
answer that is not in the cache (because its context changed) stops the run instead of being
asked for. That makes the answer cache a check of its own: a cached answer is found only when the
context is byte for byte the same.

    python -m coderag.eval.parity run --out data/out/s22/before --qdrant local
    python -m coderag.eval.parity compare data/out/s22/before data/out/s22/after
"""

import argparse
import json
import os
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from coderag.config import Settings
from coderag.context.build import ContextParams
from coderag.embed.cache import CachedQueryEmbedder, QueryCache
from coderag.embed.voyage import VoyageEmbedder
from coderag.eval.golden import load_golden
from coderag.graph.schema import open_graph
from coderag.index.fusion import FusionParams
from coderag.index.store import ChunkStore, connect
from coderag.service.retrieval import retrieve_pack

# What differs between two runs of the same code on the same data: when and from which commit the
# run was made, where the index was and what this run paid and sent.
IGNORED = frozenset(
    {
        "run_id",
        "created_at",
        "commit",
        "dirty",
        "qdrant",
        "collection",
        "paid_usd",
        "from_cache",
        "query_cache",
    }
)
# A search score is a float computed by two different engines (local and server Qdrant): the ranks
# must be the same, the numbers only this close.
SCORE_TOLERANCE = 1e-5
NAMED_BY_CONFIG = ("ablation", "heldout")  # their run files are named after the configuration

OFFLINE = {
    "VOYAGE_API_KEY": "offline-parity-run",
    "ANTHROPIC_API_KEY": "offline-parity-run",
    "ANSWER_DAILY_LIMIT_USD": "0",
    "ANSWER_MONTHLY_LIMIT_USD": "0",
    "EVAL_DAILY_LIMIT_USD": "0",
    "EVAL_MONTHLY_LIMIT_USD": "0",
}


@dataclass(slots=True)
class Comparison:
    files: int = 0
    values: int = 0  # leaf values compared
    largest_score_difference: float = 0.0
    differences: list[str] = field(default_factory=list)

    @property
    def same(self) -> bool:
        return not self.differences


def _walk(a: Any, b: Any, where: str, key: str, result: Comparison) -> None:
    if isinstance(a, dict) and isinstance(b, dict):
        for name in sorted(set(a) | set(b)):
            if name in IGNORED:
                continue
            if name not in a or name not in b:
                result.differences.append(f"{where}.{name}: only in one run")
            else:
                _walk(a[name], b[name], f"{where}.{name}", name, result)
        return
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            result.differences.append(f"{where}: {len(a)} items against {len(b)}")
            return
        for position, (left, right) in enumerate(zip(a, b, strict=True)):
            _walk(left, right, f"{where}[{position}]", key, result)
        return
    result.values += 1
    if key == "score" and isinstance(a, float) and isinstance(b, float):
        gap = abs(a - b)
        result.largest_score_difference = max(result.largest_score_difference, gap)
        if gap <= SCORE_TOLERANCE:
            return
    if a != b or type(a) is not type(b):
        result.differences.append(f"{where}: {str(a)[:80]!r} against {str(b)[:80]!r}")


def _results(folder: Path) -> dict[str, Path]:
    """The files of a run by their place in it. A saved evaluation run has its time and commit in
    its name, so it is known by its folder."""
    found: dict[str, Path] = {}
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path.name == "parity.log":
            continue
        relative = path.relative_to(folder)
        if path.suffix == ".json" and relative.parts[0] not in NAMED_BY_CONFIG:
            name = f"{relative.parent.as_posix()}.json"
        elif path.suffix == ".md" and path.name != "context.md":
            continue  # reports repeat the JSON, with the time and the commit in them
        else:
            name = relative.as_posix()
        if name in found:
            raise ValueError(f"{folder} has two results for {name}; run into an empty folder")
        found[name] = path
    return found


def compare(before: Path, after: Path) -> Comparison:
    """Every result of `before` against the one of `after`."""
    result = Comparison()
    a, b = _results(before), _results(after)
    if not a:
        result.differences.append(f"{before} holds no results")
    for name in sorted(set(a) | set(b)):
        if name not in a or name not in b:
            result.differences.append(f"{name}: only in one run")
            continue
        result.files += 1
        left, right = (path.read_text(encoding="utf-8") for path in (a[name], b[name]))
        if a[name].suffix == ".json":
            _walk(json.loads(left), json.loads(right), name, "", result)
        else:
            result.values += 1
            if left != right:
                result.differences.append(f"{name}: the text differs")
    return result


def contexts(golden: Path, out: Path) -> None:
    """The context `rag ask` would send for every question of a set, as one text."""
    settings = Settings()
    cache = QueryCache.open(settings.query_cache_path)
    embedder = CachedQueryEmbedder(
        cache,
        settings.voyage_model,
        settings.embedding_dim,
        lambda: VoyageEmbedder.from_settings(settings),
    )
    client = connect(settings)
    graph = open_graph(settings.graph_db_path)
    try:
        store = ChunkStore(client, settings.qdrant_collection, embedder.dim, embedder.model)
        chosen = ContextParams.from_settings(settings)
        fusion = FusionParams.from_settings(settings)
        blocks = []
        for question in load_golden(golden):
            pack = retrieve_pack(store, embedder, graph, question.question, chosen, fusion)
            text = "" if pack is None else pack.render(numbered=True)
            blocks.append(f"===== {question.id}\n{text}\n")
    finally:
        graph.close()
        client.close()
        cache.close()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("".join(blocks), encoding="utf-8", newline="\n")


CODERAG = ("-m", "coderag")
PARITY = ("-m", "coderag.eval.parity")


def _commands(out: Path) -> list[tuple[str, dict[str, str], list[str]]]:
    """(name, environment on top of the offline one, arguments of the Python interpreter)."""
    fastapi: dict[str, str] = {}
    click = {"REPO_PATH": "data/repos/click", "INDEX_DIR": "data/index/click"}
    commands: list[tuple[str, dict[str, str], list[str]]] = []
    for repo, environment, golden, notes in (
        ("fastapi", fastapi, "eval/golden.jsonl", "eval/answer_notes.jsonl"),
        ("click", click, "eval/click.jsonl", "eval/click_notes.jsonl"),
    ):
        for mode in ("dense", "sparse", "hybrid"):
            arguments = ["eval", "--mode", mode, "--golden", golden]
            arguments += ["--runs", str(out / f"{repo}-{mode}")]
            if mode == "hybrid" and repo == "click":  # click was measured with the default
                arguments += ["--answers", "--judge-repeats", "2", "--notes", notes]
            commands.append((f"{repo} golden {mode}", environment, [*CODERAG, *arguments]))
        report = str(out / f"{repo}-context" / "context.md")
        recall = ["eval-context", "--no-grids", "--golden", golden, "-o", report]
        commands.append((f"{repo} context recall", environment, [*CODERAG, *recall]))
        text = str(out / f"{repo}-default" / "context.md")
        packs = ["contexts", "--golden", golden, "--out", text]
        commands.append((f"{repo} default contexts", environment, [*PARITY, *packs]))
    ablation = ["ablation", "--runs", str(out / "ablation")]
    ablation += ["-o", str(out / "ablation" / "report.md")]
    commands.append(("fastapi golden answers (ablation)", fastapi, [*CODERAG, *ablation]))
    heldout = ["heldout", "--runs", str(out / "heldout")]
    heldout += ["-o", str(out / "heldout" / "report.md")]
    commands.append(("held-out", fastapi, [*CODERAG, *heldout]))
    return commands


def run(out: Path, qdrant: str, url: str, click_collection: str) -> int:
    """Measure everything from the caches into `out`. `qdrant` is "local" or "server"."""
    if out.exists() and any(out.iterdir()):
        print(f"{out} is not empty", file=sys.stderr)
        return 2
    out.mkdir(parents=True, exist_ok=True)
    log = out / "parity.log"
    for name, extra, arguments in _commands(out):
        environment = {**os.environ, **OFFLINE, **extra}
        if qdrant == "server":
            environment["QDRANT_URL"] = url
            if "REPO_PATH" in extra:  # one server holds both repositories: a collection each
                environment["QDRANT_COLLECTION"] = click_collection
        print(f"{name} ...", flush=True)
        done = subprocess.run(
            [sys.executable, *arguments],
            env=environment,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
        )
        with log.open("a", encoding="utf-8") as handle:
            handle.write(f"== {name}: exit {done.returncode}\n{done.stdout}{done.stderr}\n")
        if done.returncode != 0:
            print(f"{name} failed, see {log}", file=sys.stderr)
            return 1
    wrong = _wrong_mode(out, qdrant)
    if wrong:
        print(f"these runs did not use the {qdrant} index: {', '.join(wrong)}", file=sys.stderr)
        return 1
    print(f"Measured into {out}")
    return 0


def _wrong_mode(out: Path, qdrant: str) -> list[str]:
    """Runs whose record says they used another mode than the one asked for (a QDRANT_URL in
    `.env` cannot be taken away by the environment)."""
    wrong = []
    for path in out.glob("*-*/*.json"):  # the retrieval runs
        if json.loads(path.read_text(encoding="utf-8"))["settings"].get("qdrant") != qdrant:
            wrong.append(path.parent.name)
    return sorted(wrong)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m coderag.eval.parity", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    measure = commands.add_parser("run", help="measure from the caches into a folder")
    measure.add_argument("--out", type=Path, required=True)
    measure.add_argument("--qdrant", choices=("local", "server"), required=True)
    measure.add_argument("--url", default="http://127.0.0.1:6333")
    measure.add_argument("--click-collection", default="chunks_click")
    packs = commands.add_parser("contexts", help="the default context of every question")
    packs.add_argument("--golden", type=Path, required=True)
    packs.add_argument("--out", type=Path, required=True)
    both = commands.add_parser("compare", help="compare two measured folders")
    both.add_argument("before", type=Path)
    both.add_argument("after", type=Path)
    arguments = parser.parse_args(argv)
    if arguments.command == "run":
        return run(arguments.out, arguments.qdrant, arguments.url, arguments.click_collection)
    if arguments.command == "contexts":
        contexts(arguments.golden, arguments.out)
        return 0
    result = compare(arguments.before, arguments.after)
    for line in result.differences[:40]:
        print(line)
    print(
        f"{result.files} files, {result.values} values compared, "
        f"{len(result.differences)} differences; largest score difference "
        f"{result.largest_score_difference:.2e}"
    )
    return 0 if result.same else 1


if __name__ == "__main__":
    sys.exit(main())
