from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    BlockingCondition,
    DecisionDisposition,
    DecisionMemory,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    RecommendationAction,
    RuleDecisionResult,
    RuleOutcome,
    TemporalPolicyConfiguration,
    TemporalTriggerState,
    WindowState,
)
from ventwise_core.engine.temporal_policy import apply_temporal_policy

NOW = datetime(2026, 12, 5, 12, 0, tzinfo=timezone.utc)
CO2 = "co2_ventilation_demand"
HUMIDITY = "humidity_ventilation_demand"
THERMAL = "thermal_opening_demand"


def decision(
    action: RecommendationAction = RecommendationAction.VENTILATE,
    *,
    at: datetime = NOW,
    window: WindowState = WindowState.OPEN,
    active: tuple[str, ...] = (CO2,),
    urgent: bool = False,
    disposition: DecisionDisposition | None = None,
    primary: str = "co2_bounded_ventilation_demand",
) -> RuleDecisionResult:
    disposition = disposition or (
        DecisionDisposition.RECOMMENDED
        if action is not RecommendationAction.NONE
        else DecisionDisposition.NO_CHANGE
    )
    co2_code = (
        "co2_bounded_ventilation_demand"
        if CO2 in active
        else "co2_below_activation_threshold"
    )
    humidity_code = (
        "drying_ventilation_demand"
        if HUMIDITY in active
        else "no_humidity_opening_demand"
    )
    thermal_on = THERMAL in active
    indoor_code = (
        "indoor_temperature_too_hot"
        if thermal_on
        else "indoor_temperature_within_target"
    )
    effect_code = (
        "outdoor_thermal_effect_beneficial"
        if thermal_on
        else "outdoor_thermal_effect_neutral"
    )
    opening_code = (
        "continuous_opening_suitable"
        if thermal_on
        else "continuous_opening_not_indicated"
    )
    rules = (
        EnvironmentalRuleResult(
            "co2_ventilation_demand",
            RuleOutcome.MATCHED,
            (EnvironmentalTrigger(co2_code),),
        ),
        EnvironmentalRuleResult(
            "humidity_outdoor_effect",
            RuleOutcome.MATCHED,
            (EnvironmentalTrigger(humidity_code),),
        ),
        EnvironmentalRuleResult(
            "thermal_indoor_classification",
            RuleOutcome.MATCHED,
            (EnvironmentalTrigger(indoor_code),),
        ),
        EnvironmentalRuleResult(
            "thermal_outdoor_effect",
            RuleOutcome.MATCHED,
            (EnvironmentalTrigger(effect_code),),
        ),
        EnvironmentalRuleResult(
            "thermal_opening_suitability",
            RuleOutcome.MATCHED,
            (EnvironmentalTrigger(opening_code),),
        ),
    )
    blockers = (
        (BlockingCondition("required_safety_evidence_unavailable"),)
        if disposition is DecisionDisposition.BLOCKED
        else ()
    )
    unresolved = (
        (EnvironmentalTrigger("required_safety_evidence_unavailable"),)
        if disposition is DecisionDisposition.INSUFFICIENT_DATA
        else ()
    )
    return RuleDecisionResult(
        action=action,
        disposition=disposition,
        primary_reason_code=primary,
        reason_codes=(primary,),
        blocking_conditions=blockers,
        unresolved_triggers=unresolved,
        ventilation_duration_minutes=(
            10 if action is RecommendationAction.VENTILATE else None
        ),
        urgent=urgent,
        input_quality=(),
        evaluated_at=at,
        window_state=window,
        room_id="room-1",
        evaluated_rule_results=rules,
    )


def policy(**changes) -> TemporalPolicyConfiguration:
    return replace(TemporalPolicyConfiguration(), **changes)


def step(
    result: RuleDecisionResult,
    memory: DecisionMemory | None = None,
    config: TemporalPolicyConfiguration | None = None,
):
    return apply_temporal_policy(result, memory, config or policy())


def stable_ventilation(
    at: datetime = NOW,
    *,
    window: WindowState = WindowState.OPEN,
    active: tuple[str, ...] = (CO2,),
    memory: DecisionMemory | None = None,
    config: TemporalPolicyConfiguration | None = None,
):
    config = config or policy(recommendation_stability=timedelta(0))
    return step(decision(at=at, window=window, active=active), memory, config)


def test_ventilation_recommendation_is_not_a_confirmed_session() -> None:
    result = stable_ventilation(window=WindowState.CLOSED)

    assert result.decision.action is RecommendationAction.VENTILATE
    assert not result.decision.ventilation_session_active
    assert not result.decision.ventilation_session_confirmed
    assert result.memory.pending_recommendation_since == NOW
    assert result.next_evaluation_at == NOW + timedelta(minutes=10)


def test_window_open_after_recommendation_starts_confirmed_session() -> None:
    config = policy(recommendation_stability=timedelta(0))
    pending = stable_ventilation(window=WindowState.CLOSED, config=config)
    opened_at = NOW + timedelta(minutes=3)
    opened = stable_ventilation(
        opened_at,
        window=WindowState.OPEN,
        memory=pending.memory,
        config=config,
    )

    assert opened.decision.ventilation_session_active
    assert opened.decision.ventilation_session_confirmed
    assert opened.decision.ventilation_session_started_at == opened_at


def test_already_open_window_starts_session_when_new_demand_appears() -> None:
    result = stable_ventilation(window=WindowState.OPEN)

    assert result.decision.ventilation_session_active
    assert result.decision.ventilation_session_started_at == NOW


@pytest.mark.parametrize(
    "window",
    (WindowState.NOT_CONFIGURED, WindowState.UNKNOWN, WindowState.UNAVAILABLE),
)
def test_unconfirmed_window_never_starts_an_advisory_timer(window: WindowState) -> None:
    result = stable_ventilation(window=window)

    assert result.decision.action is RecommendationAction.VENTILATE
    assert not result.decision.ventilation_session_active
    assert not result.decision.ventilation_session_confirmed
    assert result.memory.pending_recommendation_since is None
    assert (
        "ventilation_session_not_physically_confirmable"
        in result.decision.temporal_reason_codes
    )


def test_closed_window_recommendation_expires_if_not_executed() -> None:
    config = policy(recommendation_stability=timedelta(0))
    issued = stable_ventilation(window=WindowState.CLOSED, config=config)
    expired_at = NOW + timedelta(minutes=10)
    expired = step(
        decision(at=expired_at, window=WindowState.CLOSED), issued.memory, config
    )

    assert expired.decision.action is RecommendationAction.NONE
    assert expired.decision.disposition is DecisionDisposition.BLOCKED
    assert (
        expired.decision.primary_reason_code
        == "ventilation_recommendation_expired_before_opening"
    )
    assert expired.decision.unresolved_triggers


def test_active_demand_recovers_independently_and_clears_after_two_minutes() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    recovering = stable_ventilation(
        NOW + timedelta(minutes=2),
        window=WindowState.OPEN,
        active=(),
        memory=active.memory,
        config=config,
    )
    assert recovering.decision.ventilation_session_active
    assert "co2_ventilation_demand" in {
        item.code for item in recovering.memory.trigger_states
    }
    recovered = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=4),
            window=WindowState.OPEN,
            active=(),
            primary="no_supported_environmental_demand",
        ),
        recovering.memory,
        config,
    )

    assert "co2_ventilation_demand" not in {
        item.code for item in recovered.memory.trigger_states
    }
    assert recovered.decision.action is RecommendationAction.NONE
    assert recovered.decision.ventilation_session_active


def test_demands_recover_at_independent_times() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(active=(CO2, HUMIDITY), config=config)
    co2_recovers = step(
        decision(
            at=NOW + timedelta(minutes=1), window=WindowState.OPEN, active=(HUMIDITY,)
        ),
        active.memory,
        config,
    )
    still_humidity = step(
        decision(
            at=NOW + timedelta(minutes=3), window=WindowState.OPEN, active=(HUMIDITY,)
        ),
        co2_recovers.memory,
        config,
    )
    humidity_recovers = step(
        decision(at=NOW + timedelta(minutes=4), window=WindowState.OPEN, active=()),
        still_humidity.memory,
        config,
    )
    all_recovered = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=6),
            window=WindowState.OPEN,
            active=(),
            primary="no_supported_environmental_demand",
        ),
        humidity_recovers.memory,
        config,
    )

    assert {item.code for item in still_humidity.memory.trigger_states} == {HUMIDITY}
    assert all_recovered.memory.trigger_states == ()


def test_new_trigger_does_not_reset_an_active_session_timer() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    expanded = stable_ventilation(
        NOW + timedelta(minutes=4),
        active=(CO2, HUMIDITY),
        memory=active.memory,
        config=config,
    )

    assert expanded.memory.ventilation_started_at == NOW
    assert expanded.memory.ventilation_deadline == NOW + timedelta(minutes=10)


def test_session_extends_by_five_minutes_when_demand_remains_active() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    extended = stable_ventilation(
        NOW + timedelta(minutes=10), memory=active.memory, config=config
    )

    assert extended.memory.ventilation_deadline == NOW + timedelta(minutes=15)
    assert extended.memory.ventilation_total_minutes == 15
    assert extended.decision.ventilation_duration_minutes == 5
    assert (
        "ventilation_session_extended_after_reassessment"
        in extended.decision.temporal_reason_codes
    )


def test_maximum_session_ends_without_forcing_close_and_blocks_immediate_restart() -> (
    None
):
    config = policy(recommendation_stability=timedelta(0))
    current = stable_ventilation(config=config)
    for minute in (10, 15, 20, 25):
        current = stable_ventilation(
            NOW + timedelta(minutes=minute), memory=current.memory, config=config
        )
    maximum = stable_ventilation(
        NOW + timedelta(minutes=30), memory=current.memory, config=config
    )

    assert maximum.decision.action is RecommendationAction.NONE
    assert (
        maximum.decision.primary_reason_code
        == "maximum_ventilation_session_duration_reached"
    )
    assert not maximum.decision.ventilation_session_active
    assert maximum.decision.unresolved_triggers
    assert maximum.memory.reopen_after == NOW + timedelta(minutes=35)
    assert maximum.memory.awaiting_reopen


def test_manual_window_close_ends_session_and_starts_reopening_interval() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    closed = step(
        decision(at=NOW + timedelta(minutes=3), window=WindowState.CLOSED),
        active.memory,
        config,
    )

    assert not closed.decision.ventilation_session_active
    assert closed.memory.reopen_after == NOW + timedelta(minutes=8)
    assert closed.decision.action is RecommendationAction.NONE
    assert closed.decision.primary_reason_code == "minimum_reopening_interval_active"


def test_hard_safety_close_bypasses_stability_and_interrupts_session() -> None:
    config = policy(recommendation_stability=timedelta(minutes=20))
    active = stable_ventilation(config=policy(recommendation_stability=timedelta(0)))
    safety_close = step(
        decision(
            RecommendationAction.CLOSE,
            at=NOW + timedelta(minutes=1),
            urgent=True,
            primary="severe_weather_block",
        ),
        active.memory,
        config,
    )

    assert safety_close.decision.action is RecommendationAction.CLOSE
    assert safety_close.decision.urgent
    assert not safety_close.decision.ventilation_session_active
    assert safety_close.memory.awaiting_reopen


def test_forecast_closure_is_not_held_by_minimum_ventilation_duration() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    forecast_close = step(
        decision(
            RecommendationAction.CLOSE,
            at=NOW + timedelta(minutes=2),
            primary="forecast_close_required",
        ),
        active.memory,
        config,
    )

    assert forecast_close.decision.action is RecommendationAction.CLOSE


def test_required_safety_evidence_loss_never_continues_an_opening_recommendation() -> (
    None
):
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    unknown = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=2),
            disposition=DecisionDisposition.INSUFFICIENT_DATA,
            primary="safety_evidence_unavailable",
        ),
        active.memory,
        config,
    )

    assert unknown.decision.action is RecommendationAction.NONE
    assert unknown.decision.disposition is DecisionDisposition.INSUFFICIENT_DATA


def test_window_contact_loss_during_session_never_resets_the_session_clock() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    unknown = stable_ventilation(
        NOW + timedelta(minutes=3),
        window=WindowState.UNKNOWN,
        memory=active.memory,
        config=config,
    )
    assert unknown.decision.ventilation_session_active
    assert not unknown.decision.ventilation_session_confirmed
    assert unknown.memory.ventilation_started_at == NOW
    assert unknown.memory.ventilation_deadline == NOW + timedelta(minutes=10)

    elapsed = stable_ventilation(
        NOW + timedelta(minutes=10),
        window=WindowState.UNKNOWN,
        memory=unknown.memory,
        config=config,
    )
    reopened = stable_ventilation(
        NOW + timedelta(minutes=11),
        window=WindowState.OPEN,
        memory=elapsed.memory,
        config=config,
    )
    assert not elapsed.decision.ventilation_session_active
    assert elapsed.memory.awaiting_reopen
    assert reopened.decision.action is RecommendationAction.NONE
    assert reopened.decision.primary_reason_code == "window_must_close_before_reopening"


def test_safety_recovery_still_requires_reopening_pause_after_interruption() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    interrupted = step(
        decision(
            RecommendationAction.CLOSE,
            at=NOW + timedelta(minutes=1),
            urgent=True,
            primary="severe_weather_block",
        ),
        active.memory,
        config,
    )
    still_open = stable_ventilation(
        NOW + timedelta(minutes=2),
        memory=interrupted.memory,
        config=config,
    )

    assert still_open.decision.action is RecommendationAction.NONE
    assert (
        still_open.decision.primary_reason_code == "window_must_close_before_reopening"
    )

    closed = step(
        decision(
            RecommendationAction.VENTILATE,
            at=NOW + timedelta(minutes=3),
            window=WindowState.CLOSED,
        ),
        interrupted.memory,
        config,
    )
    reopened = step(
        decision(
            RecommendationAction.VENTILATE,
            at=NOW + timedelta(minutes=8),
            window=WindowState.CLOSED,
        ),
        closed.memory,
        config,
    )
    confirmed = step(
        decision(
            RecommendationAction.VENTILATE,
            at=NOW + timedelta(minutes=9),
            window=WindowState.OPEN,
        ),
        reopened.memory,
        config,
    )
    assert confirmed.decision.ventilation_session_active
    assert confirmed.decision.ventilation_session_confirmed


def test_missing_memory_initializes_without_claiming_an_active_session() -> None:
    result = step(decision(window=WindowState.UNKNOWN), None)

    assert result.memory.room_id == "room-1"
    assert not result.decision.ventilation_session_active
    assert (
        "decision_memory_missing_initialized" in result.decision.temporal_reason_codes
    )


def test_configuration_change_does_not_reset_session_deadline() -> None:
    initial_config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=initial_config)
    changed = stable_ventilation(
        NOW + timedelta(minutes=3),
        active=(CO2, THERMAL),
        memory=active.memory,
        config=policy(
            default_session_duration_minutes=8,
            extension_minutes=5,
            maximum_session_duration_minutes=30,
            recommendation_stability=timedelta(0),
        ),
    )

    assert changed.memory.ventilation_started_at == NOW
    assert changed.memory.ventilation_deadline == NOW + timedelta(minutes=10)


def test_recovered_ventilation_demand_can_transition_to_continuous_opening() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    continuous = step(
        decision(
            RecommendationAction.OPEN,
            at=NOW + timedelta(minutes=2),
            active=(THERMAL,),
            primary="outdoor_air_cooling_beneficial",
        ),
        active.memory,
        config,
    )

    assert continuous.decision.action is RecommendationAction.OPEN
    assert not continuous.decision.ventilation_session_active


def test_recovery_with_no_opening_benefit_does_not_force_close() -> None:
    config = policy(recommendation_stability=timedelta(0))
    active = stable_ventilation(config=config)
    recovering = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=2),
            active=(),
            primary="no_supported_environmental_demand",
        ),
        active.memory,
        config,
    )
    recovered = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=4),
            active=(),
            primary="no_supported_environmental_demand",
        ),
        recovering.memory,
        config,
    )

    assert recovered.decision.action is RecommendationAction.NONE
    assert recovered.decision.primary_reason_code == "no_supported_environmental_demand"


def test_activation_and_recommendation_stability_use_simulated_clock() -> None:
    config = policy(
        activation_persistence=timedelta(minutes=1),
        recommendation_stability=timedelta(minutes=2),
    )
    activation_pending = stable_ventilation(config=config)
    assert activation_pending.decision.action is RecommendationAction.NONE
    assert activation_pending.next_evaluation_at == NOW + timedelta(minutes=1)

    activated = stable_ventilation(
        NOW + timedelta(minutes=1),
        memory=activation_pending.memory,
        config=config,
    )
    assert activated.decision.action is RecommendationAction.NONE
    assert (
        "recommendation_stability_pending" in activated.decision.temporal_reason_codes
    )
    assert activated.next_evaluation_at == NOW + timedelta(minutes=3)

    stable = stable_ventilation(
        NOW + timedelta(minutes=3), memory=activated.memory, config=config
    )
    assert stable.decision.action is RecommendationAction.VENTILATE


def test_session_end_uses_resolver_action_without_forcing_close() -> None:
    config = policy(
        recovery_persistence=timedelta(0),
        recommendation_stability=timedelta(minutes=2),
    )
    active = stable_ventilation(config=config)
    reevaluated = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=10),
            active=(),
            primary="no_supported_environmental_demand",
        ),
        active.memory,
        config,
    )

    assert reevaluated.decision.action is RecommendationAction.NONE
    assert not reevaluated.decision.ventilation_session_active
    assert (
        "ventilation_session_ended_after_reassessment"
        in reevaluated.decision.temporal_reason_codes
    )


def test_maximum_is_enforced_even_if_demand_recovers_at_that_boundary() -> None:
    config = policy(
        recovery_persistence=timedelta(0),
        recommendation_stability=timedelta(0),
    )
    current = stable_ventilation(config=config)
    for minute in (10, 15, 20, 25):
        current = stable_ventilation(
            NOW + timedelta(minutes=minute), memory=current.memory, config=config
        )
    maximum = step(
        decision(
            RecommendationAction.NONE,
            at=NOW + timedelta(minutes=30),
            active=(),
            primary="no_supported_environmental_demand",
        ),
        current.memory,
        config,
    )

    assert maximum.decision.action is RecommendationAction.NONE
    assert (
        maximum.decision.primary_reason_code
        == "maximum_ventilation_session_duration_reached"
    )
    assert maximum.memory.awaiting_reopen
    assert maximum.memory.reopen_after == NOW + timedelta(minutes=35)


def test_temporal_configuration_rejects_maximum_below_default() -> None:
    with pytest.raises(ValueError, match="maximum session duration"):
        TemporalPolicyConfiguration(maximum_session_duration_minutes=5)


def test_trigger_memory_rejects_naive_timestamps() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        TemporalTriggerState(
            "co2_ventilation_demand", active_since=datetime(2026, 1, 1)
        )
