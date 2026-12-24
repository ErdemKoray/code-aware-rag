"""The sparse (lexical) side of the index: a code tokenizer and a BM25-style encoder (S09).

Nothing here talks to a service: the vectors are made on this machine from the text alone.

Tokenizer (decision H3). A word is a run of letters, digits and underscores. From a word come:

- its pieces: `snake_case` is cut at the underscores, `camelCase` where a capital begins a
  new word (`getHTTPResponse` -> get, http, response). Digits stay with the letters before them
  (`OAuth2PasswordBearer` -> oauth2, password, bearer);
- the word itself, whole, when it is more than one piece, so that an exact identifier matches
  exactly (`add_api_route`, `oauth2passwordbearer`).

Everything is lower case; one-letter tokens are dropped (`i`, `x`, `T`); numbers are kept (`422`).

Weights (decision H2). A document's term weight is the saturated term frequency of BM25,
`tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average_length))`; the inverse document
frequency is applied by Qdrant at query time (the IDF modifier of the sparse vector), so it
follows the collection as chunks come and go. A query gives every distinct term the weight 1.
The score of a chunk is then the BM25 score of the query's terms.

Terms are numbered by a 32-bit hash (decision H4), not by a vocabulary that would have to be
stored and kept in step with the index.
"""

import hashlib
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

K1 = 1.2
B = 0.75
# Used when a collection is made before the real average is known (tests); a real index measures it.
DEFAULT_AVERAGE_LENGTH = 200.0

_WORD = re.compile(r"[A-Za-z0-9_]+")
# In order: an acronym before a capitalised word (HTTP|Response), letters with the digits that
# follow (OAuth2, request, Bearer), a run of capitals (HTML), plain digits.
_PIECE = re.compile(r"[A-Z]{2,}(?=[A-Z][a-z])|[A-Z]*[a-z]+\d*|[A-Z]+\d*|\d+")
# The tail of the first line of an embedding text: " L120-180" and " (part 2/3)".
_HEADER_TAIL = re.compile(r" L\d+-\d+(?: \(part \d+/\d+\))?$")


@dataclass(frozen=True, slots=True)
class SparseVec:
    """A sparse vector: term numbers (ascending, distinct) and their weights."""

    indices: tuple[int, ...]
    values: tuple[float, ...]

    def __len__(self) -> int:
        return len(self.indices)


def tokenize(text: str) -> list[str]:
    """The tokens of a text, in order of appearance, repeats included."""
    tokens: list[str] = []
    for word in _WORD.findall(text):
        pieces = [piece.lower() for piece in _PIECE.findall(word)]
        lowered = word.lower()
        if len(pieces) != 1 or pieces[0] != lowered:
            tokens.append(lowered)
        tokens.extend(pieces)
    return [token for token in tokens if len(token) > 1]


@lru_cache(maxsize=262_144)
def term_number(term: str) -> int:
    """The number of a term: a stable 32-bit hash (Python's own `hash` changes on every run)."""
    return int.from_bytes(hashlib.blake2b(term.encode("utf-8"), digest_size=4).digest(), "big")


def document_text(embedding_text: str) -> str:
    """The text the sparse vector is made from: the embedding text without its line range.

    The header line of an embedding text ends with " L120-180" and, for a split unit, " (part
    2/3)"; those numbers say nothing about the chunk's content and would only add noise terms.
    """
    first, newline, rest = embedding_text.partition("\n")
    return _HEADER_TAIL.sub("", first) + newline + rest


class SparseEncoder:
    """Makes the sparse vectors of documents and of queries."""

    def __init__(self, average_length: float, k1: float = K1, b: float = B) -> None:
        if average_length <= 0:
            raise ValueError("average_length must be positive")
        self.average_length = average_length
        self.k1 = k1
        self.b = b

    def document(self, text: str) -> SparseVec:
        """The vector of a document: saturated, length-normalised term frequencies."""
        return self._document_of(tokenize(text))

    def _document_of(self, tokens: Sequence[str]) -> SparseVec:
        length = len(tokens)
        norm = self.k1 * (1 - self.b + self.b * length / self.average_length)
        weights: dict[int, float] = {}
        for term, count in Counter(tokens).items():
            number = term_number(term)
            # Two terms with the same number (a hash collision) share one weight.
            weights[number] = weights.get(number, 0.0) + count * (self.k1 + 1) / (count + norm)
        return _vector(weights)

    def query(self, text: str) -> SparseVec:
        """The vector of a query: every distinct term with the weight 1."""
        return _vector({term_number(term): 1.0 for term in set(tokenize(text))})


def _vector(weights: dict[int, float]) -> SparseVec:
    numbers = sorted(weights)
    return SparseVec(tuple(numbers), tuple(weights[number] for number in numbers))


def average_length(embedding_texts: Iterable[str]) -> float:
    """The mean number of tokens of the documents made from some embedding texts.

    This is the `average_length` of an encoder whose documents are `document_text(text)`.
    """
    lengths = [len(tokenize(document_text(text))) for text in embedding_texts]
    return sum(lengths) / len(lengths) if lengths else DEFAULT_AVERAGE_LENGTH
