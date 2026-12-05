"""Deterministic forecast safety and duration admissibility rules."""

from __future__ import annotations

from datetime import datetime, timedelta
from math import isfinite

from ..domain.decision_contracts import Availability, ForecastObservation
from ..domain.rule_contracts import (
    ForecastRestriction,
    ForecastSafetyAssessment,
    ForecastSafetyConfiguration,
    InputQuality,
    SafetyAssessment,
    SafetyPolicyConfiguration,
    SafetyPolicyMode,
    SafetyStatus,
    WindowState,
)


_SEVERE_TOKENS = ("thunder", "lightning", "storm", "hail", "tornado", "hurricane", "blizzard")
_PRECIPITATION_TOKENS = ("rain", "pouring", "snow", "sleet")


def evaluate_forecast_safety(
    forecasts: tuple[ForecastObservation, ...] | None,
    evaluated_at: datetime,
    current_safety: SafetyAssessment,
    window_state: WindowState,
    config: ForecastSafetyConfiguration,
    policies: SafetyPolicyConfiguration,
    *,
    required: bool = True,
) -> ForecastSafetyAssessment:
    """Evaluate forecast restrictions without resolving a recommendation.

    Forecast samples are evaluated only at their declared valid times. The
    evaluator does not interpolate, extrapolate, or treat absent sample times
    as safe. The current safety result always takes precedence over forecast
    improvement.
    """

    _aware(evaluated_at, "evaluated_at")
    if not isinstance(current_safety, SafetyAssessment):
        raise ValueError("current_safety must be a SafetyAssessment")
    if not isinstance(window_state, WindowState):
        raise ValueError("window_state must be a WindowState")
    if not isinstance(config, ForecastSafetyConfiguration):
        raise ValueError("config must be ForecastSafetyConfiguration")
    if not isinstance(policies, SafetyPolicyConfiguration):
        raise ValueError("policies must be SafetyPolicyConfiguration")

    quality: list[InputQuality] = []
    reasons: list[str] = []
    if config.safety_buffer_minutes is None:
        quality.append(InputQuality(_forecast_field(), Availability.UNCONFIGURED, "safety_buffer_not_configured"))
        reasons.append("safety_buffer_not_configured")
        reasons.extend(_current_safety_reasons(current_safety))
        return _result(
            False,
            (),
            None,
            window_state is WindowState.OPEN and current_safety.status is SafetyStatus.UNSAFE,
            current_safety,
            quality,
            reasons,
        )

    if forecasts is None:
        availability = Availability.MISSING if required else Availability.UNCONFIGURED
        code = "forecast_missing" if required else "optional_forecast_unavailable"
        quality.append(InputQuality(_forecast_field(), availability, code))
        reasons.append(code)
        reasons.extend(_current_safety_reasons(current_safety))
        return _result(
            False,
            (),
            None,
            window_state is WindowState.OPEN and current_safety.status is SafetyStatus.UNSAFE,
            current_safety,
            quality,
            reasons,
        )

    horizon_minutes = config.ventilation_duration_minutes + config.safety_buffer_minutes
    horizon = evaluated_at + timedelta(minutes=horizon_minutes)
    usable: list[ForecastObservation] = []
    invalid_count = 0
    stale_count = 0
    for sample in forecasts:
        if not isinstance(sample, ForecastObservation) or sample.valid_at is None or sample.observed_at is None:
            invalid_count += 1
            continue
        try:
            valid_at = _coerce_datetime(sample.valid_at, evaluated_at)
            observed_at = _coerce_datetime(sample.observed_at, evaluated_at)
        except ValueError:
            invalid_count += 1
            continue
        age = evaluated_at - observed_at
        if age < timedelta(0) or age > config.forecast_freshness:
            stale_count += 1
            continue
        if valid_at <= evaluated_at:
            invalid_count += 1
            continue
        if not _valid_sample_values(sample):
            invalid_count += 1
            continue
        usable.append(sample)

    usable.sort(key=lambda item: _coerce_datetime(item.valid_at, evaluated_at))
    if invalid_count:
        quality.append(InputQuality(_forecast_field(), Availability.INVALID, "forecast_sample_invalid"))
        reasons.append("forecast_sample_invalid")
    if stale_count:
        quality.append(InputQuality(_forecast_field(), Availability.STALE, "forecast_stale"))
        reasons.append("forecast_stale")

    if not usable:
        if not reasons:
            reasons.append("forecast_missing")
            quality.append(InputQuality(_forecast_field(), Availability.MISSING, "forecast_missing"))
        reasons.extend(_current_safety_reasons(current_safety))
        close = window_state is WindowState.OPEN and current_safety.status is SafetyStatus.UNSAFE
        return _result(False, (), None, close, current_safety, quality, reasons)

    quality.append(InputQuality(_forecast_field(), Availability.AVAILABLE))
    active_policies = (policies.severe_weather, policies.rain_snow, policies.wind, policies.gust)
    safety_evidence_required = any(mode is SafetyPolicyMode.BLOCKING for mode in active_policies)
    restrictions = tuple(
        restriction
        for sample in usable
        if (restriction := _sample_restriction(sample, policies, config)) is not None
    )
    for sample in usable:
        reasons.extend(_sample_advisories(sample, policies, config))
    data_quality_failed = bool(invalid_count or stale_count)
    next_restriction = restrictions[0] if restrictions else None
    restriction_within_horizon = next(
        (item for item in restrictions if item.valid_at <= horizon), None
    )
    if restrictions:
        reasons.extend(next_restriction.reason_codes)
        if restriction_within_horizon is not None:
            duration_end = evaluated_at + timedelta(minutes=config.ventilation_duration_minutes)
            if restriction_within_horizon.valid_at > duration_end:
                reasons.append("forecast_restriction_within_buffer")
            else:
                reasons.append("forecast_restriction_before_duration_end")
        else:
            reasons.append("forecast_restriction_after_buffer")

    # Forecasts are point-valid values. Only durations whose end has a sample
    # at or beyond it, with no uncovered sample gap, are considered covered.
    # This intentionally makes coarse hourly data insufficient for a short
    # interval unless the provider supplies an in-interval valid time.
    duration_covered = _covered_through(
        usable, evaluated_at, horizon, config.maximum_sample_gap
    )
    continuous_horizon = evaluated_at + config.forecast_lookahead
    continuous_coverage = _covered_through(
        usable, evaluated_at, continuous_horizon, config.maximum_sample_gap
    )
    if not duration_covered:
        if "forecast_coverage_incomplete" not in reasons:
            reasons.append("forecast_coverage_incomplete")
        quality.append(InputQuality(_forecast_field(), Availability.MISSING, "forecast_coverage_incomplete"))

    current_block = current_safety.status is SafetyStatus.UNSAFE
    current_unknown = current_safety.status is SafetyStatus.UNKNOWN
    admissible = (
        (config.ventilation_duration_minutes,)
        if duration_covered and restriction_within_horizon is None and not data_quality_failed and not current_block and not current_unknown
        else ()
    )
    continuous = bool(
        duration_covered
        and continuous_coverage
        and not any(item.valid_at <= continuous_horizon for item in restrictions)
        and not current_block
        and not data_quality_failed
        and not current_unknown
    )
    if not continuous_coverage:
        reasons.append("continuous_forecast_coverage_incomplete")
    if current_block:
        reasons.extend(_current_safety_reasons(current_safety))
    elif current_unknown:
        reasons.extend(_current_safety_reasons(current_safety))
    close_required = window_state is WindowState.OPEN and (
        current_safety.status is SafetyStatus.UNSAFE or next_restriction is not None
    )
    if close_required:
        reasons.append("open_window_requires_closure")
    if not safety_evidence_required:
        reasons.append("forecast_safety_policies_disabled")
    return _result(continuous, admissible, next_restriction, close_required,
                   current_safety, quality, reasons)


def _sample_restriction(
    sample: ForecastObservation,
    policies: SafetyPolicyConfiguration,
    config: ForecastSafetyConfiguration,
) -> ForecastRestriction | None:
    condition = (sample.weather_condition or "").lower()
    codes: list[str] = []
    if policies.severe_weather is SafetyPolicyMode.BLOCKING and any(token in condition for token in _SEVERE_TOKENS):
        codes.append("forecast_severe_weather")
    if policies.rain_snow is SafetyPolicyMode.BLOCKING:
        if any(token in condition for token in _PRECIPITATION_TOKENS):
            codes.append("forecast_precipitation_condition")
        if sample.precipitation_probability is not None and sample.precipitation_probability >= config.precipitation_block_percent:
            codes.append("forecast_precipitation_probability")
    if policies.wind is SafetyPolicyMode.BLOCKING and sample.wind_speed_m_s is not None and sample.wind_speed_m_s >= 12.0:
        codes.append("forecast_wind")
    if policies.gust is SafetyPolicyMode.BLOCKING and sample.wind_gust_m_s is not None and sample.wind_gust_m_s >= 15.0:
        codes.append("forecast_gust")
    if not codes:
        return None
    return ForecastRestriction(_coerce_datetime(sample.valid_at, sample.observed_at), tuple(codes))


def _sample_advisories(sample, policies, config):
    condition = (sample.weather_condition or "").lower()
    codes = []
    if policies.severe_weather is SafetyPolicyMode.ADVISORY and any(token in condition for token in _SEVERE_TOKENS):
        codes.append("forecast_severe_weather_advisory")
    if policies.rain_snow is SafetyPolicyMode.ADVISORY:
        if any(token in condition for token in _PRECIPITATION_TOKENS):
            codes.append("forecast_precipitation_condition_advisory")
        if sample.precipitation_probability is not None and sample.precipitation_probability >= config.precipitation_block_percent:
            codes.append("forecast_precipitation_probability_advisory")
    if policies.wind is SafetyPolicyMode.ADVISORY and sample.wind_speed_m_s is not None and sample.wind_speed_m_s >= 12.0:
        codes.append("forecast_wind_advisory")
    if policies.gust is SafetyPolicyMode.ADVISORY and sample.wind_gust_m_s is not None and sample.wind_gust_m_s >= 15.0:
        codes.append("forecast_gust_advisory")
    return codes


def _valid_sample_values(sample: ForecastObservation) -> bool:
    for value, minimum, maximum in (
        (sample.temperature_c, -90.0, 70.0),
        (sample.humidity_percent, 0.0, 100.0),
        (sample.wind_speed_m_s, 0.0, 150.0),
        (sample.wind_gust_m_s, 0.0, 150.0),
        (sample.precipitation_probability, 0.0, 100.0),
    ):
        if value is not None and (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(float(value))
            or not minimum <= value <= maximum
        ):
            return False
    return sample.weather_condition is None or isinstance(sample.weather_condition, str)


def _covered_through(
    samples: list[ForecastObservation],
    start: datetime,
    end: datetime,
    maximum_sample_gap: timedelta,
) -> bool:
    relevant = [item for item in samples if _coerce_datetime(item.valid_at, start) <= end]
    if not relevant:
        return False
    # There must be a declared sample at the requested boundary. A later
    # sample cannot be interpolated backwards to imply coverage.
    if _coerce_datetime(relevant[-1].valid_at, start) != end:
        return False
    times = [_coerce_datetime(item.valid_at, start) for item in relevant]
    return times[0] - start <= maximum_sample_gap and all(
        later - earlier <= maximum_sample_gap
        for earlier, later in zip(times, times[1:])
    )


def _result(continuous, durations, restriction, close, current, quality, reasons):
    unique_reasons = tuple(dict.fromkeys(reasons)) or ("forecast_safety_evaluated",)
    return ForecastSafetyAssessment(
        continuous_opening_admissible=continuous,
        admissible_durations_minutes=tuple(durations),
        next_restriction=restriction,
        close_required=close,
        current_safety=current,
        input_quality=tuple(quality),
        reason_codes=unique_reasons,
    )


def _current_safety_reasons(current: SafetyAssessment) -> tuple[str, ...]:
    if current.status is SafetyStatus.UNSAFE:
        return (*current.reason_codes, "current_safety_precedence")
    if current.status is SafetyStatus.UNKNOWN:
        return ("current_safety_unknown",)
    return ()


def _forecast_field():
    from ..domain.rule_contracts import DecisionInputField

    return DecisionInputField.FORECAST_VALID_AT


def _aware(value: datetime, label: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{label} must be timezone-aware")


def _coerce_datetime(value: datetime, reference: datetime) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("forecast timestamps must be timezone-aware")
    return value.astimezone(reference.tzinfo)
