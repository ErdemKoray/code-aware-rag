"""The text that goes to the embedding model for a chunk (decision K7).

The chunk's own text stays exactly as it is in the file. In front of it come a few lines that
say where it is from and what it needs:

    # fastapi/routing.py :: APIRouter.get [method] L120-180 (part 2/3)
    # in class APIRouter(BaseRouter):
    from fastapi.params import Depends
    @router.get("/items")
    <the text of the chunk>

- The header has the path, the qualified name (a module chunk has none), the kind and the
  line range; "(part i/n)" only when the unit was split.
- A method, and the code between methods, name their class; a class header lists its methods.
- The imports of the names the chunk uses, except those that are already a line of its text.
- The decorators, only on the second and later parts of a split unit: the first part has them
  in its text.

The signature, the docstring, the routes and the dependencies are not repeated here; they are
in the text of the part that holds them. The extra lines do not count against
`max_chunk_bytes`, which limits the text alone.
"""

from coderag.chunking.model import Chunk, ChunkKind


def _context_lines(chunk: Chunk) -> list[str]:
    """What the chunk's context says beyond its path and name."""
    extra = chunk.context.split("\n")[2:]
    if not extra:
        return []
    if chunk.kind is ChunkKind.CLASS_HEADER:
        # The methods of the class, one label per line: "def f", "async def g".
        return [f"# methods: {', '.join(extra)}"]
    # The signature of the class, possibly on several lines.
    return [f"# in {' '.join(' '.join(extra).split())}"]


def embedding_text(chunk: Chunk) -> str:
    """The chunk's text with its header, class context, imports and, on later parts, decorators."""
    name = f" :: {chunk.qualname}" if chunk.qualname else ""
    part = f" (part {chunk.part}/{chunk.part_count})" if chunk.part_count > 1 else ""
    lines = [
        f"# {chunk.path}{name} [{chunk.kind.value}] L{chunk.start_line}-{chunk.end_line}{part}",
        *_context_lines(chunk),
    ]
    in_text = {line.strip() for line in chunk.text.split("\n")}
    lines += [line for line in chunk.imports if line not in in_text]
    if chunk.part > 1:
        lines += [f"@{decorator}" for decorator in chunk.decorators]
    lines.append(chunk.text)
    return "\n".join(lines)
