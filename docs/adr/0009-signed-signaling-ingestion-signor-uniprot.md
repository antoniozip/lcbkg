# ADR 0009: Signed signaling ingestion (SIGNOR) and protein identity (UniProt)

**Status:** Proposed  
**Date:** 2026-12-10  
**Deciders:** TBD (drafted during S2-02a; requires review)

## Context

PLAN.md 10 item 8 (S2-02) requires one end-to-end mechanistic question with an evidence trace before ingestion expands. The scoping note `plan/S2-02-scoping.md` selects CQ3, narrowed: *in human, which signed causal mechanisms connect energy stress (AMPK) to autophagy, with supporting and challenging evidence per edge*. This needs:

- a curated signed causal source: SIGNOR, PLAN.md 4 stage 2;
- protein identity from an identity source, never from the interaction source (AGENTS.md 6).

The design choices below were made by the user on 2026-12-10 and are recorded in the scoping note:

- protein identity from UniProt Swiss-Prot human + rodent divisions;
- SIGNOR `DIRECT = f` → directness unknown;
- BTO cell/tissue → Evidence only.

## Decision

1. **SIGNOR relation release (S2-02a).** Pin the official archived quarterly release `https://signor.uniroma2.it/releases/Oct2026_release.txt`:
   - resource `SIGNOR`, release `Oct2026`, as named by SIGNOR;
   - SHA-256 and size as in `configs/sources/signor.toml`;
   - CC BY 4.0 per the SIGNOR documentation and about pages;
   - citation: Lo Surdo et al., *Nucleic Acids Res.* 2026;54(D1):D682–D690, doi:10.1093/nar/gkaf1237, PMID 41243950. Taken from the SIGNOR about page; volume and pages confirmed via PubMed metadata on 2026-12-10.

   The file is the full SIGNOR causal dataset at that release, all organisms.
2. **SIGNOR entity lists (S2-02a).** Complex membership, protein family membership, phenotype and stimulus definitions are not part of the release file and are not versioned by SIGNOR. They are served only by an HTML form: a POST to `download_complexes.php`, where a plain GET returns a 25-byte error page. The code sends URL-encoded POSTs; a multipart POST was tried by hand with curl and gave the same bytes. They are pinned as **dated content-hashed snapshots**:
   - `release_kind = "dated_snapshot"` and label `snapshot-2026-12-10`, the pin date. The label names the snapshot directory and `snapshot_id`; the manifest's official `release` field stays **null**, so it is never presented as a SIGNOR release. Labels of the form `snapshot-YYYY-MM-DD` are enforced, and `official` configs may not use them. Because the label is the pin date, a later byte-identical fetch keeps it while `retrieval_timestamp` records the actual fetch;
   - pinned by SHA-256;
   - retrieved by POST.

   By manual check on 2026-12-10, repeated downloads were byte-identical: from the developer machine and from the workstation via `lcbkg source fetch`, and, for the complexes and phenotypes, with both encodings. A later re-fetch that yields different bytes is rejected by design; re-pinning is an explicit config change.
3. **Snapshot machinery.**
   - `SourceConfig.post_form` is an optional, additive field: form fields of an URL-encoded POST, http(s) only, non-empty.
   - `fetch` sends a POST only when it is set.
   - The manifest records the request in `limitations` ("Retrieved by HTTP POST to … with URL-encoded form fields …"), built from the same encoder as the request body. `SourceManifest` has no request field, so the schema is unchanged. A structured retrieval-method field is follow-up debt for the next schema bump.
   - **Redirects of a POST are refused.** urllib would silently re-issue it as a GET to another URL on 301/302/303, which would make the recorded request false. A dedicated opener raises on any redirect, and an answer from a different final URL is also rejected. Nothing is written in either case.
   - Everything else is unchanged: lock, size cap, hash check, read-only hard-link publication, never overwrite.
4. **Format contract.** An opt-in integration test (`tests/integration/test_signor_snapshots.py`) pins:
   - the release header (27 named columns), 43,727 rows, equal row widths, unique `SIGNOR_ID`, 12 EFFECT values, the DIRECT counts;
   - 35 `TAX_ID` values (`-1`: 3,737, empty: 2,087) and 475 rows whose NOTES say "inferred from (70% of) family member(s)";
   - the entity-list headers, row counts and unique id counts;
   - member id kinds: complexes hold UniProt accessions, nested SIGNOR ids and ChEBI ids; families hold UniProt accessions only.

   Phenotype and stimulus rows are verbatim repeats: 1,839 rows for 227 ids, and 252 rows for 27 ids. Upstream format changes fail here instead of being parsed permissively.
5. **Planned adapter semantics (S2-02c; recorded now so pinning matches intent):**
   - **Taxon.** `TAX_ID` is the experimental organism. It goes into `Context.taxon_id`; `-1` or empty means unknown and is never human. Entity taxon comes only from UniProt.
   - **Directness.** `DIRECT = t` is direct. `DIRECT = f` is directness *unknown*, never "indirect", using direction-only RO predicates with the affected variable kept in the qualifier.
   - **Affected variable.** An EFFECT without a stated variable ("up-regulates") keeps `object_variable` unknown. Strict projections exclude such edges; permissive mode flags them. There is no phenotype → `process_rate` filling.
   - **Non-signed effects.** `unknown` maps to unsigned "regulates". "form complex" is non-causal.
   - **Inferred rows.** The 475 rows that NOTES marks "inferred from family member(s)" are quarantined (`source_inferred_without_premises`). The contract requires inferred assertions to name premises, and SIGNOR does not give them.
   - **Cell and tissue.** BTO `CELL_DATA`/`TISSUE_DATA` stay on `Evidence`; `Context` cell type and tissue stay unknown until a BTO → CL/Uberon mapping exists.
   - **Publications.** PMIDs → `pubmed:` ids. "Other" means no publication id. Other id kinds are kept only with a registered prefix.
   - **Scores.** SIGNOR scores are never used as confidence.
6. **UniProt (S2-02b).** Swiss-Prot human and rodent taxonomic-division flat files, release **2026_04**, CC BY 4.0. Source contract: `docs/sources/uniprot.md`.
   - **Pinning (amended at pin time, user decision 2026-12-10).** The plan was an archived release path. At pin time, `previous_releases/release-2026_03/knowledgebase/` held only whole-release tarballs (`uniprot_sprot-only2026_03.tar.gz`, 1.7 GB, all species); no division files exist outside `current_release/`. The division files are therefore pinned from `current_release/knowledgebase/taxonomic_divisions/` by SHA-256 and size:
     - the release id comes from `relnotes.txt` and the divisions `RELEASE.metalink` (`<version>2026_04</version>`), whose MD5s matched;
     - after UniProt 2026_05 a re-fetch fails on the hash, and the workstation snapshot is the record.

     Rejected alternative: filtering the immutable 2026_03 tarball. It is re-fetchable, but it is an older release and needs tar extraction plus a taxon filter.
   - **Snapshots.** `SourceConfig.compression = "gzip"` (additive). The pin is over the bytes as downloaded. `iter_verified_lines` verifies those bytes, then decompresses them as a stream; corrupt gzip or UTF-8 fails while reading. `read_verified_text` refuses compressed snapshots.
   - **Records.** For each reviewed entry:
     - one `protein` entity `uniprot:<primary>`, taxon from `OX` only, label = the recommended name;
     - synonyms are the entry's own short and alternative names; names of chains and domains (`Contains:`/`Includes:`) and gene symbols are excluded;
     - gene xrefs: HGNC/MGI/RGD/NCBI Gene;
     - `exact` `source_secondary_id` mappings for secondary accessions;
     - `protein_isoform` entities `uniprot.isoform:<id>` for the entry's own isoform ids, each with a `broad` `source_xref` mapping to the entry (not an identity).

     Secondary accessions claimed by several entries yield no mapping (quarantined). Peptide chains (`PRO_`) are not represented yet.
   - **Prefixes.** `hgnc`, `MGI`, `rgd` and `uniprot.isoform` were added from the pinned Bioregistry 0.16.1 by `scripts/extract_prefixes.py`. Its `uniprot.isoform` pattern is malformed: an ungrouped alternation, and literal `,` and space characters inside its character classes. It rejects 1,723 valid isoform ids of 2026_04. A new `pattern_overrides` entry in `local_prefixes.json` replaces it with the registry's own `uniprot` pattern plus `-\d+`. The override is bound to the exact upstream pattern it replaces, and loading fails if that pattern changes.
   - **Finding for S2-02c.** SIGNOR Oct2026 protein ids resolve as follows (integration test):
     - 8,206 to human entries and none to rodent entries;
     - 27 isoforms;
     - 18 chains;
     - 43 unresolved, mostly viral.

     SIGNOR uses human accessions also on mouse/rat/other-organism rows. The curator has normalized the protein to its human entry, while `TAX_ID` records the experimental organism. S2-02c keeps both facts and makes the species difference visible. It never rewrites the entity to an ortholog.

     433 secondary accessions are claimed by both divisions (cross-species demerges). A per-file adapter cannot see this. The adapter therefore emits every claim, and a new dataset-wide build-validation check (`secondary_id_shared` / `secondary_id_is_primary`, `lcbkg.validate.checks`) quarantines every `source_secondary_id` claim on an accession that has several claimants or is a loaded entity. On human + rodents together that is 2,679 claims. An earlier per-file quarantine was replaced: it left single claims from the other division standing as cross-species routes. Lookups before build (S2-02c) must apply the same unique-owner rule.
   - **Review fixes (S2-02b code review):**
     - unparsed `DE` text is an entry-level syntax error, not a silent drop;
     - one isoform under several own ids becomes one entity plus `exact` aliases;
     - CC lines wrapped after a hyphen are rejoined without a space;
     - only `{ECO:…}` evidence tags are stripped;
     - gzip `verify` decompresses fully, and `zlib.error` is reported;
     - CURIE patterns match ASCII only (`\d` no longer accepts non-ASCII digits).

7. **SIGNOR adapter (S2-02c), as implemented.** Decision 5 holds, with these refinements (source contract: `docs/sources/signor.md`):
   - **Directness-open relations.** RO has no signed protein-level relation that leaves directness open. `DIRECT = f` therefore maps to the unsigned "regulates activity of" (RO:0011002) / "regulates quantity of" (RO:0011003), with the sign in the qualifier and directness unknown. Both relations were added to the predicate spec (resolved by label from the pinned RO).
   - **Unstated variable and `unknown`.** These map to "causally influences" (RO:0002566). Its RO definition is between continuants and explicitly covers characteristics such as phenotypes. An earlier draft widened "regulates" (a process relation) instead; the review rejected that, and the widening was reverted.
   - **Expression and repression.** "by expression" / "by repression" with `DIRECT = t` keep "regulates quantity of" with directness **unknown**. Transcriptional and post-transcriptional control acts on the gene or transcript, while RO's direct quantity relations imply contact with the protein. `DIRECT = t` stays on the evidence. Stabilization and destabilization keep the direct relations.
   - **"form complex".** Maps to "molecularly interacts with" (binding), not "part of": a binder of a complex is not one of its subunits. With `DIRECT = f` there is no faithful RO relation, so those rows are quarantined (none in Oct2026).
   - **Domain/range enforced in the adapter.** Rows whose predicate does not admit the entity types are quarantined (236 rows), so canonical records never violate the registry.
   - **Entity types without a faithful `EntityType`.** Protein families, stimuli, fusion proteins and antibodies are quarantined (`unsupported_entity_type`) until a schema decision is made. A family-level claim ("one of these members") cannot be stated as a claim about a protein.
   - **Complex taxon.** It is derived from the members: the single taxon of all resolved UniProt members. Any unresolved member leaves it undetermined, so a host–virus complex is never labelled human.
   - **Evidence schema (additive, 0.1.0).** `Evidence.supporting_text` (verbatim source text) and `Evidence.source_annotations` (`SourceAnnotation(name, value)`, source fields kept verbatim and never interpreted) were added with empty defaults. Canonical hashing omits empty values, so existing minted ids are unchanged. JSON Schema, SHACL shapes and the data dictionary are regenerated.
   - **Identity set.** Protein resolution depends on the identity datasets passed in. They are recorded in coverage (`identity_datasets`), and the build must use the same set.
   - **Species difference.** It is kept, not hidden: `Context.taxon_id` = experiment and entity taxon = UniProt; 3,996 rows differ. A per-edge flag in query output is deferred to S2-02d.
   - **Prefixes.** BTO, pubchem.compound, rnacentral, pmc and ncbibook were added from the pinned Bioregistry 0.16.1.

8. **End-to-end question (S2-02d).** Answered on a four-input store (`configs/energy_stress.toml`); report: `docs/reports/s2-02d-energy-stress.md`.
   - **Multi-input builds.** `BuildConfig.inputs` is an additive alternative to `input`; exactly one must be set. Several datasets are validated together, and record locations, input checksums and ignored-file warnings are prefixed with their input directory. The same directory twice (by resolved path), or nested inputs, are refused. Single-input manifests are byte-identical to before (an empty `inputs` is not serialized).
   - **Query output.** `lcbkg query paths --evidence` gives each edge's evidence trace. Every edge carries `query_flags` (including `experimental_taxon_differs_from_entity_taxon`). `excluded_into_target` counts the excluded assertions into the target and their reasons, which helps explain empty strict answers. A path of several edges whose final edge has an unknown affected variable gets no composed sign.
   - **Reproducibility.** Two builds of the store were byte-identical (content hash `821870bb…f419`).
   - **Validation fix.** Duplicate quarantine messages (one entity referenced twice by a record) crashed `validate_dataset`; messages are now de-duplicated.

## Alternatives considered

- **SIGNOR REST API (`getData.php`) or per-organism downloads:** mutable and not release-addressed. The archived release file is the citable, pinnable unit.
- **Skipping the entity lists:** complexes and families carry most AMPK/mTORC1 claims (`SIGNOR-C15`, `SIGNOR-C3`). Without their membership, complex-level and subunit-level claims could not be related, even non-causally.
- **Scraping entity lists from HTML pages:** less stable than the official form download, with the same unversioned content.
- **Treating the snapshot date as a SIGNOR release:** it would invent a version.

## Rationale

The quarterly archive gives a citable, immutable relation release. The entity lists are the only official source of complex/family membership. A dated, hash-pinned snapshot is the AGENTS.md 7 representation of an unversioned source.

## Scientific and engineering consequences

- Relations (Oct2026) and entity lists (current at download) may disagree: an id used by the release may be absent from the lists, or vice versa. S2-02c must count and quarantine dangling references, never guess.
- Raw SIGNOR data is not committed: it stays under git-ignored `data/raw/`. Derived records carry CC BY 4.0 attribution through their manifests.

## Risks

- SIGNOR may change the form, the file names or the archive layout. Pins fail loudly; re-pinning is an explicit change.
- The unversioned lists cannot be re-downloaded identically later. Keep the snapshots on the workstation and archive them with releases (redistribution is permitted with attribution).

## Reversibility

Additive. Deleting the configs and `post_form` support removes the source with no schema impact.

## Validation

- Offline unit tests: POST request shape (method, body, content type), GET unchanged, `post_form` validation, the manifest note, and loading of the repository configs.
- Offline unit tests also cover: a dated snapshot gives `manifest.release = null`, label/kind validation, a POST answered from another URL is refused with nothing written, and the redirect handler raises.
- S2-02b: offline unit tests on a synthetic flat-file fixture (`tests/fixtures/uniprot/`), covering names, taxa, isoforms, secondary accessions, quarantine accounting, build validation, gzip verification and the prefix override guards. Opt-in `tests/integration/test_uniprot_real.py` pins the 2026_04 accounting and checks that the records pass build validation unchanged. It also checks that same-named proteins stay distinct per species, and it records the SIGNOR resolution counts.
- Integration (run 2026-12-10 on the workstation): all five snapshots fetched with `lcbkg source fetch --config configs/sources/<name>.toml`, with matching SHA-256 (exit 0); `pytest -m integration tests/integration/test_signor_snapshots.py` passes.

## Open questions

- The SIGNOR curation manual's exact definition of `DIRECT`. It does not change decision 5 (unknown is the conservative reading) but should be quoted in the source contract.
- Prefix registry additions needed by S2-02c: BTO, PubChem compound, DrugBank, RNAcentral, NCBI Bookshelf, PMC. They are to be taken from the pinned Bioregistry, not written from memory.
- Typing of SIGNOR protein families, stimuli and fusion proteins (needs an `EntityType` decision). This would recover 2,752 rows and the complexes with family members.
- The SIGNOR curation manual's definition of "form complex" with `DIRECT = f`, should such rows appear in a later release.
- Bioregistry 0.16.1 records SIGNOR's license as CC-BY-NC-4.0, while SIGNOR's own documentation and about pages state CC BY 4.0 (checked 2026-12-10). The pin follows the resource's own statement; confirm with SIGNOR if the license matters for a release.
- Re-pin UniProt from `previous_releases/release-2026_04/` once it exists, if an immutable URL is required (tarball + filter).
