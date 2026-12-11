# S2-02f: SIGNOR phenotype → GO process bridge

**Date:** 2026-12-11 · **Spec:** ADR 0011 · **Plan:** `plan/S2-02f-phenotype-go-bridge.md` · **Follows:** S2-02d (`docs/reports/s2-02d-energy-stress.md`), S2-02e (protein families)

**Scope of the claims made here.**
- The bridge claims are **inferred**. They rest on a mapping table that was drafted by the implementing agent and is **unreviewed** (user decision, ADR 0011 decision 6).
- They state only that an entity affects a GO process's rate in the direction SIGNOR states. That is SIGNOR's statement read through the mapping; it is not a mechanism step inside the process and not a net biological effect.
- SIGNOR's own claims are unchanged.

## 1. Inputs and derivation

| Input | Version |
|---|---|
| SIGNOR (normalized, with protein families) | Oct2026; entity lists `snapshot-2026-12-10` |
| GO | 2026-08-05 |
| UniProtKB/Swiss-Prot human, rodents (identity) | 2026_04 |
| Mapping table `ontologies/mappings/signor_phenotype_go.tsv` | SHA-256 prefix `a95bdbe05213` |
| Bridge predicate | *acts upstream of or within* (RO:0002264), sign per assertion (ADR 0011 decision 3 amendment) |

```bash
uv run lcbkg derive signor-phenotype-go --signor data/normalized/signor/Oct2026 \
    --go data/normalized/go/2026-08-05 \
    --identity data/normalized/uniprot/human-2026_04 --identity data/normalized/uniprot/rodents-2026_04 \
    --output data/derived/signor-phenotype-go/a95bdbe05213
```

| Derivation fact | Value |
|---|---|
| Mapping rows | 227: 162 exact, 29 close, 13 broad, 4 narrow, 19 none |
| SIGNOR claims into a phenotype (premises) | 1,507 |
| Bridge claims derived | 1,194 |
| Premises skipped | 313, all `not_exact` (phenotype not mapped exactly). None were negated, unsigned, uncurated or out of domain. |
| Mapping records | 227, all labelled "agent-proposed, unreviewed" |

The first real-data run derived only 343 claims: protein subjects had no entity type because the identity datasets were not loaded. That was fixed (regression test `test_subject_types_come_from_identity_datasets`). Unknown subject types are now counted, never silently treated as out of domain.

## 2. Store

`lcbkg build --config configs/energy_stress.toml` (now five inputs):

| Build fact | Value |
|---|---|
| Records accepted | 461,810 (S2-02e: 460,389, + 1,194 bridge claims + 227 mapping records) |
| Quarantined | 2,679, all `secondary_id_shared` (unchanged) |
| Content hash | `dd9a294a3eeb12819e831d6ac3538b09b253b41eacabf6fb78117d3824534a7c`; a second build is byte-identical (`cmp`, every record file and `build_manifest.json`) |
| Release-ready | no: SHACL off, and the store holds unreviewed agent-drafted mappings |

## 3. Energy-stress question (human context)

| Query | Result |
|---|---|
| Strict default, AMPK → GO:0006914 or the SIGNOR Autophagy phenotype | **No path, unchanged.** The existing CQ tests pass on the rebuilt store. |
| Strict + `--include-inferred`, AMPK → GO:0006914 *autophagy*, ≤2 steps | 2 paths: AMPK ⊣ mTORC1 → autophagy; AMPK → ULK1/Atg13/Fip200 → autophagy |
| same, ≤3 steps | 4 paths, adding AMPK ⊣ mTORC1 ⊣ ULK1 complex → autophagy and AMPK → ULK1 complex ⊣ mTORC1 → autophagy |
| Permissive + inferred, ≤3 steps | the 4 above, plus AMPK → PAQR3 → Vps34 Complex I → autophagy, flagged `unknown_context:taxon_id` |

Every path ends in a bridge claim flagged `inferred`. **None has a composed sign.** SIGNOR states no subject variable, so at each join the upstream edge's variable (activity) does not match, and no overall effect of AMPK on autophagy is claimed.

**Bridge edges, hand-checked against the release rows.** Publications were looked up in PubMed on 2026-12-11; the first two were already checked in S2-02d.

| Bridge claim | Premise (SIGNOR claim) | Record | Publication | Note |
|---|---|---|---|---|
| mTORC1 → autophagy, −1, process rate | mTORC1 *causally influences* Autophagy (phenotype), −1, human | SIGNOR-209922 | Dunlop & Tee, *Biochem Soc Trans* 2013, PMID 23863160 (review) | "autophagy was switched off when mTORC1 was active" |
| ULK1/Atg13/Fip200 → autophagy, +1, process rate | ULK1 complex → Autophagy, +1, human | SIGNOR-209907 | same review | The complex helps produce the phagophore membrane: it acts **within** autophagy, which is why the bridge relation is "upstream of **or within**" |
| Vps34 Complex I → autophagy, +1, process rate (permissive only) | Vps34 Complex I → Autophagy, +1, taxon unknown | SIGNOR-260325 | Ohashi Y, Tremel S, Williams RL. *J Lipid Res* 2019;60(2):229-41, PMID 30397185, doi:10.1194/jlr.R089490 (review) | Complex I is "critical for early events in autophagy"; no organism stated, so it never counts as human |

Mapping row behind all three: SIGNOR-PH31 Autophagy → GO:0006914 *autophagy*, `exact` (name match; SIGNOR's description is a shorter wording of the same process), agent-drafted, unreviewed.

## 4. Limitations

- **Unreviewed mappings.** All 227 rows are the agent's judgement. 162 exact rows drive 1,194 inferred claims. A curator review (promotion workflow) is future work.
- **No composed signs.** Bridge claims make a process reachable but do not compose with upstream steps, because SIGNOR states no subject variable. Answers list candidate mechanisms only.
- **Reviews as evidence.** All three bridge premises rest on reviews, and two share one review. They are not independent replications.
- **Phenotypes as causes** (84 SIGNOR rows) are not bridged.
- **Inferred claims are hidden by default.** A strict query needs `--include-inferred` to see them.
- **Query latency.** The probe that ran these queries (three projections) took about 50 minutes on the loaded workstation.
