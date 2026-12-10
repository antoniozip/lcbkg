# Source contract: SIGNOR

**Status:** pinned (S2-02a). Adapter not yet implemented (S2-02c). Decisions: ADR 0009.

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
```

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

## Known limitations

- The entity lists are current at download time, not tied to the Oct2026 release. Dangling ids must be counted and quarantined by the adapter.
- SIGNOR aggregates curated literature. Several rows citing one PMID are not independent replications (AGENTS.md 7).
- The SIGNOR score is not imported as confidence.
