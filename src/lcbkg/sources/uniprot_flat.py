"""Streaming parser for the UniProtKB flat-file (``.dat``) format (S2-02b, ADR 0009).

Scope: the line types needed for protein identity. Lines are ``XX   content`` (two-letter
code, three spaces); sequence data lines start with five spaces; ``//`` ends an entry.
Structural problems (unknown line shapes, blank lines, sequence data outside ``SQ``, an
entry without terminator) are attached to the entry as errors for quarantine; nothing is
skipped silently.

Field helpers return what UniProt states, with trailing evidence tags (``{ECO:...}``)
removed from names. Description (``DE``) names nested under ``Contains:``/``Includes:``
belong to chains or domains of the entry, not to the entry itself; they are returned
separately so they can never become the protein's synonyms.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Collection, Iterable, Iterator
from dataclasses import dataclass, field

#: Line types the adapter reads; all other lines are shape-checked but not kept.
KEPT_CODES = frozenset({"ID", "AC", "DE", "OX", "CC", "DR"})
_UPPER = frozenset("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
EVIDENCE_RE = re.compile(r"(?:\s*\{ECO:[^{}]*\})+\s*$")
ISOFORM_NAME_RE = re.compile(r"(?:^|;)\s*Name=")
DE_ITEM_RE = re.compile(r"(?P<key>[A-Za-z_]+)=(?P<value>[^;]*);")
TOP_NAME_KINDS = ("RecName", "AltName", "SubName")
ISOFORM_RE = re.compile(
    r"Name=(?P<name>[^;]*);"
    r"(?:\s*Synonyms=(?P<synonyms>[^;]*);)?"
    r"\s*IsoId=(?P<ids>[^;]*);"
    r"\s*Sequence=(?P<sequence>[^;]*);"
)


@dataclass(frozen=True)
class FlatEntry:
    """One entry: its ``(code, content)`` lines of :data:`KEPT_CODES`, and errors."""

    line_no: int
    lines: tuple[tuple[str, str], ...]
    errors: tuple[str, ...] = ()

    def contents(self, code: str) -> list[str]:
        """Contents of all lines with ``code``, in order."""
        return [content for c, content in self.lines if c == code]


@dataclass
class EntryNames:
    """Names the entry states for itself, plus counts of what is not imported."""

    recommended: list[str] = field(default_factory=list)
    short: list[str] = field(default_factory=list)
    alternative: list[str] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    not_imported: Counter[str] = field(default_factory=Counter)
    errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Isoform:
    """One ``ALTERNATIVE PRODUCTS`` isoform: name, synonyms, ids and sequence status."""

    name: str
    synonyms: tuple[str, ...]
    iso_ids: tuple[str, ...]
    sequence: str


def iter_entries(lines: Iterable[str]) -> Iterator[FlatEntry]:
    """Split flat-file lines into entries (``line_no`` = 1-based line of the first line)."""
    current: list[tuple[str, str]] = []
    errors: list[str] = []
    start = 0
    in_sequence = False
    line_no = 0
    for line_no, raw in enumerate(lines, start=1):
        line = raw.rstrip("\r\n")
        if not current and not errors:
            if not line.strip():
                continue  # blank lines between entries carry nothing
            start = line_no
        if line == "//":
            yield FlatEntry(start, tuple(current), tuple(errors))
            current, errors, in_sequence = [], [], False
            continue
        if line.startswith("     "):
            if not in_sequence:
                errors.append(f"line {line_no}: sequence data outside SQ block")
            continue
        code = line[:2]
        if not (
            len(code) == 2
            and code[0] in _UPPER
            and code[1] in _UPPER
            and (len(line) == 2 or line[2:5] == "   ")
        ):
            errors.append(f"line {line_no}: unrecognized line {line[:40]!r}")
            continue
        in_sequence = code == "SQ"
        if code in KEPT_CODES:
            current.append((code, line[5:]))
    if current or errors:
        yield FlatEntry(start, tuple(current), (*errors, f"line {line_no}: entry without '//'"))


def strip_evidence(text: str) -> str:
    """Remove trailing ``{ECO:...}`` evidence blocks (only those) and surrounding space."""
    return EVIDENCE_RE.sub("", text).strip()


def id_status(entry: FlatEntry) -> str | None:
    """Review status from the ``ID`` line (``Reviewed``/``Unreviewed``), if well formed."""
    lines = entry.contents("ID")
    if len(lines) != 1:
        return None
    parts = lines[0].split()
    return parts[1].rstrip(";") if len(parts) >= 2 else None


def accessions(entry: FlatEntry) -> list[str]:
    """Accessions in stated order: the first is primary, the rest secondary."""
    joined = " ".join(entry.contents("AC"))
    return [a for a in re.split(r"[;\s]+", joined) if a]


def taxon_ids(entry: FlatEntry) -> list[str]:
    """NCBI taxonomy ids stated on ``OX`` lines (the organism of the entry)."""
    return re.findall(r"NCBI_TaxID=(\d+)", " ".join(entry.contents("OX")))


def db_refs(entry: FlatEntry, databases: Collection[str]) -> list[tuple[str, str]]:
    """``(database, primary identifier)`` of each ``DR`` line of the given databases.

    A line without an identifier yields an empty identifier (reported by the caller).
    """
    out = []
    for content in entry.contents("DR"):
        if content.partition(";")[0] not in databases:
            continue
        parts = [p.strip() for p in content.split(";")]
        out.append((parts[0], parts[1].rstrip(".") if len(parts) >= 2 else ""))
    return out


def _de_items(entry_names: EntryNames, kind: str, text: str) -> None:
    leftover = DE_ITEM_RE.sub("", text).strip()
    if leftover:  # never drop a name that does not parse
        entry_names.errors.append(f"unparsed DE text {leftover[:40]!r}")
    for item in DE_ITEM_RE.finditer(text):
        key, value = item.group("key"), strip_evidence(item.group("value"))
        if kind == "RecName" and key == "Full":
            entry_names.recommended.append(value)
        elif key == "Short":
            entry_names.short.append(value)
        elif kind == "AltName" and key == "Full":
            entry_names.alternative.append(value)
        else:
            entry_names.not_imported[f"{kind}.{key}"] += 1


def names(entry: FlatEntry) -> EntryNames:
    """Entry-level names from ``DE``; component (Contains/Includes) names are only counted."""
    out = EntryNames()
    kind: str | None = None
    in_component = False
    for content in entry.contents("DE"):
        indent = len(content) - len(content.lstrip())
        text = content.strip()
        label, _, rest = text.partition(":")
        if indent == 0 and label in TOP_NAME_KINDS:
            in_component, kind = False, label
            if label == "SubName":
                out.errors.append("SubName (unreviewed submission name) in entry")
            _de_items(out, label, rest)
        elif indent == 0 and label in ("Contains", "Includes"):
            in_component, kind = True, None
        elif indent == 0 and label == "Flags":
            in_component, kind = False, None
            out.flags += [strip_evidence(f) for f in rest.split(";") if f.strip()]
        elif indent > 0 and in_component:
            out.not_imported["component_name"] += 1
        elif indent > 0 and kind is not None:
            _de_items(out, kind, text)
        else:
            out.errors.append(f"unrecognized DE line {text[:40]!r}")
    return out


def comment_topics(entry: FlatEntry) -> dict[str, list[str]]:
    """``CC`` topic text by topic name.

    Continuation lines are joined with a space, except after a line ending in ``-``
    (UniProt wraps after existing hyphens, e.g. ``Bcl-`` / ``X(L)``).
    """
    topics: dict[str, list[str]] = {}
    current: str | None = None
    for content in entry.contents("CC"):
        if content.startswith("-!- "):
            topic, _, rest = content[4:].partition(":")
            current = topic.strip()
            topics.setdefault(current, []).append(rest.strip())
        elif content.startswith("    ") and current is not None:
            joiner = "" if topics[current][-1].endswith("-") else " "
            topics[current][-1] += joiner + content.strip()
        else:  # copyright/licence footer or separator lines
            current = None
    return topics


def isoforms(entry: FlatEntry) -> tuple[list[Isoform], list[str]]:
    """Isoforms of ``ALTERNATIVE PRODUCTS``, and errors for unparsed ``Name=`` blocks."""
    out: list[Isoform] = []
    errors: list[str] = []
    for text in comment_topics(entry).get("ALTERNATIVE PRODUCTS", []):
        found = list(ISOFORM_RE.finditer(text))
        if len(found) != len(ISOFORM_NAME_RE.findall(text)):
            errors.append("ALTERNATIVE PRODUCTS: isoform block not parsed")
        for match in found:
            synonyms = match.group("synonyms") or ""
            out.append(
                Isoform(
                    name=strip_evidence(match.group("name")),
                    synonyms=tuple(
                        s for s in (strip_evidence(x) for x in synonyms.split(",")) if s
                    ),
                    iso_ids=tuple(i.strip() for i in match.group("ids").split(",") if i.strip()),
                    sequence=match.group("sequence").strip(),
                )
            )
    return out, errors
