# Evidence Fabric

A live scientific and patent discovery engine driven by external connectors rather than a bundled private corpus, isolated from frozen benchmark inputs. The objective is repeatable discovery of mechanisms that are both novel and technically feasible, with every conclusion bounded by its evidence.

## Governing contract

- **Read [`EPISTEMIC_CONSTITUTION.md`](EPISTEMIC_CONSTITUTION.md) v3.3.0 in full before changing code, scoring, evaluation, or stage behavior.** It is the current 29-article governing contract.
- Optimize for measured discovery capability, not process volume. Track progress on the capability scoreboard and the scored, fresh-problem evaluation artifacts under [`eval/`](eval/). Use [`eval/work_claims.json`](eval/work_claims.json) for work-claim and execution-ownership provenance; do not hand-edit scores or infer capability from unscored diagnostics.
- Historical R388 portfolio-factory rules, legacy round notes, and older handoff snapshots do not supersede the current constitution, committed evidence, or live code.
- Before a new work session, consult [`HANDOFF_NEXT_CHAT_R510_MASTER.md`](HANDOFF_NEXT_CHAT_R510_MASTER.md) for continuity and bootstrap context. It is an R510-era snapshot, not current-state authority: re-fetch `main`, then follow the v3.3.0 constitution and current committed artifacts.

## Pipeline overview

The following 12 phases are a reader-facing view of the complete discovery-to-package workflow:

```text
PROBLEM DEFINITION
  → EVIDENCE RETRIEVAL & FREEZE
  → PREMISE / SCOPE GATE
  → MECHANISM EXTRACTION
  → CANDIDATE GENERATION
  → FOUR-SEARCH ADVERSARIAL REVIEW
  → QUANTITATIVE EVALUATION
  → PHYSICS & FEASIBILITY CHECKS
  → 3D ENGINEERING MODEL (COMPUTATIONAL)
  → DECISIVE TEST / KILL-CONDITION DESIGN
  → INDEPENDENT ADJUDICATION & RANKING
  → ENGINEERING DOSSIER & FINAL PACKAGE
```

**Do not confuse this grouped overview with the engine executor's internal stage count.** The executable authority is `STAGE_ORDER` in [`discovery_fabric/engine/adapters.py`](discovery_fabric/engine/adapters.py): 15 linear stages — `RETRIEVE`, `FREEZE`, `PREMISE_GATE`, `SYNTHESIZE`, `VERIFY`, `MECHANISM_SPACE`, `COLLISION`, `PHYSICS`, `ATTACK`, `CONTRADICTION`, `KILLER_EXPERIMENT`, `ADJUDICATION`, `CLASSIFY`, `NEXT_BEST_ACTION`, and `RANK`. `IMPROVE` is a separate post-rank kill-evidence operation, not a sixteenth linear stage. The code-defined order wins over counts in historical documents.

## Core folder map

### 1. Core engine and attack orchestration

- `discovery_fabric/` — source connectors, retrieval and evidence handling, synthesis, mechanism-space construction, novelty/collision analysis, quantitative and physics checks, experiment selection, engineering geometry, and package compilation.
- `orchestrator/` — evidence graph and custody, territory discovery, contradiction queues, coverage, and next-best-action orchestration. Adversarial entry points and their call graph live under `discovery_fabric/`.
- `toscanini/` and `TOSCANINI_UI/` — service/API and user-facing product surfaces.
- `scripts/` — reproducible execution, measurement, certification, and maintenance entry points.

### 2. Verification gates and tests

- `epistemic_integrity/` — deterministic certification capsule and the 14-gate integrity checks.
- `tests/` — regression, adversarial, provenance, and integration coverage; the repository's documented suite is **2,037+ tests**.
- `eval/` — capability scoreboard inputs, scored comparisons, calibration, holdouts, and evaluation records.
- `.github/workflows/` — automated CI and certification.

### 3. Append-only memory

- `MECHANISM_CEMETERY/` — the permanent graveyard for mechanisms that were ruled out, killed, or falsified. Preserve the record; do not delete, silently rewrite, or recycle a rejected mechanism as a fresh idea without new evidence and explicit lineage.
- `eval/` and `worklog.md` — committed work claims, evaluation evidence, correction history, and durable continuity. Derive status from these records rather than editing a displayed status by hand.

## Evidence and epistemic rules

Claims use this ordered seven-level ladder:

```text
OBSERVED
  → INFERRED
  → ANALOGY
  → CANDIDATE_CONNECTION
  → MECHANISTIC_HYPOTHESIS
  → EXPERIMENTAL_PROPOSAL
  → INVENTION_CANDIDATE
```

Promotion requires evidence and the relevant gates; no level is silently promoted. In particular:

- **Loop status is computed, never manually assigned.** A status such as `SYNTHETIC_LOOP_VERIFIED` or `REAL_LOOP_VERIFIED` must be derived from the committed append-only event and causal-mutation ledgers. A narrative assertion or hand-edited field is not verification.
- **3D geometry is computational evidence.** Geometry, simulation, CAD, and rendered output must remain tagged `COMPUTATIONAL_RESULT`; they are not a benchtop test, a physical measurement, or `PHYSICAL_OBSERVATION`.
- **An empty prior-art search is a bounded absence result, not proof of novelty.** Use wording such as “No matching evidence was found within the searched universe” and record the search scope, exact queries, databases or registries searched, date or time range, search timestamp, hit counts, and coverage gaps or limitations. An empty result without this search record is not an admissible novelty conclusion.
- Keep infrastructure failure, unavailable sources, and unsearched territory distinct from a measured zero or a scientific rejection.

## Local verification before pushing

From the repository root, run the single canonical local capsule command:

```bash
python -m epistemic_integrity.post_scrub_certification_capsule
```

This builds the deterministic certification capsule through the 14-gate path. Run it against the final committed candidate before pushing to `main`; the same commit should reproduce the same capsule hash. CI independently enforces the certification path on `main`.

## Historical material

The retired R388 two-repository table, R310–R378 round-history pointers, and the R390 water-viscosity case log have been moved out of this active overview into [`HISTORY_R388_R390.md`](HISTORY_R388_R390.md). The underlying archival rationale and retained-byte locations are recorded in [`ARCHIVE_MANIFEST.json`](ARCHIVE_MANIFEST.json); the preserved round archive is [`archive/rounds-R309-R383`](https://github.com/prateekm1007/discovery-evidence-fabric/tree/archive/rounds-R309-R383).

