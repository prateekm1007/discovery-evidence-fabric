# Evidence Fabric

A research prototype for discovery from scientific and patent sources. It retrieves evidence, proposes mechanisms, attacks them and records what it rules out. The goal is repeatable discovery of mechanisms that are both novel and feasible. **That goal has not been demonstrated.**

## Where it stands (2 January 2027)

Every result below is computational or judged by language models. None is a lab or benchtop validation.

| Test | Result | Record |
|---|---|---|
| Holdout, 28 Nov 2026: a multi-step generation recipe against a single-shot baseline with the same call budget, 24 problems, blind LLM judge | 13 wins, 9 ties, 2 losses. Passed its pre-set gate | [`r184`](eval/r184_holdout_gate_verdict.json) |
| Ablation on 24 other problems: the recipe with its critique and revise steps against without them | 3 wins, 19 ties, 2 losses for keeping them. No clear gain, so removed | [`r200`](eval/r200s1_ablation_verdict.json) |
| Genuine-invention test | 0 of 12 on the corrected judging. Failed | [`r187s2`](eval/r187s2_phase_verification.json) |
| Simulator tests R208 to R211, 29–30 Nov 2026 | None reached its pre-set bar | [`eval/`](eval/) |
| R212, 30 Nov 2026: patent-derived insulin-control mechanisms on 24 hard simulator episodes | 8 wins, 16 losses against the best fixed setting; 10 wins, 13 losses, 1 tie against random selection. Failed | [`r212`](eval/r212s1_poolfit_close.json) |

## Before changing anything

- Read [`EPISTEMIC_CONSTITUTION.md`](EPISTEMIC_CONSTITUTION.md) (v3.3.0, 29 articles) in full before changing code, scoring, evaluation or stage behaviour.
- Every commit needs `Session:` and `Work-Id:` trailers in its last block (Article 29).
- Scored results live under [`eval/`](eval/). [`eval/work_claims.json`](eval/work_claims.json) records who claimed and ran each piece of work.
- [`HANDOFF_NEXT_CHAT_R510_MASTER.md`](HANDOFF_NEXT_CHAT_R510_MASTER.md) is pre-session background. It is out of date (it cites constitution v2.10.1).
- The R388-era two-repository rules are history only.

## Pipeline

```text
RETRIEVE → FREEZE → PREMISE_GATE → SYNTHESIZE → VERIFY → MECHANISM_SPACE → COLLISION → PHYSICS → ATTACK → CONTRADICTION → KILLER_EXPERIMENT → ADJUDICATION → CLASSIFY → NEXT_BEST_ACTION → RANK
```

These 15 stages are `STAGE_ORDER` in [`discovery_fabric/engine/adapters.py`](discovery_fabric/engine/adapters.py). After ranking, a further pass can run a second attack (on a different model provider when one is available), mutate killed candidates and test them again (`IMPROVE`), and build CAD geometry and a package. Scientifically rejected runs get no package, and non-geometric inventions get no CAD.

Retrieval has 14 sources registered in [`FABRIC_SOURCES.json`](discovery_fabric/retrieval_fabric/FABRIC_SOURCES.json); which ones respond depends on keys and availability. Evaluation runs also use committed, frozen corpora.

## Folder map

**Engine and attack orchestration**

- `discovery_fabric/`: retrieval, synthesis, collision and physics checks, attacks, CAD and packaging.
- `orchestrator/`: evidence custody, contradiction queues, next-best-action and the mechanism cemetery code.
- `toscanini/`, `TOSCANINI_UI/`: service and user interface.
- `scripts/`: run, measurement and maintenance entry points.

**Verification gates and tests**

- `epistemic_integrity/`: certification gates and the certification capsule.
- `tests/`: 5,768 tests in 398 files were collected on 2 January 2027. That is a count, not a pass result.
- `.github/workflows/`: CI.

**Append-only memory**

- `MECHANISM_CEMETERY/`: the permanent record of ruled-out mechanisms (178 hash-chained entries). Never delete or rewrite an entry.
- `eval/`, `worklog.md`: evaluation records and correction history.

## Evidence rules

Claims use seven ordered levels, defined in [`discovery_fabric/a2/classify.py`](discovery_fabric/a2/classify.py):

```text
OBSERVED → INFERRED → ANALOGY → CANDIDATE_CONNECTION → MECHANISTIC_HYPOTHESIS → EXPERIMENTAL_PROPOSAL → AUTOMATED_INVENTION_CANDIDATE
```

- **Loop status is computed from ledgers, never edited by hand.** The engine writes `NONE` or `SYNTHETIC_LOOP_VERIFIED`. No current code path was found that awards `REAL_LOOP_VERIFIED`.
- **3D geometry, CAD and simulation are computational results**, never physical testing.
- **An empty prior-art search is not proof of novelty.** Record the scope, exact queries, databases, date range, timestamp, hit counts and coverage gaps. The A2 search records these and covers Europe PMC only; patent collision search is a separate stage.

## Local verification

```bash
pip install -r requirements.txt pytest
python scripts/r456_module_inventory.py --check
python -m epistemic_integrity.post_scrub_certification_capsule
```

The last command is the local certification command. It scans the whole git history, so it can run for more than 20 minutes without output. It also rewrites `epistemic_integrity/approved_provenance/CONSTITUTION_ACKNOWLEDGMENT.json`, so check `git status` afterwards.

**CI state on 2 January 2027:** the 12 most recent full certification runs on `main` failed. On the latest code commit (`e90d8af1`) the 14-gate step passed, then the job failed on a stale `MODULE_INVENTORY.json`. `main` is not branch-protected, so a failing run blocks nothing.

## History

The R388-era two-repository table, the R310–R378 round notes and the R390 water-viscosity case are in [`HISTORY_R388_R390.md`](HISTORY_R388_R390.md). See also [`ARCHIVE_MANIFEST.json`](ARCHIVE_MANIFEST.json) and the [`archive/rounds-R309-R383`](https://github.com/prateekm1007/discovery-evidence-fabric/tree/archive/rounds-R309-R383) branch.
