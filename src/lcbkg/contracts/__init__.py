"""Canonical data contracts (schema 0.1.0): records and controlled vocabularies.

These Pydantic models are the single source of truth; JSON Schema files under
``schemas/<version>/`` and ``docs/semantics/data-dictionary.md`` are generated from them
(``lcbkg schema export``) and checked for drift in CI.
"""

from __future__ import annotations

from pydantic import BaseModel

from lcbkg.contracts.assertion import Assertion, Context, Qualifiers
from lcbkg.contracts.assumption import ModelAssumption
from lcbkg.contracts.base import SCHEMA_VERSION, CanonicalModel, InferenceRecord, SourceRecordRef
from lcbkg.contracts.entity import Entity
from lcbkg.contracts.evidence import (
    Evidence,
    QuantitativeMeasurement,
    SourceAnnotation,
    SourceScore,
    Uncertainty,
)
from lcbkg.contracts.manifest import FileChecksum, LicenseInfo, SourceManifest
from lcbkg.contracts.mapping import MappingRecord
from lcbkg.contracts.ontology import OntologyRelation, RelationTerm
from lcbkg.contracts.reaction import Participant, ReactionEvent

#: Top-level record types, keyed by their stable schema file stem.
RECORD_TYPES: dict[str, type[BaseModel]] = {
    "entity": Entity,
    "assertion": Assertion,
    "evidence": Evidence,
    "reaction_event": ReactionEvent,
    "mapping": MappingRecord,
    "source_manifest": SourceManifest,
    "model_assumption": ModelAssumption,
    "ontology_relation": OntologyRelation,
}

__all__ = [
    "RECORD_TYPES",
    "SCHEMA_VERSION",
    "Assertion",
    "CanonicalModel",
    "Context",
    "Entity",
    "Evidence",
    "FileChecksum",
    "InferenceRecord",
    "LicenseInfo",
    "MappingRecord",
    "ModelAssumption",
    "OntologyRelation",
    "Participant",
    "Qualifiers",
    "QuantitativeMeasurement",
    "ReactionEvent",
    "RelationTerm",
    "SourceAnnotation",
    "SourceManifest",
    "SourceRecordRef",
    "SourceScore",
    "Uncertainty",
]
