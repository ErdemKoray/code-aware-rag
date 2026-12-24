# Vector index of FastAPI

The first complete index (sprint 08): every chunk of the pinned FastAPI clone, embedded with
`voyage-code-3` and stored in a local Qdrant collection. Written by hand from the output of
`rag index`; the token and time figures cannot be regenerated without paying for the run again.

- Repository: `fastapi@f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007` (668 files)
- Collection `chunks`: one named dense vector (`dense`, 1024 numbers, cosine); local Qdrant (qdrant-client 1.21.0)

## Result

| Measure | Value |
|---|---:|
| Chunks | 5,604 |
| Points in the collection | **5,604** (equal to the chunks) |
| Embedding model | `voyage-code-3` (all points) |
| Estimated tokens of all chunks (`rag embed-estimate`) | 890,189 |
| Tokens the service counted, last run (5,028 chunks) | 720,606 in 309 requests |
| Tokens of the other 576 chunks (earlier runs, not logged) | about 162,000 (estimate; the estimate was 0.8 % above the real count on the last run) |
| Tokens in all, about | 883,000 |
| Cost at list price (USD 0.18 per million tokens; a real charge, see below) | about $0.16 |
| Time of the last run | 7,361 s (2 h 3 min) |

The index was built in four runs: three interrupted on purpose (to fix the request size and spacing, see
`notes/sprint-08.md`, G18 and G19) and a last one that finished. Each run continued where the one before
had stopped and embedded no chunk twice (that is what the resume check is for). Tokens spent on probing the
rate limits are not in the figures (about 40,000 more, about a cent). The run was **paid for**: `voyage-code-3` has
no free tokens and the account dashboard shows the charge. The dollar figure above is the list price computed from
the token count (about $0.17 with the probes); the dashboard has the exact amount. (An earlier version of this
report said the free allowance might cover it; that was an unverified assumption and was wrong. Having no payment
method only sets the rate limits below, not the price.)

## What is in it

| Kind | Points |
|---|---:|
| function | 3,978 |
| module | 889 |
| method | 354 |
| class | 277 |
| class_header | 106 |

| Origin | Points |
|---|---:|
| test files (`is_test`) | 4,926 (88 %) |
| other files | 678 (12 %) |

Seven in eight points are chunks of test files, which the project chose to index (S01 K4). The
`--no-tests` option of `rag index` and `rag search` is there to measure what that does to retrieval.

## Rate limits met on the way

The account has no payment method: 3 requests and 10,000 tokens a minute (`VOYAGE_REQUESTS_PER_MINUTE`,
`VOYAGE_TOKENS_PER_MINUTE`). A request of 8,000 tokens was refused on an empty window, so a request takes at
most a third of a minute's tokens; the service refused the fourth request of a burst, so requests are spread
evenly (20 s apart). The last run still met 60 answers of 429 (one in every four requests, each tried again
after a short wait) and ran at about 6,000 tokens a minute. With a payment method (2,000 requests and
3,000,000 tokens a minute) the same index takes minutes.
