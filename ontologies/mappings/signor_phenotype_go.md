# SIGNOR phenotype → GO process mapping (agent-drafted, curator-reviewed)

`signor_phenotype_go.tsv` maps 225 of the 227 SIGNOR phenotypes (SIGNOR phenotypes list, snapshot `snapshot-2026-12-10`) to a GO biological process in GO 2026-08-05 (ADR 0011).

**Status.** Every row was drafted by the implementing agent on 2026-12-11 (user decision, ADR 0011 decision 6). Its `review` column says whether the curator has reviewed it since (S2-02g).
- Rows are used immediately, but only to derive *inferred* bridge claims. `flagged` rows derive nothing.
- Those claims reach strict queries only with `--include-inferred`.
- Rows are changed through the review workflow below, then `lcbkg derive signor-phenotype-go` is rerun.

## Columns

| Column | Meaning |
|---|---|
| `signor_id`, `signor_name` | SIGNOR phenotype id and name, verbatim from the snapshot |
| `relation` | `exact`, `close`, `broad`, `narrow` or `none`, read from the phenotype's side (SKOS): `broad` = the GO term is broader than the phenotype, `narrow` = the GO term is narrower, `none` = no faithful GO process |
| `go_id`, `go_label` | GO term and its exact label in the pinned GO; empty for `none` |
| `evidence` | `;`-separated: `name_label` (name equals the GO label), `name_exact_synonym` (name equals a GO EXACT synonym), `definition` (SIGNOR's description is GO's definition word for word or nearly so), `agent_judgement` (always present), `curator_judgement` (added when the curator accepts or revises the row) |
| `note` | Why the agent chose this relation (kept as the record of the draft) |
| `review` | `unreviewed`, `accepted` (accepted as drafted), `revised` (curator changed the relation) or `flagged` (curator doubts the target; no bridge claims until resolved) |
| `review_date` | ISO date of the curator's verdict; empty when unreviewed |
| `review_note` | The curator's note; required for `revised` (starts "was <old relation>") and `flagged` |

## Rules used when drafting

- **A name match alone never makes a row `exact`.** An `exact` row means SIGNOR's description and the GO definition describe the same process, judged per row and stated in `note`.
- **The description wins over the name when they name different processes at the same level of detail.** For example:
  - DNA_replication → *cell cycle DNA replication*;
  - Protein_synthesis → *translation*.
- **A description that only states the genus does not override the name.** Apoptosis is described as "programmed cell death", so it maps `exact` to *apoptotic process*, not to the genus.
- **When the name is general and the description is specific to another setting, the row is `close`, never `exact`.** Receptor_mediated_endocytosis and Membrane_fusion are described (and GO-cited by SIGNOR) as viral entry steps, so host-only claims would otherwise become viral-entry claims (review I-4).
- **Phenotypes without a real description are never `exact`.** This applies to 7 empty descriptions and to descriptions that only repeat the name.
- **Diseases, traits, cell types, structures and states get `none` or `close`.** Examples: lymphoma, immortality, Th17, colloid, oxidative stress, pluripotency.
- **A GO id cited by SIGNOR that is no longer a live process in the pinned GO gets the closest live term.** The relation records the change in scope (e.g. GO:0034470 → *RNA processing*, `broad`).
- **At most one `exact` row per GO term.** Each GO id and label was copied from the pinned GO, never typed from memory, and the loader rechecks both.
- **Candidates** came from `scripts/draft_phenotype_candidates.py` (label, EXACT synonym, definition and label-token matches) and from label searches of the pinned GO. They were suggestions only.

## Review workflow (S2-02g)

1. Build the page on the workstation (it embeds SIGNOR and GO text, so it stays in the git-ignored `data/derived/`):

   ```bash
   uv run lcbkg derive curation-page \
       --phenotypes data/raw/signor-phenotypes/snapshot-2026-12-10/SIGNOR-PH.csv \
       --go-obo data/raw/go/2026-08-05/go.obo \
       --signor data/normalized/signor/Oct2026 --go data/normalized/go/2026-08-05 \
       --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
       --output data/derived/curation/signor_phenotype_go_review.html
   ```

2. Open the file in a browser. Rows are sorted by impact: the bridge claims a row drives, or would drive if `exact`, next to all claims into the phenotype. Per row: **Accept**, **Change relation** (with a note) or **Flag** (with a note). Verdicts are saved in the browser. Keys: `j`/`k` move, `a` accept, `f` flag, `1`–`5` relation, Enter confirms.
3. **Export** writes `review-<sha12>.json`. **Import** restores it, for example in another browser.
4. Apply it, then regenerate the derived dataset and the store:

   ```bash
   uv run lcbkg derive apply-review --review review-<sha12>.json \
       --signor data/normalized/signor/Oct2026 --go data/normalized/go/2026-08-05
   ```

   Apply refuses a file made for another version of the table, a note with a tab or newline, a future date, or a verdict that breaks a table rule (for example, a second `exact` to one GO term). In that case the table is left unchanged.
   - **Accept** on a row you revised earlier confirms your revision: it stays `revised`, and "confirmed <date>" is added to its note.
   - **Flag** removes `curator_judgement` from the row. That token is allowed only on `accepted` and `revised` rows.
5. Flagged rows come back to the agent, who proposes a new target. The row returns to `unreviewed`, without `curator_judgement`, and the old verdict is kept in `review_note`.

## Counts

225 rows: 159 `exact`, 32 `close`, 13 `broad`, 4 `narrow`, 17 `none`; all 225 `accepted` by the curator on 2026-12-12 (pinned in `tests/integration/test_phenotype_map_real.py`).

**Rows removed by the curator (2026-12-12).** In the review, the curator flagged two rows "remove it", and the user then decided to delete them. Both were `none` rows with no SIGNOR claims, so no bridge claim changed. The integration test lists them, so their absence is deliberate, not an omission:
- SIGNOR-PH71 Urogenital_tract (an organ system, not a process);
- SIGNOR-PH242 Entosis (no GO process in the pinned GO).
