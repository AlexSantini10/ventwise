"""Phase 1 static acceptance expectations, fixed before the rule engine exists.

Scenario identifiers and outcomes come from validation-scenarios.md. Numeric
boundaries here are explicit test configuration, not universal thresholds.
"""

from datetime import datetime, timedelta, timezone
from dataclasses import replace

import pytest

from ventwise_core.domain.physical_contracts import (
    DataStatus, EnvironmentSnapshot, EnvironmentState, NumericRange,
    Observation, RoomConfiguration, RoomState, WindowPosition,
)
from ventwise_core.engine.rule_engine import (
    DecisionEngine, DecisionPolicyConfig, RoomPolicy, SafetyEvidence, SafetyPolicy,
    assess_constraints, assess_needs, DecisionState, Urgency,
)

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def obs(value, unit, status=DataStatus.MEASURED, uncertainty=None):
    return Observation(value, unit, status, NOW, "acceptance", uncertainty=uncertainty)


def room(name, temp, rh=50, co2=None, contact=WindowPosition.CLOSED, *, temp_status=DataStatus.MEASURED,
         temp_uncertainty=None):
    return RoomState(name, EnvironmentState(obs(temp, "degC", temp_status, temp_uncertainty),
                                          obs(rh, "%") if rh is not None else None,
                                          co2_ppm=obs(co2, "ppmv") if co2 is not None else None),
                     obs(contact, "window") if contact is not None else None)


def policy(*names, bounded=True, co2_enabled=False):
    return DecisionPolicyConfig(tuple(RoomPolicy(RoomConfiguration(name, target_temperature_c=22,
                                                                  target_humidity_percent=50,
                                                                  co2_limit_ppm=1000 if co2_enabled else None),
                                                 temperature_band_c=2,
                                                 severe_temperature_delta_c=4,
                                                 humidity_band_percent=10,
                                                 severe_humidity_delta_percent=25,
                                                 co2_severe_ppm=1600,
                                                 allow_bounded=bounded,
                                                 humidity_lower_comfort_percent=35,
                                                 humidity_upper_comfort_percent=60,
                                                 humidity_low_high_entry_percent=25,
                                                 humidity_high_high_entry_percent=70)
                                      for name in names),
                                SafetyPolicy(wind_limit_m_s=12, gust_limit_m_s=15,
                                             precipitation_limit_percent=60))


def evaluate(indoor, outside_temp=22, outside_rh=50, *, safety=None, outside_co2=None,
             outside_temp_status=DataStatus.MEASURED, config=None):
    rooms = indoor if isinstance(indoor, tuple) else (indoor,)
    snapshot = EnvironmentSnapshot(NOW, rooms,
                                   EnvironmentState(obs(outside_temp, "degC", outside_temp_status),
                                                    obs(outside_rh, "%") if outside_rh is not None else None,
                                                    co2_ppm=obs(outside_co2, "ppmv") if outside_co2 is not None else None))
    return DecisionEngine(config or policy(*(r.room_id for r in rooms),
                                          co2_enabled=any(r.environment.co2_ppm is not None for r in rooms))).evaluate(
        snapshot, safety or SafetyEvidence())


@pytest.mark.parametrize("scenario,indoor,outdoor,action,reason", [
    ("DE-001", 26, 22, "open", "thermal_improvement"),
    ("DE-002", 18, 22, "open", "thermal_improvement"),
    ("DE-003", 22, 27, "none", "no_need"),
    ("DE-004", 27, 15, "ventilate", "bounded_thermal"),
])
def test_static_thermal_scenarios(scenario, indoor, outdoor, action, reason):
    result = evaluate(room("a", indoor), outdoor).rooms[0]
    assert (result.action.value, result.reason_code) == (action, reason), scenario
    assert result.rule_id


def test_de005_drying_uses_water_content_not_relative_humidity():
    result = evaluate(room("a", 20, rh=65), 20, 35).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "moisture_improvement")
    assert any(effect.need.kind.value == "drying" and effect.outcome.value == "improves"
               for effect in result.impacts)


def test_de006_outdoor_air_worsens_dry_room():
    result = evaluate(room("a", 22, rh=30), 12, 55).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "no_established_benefit")


def test_de007_co2_thermal_conflict_is_not_decided_by_positive_effect_count():
    result = evaluate(room("a", 19, co2=1600), 5, outside_co2=450).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "conflict_or_operational_margin")
    assert {e.outcome.value for e in result.impacts} >= {"improves", "worsens"}


@pytest.mark.parametrize("scenario,contact,expected", [
    ("DE-008", WindowPosition.OPEN, ("close", "protective_weather")),
    ("DE-009", WindowPosition.CLOSED, ("none", "already_closed")),
])
def test_verified_weather_block_precedes_needs(scenario, contact, expected):
    result = evaluate(room("a", 26, co2=1400, contact=contact), safety=SafetyEvidence(
        weather_condition=obs("thunderstorm", "condition"))).rooms[0]
    assert (result.action.value, result.reason_code) == expected, scenario
    assert any(c.state.value == "blocked" for c in result.constraints)


def test_de010_unknown_configured_contact_blocks_opening():
    result = evaluate(room("a", 26, contact=WindowPosition.UNKNOWN), 22).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "contact_unknown")


def test_de011_weather_close_survives_stale_outdoor_temperature():
    result = evaluate(room("a", 26, contact=WindowPosition.OPEN), 22,
                      outside_temp_status=DataStatus.STALE,
                      safety=SafetyEvidence(weather_condition=obs("thunderstorm", "condition"))).rooms[0]
    assert (result.action.value, result.reason_code) == ("close", "protective_weather")


def test_de012_stale_essential_temperature_is_not_zero():
    result = evaluate(room("a", 26, temp_status=DataStatus.STALE), 22).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "insufficient_evidence")


def test_de013_uncertain_moisture_gradient_does_not_trigger_open():
    # Temperature is at target; only humidity is outside its configured band.
    indoor = room("a", 22, rh=75, temp_uncertainty=NumericRange(20, 24))
    result = evaluate(indoor, 22, 75).rooms[0]
    assert result.action.value == "none"


def test_de017_all_rooms_remain_visible_under_shared_hazard():
    result = evaluate((room("a", 26, contact=WindowPosition.OPEN), room("b", 26)), 22,
                      safety=SafetyEvidence(weather_condition=obs("thunderstorm", "condition")))
    assert [(r.room_id, r.action.value) for r in result.rooms] == [("a", "close"), ("b", "none")]
    assert result.headline_room_id == "a"


def test_de018_notification_flags_are_outside_environmental_policy():
    assert evaluate(room("a", 26), 22).rooms[0].action.value == "open"


def test_de019_contactless_open_is_explicitly_unverified():
    result = evaluate(room("a", 26, contact=None), 22).rooms[0]
    assert (result.action.value, result.reason_code) == ("open", "unverified_window_state")
    assert "window_state_unverified" in result.assumptions


def test_multiroom_result_is_deterministic_under_input_permutation():
    a, b = room("a", 26), room("b", 26)
    first = evaluate((a, b), 22)
    second = evaluate((b, a), 22)
    assert first == second


def test_needs_are_independent_of_outdoor_state():
    indoor = room("a", 25.9, rh=76, co2=1700)
    needs = assess_needs(indoor, policy("a", co2_enabled=True).rooms[0])
    assert {n.kind.value for n in needs if n.severity.value == "high"} == {
        "drying", "co2_dilution"
    }
    assert any(n.kind.value == "cooling" and n.severity.value == "moderate" for n in needs)


@pytest.mark.parametrize("field,value,unit,code", [
    ("wind_speed_m_s", 12, "m/s", "wind"),
    ("wind_gust_m_s", 15, "m/s", "gust"),
    ("precipitation_percent", 60, "%", "precipitation"),
])
def test_verified_hazards_at_configured_boundary_require_close(field, value, unit, code):
    safety = SafetyEvidence(**{field: obs(value, unit)})
    result = evaluate(room("a", 26, contact=WindowPosition.OPEN), safety=safety).rooms[0]
    assert (result.action.value, result.urgency, result.rule_id) == ("close", Urgency.PROTECTIVE, "P1")
    assert any(c.code == code and c.state.value == "blocked" and c.effect.value == "require_close"
               for c in result.constraints)


def test_required_unknown_safety_blocks_opening_but_optional_absence_does_not():
    base = policy("a")
    required = DecisionPolicyConfig(base.rooms, SafetyPolicy(12, 15, 60, required_sources=("wind",)))
    result = evaluate(room("a", 26), config=required).rooms[0]
    assert (result.action.value, result.reason_code) == ("none", "insufficient_safety_evidence")
    assert any(c.code == "wind" and c.state.value == "unknown" for c in result.constraints)
    assert evaluate(room("a", 26)).rooms[0].action.value == "open"


def test_valid_forecast_hazard_blocks_and_stale_forecast_does_not():
    base = policy("a")
    configured = DecisionPolicyConfig(base.rooms, SafetyPolicy(12, 15, 60,
                                                              forecast_horizon=timedelta(hours=1)))
    valid = SafetyEvidence(forecast_condition=obs("thunderstorm", "condition"),
                           forecast_valid_at=NOW + timedelta(minutes=30))
    stale = SafetyEvidence(forecast_condition=obs("thunderstorm", "condition", DataStatus.STALE),
                           forecast_valid_at=NOW + timedelta(minutes=30))
    forecast_result = evaluate(room("a", 26, contact=WindowPosition.OPEN), config=configured,
                               safety=valid).rooms[0]
    assert forecast_result.action.value == "none"
    assert any(item.code == "forecast" and item.state.value == "blocked"
               for item in forecast_result.constraints)
    assert evaluate(room("a", 26), config=configured, safety=stale).rooms[0].action.value == "open"


def test_missing_optional_humidity_does_not_cancel_thermal_benefit():
    result = evaluate(room("a", 26, rh=None), 22, outside_rh=None).rooms[0]
    assert result.action.value == "open"
    assert "indoor_humidity" in result.missing_data


def test_bad_unit_raises_instead_of_returning_none():
    with pytest.raises(ValueError):
        assess_constraints(SafetyEvidence(wind_speed_m_s=obs(20, "km/h")), policy("a").safety, NOW)
    with pytest.raises(ValueError):
        evaluate(RoomState("a", EnvironmentState(obs(26, "F"))), 22)


def test_configured_operating_limit_blocks_open_without_forcing_protective_close():
    base = policy("a")
    bounded = replace(base.rooms[0], outdoor_temperature_min_c=18,
                      outdoor_temperature_max_c=30)
    config = DecisionPolicyConfig((bounded,), base.safety)
    result = evaluate(room("a", 26, contact=WindowPosition.OPEN), 16, config=config).rooms[0]
    assert (result.action.value, result.reason_code, result.urgency) == (
        "none", "operating_or_safety_limit", Urgency.ROUTINE
    )
    assert any(c.code == "outdoor_operating_temperature" and
               c.effect.value == "block_opening" for c in result.constraints)


def test_de016_uncertain_need_does_not_oscillate_into_action():
    indoor = room("a", 26, temp_uncertainty=NumericRange(25.8, 26.2))
    result = evaluate(indoor, 20).rooms[0]
    assert (result.action.value, result.reason_code, result.state) == (
        "none", "no_established_benefit", DecisionState.UNCERTAIN
    )


def test_severe_need_gets_categorical_urgency_without_score():
    result = evaluate(room("a", 29), 22).rooms[0]
    assert result.action.value == "open"
    assert result.urgency is Urgency.ELEVATED
    assert not hasattr(result, "score")


def test_known_open_window_closes_on_verified_worsening_without_active_need():
    result = evaluate(room("a", 22, contact=WindowPosition.OPEN), 30).rooms[0]
    assert (result.action.value, result.reason_code, result.rule_id) == (
        "close", "adverse_condition", "P6"
    )
