# Ablation

The 50 golden questions asked of each configuration: retrieval measures on the 10 results of its search, a context packed within 8000 tokens, an answer by `claude-haiku-5-5` from that context and a score by the judge (`claude-haiku-5-5`). Made by `rag ablation`; the runs are in [eval/ablation/](eval/ablation/).

- Repository: `fastapi@f5c6e9b4f9cadc1bf0f9a1fd672e621206b63007`
- Golden set: sha256 `fb94b04485b548d8`

## Results

| Configuration | Hit@5 | Hit@10 | Recall@10 | MRR | Context recall | Key points in context | Context tokens | Correctness (1-5) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1. fixed-size chunks, dense | 41/50 | 44/50 | 0.775 | 0.724 | 0.775 | 0.647 | 5,299 | 3.42 |
| 2. AST chunks, dense | 43/50 | 46/50 | 0.780 | 0.810 | 0.780 | 0.590 | 2,274 | 3.22 |
| 3. AST chunks, hybrid | 46/50 | 47/50 | 0.797 | 0.863 | 0.797 | 0.580 | 3,244 | 3.28 |
| 4. AST chunks, hybrid, graph (default) | 46/50 | 47/50 | 0.797 | 0.863 | 0.898 | 0.641 | 4,958 | 3.42 |
| 5. 4 + rerank | 46/50 | 48/50 | 0.848 | 0.853 | 0.908 | 0.710 | 5,136 | 3.68 |

Hit@k and recall@10 are about the files of the first k chunks; context recall is the share of the expected files with a block in the context; key points in context is the share of a correct answer's facts whose code is there.

## Control: the same amount of text

Without the graph a context holds the first 10 results only, so fixed-size chunks bring about twice the text of AST chunks. Here the budget is filled with results. `3b` was added after the first results were seen.

| Configuration | Hit@5 | Hit@10 | Recall@10 | MRR | Context recall | Key points in context | Context tokens | Correctness (1-5) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| 1b. fixed-size chunks, dense, budget filled | 41/50 | 44/50 | 0.775 | 0.724 | 0.847 | 0.696 | 7,935 | 3.62 |
| 2b. AST chunks, dense, budget filled | 43/50 | 46/50 | 0.780 | 0.810 | 0.865 | 0.718 | 7,486 | 3.70 |
| 3b. AST chunks, hybrid, budget filled | 46/50 | 47/50 | 0.797 | 0.863 | 0.892 | 0.706 | 7,967 | 3.64 |

## What each step adds

Mean paired difference over the questions, with the 95% bootstrap interval (10,000 resamples, fixed seed). An interval that holds 0 does not tell the two apart.

| Step | Recall@10 | MRR | Context recall | Key points in context | Correctness |
|---|---:|---:|---:|---:|---:|
| 1 → 2: AST chunks instead of fixed-size | +0.005 [-0.055, +0.075] | +0.086 [-0.009, +0.184] | +0.005 [-0.055, +0.075] | -0.057 [-0.114, +0.002] | -0.200 [-0.440, +0.040] |
| 2 → 3: adding the sparse channel (hybrid) | +0.017 [-0.045, +0.077] | +0.053 [-0.016, +0.128] | +0.017 [-0.045, +0.077] | -0.010 [-0.061, +0.039] | +0.060 [-0.180, +0.300] |
| 3 → 4: adding graph expansion | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] | +0.102 [+0.045, +0.168] | +0.061 [+0.032, +0.096] | +0.140 [-0.060, +0.360] |
| 4 → 5: adding the reranker | +0.052 [-0.002, +0.113] | -0.009 [-0.065, +0.046] | +0.010 [-0.030, +0.050] | +0.069 [+0.032, +0.109] | +0.260 [+0.040, +0.480] |
| 1 → 4: all three together (the default against the baseline) | +0.022 [-0.065, +0.108] | +0.138 [+0.025, +0.251] | +0.123 [+0.043, +0.208] | -0.006 [-0.085, +0.076] | +0.000 [-0.340, +0.340] |
| 1b → 2b: AST chunks instead of fixed-size, budget filled | +0.005 [-0.055, +0.075] | +0.086 [-0.009, +0.184] | +0.018 [-0.015, +0.053] | +0.022 [-0.026, +0.070] | +0.080 [-0.140, +0.300] |
| 2b → 3b: adding the sparse channel, budget filled | +0.017 [-0.045, +0.077] | +0.053 [-0.016, +0.128] | +0.027 [-0.027, +0.087] | -0.012 [-0.060, +0.036] | -0.060 [-0.260, +0.120] |
| 4 → 3b: more search results instead of graph additions | +0.000 [+0.000, +0.000] | +0.000 [+0.000, +0.000] | -0.007 [-0.050, +0.032] | +0.065 [+0.020, +0.109] | +0.220 [-0.020, +0.460] |

| Step | Questions hit@10 | Correctness higher | lower | same |
|---|---:|---:|---:|---:|
| 1 → 2: AST chunks instead of fixed-size | +2 | 4 | 14 | 32 |
| 2 → 3: adding the sparse channel (hybrid) | +1 | 11 | 11 | 28 |
| 3 → 4: adding graph expansion | +0 | 12 | 8 | 30 |
| 4 → 5: adding the reranker | +1 | 16 | 6 | 28 |
| 1 → 4: all three together (the default against the baseline) | +3 | 11 | 13 | 26 |
| 1b → 2b: AST chunks instead of fixed-size, budget filled | +2 | 10 | 8 | 32 |
| 2b → 3b: adding the sparse channel, budget filled | +1 | 5 | 7 | 38 |
| 4 → 3b: more search results instead of graph additions | +0 | 14 | 6 | 30 |

## Correctness by question type

| Configuration | definition | how_it_works | flow | dependencies | multi_file |
|---|---:|---:|---:|---:|---:|
| 1. fixed-size chunks, dense | 4.00 | 4.00 | 2.60 | 3.50 | 3.00 |
| 2. AST chunks, dense | 4.10 | 3.50 | 2.50 | 3.40 | 2.60 |
| 3. AST chunks, hybrid | 4.00 | 3.40 | 3.00 | 3.20 | 2.80 |
| 4. AST chunks, hybrid, graph (default) | 4.30 | 3.50 | 3.00 | 3.40 | 2.90 |
| 5. 4 + rerank | 4.40 | 3.60 | 2.80 | 3.80 | 3.80 |
| 1b. fixed-size chunks, dense, budget filled | 4.50 | 4.20 | 2.70 | 3.60 | 3.10 |
| 2b. AST chunks, dense, budget filled | 4.30 | 4.00 | 3.10 | 3.60 | 3.50 |
| 3b. AST chunks, hybrid, budget filled | 4.20 | 3.90 | 3.10 | 3.70 | 3.30 |

## Other answer measures

A failure is an answer with correctness 3 or less: a search failure when less than half of its key points had their code in the context, a generation failure otherwise. The groundedness and citation scores are saturated on this set ([judge-reliability.md](judge-reliability.md)).

| Configuration | Groundedness | Citation score | Invalid citations | Said not found | Search failures | Generation failures | Unscored |
|---|---:|---:|---:|---:|---:|---:|---:|
| 1. fixed-size chunks, dense | 4.74 | 4.44 | 6/428 | 2 | 16 | 7 | 0 |
| 2. AST chunks, dense | 4.78 | 4.48 | 4/366 | 2 | 16 | 12 | 0 |
| 3. AST chunks, hybrid | 4.76 | 4.38 | 3/380 | 1 | 17 | 12 | 0 |
| 4. AST chunks, hybrid, graph (default) | 4.80 | 4.48 | 0/412 | 1 | 14 | 13 | 0 |
| 5. 4 + rerank | 4.74 | 4.42 | 8/465 | 0 | 12 | 10 | 0 |
| 1b. fixed-size chunks, dense, budget filled | 4.58 | 4.28 | 3/421 | 1 | 14 | 8 | 0 |
| 2b. AST chunks, dense, budget filled | 4.62 | 4.32 | 8/446 | 1 | 11 | 9 | 0 |
| 3b. AST chunks, hybrid, budget filled | 4.72 | 4.52 | 5/474 | 0 | 11 | 11 | 0 |

## Limits

- **50 questions about one repository.** A difference of a few questions is within the noise; read the intervals, not the last digit.
- **The settings were chosen on the same questions.** The fusion weights, the test weight, the number of results and of graph additions, the token budget and the reranker's candidates were all tuned on this golden set (sprints 12 to 14), so the configurations that use them are favoured over the baseline, which was not tuned at all. These questions are not held out; a held-out set came in sprint 19 ([heldout.md](heldout.md)).
- **The judge is of the same family as the writer.** Answers are by `claude-haiku-5-5`, judged by `claude-haiku-5-5`, and a Claude model also wrote the key points. One scoring per answer; scoring the same answers twice agreed with a weighted kappa of about 0.92 ([judge-reliability.md](judge-reliability.md)). No human scored anything.
- **One baseline.** Fixed-size chunks of about 500 tokens without overlap; another size, an overlap or a splitter that looks for blank lines could do better.

## Findings

The short version: **the structured pipeline retrieves better; what the answers follow is how
much of the code that answers the question reaches the context.** The structure shows up in the
ranking (MRR 0.72 → 0.86) and in the files the context holds (context recall 0.78 → 0.90), yet
the default (4) and the fixed-size baseline (1) both score 3.42. What moved the score was getting
more of the relevant code in: filling the budget (3.62 to 3.70) or reordering with the reranker
(3.68).

### 1 → 2: AST chunks instead of fixed-size

AST chunks rank the right file higher (MRR 0.72 → 0.81, hit@5 41 → 43), yet the answers score
lower (3.42 → 3.22; 4 questions up, 14 down; the interval still holds 0). The likely reason is
size, not structure: ten AST chunks are 2,274 tokens of context, ten fixed-size pieces 5,299, so
the baseline shows the model more of the code (key points in context 0.65 against 0.59). With the
budget filled for both (1b → 2b) the order turns round, 3.62 against 3.70, which is within the
noise (10 up, 8 down). So the chunking by itself makes no measurable difference to the answers
here.

### 2 → 3: adding the sparse channel

Better ranking (MRR +0.05, three more questions with a hit at 5) and no measurable change in the
context or the answers (11 up, 11 down). With the budget filled (2b → 3b) the answers are the
same as well (3.70 and 3.64). The golden questions are written in prose, which is the dense
channel's ground; exact identifier lookups, where the words help most, are few among them.

### 3 → 4: adding graph expansion

It cannot change the retrieval measures (the search is the same). It brings more of the expected
files into the context (context recall 0.80 → 0.90) and more of the code that shows the key
points (0.58 → 0.64). Correctness rises by 0.14 (12 up, 8 down), with an interval that holds 0.

### 4 → 5: adding the reranker

The largest step of the chain: more of the code that shows the key points (0.64 → 0.71) in a
context of nearly the same size (4,958 → 5,136 tokens), and correctness 3.42 → 3.68 (16 up, 6
down). Both intervals are above 0. The retrieval measures are mixed (recall@10 +0.05, hit@10 one
more question, MRR −0.01), which is why sprint 13, which looked at retrieval only, left the
reranker off. The gain is mostly on multi-file questions (2.9 → 3.8). Fixed-size chunks with the
reranker were not measured, so this does not say that the reranker needs AST chunks.

## Unexpected results

- **The default leaves about 3,000 of its 8,000 tokens unused** (4,958 on average): it takes 10
  results and at most 2 graph additions for each, and stops.
- **More search results beat the graph additions.** `3b` fills the budget with hybrid results
  and no graph: more key points in context (0.71 against 0.64, interval above 0), the same
  context recall, and 3.64 against 3.42 (14 up, 6 down; the interval just holds 0). This does not
  say that the graph is useless: it was compared at its own, smaller, context size, and a pack
  that has both the graph additions and more results has not been measured. It does say that the
  defaults of sprint 14, chosen by context recall of files, are probably not the best for
  answers.
- **Four configurations stand close together at the top** (3.62 to 3.70): the three
  budget-filled controls, the fixed-size one included, and the reranker. None of AST chunks,
  hybrid search or graph expansion shows a gain in correctness whose interval is above 0.
- **The reranker is off by default** (`RERANK_ENABLED`), from a decision of sprint 13 on
  retrieval measures. These answers speak for it; the default was not changed here.
- By question type (10 questions each, so only a hint): flow and multi-file questions stay the
  hardest in every configuration (2.5 to 3.5). With the budget filled, fixed-size chunks do well
  on definition and how-it-works questions and AST chunks on flow and multi-file ones.

The default settings were not changed. **"Fill the budget" is a finding made after the fact, on
the same 50 questions, and it is not verified:** `3b` was added after the first results were
seen. A held-out set of new questions is needed before either it or the reranker becomes a
default.

Since sprint 19 the default does fill the budget, decided on a held-out set
([heldout.md](heldout.md)). "Default" on this page means the default of sprint 18.
