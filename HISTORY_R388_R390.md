# Historical Program Notes — R388 / R390

> **Historical reference only.** This document preserves the R388-era portfolio-factory structure, the R310–R378 round archive pointer, and the R390 water-viscosity case record. It does not govern the current capability-first engine, scoring, evaluation, or release decisions. The current governing contract is [`EPISTEMIC_CONSTITUTION.md`](EPISTEMIC_CONSTITUTION.md) v3.3.0; executable stage order is defined in [`discovery_fabric/engine/adapters.py`](discovery_fabric/engine/adapters.py).

## R388-era two-repository program model

The following split described the earlier Toscanini / technology-transfer portfolio program. It is retained to explain historical release artifacts, not as the current repository contract.

| | Engine repository (this repository) | Buyer-distribution repository |
|---|---|---|
| Repository | [`discovery-evidence-fabric`](https://github.com/prateekm1007/discovery-evidence-fabric) | [`technology-transfer-portfolio-15`](https://github.com/prateekm1007/technology-transfer-portfolio-15) |
| Historical role | Engine factory: connectors, discovery stages, CAD pipeline, gates, tests, and evidence records | Buyer release: 15 buyer-facing technology packages |
| Historical release | `R387-3D-QUALITY-EDITION` (tag `v1.0.0-3D-edition`) | Portfolio commit pinned in `ENGINE_RELEASE_REGISTRY.json` |

The R386 release-chain verifier was used to compare the two fresh clones and their release artifacts. The command is preserved for historical reproduction only; it is not the current capability-scoreboard or local-certification command:

```bash
python scripts/r386_release_chain.py verify-fresh \
  --engine-url https://github.com/prateekm1007/discovery-evidence-fabric.git \
  --portfolio-url https://github.com/prateekm1007/technology-transfer-portfolio-15.git
```

The old rule that the buyer-distribution repository was the final authority belongs to that retired two-repository release model. Do not use it to override the v3.3.0 constitution, current main-branch evidence, or current evaluation artifacts.

> **Checked 2 January 2027:** `technology-transfer-portfolio-15` is a private repository, so its links above do not open for the public. The tag `v1.0.0-3D-edition` is not among this repository's published tags.

## R310–R378 legacy round records

R388 classified the R310–R378 round-byproduct trees and related generation-era material as historical records rather than active engine dependencies. Their preservation location is the Git branch:

- [`archive/rounds-R309-R383`](https://github.com/prateekm1007/discovery-evidence-fabric/tree/archive/rounds-R309-R383) — preserved archive branch.
- [`ARCHIVE_MANIFEST.json`](ARCHIVE_MANIFEST.json) — records the R388 archival rationale, retained paths, counts, and preservation metadata.

The manifest records archive commit `c7f7d692072823da5252b964dc5e21a1fbc4796f`, with 111 archived paths, 5,873 files, and 81,999,087 bytes. The archive branch retains the pre-R388 tree; the history of `main` was not rewritten. These round records remain useful for provenance, forensic review, and reconstruction. They are not a current roadmap, active pipeline specification, or source of governing rules.

## R390 water-viscosity reality-loop case

The former README highlighted this R390 event as an example of a ledger-backed loop closure:

- **Event:** `EVT-R390-NIST-WATER-VISC-310K`.
- **External reference:** NIST SRD 69 water-viscosity data at 310.15 K.
- **Recorded effect:** the acquired reference data refuted P-07's declared viscosity basis and changed `floor_lumen_diameter_mm` from `0.6` to `0.5471 mm`; the recorded conductance was `0.99998`.
- **Loop-state rule:** `REAL_LOOP_VERIFIED` was derived by computation from committed append-only event and causal-mutation ledgers; it was not a manually assigned status.
- **Package boundary:** the canonical portfolio bytes were not silently changed. A package-side state change required a separate authorized regeneration.

This was an acquisition and use of externally published measured data, **not a benchtop experiment** and not a claim of physical validation. The case does not justify labeling simulated geometry or a 3D model as a physical observation. Engineering geometry and rendered models remain computational results unless a separately custodied real-world experiment supports a stronger claim.

Treat the R390 record as historical evidence of the earlier loop design. Before relying on any old helper path or implementation detail, verify that it still exists on the current branch; historical documentation is not proof of current code reachability.
