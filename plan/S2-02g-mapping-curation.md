# S2-02g Mapping Curation Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A self-contained HTML page for reviewing the SIGNOR phenotype → GO mapping table on the Mac, plus an apply step that writes the curator's verdicts into the table.

**Architecture:**
- **Review columns.** Three columns (`review`, `review_date`, `review_note`) record the verdicts. The loader validates them, the bridge rule skips `flagged` rows, and the mapping records state the review status.
- **Page.** `lcbkg derive curation-page` embeds the rows, the SIGNOR descriptions, the GO definitions and the impact counts as JSON in one static HTML template.
- **Apply.** `lcbkg derive apply-review` validates an exported `review-<sha12>.json`. It re-runs the full loader on the new table in memory and only then replaces the table atomically.

**Tech Stack:**
- Python 3.11, stdlib `csv` / `json` / `importlib.resources`;
- plain HTML, CSS and JS with no external resources;
- pytest, ruff, mypy.

**Spec:** `plan/S2-02g-mapping-curation-design.md` (approved 2026-12-12). It builds on ADR 0011.

## Global Constraints

- The page loads nothing from the network: no external scripts, fonts or stylesheets.
- The page never edits `go_id`/`go_label`; verdicts are only `accept`, `relation` and `flag`.
- No curator name or email is written anywhere (the repo is public).
- The generated page lives under `data/derived/curation/`, which is git-ignored, and is never committed.
- `review` ∈ {`unreviewed`, `accepted`, `revised`, `flagged`}. `review_date` is the ISO date from the review file, and is empty iff `unreviewed`. `review_note` is required for `revised` and `flagged`.
- Evidence vocabulary gains `curator_judgement`. An `exact` row needs either (`agent_judgement` and a non-empty `note`) or (`curator_judgement` and a non-empty `review_note`).
- A `flagged` row derives no bridge claims (skip reason `flagged`). Bridge claims stay `inferred`.
- Justification prefixes:
  - "agent-proposed, unreviewed; …"
  - "agent-proposed, curator-reviewed <date>; …"
  - "agent-proposed, flagged by curator <date>: <review_note>; …"
- Apply writes nothing unless every check passes. Identical inputs give byte-identical output, and row order is kept.
- **Deviation from the spec.** The spec names `scripts/build_curation_page.py`. The generator is a `lcbkg derive curation-page` subcommand instead, so it is typed, tested and documented like the other commands. Recorded as a ruling.
- Commits: Conventional Commits, each ending with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work on branch `feature/s2-02g-mapping-curation`.

## Review Focus

1. **A SIGNOR description or note containing `</script>`, `<` or `&`.** The page shows it as text and never executes it: JSON is embedded with `<` escaped as `\u003c`, and the JS uses `textContent`. Test in Task 4.
2. **A curator note containing a tab or a newline.** Apply rejects it with the row named, because it would corrupt the TSV. The page replaces newlines with spaces before saving. Test in Task 3.
3. **A verdict that breaks a loader rule** (promoting `close` → `exact` onto a GO term that already has an `exact` row). Apply fails naming the row, and the table bytes are unchanged. Test in Task 3.
4. **A review file for rows already reviewed in the table.** The latest verdict wins; `review_date` comes from the file, not from today. Test in Task 3.
5. **A phenotype without a description, or a GO term without a definition.** The generator emits `null`, the page shows "no description" / "no definition", and nothing crashes. Test in Task 4.

---

### Task 1: Review columns in the table and the loader

**Files:**
- Modify: `src/lcbkg/derive/phenotype_map.py`
- Modify: `ontologies/mappings/signor_phenotype_go.tsv` (append three columns; every row gets `unreviewed`, empty, empty)
- Modify: `tests/unit/derive/conftest.py` (`HEADER`), `tests/unit/derive/test_phenotype_map.py`, `tests/unit/derive/test_phenotype_bridge.py` (row strings gain `\tunreviewed\t\t`)
- Modify: `tests/integration/test_phenotype_map_real.py` (add `EXPECTED_REVIEW = Counter({"unreviewed": 227})`)

**Interfaces:**
- Produces:
  - `COLUMNS` = the old 7 + `("review", "review_date", "review_note")`;
  - `REVIEW_STATES = frozenset({"unreviewed", "accepted", "revised", "flagged"})`;
  - `EVIDENCE` includes `"curator_judgement"`;
  - `MapRow` gains `review: str`, `review_date: str | None`, `review_note: str`;
  - `check_rows(rows: Sequence[MapRow], signor: Dataset, go: Dataset, where: str) -> None` (the per-row and whole-table checks, extracted so Task 3 can check rows held in memory);
  - `parse_table(data: bytes, name: str) -> list[MapRow]` (header and field parsing only);
  - `load_phenotype_map(path, signor, go)` keeps its signature and calls both.

- [ ] **Step 1: Write the failing tests** in `test_phenotype_map.py`:

```python
REVIEWED = EXACT.replace("\tunreviewed\t\t", "\taccepted\t2026-12-12\t")
# test_loader_rejects gains:
([EXACT.replace("\tunreviewed\t\t", "\treviewed\t\t")], "review"),
([EXACT.replace("\tunreviewed\t\t", "\tunreviewed\t2026-12-12\t")], "review_date"),
([EXACT.replace("\tunreviewed\t\t", "\taccepted\t\t")], "review_date"),
([EXACT.replace("\tunreviewed\t\t", "\taccepted\t12/12/2026\t")], "review_date"),
([CLOSE.replace("\tunreviewed\t\t", "\tflagged\t2026-12-12\t")], "review_note"),
([CLOSE.replace("\tunreviewed\t\t", "\trevised\t2026-12-12\t")], "review_note"),

def test_curator_can_justify_exact():
    row = CLOSE.replace("\tclose\t", "\texact\t").replace(
        "agent_judgement\tnarrower scope\tunreviewed\t\t",
        "curator_judgement\t\trevised\t2026-12-12\twas close; same process",
    )
    table = load_phenotype_map(write_table([row]), signor, go)
    assert table.rows[0].relation == "exact" and table.rows[0].review == "revised"

def test_exact_without_any_justification_fails():
    # curator_judgement but empty review_note, and no agent note -> "exact" error
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/derive -q`. Expected: the new cases FAIL (header mismatch or no review validation).
- [ ] **Step 3: Implement.**
  - Parse 10 fields.
  - Validate `review` ∈ `REVIEW_STATES`.
  - `review_date` must match `^\d{4}-\d{2}-\d{2}$`, parse as a date, and be empty iff `unreviewed`.
  - `review_note` is required for `revised`/`flagged`.
  - Extend the `exact` rule per Global Constraints.
  - Update the module docstring.
- [ ] **Step 4: Migrate the TSV.** Append `\treview\treview_date\treview_note` to the header and `\tunreviewed\t\t` to each row, with a one-off `python3 -c`. Then confirm the row count is 228 lines and only the line endings changed in the content (`git diff --word-diff | head`).
- [ ] **Step 5: Run** `uv run pytest tests/unit/derive tests/unit/test_bridge_predicates.py -q`. Expected: PASS.
- [ ] **Step 6: Commit** `feat(derive): review columns in the phenotype mapping table (S2-02g)`.

### Task 2: Bridge rule honours review status

**Files:**
- Modify: `src/lcbkg/derive/phenotype_bridge.py`
- Test: `tests/unit/derive/test_phenotype_bridge.py`

**Interfaces:**
- Consumes: `MapRow.review`, `.review_date`, `.review_note` (Task 1).
- Produces:
  - skip reason `"flagged"`, checked right after `not_exact`;
  - `_mapping` justification per Global Constraints;
  - `impact_counts(signor: Dataset, go: Dataset, table: PhenotypeMap, predicates: PredicateRegistry, identity: Sequence[Dataset] = ()) -> dict[str, tuple[int, int]]`, i.e. phenotype CURIE → (premises that would derive if the row were `exact` and unflagged, all assertions into the phenotype).

- [ ] **Step 1: Write the failing tests:**

```python
def test_flagged_exact_row_derives_nothing(...):
    rows = [ROWS[0].replace("\tunreviewed\t\t", "\tflagged\t2026-12-12\tunsure"), *ROWS[1:]]
    result = derive_phenotype_bridge(signor, go, load_phenotype_map(write_table(rows), signor, go), registry)
    assert result.assertions == []
    assert result.coverage["skipped"]["flagged"] == 2  # the two signed premises into PH1
    # ("negated" etc. still counted for the others, unchanged)

def test_justification_states_review(...):
    # PH1 accepted 2026-12-12 -> "agent-proposed, curator-reviewed 2026-12-12; "
    # PH2 flagged 2026-12-12 note "wrong target" -> "agent-proposed, flagged by curator 2026-12-12: wrong target; "
    # PH3 unreviewed -> "agent-proposed, unreviewed; "

def test_impact_counts(...):
    counts = impact_counts(signor, go, table, registry)
    assert counts[PH1] == (2, 6)  # P+1, C-1 eligible; negated, unsigned, GO subject, ... not
    assert counts[PH2] == (1, 1)  # eligible even though the row is close
```

  Adjust the totals to the fixture: count the premises in the `signor` fixture by object.
- [ ] **Step 2: Run** `uv run pytest tests/unit/derive/test_phenotype_bridge.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.** For eligibility, `impact_counts` reuses `_skip_reason` with a row treated as unflagged `exact`. Write it as a small helper, not a copy.
- [ ] **Step 4: Run** `uv run pytest tests/unit/derive -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(derive): flagged rows derive nothing; mapping records state review status (S2-02g)`.

### Task 3: Apply a review file

**Files:**
- Create: `src/lcbkg/derive/review.py`
- Modify: `src/lcbkg/derive/commands.py` (subcommand `apply-review`)
- Test: `tests/unit/derive/test_review.py`

**Interfaces:**
- Consumes: `parse_table`, `check_rows`, `COLUMNS`, `RELATIONS` (Task 1).
- Produces:
  - `ReviewError(ValueError)`;
  - `apply_review(table_bytes: bytes, review: Mapping[str, Any], signor: Dataset, go: Dataset, *, today: date) -> bytes`, which returns the new table bytes;
  - CLI `lcbkg derive apply-review --table --review --signor --go` writes atomically (temp file in the same directory, then `os.replace`). It exits 2 with `apply-review failed: …` on any error, and 0 with `applied: N verdicts (accepted a, revised r, flagged f)`.
- **Review file:** `{"table_sha256": str, "exported_at": str, "decisions": {signor_id: {"verdict": "accept"|"relation"|"flag", "relation"?: str, "note": str, "date": "YYYY-MM-DD"}}}`.
- **Row effects:**
  - **accept:** `review=accepted`, date, `review_note=note` (may be empty), add `curator_judgement`.
  - **relation:**
    - `relation=<new>`, `review=revised`;
    - `review_note="was <old>; <note>"`, or `"was <old> <go_id> <go_label>; <note>"` when the new relation is `none`, in which case `go_id`/`go_label` are emptied;
    - add `curator_judgement`.
  - **flag:** `review=flagged`, `review_note=note`. Evidence is unchanged.
  - Evidence tokens are kept in their existing order, with `curator_judgement` appended once.

- [ ] **Step 1: Write the failing tests** (synthetic fixtures from `conftest.py`):

```python
def test_accept_relation_flag_rewrite_rows(): ...      # each effect above, exact bytes of the 3 rows
def test_same_inputs_give_identical_bytes(): ...
def test_latest_verdict_wins_over_table_review(): ...   # Review Focus 4: row already accepted 2026-12-01, file flags it 2026-12-12
def test_relation_none_moves_target_into_note(): ...
@pytest.mark.parametrize(("decision", "match"), [
    ({"SIGNOR-PH9": ...}, "unknown signor_id"),
    ({"SIGNOR-PH1": {"verdict": "flag", "note": "", "date": "2026-12-12"}}, "note"),
    ({"SIGNOR-PH1": {"verdict": "relation", "relation": "equivalent", ...}}, "relation"),
    ({"SIGNOR-PH1": {"verdict": "flag", "note": "a\tb", ...}}, "tab or newline"),  # Review Focus 2
    ({"SIGNOR-PH1": {"verdict": "accept", "note": "", "date": "2099-01-01"}}, "future"),
    ({"SIGNOR-PH1": {"verdict": "accept", "note": "", "date": "12/12/2026"}}, "date"),
])
def test_bad_decisions_are_refused(...): ...
def test_wrong_table_hash_is_refused(): ...              # message names both sha12
def test_rule_violation_fails_and_cli_leaves_table_unchanged(): ...  # Review Focus 3: CLI exit 2, bytes identical
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/derive/test_review.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement.** `apply_review` parses, applies the decisions to `MapRow` copies (`dataclasses.replace`), serialises with `csv.writer(delimiter="\t", lineterminator="\n")` in the original row order, then calls `check_rows` on the re-parsed result. Any `PhenotypeMapError` is re-raised as `ReviewError` naming the row.
- [ ] **Step 4: Run** `uv run pytest tests/unit/derive -q`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(derive): apply a curator review file to the mapping table (S2-02g)`.

### Task 4: Curation page generator and template

**Files:**
- Create: `src/lcbkg/derive/curation_page.py`, `src/lcbkg/derive/curation_page.html` (package data; check that `pyproject.toml` includes `*.html` in the wheel, and add it if not)
- Modify: `src/lcbkg/derive/commands.py` (subcommand `curation-page`)
- Test: `tests/unit/derive/test_curation_page.py`

**Interfaces:**
- Consumes: `load_phenotype_map`, `impact_counts`, `read_entity_list` (`lcbkg.sources.signor_entities`, gives `ListEntry.detail` = description), `read_obo` (`lcbkg.sources.obo`; definitions via `parse_quoted(stanza.first("def"))[0]`).
- Produces:
  - `page_rows(table: PhenotypeMap, descriptions: Mapping[str, str], definitions: Mapping[str, str], impact: Mapping[str, tuple[int, int]]) -> list[dict[str, Any]]`, sorted by eligible impact (descending), then `signor_id`;
  - `render_page(rows: list[dict[str, Any]], table_sha256: str, built: str) -> str`;
  - CLI `lcbkg derive curation-page --table --phenotypes <SIGNOR-PH.csv> --go-obo --signor --go --identity… [--predicates] --output <html>`.
- **Row dict keys:** `signor_id`, `signor_name`, `description` (str|None), `relation`, `go_id`, `go_label`, `go_definition` (str|None), `evidence` (list), `note`, `review`, `review_date`, `review_note`, `impact` (int), `total` (int).
- **Page behaviour (spec "Page" section):**
  - header progress counts rows whose saved or table `review` ≠ `unreviewed`;
  - filters: relation, review state, description present, plus name search;
  - keyboard: `j`/`k`/`a`/`f`/`1`–`5`;
  - `localStorage` key `lcbkg-review-<sha256>`; Export / Import as `review-<sha12>.json` with the Task 3 format; Import refuses a different `table_sha256`;
  - notes have newlines replaced by spaces;
  - light and dark mode via `prefers-color-scheme`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_rows_sorted_by_impact_with_texts(): ...       # descriptions/definitions joined by id; order by impact desc
def test_missing_texts_become_null(): ...               # Review Focus 5
def test_page_is_self_contained_and_escapes_markup():   # Review Focus 1
    html = render_page([{..., "description": "</script><b>x</b> & y"}], "a"*64, "2026-12-12")
    assert "</script><b>" not in html and "\\u003c/script" in html
    assert not re.search(r'<(script|link)[^>]+(src|href)="https?:', html)
    assert html.count("<script>") == 1
def test_cli_writes_page(tmp_path): ...                 # synthetic inputs -> file exists, contains table sha
```

- [ ] **Step 2: Run** `uv run pytest tests/unit/derive/test_curation_page.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - **Generator:** `json.dumps(..., ensure_ascii=False, sort_keys=True)`, then replace `<` with `\u003c` before inserting at the template's single `/*LCBKG_DATA*/` marker.
  - **Template:** the JS renders only with `textContent` and `createElement`, never `innerHTML` with data.
- [ ] **Step 4: Run** `uv run pytest tests/unit/derive -q && uv run ruff check src tests && uv run mypy src/lcbkg`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(derive): self-contained curation page for the phenotype mapping table (S2-02g)`.

### Task 5: Real data, browser check, docs

**Files:**
- Modify: `configs/energy_stress.toml` (new derived folder named by the new table sha12)
- Modify: `tests/integration/test_cq_energy_stress.py` (CONTENT_HASH)
- Modify: `docs/adr/0011-signor-phenotype-go-process-bridge.md` (amendment: review columns, `curator_judgement`, flagged rule, justification wording), `ontologies/mappings/signor_phenotype_go.md` (review workflow), `README.md` (two commands)
- Create: `tests/integration/test_curation_page_real.py` (page builds from pinned inputs; 227 rows; impact sum over exact rows == 1,142)

- [ ] **Step 1: Write the integration test above.** Run it on the workstation. Expected: PASS. If the impact sum ≠ 1,142, the eligibility helper disagrees with the rule: stop and debug.
- [ ] **Step 2: Build the page on the workstation** into `data/derived/curation/signor_phenotype_go_review.html` and copy it to the Mac scratchpad.
- [ ] **Step 3: Browser check on the Mac** (agent-browser):
  - open the file;
  - check 227 rows, the sort order and that the top row is the highest-impact phenotype;
  - accept one row, flag one row, change one relation;
  - reload and check the three verdicts persist;
  - Export, then Import into a fresh profile and check they restore.

  Expected: all pass, and the exported JSON matches the Task 3 format.
- [ ] **Step 4: Dry-run the apply step** with that exported file against a copy of the table on the workstation. Expected: exit 0 and 3 changed rows. Discard the copy; the real table stays unreviewed.
- [ ] **Step 5: Regenerate.**
  - Rerun `derive signor-phenotype-go`: the table sha changes because of the new columns. Expected: 1,142 derived, the same skips as before, and every justification starting "agent-proposed, unreviewed".
  - Rebuild the store twice and check byte-identity.
  - Pin CONTENT_HASH.
- [ ] **Step 6: Update the docs** listed above.
- [ ] **Step 7: Full verification** (`temp/verify.sh`, including integration). Expected: all pass.
- [ ] **Step 8: Commit** `test(derive): curation page on the pinned data; docs (S2-02g)`.
