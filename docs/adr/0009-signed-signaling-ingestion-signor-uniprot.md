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
6. **UniProt (S2-02b).** Swiss-Prot human and rodent taxonomic-division flat files, CC BY 4.0, pinned by an archived release path (not `current_release`). The exact release, URLs and file names are verified at pin time and appended to this ADR.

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
- Integration (run 2026-12-10 on the workstation): all five snapshots fetched with `lcbkg source fetch --config configs/sources/<name>.toml`, with matching SHA-256 (exit 0); `pytest -m integration tests/integration/test_signor_snapshots.py` passes.

## Open questions

- The SIGNOR curation manual's exact definition of `DIRECT`. It does not change decision 5 (unknown is the conservative reading) but should be quoted in the source contract.
- Prefix registry additions needed by S2-02c: BTO, PubChem compound, DrugBank, RNAcentral, NCBI Bookshelf, PMC. They are to be taken from the pinned Bioregistry, not written from memory.
