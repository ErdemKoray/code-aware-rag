# Hybrid retrieval: sweep of the fusion settings

30 golden questions, g01-g30; the candidates of each channel are the top 50. Objective = MRR + Recall@10 (both over all questions). *Smooth* is the objective averaged with the settings one step away on each axis of the grid; the settings are ranked by it, so a lone peak loses to a plateau. The dense weight is 1 throughout.

## References

| Setting | MRR | Recall@5 | Recall@10 | Hit@5 | Hit@10 | Objective |
|---|---:|---:|---:|---:|---:|---:|
| dense only | 0.766 | 0.644 | 0.736 | 24 | 26 | 1.502 |
| sparse only | 0.516 | 0.442 | 0.569 | 18 | 22 | 1.085 |
| RRF k=60, equal weights | 0.731 | 0.711 | 0.753 | 26 | 28 | 1.484 |

## The 12 best settings by the smooth objective

| Setting | MRR | Recall@5 | Recall@10 | Hit@5 | Hit@10 | Objective | Smooth | Obj. g01-g15 | Obj. g16-g30 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| k=5 sparse=0.75 test=0.7 depth=50 | 0.872 | 0.744 | 0.769 | 27 | 28 | 1.642 | 1.600 | 1.706 | 1.578 |
| k=10 sparse=0.75 test=0.7 depth=50 | 0.872 | 0.744 | 0.769 | 27 | 28 | 1.642 | 1.599 | 1.706 | 1.578 |
| k=5 sparse=0.75 test=0.8 depth=50 | 0.855 | 0.736 | 0.753 | 27 | 28 | 1.608 | 1.599 | 1.639 | 1.576 |
| k=5 sparse=0.5 test=0.5 depth=50 | 0.839 | 0.744 | 0.781 | 27 | 28 | 1.619 | 1.597 | 1.694 | 1.544 |
| k=10 sparse=0.5 test=0.5 depth=50 | 0.833 | 0.744 | 0.781 | 27 | 28 | 1.614 | 1.596 | 1.694 | 1.533 |
| k=10 sparse=0.75 test=0.8 depth=50 | 0.855 | 0.736 | 0.769 | 27 | 28 | 1.624 | 1.595 | 1.639 | 1.610 |
| k=3 sparse=0.5 test=0.5 depth=50 | 0.839 | 0.744 | 0.781 | 27 | 28 | 1.619 | 1.591 | 1.694 | 1.544 |
| k=5 sparse=0.5 test=0.7 depth=50 | 0.803 | 0.736 | 0.786 | 27 | 28 | 1.589 | 1.590 | 1.589 | 1.590 |
| k=3 sparse=0.5 test=0.7 depth=50 | 0.809 | 0.736 | 0.786 | 27 | 28 | 1.595 | 1.589 | 1.600 | 1.591 |
| k=3 sparse=0.75 test=0.7 depth=50 | 0.856 | 0.744 | 0.753 | 27 | 28 | 1.608 | 1.588 | 1.672 | 1.544 |
| k=10 sparse=0.5 test=0.7 depth=50 | 0.831 | 0.711 | 0.761 | 26 | 27 | 1.592 | 1.585 | 1.600 | 1.583 |
| k=3 sparse=0.75 test=0.8 depth=50 | 0.838 | 0.736 | 0.753 | 27 | 28 | 1.591 | 1.585 | 1.606 | 1.576 |

## The shape of each axis

Mean objective over the grid with one value fixed.

**k**

| k | Mean objective | Best objective |
|---|---:|---:|
| 3 | 1.535 | 1.619 |
| 5 | 1.532 | 1.642 |
| 10 | 1.513 | 1.642 |
| 20 | 1.484 | 1.603 |
| 40 | 1.451 | 1.596 |
| 60 | 1.431 | 1.557 |
| 100 | 1.430 | 1.564 |

**Sparse weight**

| Sparse weight | Mean objective | Best objective |
|---|---:|---:|
| 0.25 | 1.526 | 1.584 |
| 0.5 | 1.537 | 1.619 |
| 0.75 | 1.529 | 1.642 |
| 1 | 1.481 | 1.602 |
| 1.5 | 1.339 | 1.451 |

**Test weight**

| Test weight | Mean objective | Best objective |
|---|---:|---:|
| 0.5 | 1.457 | 1.619 |
| 0.7 | 1.500 | 1.642 |
| 0.8 | 1.495 | 1.624 |
| 0.9 | 1.492 | 1.602 |
| 1 | 1.467 | 1.569 |

## The setting chosen, and its neighbours

Among the settings within 0.01 of the best smooth objective, the one nearest to plain RRF: **k=10 sparse=0.75 test=0.8 depth=50**. A setting is only worth using if the ones around it do about as well.

| Setting | MRR | Recall@5 | Recall@10 | Hit@5 | Hit@10 | Objective |
|---|---:|---:|---:|---:|---:|---:|
| chosen: k=10 sparse=0.75 test=0.8 depth=50 | 0.855 | 0.736 | 0.769 | 27 | 28 | 1.624 |
| k=5 sparse=0.75 test=0.8 depth=50 | 0.855 | 0.736 | 0.753 | 27 | 28 | 1.608 |
| k=20 sparse=0.75 test=0.8 depth=50 | 0.796 | 0.736 | 0.769 | 27 | 28 | 1.565 |
| k=10 sparse=0.5 test=0.8 depth=50 | 0.804 | 0.678 | 0.761 | 25 | 27 | 1.565 |
| k=10 sparse=1 test=0.8 depth=50 | 0.808 | 0.744 | 0.753 | 28 | 28 | 1.561 |
| k=10 sparse=0.75 test=0.7 depth=50 | 0.872 | 0.744 | 0.769 | 27 | 28 | 1.642 |
| k=10 sparse=0.75 test=0.9 depth=50 | 0.820 | 0.719 | 0.778 | 27 | 28 | 1.598 |

## One half against the other

| Chosen by | Setting | Obj. g01-g15 | Obj. g16-g30 | Obj. all |
|---|---|---:|---:|---:|
| best on g01-g15 | k=5 sparse=0.75 test=0.7 depth=50 | 1.706 | 1.578 | 1.642 |
| best on g16-g30 | k=10 sparse=0.75 test=0.8 depth=50 | 1.639 | 1.610 | 1.624 |
| best on all (smooth) | k=5 sparse=0.75 test=0.7 depth=50 | 1.706 | 1.578 | 1.642 |
