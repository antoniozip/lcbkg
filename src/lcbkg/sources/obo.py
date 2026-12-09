"""Streaming OBO 1.4 flat-file parser (ADR 0008).

Scope: the tag-value syntax used by GO and RO releases. Each tag value is split into
its value, an optional trailing modifier block (``{...}``) and an optional ``!`` comment,
honouring quoted strings and backslash escapes. Problems inside a stanza are attached to
that stanza (for quarantine by adapters); only an unreadable header is fatal.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

STANZA_RE = re.compile(r"^\[(?P<kind>[A-Za-z]+)\]\s*$")
TAG_RE = re.compile(r"^(?P<tag>[A-Za-z_][A-Za-z0-9_-]*):(?P<rest>.*)$")
KNOWN_STANZAS = frozenset({"Term", "Typedef", "Instance"})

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
    """A fatal parse error (e.g. unreadable header)."""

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


def split_tag_value(rest: str) -> tuple[str, str | None, str | None]:
    """Split a raw value into ``(value, modifiers, comment)`` (quote/escape aware).

    Raises:
        ValueError: on an unterminated quoted string.
    """
    in_quotes = False
    escaped = False
    comment_at: int | None = None
    for index, char in enumerate(rest):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            in_quotes = not in_quotes
        elif char == "!" and not in_quotes:
            comment_at = index
            break
    if in_quotes:
        raise ValueError("unterminated quoted string")
    body = rest if comment_at is None else rest[:comment_at]
    comment = None if comment_at is None else rest[comment_at + 1 :].strip() or None
    body = body.strip()
    modifiers = None
    if body.endswith("}"):
        start = _modifier_start(body)
        if start is not None:
            modifiers = body[start + 1 : -1].strip()
            body = body[:start].rstrip()
    return body, modifiers, comment


def _modifier_start(body: str) -> int | None:
    in_quotes = False
    escaped = False
    start: int | None = None
    for index, char in enumerate(body):
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            in_quotes = not in_quotes
        elif char == "{" and not in_quotes:
            start = index
    return start


def unescape(text: str) -> str:
    """Resolve OBO backslash escapes."""
    out: list[str] = []
    chars = iter(text)
    for char in chars:
        if char == "\\":
            nxt = next(chars, "")
            out.append(_ESCAPES.get(nxt, nxt))
        else:
            out.append(char)
    return "".join(out)


def parse_quoted(value: str) -> tuple[str, str]:
    """Parse a leading quoted string; return ``(text, remainder)``.

    Raises:
        ValueError: if ``value`` does not start with a terminated quoted string.
    """
    if not value.startswith('"'):
        raise ValueError("expected a quoted string")
    escaped = False
    for index in range(1, len(value)):
        char = value[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == '"':
            return unescape(value[1:index]), value[index + 1 :].strip()
    raise ValueError("unterminated quoted string")


def parse_dbxrefs(text: str) -> list[str]:
    """Parse a ``[a, b "desc", c]`` dbxref list into identifiers (descriptions dropped).

    Raises:
        ValueError: if the list is not bracketed.
    """
    text = text.strip()
    if not (text.startswith("[") and text.endswith("]")):
        raise ValueError("expected a bracketed dbxref list")
    inner = text[1:-1].strip()
    if not inner:
        return []
    items: list[str] = []
    current: list[str] = []
    in_quotes = escaped = False
    for char in inner:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            current.append(char)
            escaped = True
        elif char == '"':
            in_quotes = not in_quotes
            current.append(char)
        elif char == "," and not in_quotes:
            items.append("".join(current))
            current = []
        else:
            current.append(char)
    items.append("".join(current))
    return [unescape(item.strip().split(' "', 1)[0].strip()) for item in items if item.strip()]


def _tag_value(line: str, line_no: int) -> TagValue:
    match = TAG_RE.match(line)
    if match is None:
        raise ValueError("expected 'tag: value'")
    value, modifiers, comment = split_tag_value(match.group("rest"))
    return TagValue(match.group("tag"), value, modifiers, comment, line_no)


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
                yield current
            current = Stanza(kind=header.group("kind"), line_no=line_no)
            if current.kind not in KNOWN_STANZAS:
                current.errors.append(f"line {line_no}: unknown stanza type [{current.kind}]")
            continue
        assert current is not None
        try:
            current.tags.append(_tag_value(line, line_no))
        except ValueError as exc:
            current.errors.append(f"line {line_no}: {exc}")
    if current is not None:
        yield current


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
