"""Controlled vocabularies for the canonical data contracts (schema 0.1.0).

Enum values are serialized strings and part of the data contract: renaming or removing a
value is a breaking change requiring a schema version bump, migration note and ADR.
"""

from __future__ import annotations

from enum import StrEnum


class EntityType(StrEnum):
    """Biological or contextual entity class (PLAN.md 2.2).

    Gene, transcript, protein, protein form, complex and molecular activity are deliberately
    distinct and must never be merged by shared symbol.
    """

    GENE = "gene"
    TRANSCRIPT = "transcript"
    RNA = "rna"
    VARIANT = "variant"
    PROTEIN = "protein"
    PROTEIN_ISOFORM = "protein_isoform"
    PROTEOFORM = "proteoform"
    PROTEIN_COMPLEX = "protein_complex"
    PROTEIN_FAMILY = "protein_family"
    CHEMICAL_ENTITY = "chemical_entity"
    MOLECULAR_ACTIVITY = "molecular_activity"
    REACTION = "reaction"
    TRANSPORT_EVENT = "transport_event"
    BINDING_EVENT = "binding_event"
    MODIFICATION_EVENT = "modification_event"
    CELLULAR_COMPONENT = "cellular_component"
    BIOLOGICAL_PROCESS = "biological_process"
    PHYSIOLOGICAL_PROPERTY = "physiological_property"
    TAXON = "taxon"
    CELL_TYPE = "cell_type"
    ANATOMICAL_ENTITY = "anatomical_entity"
    DEVELOPMENTAL_STAGE = "developmental_stage"
    CELL_STATE = "cell_state"
    INTERVENTION = "intervention"
    PHENOTYPE = "phenotype"
    DISEASE = "disease"


#: Entity types whose identity is species-specific and therefore require ``taxon_id``.
SPECIES_QUALIFIED_TYPES: frozenset[EntityType] = frozenset(
    {
        EntityType.GENE,
        EntityType.TRANSCRIPT,
        EntityType.RNA,
        EntityType.VARIANT,
        EntityType.PROTEIN,
        EntityType.PROTEIN_ISOFORM,
        EntityType.PROTEOFORM,
        EntityType.PROTEIN_COMPLEX,
        EntityType.PROTEIN_FAMILY,
    }
)


class OntologicalLevel(StrEnum):
    """Distinguishes ontology classes from particular experimental instances."""

    CLASS = "class"
    INSTANCE = "instance"


class EpistemicStatus(StrEnum):
    """How an assertion entered the graph (PLAN.md 2.4)."""

    OBSERVED = "observed"
    IMPORTED_CURATED = "imported_curated"
    INFERRED = "inferred"
    HYPOTHESIS = "hypothesis"


#: Epistemic statuses that must be backed by at least one evidence record.
EVIDENCE_REQUIRED_STATUSES: frozenset[EpistemicStatus] = frozenset(
    {EpistemicStatus.OBSERVED, EpistemicStatus.IMPORTED_CURATED}
)


class Directness(StrEnum):
    """Mechanistic directness of a regulatory or interaction claim."""

    DIRECT = "direct"
    INDIRECT = "indirect"
    UNKNOWN = "unknown"


class VariableKind(StrEnum):
    """Which property of an entity a regulatory claim refers to (AGENTS.md 9)."""

    ACTIVITY = "activity"
    ABUNDANCE = "abundance"
    CONCENTRATION = "concentration"
    LOCALIZATION = "localization"
    MODIFICATION_STATE = "modification_state"
    PROCESS_RATE = "process_rate"


class MappingRelation(StrEnum):
    """Identifier mapping relation; maps onto SKOS match predicates except ``unresolved``."""

    EXACT = "exact"
    CLOSE = "close"
    BROAD = "broad"
    NARROW = "narrow"
    UNRESOLVED = "unresolved"


class MappingMethod(StrEnum):
    """How an identifier mapping was obtained."""

    SOURCE_XREF = "source_xref"
    SOURCE_SECONDARY_ID = "source_secondary_id"
    CURATED_MAPPING_SET = "curated_mapping_set"
    MANUAL_CURATION = "manual_curation"
    LEXICAL_MATCH = "lexical_match"


class ExtractionMethod(StrEnum):
    """How an evidence record was produced."""

    DATABASE_IMPORT = "database_import"
    MANUAL_CURATION = "manual_curation"
    TEXT_MINING = "text_mining"
    LLM_EXTRACTION = "llm_extraction"
    MODEL_PREDICTION = "model_prediction"
    SYNTHETIC_FIXTURE = "synthetic_fixture"


class ReviewStatus(StrEnum):
    """Project-level review state of an evidence record or assumption."""

    UNREVIEWED = "unreviewed"
    SOURCE_CURATED = "source_curated"
    PROJECT_REVIEWED = "project_reviewed"
    REJECTED = "rejected"


class UncertaintyKind(StrEnum):
    """Kind of reported uncertainty for a quantitative measurement."""

    STANDARD_DEVIATION = "standard_deviation"
    STANDARD_ERROR = "standard_error"
    CONFIDENCE_INTERVAL_95 = "confidence_interval_95"
    RANGE = "range"
    OTHER = "other"


class EventType(StrEnum):
    """N-ary event classes represented as their own nodes (PLAN.md 2.5)."""

    BIOCHEMICAL_REACTION = "biochemical_reaction"
    TRANSPORT = "transport"
    BINDING = "binding"
    MODIFICATION = "modification"


class ParticipantRole(StrEnum):
    """Role of a participant in an n-ary event."""

    REACTANT = "reactant"
    PRODUCT = "product"
    CATALYST = "catalyst"
    ACTIVATOR = "activator"
    INHIBITOR = "inhibitor"


#: Roles that may carry a stoichiometric coefficient.
STOICHIOMETRIC_ROLES: frozenset[ParticipantRole] = frozenset(
    {ParticipantRole.REACTANT, ParticipantRole.PRODUCT}
)


class ReactionDirection(StrEnum):
    """Direction or reversibility of an event as stated by the source."""

    LEFT_TO_RIGHT = "left_to_right"
    RIGHT_TO_LEFT = "right_to_left"
    REVERSIBLE = "reversible"
    UNKNOWN = "unknown"


class BalanceStatus(StrEnum):
    """Mass/charge balance status; never inferred from incomplete records."""

    BALANCED = "balanced"
    UNBALANCED = "unbalanced"
    UNKNOWN = "unknown"


class Redistribution(StrEnum):
    """Redistribution permission of a source snapshot."""

    PERMITTED = "permitted"
    PERMITTED_WITH_CONDITIONS = "permitted_with_conditions"
    PROHIBITED = "prohibited"
    UNKNOWN = "unknown"


class AssumptionType(StrEnum):
    """Category of a modeling assumption (AGENTS.md 9)."""

    LOGICAL_RULE = "logical_rule"
    UPDATE_POLICY = "update_policy"
    PARAMETER_VALUE = "parameter_value"
    INITIAL_CONDITION = "initial_condition"
    BOUNDARY_CONDITION = "boundary_condition"
    RATE_LAW = "rate_law"
    SIMPLIFICATION = "simplification"
    CONTEXT_TRANSFER = "context_transfer"


class PredicateFamily(StrEnum):
    """Relation families (PLAN.md 2.3). Only ``causal`` may enter causal projections."""

    TAXONOMY_STRUCTURE = "taxonomy_structure"
    LOCALIZATION_EXPRESSION = "localization_expression"
    GENETIC = "genetic"
    PHYSICAL = "physical"
    BIOCHEMICAL = "biochemical"
    CAUSAL = "causal"
    FUNCTIONAL = "functional"
    OBSERVATIONAL = "observational"
    EVIDENCE = "evidence"


class OntologyAxiomType(StrEnum):
    """Kind of class-level ontology axiom (ADR 0008).

    ``subclass_of``: SubClassOf(subject, object) (OBO ``is_a``).
    ``existential_restriction``: SubClassOf(subject, relation some object) (OBO
    ``relationship``). Neither is an instance-level claim about a cell or experiment.
    """

    SUBCLASS_OF = "subclass_of"
    EXISTENTIAL_RESTRICTION = "existential_restriction"
