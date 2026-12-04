"""Pure notification delivery policy independent of decision selection."""

from __future__ import annotations

from dataclasses import dataclass

from ventwise_core.domain.physical_contracts import RecommendationKind
from ventwise_core.engine.rule_engine import RoomDecision, Urgency


@dataclass(frozen=True, slots=True)
class DeliveryRequest:
    decision: RoomDecision
    notification_enabled: bool
    channel_available: bool
    quiet_hours_active: bool = False
    cooldown_active: bool = False
    ordinary_persistence_elapsed: bool = True
    duplicate_active_event: bool = False
    safety_bypasses_quiet_hours: bool = True


@dataclass(frozen=True, slots=True)
class DeliveryDecision:
    should_notify: bool
    suppressed_by: str | None = None


def evaluate_delivery(request: DeliveryRequest) -> DeliveryDecision:
    """Suppress delivery only; never mutate or replace the domain decision."""
    decision = request.decision
    if decision.action is RecommendationKind.NONE:
        return DeliveryDecision(False, "no_recommendation")
    if not request.notification_enabled or not request.channel_available:
        return DeliveryDecision(False, "notification_channel")
    if request.duplicate_active_event:
        return DeliveryDecision(False, "duplicate_active_event")
    urgent = decision.urgency is Urgency.PROTECTIVE
    if not urgent and not request.ordinary_persistence_elapsed:
        return DeliveryDecision(False, "ordinary_persistence")
    if request.quiet_hours_active and not (urgent and request.safety_bypasses_quiet_hours):
        return DeliveryDecision(False, "quiet_hours")
    if request.cooldown_active and not urgent:
        return DeliveryDecision(False, "cooldown")
    return DeliveryDecision(True)
