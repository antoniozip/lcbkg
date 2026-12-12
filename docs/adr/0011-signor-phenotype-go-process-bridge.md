# ADR 0011: Inferred bridge from SIGNOR phenotypes to GO processes

**Status:** Accepted
**Date:** 2026-12-11
**Deciders:** user. The user chose: strict answers should reach processes; inferred bridge claims (option A); agent-drafted mappings used directly, labelled unreviewed (option 3). Details are the implementing agent's calls, marked "implementer's call".

## Context

SIGNOR states effects on **phenotypes**: 227 entities such as Autophagy, Apoptosis and Proliferation.
- 1,750 release rows have a phenotype as target and 84 as subject.
- The effect is mapped to *causally influences* with no affected variable, so strict causal answers can never reach a phenotype. This is why strict AMPK → Autophagy is empty (S2-02d).
- SIGNOR phenotypes have no link to GO. The label "Autophagy" is shared with GO:0006914, so a lookup by that name is ambiguous.

Recon on the pinned data (SIGNOR phenotypes snapshot `snapshot-2026-12-10`, GO 2026-08-05):

| Fact | Count |
|---|---|
| Distinct phenotypes (the file repeats each row; no conflicting repeats) | 227; 7 without a description |
| Name (underscores read as spaces, case-insensitive) equals a GO label | 98, all biological processes |
| Name equals a GO EXACT synonym only | 21 |
| Description equals a GO definition word for word | 24 |
| Name and definition point to different GO terms | 1: DNA_replication (name → GO:0006260, definition → GO:0044786 *cell cycle DNA replication*) |
| No lexical match | 107, including the most used: Proliferation (119 rows), Apoptosis (97), Differentiation (42) |

AGENTS.md forbids merging by display name alone and treats agent-made claims as candidates until reviewed. The user decided that agent-drafted mappings may be used at once, provided they are labelled unreviewed (decision 6).

## Decision

1. **SIGNOR claims are unchanged.** The SIGNOR adapter output (phenotype entities, *causally influences*, unknown variable) stays exactly as imported. Nothing here edits it.

2. **Curated mapping table.**
   - File: `ontologies/mappings/signor_phenotype_go.tsv`, one row per SIGNOR phenotype.
   - Columns: `signor_id`, `signor_name`, `relation` (`exact` / `close` / `broad` / `narrow` / `none`), `go_id`, `go_label`, `evidence`, `note`.
   - `evidence` is one or more of `name_label`, `name_exact_synonym`, `definition`, `agent_judgement`. A `none` row has no GO term and states why in `note`.
   - Every GO id is checked at load time against the pinned GO dataset, by id **and** label, and must be a live `biological_process`. Every `signor_name` is checked against the SIGNOR entity label (final review I-3). A mismatch fails loudly. GO ids are never written from memory; candidates come from searching the pinned GO.
   - All rows are drafted by the implementing agent. Every row is marked unreviewed (decision 6).
   - **When a row may be `exact` (implementer's call, within the user's option 3).** A name match is never enough on its own (AGENTS.md 2).
     - An `exact` row needs `agent_judgement`, with a `note` stating that the SIGNOR description and the GO definition describe the same process.
     - It may also cite `name_label`, `name_exact_synonym` or `definition` as supporting evidence.
     - So a phenotype without a lexical match (e.g. Apoptosis) can be `exact` on judgement. A phenotype without a description (7) cannot be `exact`: there is nothing to compare, so it gets `close`, `broad` or `none`.
     - Name and definition pointing to different terms (DNA_replication) is resolved in the note.
     - A general name with a description specific to another setting (Receptor_mediated_endocytosis and Membrane_fusion, described as viral entry steps) is `close`, never `exact`. So is a state (Pluripotency). These three rows were downgraded from `exact` after the final review (I-4, user ruling).
   - **One `exact` per GO term.** At most one phenotype may be `exact` to a given GO term: two would make the phenotypes synonyms. Any further phenotype is `close`. The loader rejects a repeated `signor_id` and a second `exact` to the same `go_id`.

3. **Bridge relation (implementer's call; amended during implementation, see below).**
   - One predicate is added to the spec, resolved by label from the pinned RO 2026-09-04: *acts upstream of or within* (RO:0002264), causal, **unsigned**. The direction of effect (+1/−1) is the assertion's sign, as for *regulates activity of*.
   - Domain: material entities that can enable a function (protein, protein isoform, proteoform, protein complex, protein family, RNA). Chemical entities were in the approved draft and were removed by the second amendment below. Range: `biological_process`. Allowed object variable: `process_rate`. No implied directness.
   - RO's definition: "c acts upstream of or within p if c enables f, and f is causally upstream of or within p. c is a material entity and p is a process."
   - Why this relation:
     - *positively/negatively regulates* (RO) relate processes or activities, not molecules.
     - *acts upstream of, positive effect* (RO:0004034) additionally claims that the entity acts **upstream of, not within**, the process. SIGNOR does not say that.
     - The "or within" relation states only that the entity affects the process. The sign states the direction.
   - **Amendment (2026-12-11).** The approved draft named the signed forms *acts upstream of or within, positive/negative effect* (RO:0004032/RO:0004033).
     - In the pinned RO these have no text definition; RO defines them only as the positive/negative form of RO:0002264.
     - The predicate registry requires a definition copied from RO, and project-written definitions for RO terms are not allowed.
     - A +1/−1-signed RO:0002264 assertion carries the same meaning by RO's own axioms. The registry therefore has 38 predicates, 20 causal (not 39/21).
   - **Second amendment (2026-12-11, final review I-1, user ruling).**
     - RO defines the relation through "c **enables** f". The registry's *enables* excludes chemical entities, so a chemical subject would claim more than SIGNOR's *causally influences*.
     - Chemical entities are removed from the domain. Their premises are counted as `subject_outside_domain` and remain SIGNOR claims only.
     - Not chosen: bridging chemicals with *is small molecule activator/inhibitor of*, which adds an "upstream, not within" reading that SIGNOR does not state.
   - Counterexample in the spec: participation without a stated direction of effect does not qualify for a signed assertion.

4. **Derivation rule** `lcbkg:rule-signor-phenotype-go-exact`. For every SIGNOR assertion whose **object** is a phenotype with an **exact** mapping, and whose sign is +1 or −1, the rule derives one assertion:
   - subject = the premise's subject;
   - object = the mapped GO process;
   - predicate = *acts upstream of or within* (RO:0002264), with the premise's sign (+1/−1);
   - object variable = `process_rate`;
   - directness = unknown;
   - context = the premise's context, unchanged;
   - epistemic status = `inferred`, with inference record = rule id + the premise assertion id;
   - evidence ids = the premise's evidence ids, so the evidence trace shows the SIGNOR records.

   The mapping row behind each derived assertion is recovered from the premise's object and the mapping set. Mapping records are also stored, see 5.

   No derivation for:
   - `close` / `broad` / `narrow` / `none` rows: using them would generalize or narrow what SIGNOR said;
   - premises with no sign;
   - phenotypes as **subjects** (84 rows; future work);
   - rows already quarantined by the adapter.

5. **Separate derived dataset.**
   - `lcbkg derive signor-phenotype-go --signor <dir> --go <dir> --identity <dir>… --mapping <tsv> --output <dir>` writes. `--identity` (amendment during implementation) names the UniProt datasets SIGNOR was normalized against; protein subjects are typed from them. The command exits 2 on a missing or quarantined input, a table error, or an existing output:
     - the derived assertions;
     - one `MappingRecord` per table row (`method = manual_curation`, `mapping_version` = the table's content hash, `justification` = evidence + note). `manual_curation` is used because every row is an individual judgement; the contract forbids `lexical_match` + `exact`, and no row is exact on a name match;
     - coverage counts.
   - The dataset is a separate build input. Removing it removes exactly the bridge claims and mappings.
   - The derivation is deterministic: identical inputs give identical records.
   - **Provenance (implementer's call).** The derived dataset is not an upstream source, so it writes no `SourceManifest`. Its `coverage.json` records:
     - the snapshot ids of the SIGNOR, GO and identity datasets it read;
     - the mapping table's SHA-256;
     - the rule id and the code version.

     Every mapping record carries the table hash as `mapping_version`. The build manifest checksums every file of every input, including this one.
   - **Which store (implementer's call).** The derived dataset is added to `configs/energy_stress.toml`, so there is one analysis store. It stays **not release-ready**: SHACL is off, and the store now holds unreviewed agent-drafted mappings. The existing CQ tests, which check strict default answers, run unchanged on that store and verify that the default answers did not move.

6. **Unreviewed label (user decision).**
   - Mapping records carry `justification` starting "agent-proposed, unreviewed".
   - The rule's documentation states that its mappings are agent-drafted and unreviewed.
   - Derived assertions are `inferred`. They therefore enter strict answers only with `--include-inferred`, flagged `inferred`.
   - A later review can change a row's relation and regenerate the dataset.
   - **Amendment (2026-12-12, S2-02g, user-approved design `plan/S2-02g-mapping-curation-design.md`): curator review.**
     - The table gains `review` (`unreviewed` / `accepted` / `revised` / `flagged`), `review_date` and `review_note`. All rows start `unreviewed`.
     - Verdicts are made in a local curation page (`lcbkg derive curation-page`) and written by `lcbkg derive apply-review`. Apply re-checks the whole table and writes nothing if any check fails.
     - New evidence token `curator_judgement`, allowed only on `accepted` and `revised` rows (flagging removes it). An `exact` row is justified by `agent_judgement` with the agent's `note`, or by `curator_judgement` with the curator's `review_note`. Accepting a `revised` row confirms the revision and keeps its note.
     - Mapping record justifications start with the review state: "agent-proposed, unreviewed", "agent-proposed, curator-reviewed <date>" or "agent-proposed, flagged by curator <date>: <note>".
     - A `flagged` row derives no bridge claims (skip reason `flagged`) until it is resolved.
     - Bridge claims stay `inferred` whatever the review state: review changes the mapping's status, not the rule.
     - No curator identity is stored (one curator; public repository).
     - **First review (2026-12-12).** The curator accepted 225 rows and flagged 2 `none` rows "remove it". The user decided to delete those two rows: SIGNOR-PH71 Urogenital_tract and SIGNOR-PH242 Entosis, neither with any SIGNOR claim. The table therefore no longer covers every SIGNOR phenotype. The removed ids are pinned in the integration test, so a missing row is never silent.

7. **Query behaviour.**
   - With `--include-inferred`, a strict human query can reach a GO process through a bridge claim. The path carries the existing caveat "contains inferred or hypothetical edges".
   - The bridge claim stays a statement about the process **rate**, read from SIGNOR's direction of effect. It is never a net biological effect.
   - Composed signs follow the existing rules. SIGNOR states no subject variable, so a multi-step path ending in a bridge claim will usually get no composed sign.

8. **Energy-stress rerun.**
   - The store is rebuilt with the derived dataset and the question rerun with `--include-inferred`.
   - New paths are reported with their premises and evidence in a short report.
   - Strict default answers (curated only) must be unchanged.

## Alternatives considered

- **B. Retarget SIGNOR claims at import onto GO processes as curated claims.** Rejected (user): our reading would look like a SIGNOR statement, breaking the curated/inferred distinction.
- **C. Bridge at query time.** Rejected (user): the semantics would live in query code, not in canonical records.
- **Review before use (agent drafts, user marks rows reviewed).** Not chosen (user); remains the path for promotion.
- **Auto-accept where name and definition agree.** Not chosen (user).
- ***positively/negatively regulates* as the bridge predicate.** Rejected: domain mismatch (process to process).
- ***acts upstream of or within, positive/negative effect* (RO:0004032/4033).** Intended, but no text definition in the pinned RO; replaced by the signed parent relation (amendment to decision 3).
- ***acts upstream of, positive/negative effect*.** Rejected: it claims "upstream, not within", which SIGNOR does not state.

## Rationale

The only new information is the reading "phenotype = this GO process, affected by rate". Storing that reading as inferred claims with a named rule and premise keeps SIGNOR's statement intact. It makes the interpretation explicit and removable, and it lets strict-context queries reach processes on request.

## Scientific and engineering consequences

- Strict queries with `--include-inferred` can end at GO processes, for example AMPK ⊣ mTORC1 → GO:0006914 *autophagy*, flagged inferred.
- The SIGNOR/GO "Autophagy" ambiguity remains for label lookup, but the exact mapping now links the two entities.
- New modules:
  - a mapping loader;
  - the derivation and its CLI command;
  - one predicate in the spec and the generated registry (38 predicates, 20 causal).
- New docs:
  - this ADR;
  - a mapping-table README;
  - a short report.

## Risks

- **Wrong mappings.** Agent-drafted rows may be wrong. Mitigations:
  - exact-only derivation;
  - id and label checks against pinned GO;
  - every row's evidence recorded;
  - everything labelled unreviewed;
  - claims hidden from default strict answers.
- **Over-reading.** A bridge claim says only that the entity affects the process's rate in the stated direction. It is not a mechanism step inside the process.
- **Phenotype vs process.** Some SIGNOR phenotypes are outcomes, not processes (e.g. "Cell_cycle_block"). These get `close`, `broad` or `none` rather than a forced `exact`.

## Reversibility

Fully reversible: drop the derived dataset from the build, or change table rows and regenerate. SIGNOR and GO datasets are untouched.

## Validation

- **Unit tests** on synthetic fixtures:
  - loader: id/label mismatch fails; obsolete or non-process GO fails; duplicate rows fail; relation `none` requires an empty `go_id`;
  - derivation: exact → one inferred claim per signed premise with the right predicate, variable, context, evidence and premise; close/broad/none → none; unsigned premise → none; phenotype as subject → none; deterministic output;
  - projection: strict default excludes bridge claims; `--include-inferred` includes them flagged `inferred`.
- **Real data** (workstation integration test):
  - every table row loads against GO 2026-08-05;
  - counts per relation are recorded;
  - derived-claim count is pinned;
  - two builds are byte-identical;
  - strict default CQ answers are unchanged;
  - the inferred CQ paths are hand-checked.

## Open questions

- Phenotypes as subjects (84 rows).
- ~~Review and promotion workflow for mapping rows.~~ Done in S2-02g (amendment to decision 6).
- Whether close/narrow mappings could yield derived claims to the broader GO term under a separate, weaker rule.
