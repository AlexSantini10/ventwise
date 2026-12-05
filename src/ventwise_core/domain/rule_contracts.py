"""Contracts for the rule-based decision engine migration."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from math import isfinite

from .constants import (
    DEFAULT_COMFORT_BAND_C,
    DEFAULT_FORECAST_FRESHNESS_SECONDS,
    DEFAULT_FORECAST_LOOKAHEAD_HOURS,
    DEFAULT_FORECAST_PRECIPITATION_BLOCK_PERCENT,
    DEFAULT_VENTILATION_DURATION_MINUTES,
    DEFAULT_MINIMUM_THERMAL_GRADIENT_C,
    DEFAULT_CO2_THRESHOLD_PPM,
    DEFAULT_TARGET_HUMIDITY_PERCENT,
    DEFAULT_TARGET_TEMPERATURE_C,
    MAX_CO2_PPM,
)
from .decision_contracts import Availability, Observation, RecommendationAction


class WindowState(str, Enum):
    """Observed physical window state, independent of any recommendation."""

    NOT_CONFIGURED = "not_configured"
    OPEN = "open"
    CLOSED = "closed"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"


class IndoorTemperatureState(str, Enum):
    TOO_COLD = "too_cold"
    WITHIN_TARGET = "within_target"
    TOO_HOT = "too_hot"
    UNKNOWN = "unknown"


class OutdoorThermalEffect(str, Enum):
    BENEFICIAL = "beneficial"
    NEUTRAL = "neutral"
    ADVERSE = "adverse"
    UNKNOWN = "unknown"


class ThermalOpeningSuitability(str, Enum):
    CONTINUOUS = "continuous"
    BOUNDED = "bounded"
    NOT_INDICATED = "not_indicated"
    UNKNOWN = "unknown"


class IndoorHumidityState(str, Enum):
    TOO_DRY = "too_dry"
    WITHIN_TARGET = "within_target"
    TOO_HUMID = "too_humid"
    UNKNOWN = "unknown"


class HumidityEffect(str, Enum):
    BENEFICIAL = "beneficial"
    NEUTRAL = "neutral"
    ADVERSE = "adverse"
    UNKNOWN = "unknown"


class Co2MonitoringStatus(str, Enum):
    DISABLED = "disabled"
    UNAVAILABLE = "unavailable"
    UNKNOWN = "unknown"
    AVAILABLE = "available"


class Co2Trend(str, Enum):
    INCREASING = "increasing"
    DECREASING = "decreasing"
    STABLE = "stable"
    UNKNOWN = "unknown"


@dataclass(frozen=True, slots=True)
class ThermalComfortConfiguration:
    """Explicit settings for deterministic temperature-rule evaluation."""

    target_temperature_c: float = DEFAULT_TARGET_TEMPERATURE_C
    comfort_band_c: float = DEFAULT_COMFORT_BAND_C
    minimum_temperature_difference_c: float = DEFAULT_MINIMUM_THERMAL_GRADIENT_C

    def __post_init__(self) -> None:
        values = (
            self.target_temperature_c,
            self.comfort_band_c,
            self.minimum_temperature_difference_c,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(float(value))
            for value in values
        ):
            raise ValueError("thermal comfort settings must be finite numbers")
        if self.comfort_band_c < 0:
            raise ValueError("comfort_band_c must not be negative")
        if self.minimum_temperature_difference_c <= 0:
            raise ValueError("minimum_temperature_difference_c must be positive")


@dataclass(frozen=True, slots=True)
class HumidityComfortConfiguration:
    """Explicit settings for deterministic relative-humidity rules."""

    target_relative_humidity_percent: float = DEFAULT_TARGET_HUMIDITY_PERCENT
    comfort_band_percent: float = 5.0
    minimum_humidity_ratio_difference_g_kg: float = 0.5
    allow_pressure_fallback: bool = True

    def __post_init__(self) -> None:
        values = (
            self.target_relative_humidity_percent,
            self.comfort_band_percent,
            self.minimum_humidity_ratio_difference_g_kg,
        )
        if any(
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not isfinite(float(value))
            for value in values
        ):
            raise ValueError("humidity comfort settings must be finite numbers")
        if not 0.0 <= self.target_relative_humidity_percent <= 100.0:
            raise ValueError(
                "target_relative_humidity_percent must be between 0 and 100"
            )
        if self.comfort_band_percent < 0:
            raise ValueError("comfort_band_percent must not be negative")
        if (
            self.target_relative_humidity_percent - self.comfort_band_percent < 0
            or self.target_relative_humidity_percent + self.comfort_band_percent > 100
        ):
            raise ValueError(
                "humidity comfort band must remain within 0 and 100 percent"
            )
        if self.minimum_humidity_ratio_difference_g_kg <= 0:
            raise ValueError("minimum_humidity_ratio_difference_g_kg must be positive")
        if not isinstance(self.allow_pressure_fallback, bool):
            raise ValueError("allow_pressure_fallback must be a bool")


@dataclass(frozen=True, slots=True)
class Co2VentilationConfiguration:
    """Opt-in CO2 ventilation trigger using the existing configured threshold."""

    enabled: bool = False
    threshold_ppm: float = DEFAULT_CO2_THRESHOLD_PPM

    def __post_init__(self) -> None:
        if not isinstance(self.enabled, bool):
            raise ValueError("enabled must be a bool")
        if (
            isinstance(self.threshold_ppm, bool)
            or not isinstance(self.threshold_ppm, (int, float))
            or not isfinite(float(self.threshold_ppm))
            or not 0.0 <= self.threshold_ppm <= MAX_CO2_PPM
        ):
            raise ValueError(
                "threshold_ppm must be finite and within the supported CO2 range"
            )


class DecisionInputField(str, Enum):
    """Currently supported environmental and window input fields."""

    INDOOR_TEMPERATURE = "indoor_temperature"
    OUTDOOR_TEMPERATURE = "outdoor_temperature"
    INDOOR_HUMIDITY = "indoor_humidity"
    OUTDOOR_HUMIDITY = "outdoor_humidity"
    INDOOR_CO2 = "indoor_co2"
    OUTDOOR_WIND_SPEED = "outdoor_wind_speed"
    OUTDOOR_WIND_GUST = "outdoor_wind_gust"
    OUTDOOR_PRESSURE = "outdoor_pressure"
    OUTDOOR_CONDITION = "outdoor_condition"
    FORECAST_TEMPERATURE = "forecast_temperature"
    FORECAST_HUMIDITY = "forecast_humidity"
    FORECAST_WIND_SPEED = "forecast_wind_speed"
    FORECAST_WIND_GUST = "forecast_wind_gust"
    FORECAST_CONDITION = "forecast_condition"
    FORECAST_PRECIPITATION_PROBABILITY = "forecast_precipitation_probability"
    FORECAST_VALID_AT = "forecast_valid_at"
    WINDOW_STATE = "window_state"


@dataclass(frozen=True, slots=True)
class DecisionConfiguration:
    """Input-source and quality settings used to validate rule inputs.

    CO2 enablement and source configuration remain separate so an enabled but
    unconfigured source can be reported as unavailable by its evaluator.
    Rule-specific behavior thresholds live in their evaluator configurations.
    """

    configured_inputs: frozenset[DecisionInputField]
    max_observation_age: timedelta
    ventilation_duration_minutes: int
    co2_enabled: bool


@dataclass(frozen=True, slots=True)
class RuleInputMeasurement:
    """One typed field carried into a decision input snapshot."""

    field: DecisionInputField
    observation: Observation[float | str | datetime]


@dataclass(frozen=True, slots=True)
class DecisionInputs:
    """Unvalidated, immutable inputs for one room at one evaluation time."""

    room_id: str
    evaluated_at: datetime
    window_state: WindowState
    measurements: tuple[RuleInputMeasurement, ...]


@dataclass(frozen=True, slots=True)
class InputQuality:
    """Quality of one configured or optional input, using shared vocabulary."""

    field: DecisionInputField
    availability: Availability
    reason_code: str | None = None


@dataclass(frozen=True, slots=True)
class BlockingCondition:
    """A named condition that prevents an otherwise relevant rule."""

    code: str
    field: DecisionInputField | None = None

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError("blocking condition code must not be empty")


@dataclass(frozen=True, slots=True)
class ValidatedDecisionInputs:
    """Inputs checked for canonical units, domains, time, source, and config."""

    room_id: str
    evaluated_at: datetime
    window_state: WindowState
    measurements: tuple[RuleInputMeasurement, ...]
    input_quality: tuple[InputQuality, ...]
    blocking_conditions: tuple[BlockingCondition, ...]

    def observation_for(
        self, field: DecisionInputField
    ) -> Observation[float | str | datetime] | None:
        """Return the validated observation for a field, if configured/provided."""

        return next(
            (item.observation for item in self.measurements if item.field is field),
            None,
        )


class SafetyStatus(str, Enum):
    SAFE = "safe"
    UNSAFE = "unsafe"
    UNKNOWN = "unknown"


class SafetyPolicyMode(str, Enum):
    DISABLED = "disabled"
    ADVISORY = "advisory"
    BLOCKING = "blocking"


@dataclass(frozen=True, slots=True)
class SafetyPolicyConfiguration:
    """Global policy modes for supported current outdoor evidence."""

    severe_weather: SafetyPolicyMode = SafetyPolicyMode.BLOCKING
    rain_snow: SafetyPolicyMode = SafetyPolicyMode.ADVISORY
    wind: SafetyPolicyMode = SafetyPolicyMode.BLOCKING
    gust: SafetyPolicyMode = SafetyPolicyMode.BLOCKING

    def __post_init__(self) -> None:
        if any(
            not isinstance(mode, SafetyPolicyMode)
            for mode in (self.severe_weather, self.rain_snow, self.wind, self.gust)
        ):
            raise ValueError("safety policy modes must use SafetyPolicyMode values")


@dataclass(frozen=True, slots=True)
class SafetyAssessment:
    """Current safety findings and any conditional urgent closure request."""

    status: SafetyStatus
    input_quality: tuple[InputQuality, ...] = ()
    blocking_conditions: tuple[BlockingCondition, ...] = ()
    unresolved_inputs: tuple[InputQuality, ...] = ()
    reason_codes: tuple[str, ...] = ()
    advisory_reason_codes: tuple[str, ...] = ()
    non_restricting_reason_codes: tuple[str, ...] = ()
    close_requested: bool = False
    close_is_conditional: bool = False
    urgent: bool = False

    def __post_init__(self) -> None:
        if self.status is SafetyStatus.UNSAFE and not self.blocking_conditions:
            raise ValueError(
                "unsafe safety assessment requires a known blocking condition"
            )
        if self.status is SafetyStatus.UNKNOWN and not self.unresolved_inputs:
            raise ValueError("unknown safety assessment requires unresolved evidence")
        if self.status is SafetyStatus.SAFE and (
            self.blocking_conditions or self.unresolved_inputs
        ):
            raise ValueError(
                "safe safety assessment cannot have blocks or unresolved evidence"
            )
        if len(set(self.reason_codes)) != len(self.reason_codes):
            raise ValueError("safety reason codes must be unique")
        if not set(self.advisory_reason_codes) <= set(self.reason_codes):
            raise ValueError("advisory reason codes must be included in reason_codes")
        if not set(self.non_restricting_reason_codes) <= set(self.reason_codes):
            raise ValueError(
                "non-restricting reason codes must be included in reason_codes"
            )
        if self.close_requested and self.status is not SafetyStatus.UNSAFE:
            raise ValueError("a close request requires known unsafe conditions")
        if self.close_is_conditional and not self.close_requested:
            raise ValueError("a conditional close requires a close request")
        if self.urgent and not self.close_requested:
            raise ValueError("urgent status requires a close request")


@dataclass(frozen=True, slots=True)
class ForecastSafetyConfiguration:
    """Forecast policy settings; buffer must be explicitly configured."""

    ventilation_duration_minutes: int = DEFAULT_VENTILATION_DURATION_MINUTES
    safety_buffer_minutes: int | None = None
    forecast_freshness: timedelta = timedelta(
        seconds=DEFAULT_FORECAST_FRESHNESS_SECONDS
    )
    precipitation_block_percent: float = DEFAULT_FORECAST_PRECIPITATION_BLOCK_PERCENT
    maximum_sample_gap: timedelta = timedelta(hours=1)
    forecast_lookahead: timedelta = timedelta(hours=DEFAULT_FORECAST_LOOKAHEAD_HOURS)

    def __post_init__(self) -> None:
        duration_values = (
            ("ventilation_duration_minutes", self.ventilation_duration_minutes, 1),
            ("safety_buffer_minutes", self.safety_buffer_minutes, 0),
        )
        for name, value, minimum in duration_values:
            if value is not None and (
                isinstance(value, bool) or not isinstance(value, int) or value < minimum
            ):
                raise ValueError(f"{name} is outside the supported range")
        if any(
            not isinstance(value, timedelta) or value <= timedelta(0)
            for value in (
                self.forecast_freshness,
                self.maximum_sample_gap,
                self.forecast_lookahead,
            )
        ):
            raise ValueError(
                "forecast freshness, maximum sample gap and lookahead must be positive"
            )
        if (
            isinstance(self.precipitation_block_percent, bool)
            or not isinstance(self.precipitation_block_percent, (int, float))
            or not isfinite(float(self.precipitation_block_percent))
            or not 0 <= self.precipitation_block_percent <= 100
        ):
            raise ValueError("precipitation_block_percent must be between 0 and 100")


@dataclass(frozen=True, slots=True)
class ForecastRestriction:
    """A forecast sample that activates one or more safety rules."""

    valid_at: datetime
    reason_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ForecastSafetyAssessment:
    """Forecast safety window findings, separate from current safety and action choice."""

    continuous_opening_admissible: bool
    admissible_durations_minutes: tuple[int, ...]
    next_restriction: ForecastRestriction | None
    close_required: bool
    current_safety: SafetyAssessment
    input_quality: tuple[InputQuality, ...]
    reason_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        if len(set(self.reason_codes)) != len(self.reason_codes):
            raise ValueError("forecast safety reason codes must be unique")
        if (
            tuple(sorted(set(self.admissible_durations_minutes)))
            != self.admissible_durations_minutes
        ):
            raise ValueError("admissible durations must be sorted and unique")
        if any(value <= 0 for value in self.admissible_durations_minutes):
            raise ValueError("admissible durations must be positive")


@dataclass(frozen=True, slots=True)
class EnvironmentalTrigger:
    """A named environmental condition that a later rule may evaluate."""

    code: str
    fields: tuple[DecisionInputField, ...] = ()

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError("trigger code must not be empty")


@dataclass(frozen=True, slots=True)
class DecisionTradeoff:
    """A qualitative relationship between triggers, without numeric weights."""

    code: str
    trigger_codes: tuple[str, ...]

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError("tradeoff code must not be empty")


class RuleOutcome(str, Enum):
    MATCHED = "matched"
    NOT_MATCHED = "not_matched"
    UNRESOLVED = "unresolved"
    BLOCKED = "blocked"


@dataclass(frozen=True, slots=True)
class EnvironmentalRuleResult:
    """Result of evaluating a rule before final action resolution."""

    rule_code: str
    outcome: RuleOutcome
    triggers: tuple[EnvironmentalTrigger, ...] = ()
    tradeoffs: tuple[DecisionTradeoff, ...] = ()
    blocking_conditions: tuple[BlockingCondition, ...] = ()
    safety: SafetyAssessment | None = None

    def __post_init__(self) -> None:
        if not self.rule_code.strip():
            raise ValueError("rule_code must not be empty")
        if self.outcome is RuleOutcome.BLOCKED and not self.blocking_conditions:
            raise ValueError("blocked rule result requires a blocking condition")


@dataclass(frozen=True, slots=True)
class ThermalComfortAssessment:
    """Independent thermal findings; this contract does not select an action."""

    indoor_state: IndoorTemperatureState
    outdoor_effect: OutdoorThermalEffect
    opening_suitability: ThermalOpeningSuitability
    rule_results: tuple[EnvironmentalRuleResult, ...]
    reason_codes: tuple[str, ...]
    input_quality: tuple[InputQuality, ...]

    def __post_init__(self) -> None:
        if len(set(self.reason_codes)) != len(self.reason_codes):
            raise ValueError("thermal reason codes must be unique")
        if len({item.rule_code for item in self.rule_results}) != len(
            self.rule_results
        ):
            raise ValueError("thermal rule results must have unique rule codes")


@dataclass(frozen=True, slots=True)
class HumidityComfortAssessment:
    """Independent humidity findings; no future room state or action is inferred."""

    indoor_state: IndoorHumidityState
    outdoor_effect: HumidityEffect
    indoor_humidity_ratio_g_kg: float | None
    outdoor_humidity_ratio_g_kg: float | None
    lower_reference_humidity_ratio_g_kg: float | None
    upper_reference_humidity_ratio_g_kg: float | None
    pressure_hpa: float | None
    pressure_estimated: bool
    rule_results: tuple[EnvironmentalRuleResult, ...]
    reason_codes: tuple[str, ...]
    input_quality: tuple[InputQuality, ...]

    def __post_init__(self) -> None:
        if len(set(self.reason_codes)) != len(self.reason_codes):
            raise ValueError("humidity reason codes must be unique")
        if len({item.rule_code for item in self.rule_results}) != len(
            self.rule_results
        ):
            raise ValueError("humidity rule results must have unique rule codes")


@dataclass(frozen=True, slots=True)
class Co2VentilationAssessment:
    """Independent CO2 demand and trend diagnostics, without action selection."""

    status: Co2MonitoringStatus
    demand_active: bool | None
    trend: Co2Trend
    indoor_co2_ppm: float | None
    trend_delta_ppm: float | None
    rule_results: tuple[EnvironmentalRuleResult, ...]
    reason_codes: tuple[str, ...]
    input_quality: tuple[InputQuality, ...]
    trend_input_quality: InputQuality | None = None

    def __post_init__(self) -> None:
        if len(set(self.reason_codes)) != len(self.reason_codes):
            raise ValueError("CO2 reason codes must be unique")
        if len({item.rule_code for item in self.rule_results}) != len(
            self.rule_results
        ):
            raise ValueError("CO2 rule results must have unique rule codes")


class DecisionDisposition(str, Enum):
    RECOMMENDED = "recommended"
    NO_CHANGE = "no_change"
    BLOCKED = "blocked"
    INSUFFICIENT_DATA = "insufficient_data"


@dataclass(frozen=True, slots=True)
class RuleDecisionResult:
    """Rule-based recommendation, distinct from observed window state."""

    action: RecommendationAction
    disposition: DecisionDisposition
    primary_reason_code: str
    reason_codes: tuple[str, ...]
    blocking_conditions: tuple[BlockingCondition, ...]
    unresolved_triggers: tuple[EnvironmentalTrigger, ...]
    ventilation_duration_minutes: int | None
    urgent: bool
    input_quality: tuple[InputQuality, ...]
    evaluated_at: datetime
    window_state: WindowState
    room_id: str = ""
    tradeoffs: tuple[DecisionTradeoff, ...] = ()
    evaluated_rule_results: tuple[EnvironmentalRuleResult, ...] = ()
    safety_assessment: SafetyAssessment | None = None
    forecast_assessment: ForecastSafetyAssessment | None = None
    temporal_reason_codes: tuple[str, ...] = ()
    ventilation_session_active: bool = False
    ventilation_session_confirmed: bool = False
    ventilation_session_started_at: datetime | None = None
    ventilation_session_expires_at: datetime | None = None
    ventilation_session_total_minutes: int = 0

    def __post_init__(self) -> None:
        if not self.primary_reason_code.strip():
            raise ValueError("primary_reason_code must not be empty")
        if (
            not self.reason_codes
            or self.reason_codes[0] != self.primary_reason_code
            or len(set(self.reason_codes)) != len(self.reason_codes)
        ):
            raise ValueError(
                "reason_codes must be unique and start with primary_reason_code"
            )
        if self.ventilation_duration_minutes is not None and (
            isinstance(self.ventilation_duration_minutes, bool)
            or not isinstance(self.ventilation_duration_minutes, int)
            or self.ventilation_duration_minutes <= 0
        ):
            raise ValueError("ventilation duration must be a positive integer")
        if (self.action is RecommendationAction.VENTILATE) != (
            self.ventilation_duration_minutes is not None
        ):
            raise ValueError("only VENTILATE may have a required duration")
        if self.disposition is DecisionDisposition.RECOMMENDED:
            if self.action is RecommendationAction.NONE:
                raise ValueError("a recommended result must have an actionable action")
        elif self.action is not RecommendationAction.NONE:
            raise ValueError(
                "blocked, insufficient, and no-change results must use NONE"
            )
        if (
            self.disposition is DecisionDisposition.BLOCKED
            and not self.blocking_conditions
        ):
            raise ValueError("blocked result requires a blocking condition")
        if (
            self.disposition is DecisionDisposition.INSUFFICIENT_DATA
            and not self.unresolved_triggers
        ):
            raise ValueError("insufficient-data result requires an unresolved trigger")
        if (
            not isinstance(self.evaluated_at, datetime)
            or self.evaluated_at.tzinfo is None
            or self.evaluated_at.utcoffset() is None
        ):
            raise ValueError("evaluated_at must be timezone-aware")
        if not isinstance(self.window_state, WindowState):
            raise ValueError("window_state must be a WindowState")
        if self.safety_assessment is not None and not isinstance(
            self.safety_assessment, SafetyAssessment
        ):
            raise ValueError("safety_assessment must be a SafetyAssessment")
        if self.forecast_assessment is not None and not isinstance(
            self.forecast_assessment, ForecastSafetyAssessment
        ):
            raise ValueError("forecast_assessment must be a ForecastSafetyAssessment")
        if self.ventilation_session_confirmed and not self.ventilation_session_active:
            raise ValueError("confirmed ventilation session must be active")
        if self.ventilation_session_total_minutes < 0:
            raise ValueError("ventilation session duration must not be negative")
        for value in (
            self.ventilation_session_started_at,
            self.ventilation_session_expires_at,
        ):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise ValueError(
                    "ventilation session timestamps must be timezone-aware"
                )
        if len({item.rule_code for item in self.evaluated_rule_results}) != len(
            self.evaluated_rule_results
        ):
            raise ValueError("evaluated rule results must have unique rule codes")


@dataclass(frozen=True, slots=True)
class TemporalTriggerState:
    """Persisted activation/recovery timestamps for one independent demand."""

    code: str
    active_since: datetime | None = None
    recovery_since: datetime | None = None

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError("trigger code must not be empty")
        if self.active_since is None:
            raise ValueError("trigger active_since must not be empty")
        for value in (self.active_since, self.recovery_since):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise ValueError("trigger timestamps must be timezone-aware")


@dataclass(frozen=True, slots=True)
class TemporalPolicyConfiguration:
    """Explicit temporal thresholds and ventilation-session limits."""

    activation_persistence: timedelta = timedelta(0)
    recovery_persistence: timedelta = timedelta(minutes=2)
    recommendation_stability: timedelta = timedelta(minutes=2)
    default_session_duration_minutes: int = DEFAULT_VENTILATION_DURATION_MINUTES
    extension_minutes: int = 5
    maximum_session_duration_minutes: int = 30
    minimum_reopening_interval: timedelta = timedelta(minutes=5)

    def __post_init__(self) -> None:
        for name, value in (
            ("activation_persistence", self.activation_persistence),
            ("recovery_persistence", self.recovery_persistence),
            ("recommendation_stability", self.recommendation_stability),
            ("minimum_reopening_interval", self.minimum_reopening_interval),
        ):
            if not isinstance(value, timedelta) or value < timedelta(0):
                raise ValueError(f"{name} must be a non-negative timedelta")
        for name, value in (
            ("default_session_duration_minutes", self.default_session_duration_minutes),
            ("extension_minutes", self.extension_minutes),
            ("maximum_session_duration_minutes", self.maximum_session_duration_minutes),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if (
            self.default_session_duration_minutes
            > self.maximum_session_duration_minutes
        ):
            raise ValueError("maximum session duration must cover the default duration")


@dataclass(frozen=True, slots=True)
class DecisionMemory:
    """Per-room temporal state; physical state remains sensor-confirmed."""

    room_id: str
    last_action: RecommendationAction | None = None
    last_action_started_at: datetime | None = None
    trigger_states: tuple[TemporalTriggerState, ...] = ()
    candidate_action: RecommendationAction | None = None
    candidate_since: datetime | None = None
    ventilation_started_at: datetime | None = None
    ventilation_deadline: datetime | None = None
    ventilation_max_deadline: datetime | None = None
    ventilation_total_minutes: int = 0
    ventilation_confirmed: bool = False
    pending_recommendation_since: datetime | None = None
    pending_recommendation_trigger_codes: tuple[str, ...] = ()
    expired_recommendation_trigger_codes: tuple[str, ...] = ()
    reopen_after: datetime | None = None
    last_window_state: WindowState = WindowState.UNKNOWN
    awaiting_reopen: bool = False

    def __post_init__(self) -> None:
        if not self.room_id.strip():
            raise ValueError("room_id must not be empty")
        if self.last_action is not None and not isinstance(
            self.last_action, RecommendationAction
        ):
            raise ValueError("last_action must be a RecommendationAction")
        if self.candidate_action is not None and not isinstance(
            self.candidate_action, RecommendationAction
        ):
            raise ValueError("candidate_action must be a RecommendationAction")
        if isinstance(self.ventilation_total_minutes, bool) or not isinstance(
            self.ventilation_total_minutes, int
        ):
            raise ValueError("ventilation_total_minutes must be an integer")
        for value in (
            self.last_action_started_at,
            self.candidate_since,
            self.ventilation_started_at,
            self.ventilation_deadline,
            self.ventilation_max_deadline,
            self.pending_recommendation_since,
            self.reopen_after,
        ):
            if value is not None and (
                value.tzinfo is None or value.utcoffset() is None
            ):
                raise ValueError("decision memory timestamps must be timezone-aware")
        if self.ventilation_total_minutes < 0:
            raise ValueError("ventilation_total_minutes must not be negative")
        if not isinstance(self.last_window_state, WindowState):
            raise ValueError("last_window_state must be a WindowState")
        if (self.candidate_action is None) != (self.candidate_since is None):
            raise ValueError("candidate action and timestamp must be set together")
        if self.ventilation_started_at is None:
            if (
                any(
                    value is not None
                    for value in (
                        self.ventilation_deadline,
                        self.ventilation_max_deadline,
                    )
                )
                or self.ventilation_total_minutes
                or self.ventilation_confirmed
            ):
                raise ValueError("inactive session cannot contain active session state")
        elif (
            self.ventilation_deadline is None
            or self.ventilation_max_deadline is None
            or self.ventilation_deadline < self.ventilation_started_at
            or self.ventilation_deadline > self.ventilation_max_deadline
            or self.ventilation_total_minutes <= 0
        ):
            raise ValueError("active session memory is incomplete")
        if len(set(self.pending_recommendation_trigger_codes)) != len(
            self.pending_recommendation_trigger_codes
        ) or len(set(self.expired_recommendation_trigger_codes)) != len(
            self.expired_recommendation_trigger_codes
        ):
            raise ValueError("recommendation trigger codes must be unique")
        if len({item.code for item in self.trigger_states}) != len(self.trigger_states):
            raise ValueError("trigger memory codes must be unique")
        if any(
            not isinstance(item, TemporalTriggerState) for item in self.trigger_states
        ):
            raise ValueError("trigger states must be TemporalTriggerState values")


@dataclass(frozen=True, slots=True)
class TemporalDecision:
    """Action after temporal policy, plus updated memory and next clock tick."""

    decision: RuleDecisionResult
    memory: DecisionMemory
    next_evaluation_at: datetime | None

    def __post_init__(self) -> None:
        if self.next_evaluation_at is not None and (
            self.next_evaluation_at.tzinfo is None
            or self.next_evaluation_at.utcoffset() is None
        ):
            raise ValueError("next_evaluation_at must be timezone-aware")


@dataclass(frozen=True, slots=True)
class DiagnosticTraceEntry:
    """Stable diagnostic identifier with optional non-sensitive detail."""

    code: str
    detail: str = ""

    def __post_init__(self) -> None:
        if not self.code.strip():
            raise ValueError("trace code must not be empty")
