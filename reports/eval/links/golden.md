# Calls, endpoints, SQL and links: the golden set

Made by `python -m coderag.eval.links`; what is labelled and how it is compared is in [eval/README.md](../../../eval/README.md). The repositories of the golden set. The linker was written with them in sight; the labels name the endpoint of every call the extractor gave, and come from sessions that did not see the linker.

Extractors and linker as of `f1cadc9`.

## Links from a call to its endpoint

Goal: at most 2% wrong, at least 90% found. Reached: 0.0% wrong, 98.4% found.

| Repository | Wrong | Found | Found where the call is right | Ambiguous calls | with the right one among them |
|---|---:|---:|---:|---:|---:|
| tempo | 0/65 (0%) | 65/65 (100%) | – | 0 | 0 |
| openstudy | 0/60 (0%) | 60/62 (97%) | – | 0 | 0 |
| **All** | 0/125 (0%) | 125/127 (98%) | – | 0 | 0 |

| The label says | The linker says | Calls |
|---|---|---:|
| endpoint | matched | 125 |
| endpoint | unmatched: open | 2 |
| external | unmatched: external | 1 |
| unknown | unmatched: open | 6 |

| Repository | Call | Error | Label | Linker |
|---|---|---|---|---|
| openstudy | `web/src/components/files/file-viewer.tsx:156` | not found | app/routers/files.py:279 | unmatched: open |
| openstudy | `web/src/lib/queries.ts:628` | not found | app/routers/files.py:315 | unmatched: open |

## What the coverage report says

Without the calls of tests. A wrapper is a call whose path is a parameter of the function around it: what calls the function is counted.

| Repository | Calls | Matched | Ambiguous | `external` | `no_endpoints` | `open` | Wrappers |
|---|---:|---:|---:|---:|---:|---:|---:|
| tempo | 65 | 65/65 (100%) | 0 | 0 | 0 | 0 | 1 |
| openstudy | 63 | 60/63 (95%) | 0 | 1 | 0 | 2 | 7 |
| bucketwise | 32 | 0/32 (0%) | 0 | 0 | 32 | 0 | 3 |
