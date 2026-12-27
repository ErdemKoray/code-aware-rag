# Hybrid retrieval: sweep of the fusion settings

30 golden questions, g01-g30; the candidates of each channel are the top 50. Objective = MRR + Recall@10 (both over all questions). *Smooth* is the objective averaged with the settings one step away on each axis of the grid; the settings are ranked by it, so a lone peak loses to a plateau. The dense weight is 1 throughout.

## References

| Setting | MRR | Recall@5 | Recall@10 | Hit@5 | Hit@10 | Objective |
|---|---:|---:|---:|---:|---:|---:|
| dense only | 0.764 | 0.669 | 0.728 | 25 | 26 | 1.492 |
| sparse only | 0.516 | 0.442 | 0.569 | 18 | 22 | 1.085 |
| RRF k=60, equal weights | 0.716 | 0.661 | 0.778 | 25 | 28 | 1.493 |

## The 12 best settings by the smooth objective

| Setting | MRR | Recall@5 | Recall@10 | Hit@5 | Hit@10 | Objective | Smooth | Obj. g01-g15 | Obj. g16-g30 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| k=5 sparse=0.5 test=0.7 depth=50 | 0.864 | 0.753 | 0.778 | 27 | 28 | 1.642 | 1.620 | 1.678 | 1.607 |
| k=10 sparse=0.5 test=0.7 depth=50 | 0.861 | 0.728 | 0.769 | 27 | 27 | 1.631 | 1.618 | 1.722 | 1.539 |
| k=3 sparse=0.5 test=0.7 depth=50 | 0.860 | 0.753 | 0.778 | 27 | 28 | 1.638 | 1.617 | 1.669 | 1.607 |
| k=3 sparse=0.25 test=0.5 depth=50 | 0.858 | 0.753 | 0.769 | 27 | 27 | 1.628 | 1.617 | 1.672 | 1.583 |
| k=5 sparse=0.25 test=0.5 depth=50 | 0.858 | 0.728 | 0.769 | 27 | 27 | 1.628 | 1.614 | 1.672 | 1.583 |
| k=10 sparse=0.25 test=0.5 depth=50 | 0.856 | 0.694 | 0.769 | 26 | 27 | 1.625 | 1.612 | 1.672 | 1.578 |
| k=5 sparse=0.5 test=0.5 depth=50 | 0.833 | 0.761 | 0.778 | 27 | 28 | 1.611 | 1.612 | 1.689 | 1.533 |
| k=5 sparse=0.5 test=0.8 depth=50 | 0.853 | 0.753 | 0.778 | 27 | 27 | 1.631 | 1.609 | 1.689 | 1.572 |
| k=10 sparse=0.5 test=0.8 depth=50 | 0.861 | 0.728 | 0.769 | 27 | 27 | 1.631 | 1.608 | 1.678 | 1.583 |
| k=10 sparse=0.75 test=0.8 depth=50 | 0.844 | 0.744 | 0.778 | 27 | 28 | 1.621 | 1.608 | 1.689 | 1.554 |
| k=3 sparse=0.25 test=0.7 depth=50 | 0.833 | 0.694 | 0.769 | 26 | 27 | 1.602 | 1.607 | 1.665 | 1.539 |
| k=3 sparse=0.5 test=0.8 depth=50 | 0.833 | 0.719 | 0.778 | 26 | 27 | 1.611 | 1.606 | 1.683 | 1.539 |

## The shape of each axis

Mean objective over the grid with one value fixed.

**k**

| k | Mean objective | Best objective |
|---|---:|---:|
| 3 | 1.528 | 1.638 |
| 5 | 1.526 | 1.642 |
| 10 | 1.531 | 1.631 |
| 20 | 1.502 | 1.594 |
| 40 | 1.472 | 1.608 |
| 60 | 1.450 | 1.594 |
| 100 | 1.436 | 1.554 |

**Sparse weight**

| Sparse weight | Mean objective | Best objective |
|---|---:|---:|
| 0.25 | 1.554 | 1.628 |
| 0.5 | 1.552 | 1.642 |
| 0.75 | 1.539 | 1.623 |
| 1 | 1.480 | 1.564 |
| 1.5 | 1.335 | 1.425 |

**Test weight**

| Test weight | Mean objective | Best objective |
|---|---:|---:|
| 0.5 | 1.449 | 1.628 |
| 0.7 | 1.505 | 1.642 |
| 0.8 | 1.516 | 1.631 |
| 0.9 | 1.515 | 1.623 |
| 1 | 1.476 | 1.581 |

## The setting chosen, and its neighbours

Among the settings within 0.01 of the best smooth objective, the one nearest to plain RRF: **k=10 sparse=0.5 test=0.7 depth=50**. A setting is only worth using if the ones around it do about as well.

| Setting | MRR | Recall@5 | Recall@10 | Hit@5 | Hit@10 | Objective |
|---|---:|---:|---:|---:|---:|---:|
| chosen: k=10 sparse=0.5 test=0.7 depth=50 | 0.861 | 0.728 | 0.769 | 27 | 27 | 1.631 |
| k=5 sparse=0.5 test=0.7 depth=50 | 0.864 | 0.753 | 0.778 | 27 | 28 | 1.642 |
| k=20 sparse=0.5 test=0.7 depth=50 | 0.833 | 0.694 | 0.753 | 26 | 27 | 1.586 |
| k=10 sparse=0.25 test=0.7 depth=50 | 0.857 | 0.728 | 0.744 | 27 | 27 | 1.601 |
| k=10 sparse=0.75 test=0.7 depth=50 | 0.842 | 0.761 | 0.778 | 27 | 28 | 1.619 |
| k=10 sparse=0.5 test=0.5 depth=50 | 0.822 | 0.728 | 0.794 | 26 | 28 | 1.617 |
| k=10 sparse=0.5 test=0.8 depth=50 | 0.861 | 0.728 | 0.769 | 27 | 27 | 1.631 |

## One half against the other

| Chosen by | Setting | Obj. g01-g15 | Obj. g16-g30 | Obj. all |
|---|---|---:|---:|---:|
| best on g01-g15 | k=10 sparse=0.5 test=0.7 depth=50 | 1.722 | 1.539 | 1.631 |
| best on g16-g30 | k=3 sparse=0.5 test=0.7 depth=50 | 1.669 | 1.607 | 1.638 |
| best on all (smooth) | k=5 sparse=0.5 test=0.7 depth=50 | 1.678 | 1.607 | 1.642 |
