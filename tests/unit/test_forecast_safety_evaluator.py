"""Table-driven tests for forecast restrictions and admissible duration."""

from datetime import datetime, timedelta, timezone

import pytest

from ventwise_core import (
    Availability,
    ForecastObservation,
    ForecastSafetyConfiguration,
    SafetyAssessment,
    SafetyPolicyConfiguration,
    SafetyPolicyMode,
    SafetyStatus,
    WindowState,
    evaluate_forecast_safety,
)


NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)
POLICIES = SafetyPolicyConfiguration()
SAFE = SafetyAssessment(SafetyStatus.SAFE)


def _sample(minutes: int, **values) -> ForecastObservation:
    return ForecastObservation(
        valid_at=NOW + timedelta(minutes=minutes),
        observed_at=NOW,
        weather_condition=values.get("condition", "clear"),
        wind_speed_m_s=values.get("wind", 1.0),
        wind_gust_m_s=values.get("gust", 1.0),
        precipitation_probability=values.get("precipitation", 0.0),
    )


def _evaluate(samples, *, config=None, current=SAFE, window=WindowState.CLOSED, policies=POLICIES, required=True):
    return evaluate_forecast_safety(
        samples,
        NOW,
        current,
        window,
        config or ForecastSafetyConfiguration(safety_buffer_minutes=5),
        policies,
        required=required,
    )


@pytest.mark.parametrize(
    ("samples", "expected", "continuous"),
    [
        ((_sample(15),), True, False),
        ((_sample(14),), False, False),
        ((_sample(15, condition="rainy"),), True, False),
        ((_sample(15, precipitation=60),), True, False),
        ((_sample(15, wind=12),), False, False),
        ((_sample(15, gust=15),), False, False),
        ((_sample(15, condition="clear"), _sample(20, condition="thunderstorm")), True, False),
    ],
)
def test_duration_boundary_and_forecast_safety(samples, expected, continuous) -> None:
    result = _evaluate(samples)

    assert bool(result.admissible_durations_minutes) is expected
    assert result.continuous_opening_admissible is continuous
    if samples[-1].valid_at == NOW + timedelta(minutes=20):
        assert "forecast_restriction_after_buffer" in result.reason_codes


def test_current_hard_safety_block_is_not_canceled_by_favorable_forecast() -> None:
    # Construct through the established safety invariant with a known block.
    from ventwise_core import BlockingCondition

    current = SafetyAssessment(
        status=SafetyStatus.UNSAFE,
        blocking_conditions=(BlockingCondition("current_wind"),),
        reason_codes=("current_wind",),
    )
    result = _evaluate((_sample(15),), current=current)

    assert not result.admissible_durations_minutes
    assert not result.continuous_opening_admissible
    assert "current_safety_precedence" in result.reason_codes


def test_current_unknown_safety_is_not_canceled_by_favorable_forecast() -> None:
    from ventwise_core import DecisionInputField, InputQuality

    current = SafetyAssessment(
        status=SafetyStatus.UNKNOWN,
        unresolved_inputs=(
            InputQuality(DecisionInputField.OUTDOOR_WIND_SPEED, Availability.MISSING),
        ),
    )
    result = _evaluate((_sample(15),), current=current)

    assert not result.admissible_durations_minutes
    assert "current_safety_unknown" in result.reason_codes


def test_open_window_requires_closure_before_forecast_restriction() -> None:
    result = _evaluate((_sample(15, wind=12),), window=WindowState.OPEN)

    assert result.close_required
    assert result.next_restriction.valid_at == NOW + timedelta(minutes=15)


def test_restriction_inside_buffer_excludes_duration_after_requested_end() -> None:
    result = _evaluate((_sample(14, wind=12),))

    assert not result.admissible_durations_minutes
    assert "forecast_restriction_within_buffer" in result.reason_codes


def test_continuous_opening_requires_complete_two_hour_forecast_coverage() -> None:
    result = _evaluate(
        (_sample(60), _sample(120)),
        config=ForecastSafetyConfiguration(safety_buffer_minutes=110),
    )

    assert result.continuous_opening_admissible


def test_buffer_is_required_and_freshness_is_enforced() -> None:
    unconfigured = _evaluate((_sample(15),), config=ForecastSafetyConfiguration())
    stale_sample = ForecastObservation(
        valid_at=NOW + timedelta(minutes=15),
        observed_at=NOW - timedelta(minutes=16),
    )
    stale = _evaluate((stale_sample,))

    assert "safety_buffer_not_configured" in unconfigured.reason_codes
    assert "forecast_stale" in stale.reason_codes
    assert not stale.admissible_durations_minutes


def test_invalid_forecast_value_and_missing_interval_fail_closed() -> None:
    import math

    invalid = _evaluate((_sample(15, wind=math.nan),))
    gap = _evaluate((_sample(60), _sample(120)))

    assert "forecast_sample_invalid" in invalid.reason_codes
    assert not invalid.admissible_durations_minutes
    assert "forecast_coverage_incomplete" in gap.reason_codes
    assert not gap.continuous_opening_admissible


def test_requested_duration_is_taken_from_configuration() -> None:
    result = _evaluate(
        (_sample(25),),
        config=ForecastSafetyConfiguration(
            ventilation_duration_minutes=20,
            safety_buffer_minutes=5,
        ),
    )

    assert result.admissible_durations_minutes == (20,)


def test_missing_optional_forecast_is_reported_without_claiming_safety() -> None:
    result = _evaluate(None, required=False)

    assert "optional_forecast_unavailable" in result.reason_codes
    assert result.input_quality[0].availability is Availability.UNCONFIGURED
    assert not result.admissible_durations_minutes


def test_multiple_forecast_restrictions_keep_all_reasons() -> None:
    result = _evaluate((_sample(15, condition="thunderstorm", wind=12, gust=15),))

    assert result.next_restriction.reason_codes == (
        "forecast_severe_weather",
        "forecast_wind",
        "forecast_gust",
    )


def test_precipitation_probability_boundary_uses_configured_safety_mode() -> None:
    policies = SafetyPolicyConfiguration(rain_snow=SafetyPolicyMode.BLOCKING)
    result = _evaluate((_sample(15, precipitation=60),), policies=policies)

    assert result.next_restriction.reason_codes == ("forecast_precipitation_probability",)


def test_advisory_policy_does_not_create_a_forecast_restriction() -> None:
    policies = SafetyPolicyConfiguration(
        severe_weather=SafetyPolicyMode.DISABLED,
        rain_snow=SafetyPolicyMode.ADVISORY,
        wind=SafetyPolicyMode.DISABLED,
        gust=SafetyPolicyMode.DISABLED,
    )
    result = _evaluate((_sample(15, condition="rainy"),), policies=policies)

    assert result.next_restriction is None
    assert "forecast_precipitation_condition_advisory" in result.reason_codes
