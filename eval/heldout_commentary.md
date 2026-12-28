## Findings

The short version: **the rule chose B, so the defaults now fill the token budget and still do not
rerank.** All three candidates beat the old default A on correctness. B is the cheapest of them,
and neither C nor D passed against it.

### What the rule did and did not settle

- **D has the highest mean (4.52) and was not chosen.** D − B is +0.220 with an interval of
  [+0.000, +0.460]: the lower end sits exactly on 0, and the rule asks for an interval above 0.
  This is as close to passing as a comparison can be without passing. It does not say that the
  reranker adds nothing once the budget is filled. It says this set could not show it.
- **B and C cannot be told apart** (C − B: −0.060 [−0.300, +0.160]). B needs no further request
  and no wait but gives the model about 3,400 more tokens to read; C keeps the context small and
  asks the reranker. The order of the two was fixed before the measurement.
- **Filling the budget was a finding after the fact in sprint 18**, on the 50 golden questions.
  It holds on questions it was not found on. What was measured here (the graph additions plus
  further results) is not what sprint 18 measured (further results without the graph).

### Flow questions

Five questions, so these are cases and not a rate.

- Mean correctness 3.60 (A), 4.30 (B), 4.00 (C), 4.60 (D).
- **h12** (items of an `EventSourceResponse` on their way to the client) failed in A because none
  of the code of its key points was in the context (2.0, points 0.00). With the budget filled more
  of it was there (0.60) and the answer scored 4.0; in D all of it was (1.00), the score stayed
  4.0 and the answer was cut at the 2,000 token limit of `ANSWER_MAX_TOKENS`.
- **h13** (`url_path_for` through included routers) went from 3.5 to 5.0 with the budget filled
  (points 0.60 → 0.80), and **h15** from 3.5 to 4.0 (0.80 → 1.00).
- **h11** scored 4.0 in all four with the same 0.80 of its key points. **h14** had all of its code
  everywhere and lost half a point in B in one of the two scorings.
- On the golden set flow questions were the weakest type (2.90, sprint 17), with 44% of the code
  of the key points in the context. Here A already scores 3.60 and the two sets are not
  comparable in level (see the limits), so this does not say that flow questions are solved.

### What the larger context costs

- **Money:** a Haiku answer goes from $0.0014 to $0.0022. The prompt grows by about 5,850 tokens
  (8,132 → 13,984), which at Sonnet 5.6's list price of $2 per million input tokens is about
  $0.012 more for a final answer.
- **Citations:** more blocks in the context, slightly worse citing. The citation score went from
  4.66 to 4.46 and 2 of 259 citations point outside the context (0 of 193 before).
- **Where it did not help:** two answers scored lower in B than in A (h14, h16), each by the
  judge's wish for a detail the answer left out. **h18** (which callables the class-based
  dependency tests pass to `Depends`) had none of the lines of its key points in the context of
  any of the four: a search failure that neither change repairs.

### The reranker stays off

`rag context`, `rag ask` and the API do not rerank at all: `RERANK_ENABLED` changes `rag search`
and `rag eval` only, and using the reranker for answers would take a code change. What it would
cost per new question: one more request to Voyage of about 17,900 tokens (the first 200 million
tokens of `rerank-3` are free for an account) and 0.54 s at the median, 0.96 s at the 95th
percentile, measured from the machine that ran the evaluation.

## Limits

- **25 questions, one repository.** An interval of this size passes a real gain of +0.25 only
  about one time in three (an estimate made before the measurement).
- **The level of the scores is not comparable with the golden set.** These questions are narrower,
  retrieval finds them more easily (every one has an expected file in the top 10), and a score is
  the mean of two scorings. Only the differences between the four columns mean something.
- **The set is not a random sample of what a user would ask.** Its writer was steered away from
  the places the golden set already covers.
- The judge, the answering model and the writers of the questions and key points are all Claude
  models, and no human scored anything.
- The three comparisons are not corrected for being three.
- **This set has now been used once.** A further decision on it (the reranker on top of the filled
  budget, for example) is a second look at the same questions, and weaker for it.
