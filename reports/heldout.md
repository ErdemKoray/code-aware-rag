# Held-out evaluation

25 questions that no setting was chosen on ([eval/heldout.jsonl](../eval/heldout.jsonl)), asked of four settings of the pipeline: answers by `claude-haiku-5-5`, scored 2 times each by the judge (`claude-haiku-5-5`), a context packed within 8000 tokens. Made by `rag heldout`; the runs are in [eval/heldout/](eval/heldout/).

- Repository: `fastapi@f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007`
- Held-out set: sha256 `13fcab3aa9c8e768`

## The rule, written before the measurement

- **Measure:** the paired difference of correctness over the questions, a question's score being the mean of the judge's scorings; 95% bootstrap interval (10,000 resamples, fixed seed). A comparison *passes* when the whole interval is above 0.
- **Candidates:** B, C and D are each compared with the default A. If none passes, the defaults stay.
- **Several pass:** start with the cheapest that passed (B, then C, then D); move to a dearer one that passed only if it also passes against the one held.
- Nothing else decides: retrieval, context and type measures are reported, not used. The three comparisons are not corrected for being three.

## Results

| Configuration | Hit@5 | Hit@10 | Recall@10 | MRR | Context recall | Key points in context | Context tokens | Correctness (1-5) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| A. default | 23/25 | 25/25 | 0.940 | 0.887 | 0.960 | 0.782 | 4,525 | 3.98 |
| B. budget filled | 23/25 | 25/25 | 0.940 | 0.887 | 1.000 | 0.866 | 7,971 | 4.30 |
| C. rerank | 25/25 | 25/25 | 0.980 | 0.930 | 0.980 | 0.840 | 4,548 | 4.24 |
| D. rerank + budget filled | 25/25 | 25/25 | 0.980 | 0.930 | 1.000 | 0.890 | 7,949 | 4.52 |

## Differences

Mean paired difference over the questions, with the 95% bootstrap interval. `D − B` and `D − C` are shown for what the second change adds to the first.

|  | Recall@10 | MRR | Context recall | Key points in context | Correctness | Context tokens |
|---|---:|---:|---:|---:|---:|---:|
| B − A | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] | +0.040 [+0.000, +0.100] | +0.084 [+0.032, +0.150] | +0.320 [+0.040, +0.620] | +3,446 |
| C − A | +0.040 [+0.000, +0.100] | +0.043 [-0.080, +0.170] | +0.020 [+0.000, +0.060] | +0.058 [+0.018, +0.104] | +0.260 [+0.080, +0.480] | +23 |
| D − A | +0.040 [+0.000, +0.100] | +0.043 [-0.080, +0.170] | +0.040 [+0.000, +0.100] | +0.108 [+0.034, +0.204] | +0.540 [+0.220, +0.880] | +3,424 |
| D − B | +0.040 [+0.000, +0.100] | +0.043 [-0.080, +0.170] | +0.000 [+0.000, +0.000] | +0.024 [-0.020, +0.070] | +0.220 [+0.000, +0.460] | -22 |
| D − C | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] | +0.020 [+0.000, +0.060] | +0.050 [+0.008, +0.110] | +0.280 [+0.100, +0.480] | +3,401 |

|  | Correctness higher | lower | same |
|---|---:|---:|---:|
| B − A | 7 | 2 | 16 |
| C − A | 7 | 1 | 17 |
| D − A | 9 | 2 | 14 |
| D − B | 7 | 3 | 15 |
| D − C | 8 | 1 | 16 |

## Decision

- B − A: +0.320 [+0.040, +0.620]: passes
- C − A: +0.260 [+0.080, +0.480]: passes
- D − A: +0.540 [+0.220, +0.880]: passes
- C − B: -0.060 [-0.300, +0.160]: does not pass
- D − B: +0.220 [+0.000, +0.460]: does not pass

**Chosen: B (budget filled).**

## Correctness by question type

| Configuration | definition | how_it_works | flow | dependencies | multi_file |
|---|---:|---:|---:|---:|---:|
| A. default | 4.60 | 4.20 | 3.60 | 3.60 | 3.90 |
| B. budget filled | 4.70 | 4.20 | 4.30 | 3.70 | 4.60 |
| C. rerank | 4.60 | 4.30 | 4.00 | 4.20 | 4.10 |
| D. rerank + budget filled | 4.60 | 4.60 | 4.60 | 4.40 | 4.40 |

## Flow questions

Correctness, and in brackets the share of the key points whose code was in the context.

| Question | A (default) | B (budget filled) | C (rerank) | D (rerank + budget filled) |
|---|---:|---:|---:|---:|
| h11 | 4.0 (0.80) | 4.0 (0.80) | 4.0 (0.80) | 4.0 (0.80) |
| h12 | 2.0 (0.00) | 4.0 (0.60) | 3.0 (0.40) | 4.0 (1.00) |
| h13 | 3.5 (0.60) | 5.0 (0.80) | 3.5 (0.80) | 5.0 (1.00) |
| h14 | 5.0 (1.00) | 4.5 (1.00) | 5.0 (1.00) | 5.0 (1.00) |
| h15 | 3.5 (0.80) | 4.0 (1.00) | 4.5 (1.00) | 5.0 (1.00) |

## Other answer measures

A failure is an answer with correctness 3 or less: a search failure when less than half of its key points had their code in the context, a generation failure otherwise. The groundedness and citation scores are saturated on this set ([judge-reliability.md](judge-reliability.md)).

| Configuration | Groundedness | Citation score | Invalid citations | Said not found | Search failures | Generation failures | Unscored |
|---|---:|---:|---:|---:|---:|---:|---:|
| A. default | 4.70 | 4.66 | 0/193 | 1 | 3 | 5 | 0 |
| B. budget filled | 4.68 | 4.46 | 2/259 | 0 | 1 | 3 | 0 |
| C. rerank | 4.80 | 4.62 | 3/234 | 0 | 2 | 4 | 0 |
| D. rerank + budget filled | 4.76 | 4.66 | 2/235 | 0 | 1 | 2 | 0 |

## What a question costs

Means over the questions. The rerank latency is that of the one extra request, measured from the machine that ran the evaluation.

|  | Context tokens | Answer cost (list price) | Rerank tokens per question | Rerank latency p50 / p95 |
|---|---:|---:|---:|---:|
| A (default) | 4,525 | $0.0014 | – | – |
| B (budget filled) | 7,971 | $0.0022 | – | – |
| C (rerank) | 4,548 | $0.0015 | 17,925 | 0.54 s / 0.96 s |
| D (rerank + budget filled) | 7,949 | $0.0022 | 17,925 | 0.54 s / 0.96 s |
