# Source contract: ChEBI (chemical entities, connected subset)

**Status:** pinned and normalized (S2-03b). Decisions: ADR 0012.

| Item | Value |
|---|---|
| Resource | ChEBI, Chemical Entities of Biological Interest (EMBL-EBI) |
| Release | `258` (2026-12-04): ontology README "ChEBI Release: 258", OBO header `data-version: 258` |
| File | `ontology/chebi.obo.gz` (47,762,986 B), SHA-256 in `configs/sources/chebi.toml` |
| License | CC BY 4.0 per the ontology `LICENSE` file. The README body says "CC Attribution-ShareAlike 4.0"; the discrepancy is recorded and the LICENSE file is followed. Attribution: "ChEBI data is from http://www.ebi.ac.uk/chebi - the version of ChEBI is 258." |
| Citation | Malik A, et al. ChEBI: re-engineered for a sustainable future. *Nucleic Acids Res.* 2026;54(D1):D1768–D1778. doi:10.1093/nar/gkaf1271, PMID 41312627 (verified via PubMed 2026-12-13) |
| Local path | `data/raw/chebi/258/` (git-ignored, read-only) |

**Pinning caveat.** The file is pinned from the current ontology directory. `archive/rel258` did not exist yet on 2026-12-12 (the latest archive was `rel257`). After ChEBI's next release the URL serves other bytes and `lcbkg source fetch` fails on the hash; the release should then appear under `archive/rel258`.

## Commands

```bash
uv run lcbkg source fetch --config configs/sources/chebi.toml
uv run lcbkg source normalize --config configs/sources/chebi.toml --output data/normalized/chebi/258
```

`normalize` reads its seeds from the pinned **raw** Rhea and SIGNOR snapshots next to `chebi.toml`, and with `--with-reactome` also from the Reactome zip (S2-04b; output `data/normalized/chebi/258-reactome`) (`rhea.toml`, `signor.toml`, `signor_complexes.toml`); they must be fetched first. On the workstation it took about 24 minutes and 2.6 GB of memory: about 5 minutes of that is the Rhea RDF parse, and most of the rest is parsing the 261 MB OBO file.

Then Rhea and SIGNOR resolve their ChEBI ids against this dataset:

```bash
U="--identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04"
uv run lcbkg source normalize --config configs/sources/rhea.toml --chemistry data/normalized/chebi/258 $U --output data/normalized/rhea/143
uv run lcbkg source normalize --config configs/sources/signor.toml --chemistry data/normalized/chebi/258 $U --output data/normalized/signor/Oct2026-chebi258
```

## Subset rule (adapter `chebi-obo/0.1.0`)

1. **Seeds.** The ChEBI ids cited by approved Rhea reactions (participants, polymer underlying ids, reactive parts) and by SIGNOR (chemical claim sides with `DATABASE = ChEBI`, complex members). A seed that is the `alt_id` of exactly one term resolves to that term.
2. **Conjugate families.** `is conjugate base of` and `is conjugate acid of` links are followed transitively, in both directions. ATP (SIGNOR's form) and ATP(4−) (Rhea's pH 7.3 form) are two links apart.
3. **Ancestors.** All `is_a` ancestors of the family members.

## Mapping rules

| ChEBI | LCB-KG |
|---|---|
| `[Term]` in the subset | `Entity` chemical entity, class level, no taxon; `label` = `name` |
| `synonym` EXACT | `synonyms` (RELATED, BROAD and NARROW counted, not imported) |
| `is_obsolete`, `replaced_by`, `consider` | `obsolete`, `replaced_by`, `consider` |
| `is_a` (both ends in subset) | `OntologyRelation` `subclass_of` |
| conjugate relationships (both ends in subset) | `OntologyRelation` existential restriction; relation id and label from ChEBI's own `[Typedef]` |
| `alt_id` | `MappingRecord` exact, `source_secondary_id` (alt_id → primary) |
| `alt_id` shared by several terms, or equal to a primary id | quarantined (`alt_id_shared`, `alt_id_is_primary`) |
| other relationships (has role, has functional parent, has part, tautomer, enantiomer, parent hydride, substituent group) | counted, not imported |
| `property_value` (charge, formula, masses, InChI, SMILES), `xref`, `def`, `subset` | counted, not imported |

## Release 258 as normalized (2026-12-13)

| Item | Count |
|---|---|
| Terms in the file | 219,229 (1 obsolete) |
| Seeds | 15,402 (Rhea 14,389, SIGNOR 1,315, overlapping); 15,391 primary, 11 via `alt_id`, 0 unresolved |
| Subset | 26,685 terms, none quarantined |
| Relations | 44,163 `is_a`; 6,301 `is conjugate acid of`; 6,301 `is conjugate base of` |
| Conjugate links to terms outside the subset (from ancestors) | 124, dropped |
| `alt_id` mappings | 12,946 |
| Relationships not imported (subset terms) | has role 14,913; has functional parent 6,671; is enantiomer of 912; is tautomer of 791; has parent hydride 574; is substituent group from 289; has part 244 |

Downstream, with this dataset:
- **Rhea 143:** 18,612 reactions accepted, 0 quarantined. Its 85,011 small-molecule participant lookups resolved, 5 of them through a secondary id. 35,638 catalysis assertions.
- **SIGNOR Oct2026:** all 1,315 distinct cited ChEBI ids resolved, 9 through a secondary id. The row accounting is unchanged (42,281 of 43,727 accepted), and exactly 19 assertions changed identifier because of the 9 rewritten ids. The rewrites, as listed in `coverage.json` (`chemistry.secondary_ids`), are CHEBI:1219→28612, 535597→34687, 681→16787, 91372→228209, 91617→3090, 92322→183083, 93235→5121, 94128→131174 and 94525→197437.

## Limitations

- A subset, not all of ChEBI. A chemical that neither Rhea nor SIGNOR cites, and that is not an ancestor or conjugate form of one that is, is absent.
- Conjugate forms are distinct entities. Queries that treat them as one compound must expand explicitly and say so (S2-03c).
- Formula and charge are not imported, so the graph cannot check reaction balance (Phase 4).
- ChEBI roles (e.g. "inhibitor", "human metabolite") are not imported; they are classifications, not mechanisms.
