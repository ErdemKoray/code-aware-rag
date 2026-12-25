"""What `rag index` has to do: the chunks of the repository against the manifest (decision J4).

A chunk id is made from the chunk's path, name, kind and text (`chunking.model.make_chunk_id`), so
the ids tell most of the story by themselves:

- an id the manifest does not have is a chunk that is new, or whose text changed (a function that
  was edited has a new id and its old id is stale): it has to be embedded;
- an id the manifest has, whose `embed_hash` is the same and whose lines moved: the vector is
  still right, only the payload (lines, text fingerprint) is brought up to date, nothing is
  embedded (decision J3);
- an id the manifest has, whose `embed_hash` changed: the chunk is the same but the context in its
  embedding text is not (the methods listed in a class header, the signature of the class a method
  is in, the imports it uses): it is embedded again;
- an id of the manifest that no chunk has any more is stale: its point is removed.

For the counts, a new id that stands where a stale one stood (same file, name, kind and part) is an
*update*, not an addition plus a removal, because that is what an edit is to a reader. The
embedding work is the same either way: additions plus updates are what gets embedded.

The plan is a plain value: making it reads nothing and changes nothing.
"""

from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from coderag.chunking.model import Chunk
from coderag.embed.tokens import estimate_tokens
from coderag.index.manifest import Entry, entry_of


@dataclass(frozen=True, slots=True)
class Plan:
    embed: tuple[Chunk, ...]  # to embed, in the order of the repository
    added: int  # of those, chunks with no counterpart before
    updated: int  # of those, chunks that stand where a stale one stood, or whose context changed
    moved: tuple[Chunk, ...]  # same vector, new payload
    unchanged: int
    stale: tuple[str, ...]  # chunk ids to remove
    deleted: int  # of those, ids no new chunk replaces
    files_added: int
    files_changed: int
    files_deleted: int
    estimated_tokens: int  # of the texts to embed
    entries: Mapping[str, Entry]  # the manifest row of every wanted chunk, as it should be

    @property
    def wanted(self) -> int:
        return len(self.entries)

    @property
    def nothing_to_do(self) -> bool:
        return not self.embed and not self.moved and not self.stale


def make_plan(
    chunks: Sequence[Chunk], texts: Mapping[str, str], stored: Mapping[str, Entry]
) -> Plan:
    """The work that brings the index (as `stored` says it is) to the state of `chunks`."""
    wanted = {chunk.id: entry_of(chunk, texts[chunk.id]) for chunk in chunks}
    stale = [chunk_id for chunk_id in stored if chunk_id not in wanted]
    vacated = Counter(stored[chunk_id].key for chunk_id in stale)

    embed: list[Chunk] = []
    moved: list[Chunk] = []
    unchanged = added = updated = 0
    touched: set[str] = {stored[chunk_id].path for chunk_id in stale}
    for chunk in chunks:
        new, old = wanted[chunk.id], stored.get(chunk.id)
        if old is None:
            embed.append(chunk)
            if vacated[new.key] > 0:
                vacated[new.key] -= 1
                updated += 1
            else:
                added += 1
            touched.add(chunk.path)
        elif old.embed_hash != new.embed_hash:
            embed.append(chunk)
            updated += 1
            touched.add(chunk.path)
        elif old != new:
            moved.append(chunk)
            touched.add(chunk.path)
        else:
            unchanged += 1

    now = {chunk.path for chunk in chunks}
    before = {entry.path for entry in stored.values()}
    return Plan(
        embed=tuple(embed),
        added=added,
        updated=updated,
        moved=tuple(moved),
        unchanged=unchanged,
        stale=tuple(stale),
        deleted=sum(vacated.values()),  # the stale ids that no new chunk took the place of
        files_added=len(now - before),
        files_changed=len(touched & now & before),
        files_deleted=len(before - now),
        estimated_tokens=sum(estimate_tokens(texts[chunk.id]) for chunk in embed),
        entries=wanted,
    )
