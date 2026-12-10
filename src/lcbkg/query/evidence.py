"""Evidence trace for causal paths (S2-02d; AGENTS.md 8, CQ6).

For each edge of a returned path, :func:`edge_trace` lists what supports it: the source
record (resource, version, record id, raw pointer), publications, experimental context,
quoted source text and verbatim source annotations. It also reports the taxa of the edge's
entities next to the edge's context taxon, and flags an edge whose experimental taxon
differs from an entity's taxon (e.g. a mouse experiment stated on human protein entries):
such an edge is a curated statement about the stated entities, not a same-species
observation.

:func:`target_exclusions` helps explain an empty or partial answer: it counts the
assertions into the target that the projection excluded, and their reasons (an assertion
may have several reasons, so reason counts can exceed the assertion count). It does not
say whether the excluded subjects were reachable from the source; read it together with
the path search bounds.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

from lcbkg.contracts import Assertion, Entity, Evidence
from lcbkg.project.causal import CausalEdge, CausalProjection
from lcbkg.validate.dataset import Dataset

TAXON_DIFFERS = "experimental_taxon_differs_from_entity_taxon"


class TraceIndex:
    """Entity and evidence lookup over a loaded dataset."""

    def __init__(self, dataset: Dataset) -> None:
        self.entities: dict[str, Entity] = {
            e.entity_id: e for e in dataset.of("entity") if isinstance(e, Entity)
        }
        self.evidence: dict[str, Evidence] = {
            e.evidence_id: e for e in dataset.of("evidence") if isinstance(e, Evidence)
        }
        self.assertions: dict[str, Assertion] = {
            a.assertion_id: a for a in dataset.of("assertion") if isinstance(a, Assertion)
        }

    def label(self, entity_id: str) -> str | None:
        """Display label of an entity, if loaded."""
        entity = self.entities.get(entity_id)
        return entity.label if entity else None


def _evidence_view(evidence: Evidence) -> dict[str, Any]:
    annotations: dict[str, list[str]] = defaultdict(list)
    for annotation in evidence.source_annotations:
        annotations[annotation.name].append(annotation.value)
    source = evidence.source
    return {
        "evidence_id": evidence.evidence_id,
        "source": {
            "resource": source.source_name,
            "version": source.source_version,
            "record_id": source.record_id,
            "pointer": source.raw_record_pointer,
        },
        "publication_ids": sorted(evidence.publication_ids),
        "context": evidence.context.model_dump(mode="json", exclude_none=True),
        "supporting_text": evidence.supporting_text,
        "annotations": {k: sorted(v) for k, v in sorted(annotations.items())},
        "extraction_method": evidence.extraction_method.value,
        "review_status": evidence.review_status.value,
        "license_id": evidence.license_id,
    }


def taxon_flags(edge: CausalEdge, index: TraceIndex) -> list[str]:
    """``[TAXON_DIFFERS]`` if the context taxon differs from an entity taxon, else ``[]``."""
    context_taxon = edge.context.get("taxon_id")
    taxa = {
        t
        for node in (edge.source, edge.target)
        if (entity := index.entities.get(node)) and (t := entity.taxon_id)
    }
    return [TAXON_DIFFERS] if context_taxon and taxa - {context_taxon} else []


def edge_trace(edge: CausalEdge, index: TraceIndex) -> dict[str, Any]:
    """Evidence trace of one edge."""
    missing = [eid for eid in edge.evidence_ids if eid not in index.evidence]
    return {
        "labels": {node: index.label(node) for node in (edge.source, edge.target)},
        "entity_taxa": {
            node: entity.taxon_id if (entity := index.entities.get(node)) else None
            for node in (edge.source, edge.target)
        },
        "evidence": [
            _evidence_view(index.evidence[eid])
            for eid in sorted(edge.evidence_ids)
            if eid in index.evidence
        ],
        "evidence_missing": missing,
    }


def target_exclusions(
    projection: CausalProjection, index: TraceIndex, target: str
) -> dict[str, Any]:
    """Excluded assertions into ``target``: their number, reasons and reason combinations."""
    reasons: Counter[str] = Counter()
    combinations: Counter[str] = Counter()
    assertions = 0
    for exclusion in projection.exclusions:
        assertion = index.assertions.get(exclusion.assertion_id)
        if assertion is not None and assertion.object_id == target:
            assertions += 1
            reasons.update(exclusion.reasons)
            combinations["+".join(sorted(exclusion.reasons))] += 1
    return {
        "assertions": assertions,
        "by_reason": dict(sorted(reasons.items())),
        "by_reason_set": dict(sorted(combinations.items())),
        "included_into_target": sum(1 for e in projection.edges if e.target == target),
    }
