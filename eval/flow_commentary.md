## What stage 1 says

Fifteen golden questions that the tracer had never been given, asked once. They show a direction. The held-out set was not read, and nothing here decides a default.

- **The changes to the tracer helped.** `t3` is more correct than `t2` (+0.50, better on 12 of 15 questions) and cites nearly the same number of full chains (9 against 8). Where it gained, the judge mostly missed a rule in the answer of `t2` that `t3` states: the 1 m and 1 s of the duplicate check (`t03`), and the user in the condition of an update (`o06`).
- **It is better than the single answer, also in a fair comparison.** Both had the same effort and no answer was cut. Correctness is 4.47 against 4.07, full chains cited by lines 9 against 4, none lost.
- **It costs more.** $0.0081 against $0.0028 for a question and a median of 29 seconds against 9. `t2` needed 22 seconds. Decision 2 of stage 2 asks for at most 25 seconds, so as it stands `t3` will probably miss that condition.
- **It still says `complete` too often.** Three of its ten complete chains lack a required file (`t2`: five of fourteen). Decision 2 allows 10%.
- **Groundedness is a little lower** (4.20 against 4.57 for `t2`, 4.53 for the single answer). For `t3` the reasons of the judge were read: they name small overreach and loose line ranges, and no invented code. In `b11` the tracer says that it did not find a route. That is true of what it was shown, but the line stands further down in a file that it had opened in part. The answers are also longer (445 words against 270), so they hold more statements that can be a little off.
- **Another model does not tell the chain better.** Sonnet got the same chains and the same lines. On the 11 questions that both told it is level with Haiku (−0.05, interval −0.27 to +0.23) at about four times the cost of a question. A second telling by Haiku changes nothing either (−0.03). With `t3` the telling is no longer the bottleneck.
- **No answer of any arm has a correctness of 2 or less,** so there is nothing to classify in stage 1.

The same judge model wrote the answers, and it may favour longer ones. The single answer with 310 words scores higher than `t2` with 270, and the second telling by Haiku is the longest (574) without scoring higher.
