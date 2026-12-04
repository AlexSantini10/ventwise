"""Standalone, deterministic current-state decision engine for the pure core."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import Enum
from math import isfinite

from ..calculations.physical_effects import (
    assess_goal, co2_contribution, coupled_relative_humidity_contribution,
    moisture_contribution, pressure_basis,
    thermal_contribution,
)
from ..domain.physical_contracts import (
    Constraint, ConstraintEffect, ConstraintState, DataStatus, EffectDirection,
    EnvironmentSnapshot, EnvironmentalNeed, GoalAssessment, GoalEffect,
    NeedKind, NeedSeverity, NumericRange, Observation, RecommendationKind, RoomConfiguration,
    PressureReference, RoomState, VentilationStrategy, WindowPosition, PhysicalEffect,
)


class DecisionState(str, Enum):
    ACTIONABLE = "actionable"
    SATISFIED = "satisfied"
    BLOCKED = "blocked"
    UNCERTAIN = "uncertain"
    CONFLICT = "conflict"
    ALREADY_IN_STATE = "already_in_state"


class Urgency(str, Enum):
    ROUTINE = "routine"
    ELEVATED = "elevated"
    PROTECTIVE = "protective"


@dataclass(frozen=True, slots=True)
class RoomPolicy:
    room: RoomConfiguration
    temperature_band_c: float = 2.0
    severe_temperature_delta_c: float = 4.0
    humidity_band_percent: float = 10.0
    severe_humidity_delta_percent: float = 25.0
    co2_severe_ppm: float = 1500.0
    allow_bounded: bool = False
    outdoor_temperature_min_c: float | None = None
    outdoor_temperature_max_c: float | None = None
    operational_temperature_min_c: float = 18.0
    operational_temperature_max_c: float = 28.0
    comfort_margin_c: float = 0.5
    operational_margin_c: float = 1.0
    humidity_lower_comfort_percent: float | None = None
    humidity_upper_comfort_percent: float | None = None
    humidity_low_high_entry_percent: float | None = None
    humidity_high_high_entry_percent: float | None = None

    def __post_init__(self) -> None:
        for value in (self.temperature_band_c, self.severe_temperature_delta_c,
                      self.humidity_band_percent, self.severe_humidity_delta_percent,
                      self.co2_severe_ppm):
            if not isfinite(value) or value < 0:
                raise ValueError("policy limits must be finite and nonnegative")
        if self.severe_temperature_delta_c <= self.temperature_band_c:
            raise ValueError("severe thermal deviation must exceed comfort band")
        if self.severe_humidity_delta_percent <= self.humidity_band_percent:
            raise ValueError("severe humidity deviation must exceed comfort band")
        if self.room.co2_limit_ppm is not None and self.co2_severe_ppm <= self.room.co2_limit_ppm:
            raise ValueError("severe CO2 limit must exceed ordinary limit")
        if self.outdoor_temperature_min_c is not None and not isfinite(self.outdoor_temperature_min_c):
            raise ValueError("operating temperature minimum must be finite")
        if self.outdoor_temperature_max_c is not None and not isfinite(self.outdoor_temperature_max_c):
            raise ValueError("operating temperature maximum must be finite")
        if (self.outdoor_temperature_min_c is not None and self.outdoor_temperature_max_c is not None and
                self.outdoor_temperature_min_c >= self.outdoor_temperature_max_c):
            raise ValueError("operating temperature bounds must be ordered")
        if (not isfinite(self.operational_temperature_min_c)
                or not isfinite(self.operational_temperature_max_c)
                or self.operational_temperature_min_c >= self.operational_temperature_max_c):
            raise ValueError("indoor operating temperature bounds must be finite and ordered")
        if not isfinite(self.comfort_margin_c) or self.comfort_margin_c < 0:
            raise ValueError("comfort margin must be finite and nonnegative")
        if not isfinite(self.operational_margin_c) or self.operational_margin_c < 0:
            raise ValueError("operational margin must be finite and nonnegative")
        for value in (
            self.humidity_lower_comfort_percent, self.humidity_upper_comfort_percent,
            self.humidity_low_high_entry_percent, self.humidity_high_high_entry_percent,
        ):
            if value is not None and (not isfinite(value) or not 0 <= value <= 100):
                raise ValueError("humidity policy limits must be within [0, 100]")
        if (self.humidity_lower_comfort_percent is not None
                and self.humidity_upper_comfort_percent is not None
                and self.humidity_lower_comfort_percent >= self.humidity_upper_comfort_percent):
            raise ValueError("humidity comfort bounds must be ordered")
        if (self.humidity_low_high_entry_percent is not None
                and self.humidity_lower_comfort_percent is not None
                and self.humidity_low_high_entry_percent >= self.humidity_lower_comfort_percent):
            raise ValueError("low humidity high-entry threshold must be below comfort bound")
        if (self.humidity_high_high_entry_percent is not None
                and self.humidity_upper_comfort_percent is not None
                and self.humidity_high_high_entry_percent <= self.humidity_upper_comfort_percent):
            raise ValueError("high humidity high-entry threshold must exceed comfort bound")
        target_humidity = self.room.target_humidity_percent
        if target_humidity is not None:
            low_comfort = (self.humidity_lower_comfort_percent
                           if self.humidity_lower_comfort_percent is not None
                           else target_humidity - self.humidity_band_percent)
            high_comfort = (self.humidity_upper_comfort_percent
                            if self.humidity_upper_comfort_percent is not None
                            else target_humidity + self.humidity_band_percent)
            low_high = (self.humidity_low_high_entry_percent
                        if self.humidity_low_high_entry_percent is not None
                        else 25.0 if low_comfort == 35.0
                        else target_humidity - self.severe_humidity_delta_percent)
            high_high = (self.humidity_high_high_entry_percent
                         if self.humidity_high_high_entry_percent is not None
                         else 70.0 if high_comfort == 60.0
                         else target_humidity + self.severe_humidity_delta_percent)
            if not (0 <= low_high <= 100 and 0 <= high_high <= 100):
                raise ValueError("humidity high-entry limits must be within [0, 100]")
            if not (low_high < low_comfort < high_comfort < high_high):
                raise ValueError("humidity high-entry limits must bracket the comfort band")


@dataclass(frozen=True, slots=True)
class SafetyPolicy:
    wind_limit_m_s: float = 8.0
    gust_limit_m_s: float = 12.0
    precipitation_limit_percent: float | None = None
    required_sources: tuple[str, ...] = ()
    forecast_horizon: timedelta | None = None
    observation_max_age: timedelta = timedelta(minutes=15)
    forecast_max_age: timedelta = timedelta(minutes=120)
    forecast_precipitation_limit_percent: float | None = None
    short_forecast_lookahead: timedelta = timedelta(minutes=10)
    ordinary_forecast_lookahead: timedelta = timedelta(minutes=30)

    def __post_init__(self) -> None:
        if not isinstance(self.required_sources, tuple):
            raise TypeError("required safety sources must be an immutable tuple")
        if (not (isfinite(self.wind_limit_m_s) and self.wind_limit_m_s > 0
                 and isfinite(self.gust_limit_m_s) and self.gust_limit_m_s > 0)
                or (self.precipitation_limit_percent is not None
                    and (not isfinite(self.precipitation_limit_percent)
                         or not 0 <= self.precipitation_limit_percent <= 100))):
            raise ValueError("invalid safety limits")
        if len(set(self.required_sources)) != len(self.required_sources):
            raise ValueError("duplicate required safety source")
        if not set(self.required_sources) <= {
            "weather", "wind", "gust", "precipitation", "forecast", "forecast_precipitation"
        }:
            raise ValueError("unknown required safety source")
        if "precipitation" in self.required_sources and self.precipitation_limit_percent is None:
            raise ValueError("required precipitation safety source needs an explicit threshold")
        if self.forecast_horizon is not None and self.forecast_horizon <= timedelta(0):
            raise ValueError("forecast horizon must be positive")
        if self.observation_max_age <= timedelta(0) or self.forecast_max_age <= timedelta(0):
            raise ValueError("safety observation freshness limits must be positive")
        if (self.short_forecast_lookahead <= timedelta(0)
                or self.ordinary_forecast_lookahead <= self.short_forecast_lookahead):
            raise ValueError("forecast horizons must be positive and ordered")
        if (self.forecast_precipitation_limit_percent is not None
                and (not isfinite(self.forecast_precipitation_limit_percent)
                     or not 0 <= self.forecast_precipitation_limit_percent <= 100)):
            raise ValueError("forecast precipitation threshold must be within [0, 100]")
        if self.forecast_precipitation_limit_percent is not None and self.forecast_horizon is None:
            raise ValueError("forecast precipitation threshold requires forecast coverage configuration")


@dataclass(frozen=True, slots=True)
class DecisionPolicyConfig:
    rooms: tuple[RoomPolicy, ...]
    safety: SafetyPolicy
    outdoor_co2_assumption_ppm: float | None = 450.0
    temperature_max_age: timedelta = timedelta(minutes=15)
    humidity_max_age: timedelta = timedelta(minutes=15)
    co2_max_age: timedelta = timedelta(minutes=10)
    pressure_max_age: timedelta = timedelta(minutes=15)

    def __post_init__(self) -> None:
        if not isinstance(self.rooms, tuple):
            raise TypeError("room policies must be an immutable tuple")
        ids = [item.room.room_id for item in self.rooms]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate room policy")
        if (self.outdoor_co2_assumption_ppm is not None
                and (not isfinite(self.outdoor_co2_assumption_ppm)
                     or not 0 <= self.outdoor_co2_assumption_ppm <= 1_000_000)):
            raise ValueError("outdoor CO2 assumption must be within physical ppmv bounds")
        if any(value <= timedelta(0) for value in (
            self.temperature_max_age, self.humidity_max_age, self.co2_max_age, self.pressure_max_age
        )):
            raise ValueError("environment observation freshness limits must be positive")


@dataclass(frozen=True, slots=True)
class ForecastPoint:
    valid_at: datetime
    condition: Observation[str] | None = None
    precipitation_percent: Observation[float] | None = None

    def __post_init__(self) -> None:
        if self.valid_at.utcoffset() is None:
            raise ValueError("forecast valid time must be timezone aware")


@dataclass(frozen=True, slots=True)
class SafetyEvidence:
    weather_condition: Observation[str] | None = None
    wind_speed_m_s: Observation[float] | None = None
    wind_gust_m_s: Observation[float] | None = None
    precipitation_percent: Observation[float] | None = None
    forecast_condition: Observation[str] | None = None
    forecast_valid_at: datetime | None = None
    forecast_precipitation_percent: Observation[float] | None = None
    forecast_points: tuple[ForecastPoint, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.forecast_points, tuple):
            raise TypeError("forecast points must be an immutable tuple")
        if len({point.valid_at for point in self.forecast_points}) != len(self.forecast_points):
            raise ValueError("forecast point valid times must be unique")


@dataclass(frozen=True, slots=True)
class RoomDecision:
    room_id: str
    action: RecommendationKind
    strategy: VentilationStrategy
    state: DecisionState
    urgency: Urgency
    rule_id: str
    reason_code: str
    needs: tuple[EnvironmentalNeed, ...]
    impacts: tuple[GoalAssessment, ...]
    constraints: tuple[Constraint, ...]
    assumptions: tuple[str, ...] = ()
    missing_data: tuple[str, ...] = ()
    stop_conditions: tuple[str, ...] = ()
    evaluated_at: datetime | None = None
    observed_window_state: WindowPosition = WindowPosition.UNKNOWN
    reason_codes: tuple[str, ...] = ()
    diagnostics: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class AggregateDecision:
    rooms: tuple[RoomDecision, ...]
    headline_room_id: str | None


def _fresh_environment(state, now: datetime, policy: DecisionPolicyConfig):
    return replace(
        state,
        temperature_c=state.temperature_c.at(now, policy.temperature_max_age) if state.temperature_c else None,
        humidity_percent=state.humidity_percent.at(now, policy.humidity_max_age)
        if state.humidity_percent else None,
        pressure_pa=state.pressure_pa.at(now, policy.pressure_max_age) if state.pressure_pa else None,
        co2_ppm=state.co2_ppm.at(now, policy.co2_max_age) if state.co2_ppm else None,
    )


def _range(reading: Observation[float] | None, unit: str) -> tuple[float, float] | None:
    if reading is None or reading.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return None
    unit_matches = reading.unit in ("ppm", "ppmv") if unit == "ppmv" else reading.unit == unit
    if not unit_matches or reading.value is None:
        raise ValueError(f"expected {unit} observation")
    bounds = reading.uncertainty
    return (bounds.low, bounds.high) if bounds else (reading.value, reading.value)


def _classify_above(bounds: tuple[float, float] | None, ordinary: float, severe: float) -> NeedSeverity:
    if bounds is None:
        return NeedSeverity.UNKNOWN
    low, high = bounds
    if high <= ordinary:
        return NeedSeverity.ABSENT
    if low <= ordinary:
        return NeedSeverity.UNKNOWN
    if low >= severe:
        return NeedSeverity.HIGH
    if high < severe:
        return NeedSeverity.MODERATE
    return NeedSeverity.UNKNOWN


def _classify_below(bounds: tuple[float, float] | None, ordinary: float, severe: float) -> NeedSeverity:
    if bounds is None:
        return NeedSeverity.UNKNOWN
    low, high = bounds
    if low >= ordinary:
        return NeedSeverity.ABSENT
    if high >= ordinary:
        return NeedSeverity.UNKNOWN
    if high <= severe:
        return NeedSeverity.HIGH
    if low > severe:
        return NeedSeverity.MODERATE
    return NeedSeverity.UNKNOWN


def _classify_co2(bounds: tuple[float, float] | None, moderate_entry: float,
                  high_entry: float) -> NeedSeverity:
    """CO2 entry thresholds are inclusive; straddling intervals stay unknown."""

    if bounds is None:
        return NeedSeverity.UNKNOWN
    low, high = bounds
    if high < moderate_entry:
        return NeedSeverity.ABSENT
    if low < moderate_entry:
        return NeedSeverity.UNKNOWN
    if low >= high_entry:
        return NeedSeverity.HIGH
    if high < high_entry:
        return NeedSeverity.MODERATE
    return NeedSeverity.UNKNOWN


def _unavailable_need_severity(reading: Observation[float] | None) -> NeedSeverity | None:
    if reading is None or reading.status is DataStatus.NOT_CONFIGURED:
        return NeedSeverity.NOT_CONFIGURED
    if reading.status is DataStatus.DISABLED:
        return NeedSeverity.DISABLED
    if reading.status not in (DataStatus.MEASURED, DataStatus.ESTIMATED):
        return NeedSeverity.UNKNOWN
    return None


def assess_needs(room: RoomState, policy: RoomPolicy) -> tuple[EnvironmentalNeed, ...]:
    """Classify indoor observations only; outdoor weather cannot change needs."""

    t = _range(room.environment.temperature_c, "degC")
    rh = _range(room.environment.humidity_percent, "%")
    co2 = _range(room.environment.co2_ppm, "ppmv")
    result: list[EnvironmentalNeed] = []
    if not policy.room.enabled:
        return tuple(EnvironmentalNeed(kind, NeedSeverity.DISABLED, "room_disabled") for kind in NeedKind)
    target = policy.room.target_temperature_c
    if target is not None:
        unavailable_t = _unavailable_need_severity(room.environment.temperature_c)
        result.extend((
            EnvironmentalNeed(NeedKind.COOLING, unavailable_t or _classify_above(
                t, target + policy.temperature_band_c, target + policy.severe_temperature_delta_c
            ), "above_temperature_band"),
            EnvironmentalNeed(NeedKind.WARMING, unavailable_t or _classify_below(
                t, target - policy.temperature_band_c, target - policy.severe_temperature_delta_c
            ), "below_temperature_band"),
        ))
    else:
        result.extend((
            EnvironmentalNeed(NeedKind.COOLING, NeedSeverity.NOT_CONFIGURED, "temperature_target_not_configured"),
            EnvironmentalNeed(NeedKind.WARMING, NeedSeverity.NOT_CONFIGURED, "temperature_target_not_configured"),
        ))
    target_h = policy.room.target_humidity_percent
    if target_h is not None:
        lower_humidity = (policy.humidity_lower_comfort_percent
                          if policy.humidity_lower_comfort_percent is not None
                          else target_h - policy.humidity_band_percent)
        upper_humidity = (policy.humidity_upper_comfort_percent
                          if policy.humidity_upper_comfort_percent is not None
                          else target_h + policy.humidity_band_percent)
        low_high_entry = (policy.humidity_low_high_entry_percent
                          if policy.humidity_low_high_entry_percent is not None
                          else 25.0 if lower_humidity == 35.0
                          else target_h - policy.severe_humidity_delta_percent)
        high_high_entry = (policy.humidity_high_high_entry_percent
                           if policy.humidity_high_high_entry_percent is not None
                           else 70.0 if upper_humidity == 60.0
                           else target_h + policy.severe_humidity_delta_percent)
        unavailable_rh = _unavailable_need_severity(room.environment.humidity_percent)
        result.extend((
            EnvironmentalNeed(NeedKind.DRYING, unavailable_rh or _classify_above(
                rh, upper_humidity, high_high_entry
            ), "above_humidity_band"),
            EnvironmentalNeed(NeedKind.HUMIDIFYING, unavailable_rh or _classify_below(
                rh, lower_humidity, low_high_entry
            ), "below_humidity_band"),
        ))
    else:
        result.extend((
            EnvironmentalNeed(NeedKind.DRYING, NeedSeverity.NOT_CONFIGURED, "humidity_target_not_configured"),
            EnvironmentalNeed(NeedKind.HUMIDIFYING, NeedSeverity.NOT_CONFIGURED, "humidity_target_not_configured"),
        ))
    if policy.room.co2_limit_ppm is not None:
        unavailable_co2 = _unavailable_need_severity(room.environment.co2_ppm)
        result.append(EnvironmentalNeed(NeedKind.CO2_DILUTION,
                      unavailable_co2 or _classify_co2(
                          co2, policy.room.co2_limit_ppm, policy.co2_severe_ppm
                      ),
                      "above_co2_limit"))
    else:
        result.append(EnvironmentalNeed(NeedKind.CO2_DILUTION, NeedSeverity.DISABLED, "co2_disabled"))
    return tuple(result)


def _valid(reading: Observation | None) -> bool:
    return reading is not None and reading.status in (DataStatus.MEASURED, DataStatus.ESTIMATED)


ADVERSE_WEATHER_CONDITIONS = frozenset({
    "rainy", "pouring", "snowy-rainy", "hail", "lightning", "lightning-rainy",
    "exceptional", "thunderstorm", "tornado", "hurricane", "blizzard",
})
RECOGNIZED_WEATHER_CONDITIONS = ADVERSE_WEATHER_CONDITIONS | frozenset({
    "clear", "sunny", "partlycloudy", "cloudy", "fog", "windy", "windy-variant",
})


def _safety_state(name: str, reading: Observation | None, blocked: bool | None,
                  required: bool, *, forecast: bool = False) -> Constraint:
    if reading is None or reading.status in (DataStatus.NOT_CONFIGURED, DataStatus.DISABLED):
        state = ConstraintState.UNKNOWN if required else ConstraintState.NOT_CONFIGURED
    elif not _valid(reading):
        state = ConstraintState.UNKNOWN if required else ConstraintState.NOT_APPLICABLE
    else:
        state = ConstraintState.BLOCKED if blocked is True else ConstraintState.CLEAR
    effect = (ConstraintEffect.BLOCK_OPENING if forecast else ConstraintEffect.REQUIRE_CLOSE)
    return Constraint(
        name,
        state,
        (reading.source_id,) if reading and reading.source_id else (),
        effect if state is ConstraintState.BLOCKED else
        ConstraintEffect.BLOCK_OPENING if state is ConstraintState.UNKNOWN and required else
        ConstraintEffect.INFORMATIONAL,
    )


def assess_constraints(safety: SafetyEvidence, policy: SafetyPolicy, now: datetime) -> tuple[Constraint, ...]:
    """Evaluate each hazard independently, retaining unknown and inapplicable states."""

    if now.utcoffset() is None:
        raise ValueError("evaluation time must be timezone aware")
    weather = safety.weather_condition.at(now, policy.observation_max_age) if safety.weather_condition else None
    forecast = safety.forecast_condition.at(now, policy.forecast_max_age) if safety.forecast_condition else None
    wind = safety.wind_speed_m_s.at(now, policy.observation_max_age) if safety.wind_speed_m_s else None
    gust = safety.wind_gust_m_s.at(now, policy.observation_max_age) if safety.wind_gust_m_s else None
    precipitation = safety.precipitation_percent.at(now, policy.observation_max_age) if safety.precipitation_percent else None
    forecast_precipitation = (
        safety.forecast_precipitation_percent.at(now, policy.forecast_max_age)
        if safety.forecast_precipitation_percent else None
    )
    forecast_valid = bool(_valid(forecast) and policy.forecast_horizon is not None and
                          safety.forecast_valid_at is not None and
                          safety.forecast_valid_at.utcoffset() is not None and
                          now <= safety.forecast_valid_at <= now + policy.forecast_horizon)
    for name, reading, unit in (("wind", wind, "m/s"),
                                ("gust", gust, "m/s"),
                                ("precipitation", precipitation, "%")):
        if _valid(reading):
            if (reading.unit != unit or not isinstance(reading.value, (int, float)) or
                    not isfinite(reading.value) or reading.value < 0 or
                    (name == "precipitation" and reading.value > 100)):
                raise ValueError(f"invalid {name} reading")
    def numeric_hazard(reading: Observation[float] | None, threshold: float) -> bool | None:
        if not _valid(reading):
            return None
        if reading.unit not in ("m/s", "%") or not isinstance(reading.value, (int, float)):
            raise ValueError("invalid safety reading")
        bounds = reading.uncertainty or NumericRange(float(reading.value), float(reading.value))
        if bounds.low >= threshold:
            return True
        if bounds.high < threshold:
            return False
        return None

    def adverse_condition(reading: Observation[str] | None) -> bool | None:
        if not _valid(reading):
            return None
        if reading.unit != "condition" or not isinstance(reading.value, str):
            raise ValueError("weather conditions must use the condition unit and string values")
        normalized = reading.value.strip().lower()
        if normalized not in RECOGNIZED_WEATHER_CONDITIONS:
            return None
        return normalized in ADVERSE_WEATHER_CONDITIONS

    result = []
    values = [
        ("weather", weather, adverse_condition(weather), False),
        ("wind", wind, numeric_hazard(wind, policy.wind_limit_m_s), False),
        ("gust", gust, numeric_hazard(gust, policy.gust_limit_m_s), False),
        ("forecast", forecast if forecast_valid else None,
         adverse_condition(forecast) if forecast_valid else None, True),
    ]
    if policy.precipitation_limit_percent is not None:
        values.insert(3, ("precipitation", precipitation,
                          numeric_hazard(precipitation, policy.precipitation_limit_percent), False))
    else:
        result.append(Constraint(
            "precipitation", ConstraintState.NOT_CONFIGURED,
            (precipitation.source_id,) if precipitation and precipitation.source_id else (),
        ))
    for name, reading, blocked, is_forecast in values:
        constraint = _safety_state(name, reading, blocked, name in policy.required_sources,
                                   forecast=is_forecast)
        if blocked is None and _valid(reading):
            constraint = Constraint(name, ConstraintState.UNKNOWN, constraint.evidence,
                                    ConstraintEffect.BLOCK_OPENING if (
                                        name in policy.required_sources or name in ("wind", "gust")
                                        or name == "precipitation"
                                        and policy.precipitation_limit_percent is not None
                                    ) else ConstraintEffect.INFORMATIONAL)
        result.append(constraint)
    if policy.forecast_precipitation_limit_percent is None:
        result.append(Constraint(
            "forecast_precipitation", ConstraintState.NOT_CONFIGURED,
            (forecast_precipitation.source_id,) if forecast_precipitation and forecast_precipitation.source_id else (),
        ))
    else:
        forecast_precipitation_valid = forecast_valid and _valid(forecast_precipitation)
        blocked = (numeric_hazard(forecast_precipitation,
                                  policy.forecast_precipitation_limit_percent)
                   if forecast_precipitation_valid else None)
        reading = forecast_precipitation if forecast_precipitation_valid else None
        constraint = _safety_state("forecast_precipitation", reading, blocked, True, forecast=True)
        if blocked is None and _valid(reading):
            constraint = Constraint("forecast_precipitation", ConstraintState.UNKNOWN,
                                    constraint.evidence, ConstraintEffect.BLOCK_OPENING)
        result.append(constraint)
    if safety.forecast_points:
        points = tuple(sorted(safety.forecast_points, key=lambda point: point.valid_at))

        def horizon_constraint(name: str, horizon: timedelta,
                               effect: ConstraintEffect) -> Constraint:
            horizon_end = now + horizon
            sample = next((point for point in points if point.valid_at == horizon_end), None)
            if sample is None:
                return Constraint(name, ConstraintState.UNKNOWN, (), effect)
            condition = sample.condition.at(now, policy.forecast_max_age) if sample.condition else None
            state = adverse_condition(condition)
            precipitation_at_horizon = None
            if policy.forecast_precipitation_limit_percent is not None:
                precipitation_at_horizon = (
                    sample.precipitation_percent.at(now, policy.forecast_max_age)
                    if sample.precipitation_percent else None
                )
                precipitation_state = numeric_hazard(
                    precipitation_at_horizon, policy.forecast_precipitation_limit_percent
                )
                if precipitation_state is True:
                    state = True
                elif precipitation_state is None:
                    state = None
            if state is True:
                constraint_state = ConstraintState.BLOCKED
            elif state is False:
                constraint_state = ConstraintState.CLEAR
            else:
                constraint_state = ConstraintState.UNKNOWN
            evidence = tuple(source for source in (
                condition.source_id if condition else None,
                precipitation_at_horizon.source_id if precipitation_at_horizon else None,
            ) if source)
            return Constraint(name, constraint_state, evidence, effect)

        result.append(horizon_constraint(
            "forecast_short", policy.short_forecast_lookahead, ConstraintEffect.BLOCK_OPENING
        ))
        result.append(horizon_constraint(
            "forecast_long", policy.ordinary_forecast_lookahead, ConstraintEffect.LIMIT_STRATEGY
        ))
    return tuple(result)


def assess_operating_constraint(outdoor_temperature: Observation[float] | None,
                                policy: RoomPolicy) -> Constraint:
    """Apply an explicit product operating envelope, if configured."""

    low, high = policy.outdoor_temperature_min_c, policy.outdoor_temperature_max_c
    if low is None and high is None:
        return Constraint("outdoor_operating_temperature", ConstraintState.NOT_APPLICABLE)
    interval = _range(outdoor_temperature, "degC")
    if interval is None:
        return Constraint("outdoor_operating_temperature", ConstraintState.UNKNOWN,
                          effect=ConstraintEffect.BLOCK_OPENING)
    if (low is not None and interval[1] < low) or (high is not None and interval[0] > high):
        return Constraint("outdoor_operating_temperature", ConstraintState.BLOCKED,
                          effect=ConstraintEffect.BLOCK_OPENING)
    if (low is not None and interval[0] < low) or (high is not None and interval[1] > high):
        return Constraint("outdoor_operating_temperature", ConstraintState.UNKNOWN,
                          effect=ConstraintEffect.BLOCK_OPENING)
    return Constraint("outdoor_operating_temperature", ConstraintState.CLEAR)


def assess_indoor_operating_constraint(indoor_temperature: Observation[float] | None,
                                       outdoor_temperature: Observation[float] | None,
                                       policy: RoomPolicy) -> Constraint:
    """Block only exchange that moves an already-at-limit room farther out."""

    indoor = _range(indoor_temperature, "degC")
    outdoor = _range(outdoor_temperature, "degC")
    if indoor is None or outdoor is None:
        return Constraint("indoor_operating_limit", ConstraintState.UNKNOWN,
                          effect=ConstraintEffect.BLOCK_OPENING)
    lower, upper = policy.operational_temperature_min_c, policy.operational_temperature_max_c
    worsening_low = indoor[0] <= lower and outdoor[1] < indoor[0]
    worsening_high = indoor[1] >= upper and outdoor[0] > indoor[1]
    uncertain_low = indoor[0] <= lower and outdoor[1] >= indoor[0] and outdoor[0] < indoor[0]
    uncertain_high = indoor[1] >= upper and outdoor[0] <= indoor[1] and outdoor[1] > indoor[1]
    if worsening_low or worsening_high:
        return Constraint("indoor_operating_limit", ConstraintState.BLOCKED,
                          ("measured_indoor_outdoor_temperature",), ConstraintEffect.REQUIRE_CLOSE)
    if uncertain_low or uncertain_high:
        return Constraint("indoor_operating_limit", ConstraintState.UNKNOWN,
                          effect=ConstraintEffect.BLOCK_OPENING)
    return Constraint("indoor_operating_limit", ConstraintState.CLEAR)


def assess_impacts(room: RoomState, outdoors, needs: tuple[EnvironmentalNeed, ...]) -> tuple[GoalAssessment, ...]:
    """Assess independent physical directions without combining outcomes."""

    relevant = tuple(need for need in needs if need.severity in (
        NeedSeverity.MODERATE, NeedSeverity.HIGH, NeedSeverity.UNKNOWN
    ))
    kinds = {need.kind for need in relevant}
    by_kind: dict[NeedKind, PhysicalEffect] = {}
    if kinds & {NeedKind.COOLING, NeedKind.WARMING}:
        thermal = thermal_contribution(room.environment.temperature_c, outdoors.temperature_c)
        by_kind.update({NeedKind.COOLING: thermal, NeedKind.WARMING: thermal})
    coupled_rh: PhysicalEffect | None = None
    if kinds & {NeedKind.DRYING, NeedKind.HUMIDIFYING}:
        pressure_unavailable = outdoors.pressure_pa is not None and outdoors.pressure_pa.status in (
            DataStatus.STALE, DataStatus.INVALID, DataStatus.DISABLED
        )
        if pressure_unavailable:
            moisture = PhysicalEffect("humidity_ratio_kg_kg", EffectDirection.UNKNOWN,
                                      ("pressure_unavailable",), "moisture_pressure_unavailable")
            coupled_rh = PhysicalEffect("relative_humidity_percent", EffectDirection.UNKNOWN,
                                        ("pressure_unavailable",), "moisture_pressure_unavailable")
        else:
            try:
                pressure = pressure_basis(outdoors.pressure_pa, outdoors.pressure_reference)
            except ValueError:
                moisture = PhysicalEffect("humidity_ratio_kg_kg", EffectDirection.UNKNOWN,
                                          ("pressure_reference_unusable",),
                                          "moisture_pressure_unavailable")
                coupled_rh = PhysicalEffect("relative_humidity_percent", EffectDirection.UNKNOWN,
                                            ("pressure_reference_unusable",),
                                            "moisture_pressure_unavailable")
            else:
                moisture = moisture_contribution(
                    room.environment.temperature_c, room.environment.humidity_percent,
                    outdoors.temperature_c, outdoors.humidity_percent, pressure,
                )
                coupled_rh = coupled_relative_humidity_contribution(
                    room.environment.temperature_c, room.environment.humidity_percent,
                    outdoors.temperature_c, outdoors.humidity_percent, pressure,
                )
        by_kind.update({NeedKind.DRYING: moisture, NeedKind.HUMIDIFYING: moisture})
    if NeedKind.CO2_DILUTION in kinds:
        by_kind[NeedKind.CO2_DILUTION] = co2_contribution(
            room.environment.co2_ppm, outdoors.co2_ppm
        )
    result: list[GoalAssessment] = []
    for need in relevant:
        primary = by_kind[need.kind]
        result.append(assess_goal(need, primary))
        if need.kind in (NeedKind.DRYING, NeedKind.HUMIDIFYING):
            assert coupled_rh is not None
            result.append(assess_goal(need, coupled_rh))
    return tuple(result)


class DecisionEngine:
    def __init__(self, config: DecisionPolicyConfig) -> None:
        self.config = config

    def evaluate(self, snapshot: EnvironmentSnapshot, safety: SafetyEvidence) -> AggregateDecision:
        policies = {item.room.room_id: item for item in self.config.rooms}
        unknown = {room.room_id for room in snapshot.rooms} - policies.keys()
        if unknown:
            raise ValueError(f"missing room policy: {sorted(unknown)}")
        decisions = tuple(self.evaluate_room(room, snapshot, policies[room.room_id], safety)
                          for room in sorted(snapshot.rooms, key=lambda r: r.room_id))
        actionable = [item for item in decisions if item.action is not RecommendationKind.NONE]
        def headline_precedence(item: RoomDecision) -> tuple[int, str]:
            if item.action is RecommendationKind.CLOSE and item.urgency is Urgency.PROTECTIVE:
                return (0, item.room_id)
            if item.action is RecommendationKind.CLOSE:
                return (1, item.room_id)
            if item.urgency is Urgency.ELEVATED:
                return (2, item.room_id)
            return (3, item.room_id)

        headline = min(actionable, key=headline_precedence, default=None)
        return AggregateDecision(decisions, headline.room_id if headline else None)

    def evaluate_room(self, room: RoomState, snapshot: EnvironmentSnapshot, policy: RoomPolicy,
                      safety: SafetyEvidence) -> RoomDecision:
        room = replace(room, environment=_fresh_environment(
            room.environment, snapshot.evaluated_at, self.config
        ))
        outdoors = _fresh_environment(snapshot.outdoors, snapshot.evaluated_at, self.config)
        needs = assess_needs(room, policy)
        constraints = assess_constraints(safety, self.config.safety, snapshot.evaluated_at) + (
            assess_operating_constraint(outdoors.temperature_c, policy),
            assess_indoor_operating_constraint(room.environment.temperature_c,
                                               outdoors.temperature_c, policy),
        )
        missing: list[str] = []
        assumptions: list[str] = []
        if (policy.room.co2_limit_ppm is not None
                and (outdoors.co2_ppm is None or outdoors.co2_ppm.status is DataStatus.NOT_CONFIGURED)
                and self.config.outdoor_co2_assumption_ppm is not None):
            outdoors = replace(outdoors, co2_ppm=Observation(
                self.config.outdoor_co2_assumption_ppm, "ppmv", DataStatus.ESTIMATED,
                snapshot.evaluated_at, "ventwise-product-default",
                provenance=("product_default:outdoor_co2",),
            ))
            assumptions.append(f"outdoor_co2_assumed_{self.config.outdoor_co2_assumption_ppm:g}_ppmv")
        contact = room.window_position
        contact_unconfigured = contact is None or (
            contact.status is DataStatus.NOT_CONFIGURED
            or contact.value is WindowPosition.NOT_CONFIGURED
        )
        position = (WindowPosition.NOT_CONFIGURED if contact_unconfigured else
                    contact.value if _valid(contact) else WindowPosition.UNKNOWN)
        if position not in (WindowPosition.OPEN, WindowPosition.CLOSED, WindowPosition.UNKNOWN,
                            WindowPosition.NOT_CONFIGURED):
            raise ValueError("invalid window position")
        contact_state = (ConstraintState.NOT_CONFIGURED if contact_unconfigured else
                         ConstraintState.UNKNOWN if position is WindowPosition.UNKNOWN else
                         ConstraintState.CLEAR)
        constraints += (Constraint("window_contact", contact_state,
                                   effect=ConstraintEffect.BLOCK_OPENING if contact_state is ConstraintState.UNKNOWN
                                   else ConstraintEffect.INFORMATIONAL),)
        if contact_unconfigured:
            assumptions.append("window_state_unverified")
        elif position is WindowPosition.UNKNOWN:
            missing.append("window_position")
        if not _valid(room.environment.temperature_c):
            missing.append("indoor_temperature")
        if not _valid(outdoors.temperature_c):
            missing.append("outdoor_temperature")
        if policy.room.target_humidity_percent is not None and not _valid(room.environment.humidity_percent):
            missing.append("indoor_humidity")
        if policy.room.target_humidity_percent is not None and not _valid(outdoors.humidity_percent):
            missing.append("outdoor_humidity")
        if policy.room.co2_limit_ppm is not None and not _valid(room.environment.co2_ppm):
            missing.append("indoor_co2")
        if outdoors.pressure_pa is not None and outdoors.pressure_pa.status in (
            DataStatus.STALE, DataStatus.INVALID, DataStatus.DISABLED
        ):
            missing.append("outdoor_pressure")
        for item in constraints:
            if item.state is ConstraintState.UNKNOWN:
                missing.append(item.code)
        all_impacts = assess_impacts(room, outdoors, needs)

        def result(action: RecommendationKind, strategy: VentilationStrategy,
                   state: DecisionState, urgency: Urgency, rule: str, reason: str,
                   impacts: tuple[GoalAssessment, ...] | None = None,
                   stops: tuple[str, ...] = ()) -> RoomDecision:
            if urgency is Urgency.ROUTINE and action is not RecommendationKind.NONE and any(
                need.severity is NeedSeverity.HIGH for need in needs
            ):
                urgency = Urgency.ELEVATED
            reason_codes = tuple(dict.fromkeys((reason, *missing)))
            diagnostics = tuple(
                [f"missing:{item}" for item in missing]
                + [f"assumption:{item}" for item in assumptions]
            )
            return RoomDecision(room.room_id, action, strategy, state, urgency, rule, reason,
                                needs, all_impacts if impacts is None else impacts,
                                constraints, tuple(assumptions), tuple(missing), stops,
                                snapshot.evaluated_at, position, reason_codes, diagnostics)

        if not policy.room.enabled:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P0", "disabled")
        current_hazard_codes = {"weather", "wind", "gust", "precipitation"}
        if any(c.code in current_hazard_codes and c.state is ConstraintState.BLOCKED
               and c.effect is ConstraintEffect.REQUIRE_CLOSE for c in constraints):
            if position is WindowPosition.OPEN:
                return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                              DecisionState.ACTIONABLE, Urgency.PROTECTIVE, "P1", "protective_weather")
            if position in (WindowPosition.UNKNOWN, WindowPosition.NOT_CONFIGURED):
                return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                              DecisionState.ACTIONABLE, Urgency.PROTECTIVE, "P1", "protective_weather",
                              stops=("verified_hazard_cleared",))
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.ALREADY_IN_STATE, Urgency.PROTECTIVE, "P1", "already_closed")
        if any(c.code == "indoor_operating_limit" and c.state is ConstraintState.BLOCKED
               and c.effect is ConstraintEffect.REQUIRE_CLOSE for c in constraints):
            if position is WindowPosition.OPEN:
                return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                              DecisionState.ACTIONABLE, Urgency.ELEVATED, "P2", "operational_limit")
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P2", "operational_limit")
        if ("indoor_temperature" not in missing and "outdoor_temperature" not in missing
                and any(c.code in ("indoor_operating_limit", "outdoor_operating_temperature")
               and c.state is ConstraintState.UNKNOWN
               and c.effect is ConstraintEffect.BLOCK_OPENING for c in constraints)):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.UNCERTAIN, Urgency.ROUTINE, "P2", "operational_limit_uncertain")
        if any(c.state is ConstraintState.BLOCKED and
               c.effect is ConstraintEffect.BLOCK_OPENING for c in constraints):
            blocked_codes = {item.code for item in constraints
                             if item.state is ConstraintState.BLOCKED
                             and item.effect is ConstraintEffect.BLOCK_OPENING}
            reason = ("forecast_precipitation" if "forecast_precipitation" in blocked_codes else
                      "forecast_uncertain" if "forecast_short" in blocked_codes else
                      "forecast_uncertain" if "forecast" in blocked_codes else
                      "operating_or_safety_limit")
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P1B", reason)
        uncertainty_blockers = [
            item for item in constraints
            if item.state is ConstraintState.UNKNOWN
            and item.effect is ConstraintEffect.BLOCK_OPENING
            and item.code != "window_contact"
            and not (item.code == "indoor_operating_limit" and "indoor_temperature" in missing)
            and not (item.code == "outdoor_operating_temperature" and "outdoor_temperature" in missing)
        ]
        unknown_forecast_short = any(item.code in ("forecast", "forecast_short",
                                                    "forecast_precipitation")
                                     for item in uncertainty_blockers)
        if uncertainty_blockers:
            if unknown_forecast_short:
                reason = "forecast_uncertain"
            elif any(item.code in ("indoor_operating_limit", "outdoor_operating_temperature")
                     for item in uncertainty_blockers):
                reason = "operational_limit_uncertain"
            else:
                reason = "insufficient_safety_evidence"
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.UNCERTAIN, Urgency.ROUTINE, "P4", reason)
        if any(name in missing for name in ("indoor_temperature", "outdoor_temperature",
                                           "outdoor_operating_temperature")):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.UNCERTAIN, Urgency.ROUTINE, "P3", "insufficient_evidence")
        impacts = all_impacts
        if position is WindowPosition.UNKNOWN and not any(
            item.state is ConstraintState.BLOCKED and item.effect is ConstraintEffect.REQUIRE_CLOSE
            for item in constraints
        ):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.UNCERTAIN, Urgency.ROUTINE, "P5", "contact_unknown", impacts)
        active_kinds = {
            need.kind for need in needs
            if need.severity in (NeedSeverity.MODERATE, NeedSeverity.HIGH)
        }
        active = [item for item in impacts if item.need.kind in active_kinds]
        target = policy.room.target_temperature_c
        outside = _range(outdoors.temperature_c, "degC")
        inside = _range(room.environment.temperature_c, "degC")
        lower = target - policy.temperature_band_c if target is not None else None
        upper = target + policy.temperature_band_c if target is not None else None
        comfortable = bool(lower is not None and upper is not None and inside is not None
                           and inside[0] >= lower and inside[1] <= upper)
        adverse_thermal = bool(comfortable and outside is not None and
                               (outside[0] > upper or outside[1] < lower))
        thermal_worsens = any(
            item.need.kind in (NeedKind.COOLING, NeedKind.WARMING)
            and item.outcome is GoalEffect.WORSENS for item in active
        )
        if position is WindowPosition.OPEN and (adverse_thermal or thermal_worsens or any(
            item.outcome is GoalEffect.WORSENS and item.need.kind not in
            (NeedKind.COOLING, NeedKind.WARMING) for item in active
        )):
            return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                          DecisionState.ACTIONABLE, Urgency.ROUTINE, "P6", "adverse_condition", impacts)

        def summarize(kind: NeedKind) -> GoalEffect:
            entries = [item for item in active if item.need.kind is kind]
            if not entries:
                return GoalEffect.UNKNOWN
            if kind in (NeedKind.DRYING, NeedKind.HUMIDIFYING):
                by_quantity = {item.effect.quantity: item.outcome for item in entries}
                required = ("humidity_ratio_kg_kg", "relative_humidity_percent")
                if all(by_quantity.get(quantity) is GoalEffect.IMPROVES for quantity in required):
                    return GoalEffect.IMPROVES
                if any(by_quantity.get(quantity) is GoalEffect.WORSENS for quantity in required):
                    return GoalEffect.WORSENS
                if any(by_quantity.get(quantity) is GoalEffect.NEUTRAL for quantity in required):
                    return GoalEffect.NEUTRAL
                return GoalEffect.UNKNOWN
            return entries[0].outcome

        summary = {kind: summarize(kind) for kind in active_kinds}
        improving_kinds = {kind for kind, outcome in summary.items() if outcome is GoalEffect.IMPROVES}
        worsening_kinds = {kind for kind, outcome in summary.items() if outcome is GoalEffect.WORSENS}
        if not improving_kinds:
            no_need = not active_kinds and not any(
                need.severity is NeedSeverity.UNKNOWN for need in needs
            )
            if position is WindowPosition.OPEN and (worsening_kinds or adverse_thermal):
                return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                              DecisionState.ACTIONABLE, Urgency.ROUTINE, "P6", "adverse_condition", impacts)
            if no_need and position is WindowPosition.OPEN:
                return result(RecommendationKind.NONE, VentilationStrategy.SUSTAINED,
                              DecisionState.ALREADY_IN_STATE, Urgency.ROUTINE, "P11", "no_need", impacts)
            if position is WindowPosition.OPEN:
                return result(RecommendationKind.NONE, VentilationStrategy.SUSTAINED,
                              DecisionState.ALREADY_IN_STATE, Urgency.ROUTINE, "P11", "continuing", impacts)
            reason = "no_need" if no_need else "no_established_benefit"
            state = DecisionState.SATISFIED if reason == "no_need" else DecisionState.UNCERTAIN
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          state, Urgency.ROUTINE, "P11", reason, impacts)

        co2_high = NeedKind.CO2_DILUTION in improving_kinds and any(
            need.kind is NeedKind.CO2_DILUTION and need.severity is NeedSeverity.HIGH for need in needs
        )
        thermal_kind = next((kind for kind in (NeedKind.COOLING, NeedKind.WARMING)
                             if kind in improving_kinds), None)
        high_p3 = any(
            need.kind in improving_kinds and need.kind is not NeedKind.CO2_DILUTION
            and need.severity is NeedSeverity.HIGH for need in needs
        )
        forecast_limited = any(
            item.code == "forecast_long"
            and item.state in (ConstraintState.BLOCKED, ConstraintState.UNKNOWN)
            and item.effect is ConstraintEffect.LIMIT_STRATEGY
            for item in constraints
        )
        # A high CO2 need has the explicitly approved P2 bounded exception over
        # lower-priority comfort only when all monitored margins are supported.
        thermal_conflict = adverse_thermal or any(
            kind in (NeedKind.COOLING, NeedKind.WARMING) for kind in worsening_kinds
        )
        bounded_reason = None
        lower_priority_conflict = bool(worsening_kinds) and all(
            all(need.severity is NeedSeverity.MODERATE for need in needs if need.kind is kind)
            for kind in worsening_kinds
        )
        pressure_available = outdoors.pressure_pa is None or outdoors.pressure_pa.status not in (
            DataStatus.STALE, DataStatus.INVALID, DataStatus.DISABLED
        )
        opposing_data_available = all(
            (_valid(room.environment.humidity_percent) and _valid(outdoors.humidity_percent)
             and pressure_available)
            if kind in (NeedKind.DRYING, NeedKind.HUMIDIFYING) else
            _valid(room.environment.co2_ppm) and _valid(outdoors.co2_ppm)
            if kind is NeedKind.CO2_DILUTION else
            _valid(room.environment.temperature_c) and _valid(outdoors.temperature_c)
            for kind in worsening_kinds
        )
        if ((thermal_conflict or worsening_kinds) and co2_high and policy.allow_bounded
                and inside is not None and lower is not None and upper is not None
                and opposing_data_available):
            margin_to_comfort = min(inside[0] - lower, upper - inside[1])
            margin_to_operational = min(
                inside[0] - policy.operational_temperature_min_c,
                policy.operational_temperature_max_c - inside[1],
            )
            if (margin_to_comfort > policy.comfort_margin_c
                    and margin_to_operational > policy.operational_margin_c
                    and _valid(room.environment.temperature_c)
                    and _valid(outdoors.temperature_c)):
                bounded_reason = "high_co2_bounded"
        if (bounded_reason is None and not co2_high and high_p3 and lower_priority_conflict
                and opposing_data_available and policy.allow_bounded):
            bounded_reason = "bounded_tradeoff"
        if (adverse_thermal and thermal_kind is None and bounded_reason is None
                and high_p3 and policy.allow_bounded and inside is not None
                and lower is not None and upper is not None):
            margin_to_comfort = min(inside[0] - lower, upper - inside[1])
            margin_to_operational = min(
                inside[0] - policy.operational_temperature_min_c,
                policy.operational_temperature_max_c - inside[1],
            )
            if (margin_to_comfort > policy.comfort_margin_c
                    and margin_to_operational > policy.operational_margin_c
                    and _valid(room.environment.temperature_c)
                    and _valid(outdoors.temperature_c)):
                bounded_reason = "bounded_tradeoff"
        if adverse_thermal and thermal_kind is None and co2_high and bounded_reason is None:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.CONFLICT, Urgency.ROUTINE, "P7", "conflict_or_operational_margin", impacts)
        if (adverse_thermal and thermal_kind is None and bounded_reason is None
                and not co2_high):
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.CONFLICT, Urgency.ROUTINE, "P12", "conflict", impacts)
        if bounded_reason is None and forecast_limited and not worsening_kinds:
            bounded_reason = "forecast_limited"
        if worsening_kinds and bounded_reason is None:
            if position is WindowPosition.OPEN:
                return result(RecommendationKind.CLOSE, VentilationStrategy.IDLE,
                              DecisionState.ACTIONABLE, Urgency.ROUTINE, "P6", "adverse_condition", impacts)
            reason = "conflict_or_operational_margin" if co2_high and thermal_conflict else "conflict"
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.CONFLICT, Urgency.ROUTINE, "P12", reason, impacts)

        reason = bounded_reason
        if reason is None:
            reason = ("thermal_improvement" if thermal_kind is not None else
                      "moisture_improvement" if any(kind in improving_kinds for kind in
                                                    (NeedKind.DRYING, NeedKind.HUMIDIFYING)) else
                      "co2_improvement")
        overshoot = bool(
            thermal_kind is NeedKind.COOLING and outside is not None
            and outside[1] < policy.operational_temperature_min_c
        ) or bool(
            thermal_kind is NeedKind.WARMING and outside is not None
            and outside[0] > policy.operational_temperature_max_c
        )
        high_thermal_need = any(
            need.kind is thermal_kind and need.severity is NeedSeverity.HIGH for need in needs
        ) if thermal_kind is not None else False
        if overshoot and not high_thermal_need and bounded_reason is None:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.CONFLICT, Urgency.ROUTINE, "P12", "conflict_or_blocked", impacts)
        is_bounded = bounded_reason is not None or overshoot or forecast_limited
        if is_bounded and not policy.allow_bounded:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.BLOCKED, Urgency.ROUTINE, "P12", "conflict_or_blocked", impacts)
        if is_bounded:
            return result(RecommendationKind.VENTILATE, VentilationStrategy.BOUNDED,
                          DecisionState.ACTIONABLE, Urgency.ELEVATED if co2_high else Urgency.ROUTINE,
                          "P7" if co2_high else "P10",
                          reason if bounded_reason is not None else "bounded_thermal", impacts,
                          ("weather_block", "need_resolved", "effect_reversal",
                           "comfort_margin", "operational_margin", "session_time_limit"))
        if position is WindowPosition.OPEN:
            return result(RecommendationKind.NONE, VentilationStrategy.SUSTAINED,
                          DecisionState.ALREADY_IN_STATE, Urgency.ROUTINE, "P8", "continuing", impacts,
                          ("weather_block", "need_resolved", "effect_reversal"))
        if position is WindowPosition.UNKNOWN:
            return result(RecommendationKind.NONE, VentilationStrategy.IDLE,
                          DecisionState.UNCERTAIN, Urgency.ROUTINE, "P5", "contact_unknown", impacts)
        if position is WindowPosition.NOT_CONFIGURED:
            reason = "unverified_window_state" if bounded_reason is None else bounded_reason
        return result(RecommendationKind.OPEN, VentilationStrategy.SUSTAINED,
                      DecisionState.ACTIONABLE,
                      Urgency.ELEVATED if any(need.severity is NeedSeverity.HIGH for need in needs
                                              if need.kind in improving_kinds) else Urgency.ROUTINE,
                      "P7" if co2_high else "P8" if any(
                          need.severity is NeedSeverity.HIGH for need in needs if need.kind in improving_kinds
                      ) else "P9", reason, impacts,
                      ("weather_block", "need_resolved", "effect_reversal",
                       "operational_margin"))
