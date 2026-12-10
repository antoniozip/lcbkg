"""Streaming OBO 1.4 flat-file parser (ADR 0008).

Scope: the tag-value syntax used by GO and RO releases.

* A line ``tag: value {modifiers} ! comment`` is split into value, trailing modifier
  block and comment. ``!`` starts a comment unless escaped (``\\!``) or inside a quoted
  string; per the OBO 1.4 spec an unescaped ``!`` in an unquoted IRI therefore ends the
  value (reported in ``TagValue.comment``, never silently discarded).
* Quoted strings are recognised only for tags whose values contain them
  (:data:`QUOTED_TAGS`); in free text such as ``comment:`` a ``"`` is literal.
* A trailing ``{...}`` is a modifier block only if it holds ``key=value`` pairs;
  otherwise it is part of the value.
* Stanza headers may carry a trailing ``!`` comment. Problems inside a stanza (bad
  lines, empty values, several ``id`` tags, unknown stanza types) are attached to that
  stanza for quarantine; only an unreadable header line is fatal.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

STANZA_RE = re.compile(r"^\[(?P<kind>[^\]]+)\]\s*(?:!.*)?$")
TAG_RE = re.compile(r"^(?P<tag>[A-Za-z_][A-Za-z0-9_-]*):(?P<rest>.*)$")
MODIFIER_RE = re.compile(r"^\s*[A-Za-z_][A-Za-z0-9_:-]*\s*=")
KNOWN_STANZAS = frozenset({"Term", "Typedef", "Instance"})

#: Tags whose values may contain quoted strings (definitions, synonyms, annotations).
QUOTED_TAGS = frozenset(
    {"def", "synonym", "property_value", "xref", "subsetdef", "synonymtypedef", "remark"}
)

_ESCAPES = {
    "n": "\n",
    "W": " ",
    "t": "\t",
    ":": ":",
    ",": ",",
    '"': '"',
    "\\": "\\",
    "(": "(",
    ")": ")",
    "[": "[",
    "]": "]",
    "{": "{",
    "}": "}",
    "!": "!",
}


class OboSyntaxError(ValueError):
    """A fatal parse error (an unreadable header line)."""

    def __init__(self, line_no: int, message: str) -> None:
        super().__init__(f"line {line_no}: {message}")
        self.line_no = line_no


@dataclass(frozen=True)
class TagValue:
    """One ``tag: value`` line with its parts."""

    tag: str
    value: str
    modifiers: str | None
    comment: str | None
    line_no: int


@dataclass(frozen=True)
class DbXref:
    """One entry of a dbxref list: identifier, optional description and modifiers."""

    id: str
    description: str | None = None
    modifiers: str | None = None


@dataclass
class Stanza:
    """A ``[Term]``/``[Typedef]``/``[Instance]`` frame and any parse errors in it."""

    kind: str
    line_no: int
    tags: list[TagValue] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def values(self, tag: str) -> list[str]:
        """All values of ``tag`` in order."""
        return [t.value for t in self.tags if t.tag == tag]

    def first(self, tag: str) -> str | None:
        """First value of ``tag``, if any."""
        found = self.values(tag)
        return found[0] if found else None

    @property
    def id(self) -> str | None:
        """The stanza identifier."""
        return self.first("id")


@dataclass
class OboDocument:
    """Header tags plus a lazily consumed stanza iterator."""

    header: list[TagValue]
    stanzas: Iterator[Stanza]

    def header_value(self, tag: str) -> str | None:
        """First header value of ``tag``."""
        return next((t.value for t in self.header if t.tag == tag), None)


def _scan(text: str, quoted: bool, stop: str) -> int | None:
    """Index of the first unescaped ``stop`` char outside quotes (if ``quoted``).

    Raises:
        ValueError: on an unterminated quoted string (only when ``quoted``).
    """
    in_quotes = escaped = False
    for index, char in enumerate(text):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"' and quoted:
            in_quotes = not in_quotes
        elif char in stop and not in_quotes:
            return index
    if in_quotes:
        raise ValueError("unterminated quoted string")
    return None


def _trailing_modifiers(body: str, quoted: bool) -> tuple[str, str | None]:
    if not body.endswith("}") or body.endswith("\\}"):
        return body, None
    start: int | None = None
    in_quotes = escaped = False
    for index, char in enumerate(body[:-1]):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"' and quoted:
            in_quotes = not in_quotes
        elif char == "{" and not in_quotes:
            start = index
    if start is None:
        return body, None
    inner = body[start + 1 : -1]
    if not MODIFIER_RE.match(inner):
        return body, None
    return body[:start].rstrip(), inner.strip()


def split_tag_value(rest: str, *, quoted: bool = True) -> tuple[str, str | None, str | None]:
    """Split a raw value into ``(value, modifiers, comment)``.

    Raises:
        ValueError: on an unterminated quoted string (only when ``quoted``).
    """
    comment_at = _scan(rest, quoted, "!")
    body = rest if comment_at is None else rest[:comment_at]
    comment = None if comment_at is None else rest[comment_at + 1 :].strip() or None
    value, modifiers = _trailing_modifiers(body.strip(), quoted)
    return value, modifiers, comment


def unescape(text: str) -> str:
    """Resolve OBO backslash escapes; unknown escapes keep their backslash."""
    out: list[str] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            nxt = text[index + 1]
            out.append(_ESCAPES.get(nxt, "\\" + nxt))
            index += 2
            continue
        out.append(char)
        index += 1
    return "".join(out)


def parse_quoted(value: str) -> tuple[str, str]:
    """Parse a leading quoted string; return ``(text, remainder)``.

    Raises:
        ValueError: if ``value`` does not start with a terminated quoted string.
    """
    if not value.startswith('"'):
        raise ValueError("expected a quoted string")
    end = _scan(value[1:], False, '"')
    if end is None:
        raise ValueError("unterminated quoted string")
    return unescape(value[1 : end + 1]), value[end + 2 :].strip()


def _split_items(inner: str) -> list[str]:
    items: list[str] = []
    current: list[str] = []
    in_quotes = escaped = False
    depth = 0
    for char in inner:
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            in_quotes = not in_quotes
        elif not in_quotes and char == "{":
            depth += 1
        elif not in_quotes and char == "}":
            depth = max(0, depth - 1)
        elif char == "," and not in_quotes and depth == 0:
            items.append("".join(current))
            current = []
            continue
        current.append(char)
    if in_quotes:
        raise ValueError("unterminated quoted string in dbxref list")
    items.append("".join(current))
    return [item.strip() for item in items if item.strip()]


def modifier_keys(inner: str) -> list[str]:
    """Keys of a ``{key=value, ...}`` modifier block (inner text, braces removed).

    Raises:
        ValueError: if an item has no ``=`` or quotes are unbalanced.
    """
    keys = []
    for item in _split_items(inner):
        key, sep, _ = item.partition("=")
        if not sep or not key.strip():
            raise ValueError(f"modifier item without key=value: {item!r}")
        keys.append(key.strip())
    return keys


def _parse_dbxref(item: str) -> DbXref:
    body, modifiers = _trailing_modifiers(item, True)
    quote = _scan(body, False, '"')
    if quote is None:
        return DbXref(unescape(body.strip()), None, modifiers)
    description, rest = parse_quoted(body[quote:])
    if rest:
        raise ValueError(f"unexpected text after dbxref description: {rest!r}")
    return DbXref(unescape(body[:quote].strip()), description, modifiers)


def parse_dbxrefs(text: str) -> list[DbXref]:
    """Parse a ``[a, b "desc", c {k=v}]`` dbxref list, keeping descriptions/modifiers.

    Raises:
        ValueError: if the list is not bracketed or an entry is malformed.
    """
    text = text.strip()
    if not (text.startswith("[") and text.endswith("]")):
        raise ValueError("expected a bracketed dbxref list")
    xrefs = [_parse_dbxref(item) for item in _split_items(text[1:-1])]
    if any(not x.id for x in xrefs):
        raise ValueError("empty dbxref identifier")
    return xrefs


def _tag_value(line: str, line_no: int) -> TagValue:
    match = TAG_RE.match(line)
    if match is None:
        raise ValueError("expected 'tag: value'")
    tag = match.group("tag")
    value, modifiers, comment = split_tag_value(match.group("rest"), quoted=tag in QUOTED_TAGS)
    if not value:
        raise ValueError(f"empty value for tag '{tag}'")
    return TagValue(tag, value, modifiers, comment, line_no)


def _finish(stanza: Stanza) -> Stanza:
    if len(stanza.values("id")) > 1:
        stanza.errors.append(f"line {stanza.line_no}: stanza has multiple 'id' tags")
    return stanza


def _iter_stanzas(
    lines: Iterator[tuple[int, str]], first: tuple[int, str] | None
) -> Iterator[Stanza]:
    current: Stanza | None = None
    pending = [first] if first else []
    for line_no, raw in _chain(pending, lines):
        line = raw.rstrip("\n").rstrip("\r")
        if not line.strip() or line.lstrip().startswith("!"):
            continue
        header = STANZA_RE.match(line)
        if header:
            if current is not None:
                yield _finish(current)
            current = Stanza(kind=header.group("kind"), line_no=line_no)
            if current.kind not in KNOWN_STANZAS:
                current.errors.append(f"line {line_no}: unknown stanza type [{current.kind}]")
            continue
        if current is None:  # unreachable: parse_lines hands over at a stanza header
            raise OboSyntaxError(line_no, "tag outside any stanza")
        try:
            current.tags.append(_tag_value(line, line_no))
        except ValueError as exc:
            current.errors.append(f"line {line_no}: {exc}")
    if current is not None:
        yield _finish(current)


def _chain(
    pending: list[tuple[int, str]], lines: Iterator[tuple[int, str]]
) -> Iterator[tuple[int, str]]:
    yield from pending
    yield from lines


def parse_lines(lines: Iterator[str]) -> OboDocument:
    """Parse OBO text lines; the header is read eagerly, stanzas lazily.

    Raises:
        OboSyntaxError: if a header line is malformed.
    """
    numbered = enumerate(lines, start=1)
    header: list[TagValue] = []
    first_stanza: tuple[int, str] | None = None
    for line_no, raw in numbered:
        line = raw.rstrip("\n").rstrip("\r")
        if not line.strip() or line.lstrip().startswith("!"):
            continue
        if STANZA_RE.match(line):
            first_stanza = (line_no, raw)
            break
        try:
            header.append(_tag_value(line, line_no))
        except ValueError as exc:
            raise OboSyntaxError(line_no, f"header: {exc}") from exc
    return OboDocument(header=header, stanzas=_iter_stanzas(numbered, first_stanza))


def parse_text(text: str) -> OboDocument:
    """Parse OBO from an in-memory string (used with hash-verified bytes)."""
    return parse_lines(iter(text.splitlines(keepends=True)))


@contextmanager
def open_obo(path: Path) -> Iterator[OboDocument]:
    """Open an OBO file and yield a document whose stanzas stream from disk.

    Stanzas must be consumed inside the ``with`` block.
    """
    with path.open(encoding="utf-8") as handle:
        yield parse_lines(iter(handle))


def read_obo(path: Path) -> tuple[list[TagValue], list[Stanza]]:
    """Parse an entire OBO file into header tags and stanzas."""
    with path.open(encoding="utf-8") as handle:
        document = parse_lines(iter(handle))
        return document.header, list(document.stanzas)
