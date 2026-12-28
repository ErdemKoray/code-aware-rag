"""A local cache of answers, so the same request never goes to the API twice (decision G7).

The key is the sha256 of the model, the prompt version and the digest of the instructions, the
effort and the output limit, the question and the digest of the context text as it is sent.
Change any of them and the answer is made again; leave them and it never is. Only an answer
that ended on its own is kept (a cut or refused one would be wrong to repeat; an evaluation keeps a
cut one under a key of its own, `answer_question(keep_cut=True)`). The answer is
kept with the usage and the cost of the call that made it, so a report on a cached answer can
still say what it cost. The cache never expires: delete the file to ask the service again.
"""

import hashlib
import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from coderag.generate.base import Usage
from coderag.generate.prompt import PROMPT_VERSION, SYSTEM_PROMPT

_DDL = """
CREATE TABLE IF NOT EXISTS answers (
    key            TEXT PRIMARY KEY,
    model          TEXT NOT NULL,
    prompt_version TEXT NOT NULL,
    question       TEXT NOT NULL,
    context_hash   TEXT NOT NULL,
    text           TEXT NOT NULL,
    usage          TEXT NOT NULL,
    seconds        REAL NOT NULL,
    created_at     REAL NOT NULL
);
"""


def digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cache_key(
    model: str,
    question: str,
    context: str,
    *,
    effort: str,
    max_tokens: int,
    version: str = PROMPT_VERSION,
    system: str = SYSTEM_PROMPT,
) -> str:
    parts = (model, version, digest(system), effort, str(max_tokens), question, digest(context))
    return digest("\0".join(parts))


@dataclass(frozen=True, slots=True)
class CachedAnswer:
    text: str  # the whole reply, status line included
    usage: Usage  # of the call that made it
    seconds: float


class AnswerCache:
    def __init__(self, connection: sqlite3.Connection) -> None:
        self._db = connection

    @classmethod
    def open(cls, path: Path | str) -> "AnswerCache":
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(str(path))
        connection.executescript(_DDL)
        connection.commit()
        return cls(connection)

    def close(self) -> None:
        self._db.close()

    def count(self) -> int:
        return int(self._db.execute("SELECT COUNT(*) FROM answers").fetchone()[0])

    def get(self, key: str) -> CachedAnswer | None:
        row = self._db.execute(
            "SELECT text, usage, seconds FROM answers WHERE key = ?", (key,)
        ).fetchone()
        if row is None:
            return None
        try:
            usage = Usage(**json.loads(row[1]))
        except (TypeError, ValueError):
            return None  # a damaged row is a miss
        return CachedAnswer(row[0], usage, float(row[2]))

    def put(
        self,
        key: str,
        *,
        model: str,
        question: str,
        context: str,
        text: str,
        usage: Usage,
        seconds: float,
        version: str = PROMPT_VERSION,
    ) -> None:
        usage_json = json.dumps(
            {
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "cache_write_tokens": usage.cache_write_tokens,
                "cache_read_tokens": usage.cache_read_tokens,
            }
        )
        self._db.execute(
            "INSERT OR REPLACE INTO answers "
            "(key, model, prompt_version, question, context_hash, text, usage, seconds, "
            "created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                key,
                model,
                version,
                question,
                digest(context),
                text,
                usage_json,
                seconds,
                time.time(),
            ),
        )
        self._db.commit()


class WriteOnlyCache:
    """An answer cache that is written but never read: `rag ask --no-cache`, `use_cache: false`."""

    def __init__(self, inner: AnswerCache) -> None:
        self._inner = inner

    def get(self, key: str) -> None:
        return None

    def put(self, key: str, **fields: Any) -> None:
        self._inner.put(key, **fields)
