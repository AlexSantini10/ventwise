"""Standalone, deterministic VentWise decision core."""

from .domain.decision_contracts import (
    AggregateDecisionResult,
    Availability,
    CandidateScores,
    OptionEvaluationContext,
    DecisionOption,
    ComfortObservation,
    DataQualitySummary,
    DecisionRuntimeContext,
    DecisionOutdoor,
    ExternalConditions,
    DecisionResult,
    DecisionRoom,
    DecisionSnapshot,
    ForecastObservation,
    Observation,
    RecommendationAction,
    RecommendationSummary,
    RoomObservation,
    SourceReading,
    RoomProfile,
    RoomGuardrailState,
    RoomRecommendation,
    SeasonMode,
    TraceEntry,
    ExpectedEffect,
    OptionEligibility,
    OptionEvaluation,
    Validity,
)
from .engine.decision_engine import DecisionConfig, DecisionEngine
from .engine.safety_evaluator import evaluate_safety
from .engine.forecast_safety_evaluator import evaluate_forecast_safety
from .engine.thermal_evaluator import evaluate_thermal_comfort
from .engine.humidity_evaluator import evaluate_humidity_comfort
from .engine.co2_evaluator import evaluate_co2_ventilation
from .domain.baseline import BaselineAssessment, BaselineState
from .domain.impacts import ImpactEstimate
from .domain.objectives import ObjectiveAssessment, ObjectiveContribution
from .engine.baseline_assessor import DefaultBaselineAssessor
from .engine.heuristic_impact_estimator import HeuristicImpactEstimator
from .domain.results import CandidateAssessment, SelectionResult
from .domain.rule_contracts import (
    BlockingCondition,
    Co2MonitoringStatus,
    Co2Trend,
    Co2VentilationAssessment,
    Co2VentilationConfiguration,
    DecisionConfiguration,
    DecisionDisposition,
    DecisionInputs,
    DecisionInputField,
    DecisionMemory,
    DecisionTradeoff,
    DiagnosticTraceEntry,
    EnvironmentalRuleResult,
    EnvironmentalTrigger,
    HumidityComfortAssessment,
    HumidityComfortConfiguration,
    ForecastSafetyConfiguration,
    ForecastSafetyAssessment,
    ForecastRestriction,
    HumidityEffect,
    IndoorHumidityState,
    IndoorTemperatureState,
    InputQuality,
    OutdoorThermalEffect,
    RuleDecisionResult,
    RuleInputMeasurement,
    RuleOutcome,
    SafetyAssessment,
    SafetyPolicyConfiguration,
    SafetyPolicyMode,
    SafetyStatus,
    ThermalComfortAssessment,
    ThermalComfortConfiguration,
    ThermalOpeningSuitability,
    ValidatedDecisionInputs,
    WindowState,
)
from .domain.input_validation import validate_decision_configuration, validate_decision_inputs
from .engine.candidate_selector import HighestNetBenefitSelector
from .engine.objective_registry import (
    CarbonDioxideObjective,
    MoistureExchangeObjective,
    ObjectiveRegistry,
    ThermalComfortObjective,
)
from .engine.evaluation_pipeline import (
    DecisionOptionGenerator,
    OptionEligibilityPolicy,
    ExpectedEffectEstimator,
    DecisionOptionScorer,
)
from .calculations.psychrometrics import (
    DEFAULT_PRESSURE_HPA,
    absolute_humidity_g_m3,
    humidity_ratio_g_kg,
    humidity_ratio_g_kg_from_relative_humidity,
    moisture_exchange_direction,
    pressure_hpa_or_default,
    perceived_temperature_c,
    relative_humidity_percent_from_absolute,
    relative_humidity_percent_from_humidity_ratio,
    saturation_vapor_pressure_hpa,
    vapor_pressure_hpa,
)
from .serialization.json_codec import (
    SCHEMA_VERSION,
    aggregate_result_to_dict,
    config_to_dict,
    evaluate_scenario,
    result_to_dict,
    snapshot_from_dict,
    snapshot_to_dict,
)

__all__ = [
    "ComfortObservation", "AggregateDecisionResult", "Availability",
    "CandidateScores", "DataQualitySummary", "DecisionConfig",
    "OptionEvaluationContext", "DecisionOption", "ExpectedEffect",
    "OptionEligibility", "OptionEvaluation", "DecisionOptionGenerator",
    "OptionEligibilityPolicy", "ExpectedEffectEstimator", "DecisionOptionScorer",
    "DecisionRuntimeContext", "DecisionEngine", "DecisionOutdoor",
    "BaselineAssessment", "BaselineState", "ImpactEstimate",
    "ObjectiveAssessment", "ObjectiveContribution", "ObjectiveRegistry",
    "BlockingCondition", "DecisionConfiguration", "DecisionDisposition",
    "ForecastSafetyConfiguration", "ForecastSafetyAssessment", "ForecastRestriction",
    "Co2MonitoringStatus", "Co2Trend", "Co2VentilationAssessment", "Co2VentilationConfiguration",
    "DecisionInputs", "DecisionInputField", "DecisionMemory", "DecisionTradeoff",
    "DiagnosticTraceEntry", "EnvironmentalRuleResult", "EnvironmentalTrigger",
    "HumidityComfortAssessment", "HumidityComfortConfiguration", "HumidityEffect", "IndoorHumidityState",
    "IndoorTemperatureState", "InputQuality", "OutdoorThermalEffect",
    "RuleDecisionResult", "RuleInputMeasurement", "RuleOutcome",
    "SafetyAssessment", "SafetyPolicyConfiguration", "SafetyPolicyMode", "SafetyStatus", "ValidatedDecisionInputs", "WindowState",
    "ThermalComfortAssessment", "ThermalComfortConfiguration", "ThermalOpeningSuitability",
    "validate_decision_configuration", "validate_decision_inputs",
    "evaluate_safety", "evaluate_forecast_safety", "evaluate_thermal_comfort", "evaluate_humidity_comfort", "evaluate_co2_ventilation",
    "ThermalComfortObjective", "MoistureExchangeObjective", "CarbonDioxideObjective",
    "DefaultBaselineAssessor", "HeuristicImpactEstimator",
    "CandidateAssessment", "SelectionResult", "HighestNetBenefitSelector",
    "ExternalConditions", "DecisionResult", "DecisionRoom",
    "DecisionSnapshot", "ForecastObservation", "Observation",
    "RecommendationAction", "RecommendationSummary", "RoomObservation",
    "SourceReading", "RoomProfile", "RoomGuardrailState", "RoomRecommendation", "SeasonMode",
    "TraceEntry", "Validity", "DEFAULT_PRESSURE_HPA",
    "absolute_humidity_g_m3", "humidity_ratio_g_kg",
    "humidity_ratio_g_kg_from_relative_humidity", "moisture_exchange_direction",
    "pressure_hpa_or_default", "perceived_temperature_c",
    "relative_humidity_percent_from_absolute",
    "relative_humidity_percent_from_humidity_ratio",
    "saturation_vapor_pressure_hpa", "vapor_pressure_hpa",
    "SCHEMA_VERSION", "aggregate_result_to_dict", "config_to_dict",
    "evaluate_scenario", "result_to_dict", "snapshot_from_dict",
    "snapshot_to_dict",
]
