"""N-ary event records: reactions, transport, binding and modification (PLAN.md 2.5)."""

from __future__ import annotations

from typing import Literal

from pydantic import Field, model_validator

from lcbkg.contracts.assertion import Context
from lcbkg.contracts.base import (
    CanonicalModel,
    Curie,
    InferenceRecord,
    SchemaVersion,
    invariant_error,
    require_evidence_for_status,
)
from lcbkg.contracts.vocab import (
    STOICHIOMETRIC_ROLES,
    BalanceStatus,
    EpistemicStatus,
    EventType,
    ParticipantRole,
    ReactionDirection,
)


class Participant(CanonicalModel):
    """A role-qualified participant. A null coefficient or compartment means unknown."""

    entity_id: Curie
    role: ParticipantRole
    stoichiometry: float | None = Field(default=None, gt=0)
    compartment_id: Curie | None = None
    location_side: Literal["in", "out"] | None = Field(
        default=None,
        description="Relative membrane side as stated by the source (e.g. Rhea transport "
        "reactions); not a compartment. Null means not stated. Schema 0.2.0.",
    )

    @model_validator(mode="after")
    def _coefficient_only_for_stoichiometric_roles(self) -> Participant:
        if self.stoichiometry is not None and self.role not in STOICHIOMETRIC_ROLES:
            raise invariant_error(
                "coefficient_on_non_stoichiometric_role",
                f"role '{self.role.value}' cannot carry a stoichiometric coefficient",
            )
        return self


class ReactionEvent(CanonicalModel):
    """An event node linked to participants. Transport uses per-participant compartments.

    Incomplete source records are kept and flagged (``balance_status='unknown'``), not
    completed by guessing.
    """

    schema_version: SchemaVersion
    event_id: Curie
    event_type: EventType
    participants: tuple[Participant, ...] = Field(min_length=1)
    direction: ReactionDirection = ReactionDirection.UNKNOWN
    balance_status: BalanceStatus = BalanceStatus.UNKNOWN
    modification_site: str | None = Field(
        default=None, description="Modified residue/site as stated by the source."
    )
    context: Context = Field(default_factory=Context)
    epistemic_status: EpistemicStatus
    evidence_ids: tuple[Curie, ...] = ()
    inference: InferenceRecord | None = None

    @model_validator(mode="after")
    def _evidence_matches_epistemic_status(self) -> ReactionEvent:
        require_evidence_for_status(
            self.epistemic_status, self.evidence_ids, self.inference is not None
        )
        if self.inference and self.event_id in self.inference.premise_ids:
            raise invariant_error("self_premise", "an inferred event cannot be its own premise")
        return self

    @model_validator(mode="after")
    def _balanced_requires_both_sides_known(self) -> ReactionEvent:
        if self.balance_status is not BalanceStatus.BALANCED:
            return self
        roles = {p.role for p in self.participants}
        if not {ParticipantRole.REACTANT, ParticipantRole.PRODUCT} <= roles:
            raise invariant_error(
                "balanced_one_sided", "balance_status 'balanced' requires reactants and products"
            )
        stoich = [p for p in self.participants if p.role in STOICHIOMETRIC_ROLES]
        if any(p.stoichiometry is None for p in stoich):
            raise invariant_error(
                "balanced_unknown_coefficient",
                "balance_status 'balanced' requires all coefficients known",
            )
        return self

    @model_validator(mode="after")
    def _modification_site_only_for_modifications(self) -> ReactionEvent:
        if self.modification_site is not None and self.event_type is not EventType.MODIFICATION:
            raise invariant_error(
                "modification_site_on_non_modification",
                "modification_site is only allowed for modification events",
            )
        return self

    @model_validator(mode="after")
    def _no_duplicate_participant_roles(self) -> ReactionEvent:
        keys = [(p.entity_id, p.role, p.compartment_id, p.location_side) for p in self.participants]
        if len(set(keys)) != len(keys):
            raise invariant_error(
                "duplicate_participant",
                "duplicate (entity_id, role, compartment_id, location_side) participant",
            )
        return self

    @model_validator(mode="after")
    def _fields_match_schema_version(self) -> ReactionEvent:
        if self.schema_version == "0.1.0" and any(p.location_side for p in self.participants):
            raise invariant_error(
                "field_not_in_schema_version",
                "location_side was introduced in schema 0.2.0",
            )
        return self
