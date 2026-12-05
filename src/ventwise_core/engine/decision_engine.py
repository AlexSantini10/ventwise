"""Deterministic orchestration for independent environmental rules."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Mapping

from ..domain.constants import (
    DEFAULT_CO2_THRESHOLD_PPM,
    DEFAULT_COMFORT_BAND_C,
    DEFAULT_TARGET_HUMIDITY_PERCENT,
    DEFAULT_TARGET_TEMPERATURE_C,
    DEFAULT_VENTILATION_DURATION_MINUTES,
)
from ..domain.decision_contracts import DecisionSnapshot
from ..domain.input_validation import validate_decision_inputs
from ..domain.rule_contracts import (
    Co2VentilationConfiguration,
    DecisionConfiguration,
    DecisionInputField,
    DecisionInputs,
    ForecastSafetyConfiguration,
    HumidityComfortConfiguration,
    RuleDecisionResult,
    RuleInputMeasurement,
    SafetyPolicyConfiguration,
    DecisionMemory,
    TemporalDecision,
    TemporalPolicyConfiguration,
    ThermalComfortConfiguration,
    WindowState,
)
from .co2_evaluator import evaluate_co2_ventilation
from .forecast_safety_evaluator import evaluate_forecast_safety
from .humidity_evaluator import evaluate_humidity_comfort
from .safety_evaluator import evaluate_safety
from .thermal_evaluator import evaluate_thermal_comfort
from .decision_resolver import resolve_environmental_decision
from .temporal_policy import apply_temporal_policy


@dataclass(frozen=True, slots=True)
class DecisionConfig:
    """Explicit settings for the deterministic environmental rules."""

    target_temperature_c: float = DEFAULT_TARGET_TEMPERATURE_C
    comfort_band_c: float = DEFAULT_COMFORT_BAND_C
    minimum_temperature_difference_c: float = 1.0
    target_humidity_percent: float = DEFAULT_TARGET_HUMIDITY_PERCENT
    humidity_comfort_band_percent: float = 5.0
    minimum_humidity_ratio_difference_g_kg: float = 0.5
    allow_pressure_fallback: bool = True
    ventilation_duration_minutes: int = DEFAULT_VENTILATION_DURATION_MINUTES
    forecast_safety_buffer_minutes: int | None = None
    co2_enabled: bool = False
    co2_threshold_ppm: float = DEFAULT_CO2_THRESHOLD_PPM
    freshness_seconds: int = 300
    forecast_freshness_seconds: int = 900
    safety_policies: SafetyPolicyConfiguration = SafetyPolicyConfiguration()
    temporal_policy: TemporalPolicyConfiguration = TemporalPolicyConfiguration()

    def __post_init__(self) -> None:
        if not isinstance(self.safety_policies, SafetyPolicyConfiguration):
            raise ValueError("safety_policies must be a SafetyPolicyConfiguration")
        if not isinstance(self.temporal_policy, TemporalPolicyConfiguration):
            raise ValueError("temporal_policy must be a TemporalPolicyConfiguration")
        if not isinstance(self.allow_pressure_fallback, bool):
            raise ValueError("allow_pressure_fallback must be a bool")
        for name, value in (
            ("freshness_seconds", self.freshness_seconds),
            ("forecast_freshness_seconds", self.forecast_freshness_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")


class DecisionEngine:
    """Evaluate each room independently and return only room-level decisions."""

    def __init__(self, config: DecisionConfig | None = None) -> None:
        self.config = config or DecisionConfig()
        self.thermal_config = ThermalComfortConfiguration(
            target_temperature_c=self.config.target_temperature_c,
            comfort_band_c=self.config.comfort_band_c,
            minimum_temperature_difference_c=self.config.minimum_temperature_difference_c,
        )
        self.humidity_config = HumidityComfortConfiguration(
            target_relative_humidity_percent=self.config.target_humidity_percent,
            comfort_band_percent=self.config.humidity_comfort_band_percent,
            minimum_humidity_ratio_difference_g_kg=self.config.minimum_humidity_ratio_difference_g_kg,
            allow_pressure_fallback=self.config.allow_pressure_fallback,
        )
        self.co2_config = Co2VentilationConfiguration(
            enabled=self.config.co2_enabled,
            threshold_ppm=self.config.co2_threshold_ppm,
        )
        self.forecast_config = ForecastSafetyConfiguration(
            ventilation_duration_minutes=self.config.ventilation_duration_minutes,
            safety_buffer_minutes=self.config.forecast_safety_buffer_minutes,
            forecast_freshness=timedelta(
                seconds=self.config.forecast_freshness_seconds
            ),
        )

    def evaluate(self, snapshot: DecisionSnapshot) -> tuple[RuleDecisionResult, ...]:
        """Return independent per-room decisions; no household action is selected."""

        if not isinstance(snapshot, DecisionSnapshot):
            raise ValueError("snapshot must be a DecisionSnapshot")
        results = []
        for room in sorted(snapshot.rooms, key=lambda item: (item.room_id, item.name)):
            inputs = self._validated_inputs(room, snapshot)
            safety = evaluate_safety(
                inputs,
                self.config.safety_policies,
                max_observation_age=timedelta(seconds=self.config.freshness_seconds),
            )
            forecast = evaluate_forecast_safety(
                snapshot.outdoor.forecast_series
                or (
                    (snapshot.outdoor.forecast,)
                    if snapshot.outdoor.forecast is not None
                    else None
                ),
                snapshot.evaluated_at,
                safety,
                inputs.window_state,
                self.forecast_config,
                self.config.safety_policies,
                required=snapshot.outdoor.safety_evidence_configured,
            )
            co2 = evaluate_co2_ventilation(
                inputs,
                self.co2_config,
                max_observation_age=timedelta(seconds=self.config.freshness_seconds),
            )
            humidity_config = self.humidity_config
            if room.target_humidity_percent is not None:
                humidity_config = replace(
                    humidity_config,
                    target_relative_humidity_percent=room.target_humidity_percent,
                )
            thermal_config = self.thermal_config
            if room.target_temperature_c is not None:
                thermal_config = replace(
                    thermal_config,
                    target_temperature_c=room.target_temperature_c,
                )
            humidity = evaluate_humidity_comfort(inputs, humidity_config)
            thermal = evaluate_thermal_comfort(inputs, thermal_config)
            results.append(
                replace(
                    resolve_environmental_decision(
                        safety,
                        forecast,
                        co2,
                        humidity,
                        thermal,
                        inputs,
                    ),
                    room_id=room.room_id,
                )
            )
        return tuple(results)

    def evaluate_temporally(
        self,
        snapshot: DecisionSnapshot,
        memory_by_room: Mapping[str, DecisionMemory] | None = None,
    ) -> tuple[TemporalDecision, ...]:
        """Resolve actions with persisted per-room temporal policy state."""

        if memory_by_room is not None and not isinstance(memory_by_room, Mapping):
            raise ValueError("memory_by_room must be a mapping")
        memories = memory_by_room or {}
        return tuple(
            apply_temporal_policy(
                decision,
                memories.get(decision.room_id),
                self.config.temporal_policy,
            )
            for decision in self.evaluate(snapshot)
        )

    def _validated_inputs(self, room, snapshot):
        outdoor = snapshot.outdoor
        measurements_by_field = (
            (DecisionInputField.INDOOR_TEMPERATURE, room.temperature_c),
            (DecisionInputField.OUTDOOR_TEMPERATURE, outdoor.temperature_c),
            (DecisionInputField.INDOOR_HUMIDITY, room.humidity_percent),
            (DecisionInputField.OUTDOOR_HUMIDITY, outdoor.humidity_percent),
            (DecisionInputField.OUTDOOR_PRESSURE, outdoor.pressure_hpa),
            (DecisionInputField.INDOOR_CO2, room.co2_ppm),
            (DecisionInputField.OUTDOOR_CONDITION, outdoor.weather_condition),
            (DecisionInputField.OUTDOOR_WIND_SPEED, outdoor.wind_speed_m_s),
            (DecisionInputField.OUTDOOR_WIND_GUST, outdoor.wind_gust_m_s),
        )
        measurements = tuple(
            RuleInputMeasurement(field, observation)
            for field, observation in measurements_by_field
            if observation is not None
        )
        configured = {
            DecisionInputField.INDOOR_TEMPERATURE,
            DecisionInputField.OUTDOOR_TEMPERATURE,
            *(
                field
                for field, observation in measurements_by_field
                if observation is not None
            ),
        }
        if outdoor.safety_evidence_configured:
            for field, mode in (
                (
                    DecisionInputField.OUTDOOR_CONDITION,
                    self.config.safety_policies.severe_weather,
                ),
                (
                    DecisionInputField.OUTDOOR_CONDITION,
                    self.config.safety_policies.rain_snow,
                ),
                (
                    DecisionInputField.OUTDOOR_WIND_SPEED,
                    self.config.safety_policies.wind,
                ),
                (
                    DecisionInputField.OUTDOOR_WIND_GUST,
                    self.config.safety_policies.gust,
                ),
            ):
                if mode.value == "blocking":
                    configured.add(field)

        window_state = (
            WindowState.OPEN
            if room.window_open and room.window_open.value is True
            else WindowState.CLOSED
            if room.window_open and room.window_open.value is False
            else WindowState.UNKNOWN
            if room.window_contact_configured
            else WindowState.NOT_CONFIGURED
        )
        validated = validate_decision_inputs(
            DecisionInputs(
                room_id=room.room_id,
                evaluated_at=snapshot.evaluated_at,
                window_state=window_state,
                measurements=measurements,
            ),
            DecisionConfiguration(
                configured_inputs=frozenset(configured),
                max_observation_age=timedelta(seconds=self.config.freshness_seconds),
                ventilation_duration_minutes=self.config.ventilation_duration_minutes,
                co2_enabled=self.config.co2_enabled,
            ),
        )
        return validated
