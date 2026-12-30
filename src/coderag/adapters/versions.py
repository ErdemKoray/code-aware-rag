"""Which reader, in which version, made what is stored about a file (S26).

A reading stays valid while the file, the reader and the options stay the same. The file is known
by its hash; the rest is put into one short text that is kept with the file in the manifest
and in the graph: the version of the adapter, of its extractors and of its grammar package, the
largest chunk, and how secrets are masked. Another text means the file has to be read again.
"""

from dataclasses import dataclass
from functools import cache
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as package_version

from coderag import redact, triage
from coderag.adapters.contract import LanguageAdapter


@dataclass(frozen=True, slots=True, order=True)
class Reader:
    name: str  # of the adapter
    version: str


@cache
def _installed(package: str) -> str:
    try:
        return package_version(package)
    except PackageNotFoundError:
        return "none"


def reader_of(adapter: LanguageAdapter, max_chunk_bytes: int, *, masked: bool = False) -> Reader:
    """What is kept with a file that `adapter` reads. `masked`: it is read in the scope `all`, so
    the rules of `triage` have let it through and its secrets are taken out first."""
    parts = [str(adapter.version), f"contract={adapter.contract.partition('.')[0]}"]
    parts += [f"{extractor.name}={extractor.version}" for extractor in adapter.extractors]
    # An optional part of the contract since 1.1.
    parts += [f"{name}={_installed(name)}" for name in getattr(adapter, "grammars", ())]
    parts.append(f"chunk={max_chunk_bytes}")
    if masked:
        parts += [f"mask={redact.VERSION}", f"rules={triage.VERSION}"]
    return Reader(adapter.name, " ".join(parts))
