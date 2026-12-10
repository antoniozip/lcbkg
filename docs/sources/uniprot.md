# Source contract: UniProtKB/Swiss-Prot (protein identity)

**Status:** pinned and normalized (S2-02b). Decisions: ADR 0009 (decision 6).

| Item | Value |
|---|---|
| Resource | UniProtKB/Swiss-Prot (reviewed), taxonomic divisions `human` and `rodents` |
| Release | `2026_04` (04-Nov-2026), from `current_release/relnotes.txt` and the divisions `RELEASE.metalink` (`<version>2026_04</version>`); the metalink MD5s matched the downloads |
| Files | `uniprot_sprot_human.dat.gz` (119,015,991 B), `uniprot_sprot_rodents.dat.gz` (74,574,690 B), pinned by SHA-256 over the gzip bytes: `configs/sources/uniprot_sprot_{human,rodents}.toml` |
| License | CC BY 4.0, as declared in the release metalink; redistribution permitted with attribution |
| Citation | UniProt Consortium. UniProt: the Universal Protein Knowledgebase in 2027. *Nucleic Acids Res.* 2026, online 2026-12-08, doi:10.1093/nar/gkag1225, PMID 43150870 (via PubMed 2026-12-10; volume and pages not yet assigned) |
| Local path | `data/raw/uniprotkb-swissprot-{human,rodents}/2026_04/` (git-ignored, read-only) |

**Pinning caveat.** UniProt's `previous_releases/` archive holds only whole-release tarballs (e.g. `uniprot_sprot-only2026_03.tar.gz`, 1.7 GB, all species), not division files. By user decision (2026-12-10) the division files are pinned from the mutable `current_release/` path. After UniProt release 2026_05, that URL serves other bytes and `lcbkg source fetch` fails on the hash. The workstation snapshot is then the record: keep and archive it.

## Commands

```bash
uv run lcbkg source fetch --config configs/sources/uniprot_sprot_human.toml      # network; once
uv run lcbkg source verify --config configs/sources/uniprot_sprot_human.toml     # offline
uv run lcbkg source normalize --config configs/sources/uniprot_sprot_human.toml --output data/normalized/uniprot_human
uv run pytest -q -m integration tests/integration/test_uniprot_real.py           # slow
```

`normalize` exits 1 when the adapter quarantines anything. For 2026_04 it quarantines nothing and exits 0; ambiguous secondary accessions are quarantined later, by build validation.

On the loaded workstation (load average ~42 on 32 cores), one division took about 4 minutes and peaked at 530 MB RSS. About half of that is the shared ID minting and canonical rendering.

## Mapping rules (adapter `uniprot-flat/0.1.0`)

The flat file is verified by hash, then decompressed as a stream from the same in-memory bytes (`iter_verified_lines`). `fetch`/`verify` also decompress and decode the whole file once, so a pinned but unreadable file fails at verification.

| UniProt | LCB-KG |
|---|---|
| reviewed entry, primary accession `AC[0]` | `Entity` `uniprot:<AC>`, `entity_type = protein`, `ontological_level = class` |
| `OX NCBI_TaxID` (exactly one) | `taxon_id = NCBITaxon:<id>`. This is the only source of protein taxon in LCB-KG |
| `DE RecName: Full=` (exactly one, entry level) | `label` (evidence tags `{ECO:…}` removed) |
| entry-level `Short=` and `AltName: Full=` | `synonyms` |
| names under `DE Contains:` / `Includes:` | not imported (they name chains or domains, not the entry); counted |
| `AltName: CD_antigen= / INN= / Allergen=`, `EC=` | not imported; counted |
| `GN Name= / Synonyms=` | not imported. A gene symbol is not a protein name; gene and protein are linked only through gene ids |
| `DR HGNC`, `MGI`, `RGD`, `GeneID` | `xrefs` `hgnc:`, `MGI:`, `rgd:`, `NCBIGene:` (normalized via the prefix registry). These are source cross-references to **gene** records, never identity merges |
| secondary accessions `AC[1:]` | `MappingRecord` `exact`, `source_secondary_id`, subject = entry |
| `CC ALTERNATIVE PRODUCTS` isoform `IsoId` of the entry's own accession | `Entity` `uniprot.isoform:<id>`, `protein_isoform`, same taxon; label constructed as `<recommended name> isoform <Name>`; isoform `Synonyms=` as synonyms; plus a `MappingRecord` `broad`, `source_xref`, from isoform to entry (the entry covers all its isoforms; not an identity) |
| one isoform listed under several of the entry's own `IsoId`s | one entity (first id); the others become `exact` `source_xref` aliases of it (none in 2026_04) |
| `IsoId` with another entry's accession (`Sequence=External`, multi-id lists) | not created here; counted (`other_entry_accession`), or `entry_secondary_accession` when the base is the entry's own secondary accession |
| `FT CHAIN … /id="PRO_…"` | not represented in this step. SIGNOR `-PRO_` ids stay unresolved |
| `PE`, `KW`, `FT`, `SQ`, references, `DT`, `OS`/`OC` | not imported |

**Quarantine.**

- Whole entry: `flatfile_syntax_error` (malformed line, stray sequence data, missing `//`, unknown `DE` line, unparsed `DE` name text, `SubName`), `not_reviewed_entry`, `invalid_accession`, `taxon_not_unique`, `recommended_name_not_unique`, `duplicate_accession` (all copies).
- Secondary accessions: the adapter emits **every** claim. Build validation (dataset-wide, over all loaded sources) quarantines all claims on an accession claimed by several subjects (`secondary_id_shared`, i.e. demerged) or equal to a loaded entity (`secondary_id_is_primary`). Deciding per file would be wrong: an accession demerged into several rodent entries and one human entry would leave the human claim standing as a cross-species route.
- Value level, dropped with counts and listed in `dropped_values`: invalid secondary accessions, isoform ids or gene ids.

## Real-data accounting (2026_04)

| | human | rodents |
|---|---|---|
| entries (all accepted) | 20,429 | 27,286 |
| taxa | 1 (9606) | 570 (10090: 17,285; 10116: 8,239; …) |
| isoform entities / other-entry isoform ids / ids on the entry's own secondary accession | 32,865 / 240 / 105 | 16,401 / 186 / 102 |
| secondary-accession claims emitted / of them ambiguous within the file | 70,628 / 794 | 36,711 / 1,250 |
| gene xrefs | HGNC 20,380; NCBI Gene 19,313 | MGI 17,199; RGD 8,173; NCBI Gene 24,510 |
| dropped values | 0 | 0 |

Validated together (human + rodents, as `lcbkg build` sees them), all entities pass. The only quarantine is 2,679 secondary-accession claims (`secondary_id_shared`):

- 794 + 1,250 for accessions demerged within one division;
- the rest for accessions claimed across divisions. 433 accessions are claimed in both divisions, 215 of them by exactly one entry in each.

Every surviving secondary has exactly one claimant and is not a primary accession.

## Findings relevant to SIGNOR (S2-02c)

Of SIGNOR Oct2026's 8,294 protein identifiers:

| Outcome | Count | Notes |
|---|---|---|
| Resolve to human Swiss-Prot entries | 8,206 | |
| Resolve to rodent entries | 0 | |
| Isoform ids (all resolve) | 27 | |
| `-PRO_` chain ids | 18 | |
| Resolve only through a secondary accession | 0 | |
| Unresolved | 43 | mostly viral accessions, outside these divisions |

**SIGNOR uses human accessions even when its experimental organism (`TAX_ID`) is mouse, rat or another species.** The curator has normalized the protein to its human entry. S2-02c must therefore keep `Context.taxon_id` (experiment) and the entity taxon (UniProt) as separate facts and make the species difference visible. It must not hide it, and it must not "correct" the entity to a rodent ortholog.

433 secondary accessions are claimed in **both** the human and the rodent division, i.e. demerged across species. A lookup through such an accession is ambiguous and must not resolve to either entry. Build validation enforces this (`secondary_id_shared`). A lookup that runs before build, such as the S2-02c adapter, must apply the same rule: a secondary is usable only with a unique owner across all loaded UniProt datasets.

## Known limitations

- Only reviewed entries of two divisions. Proteins of other species (e.g. viral proteins in SIGNOR) remain unresolved.
- Isoform labels are display strings built by the adapter; isoform identity is the UniProt isoform id.
- Gene ↔ protein links are cross-references only. No gene entities are created (NCBI Gene/HGNC adapters are out of scope for S2-02).
- Bioregistry 0.16.1's `uniprot.isoform` pattern is malformed. A reviewed local override is used: the registry's `uniprot` accession pattern followed by `-<digits>`, bound to the exact upstream pattern it replaces (`ontologies/prefixes/local_prefixes.json`).
