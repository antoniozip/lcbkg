"""SIGNOR complexes -> ``protein_complex`` entities and membership (S2-02c, ADR 0009).

A protein complex is species-qualified, but SIGNOR states no taxon for its complexes. The
taxon is derived from the members: the single taxon shared by all resolved UniProt members
(directly or through nested SIGNOR complexes). A complex whose resolved members span
several taxa, or that has no resolved protein member, gets no taxon and is quarantined
(``complex_taxon_undetermined``); nothing is defaulted.

Members: UniProt accessions (resolved through :class:`Identity`), nested ``SIGNOR-C``
complexes, ChEBI chemicals and accepted ``SIGNOR-PF`` protein families. A family member
means the complex includes some member of the family (ADR 0010); the family's taxon counts
like a resolved protein member's. Any member that cannot be resolved makes the taxon
undetermined (the complex is quarantined with the blocking members listed): resolved
members alone may not represent the complex's species. Self or duplicate members of an
accepted complex are reported, not silently dropped.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from lcbkg.contracts.vocab import EntityType
from lcbkg.sources.signor_entities import ISOFORM_RE, Identity, ListEntry, complex_members
from lcbkg.validate.prefixes import PrefixRegistry

if TYPE_CHECKING:
    from lcbkg.sources.signor_families import FamilyResult

#: UniProtKB accession syntax as documented by UniProt (6 or 10 characters).
UNIPROT_RE = re.compile(r"[OPQ][0-9][A-Z0-9]{3}[0-9]|[A-NR-Z][0-9]([A-Z][A-Z0-9]{2}[0-9]){1,2}")
COMPLEX_RE = re.compile(r"SIGNOR-C\d+")
FAMILY_RE = re.compile(r"SIGNOR-PF\d+")


@dataclass(frozen=True)
class Member:
    """A resolved member: CURIE and entity type."""

    curie: str
    entity_type: EntityType


@dataclass
class ComplexResult:
    """Accepted complexes with taxa, membership pairs and problems."""

    taxa: dict[str, str] = field(default_factory=dict)
    #: Every complex id the list names (accepted, rejected or with conflicting rows).
    listed: set[str] = field(default_factory=set)
    members: dict[str, list[Member]] = field(default_factory=dict)
    rejected: dict[str, tuple[str, str]] = field(default_factory=dict)
    member_problems: list[tuple[str, str, str]] = field(default_factory=list)


def protein_curie(value: str) -> str:
    """CURIE for a SIGNOR UniProt identifier (isoform ids map to ``uniprot.isoform``)."""
    return f"uniprot.isoform:{value}" if ISOFORM_RE.match(value) else f"uniprot:{value}"


class _Resolver:
    def __init__(
        self,
        entries: dict[str, ListEntry],
        identity: Identity,
        registry: PrefixRegistry,
        families: FamilyResult | None,
        chemistry: Identity | None = None,
    ):
        self.entries = entries
        self.identity = identity
        self.chemistry = chemistry
        self.registry = registry
        self.families = families
        self.memo: dict[str, tuple[set[str], list[str]]] = {}

    def member(self, value: str) -> tuple[Member | None, str]:
        if COMPLEX_RE.fullmatch(value):
            if value not in self.entries:
                return None, "dangling_signor_entity"
            return Member(f"signor:{value}", EntityType.PROTEIN_COMPLEX), ""
        if FAMILY_RE.fullmatch(value):
            families = self.families
            if families is not None and value in families.taxa:
                return Member(f"signor:{value}", EntityType.PROTEIN_FAMILY), ""
            listed = families is not None and value in families.listed
            return None, "signor_entity_quarantined" if listed else "dangling_signor_entity"
        base = ISOFORM_RE.match(value)
        if UNIPROT_RE.fullmatch(base.group("base") if base else value):
            resolution = self.identity.resolve(protein_curie(value))
            if resolution.entity is None:
                code = (
                    "ambiguous_secondary_accession"
                    if resolution.how == "ambiguous"
                    else ("unresolved_identifier")
                )
                return None, code
            return Member(resolution.entity.entity_id, resolution.entity.entity_type), ""
        chemical = self.registry.normalize(value)
        if chemical and chemical.startswith("CHEBI:"):
            if self.chemistry is None:  # family resolution: ChEBI members are not expected
                return None, "unresolved_identifier"
            found = self.chemistry.resolve(chemical)  # ChEBI owns chemical entities (S2-03b)
            if found.entity is None:
                ambiguous = found.how == "ambiguous"
                return (
                    None,
                    "ambiguous_secondary_accession" if ambiguous else "unresolved_identifier",
                )
            return Member(found.entity.entity_id, EntityType.CHEMICAL_ENTITY), ""
        return None, "unresolved_identifier"

    def taxa(
        self, complex_id: str, stack: frozenset[str] = frozenset()
    ) -> tuple[set[str], list[str]]:
        """Taxa of resolved protein members and the members that block a determination.

        Any member that cannot be resolved (unresolved/ambiguous accession, chain id,
        unknown identifier, dangling or undetermined nested complex) blocks: the
        resolved members alone may not represent the complex's species (e.g. a
        host-virus complex with an unresolved viral protein).
        """
        if complex_id in self.memo:
            return self.memo[complex_id]
        found: set[str] = set()
        blockers: list[str] = []
        for value in complex_members(self.entries[complex_id]):
            if COMPLEX_RE.fullmatch(value):
                if value not in self.entries:
                    blockers.append(f"{value} (not listed)")
                elif value not in stack | {complex_id}:
                    nested, nested_blockers = self.taxa(value, stack | {complex_id})
                    found |= nested
                    if nested_blockers or len(nested) != 1:
                        blockers.append(f"{value} (taxon undetermined)")
                continue
            member, code = self.member(value)
            if member is None:
                blockers.append(f"{value} ({code})")
            elif member.entity_type is EntityType.PROTEIN_FAMILY:
                assert self.families is not None  # member() accepts families only from it
                found.add(self.families.taxa[value])
            elif member.entity_type is not EntityType.CHEMICAL_ENTITY:
                taxon = self.identity.entities[member.curie].taxon_id
                if taxon:
                    found.add(taxon)
        if not stack:
            self.memo[complex_id] = (found, blockers)
        return found, blockers


def build_complexes(
    entries: dict[str, ListEntry],
    identity: Identity,
    registry: PrefixRegistry,
    families: FamilyResult | None = None,
    chemistry: Identity | None = None,
) -> ComplexResult:
    """Resolve members and taxa of every listed complex (families from ``families``).

    ChEBI members resolve against ``chemistry`` (the ChEBI dataset); without it, or when
    a ChEBI id does not resolve there, the member blocks the complex.
    """
    resolver = _Resolver(entries, identity, registry, families, chemistry)
    out = ComplexResult(listed=set(entries))
    for complex_id in sorted(entries):
        taxa, blockers = resolver.taxa(complex_id)
        if blockers or len(taxa) != 1:
            parts = [f"member taxa {sorted(taxa)}" if taxa else "no resolved protein member"]
            if blockers:
                parts.append(f"unresolved members {blockers}")
            out.rejected[complex_id] = ("complex_taxon_undetermined", "; ".join(parts))
            continue
        out.taxa[complex_id] = next(iter(taxa))
    for complex_id in sorted(out.taxa):
        members: list[Member] = []
        for value in complex_members(entries[complex_id]):
            member, code = resolver.member(value)
            if member is None:  # unreachable for accepted complexes; kept explicit
                out.member_problems.append((complex_id, value, code))
            elif member.curie == f"signor:{complex_id}":
                out.member_problems.append((complex_id, value, "self_member"))
            elif member in members:
                out.member_problems.append((complex_id, value, "duplicate_member"))
            else:
                members.append(member)
        out.members[complex_id] = members
    return out
