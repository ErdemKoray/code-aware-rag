Two people worked out independently which files of this application are needed to explain the flows below. Where they differ, you decide by reading the code. You are not told who said what, and neither of them is right by default.

{DEFINITIONS}
WHAT TO DO
1. For every file under "differ": decide whether it is "required", "helpful" or "neither" for that question, by the definitions above, and in which layer or layers it plays a part in this flow (usually one).
2. For every key point under "points": open the cited lines and decide whether these lines show that the sentence is true. "shown" is false when the sentence says more than the lines show, or something else.

THE FORMAT
One JSON object per line for each question, on a single line, with exactly these fields:
{"id": "...", "files": [{"file": "...", "verdict": "required|helpful|neither", "layers": ["ui|api|service|data"], "reason": "a few words"}], "points": [{"n": 1, "shown": true, "reason": "a few words, only when false"}]}
Every file and every point you are given must be in your answer once.

THE QUESTIONS
{QUESTIONS}
