# S2-03: Rhea reactions and ChEBI chemistry in the energy-stress store

**Date:** 2026-12-13 · **Spec:** `plan/S2-03-rhea-chebi-design.md`, ADR 0012 · **Plans:** `plan/S2-03a-rhea.md`, `plan/S2-03b-chebi-signor.md`, `plan/S2-03c-store-reactions.md` · **Follows:** S2-02f/g (`docs/reports/s2-02f-phenotype-bridge.md`)

**Scope of the claims made here.**
- Rhea reactions are curated chemistry with **unknown direction and unknown context**. A reaction listed for AMP is a candidate reaction, not a reaction shown to run in a human cell.
- A catalyst means a Swiss-Prot entry is *capable of* the reaction, as stated by Rhea's UniProt mapping, not that it catalyses it in a given cell or condition.
- Conjugate expansion is a query choice. AMP and AMP(2−) stay distinct entities.

## 1. Inputs

| Input | Version | Records in the store |
|---|---|---|
| UniProtKB/Swiss-Prot human, rodents | 2026_04 | protein identity |
| SIGNOR (resolved against ChEBI) | Oct2026; lists `snapshot-2026-12-10` | 38,091 assertions |
| GO | 2026-08-05 | classes and axioms |
| ChEBI connected subset | 258 | 26,685 entities, 56,765 relations, 12,946 `alt_id` mappings |
| Rhea | 143 | 18,612 reaction events, 2,244 compound entities, 35,638 catalysis assertions |
| Phenotype → GO bridge (regenerated) | table `a703ad47d18d`, curator-reviewed 2026-12-12 | 1,142 inferred claims |

The commands are in `docs/sources/chebi.md` (order: fetch Rhea and SIGNOR; normalize ChEBI, then Rhea, then SIGNOR). The bridge was regenerated with the ChEBI dataset as an extra `--identity`, so chemical subjects stay typed:

```bash
uv run lcbkg derive signor-phenotype-go --signor data/normalized/signor/Oct2026-chebi258 \
    --go data/normalized/go/2026-08-05 \
    --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
    --identity data/normalized/chebi/258 \
    --output data/derived/signor-phenotype-go/a703ad47d18d-chebi258
uv run lcbkg build --config configs/energy_stress.toml --output data/releases/energy-stress-s2-03c
```

## 2. What changed relative to the S2-02g store

- **Bridge.** 1,142 derived claims; skipped: `not_exact` 335, `subject_outside_domain` 30. These counts and skip reasons equal S2-02g's, as expected: chemicals were already outside the bridge domain.
- **SIGNOR.** The row accounting is identical (42,281 of 43,727 accepted). The 1,553 SIGNOR-made chemical entities are gone; ChEBI now supplies the ChEBI chemicals, and 244 PubChem entities remain. 19 assertions changed identifier because 9 cited ChEBI ids were secondary ids, rewritten to their primary (listed in `chemistry.secondary_ids` of SIGNOR's coverage).
- **Schema.** Records are written as 0.2.0 (`Participant.location_side`).

## 3. Store

| Item | Value |
|---|---|
| Path | `data/releases/energy-stress-s2-03c` |
| Content hash | `bfca1fb203bd430213d99712b7d3b9d57e57eab27e7566ed16de75b264073838` |
| Reproducibility | a second build gave the same content hash and identical record files; only `build_run.json` (the run log, with timestamps) differs |
| Accepted | 669,612 records: 175,653 entities, 74,871 assertions, 97,302 evidence, 18,612 reaction events, 132,420 ontology relations, 170,743 mappings, 11 source manifests |
| Quarantined | 2,679 mappings, all `secondary_id_shared` (UniProt demerged accessions, as in every earlier store) |
| Release-ready | no: SHACL off, quarantine non-empty |
| Build | about 3 minutes, 2.7 GB on the workstation |

## 4. Competency question: reactions involving AMP

Query: `lcbkg query reactions --input data/releases/energy-stress-s2-03c --chemical CHEBI:16027 --expand conjugates --taxon NCBITaxon:9606`. Here CHEBI:16027 is "adenosine 5'-monophosphate", the form SIGNOR cites (2 SIGNOR claims involve it).

| Query | Reactions | With a human catalyst |
|---|---|---|
| exact (no expansion) | 0 | 0 |
| `--expand conjugates` | 626 | 148 |

- **No exact match.** Rhea writes AMP as its pH 7.3 species, "adenosine 5'-monophosphate(2-)" (CHEBI:456215). Without expansion the two never meet, and that is the correct answer to the literal question.
- **With expansion,** every match is via that conjugate, and the output gives the path (CHEBI:16027 → … → CHEBI:456215).
- **Adenylate kinase.** RHEA:12973, ATP(4−) + AMP(2−) = 2 ADP(3−), lists 8 human catalysts, all adenylate kinases: AK1 (P00568), AK2 (P54819), AK4 (P27144), AK5 (Q9Y6K8), AK6 (Q9Y3D8), AK7 (Q96M32), AK8 (Q96MA6) and AK9 (Q5TCS8). Each has evidence from Rhea's UniProt mapping, and the reaction carries Rhea's PubMed citations.
- **Caveats.** The answer states that direction is unknown (AMP on side L is not established as consumed) and that context is unknown.
- **Strict taxon filter.** Without `--taxon` the same 626 reactions are returned, with catalysts from several species.
- **Negative control.** Querying a protein (AK1) is rejected: it is not a chemical entity.

These checks are pinned in `tests/integration/test_cq_reactions.py`. The energy-stress causal CQs (`tests/integration/test_cq_energy_stress.py`) pass unchanged on the new store.

## 5. Limitations

- Direction is unknown for every Rhea reaction; a "consumes" question can only be answered as "participates on side L/R".
- No context: no reaction is placed in a cell type, compartment or taxon. Catalyst taxon is the protein's, and catalysis is a capability.
- Only conjugate and subclass expansion are offered, each starting from the query term; they do not chain. A neutral class such as a nucleoside monophosphate therefore finds few Rhea reactions even with both expansions, because its pH 7.3 subclasses are not reached. Reactions written on broader classes (e.g. "a primary alcohol" for ethanol) are not found from the specific compound.
- `--written-side` filters on the side the equation is written on, which is not direction.
- Reference integrity: the store build validated every reference, and the only quarantine is the identity-side `secondary_id_shared` (no dangling participant, catalyst, ChEBI or SIGNOR reference).
- Formula and charge are not imported; reaction balance is Rhea's statement, not checked here.
- ChEBI is a subset: a chemical neither Rhea nor SIGNOR cites (and not an ancestor or conjugate of one) is absent.
- The store is not release-ready (SHACL off; identity quarantine).
