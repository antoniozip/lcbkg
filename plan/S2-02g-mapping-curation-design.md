# S2-02g: Curation page for the SIGNOR phenotype → GO mapping table (design)

**Date:** 2026-12-12 · **Status:** draft for user approval · **Follows:** S2-02f, ADR 0011 (open question "Review and promotion workflow for mapping rows")

## Intent

The user reviews the agent-drafted mapping table (`ontologies/mappings/signor_phenotype_go.tsv`, 227 rows) themselves. Today every row is "agent-proposed, unreviewed". The 159 `exact` rows produce the 1,142 inferred bridge claims in the energy-stress store.

The goal is to replace hand-editing a TSV with a page where each row can be judged against the evidence, and to record the human verdict in the table so that reviewed rows are distinguishable from agent-drafted ones (AGENTS.md 2: agent claims stay candidates until reviewed).

## Goals

- One self-contained HTML file. It opens from disk on the user's MacBook with no server and no network.
- Each row shows what is needed to judge it:
  - SIGNOR id, name and description;
  - the proposed relation;
  - GO id, label and definition;
  - evidence tokens and the agent's note;
  - impact: the number of SIGNOR claims into that phenotype that pass the bridge filters (curated, signed, not negated, subject in the bridge domain), i.e. the bridge claims the row drives or would drive if `exact`. The total number of claims into the phenotype is shown next to it.
- Per row, a verdict:
  - **accept** as is;
  - **change relation** (to `exact`, `close`, `broad`, `narrow` or `none`), with a note;
  - **flag** with a note: "the target is wrong or I am unsure"; the agent then proposes a new target in a later round.
- Progress survives closing the browser, and decisions export to and import from a file.
- An apply step writes the verdicts into the table. The derived dataset and the store are then regenerated.

## Non-goals

- Picking a different GO term inside the page (user chose "verdict only", option A). Retargeting a flagged row is a later agent round, reviewed again.
- Multiple curators, shared storage, a hosted page.
- Changing SIGNOR claims or the bridge rule itself.

## Anti-goals

- Any GO id or label typed by hand: the page never edits targets.
- A reviewed status that a curator did not actually set (no bulk "accept all").
- Personal data in the public repo: no curator name or email is written to the table.
- Committing SIGNOR or GO text payloads: the generated page is git-ignored.

## Constraints

- Inputs are pinned files on the workstation:
  - `data/raw/signor-phenotypes/snapshot-2026-12-10` (names and descriptions);
  - `data/raw/go/2026-08-05/go.obo` (labels and definitions);
  - `data/normalized/signor/Oct2026` (claim counts per phenotype);
  - the table itself.
- The page is built on the workstation and copied to the Mac.
- The page loads no external scripts or fonts; it is plain HTML, CSS and JS.
- The loader's existing checks keep holding after apply:
  - one `exact` per GO term;
  - an `exact` row needs `agent_judgement` and a note;
  - a `none` row has no GO term.

## Approaches (chosen in conversation)

1. **Generated page + apply step.** Chosen by the user. A script builds the page with the data embedded; an apply command writes the verdicts back.
2. **Hand-written page reading the TSV via a file picker.** Rejected: the TSV lacks descriptions, definitions and claim counts.
3. **Hosted private page on claude.ai.** Rejected: the user works alone, on the Mac only.

## Design

### Table: three new columns (implementer's call)

The new columns are `review`, `review_date` and `review_note`, appended after `note`. The agent's `note` stays unchanged as the record of the draft.

- **`review`** is one of:
  - `unreviewed`: the default for every current row;
  - `accepted`: the curator accepted the row as drafted;
  - `revised`: the curator changed the relation;
  - `flagged`: the curator doubts the target.
- **`review_date`:** ISO date of the verdict, taken from the review file (the day the curator clicked, by the Mac's clock), never from the day apply runs; empty when unreviewed.
- **`review_note`:** the curator's note. It is required for `revised` and `flagged`. For `revised` it starts with "was <old relation>", written by apply.
- **Changing a relation to `none`** empties `go_id` and `go_label`. The old target is kept in `review_note` ("was exact GO:… <label>").

**Evidence token `curator_judgement`** (implementer's call). Apply adds it to `evidence` for `accepted` and `revised` rows. The `exact` rule becomes: `exact` needs `agent_judgement` with the agent's `note`, or `curator_judgement` with a `review_note`. So a curator promoting `close` → `exact` justifies it in their own note, and the agent's note, written to argue `close`, is not taken as the justification.

The loader accepts the new header and validates the new columns. Existing tests move to the new header, and `EXPECTED_COUNTS` gains review counts.

### What a verdict changes downstream (implementer's call, ADR 0011 amendment)

- **Mapping record `justification`:**
  - `unreviewed`: "agent-proposed, unreviewed; …" (as today);
  - `accepted` or `revised`: "agent-proposed, curator-reviewed <date>; …";
  - `flagged`: "agent-proposed, flagged by curator <date>: <note>; …".
- **A `flagged` row derives no bridge claims, even if `exact`.** A doubted mapping is not used until it is resolved. Its premises are counted under a new skip reason `flagged`.
- **Bridge claims stay `inferred` whether or not the row was reviewed.** They are rule-derived, and review changes the mapping's status, not the claim's epistemic status.
- **No curator identity is stored.** The project has one curator, and the repo is public.

### Rounds (implementer's call)

Review is expected to happen in several sittings: review some rows, export, apply, carry on later.
- **The page shows rows already reviewed in the table as done**, with their verdict, date and note, and counts them in the progress. They remain editable: a new verdict replaces the old one. The curator is the only authority, so apply lets the latest verdict win.
- **Agent retarget round for flagged rows.** The agent changes the GO term and relation, sets `review` back to `unreviewed`, empties `review_date`, and moves the old verdict into `review_note` as history ("flagged <date>: <note>; retargeted from GO:… <label>"). The row then appears as pending again.
- Each apply changes the table hash, so a fresh page is built after each apply. A browser save or review file from an older table is refused with a message naming both hashes, so stale verdicts never land on changed rows.

### Page

- **Built by** `scripts/build_curation_page.py --table … --phenotypes … --go-obo … --signor … --output data/derived/curation/signor_phenotype_go_review.html`. The output folder is git-ignored.
- **Embedded data:**
  - the rows as JSON;
  - the table's SHA-256;
  - per row: description, GO definition and claim count;
  - the build date.
- **Layout:**
  - **Header:** progress (n/227 reviewed), filters (relation, review state, description present), a name search, Export and Import.
  - **List:** rows sorted by claim count, descending; each row expands to show the evidence and the verdict controls.
- **Keyboard:** `j`/`k` move between rows, `a` accepts, `f` flags (focuses the note field), `1`–`5` set the relation.
- **Saving:** each verdict is saved to `localStorage` immediately, keyed by the table SHA-256. Opening a page built from a different table version starts empty and warns.
- **Export** downloads `review-<sha12>.json`:
  - `{table_sha256, exported_at, decisions: {signor_id: {verdict, relation?, note, date}}}`;
  - `verdict` is `accept`, `relation` or `flag`.
- **Import** loads such a file. It refuses a file whose `table_sha256` differs from the page's.

### Apply

`lcbkg derive apply-review --table <tsv> --review <json> --signor <dir> --go <dir>` rewrites the table in place. `--signor` and `--go` are the normalized datasets the loader already needs.

- **Refuses** on:
  - a table SHA-256 mismatch;
  - an unknown `signor_id`;
  - a missing note for `relation` or `flag`;
  - a relation outside the five allowed;
  - a malformed or future `date`.
- **Then runs the full loader checks** on the new table in memory, against SIGNOR and GO. A verdict that breaks a rule (e.g. a second `exact` to one GO term) fails with the row named. Nothing is written in that case: the new table is written to a temporary file and moved into place only after the checks pass.
- **No new description rule.** "Phenotypes without a description are never `exact`" stays a drafting rule. The page shows "no description" prominently, and the curator decides.
- **Determinism:** the same table and review file give byte-identical output. Row order is kept.
- **After apply:**
  - rerun `derive signor-phenotype-go` (the table hash changes, so the output folder name changes);
  - update `configs/energy_stress.toml` and rebuild the store;
  - pin the new counts and hash.

### Docs

- ADR 0011 amendment: review columns, justification wording, flagged rows not derived.
- Table README: the review workflow.
- README: one line on the two commands.

## Left to the builder

- Visual styling, beyond a readable, compact page that works in Safari and Chrome, in light and dark mode.
- How the SIGNOR phenotype snapshot is parsed: reuse the format the SIGNOR adapter already reads.
- Exact test fixtures. Synthetic, as in `tests/unit/derive/conftest.py`.
- Whether the page's JS logic gets a small test. At minimum, the generator, apply and loader are unit-tested, and the page is opened once in a real browser to check export and import.
