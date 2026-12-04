"""Independent phase 1 decision oracles for the current-state engine.

Expected actions and reasons are copied from stable DE scenario rows and the
ordered policy. Fixtures do not call the engine to construct expected values.
Temporal/session scenarios are intentionally covered in phase 4 tests.
"""

from datetime import datetime, timedelta, timezone
from dataclasses import replace

import pytest

from ventwise_core.domain.physical_contracts import (
    DataStatus,
    EnvironmentSnapshot,
    EnvironmentState,
    NumericRange,
    Observation,
    RoomConfiguration,
    RoomState,
    WindowPosition,
)
from ventwise_core.engine.rule_engine import (
    DecisionEngine,
    DecisionPolicyConfig,
    ForecastPoint,
    RoomPolicy,
    SafetyEvidence,
    SafetyPolicy,
    assess_needs,
)


NOW = datetime(2026, 12, 4, tzinfo=timezone.utc)


def obs(value, unit, *, uncertainty=None, status=DataStatus.MEASURED):
    return Observation(value, unit, status, NOW, "acceptance-oracle", uncertainty=uncertainty)


def room(room_id="room", *, temperature=22.0, humidity=50.0, co2=None,
         contact=WindowPosition.CLOSED, temperature_status=DataStatus.MEASURED,
         temperature_uncertainty=None, humidity_status=DataStatus.MEASURED):
    humidity_observation = (
        obs(humidity, "%", status=humidity_status) if humidity is not None else
        Observation(None, "%", humidity_status, NOW, "acceptance-oracle")
        if humidity_status is not DataStatus.NOT_CONFIGURED else None
    )
    return RoomState(
        room_id,
        EnvironmentState(
            obs(temperature, "degC", status=temperature_status, uncertainty=temperature_uncertainty),
            humidity_observation,
            co2_ppm=obs(co2, "ppmv") if co2 is not None else None,
        ),
        obs(contact, "window"),
    )


def make_policy(*room_ids, co2=False, bounded=True, humidity_target=50.0):
    return DecisionPolicyConfig(
        tuple(
            RoomPolicy(
                RoomConfiguration(
                    room_id,
                    target_temperature_c=22.0,
                    target_humidity_percent=humidity_target,
                    co2_limit_ppm=1000.0 if co2 else None,
                ),
                temperature_band_c=2.0,
                severe_temperature_delta_c=4.0,
                humidity_band_percent=10.0,
                severe_humidity_delta_percent=25.0,
                co2_severe_ppm=1500.0,
                allow_bounded=bounded,
                humidity_lower_comfort_percent=35.0,
                humidity_upper_comfort_percent=60.0,
                humidity_low_high_entry_percent=25.0,
                humidity_high_high_entry_percent=70.0,
            )
            for room_id in room_ids
        ),
        SafetyPolicy(wind_limit_m_s=8.0, gust_limit_m_s=12.0, precipitation_limit_percent=60.0),
    )


def evaluate(rooms, *, outdoor_temperature=22.0, outdoor_humidity=50.0,
             outdoor_co2=None, safety=None, policy=None, pressure=None,
             outdoor_humidity_status=DataStatus.MEASURED,
             outdoor_humidity_uncertainty=None):
    rooms = rooms if isinstance(rooms, tuple) else (rooms,)
    outdoors = EnvironmentState(
        obs(outdoor_temperature, "degC") if outdoor_temperature is not None else None,
        obs(outdoor_humidity, "%", status=outdoor_humidity_status,
            uncertainty=outdoor_humidity_uncertainty)
        if outdoor_humidity is not None else
        Observation(None, "%", outdoor_humidity_status, NOW, "acceptance-oracle")
        if outdoor_humidity_status is not DataStatus.NOT_CONFIGURED else None,
        pressure,
        obs(outdoor_co2, "ppmv") if outdoor_co2 is not None else None,
    )
    snapshot = EnvironmentSnapshot(NOW, rooms, outdoors)
    selected_policy = policy or make_policy(*(item.room_id for item in rooms), co2=any(
        item.environment.co2_ppm is not None for item in rooms
    ))
    return DecisionEngine(selected_policy).evaluate(snapshot, safety or SafetyEvidence())


@pytest.mark.parametrize(
    ("scenario_id", "humidity", "threshold", "expected"),
    [
        ("DE-006", 25.0, 25.0, "high"),
        ("DE-005", 65.0, 60.0, "moderate"),
    ],
)
def test_humidity_need_boundary_oracles(scenario_id, humidity, threshold, expected):
    selected = make_policy("room").rooms[0]
    needs = assess_needs(room(temperature=22.0, humidity=humidity), selected)
    need_kind = "humidifying" if scenario_id == "DE-006" else "drying"
    need = next(item for item in needs if item.kind.value == need_kind)
    assert need.severity.value == expected, (scenario_id, threshold)


def test_de022_co2_moderate_entry_is_inclusive():
    selected = make_policy("room", co2=True).rooms[0]
    needs = assess_needs(room(co2=1000.0), selected)
    dilution = next(item for item in needs if item.kind.value == "co2_dilution")
    assert dilution.severity.value == "moderate"


def test_high_humidity_entry_is_inclusive_at_product_default_70_percent():
    selected = make_policy("room").rooms[0]
    drying = next(item for item in assess_needs(room(humidity=70.0), selected)
                  if item.kind.value == "drying")
    assert drying.severity.value == "high"


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (DataStatus.NOT_CONFIGURED, "not_configured"),
        (DataStatus.MISSING, "unknown"),
        (DataStatus.DISABLED, "disabled"),
    ],
)
def test_humidity_need_preserves_observation_availability_status(status, expected):
    selected = make_policy("room").rooms[0]
    needs = assess_needs(room(humidity=None, humidity_status=status), selected)
    assert {item.severity.value for item in needs if item.kind.value in ("drying", "humidifying")} == {
        expected
    }


def test_default_safety_policy_does_not_invent_a_precipitation_probability_limit():
    result = evaluate(room(temperature=22.0), safety=SafetyEvidence(),
                      policy=DecisionPolicyConfig(make_policy("room").rooms, SafetyPolicy())).rooms[0]
    precipitation = next(item for item in result.constraints if item.code == "precipitation")
    assert precipitation.state.value == "not_configured"
    assert precipitation.state.value != "blocked"


def test_de024_missing_optional_humidity_does_not_veto_thermal_opening():
    result = evaluate(
        room(temperature=28.0, humidity=None, humidity_status=DataStatus.MISSING),
        outdoor_temperature=18.0,
        outdoor_humidity=None,
        outdoor_humidity_status=DataStatus.MISSING,
    ).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "thermal_improvement")
    assert "indoor_humidity" in result.missing_data
    assert "outdoor_humidity" in result.missing_data


def test_de001_recommendation_exposes_state_policy_trace_and_stop_conditions():
    result = evaluate(room(temperature=28.0), outdoor_temperature=18.0).rooms[0]
    assert result.action.value == "open"
    assert result.strategy.value == "sustained"
    assert result.state.value == "actionable"
    assert result.urgency.value == "elevated"
    assert result.observed_window_state is WindowPosition.CLOSED
    assert result.evaluated_at == NOW
    assert result.rule_id == "P8"
    assert result.reason_code == "thermal_improvement"
    assert result.reason_codes[0] == "thermal_improvement"
    assert result.stop_conditions == ("weather_block", "need_resolved", "effect_reversal", "operational_margin")
    assert any(item.need.kind.value == "cooling" and item.outcome.value == "improves"
               for item in result.impacts)


def test_de025_humidity_only_opening_requires_coupled_rh_benefit():
    result = evaluate(room(temperature=20.0, humidity=65.0),
                      outdoor_temperature=5.0, outdoor_humidity=90.0).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "no_established_benefit")
    drying = next(item for item in result.impacts if item.need.kind.value == "drying")
    assert drying.effect.quantity == "humidity_ratio_kg_kg"
    assert drying.outcome.value == "improves"
    assert any(item.need.kind.value == "drying" and item.effect.quantity == "relative_humidity_percent"
               and item.outcome.value == "worsens" for item in result.impacts)


def test_de033_interval_inside_inclusive_neutral_deadband_is_not_an_opening_benefit():
    result = evaluate(
        room(temperature=28.0, temperature_uncertainty=NumericRange(27.8, 28.2)),
        outdoor_temperature=27.9,
    ).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "no_established_benefit")
    cooling = next(item for item in result.impacts if item.need.kind.value == "cooling")
    assert cooling.outcome.value == "neutral"


def test_verified_hazard_close_survives_stale_indoor_temperature():
    result = evaluate(
        room(temperature=28.0, temperature_status=DataStatus.STALE, contact=WindowPosition.OPEN),
        safety=SafetyEvidence(wind_speed_m_s=obs(8.0, "m/s")),
    ).rooms[0]
    assert (result.action.value, result.reason_code, result.urgency.value) == (
        "close", "protective_weather", "protective"
    )


def test_verified_hazard_produces_conditional_close_when_contact_is_unknown_and_temperature_missing():
    result = evaluate(
        room(temperature=28.0, temperature_status=DataStatus.STALE, contact=WindowPosition.UNKNOWN),
        safety=SafetyEvidence(wind_speed_m_s=obs(8.0, "m/s")),
    ).rooms[0]
    assert (result.action.value, result.reason_code, result.urgency.value) == (
        "close", "protective_weather", "protective"
    )
    assert result.observed_window_state is WindowPosition.UNKNOWN


def test_de022_moderate_co2_does_not_use_high_co2_priority():
    result = evaluate(room(temperature=22.0, co2=1000.0),
                      outdoor_temperature=22.0, outdoor_co2=450.0).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "co2_improvement")


def test_de023_lower_operational_limit_blocks_adverse_exchange_inclusively():
    result = evaluate(room(temperature=18.0), outdoor_temperature=10.0).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "operational_limit")
    assert any(item.code == "indoor_operating_limit" and item.state.value == "blocked"
               for item in result.constraints)


def test_de035_high_co2_can_select_bounded_strategy_with_required_margins():
    result = evaluate(room(temperature=22.0, humidity=50.0, co2=1600.0),
                      outdoor_temperature=5.0, outdoor_humidity=50.0,
                      outdoor_co2=450.0).rooms[0]
    assert (result.action.value, result.reason_code, result.strategy.value) == (
        "ventilate", "high_co2_bounded", "bounded"
    )
    assert result.stop_conditions == (
        "weather_block", "need_resolved", "effect_reversal", "comfort_margin",
        "operational_margin", "session_time_limit",
    )


def test_high_thermal_priority_can_tolerate_a_monitored_moderate_humidity_conflict():
    result = evaluate(room(temperature=27.0, humidity=65.0),
                      outdoor_temperature=15.0, outdoor_humidity=90.0).rooms[0]
    assert (result.action.value, result.reason_code, result.strategy.value) == (
        "ventilate", "bounded_tradeoff", "bounded"
    )
    assert {item.outcome.value for item in result.impacts if item.need.severity.value == "moderate"} >= {
        "worsens"
    }


def test_de036_forecast_precipitation_threshold_is_inclusive():
    safety = SafetyEvidence(
        forecast_condition=obs("clear", "condition"),
        forecast_valid_at=NOW.replace(minute=10),
        forecast_precipitation_percent=obs(60.0, "%"),
    )
    base = make_policy("room")
    safety_policy = replace(base.safety, forecast_horizon=timedelta(minutes=10),
                            forecast_precipitation_limit_percent=60.0)
    config = replace(base, safety=safety_policy)
    result = evaluate(room(temperature=28.0), outdoor_temperature=18.0,
                      safety=safety, policy=config).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "forecast_precipitation")


def test_de037_unconfigured_forecast_probability_does_not_inherit_a_threshold():
    safety = SafetyEvidence(
        forecast_condition=obs("clear", "condition"),
        forecast_valid_at=NOW.replace(minute=10),
        forecast_precipitation_percent=obs(80.0, "%"),
    )
    base = make_policy("room")
    config = replace(base, safety=replace(base.safety,
                                         forecast_horizon=timedelta(minutes=10)))
    result = evaluate(room(temperature=28.0), outdoor_temperature=18.0,
                      safety=safety, policy=config).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "thermal_improvement")
    assert any(item.code == "forecast_precipitation" and item.state.value == "not_configured"
               for item in result.constraints)


def test_de027_safe_short_forecast_and_adverse_long_forecast_choose_bounded_strategy():
    safety = SafetyEvidence(forecast_points=(
        ForecastPoint(NOW + timedelta(minutes=10), obs("clear", "condition")),
        ForecastPoint(NOW + timedelta(minutes=30), obs("rainy", "condition")),
    ))
    result = evaluate(room(temperature=28.0), outdoor_temperature=18.0,
                      safety=safety).rooms[0]
    assert (result.action.value, result.reason_code, result.strategy.value) == (
        "ventilate", "forecast_limited", "bounded"
    )
    assert next(item for item in result.constraints if item.code == "forecast_short").state.value == "clear"
    assert next(item for item in result.constraints if item.code == "forecast_long").state.value == "blocked"


def test_de007_high_co2_does_not_override_reached_operational_margin():
    result = evaluate(room(temperature=19.0, co2=1600.0),
                      outdoor_temperature=5.0, outdoor_co2=450.0).rooms[0]
    assert (result.action.value, result.reason_code) == (
        "none", "conflict_or_operational_margin"
    )
    assert any(item.kind.value == "co2_dilution" and item.severity.value == "high"
               for item in result.needs)


def test_de010_unknown_contact_does_not_become_an_opening_or_session():
    result = evaluate(room(temperature=28.0, contact=WindowPosition.UNKNOWN),
                      outdoor_temperature=18.0).rooms[0]
    assert (result.action.value, result.reason_code, result.observed_window_state) == (
        "none", "contact_unknown", WindowPosition.UNKNOWN
    )


def test_de019_unconfigured_contact_allows_only_conditional_open_advice():
    value = room(temperature=28.0)
    value = replace(value, window_position=Observation(
        None, "window", DataStatus.NOT_CONFIGURED, NOW, "acceptance-oracle"
    ))
    result = evaluate(value, outdoor_temperature=18.0).rooms[0]
    assert (result.action.value, result.reason_code, result.observed_window_state) == (
        "open", "unverified_window_state", WindowPosition.NOT_CONFIGURED
    )
    assert not hasattr(result, "opened_at")


def test_de013_uncertain_humidity_ratio_is_neutral_and_coupled_direction_unknown():
    value = room(temperature=20.0, humidity=65.0)
    indoor_humidity = replace(obs(65.0, "%"), uncertainty=NumericRange(64.0, 66.0))
    value = replace(value, environment=replace(value.environment,
                                               humidity_percent=indoor_humidity))
    result = evaluate(value, outdoor_temperature=20.0,
                      outdoor_humidity=65.0,
                      outdoor_humidity_uncertainty=NumericRange(64.0, 66.0)).rooms[0]
    # The equal nominal observations are independently uncertain; the effect
    # must not claim a direction from their nominal values.
    drying = next(item for item in result.impacts
                  if item.need.kind.value == "drying"
                  and item.effect.quantity == "humidity_ratio_kg_kg")
    assert drying.outcome.value == "neutral"
    coupled = next(item for item in result.impacts
                   if item.need.kind.value == "drying"
                   and item.effect.quantity == "relative_humidity_percent")
    assert coupled.outcome.value == "unknown"
    assert (result.action.value, result.reason_code) == ("none", "no_established_benefit")


def test_de020_missing_required_forecast_coverage_is_unknown_not_clear():
    base = make_policy("room")
    config = replace(base, safety=replace(
        base.safety, forecast_horizon=timedelta(minutes=10),
        required_sources=("forecast",),
    ))
    result = evaluate(room(temperature=28.0), outdoor_temperature=18.0,
                      safety=SafetyEvidence(), policy=config).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "forecast_uncertain")
    assert next(item for item in result.constraints
                if item.code == "forecast").state.value == "unknown"


def test_de021_wind_hazard_is_inclusive_and_closes_observed_open_window():
    result = evaluate(room(contact=WindowPosition.OPEN),
                      safety=SafetyEvidence(wind_speed_m_s=obs(8.0, "m/s"))).rooms[0]
    assert (result.action.value, result.reason_code, result.urgency.value) == (
        "close", "protective_weather", "protective"
    )


def test_missing_short_forecast_coverage_blocks_new_opening_without_calling_it_a_hazard():
    safety = SafetyEvidence(forecast_points=(
        ForecastPoint(NOW + timedelta(minutes=30), obs("clear", "condition")),
    ))
    result = evaluate(room(temperature=28.0), outdoor_temperature=18.0,
                      safety=safety).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "forecast_uncertain")
    assert next(item for item in result.constraints if item.code == "forecast_short").state.value == "unknown"


def test_configured_co2_uses_labeled_product_default_when_outdoor_sensor_is_absent():
    result = evaluate(room(temperature=22.0, co2=1100.0),
                      outdoor_temperature=22.0, outdoor_co2=None).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "co2_improvement")
    assert "outdoor_co2_assumed_450_ppmv" in result.assumptions
    effect = next(item.effect for item in result.impacts if item.need.kind.value == "co2_dilution")
    assert "estimated_outdoor_co2" in effect.evidence


@pytest.mark.parametrize(
    ("temperature", "expected"),
    [(25.99, "moderate"), (26.0, "high"), (18.0, "high")],
)
def test_thermal_need_severity_inclusive_product_boundaries(temperature, expected):
    policy = make_policy("room").rooms[0]
    needs = assess_needs(room(temperature=temperature), policy)
    kind = "cooling" if temperature > 22.0 else "warming"
    need = next(item for item in needs if item.kind.value == kind)
    assert need.severity.value == expected


def test_uncertainty_interval_straddling_severity_boundary_is_unknown():
    policy = make_policy("room").rooms[0]
    needs = assess_needs(room(temperature=26.0,
                              temperature_uncertainty=NumericRange(25.9, 26.1)), policy)
    cooling = next(item for item in needs if item.kind.value == "cooling")
    assert cooling.severity.value == "unknown"


def test_safety_threshold_interval_straddling_hazard_is_unknown_and_blocks_opening():
    base = make_policy("room")
    safety_policy = replace(base.safety, required_sources=("wind",))
    config = replace(base, safety=safety_policy)
    safety = SafetyEvidence(wind_speed_m_s=obs(
        8.0, "m/s", uncertainty=NumericRange(7.9, 8.1)
    ))
    result = evaluate(room(temperature=28.0), outdoor_temperature=22.0,
                      safety=safety, policy=config).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "insufficient_safety_evidence")
    wind = next(item for item in result.constraints if item.code == "wind")
    assert wind.state.value == "unknown"


def test_unknown_configured_weather_code_is_not_treated_as_clear():
    base = make_policy("room")
    config = replace(base, safety=replace(base.safety, required_sources=("weather",)))
    result = evaluate(room(temperature=28.0), outdoor_temperature=22.0,
                      safety=SafetyEvidence(weather_condition=obs("unmapped-condition", "condition")),
                      policy=config).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "insufficient_safety_evidence")
    assert next(item for item in result.constraints if item.code == "weather").state.value == "unknown"


def test_stale_indoor_temperature_is_rejected_by_configured_freshness_limit():
    stale_room = room(temperature=28.0)
    old_temperature = obs(28.0, "degC")
    old_temperature = replace(old_temperature, observed_at=NOW - timedelta(minutes=16))
    stale_room = replace(stale_room,
                         environment=replace(stale_room.environment, temperature_c=old_temperature))
    result = evaluate(stale_room, outdoor_temperature=18.0).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "insufficient_evidence")
    assert "indoor_temperature" in result.missing_data


def test_stale_optional_humidity_does_not_veto_supported_thermal_action():
    stale_room = room(temperature=28.0, humidity=50.0)
    old_humidity = replace(obs(50.0, "%"), observed_at=NOW - timedelta(minutes=16))
    stale_room = replace(stale_room,
                         environment=replace(stale_room.environment, humidity_percent=old_humidity))
    result = evaluate(stale_room, outdoor_temperature=18.0,
                      outdoor_humidity=50.0).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "thermal_improvement")
    assert "indoor_humidity" in result.missing_data


def test_de017_multiroom_hazard_aggregation_is_order_independent_and_preserves_all_closes():
    a = room("a", temperature=22.0, contact=WindowPosition.OPEN)
    b = room("b", temperature=22.0, contact=WindowPosition.OPEN)
    safety = SafetyEvidence(wind_speed_m_s=obs(9.0, "m/s"))
    first = evaluate((a, b), safety=safety)
    reversed_result = evaluate((b, a), safety=safety)
    assert first == reversed_result
    assert [(item.room_id, item.action.value, item.reason_code) for item in first.rooms] == [
        ("a", "close", "protective_weather"),
        ("b", "close", "protective_weather"),
    ]
