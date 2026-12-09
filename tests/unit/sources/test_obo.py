"""OBO parser tests on synthetic text (S2-01a). Syntax mirrors GO/RO releases."""

from __future__ import annotations

from pathlib import Path

import pytest

from lcbkg.sources.obo import (
    OboSyntaxError,
    open_obo,
    parse_dbxrefs,
    parse_lines,
    parse_quoted,
    read_obo,
    split_tag_value,
    unescape,
)

SAMPLE = """format-version: 1.2
data-version: releases/2099-01-01
ontology: example
idspace: ex http://example.org/ex_ ! trailing comment

[Term]
id: EX:0000001
name: alpha process
namespace: biological_process
def: "Alpha \\"quoted\\" text with ! bang inside." [EX:curator, PMID:1 "a, b"]
synonym: "alpha" EXACT []
synonym: "alpha-ish" RELATED [] {comment="EX:9.9.9"}
is_a: EX:0000002 ! beta process
relationship: part_of EX:0000003 ! gamma
comment: Long text. {xref="PMID:2", xref="PMID:3"}

[Term]
id: EX:0000002
name: beta process
is_obsolete: true
replaced_by: EX:0000001

[Typedef]
id: part_of
name: part of
xref: BFO:0000050
is_transitive: true
"""


def _parse(text: str) -> tuple[list, list]:
    doc = parse_lines(iter(text.splitlines(keepends=True)))
    return doc.header, list(doc.stanzas)


def test_header_and_stanzas() -> None:
    header, stanzas = _parse(SAMPLE)
    doc = parse_lines(iter(SAMPLE.splitlines()))
    assert doc.header_value("data-version") == "releases/2099-01-01"
    assert [h.tag for h in header][:3] == ["format-version", "data-version", "ontology"]
    assert [(s.kind, s.id) for s in stanzas] == [
        ("Term", "EX:0000001"),
        ("Term", "EX:0000002"),
        ("Typedef", "part_of"),
    ]
    assert all(not s.errors for s in stanzas)


def test_comments_modifiers_and_line_numbers() -> None:
    _, stanzas = _parse(SAMPLE)
    term = stanzas[0]
    is_a = next(t for t in term.tags if t.tag == "is_a")
    assert (is_a.value, is_a.comment, is_a.line_no) == ("EX:0000002", "beta process", 13)
    related = term.tags[5]
    assert related.value == '"alpha-ish" RELATED []' and related.modifiers == 'comment="EX:9.9.9"'
    comment = term.first("comment")
    assert comment == "Long text."
    assert term.values("relationship") == ["part_of EX:0000003"]


def test_bang_inside_quotes_is_not_a_comment() -> None:
    _, stanzas = _parse(SAMPLE)
    definition = stanzas[0].first("def")
    assert definition is not None
    text, rest = parse_quoted(definition)
    assert text == 'Alpha "quoted" text with ! bang inside.'
    assert [x.id for x in parse_dbxrefs(rest)] == ["EX:curator", "PMID:1"]
    assert parse_dbxrefs(rest)[1].description == "a, b"


def test_split_tag_value_rejects_unterminated_quote() -> None:
    with pytest.raises(ValueError, match="unterminated"):
        split_tag_value(' "never closed')


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("a\\nb", "a\nb"),
        ("a\\Wb", "a b"),
        ("x\\:y", "x:y"),
        ("q\\\\", "q\\"),
        ("\\{\\}", "{}"),
        ("keep\\d", "keep\\d"),  # unknown escape keeps its backslash
        ("tail\\", "tail\\"),  # trailing backslash kept
    ],
)
def test_unescape(raw: str, expected: str) -> None:
    assert unescape(raw) == expected


def test_dbxrefs_edge_cases() -> None:
    assert parse_dbxrefs("[]") == []
    xrefs = parse_dbxrefs('[A:1, B:2 "desc, with comma", C:3 {source="x"}, D:4"nospace"]')
    assert [(x.id, x.description, x.modifiers) for x in xrefs] == [
        ("A:1", None, None),
        ("B:2", "desc, with comma", None),
        ("C:3", None, 'source="x"'),
        ("D:4", "nospace", None),
    ]
    with pytest.raises(ValueError):
        parse_dbxrefs("A:1")
    with pytest.raises(ValueError):
        parse_dbxrefs('[A:1 "open]')


def test_malformed_stanza_lines_are_recorded_not_dropped() -> None:
    text = SAMPLE + '\n[Term]\nid: EX:0000009\nthis line has no tag\ndef: "open quote\n'
    _, stanzas = _parse(text)
    bad = stanzas[-1]
    assert bad.id == "EX:0000009"
    assert len(bad.errors) == 2
    assert "expected 'tag: value'" in bad.errors[0]
    assert "unterminated" in bad.errors[1]


def test_unknown_stanza_kind_is_flagged() -> None:
    _, stanzas = _parse(SAMPLE + "\n[Weird]\nid: X:1\n")
    assert stanzas[-1].errors == ["line 29: unknown stanza type [Weird]"]


def test_malformed_header_is_fatal() -> None:
    with pytest.raises(OboSyntaxError, match="line 2"):
        _parse("format-version: 1.2\nnot a header line\n[Term]\nid: X:1\n")


def test_crlf_and_blank_lines() -> None:
    header, stanzas = _parse(SAMPLE.replace("\n", "\r\n"))
    assert stanzas[0].first("name") == "alpha process"
    assert header[0].value == "1.2"


def test_file_helpers(tmp_path: Path) -> None:
    path = tmp_path / "x.obo"
    path.write_text(SAMPLE, encoding="utf-8")
    header, stanzas = read_obo(path)
    assert len(stanzas) == 3 and header
    with open_obo(path) as doc:
        assert sum(1 for _ in doc.stanzas) == 3


# --- review follow-ups (S2-01a code review) ------------------------------------


def test_stanza_header_with_comment_starts_new_stanza() -> None:
    _, stanzas = _parse("format-version: 1.2\n\n[Term]\nid: A:1\n\n[Term] ! two\nid: B:1\n")
    assert [s.id for s in stanzas] == ["A:1", "B:1"]
    assert all(not s.errors for s in stanzas)


def test_multiple_ids_flagged() -> None:
    _, stanzas = _parse("format-version: 1.2\n[Term]\nid: A:1\nid: A:2\n")
    assert any("multiple 'id'" in e for e in stanzas[0].errors)


def test_lone_quote_in_free_text_is_literal() -> None:
    _, stanzas = _parse('format-version: 1.2\n[Term]\nid: A:1\ncomment: He said "hi there\n')
    assert stanzas[0].errors == []
    assert stanzas[0].first("comment") == 'He said "hi there'


def test_braces_in_free_text_are_not_modifiers() -> None:
    value, modifiers, _ = split_tag_value(" text ending in {braces}", quoted=False)
    assert (value, modifiers) == ("text ending in {braces}", None)
    value, modifiers, _ = split_tag_value(' text. {xref="PMID:1"}', quoted=False)
    assert (value, modifiers) == ("text.", 'xref="PMID:1"')


def test_bang_in_unquoted_iri_follows_spec_and_is_reported() -> None:
    value, _, comment = split_tag_value(" http://x.org/a!b", quoted=True)
    assert (value, comment) == ("http://x.org/a", "b")  # OBO 1.4: unescaped ! ends value
    value, _, comment = split_tag_value(" http://x.org/a\\!b", quoted=True)
    assert (unescape(value), comment) == ("http://x.org/a!b", None)


def test_escaped_brace_is_not_a_modifier() -> None:
    value, modifiers, _ = split_tag_value(" a \\{k=v\\}", quoted=False)
    assert modifiers is None and unescape(value) == "a {k=v}"


def test_empty_value_is_an_error() -> None:
    _, stanzas = _parse("format-version: 1.2\n[Term]\nid: A:1\nname:\n")
    assert any("empty value" in e for e in stanzas[0].errors)


def test_header_only_file_has_no_stanzas() -> None:
    header, stanzas = _parse("format-version: 1.2\nontology: x\n")
    assert len(header) == 2 and stanzas == []


def test_stanzas_cannot_be_consumed_after_close(tmp_path: Path) -> None:
    path = tmp_path / "x.obo"
    path.write_text(SAMPLE, encoding="utf-8")
    with open_obo(path) as doc:
        stanzas = doc.stanzas
    with pytest.raises(ValueError):
        next(stanzas)
