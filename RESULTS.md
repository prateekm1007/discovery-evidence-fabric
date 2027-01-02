# Evaluation results

Status on 2 January 2027.

Every result below is computational or judged by language models. None is a lab or benchtop validation.

| Test | Result | Record |
|---|---|---|
| Holdout, 28 Nov 2026: a multi-step generation recipe against a single-shot baseline with the same call budget, 24 problems, blind LLM judge | 13 wins, 9 ties, 2 losses. Passed its pre-set gate | [`r184`](eval/r184_holdout_gate_verdict.json) |
| Ablation on 24 other problems: the recipe with its critique and revise steps against without them | 3 wins, 19 ties, 2 losses for keeping them. No clear gain, so removed | [`r200`](eval/r200s1_ablation_verdict.json) |
| Genuine-invention test | 0 of 12 on the corrected judging. Failed | [`r187s2`](eval/r187s2_phase_verification.json) |
| Simulator tests R208 to R211, 29–30 Nov 2026 | None reached its pre-set bar | [`eval/`](eval/) |
| R212, 30 Nov 2026: patent-derived insulin-control mechanisms on 24 hard simulator episodes | 8 wins, 16 losses against the best fixed setting; 10 wins, 13 losses, 1 tie against random selection. Failed | [`r212`](eval/r212s1_poolfit_close.json) |
