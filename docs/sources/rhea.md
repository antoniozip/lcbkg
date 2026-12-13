# Source contract: Rhea (curated biochemical reactions)

**Status:** pinned and normalized (S2-03a adapter, first real run S2-03b against ChEBI 258). Decisions: ADR 0012.

**Real run (2026-12-13):**
- **Reactions:** 18,612 accepted, 393 preliminary and 297 obsolete filtered, 0 quarantined.
- **ChEBI:** 85,011 small-molecule participant lookups resolved, 5 via a secondary id.
- **Compounds and coefficients:** 2,244 `rheacomp` compound entities, 2,021 has-part axioms (0 reactive parts unresolved), 184 symbolic coefficients.
- **Catalysis:** 35,638 assertions from 57,587 collapsed rows. Of the 404,521 rows, 343,818 were filtered because the protein is not in the human/rodent Swiss-Prot datasets, 3,116 because the reaction was not imported, and 0 were quarantined.
- **Cost:** about 16 minutes and 2.6 GB on the workstation.

| Item | Value |
|---|---|
| Resource | Rhea, the reaction knowledgebase (SIB Swiss Institute of Bioinformatics) |
| Release | `143` (2026-11-04), from `https://ftp.expasy.org/databases/rhea/rhea-release.properties` |
| Files | `rdf/rhea.rdf.gz` (8,875,804 B), `tsv/rhea-directions.tsv` (456,168 B), `tsv/rhea2uniprot_sprot.tsv` (8,921,353 B); SHA-256 in `configs/sources/rhea*.toml` |
| License | CC BY 4.0 for all copyrightable parts (`LICENSE.txt`); the copyright statement must accompany each copy |
| Citation | Bansal P, et al. Rhea, the reaction knowledgebase in 2022. *Nucleic Acids Res.* 2022;50(D1):D693–D700. doi:10.1093/nar/gkab1016, PMID 34755880 (verified via PubMed 2026-12-12) |
| Local path | `data/raw/rhea/143/`, `data/raw/rhea-directions/143/`, `data/raw/rhea-uniprot-swissprot/143/` (git-ignored, read-only) |

**Pinning caveat.** The files are pinned from the current-release directory. After Rhea's next release that URL serves other bytes, and `lcbkg source fetch` fails on the hash. The whole release is archived upstream as `old_releases/143.tar.bz2` (404 MB); the workstation snapshot is the working record.

## Commands

```bash
for c in rhea rhea_directions rhea2uniprot_sprot; do uv run lcbkg source fetch --config configs/sources/$c.toml; done
uv run lcbkg source normalize --config configs/sources/rhea.toml \
    --chemistry <normalized ChEBI dir> \
    --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
    --output data/normalized/rhea/143
uv run pytest -q -m integration tests/integration/test_rhea_real.py   # about 5 minutes
```

`normalize` exits 1 when anything is quarantined.

## Release 143 as parsed (adapter `rhea/0.1.0`, recon 2026-12-12)

| Item | Count |
|---|---|
| Master reactions | 19,302: Approved 18,612, Preliminary 393, Obsolete 297 |
| Transport reactions (non-obsolete) | 1,627 |
| `isChemicallyBalanced = false` | 7 (none Approved) |
| Master → master hierarchy links | 5,527 (counted, not imported) |
| Compounds | 13,308 small molecules (ChEBI); 1,269 generic polypeptides and 713 generic polynucleotides (`GENERIC:`); 265 polymers (`POLYMER:`) |
| Transport participant sides | In 2,748, Out 2,695 |
| ChEBI ids cited by approved reactions (seeds for S2-03b) | 14,389 |
| Catalysis rows (all species) | 404,521 |
| Parse problems | 0 |

## Mapping rules

| Rhea | LCB-KG |
|---|---|
| Approved master reaction `rh:<id>` | `ReactionEvent` `rhea:<id>`, `epistemic_status` imported_curated, empty context, `direction` unknown |
| `isTransport = true` | `event_type` transport; otherwise biochemical reaction |
| Side `_L` / `_R` | role `reactant` / `product` (sides only; no direction implied) |
| `rh:contains<n>` | `stoichiometry = n` |
| `containsN`, `contains2n`, `containsNplus1`, `containsNminus1` | `stoichiometry` null; evidence annotation `coefficient:<entity_id>|<role>[|<side>]` = `N` / `2n` / `N+1` / `N-1` |
| `rh:location` In / Out | `location_side` in / out; `compartment_id` null |
| `isChemicallyBalanced` | `balanced` only if true and all coefficients known; `unbalanced` if false; otherwise `unknown` |
| PubMed `rh:citation` | one `Evidence` per event, `publication_ids` `pubmed:<n>` |
| Small molecule `CHEBI:n` | participant `CHEBI:n` after resolution against the ChEBI dataset (secondary → primary with `cited_id:` annotation; obsolete/ambiguous/unknown → reaction quarantined `unresolved_identifier`) |
| `GENERIC:<n>`, `POLYMER:<n>` | `Entity` `rheacomp:<n>`, chemical entity, no taxon, label = Rhea name, source record id = the Rhea accession |
| Polymer `rh:underlyingChebi` | `Entity.xrefs` (not identity) |
| Generic `rh:reactivePart` ChEBI | `OntologyRelation` existential restriction, `has part` (unresolved parts are counted and skipped) |
| `rhea2uniprot_sprot.tsv` row | grouped per (primary accession, master): assertion protein **capable of** `rhea:<master>`, context taxon = protein taxon, evidence annotation `DIRECTION` |

## Quarantine and filters

| Case | Outcome |
|---|---|
| Preliminary / Obsolete reaction | filtered, counted (`filtered_preliminary`, `filtered_obsolete`) |
| Any other status | reaction quarantined, `unknown_status` |
| Catalysis row whose accession is obsolete or ambiguous in the loaded UniProt datasets | quarantined, `unresolved_identifier` |
| Unknown coefficient property, unknown compound class, missing side, participant without compound, unknown location | reaction quarantined with that code |
| ChEBI participant not resolvable | reaction quarantined, `unresolved_identifier` |
| Event fails the contract (e.g. two cited ids rewritten to one primary) | reaction quarantined with the contract's code |
| Catalysis row whose `MASTER_ID` disagrees with `rhea-directions.tsv` | quarantined, `master_mismatch` |
| Catalysis row with an id absent from `rhea-directions.tsv` | quarantined, `unknown_reaction_id` |
| Catalysis row for a reaction not imported | filtered, `filtered_reaction_not_imported` |
| Catalysis row for a protein not in the loaded UniProt datasets | filtered, `filtered_protein_not_in_store` |

Accounting: reactions input = accepted + filtered + quarantined; catalysis rows input = collapsed + filtered + quarantined. Both are in `coverage.json`.

## Not imported

Directional and bidirectional reaction ids as records, the reaction hierarchy, EC numbers, GO and other cross-references (`rdfs:seeAlso`), equations in HTML, TrEMBL catalysis, and Rhea's cross-reference files to KEGG, MetaCyc and Reactome.

## Limitations

- Rhea reactions are not claims about a cell, a taxon or a compartment. A path that combines them with signalling claims is a candidate mechanism, not an observed one.
- Direction is unknown for every imported reaction.
- Catalysis states a capability of the protein, not occurrence in a context.
- Bioregistry 0.16.1's `rhea` pattern accepts only 5-digit ids.
