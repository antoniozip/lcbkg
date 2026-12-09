# Synthetic fixture set v0.1 (schema 0.1.0)

**Provenance:** synthetic, project-authored for tests (task S0-03). **Not biological data.** These records must never be promoted into a data release (AGENTS.md 10).

- Every project entity, predicate, assertion, evidence, event, mapping and assumption uses the reserved `example:` prefix. Names such as `KIN1` or `SENSOR` are placeholders, not real genes or proteins.
- Real identifiers are used only as context placeholders: `NCBITaxon:9606` (human), `NCBITaxon:10116` (rat), `GO:0005829` (cytosol), `GO:0005576` (extracellular region). No biological claim about them is implied.
- All evidence has `extraction_method: synthetic_fixture`, `review_status: unreviewed`, `source_name: synthetic`, and no publication identifiers.
- `manifests.jsonl` records the SHA-256 of every other data file; a test fails if a fixture changes without updating the manifest.

## Cases covered

| Requirement (PLAN.md Phase 1) | Records |
|---|---|
| Gene vs protein distinction | `gene-kin1`, `protein-kin1` (same label), `as-001` encodes |
| Species mismatch | `protein-kin1` (human) vs `protein-kin1-rat` (same label); `map-002` unresolved, no cross-species exact mapping |
| Inhibitory relation | `as-003` sign -1 |
| Explicit negative finding | `as-005` `negated: true`, sign null |
| Association vs causality | `as-004` `associated_with`, no sign (negative control for strict causal projection, S1-03) |
| Unknown context | `as-006` empty context |
| Context-dependent conflicting claims | `as-003` (sign -1) vs `as-007` (sign +1 in `stress-state`): both kept |
| Hypothesis without evidence | `as-008` (rat context) |
| Inferred claim with premises | `as-009` from `as-002` + `as-003` |
| Reaction stoichiometry | `rx-001` balanced 1A + 1B -> 2C with catalyst |
| Transport compartments | `rx-002` ion extracellular -> cytosol |
| Incomplete reaction | `rx-003` unknown coefficients, `balance_status: unknown` |
| Class vs instance | `recorded-cell-001` (`ontological_level: instance`) |
| Model assumptions | `asm-001` illustrative, `asm-002` supported by `as-002` |

`predicates.jsonl` defines the five synthetic predicates (families, domain/range, intrinsic signs) used by query and projection tests (S1-03). It is not a dataset record file, so it is outside `manifests.jsonl` hashing and the pinned build content hash.

`invalid_cases.jsonl` holds negative controls: each line has `case_id`, `record_type`, `reason_code` (stable quarantine code, S1-01), `expected_error` (message substring), `description` and the invalid `record`.

## Editing

Edit the JSONL directly (one JSON object per line, keys sorted), then update the hashes in `manifests.jsonl`. The test `test_manifest_hashes_match_files` prints the expected values.
