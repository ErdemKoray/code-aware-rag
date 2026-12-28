# Judge reliability

How far the LLM judge can be trusted, computed from saved runs with no human scores. Consistency and agreement are the quadratic weighted kappa (agreement beyond chance, close misses count less) and the share of scores at most one point apart; the signals that need no model are compared by Spearman rank correlation. Thresholds: kappa >= 0.6, within one >= 85%, |rho| >= 0.3.

The judges and the answering model are all Claude models: a judge may prefer the wording or the habits of its own family, and agreement between two Claude judges does not show that either is right. The signals that need no model are the check against that.

## Run 20261228-133354-hybrid-66c2fab

Answers by `claude-haiku-5-5`; judges: `claude-haiku-5-5`.

### Consistency: `claude-haiku-5-5` scored the same answers twice

| Criterion | Answers | Same score | Within 1 | Mean abs diff | Kappa (w) | Spearman |
|---|---:|---:|---:|---:|---:|---:|
| correctness | 50 | 84% | 100% | 0.16 | 0.94 | 0.94 |
| groundedness | 50 | 70% | 100% | 0.30 | 0.39 | 0.39 |
| citations | 50 | 86% | 100% | 0.14 | 0.70 | 0.72 |

### `claude-haiku-5-5` against signals that need no model

| Criterion | Signal | Expected sign | Answers | Spearman | |rho| >= 0.3 |
|---|---|---|---:|---:|---:|
| correctness | key points mentioned (share) | positive | 50 | 0.50 | yes |
| correctness | expected files in the context (share) | positive | 50 | 0.60 | yes |
| correctness | key points whose code is in the context (share) | positive | 0 | n/a | n/a |
| groundedness | identifiers in backticks that are in the context (share) | positive | 0 | n/a | n/a |
| groundedness | invalid citations (share of the answer's citations) | negative | 50 | n/a | n/a |
| citations | valid citations (share of the answer's citations) | positive | 50 | n/a | n/a |
| citations | answer without any citation (0 or 1) | negative | 50 | n/a | n/a |

## Run 20261228-140306-hybrid-a2acde3

Answers by `claude-haiku-5-5`; judges: `claude-haiku-5-5`.

### Consistency: `claude-haiku-5-5` scored the same answers twice

| Criterion | Answers | Same score | Within 1 | Mean abs diff | Kappa (w) | Spearman |
|---|---:|---:|---:|---:|---:|---:|
| correctness | 50 | 80% | 100% | 0.20 | 0.92 | 0.92 |
| groundedness | 50 | 82% | 98% | 0.20 | 0.41 | 0.48 |
| citations | 50 | 80% | 100% | 0.20 | 0.63 | 0.64 |

### `claude-haiku-5-5` against signals that need no model

| Criterion | Signal | Expected sign | Answers | Spearman | |rho| >= 0.3 |
|---|---|---|---:|---:|---:|
| correctness | key points mentioned (share) | positive | 50 | 0.41 | yes |
| correctness | expected files in the context (share) | positive | 50 | 0.60 | yes |
| correctness | key points whose code is in the context (share) | positive | 50 | 0.87 | yes |
| groundedness | identifiers in backticks that are in the context (share) | positive | 50 | 0.15 | no |
| groundedness | invalid citations (share of the answer's citations) | negative | 50 | n/a | n/a |
| citations | valid citations (share of the answer's citations) | positive | 50 | n/a | n/a |
| citations | answer without any citation (0 or 1) | negative | 50 | n/a | n/a |

## Run 20261228-141752-hybrid-72f03fd

Answers by `claude-sonnet-5-6`; judges: `claude-sonnet-5-6`, `claude-haiku-5-5`.

### Agreement: `claude-sonnet-5-6` and `claude-haiku-5-5` on the same answers

| Criterion | Answers | Same score | Within 1 | Mean abs diff | Kappa (w) | Spearman |
|---|---:|---:|---:|---:|---:|---:|
| correctness | 50 | 76% | 100% | 0.24 | 0.91 | 0.90 |
| groundedness | 50 | 80% | 100% | 0.20 | -0.04 | -0.07 |
| citations | 50 | 38% | 100% | 0.62 | -0.04 | -0.17 |

### `claude-sonnet-5-6` against signals that need no model

| Criterion | Signal | Expected sign | Answers | Spearman | |rho| >= 0.3 |
|---|---|---|---:|---:|---:|
| correctness | key points mentioned (share) | positive | 50 | 0.41 | yes |
| correctness | expected files in the context (share) | positive | 50 | 0.61 | yes |
| correctness | key points whose code is in the context (share) | positive | 50 | 0.87 | yes |
| groundedness | identifiers in backticks that are in the context (share) | positive | 50 | n/a | n/a |
| groundedness | invalid citations (share of the answer's citations) | negative | 50 | 0.04 | no |
| citations | valid citations (share of the answer's citations) | positive | 50 | -0.04 | no |
| citations | answer without any citation (0 or 1) | negative | 50 | n/a | n/a |

### `claude-haiku-5-5` against signals that need no model

| Criterion | Signal | Expected sign | Answers | Spearman | |rho| >= 0.3 |
|---|---|---|---:|---:|---:|
| correctness | key points mentioned (share) | positive | 50 | 0.48 | yes |
| correctness | expected files in the context (share) | positive | 50 | 0.59 | yes |
| correctness | key points whose code is in the context (share) | positive | 50 | 0.89 | yes |
| groundedness | identifiers in backticks that are in the context (share) | positive | 50 | n/a | n/a |
| groundedness | invalid citations (share of the answer's citations) | negative | 50 | -0.09 | no |
| citations | valid citations (share of the answer's citations) | positive | 50 | 0.03 | no |
| citations | answer without any citation (0 or 1) | negative | 50 | n/a | n/a |
