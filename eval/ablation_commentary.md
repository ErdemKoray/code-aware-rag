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
