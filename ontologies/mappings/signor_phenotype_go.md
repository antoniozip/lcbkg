# SIGNOR phenotype → GO process mapping (agent-drafted, unreviewed)

`signor_phenotype_go.tsv` maps each of the 227 SIGNOR phenotypes (SIGNOR phenotypes list, snapshot `snapshot-2026-12-10`) to a GO biological process in GO 2026-08-05 (ADR 0011).

**Status.** Every row was drafted by the implementing agent on 2026-12-11 and has **not** been reviewed by a curator (user decision, ADR 0011 decision 6).
- Rows are used immediately, but only to derive *inferred* bridge claims.
- Those claims reach strict queries only with `--include-inferred`.
- To change a row, edit it and rerun `lcbkg derive signor-phenotype-go`.

## Columns

| Column | Meaning |
|---|---|
| `signor_id`, `signor_name` | SIGNOR phenotype id and name, verbatim from the snapshot |
| `relation` | `exact`, `close`, `broad`, `narrow` or `none`, read from the phenotype's side (SKOS): `broad` = the GO term is broader than the phenotype, `narrow` = the GO term is narrower, `none` = no faithful GO process |
| `go_id`, `go_label` | GO term and its exact label in the pinned GO; empty for `none` |
| `evidence` | `;`-separated: `name_label` (name equals the GO label), `name_exact_synonym` (name equals a GO EXACT synonym), `definition` (SIGNOR's description is GO's definition word for word or nearly so), `agent_judgement` (always present) |
| `note` | Why this relation was chosen |

## Rules used when drafting

- **A name match alone never makes a row `exact`.** An `exact` row means SIGNOR's description and the GO definition describe the same process, judged per row and stated in `note`.
- **The description wins over the name when they disagree.** For example:
  - DNA_replication → *cell cycle DNA replication*;
  - Protein_synthesis → *translation*;
  - Receptor_mediated_endocytosis → *receptor-mediated endocytosis of virus by host cell*.
- **Phenotypes without a real description are never `exact`.** This applies to 7 empty descriptions and to descriptions that only repeat the name.
- **Diseases, traits, cell types, structures and states get `none` or `close`.** Examples: lymphoma, immortality, Th17, colloid, oxidative stress.
- **A GO id cited by SIGNOR that is no longer a live process in the pinned GO gets the closest live term.** The relation records the change in scope (e.g. GO:0034470 → *RNA processing*, `broad`).
- **At most one `exact` row per GO term.** Each GO id and label was copied from the pinned GO, never typed from memory, and the loader rechecks both.
- **Candidates** came from `scripts/draft_phenotype_candidates.py` (label, EXACT synonym, definition and label-token matches) and from label searches of the pinned GO. They were suggestions only.

## Counts

227 rows: 162 `exact`, 29 `close`, 13 `broad`, 4 `narrow`, 19 `none` (pinned in `tests/integration/test_phenotype_map_real.py`).
