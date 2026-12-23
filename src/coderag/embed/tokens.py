"""Token estimates for embedding texts, without calling anything (decision E5, revised in step 8).

The model's own tokenizer is not shipped with this project and counting through the API costs a
request. A text is cut into pieces: a run of letters or of digits counts one piece for every four
characters (at least one), any other visible character one piece, white space none. Tokens are
the pieces divided by a number measured against the service:

- `estimate_tokens` is the best guess, for reports and costs;
- `budget_tokens` is a high guess, for sizing requests under the limits of the service.

Both numbers were measured on 120 real chunks (`eval/token_calibration.json`): a first guess
by UTF-8 size was 67% too high and swung between 3.5 and 8.6 bytes a token, because indented code
has a lot of white space that costs no tokens; counting pieces swings far less. A test checks the
estimate against the measured counts.
"""

import math
import re

# Pieces per token over all measured requests (fitted on the first sample, the second sample
# of 80 chunks was then predicted within 1%).
PIECES_PER_TOKEN = 1.44
# Below the lowest ratio of any measured request (1.31): a request is sized as if its tokens were
# as many as the worst measured case.
BUDGET_PIECES_PER_TOKEN = 1.2

_RUN = re.compile(r"[A-Za-z]+|\d+|[^\sA-Za-z\d]")
_CHARACTERS_PER_PIECE = 4


def count_pieces(text: str) -> int:
    """How many pieces a text has (see the module doc)."""
    total = 0
    for run in _RUN.findall(text):
        total += math.ceil(len(run) / _CHARACTERS_PER_PIECE) if run[0].isalnum() else 1
    return total


def estimate_tokens(text: str) -> int:
    """About how many tokens the model counts in text."""
    return math.ceil(count_pieces(text) / PIECES_PER_TOKEN)


def budget_tokens(text: str) -> int:
    """A count that is meant to be at least what the model counts, for sizing requests."""
    return math.ceil(count_pieces(text) / BUDGET_PIECES_PER_TOKEN)
