# Source contract: SIGNOR

**Status:** pinned (S2-02a); normalized by adapter `signor-tsv/0.1.0` (S2-02c). Decisions: ADR 0009.

| Item | Value |
|---|---|
| Resource | SIGNOR 4.0, the SIGnaling Network Open Resource (https://signor.uniroma2.it) |
| License | CC BY 4.0 (documentation and about pages, checked 2026-12-10); redistribution permitted with attribution |
| Citation | Lo Surdo P, et al. SIGNOR 4.0: the 2025 update with focus on phosphorylation data. *Nucleic Acids Res.* 2026;54(D1):D682–D690. doi:10.1093/nar/gkaf1237. PMID:41243950 (about page; volume and pages confirmed via PubMed 2026-12-10) |
| Relation release | `Oct2026` (official quarterly archive): `configs/sources/signor.toml` |
| Entity lists | complexes, protein families, phenotypes, stimuli: dated snapshots (`release_kind = "dated_snapshot"`, label `snapshot-2026-12-10` = pin date, manifest `release` null), retrieved by POST form; redirects refused: `configs/sources/signor_{complexes,families,phenotypes,stimuli}.toml` |
| Local path | `data/raw/signor*/<release>/` (git-ignored, read-only) |

## Commands

```bash
uv run lcbkg source fetch --config configs/sources/signor.toml             # network; once
uv run lcbkg source fetch --config configs/sources/signor_complexes.toml   # POST form download
uv run lcbkg source verify --config configs/sources/signor.toml            # offline
uv run lcbkg source manifest --config configs/sources/signor_complexes.toml
uv run pytest -q -m integration tests/integration/test_signor_snapshots.py
# normalize against the UniProt identity datasets (S2-02b output), offline:
uv run lcbkg source normalize --config configs/sources/signor.toml \
    --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
    --output data/normalized/signor/Oct2026
uv run pytest -q -m integration tests/integration/test_signor_real.py   # slow
```

The entity-list configs (`signor_complexes.toml`, `signor_phenotypes.toml`, `signor_families.toml`) are read from the release config's directory. Protein resolution depends on the identity set passed with `--identity`; it is recorded in `coverage.json` (`identity_datasets`), and S2-02d must build with the same set.

## Relation release format (Oct2026)

- UTF-8, tab-separated, one header line, 43,727 relations, 27 columns, unique `SIGNOR_ID`.
- **Entities A/B:** `ENTITYx` (display name), `TYPEx`, `IDx`, `DATABASEx`.
  - Types: protein (UniProt), complex (`SIGNOR-C…`), proteinfamily (`SIGNOR-PF…`), phenotype (`SIGNOR-PH…`), stimulus (`SIGNOR-ST…`), fusion protein (`SIGNOR-FP…`), chemical/smallmolecule (ChEBI, PubChem, DrugBank), mirna/ncrna (RNAcentral), antibody.
  - Some UniProt ids carry isoform (`-n`) or chain (`-PRO_…`) suffixes.
- **Effect:** `EFFECT` has 12 values: sign plus optionally the affected variable (activity / quantity, with quantity mechanisms), "up-regulates"/"down-regulates" with no variable, "form complex", and "unknown".
- **Mechanism:** `MECHANISM` (phosphorylation, binding, transcriptional regulation, …), `RESIDUE`, `SEQUENCE`, `MODIFICATIONx`/`MODxSEQ`.
- **Directness:** `DIRECT` is `t`/`f`, with one empty value.
- **Context:** `TAX_ID` is the experimental organism (35 values; `-1` and empty are not stated). `CELL_DATA` and `TISSUE_DATA` are BTO ids, `;`-separated.
- **Provenance:**
  - `PMID`: mostly PubMed ids; also "Other", NCBI Bookshelf ids, PMC ids and lists.
  - `SENTENCE`: quoted curator evidence text.
  - `ANNOTATOR`: curator username. Treated as personal data: not imported, not logged.
  - `NOTES`: free text. It includes "inferred from (70% of) family member(s)" on 475 rows.
  - `MODULATOR_COMPLEX`, `TARGET_COMPLEX`.

## Entity list format (snapshot-2026-12-10)

- `;`-separated CSV, quoted fields, header `"SIGNOR ID";<NAME>;<LIST OF ENTITIES | DESCRIPTION>`.

| File | Rows | Unique ids | Notes |
|---|---|---|---|
| Complexes | 691 | 691 | members are UniProt accessions, nested SIGNOR ids or ChEBI ids (small molecules), `, `-separated |
| Families | 92 | 92 | members are UniProt accessions |
| Phenotypes | 1,839 | 227 | repeats are verbatim duplicates |
| Stimuli | 252 | 27 | repeats are verbatim duplicates |

## Normalization (adapter `signor-tsv/0.1.0`, S2-02c)

**Dialect.** Tab-separated; fields optionally enclosed in double quotes, inner quotes doubled. On Oct2026, for every field, the parsed value equals the raw value with one outer quote pair removed and inner quotes undoubled (checked against a quote-agnostic parse; e.g. 31,257 EFFECT values are quoted). The header must equal the pinned 27 columns, otherwise the run fails.

**Records per accepted row.**
- One `Evidence`:
  - source `SIGNOR`/`Oct2026`, `SIGNOR_ID`, `file:line`;
  - publications: `pubmed:` / `ncbibook:` / `pmc:`; "Other" means none;
  - `context.taxon_id` from `TAX_ID`;
  - `supporting_text` = SENTENCE;
  - `source_annotations` keep ENTITY/TYPE/ID/DATABASE A and B as stated, EFFECT, DIRECT, MECHANISM, RESIDUE, SEQUENCE, MODIFICATION*, MOD*SEQ, MODULATOR/TARGET_COMPLEX, NOTES and BTO `CELL_DATA`/`TISSUE_DATA`;
  - `extraction_method = database_import`, `review_status = source_curated`.
- One contribution to an `Assertion` (epistemic status `imported_curated`). Rows with identical subject, predicate, object, context and qualifiers share an assertion and list all their evidence; rows that differ only in mechanism, residue or effect subtype share one assertion, with the distinction kept on the evidence.

**Effect mapping** (`ontologies/mappings/signor_effects.toml`, curated, unreviewed, resolved by label against the predicate registry):

| EFFECT | DIRECT = t | DIRECT = f / empty | Qualifiers |
|---|---|---|---|
| up/down-regulates activity | directly positively/negatively regulates activity of | regulates activity of | sign ±1, object_variable activity |
| up/down-regulates quantity, … by stabilization / destabilization | directly positively/negatively regulates quantity of | regulates quantity of | sign ±1, abundance (concentration for chemicals) |
| up-regulates quantity by expression, down-regulates quantity by repression | regulates quantity of, **directness unknown** | regulates quantity of | sign ±1, abundance. Expression and repression act on the gene or transcript; RO's direct quantity relations imply contact with the protein |
| up/down-regulates (variable unstated) | causally influences | causally influences | sign ±1, object_variable unknown |
| unknown | causally influences | causally influences | unsigned |
| form complex | molecularly interacts with | — (quarantined: `no_faithful_predicate`) | non-causal |

Further rules:
- DIRECT `t` gives directness `direct` (except for expression/repression); `f` or empty gives `unknown`, never `indirect`. Any other value is quarantined.
- Edges whose variable is unstated, and unsigned edges, are excluded from strict signed projections.
- A predicate's domain/range must admit the entity types; otherwise the row is quarantined (e.g. "up-regulates activity" of a phenotype).

**Entities.**

| Kind | How it is handled |
|---|---|
| Proteins and isoforms | Never created here. Resolved against the UniProt identity datasets; a secondary accession or isoform alias only with a unique owner across all of them. |
| Complexes (`protein_complex`) | Taxon = the single taxon of all resolved UniProt members, also through nested complexes. An accepted protein family may be a member ("the complex includes some member of the family"); its taxon counts like a protein member's. Any unresolved member (e.g. a viral protein, a rejected family) leaves the taxon undetermined, and the complex is quarantined. Membership becomes `has component` assertions with one evidence record per complex row (source `SIGNOR-complexes` snapshot). |
| Protein families (`protein_family`, ADR 0010) | A named group of proteins; a claim on it concerns an unspecified member, never each member, and is never copied to the members. Taxon = the single taxon of all members, which must all be UniProt accessions or isoform ids resolved through the identity datasets; otherwise the family is quarantined (`family_taxon_undetermined`) with every row using it. Membership becomes non-causal `has member` (RO:0002351) assertions with one evidence record per family row (source `SIGNOR-families` snapshot). In strict path queries a family may be a path end but never an intermediate. |
| Phenotypes (`phenotype`) | No taxon. The adapter does not map them to GO; an agent-drafted, unreviewed phenotype → GO process table and a separate derived dataset of inferred bridge claims do (S2-02f, ADR 0011, `ontologies/mappings/signor_phenotype_go.md`). |
| ChEBI chemicals | Not created here since S2-03b: resolved against the ChEBI dataset (`--chemistry`); secondary ids rewritten and counted; unresolved ids quarantine the claim (`unresolved_identifier`) or block the complex (ADR 0012) |
| PubChem chemicals and RNAs (RNAcentral) | Created with SIGNOR's display name as label. RNA taxon comes from the RNAcentral `_taxid` suffix. |

**Never imported:**
- ANNOTATOR. Quarantine `raw` is built from an allowlist of the pinned columns.
- SIGNOR scores (not in the release; never confidence).

**Quarantine reasons (rows):**
- `source_inferred_without_premises` (NOTES "inferred from … family member", case-insensitive);
- `unsupported_entity_type` (stimuli, fusion proteins, antibodies: no faithful entity type yet);
- `unsupported_identifier_database`;
- `protein_chain_not_represented`;
- `unresolved_identifier`;
- `ambiguous_secondary_accession`;
- `dangling_signor_entity` (not in the lists);
- `signor_entity_quarantined` (listed, but quarantined);
- `invalid_identifier`;
- `invalid_taxon`;
- `effect_not_mapped`;
- `invalid_direct_value`;
- `no_faithful_predicate`;
- `predicate_domain_violation` / `predicate_range_violation`;
- `duplicate_record_id`.

**Oct2026 accounting** (integration test; adapter `signor-tsv/0.2.0`, S2-02e, with protein families):

| Item | Count |
|---|---|
| Rows | 43,727 = 42,281 accepted + 1,446 quarantined (S2-02c, before families: 39,975 + 3,752) |
| Assertions | 38,091, of which 2,799 are complex memberships and 719 family memberships |
| Evidence | 43,052 = accepted rows + one per accepted complex and family |
| Complexes | 682 accepted, 9 with undetermined taxon (e.g. the SARS-CoV/CoV-2 spike–ACE2 complexes, the EBV gH:gL:gp42 complex) |
| Families | 89 accepted (all human), 3 rejected (`family_taxon_undetermined`: Interferon-type-I, ambiguous secondary accession; Viral protein; RING E3 ligase, unresolved members); 1 `duplicate_member` (HLA2 beta chain lists P01911 and its secondary accession P01912) |
| Entities | 1,553 chemicals, 227 phenotypes, 161 RNAs, 682 complexes, 89 protein families |

Main row reasons:

| Reason | Rows |
|---|---|
| Family-inferred | 475 |
| Unsupported entity types (stimuli, fusion proteins, antibodies) | 436 |
| Domain/range violations | 242 |
| Rows on quarantined complexes or families | 57 |
| Unresolved / ambiguous / chain identifiers | 231 |

4,230 accepted rows have an experimental taxon that differs from an entity's UniProt taxon, e.g. a mouse experiment on human accessions. Both facts are kept: `Context.taxon_id` holds the experiment's taxon, and the entity keeps its UniProt taxon. A strict human query excludes these rows by context. `lcbkg query paths` flags such edges (`experimental_taxon_differs_from_entity_taxon`).

Together with the UniProt human and rodent datasets, all SIGNOR records pass build validation.

## Known limitations

- The entity lists are current at download time, not tied to the Oct2026 release. Dangling ids must be counted and quarantined by the adapter.
- SIGNOR aggregates curated literature. Several rows citing one PMID are not independent replications (AGENTS.md 7).
- The SIGNOR score is not imported as confidence.
- Upstream data-entry slip: the ANNOTATOR cell of `SIGNOR-282579` contains a drug name instead of a user name. It is not read either way.
- Stimuli, fusion proteins and antibodies have no faithful `EntityType`. Rows using them are quarantined until a typing decision (schema change) is made. Protein families are typed since S2-02e (ADR 0010).
- PubChem chemical and RNA entities are created from SIGNOR display names. A future RNAcentral adapter will produce the same identifiers and must take them over as ChEBI did (S2-03b), otherwise `duplicate_id`. ChEBI chemicals come from the ChEBI dataset; with it, Oct2026 resolves all 1,315 cited ChEBI ids (9 through secondary ids) and keeps the same row accounting.
