"""Named defaults and limits for the state engine."""

from datetime import timedelta

from .model import Signal

DEFAULT_TARGET_TEMPERATURE_C = 22.0
DEFAULT_TARGET_HUMIDITY_PERCENT = 50.0
DEFAULT_COMFORT_BAND_C = 1.0
DEFAULT_MEANINGFUL_BENEFIT = 0.35
DEFAULT_WINNER_MARGIN = 0.05
DEFAULT_WIND_PREFERENCE_M_S = 4.0
DEFAULT_WIND_BLOCK_M_S = 12.0
DEFAULT_GUST_BLOCK_M_S = 15.0
DEFAULT_PRECIPITATION_BLOCK_PERCENT = 60.0
DEFAULT_CO2_THRESHOLD_PPM = 1000.0
DEFAULT_VENTILATE_MINUTES = 10
DEFAULT_SETTLE_SECONDS = 5
DEFAULT_HOLD_SECONDS = 5 * 60
DEFAULT_LOCKOUT_SECONDS = 30 * 60

FORECAST_MAX_AGE = timedelta(minutes=75)
FORECAST_LOOKAHEAD = timedelta(hours=2)
FORECAST_ENTRY_SPAN = timedelta(hours=1)
FUTURE_SKEW = timedelta(seconds=60)

VENTILATE_EXCHANGE_FACTOR = 0.25
# Weight of the thermal distance left on the opposite side of the target after
# an exchange, and the moisture gain between which that extra weight fades out
# (nothing below the start, fully gone at the end).
OVERSHOOT_WEIGHT = 2.0
OVERSHOOT_RELIEF_START = 0.10
OVERSHOOT_RELIEF_FULL = 0.30
HUMIDITY_BAND_PERCENT = 10.0
HUMIDITY_SCALE_PERCENT = 10.0
# Moisture is judged asymmetrically. Air that is merely dry is a comfort matter
# and counts for less; humid air counts in full and, above the mould threshold,
# counts several times more because it endangers the building, not just comfort.
HUMIDITY_DRY_WEIGHT = 0.5
HUMIDITY_MOULD_RISK_PERCENT = 65.0
HUMIDITY_MOULD_RISK_WEIGHT = 2.0
MOISTURE_DEADBAND_G_M3 = 0.1
WIND_OPEN_BONUS_PER_M_S = 0.02
SESSION_RESTORE_TOLERANCE = timedelta(minutes=2)

# Air-quality needs (CO2 and moisture), independent of the comfort objective.
AIR_HUMIDITY_HIGH_PERCENT = 65.0
AIR_HUMIDITY_RELEASE_PERCENT = 60.0
AIR_HUMIDITY_SURGE_G_M3 = 2.0
AIR_HUMIDITY_SURGE_MIN_RH_PERCENT = 55.0
AIR_HUMIDITY_SURGE_WINDOW = timedelta(minutes=15)
AIR_OUTDOOR_DRIER_MARGIN_G_M3 = 1.0
AIR_CO2_RELEASE_FRACTION = 0.9
AIR_MAX_EXTENSION = timedelta(minutes=30)
HUMIDITY_HISTORY = timedelta(minutes=30)

MIN_COMFORT_TEMPERATURE_C = 18.0
MAX_COMFORT_TEMPERATURE_C = 26.0
COMFORT_OUTDOOR_REFERENCE_C = 20.0
COMFORT_ADJUSTMENT_LIMIT_C = 2.0

SEVERE_WEATHER_TOKENS = ("thunder", "lightning", "storm", "hail", "tornado", "hurricane", "blizzard")
FORECAST_HAZARD_TOKENS = ("rain", "pouring", "thunder", "lightning", "storm", "hail", "tornado", "hurricane", "blizzard")

# Maximum age of the last confirmation per signal. Contacts are event-driven
# and have no age limit; they are judged only by availability.
MAX_AGE: dict[Signal, timedelta] = {
    Signal.INDOOR_TEMPERATURE: timedelta(hours=2),
    Signal.INDOOR_HUMIDITY: timedelta(hours=2),
    Signal.CO2: timedelta(minutes=30),
    Signal.OUTDOOR_TEMPERATURE: timedelta(hours=3),
    Signal.OUTDOOR_HUMIDITY: timedelta(hours=3),
    Signal.OUTDOOR_PRESSURE: timedelta(hours=3),
    Signal.WIND: timedelta(hours=1),
    Signal.GUST: timedelta(hours=1),
    Signal.WEATHER: timedelta(hours=3),
}

# Physically plausible ranges (inclusive) per numeric signal.
PLAUSIBLE_RANGE: dict[Signal, tuple[float, float]] = {
    Signal.INDOOR_TEMPERATURE: (-90.0, 70.0),
    Signal.OUTDOOR_TEMPERATURE: (-90.0, 70.0),
    Signal.INDOOR_HUMIDITY: (0.0, 100.0),
    Signal.OUTDOOR_HUMIDITY: (0.0, 100.0),
    Signal.OUTDOOR_PRESSURE: (300.0, 1100.0),
    Signal.WIND: (0.0, 150.0),
    Signal.GUST: (0.0, 150.0),
    Signal.CO2: (0.0, 100000.0),
}
