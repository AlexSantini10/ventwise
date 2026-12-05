"""Deterministic hysteresis and bounded ventilation lifecycle policy."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from ..domain.decision_contracts import RecommendationAction
from ..domain.constants import DEFAULT_VENTILATION_DURATION_MINUTES
from ..domain.rule_contracts import (
    BlockingCondition,
    DecisionDisposition,
    DecisionMemory,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    RuleDecisionResult,
    RuleOutcome,
    TemporalDecision,
    TemporalPolicyConfiguration,
    TemporalTriggerState,
    WindowState,
)

_CO2_RULE = "co2_ventilation_demand"
_HUMIDITY_RULE = "humidity_outdoor_effect"
_THERMAL_CLASS_RULE = "thermal_indoor_classification"
_THERMAL_EFFECT_RULE = "thermal_outdoor_effect"
_THERMAL_OPENING_RULE = "thermal_opening_suitability"


def apply_temporal_policy(
    decision: RuleDecisionResult,
    previous: DecisionMemory | None,
    configuration: TemporalPolicyConfiguration,
) -> TemporalDecision:
    """Apply temporal policy to one already resolved room decision."""

    if not isinstance(decision, RuleDecisionResult):
        raise ValueError("decision must be a RuleDecisionResult")
    if not isinstance(configuration, TemporalPolicyConfiguration):
        raise ValueError("configuration must be a TemporalPolicyConfiguration")
    if previous is not None and previous.room_id != decision.room_id:
        raise ValueError("decision memory must belong to the result room")

    now = decision.evaluated_at
    memory = previous or DecisionMemory(decision.room_id)
    if previous is None:
        temporal_reasons = ["decision_memory_missing_initialized"]
    else:
        temporal_reasons = []

    demand_states = _demand_states(decision.evaluated_rule_results)
    trigger_states, active_demands, recovering_demands, trigger_times = (
        _update_triggers(
            memory.trigger_states,
            demand_states,
            now,
            configuration,
        )
    )
    temporal_reasons.extend(trigger_times)

    active_session = memory.ventilation_started_at is not None
    confirmed_session = active_session and decision.window_state is WindowState.OPEN
    started_at = memory.ventilation_started_at
    deadline = memory.ventilation_deadline
    max_deadline = memory.ventilation_max_deadline
    total_minutes = memory.ventilation_total_minutes
    reopen_after = memory.reopen_after
    awaiting_reopen = memory.awaiting_reopen
    pending_since = memory.pending_recommendation_since
    pending_codes = memory.pending_recommendation_trigger_codes
    expired_codes = memory.expired_recommendation_trigger_codes

    previous_window = memory.last_window_state
    current_window = decision.window_state
    if (
        current_window is WindowState.CLOSED
        and previous_window is not WindowState.CLOSED
        and (
            previous_window is WindowState.OPEN
            or memory.awaiting_reopen
            or active_session
        )
    ):
        if active_session:
            temporal_reasons.append("window_closed_during_ventilation_session")
        active_session = False
        confirmed_session = False
        started_at = None
        deadline = None
        max_deadline = None
        total_minutes = 0
        pending_since = None
        pending_codes = ()
        if memory.awaiting_reopen or memory.ventilation_started_at is not None:
            reopen_after = max(
                (
                    value
                    for value in (
                        reopen_after,
                        now + configuration.minimum_reopening_interval,
                    )
                    if value is not None
                ),
                default=None,
            )
            awaiting_reopen = False
            temporal_reasons.append("minimum_reopening_interval_started")

    hard_safety_close = (
        decision.action is RecommendationAction.CLOSE and decision.urgent
    )
    if hard_safety_close:
        active_session = False
        confirmed_session = False
        started_at = None
        deadline = None
        max_deadline = None
        total_minutes = 0
        pending_since = None
        pending_codes = ()
        awaiting_reopen = current_window in {
            WindowState.OPEN,
            WindowState.UNKNOWN,
            WindowState.UNAVAILABLE,
        }
        reopen_after = now + configuration.minimum_reopening_interval
        temporal_reasons.append("ventilation_session_interrupted_by_hard_safety")

    current_trigger_codes = tuple(sorted(active_demands))
    if expired_codes and current_trigger_codes != expired_codes:
        expired_codes = ()
    if current_window is WindowState.OPEN and awaiting_reopen:
        temporal_reasons.append("window_must_close_before_reopening")
    if (
        current_window is WindowState.OPEN
        and reopen_after is not None
        and now < reopen_after
    ):
        awaiting_reopen = True
    if (
        reopen_after is not None
        and now >= reopen_after
        and current_window is WindowState.CLOSED
    ):
        reopen_after = None

    # A configured contact confirms a physical session. An unconfigured or
    # unavailable contact never starts an advisory timer.
    should_confirm_session = (
        decision.action is RecommendationAction.VENTILATE
        and current_window is WindowState.OPEN
        and bool(active_demands)
        and not awaiting_reopen
        and (reopen_after is None or now >= reopen_after)
        and not (expired_codes and current_trigger_codes == expired_codes)
        and not hard_safety_close
    )
    if should_confirm_session and not active_session:
        active_session = True
        confirmed_session = True
        started_at = now
        deadline = now + timedelta(
            minutes=configuration.default_session_duration_minutes
        )
        max_deadline = now + timedelta(
            minutes=configuration.maximum_session_duration_minutes
        )
        total_minutes = configuration.default_session_duration_minutes
        pending_since = None
        pending_codes = ()
        expired_codes = ()
        temporal_reasons.append("confirmed_ventilation_session_started")

    if active_session and current_window in {
        WindowState.UNKNOWN,
        WindowState.UNAVAILABLE,
    }:
        confirmed_session = False
        temporal_reasons.append("ventilation_session_window_confirmation_unavailable")
    elif active_session and current_window is WindowState.OPEN:
        confirmed_session = True

    bounded_demands = active_demands & {
        "co2_ventilation_demand",
        "humidity_ventilation_demand",
        "thermal_opening_demand",
    }
    raw_ventilation_demand = bool(bounded_demands)

    # A confirmed session can extend in fixed five-minute steps. New trigger
    # arrivals affect the next decision but never move the existing deadline.
    maximum_reached = False
    session_boundary = False
    if active_session and deadline is not None and now >= deadline:
        if max_deadline is not None and now >= max_deadline:
            maximum_reached = True
        elif (
            raw_ventilation_demand
            and decision.action is RecommendationAction.VENTILATE
            and confirmed_session
            and max_deadline is not None
            and now < max_deadline
        ):
            new_deadline = min(
                now + timedelta(minutes=configuration.extension_minutes), max_deadline
            )
            deadline = new_deadline
            total_minutes = int((deadline - started_at).total_seconds() // 60)
            temporal_reasons.append("ventilation_session_extended_after_reassessment")
        else:
            session_boundary = True
            active_session = False
            confirmed_session = False
            started_at = None
            deadline = None
            max_deadline = None
            total_minutes = 0
            if current_window in {
                WindowState.OPEN,
                WindowState.UNKNOWN,
                WindowState.UNAVAILABLE,
            }:
                awaiting_reopen = True
                temporal_reasons.append("window_must_close_before_reopening")
            temporal_reasons.append("ventilation_session_ended_after_reassessment")

    gated_code: str | None = None
    if maximum_reached:
        active_session = False
        confirmed_session = False
        awaiting_reopen = current_window in {
            WindowState.OPEN,
            WindowState.UNKNOWN,
            WindowState.UNAVAILABLE,
        }
        reopen_after = now + configuration.minimum_reopening_interval
        started_at = None
        deadline = None
        max_deadline = None
        total_minutes = 0
        gated_code = "maximum_ventilation_session_duration_reached"
        temporal_reasons.append(gated_code)

    if active_session and decision.action is RecommendationAction.OPEN:
        active_session = False
        confirmed_session = False
        started_at = None
        deadline = None
        max_deadline = None
        total_minutes = 0
        temporal_reasons.append("continuous_opening_benefit_replaced_bounded_session")

    # Apply independent trigger persistence before action stability. Unknown
    # evidence never clears an active trigger and never authorizes an opening.
    if (
        decision.action in {RecommendationAction.OPEN, RecommendationAction.VENTILATE}
        and not active_demands
        and not recovering_demands
    ):
        gated_code = gated_code or "trigger_activation_persistence_pending"
        temporal_reasons.append(gated_code)

    if (
        gated_code is None
        and current_window is WindowState.OPEN
        and awaiting_reopen
        and decision.action
        in {
            RecommendationAction.OPEN,
            RecommendationAction.VENTILATE,
        }
    ):
        gated_code = "window_must_close_before_reopening"
    elif gated_code is None and (
        reopen_after is not None
        and now < reopen_after
        and decision.action
        in {RecommendationAction.OPEN, RecommendationAction.VENTILATE}
    ):
        gated_code = "minimum_reopening_interval_active"

    if (
        decision.action is RecommendationAction.VENTILATE
        and current_window is WindowState.CLOSED
        and not gated_code
    ):
        if expired_codes and current_trigger_codes == expired_codes:
            pending_since = None
            pending_codes = current_trigger_codes
            gated_code = "ventilation_recommendation_expired_before_opening"
            temporal_reasons.append(gated_code)
        elif pending_codes != current_trigger_codes:
            pending_since = now
            pending_codes = current_trigger_codes
            expired_codes = ()
        elif pending_since is None:
            pending_since = now
        if pending_since is not None:
            expiration = pending_since + timedelta(
                minutes=configuration.default_session_duration_minutes
            )
            if now >= expiration:
                expired_codes = current_trigger_codes
                pending_since = None
                gated_code = "ventilation_recommendation_expired_before_opening"
                temporal_reasons.append(gated_code)
            else:
                temporal_reasons.append(
                    "ventilation_recommendation_awaiting_window_open"
                )
    elif decision.action is RecommendationAction.VENTILATE and current_window in {
        WindowState.NOT_CONFIGURED,
        WindowState.UNKNOWN,
        WindowState.UNAVAILABLE,
    }:
        pending_since = None
        pending_codes = ()
        temporal_reasons.append("ventilation_session_not_physically_confirmable")
    elif decision.action is not RecommendationAction.VENTILATE:
        pending_since = None
        pending_codes = ()

    if (
        expired_codes
        and current_trigger_codes == expired_codes
        and decision.action is RecommendationAction.VENTILATE
        and not gated_code
    ):
        gated_code = "ventilation_recommendation_expired_before_opening"
        temporal_reasons.append(gated_code)
    elif current_trigger_codes != expired_codes:
        expired_codes = ()

    # Required evidence and known hard safety outcomes are authoritative and
    # bypass ordinary recommendation persistence.
    if hard_safety_close or decision.disposition in {
        DecisionDisposition.BLOCKED,
        DecisionDisposition.INSUFFICIENT_DATA,
    }:
        final = _decorate(
            decision,
            decision.action,
            decision.disposition,
            None,
            temporal_reasons,
            active_session,
            confirmed_session,
            started_at,
            deadline,
            total_minutes,
        )
        next_at = _next_evaluation(
            now,
            trigger_states,
            configuration,
            None,
            None,
            deadline if active_session else None,
            reopen_after,
        )
        next_memory = _memory(
            memory,
            final,
            trigger_states,
            None,
            None,
            started_at,
            deadline,
            max_deadline,
            total_minutes,
            confirmed_session,
            pending_since,
            pending_codes,
            expired_codes,
            reopen_after,
            awaiting_reopen,
            current_window,
        )
        return TemporalDecision(final, next_memory, next_at)

    # Retain an active ventilation recommendation while its trigger is in the
    # configured recovery interval; clear each trigger independently.
    effective_action = decision.action
    recovery_pending = bool(recovering_demands)
    if (
        recovery_pending
        and memory.last_action is RecommendationAction.VENTILATE
        and active_session
        and decision.action
        in {
            RecommendationAction.NONE,
            RecommendationAction.OPEN,
            RecommendationAction.CLOSE,
        }
    ):
        effective_action = RecommendationAction.VENTILATE
        temporal_reasons.append("ventilation_demand_recovery_persistence_pending")

    if gated_code is not None:
        final = _blocked(decision, gated_code, temporal_reasons, active_demands)
        candidate_action = None
        candidate_since = None
    elif session_boundary:
        candidate_action = None
        candidate_since = None
        final = _decorate(
            decision,
            effective_action,
            decision.disposition
            if effective_action is decision.action
            else DecisionDisposition.RECOMMENDED,
            None,
            temporal_reasons,
            active_session,
            confirmed_session,
            started_at,
            deadline,
            total_minutes,
        )
    else:
        candidate_action = memory.candidate_action
        candidate_since = memory.candidate_since
        if effective_action is memory.last_action or (
            effective_action is RecommendationAction.NONE and memory.last_action is None
        ):
            candidate_action = None
            candidate_since = None
            final = _decorate(
                decision,
                effective_action,
                decision.disposition
                if effective_action is decision.action
                else DecisionDisposition.RECOMMENDED,
                None,
                temporal_reasons,
                active_session,
                confirmed_session,
                started_at,
                deadline,
                total_minutes,
            )
        elif candidate_action is effective_action and candidate_since is not None:
            stable_at = candidate_since + configuration.recommendation_stability
            if now >= stable_at:
                candidate_action = None
                candidate_since = None
                final = _decorate(
                    decision,
                    effective_action,
                    decision.disposition
                    if effective_action is decision.action
                    else DecisionDisposition.RECOMMENDED,
                    None,
                    temporal_reasons,
                    active_session,
                    confirmed_session,
                    started_at,
                    deadline,
                    total_minutes,
                )
            else:
                candidate_since = candidate_since
                final = _stability_pending(
                    decision,
                    effective_action,
                    memory.last_action,
                    temporal_reasons,
                    active_session,
                    confirmed_session,
                    started_at,
                    deadline,
                    total_minutes,
                )
        else:
            candidate_action = effective_action
            candidate_since = now
            if configuration.recommendation_stability == timedelta(0):
                candidate_action = None
                candidate_since = None
                final = _decorate(
                    decision,
                    effective_action,
                    decision.disposition
                    if effective_action is decision.action
                    else DecisionDisposition.RECOMMENDED,
                    None,
                    temporal_reasons,
                    active_session,
                    confirmed_session,
                    started_at,
                    deadline,
                    total_minutes,
                )
            else:
                final = _stability_pending(
                    decision,
                    effective_action,
                    memory.last_action,
                    temporal_reasons,
                    active_session,
                    confirmed_session,
                    started_at,
                    deadline,
                    total_minutes,
                )

    if (
        final.action is RecommendationAction.VENTILATE
        and active_session
        and deadline is not None
    ):
        remaining = max(1, int((deadline - now).total_seconds() // 60))
        final = replace(final, ventilation_duration_minutes=remaining)

    if final.action is not memory.last_action:
        last_action = final.action
        last_action_started_at = now
    else:
        last_action = memory.last_action
        last_action_started_at = memory.last_action_started_at

    final = replace(
        final,
        ventilation_session_active=active_session,
        ventilation_session_confirmed=confirmed_session,
        ventilation_session_started_at=started_at if active_session else None,
        ventilation_session_expires_at=deadline if active_session else None,
        ventilation_session_total_minutes=total_minutes if active_session else 0,
    )
    next_at = _next_evaluation(
        now,
        trigger_states,
        configuration,
        candidate_since,
        candidate_action,
        deadline if active_session else None,
        reopen_after,
        pending_since,
    )
    next_memory = DecisionMemory(
        room_id=decision.room_id,
        last_action=last_action,
        last_action_started_at=last_action_started_at,
        trigger_states=trigger_states,
        candidate_action=candidate_action,
        candidate_since=candidate_since,
        ventilation_started_at=started_at if active_session else None,
        ventilation_deadline=deadline if active_session else None,
        ventilation_max_deadline=max_deadline if active_session else None,
        ventilation_total_minutes=total_minutes if active_session else 0,
        ventilation_confirmed=confirmed_session,
        pending_recommendation_since=pending_since,
        pending_recommendation_trigger_codes=pending_codes,
        expired_recommendation_trigger_codes=expired_codes,
        reopen_after=reopen_after,
        last_window_state=current_window,
        awaiting_reopen=awaiting_reopen,
    )
    return TemporalDecision(final, next_memory, next_at)


def _demand_states(
    rules: tuple[EnvironmentalRuleResult, ...],
) -> dict[str, bool | None]:
    by_code = {item.rule_code: item for item in rules}
    co2 = by_code.get(_CO2_RULE)
    humidity = by_code.get(_HUMIDITY_RULE)
    indoor = by_code.get(_THERMAL_CLASS_RULE)
    effect = by_code.get(_THERMAL_EFFECT_RULE)
    opening = by_code.get(_THERMAL_OPENING_RULE)
    return {
        "co2_ventilation_demand": _rule_demand(
            co2,
            {
                "co2_bounded_ventilation_demand",
                "co2_bounded_ventilation_demand_remains_active",
            },
        ),
        "humidity_ventilation_demand": _rule_demand(
            humidity, {"drying_ventilation_demand", "humidifying_ventilation_demand"}
        ),
        "thermal_opening_demand": _thermal_demand(indoor, effect, opening),
    }


def _rule_demand(
    rule: EnvironmentalRuleResult | None, active_codes: set[str]
) -> bool | None:
    if rule is None or rule.outcome in {RuleOutcome.UNRESOLVED, RuleOutcome.BLOCKED}:
        return None
    return any(item.code in active_codes for item in rule.triggers)


def _thermal_demand(
    indoor: EnvironmentalRuleResult | None,
    effect: EnvironmentalRuleResult | None,
    opening: EnvironmentalRuleResult | None,
) -> bool | None:
    rules = (indoor, effect, opening)
    if any(
        item is None or item.outcome in {RuleOutcome.UNRESOLVED, RuleOutcome.BLOCKED}
        for item in rules
    ):
        return None
    indoor_code = indoor.triggers[0].code if indoor.triggers else ""
    effect_code = effect.triggers[0].code if effect.triggers else ""
    opening_code = opening.triggers[0].code if opening.triggers else ""
    return (
        indoor_code in {"indoor_temperature_too_hot", "indoor_temperature_too_cold"}
        and effect_code == "outdoor_thermal_effect_beneficial"
        and opening_code == "bounded_opening_suitable"
    )


def _update_triggers(
    previous: tuple[TemporalTriggerState, ...],
    current: dict[str, bool | None],
    now: datetime,
    configuration: TemporalPolicyConfiguration,
) -> tuple[tuple[TemporalTriggerState, ...], set[str], set[str], tuple[str, ...]]:
    prior = {item.code: item for item in previous}
    updated: dict[str, TemporalTriggerState] = {}
    active: set[str] = set()
    recovering: set[str] = set()
    reasons: list[str] = []
    for code, observed in current.items():
        old = prior.get(code)
        if observed is True:
            state = TemporalTriggerState(code, old.active_since if old else now, None)
            updated[code] = state
            if now - state.active_since >= configuration.activation_persistence:
                active.add(code)
            else:
                reasons.append(f"{code}_activation_persistence_pending")
        elif observed is None:
            if old is not None:
                updated[code] = old
                active.add(code)
                reasons.append(f"{code}_state_unresolved_retained")
        elif old is not None:
            recovery_since = old.recovery_since or now
            if now - recovery_since >= configuration.recovery_persistence:
                reasons.append(f"{code}_recovered")
            else:
                updated[code] = TemporalTriggerState(
                    code, old.active_since, recovery_since
                )
                active.add(code)
                recovering.add(code)
                reasons.append(f"{code}_recovery_persistence_pending")
    return (
        tuple(updated[key] for key in sorted(updated)),
        active,
        recovering,
        tuple(reasons),
    )


def _blocked(
    decision: RuleDecisionResult,
    code: str,
    temporal_reasons: list[str],
    active_demands: set[str],
) -> RuleDecisionResult:
    blockers = tuple(
        dict.fromkeys((*decision.blocking_conditions, BlockingCondition(code)))
    )
    unresolved = tuple(
        dict.fromkeys(
            (
                *decision.unresolved_triggers,
                *(
                    EnvironmentalTrigger(_demand_name(item))
                    for item in sorted(active_demands)
                ),
            )
        )
    )
    return replace(
        decision,
        action=RecommendationAction.NONE,
        disposition=DecisionDisposition.BLOCKED,
        primary_reason_code=code,
        reason_codes=tuple(dict.fromkeys((code, *decision.reason_codes))),
        blocking_conditions=blockers,
        unresolved_triggers=unresolved,
        ventilation_duration_minutes=None,
        temporal_reason_codes=tuple(dict.fromkeys(temporal_reasons)),
    )


def _stability_pending(
    decision: RuleDecisionResult,
    candidate: RecommendationAction,
    last_action: RecommendationAction | None,
    temporal_reasons: list[str],
    active: bool,
    confirmed: bool,
    started_at: datetime | None,
    deadline: datetime | None,
    total_minutes: int,
) -> RuleDecisionResult:
    temporal_reasons.append("recommendation_stability_pending")
    if last_action in {
        RecommendationAction.OPEN,
        RecommendationAction.VENTILATE,
        RecommendationAction.CLOSE,
    }:
        return _decorate(
            decision,
            last_action,
            DecisionDisposition.RECOMMENDED,
            None,
            temporal_reasons,
            active,
            confirmed,
            started_at,
            deadline,
            total_minutes,
        )
    return _blocked(
        decision,
        "recommendation_stability_pending",
        temporal_reasons,
        set(),
    )


def _decorate(
    decision: RuleDecisionResult,
    action: RecommendationAction,
    disposition: DecisionDisposition,
    block_code: str | None,
    temporal_reasons: list[str],
    active: bool,
    confirmed: bool,
    started_at: datetime | None,
    deadline: datetime | None,
    total_minutes: int,
) -> RuleDecisionResult:
    if block_code is not None:
        return _blocked(decision, block_code, temporal_reasons, set())
    return replace(
        decision,
        action=action,
        disposition=disposition,
        ventilation_duration_minutes=(
            decision.ventilation_duration_minutes
            or DEFAULT_VENTILATION_DURATION_MINUTES
            if action is RecommendationAction.VENTILATE
            else None
        ),
        temporal_reason_codes=tuple(dict.fromkeys(temporal_reasons)),
        ventilation_session_active=active,
        ventilation_session_confirmed=confirmed,
        ventilation_session_started_at=started_at if active else None,
        ventilation_session_expires_at=deadline if active else None,
        ventilation_session_total_minutes=total_minutes if active else 0,
    )


def _memory(
    previous: DecisionMemory,
    decision: RuleDecisionResult,
    trigger_states: tuple[TemporalTriggerState, ...],
    candidate_action: RecommendationAction | None,
    candidate_since: datetime | None,
    started_at: datetime | None,
    deadline: datetime | None,
    max_deadline: datetime | None,
    total_minutes: int,
    confirmed: bool,
    pending_since: datetime | None,
    pending_codes: tuple[str, ...],
    expired_codes: tuple[str, ...],
    reopen_after: datetime | None,
    awaiting_reopen: bool,
    window: WindowState,
) -> DecisionMemory:
    last_action = previous.last_action
    last_action_started_at = previous.last_action_started_at
    if decision.action is not last_action:
        last_action = decision.action
        last_action_started_at = decision.evaluated_at
    return DecisionMemory(
        room_id=decision.room_id,
        last_action=last_action,
        last_action_started_at=last_action_started_at,
        trigger_states=trigger_states,
        candidate_action=candidate_action,
        candidate_since=candidate_since,
        ventilation_started_at=started_at,
        ventilation_deadline=deadline,
        ventilation_max_deadline=max_deadline,
        ventilation_total_minutes=total_minutes,
        ventilation_confirmed=confirmed,
        pending_recommendation_since=pending_since,
        pending_recommendation_trigger_codes=pending_codes,
        expired_recommendation_trigger_codes=expired_codes,
        reopen_after=reopen_after,
        last_window_state=window,
        awaiting_reopen=awaiting_reopen,
    )


def _next_evaluation(
    now: datetime,
    triggers: tuple[TemporalTriggerState, ...],
    configuration: TemporalPolicyConfiguration,
    candidate_since: datetime | None,
    candidate_action: RecommendationAction | None,
    session_deadline: datetime | None,
    reopen_after: datetime | None,
    pending_since: datetime | None = None,
) -> datetime | None:
    candidates = [
        item.active_since + configuration.activation_persistence
        for item in triggers
        if configuration.activation_persistence > timedelta(0)
        and item.active_since + configuration.activation_persistence > now
    ]
    candidates.extend(
        item.recovery_since + configuration.recovery_persistence
        for item in triggers
        if item.recovery_since is not None
        and item.recovery_since + configuration.recovery_persistence > now
    )
    if candidate_action is not None and candidate_since is not None:
        target = candidate_since + configuration.recommendation_stability
        if target > now:
            candidates.append(target)
    for target in (session_deadline, reopen_after):
        if target is not None and target > now:
            candidates.append(target)
    if pending_since is not None:
        target = pending_since + timedelta(
            minutes=configuration.default_session_duration_minutes
        )
        if target > now:
            candidates.append(target)
    return min(candidates) if candidates else None


def _demand_name(code: str) -> str:
    return {
        "co2_ventilation_demand": "co2_ventilation_demand_unresolved",
        "humidity_ventilation_demand": "humidity_ventilation_demand_unresolved",
        "thermal_opening_demand": "thermal_opening_demand_unresolved",
    }[code]
