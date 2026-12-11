"""SIGNOR protein families -> ``protein_family`` entities and membership (S2-02e, ADR 0010).

A protein family is a named group of proteins listed by SIGNOR, and a claim on it concerns
an unspecified member or members, never each member. Families are species-qualified, but
SIGNOR states no taxon for them. The taxon is derived from the members, as for complexes:
it is the single taxon shared by all members. Members must be UniProt accessions or
isoform ids resolved through :class:`Identity`. If any member is unresolved or ambiguous,
or is not a UniProt identifier, the family is rejected (``family_taxon_undetermined``).
It is also rejected if its members span several taxa. Nothing is defaulted, and members
are taken exactly as listed: none are added, and none are dropped except a duplicate after
resolution, which is reported.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from lcbkg.sources.signor_complexes import FAMILY_RE, UNIPROT_RE, Member, protein_curie
from lcbkg.sources.signor_entities import ISOFORM_RE, Identity, ListEntry, complex_members

__all__ = ["FAMILY_RE", "FamilyResult", "build_families"]


@dataclass
class FamilyResult:
    """Accepted families with taxa, members and problems."""

    taxa: dict[str, str] = field(default_factory=dict)
    #: Every family id the list names (accepted, rejected or with conflicting rows).
    listed: set[str] = field(default_factory=set)
    members: dict[str, list[Member]] = field(default_factory=dict)
    rejected: dict[str, tuple[str, str]] = field(default_factory=dict)
    member_problems: list[tuple[str, str, str]] = field(default_factory=list)


def _resolve(value: str, identity: Identity) -> tuple[Member | None, str]:
    """Resolve one listed member to a loaded protein or isoform entity."""
    base = ISOFORM_RE.match(value)
    if not UNIPROT_RE.fullmatch(base.group("base") if base else value):
        return None, "unresolved_identifier"
    resolution = identity.resolve(protein_curie(value))
    if resolution.entity is None:
        ambiguous = resolution.how == "ambiguous"
        return None, "ambiguous_secondary_accession" if ambiguous else "unresolved_identifier"
    return Member(resolution.entity.entity_id, resolution.entity.entity_type), ""


def build_families(entries: dict[str, ListEntry], identity: Identity) -> FamilyResult:
    """Resolve members and taxa of every listed family."""
    out = FamilyResult(listed=set(entries))
    for family_id in sorted(entries):
        members: list[Member] = []
        problems: list[tuple[str, str, str]] = []
        taxa: set[str] = set()
        blockers: list[str] = []
        for value in complex_members(entries[family_id]):
            member, code = _resolve(value, identity)
            if member is None:
                blockers.append(f"{value} ({code})")
                continue
            taxon = identity.entities[member.curie].taxon_id
            if taxon:
                taxa.add(taxon)
            if member in members:
                problems.append((family_id, value, "duplicate_member"))
            else:
                members.append(member)
        if blockers or len(taxa) != 1:
            parts = [f"member taxa {sorted(taxa)}" if taxa else "no resolved protein member"]
            if blockers:
                parts.append(f"unresolved members {blockers}")
            out.rejected[family_id] = ("family_taxon_undetermined", "; ".join(parts))
            continue
        out.taxa[family_id] = next(iter(taxa))
        out.members[family_id] = members
        out.member_problems += problems
    return out
