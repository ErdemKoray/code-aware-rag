## Findings

The short version: **on answer correctness this set does not show that the structured pipeline
beats the fixed-size baseline.** The default (4) and the baseline (1) both score 3.42. The
structure does show up in retrieval (MRR +0.14) and in which files reach the context (context
recall +0.12), but not in the judged answers.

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

Not run yet: the rerank calls for these 50 questions are not in the cache and would take the
Voyage tokens of the sprint past the approved amount.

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
- **The three highest correctness scores are the three budget-filled controls** (3.62 to 3.70),
  including the fixed-size one. The amount of relevant text in the context mattered more than any
  of the four techniques compared.
- By question type (10 questions each, so only a hint): flow and multi-file questions stay the
  hardest in every configuration (2.5 to 3.5). With the budget filled, fixed-size chunks do well
  on definition and how-it-works questions and AST chunks on flow and multi-file ones.

The default settings were not changed: `3b` was added after the first results were seen, and
choosing new settings on these same 50 questions would need a check this sprint does not have.
