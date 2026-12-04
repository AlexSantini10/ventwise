# Physical models, assumptions, and limits

**Purpose:** define the physical facts that may inform a directional ventilation recommendation. These equations do not estimate a room outcome unless the required flow, volume, sources, mixing and boundary data are measured or calibrated. Product limits/defaults are listed separately in the master and are not physical constants.

## 1. Canonical quantities and evidence

| Quantity | Symbol | Core unit | Input validity |
|---|---|---|---|
| Dry-bulb temperature | `T` | degC (convert to K for ideal-gas equations) | finite; calculation-specific temperature range; include sensor uncertainty |
| Relative humidity | `phi` | percent at the domain boundary; convert to fraction in equations | finite and in [0, 100]; RH is temperature-dependent |
| Total/local absolute pressure | `p` | Pa | supported atmospheric interval 10,000–120,000 Pa; distinguish local station pressure from sea-level corrected pressure |
| Water-vapor partial pressure | `p_v` | Pa | 0 <= p_v < p |
| Humidity ratio | `w` | kg water / kg dry air | nonnegative; pressure and saturation formulation explicit |
| CO2 mole/volume fraction | `C` | ppmv | finite nonnegative ppmv and correct source/unit |
| Airflow and zone volume | `Q`, `V` | m3/s, m3 | not currently measured by ordinary VentWise inputs; without them do not predict rate |

The isolated implementation is in `src/ventwise_core/domain/physical_contracts.py` and `src/ventwise_core/calculations/psychrometrics_v2.py` / `physical_effects.py`. Each derived effect retains evidence status and assumption provenance as well as a value interval or direction. Derived quality cannot exceed the least reliable required input. `ESTIMATED` remains distinguishable from measured input. Do not assign arbitrary probabilistic confidence. The pre-existing `psychrometrics.py` remains unchanged for the active legacy path during this incremental phase.

Canonical pressure is local absolute pressure in Pa; a sea-level corrected pressure is not interchangeable. `EnvironmentState` requires pressure-reference metadata whenever measured or estimated pressure is supplied; `PressureBasis` only accepts `LOCAL_ABSOLUTE` evidence. The reference fallback `101325 Pa` is marked `ESTIMATED` and must not be described as a measurement. CO2 assumptions remain `ESTIMATED` evidence with explicit provenance; missing outdoor CO2 is unknown unless the approved assumption is deliberately supplied while indoor CO2 is enabled.

## 2. Sensible heat exchange

For a well-mixed zone of volume `V`, dry-air density `rho`, heat capacity `c_p`, ventilation airflow `Q`, and net internal/envelope sensible heat flow `H`, a simplified air-temperature balance is:

```text
rho * c_p * V * dT_i/dt = rho * c_p * Q * (T_o - T_i) + H
dT_i/dt = (Q/V) * (T_o - T_i) + H/(rho*c_p*V)
```

The ventilation contribution has direction `sign(T_o - T_i)` if `Q > 0` and adequate mixing is assumed. The engine does not know `Q`, `V`, heat gains, thermal mass, stratification, window geometry or airflow reversal; therefore it can classify only directional contribution, not magnitude, rate or time-to-target. `T_o = T_i` within combined uncertainty is `NEUTRAL/UNKNOWN` according to configured deadband, not a benefit. Outdoor apparent temperature is not the dry-bulb exchange term.

For a cooling need, lower outdoor dry-bulb temperature tends to reduce indoor air temperature; for warming, higher outdoor dry-bulb tends to increase it. Whether that contribution is acceptable depends on the configured target and operational bounds. Comfort band, severe need, operational limit, margin and deadband are product choices, not derived from this equation.

## 3. Psychrometrics and humidity

### 3.1 State conversion

Relative humidity is the ratio of water-vapor partial pressure to saturation water-vapor pressure at the same dry-bulb temperature and pressure (ASHRAE Fundamentals, Ch. 1):

```text
p_v = phi * p_ws(T)                 (ideal-mixture approximation)
w   = epsilon * p_v / (p - p_v)
epsilon = M_water / M_dry_air ~= 0.621945
```

`w` is mass water per mass dry air. It is the more appropriate first comparison for moisture content across different air temperatures; equal RH at different temperatures does not mean equal water content. A saturation formulation that includes moist-air enhancement factors is more accurate than the simplified ideal-mixture relation; document which formulation the implementation uses and the chosen reference phase.

Absolute humidity (vapor density), when useful for display only, may be approximated as:

```text
rho_v [g/m3] ~= 216.7 * p_v[hPa] / (T[degC] + 273.15)
```

This approximation is not interchangeable with humidity ratio and must not drive moisture comparisons when pressure is available.

### 3.2 Saturation formula and freezing convention

The implementation uses ASHRAE Fundamentals Chapter 1 SI saturation pressure: IAPWS-IF97 Equation (5) over liquid water for `T >= 0 degC`, and IAPWS 2008 Equation (6) over ice for `T < 0 degC`. The equations return kPa/Pa as specified by ASHRAE; code uses Pa. Exactly 0 degC uses the water branch; below zero uses ice. This is a declared computation convention based on the reference phase, not a claim that subfreezing atmospheric droplets are always ice. The implementation narrows the source domain to `-80 <= T <= 70 degC` and rejects out-of-range values. The prior liquid-water Magnus fit remains only in the legacy module and is not used by replacement-core moisture effects.

### 3.3 Moisture transfer direction and coupled RH

Under a well-mixed dry-air basis, the ventilation term in the humidity-ratio balance is:

```text
M_da * d(w_i)/dt = m_dot_da * (w_o - w_i) + G_w
```

where `M_da` is zone dry-air mass, `m_dot_da` is dry-air mass flow and `G_w` is net indoor water-vapor generation/removal. If `w_o < w_i`, ventilation tends to remove airborne water vapor; if `w_o > w_i`, it tends to add it. Without flow and source terms, only this contribution's sign is available.

RH must be recomputed at the resulting temperature for a state comparison. For an idealized adiabatic mixing path at common pressure, let `a` be the outdoor dry-air mass fraction (`0 <= a <= 1`):

```text
w(a)=(1-a)*w_i+a*w_o
h(a)=(1-a)*h_i+a*h_o
h(T,w) ~= 1.006*T + w*(2501 + 1.86*T)
T(a) = (h(a) - 2501*w(a)) / (1.006 + 1.86*w(a))
p_v(w,p) = p*w / (epsilon + w)
phi(T,w,p) = p_v(w,p) / p_ws(T)
```

Enthalpy `h` is kJ/kg dry air, `T` is degC, and `w` is kg/kg dry air. The relation is an ideal moist-air approximation. At common pressure, evaluate the local `a -> 0+` direction (analytic derivative or numerically verified equivalent) for both `w(a)` and `phi(a)`. A humidity-only recommendation requires both moisture contribution and local RH response to support the active need within meaningful tolerances. An ambiguous/inconsistent response is `CONDITIONAL/UNKNOWN`, not an established humidity benefit. Also compute RH of outdoor air hypothetically brought to current indoor temperature at unchanged `w` as a separate moisture-exchange diagnostic; if it conflicts with the local mixing response, expose both, and do not treat the diagnostic as a prediction. A cold outdoor exchange can lower `w` while increasing RH as temperature falls; warm low-RH outdoor air can contain more water than cool high-RH indoor air. A hypothetical mixture outside the valid domain or supersaturated is conditional/unknown. No fixed outdoor fraction is mapped to minutes and this path predicts neither room trajectory nor actual exchange.

## 4. CO2 dilution

For a well-mixed zone, volume `V`, ventilation flow `Q`, indoor concentration `C_i`, outdoor concentration `C_o` and indoor generation/removal `G`:

```text
V * dC_i/dt = Q * (C_o - C_i) + G
```

With `C_o < C_i` and `Q > 0`, the ventilation contribution is toward dilution. If outside concentration is absent, master policy allows an explicit ambient reference (`450 ppm`) only as an estimated assumption. Do not substitute it as a sensor measurement or guarantee a resulting indoor value. Unknown occupancy/generation, flow, imperfect mixing and sensor placement prevent numeric reduction/time claims. CO2 indicates aspects of occupancy/ventilation in context; it is not a universal IAQ, infection, or health criterion.

## 5. Uncertainty, comparison tolerances and boundaries

For independent bounded readings `x_i in [i_l,i_u]`, `x_o in [o_l,o_u]`, the difference interval is:

```text
[x_o - x_i] = [o_l - i_u, o_u - i_l]
```

Only a strictly positive interval establishes a positive direction; only a strictly negative interval establishes a negative direction. If it overlaps zero or the configured deadband, classify as `NEUTRAL` or `UNKNOWN` according to whether the entire range is within a known neutral band. Never round across the boundary. If correlation is known, preserve it; otherwise do not assume canceling sensor error.

For psychrometric outputs, propagate bounded intervals through temperature, RH and pressure by evaluating monotonic endpoint combinations. A missing or not-configured pressure may use the master reference pressure `101325 Pa` only with `ESTIMATED` provenance; this is a point reference without an asserted sensor uncertainty interval. A supplied pressure interval is propagated. Invalid, stale or disabled configured pressure is not replaced by that default. If estimated-pressure moisture evidence overlaps a decision boundary, the physical effect is `UNKNOWN` for that comparison.

Product comparison tolerances: temperature impact deadband `0.5 degC`, humidity-ratio deadband `0.5 g/kg_da`, RH comparison tolerance `3 percentage points`, CO2 dilution deadband `100 ppm`; see master section 7. These are engineering/product settings, not claims about all sensor accuracy. A known device accuracy supersedes generic comparison assumptions only through a documented combination rule. Entry/exit hysteresis is distinct from measurement uncertainty and from notification cooldown.

Equality must be deterministic and tested. A hard constraint expressed as “at or beyond” is inclusive; strict direction requires interval separation. For any master threshold whose comparator is not explicit, define it in `decision-policy.md` before implementation rather than inherit a language/enum ordering accident.

## 6. Applicability and exclusions

- Ideal-gas/moist-air equations assume a single representative state and ordinary atmospheric conditions; ASHRAE's full equations include enhancement/reference details.
- Well-mixed single-zone balance ignores multizone transfer, leakage distribution, buoyancy, wind-driven flow, thermal storage, HVAC conditioning, filtration/chemical sinks and changing occupancy unless separately measured/modelled.
- A window recommendation does not establish outdoor pollutant, pollen, smoke or allergen safety unless a validated configured source/rule exists. Rain/wind/weather rules are exposure policies, not structural guarantees.
- No uncalibrated ML, air-change prediction, dynamic thermal model, mold/condensation diagnosis, optimal control, or guaranteed IAQ result is part of phase 1.

## 7. Primary sources checked

These sources were checked against the equations and caveats above on 2026-12-04. Technical sources support physical relationships, not VentWise's product thresholds.

- [ASHRAE Handbook—Fundamentals, Chapter 1: Psychrometrics (SI)](https://handbook.ashrae.org/handbooks/F25/SI/F25_Ch01/F25_Ch01_si.aspx): defines humidity ratio, water/ice saturation, RH, moist-air relationships and the role of pressure. Basis for `epsilon ~= 0.621945` and humidity-ratio treatment.
- [ASHRAE Handbook—Fundamentals, Chapter 16: Ventilation and Infiltration](https://handbook.ashrae.org/handbooks/F25/IP/F25_Ch16/F25_Ch16_ip.aspx): single-zone contaminant balance and explicit well-mixed/source/removal assumptions; air-change rates require measurement/flow data.
- [NIST, Persily (2020), “Quit Blaming ASHRAE Standard 62.1 for 1000 ppm CO2”](https://www.nist.gov/publications/quit-blaming-ashrae-standard-621-1000-ppm-co2): CO2 criteria must be interpreted with building type and occupancy; no universal ASHRAE indoor CO2 limit.
- [CDC/NIOSH, Ventilation FAQs, CO2 question](https://www.cdc.gov/niosh/ventilation/faq/): explains CO2 as a context-dependent ventilation/occupancy indicator and limitations from calibration, placement, mixing and occupancy.
- [EPA, Biological Contaminants and Indoor Air Quality](https://www.epa.gov/indoor-air-quality-iaq/biological-contaminants-and-indoor-air-quality): outdoor conditions (pollution/pollen/extreme temperature/humidity) can make ventilation inappropriate; lower outdoor RH does not ensure lower outdoor moisture at different temperatures.
- [WHO Housing and Health Guidelines, indoor cold](https://www.who.int/publications/i/item/9789241550376): 18 degC is a proposed cold-season reference for general populations in temperate/cold climates; not a universal VentWise comfort or device safety threshold.
- [EnergyPlus Engineering Reference, Infiltration and Ventilation](https://bigladdersoftware.com/epx/docs/24-1/engineering-reference/infiltration-ventilation.html): airflow inputs feed zone heat balance; supports why airflow cannot be inferred from a window command.

## 8. Required physical acceptance checks

Independent calculation fixtures verify units, saturation pressure, humidity ratio, vapor pressure, RH recomputation, pressure handling, water/ice branch, interval propagation and directional signs. ASHRAE's standard-pressure table gives saturation pressure `2.3392 kPa` at 20 C and `0.87257 kPa` at 5 C, and `0.61121 kPa` at 0 C. With `101.325 kPa`, ideal-mixture equations give about `0.007263 kg/kg_da` for 20 C/50% RH and `0.004858 kg/kg_da` for 5 C/90% RH. The water/ice reference fixture at -10 C is about `0.2599 kPa`. Numeric test tolerance is limited by the published table precision plus floating-point rounding; the configured decision comparison tolerance remains separate. Equality, just-inside, just-outside and uncertainty-overlap cases are required. No test asserts a realized temperature/RH/CO2 change from unmeasured ventilation flow.

### Phase 2 implementation boundary

The core exposes moisture-ratio contribution and the local relative-humidity derivative on the idealized adiabatic mixing path as separate `PhysicalEffect` values. The derivative is evaluated analytically for the mixing balance, with a one-sided numerical derivative of `ln(p_ws)` at the selected water/ice branch. The finite-difference step is numerical only. Any non-point input interval for this coupled derivative currently returns `UNKNOWN` rather than claiming that endpoint sampling bounds a nonlinear path. Supersaturation is retained by the psychrometric conversion and is never clipped; a supersaturated hypothetical mixture is not evidence of an achievable room state.

### Phase 3 implementation boundary

The phase 3 evaluator is implemented as an isolated pure core in `engine/rule_engine.py`. It exposes indoor-only need assessment, independent physical impact assessment, explicit safety/operational constraint assessment, per-room decisions and deterministic multi-room aggregation. It does not import Home Assistant or the legacy scoring engine and is not connected to the active runtime. Static acceptance scenarios are implemented as independent expected-result tests before policy implementation; scenario DE-033 was corrected with a documented specification rationale because its expected interval is wholly within the configured neutral band.

Humidity recommendations require both the humidity-ratio effect and coupled relative-humidity effect to support the requested direction. Missing optional observations remain diagnostic and do not invalidate unrelated assessments. Forecast checks accept explicitly timestamped forecast points; the evaluator does not interpolate between points or infer unobserved coverage. Product-specific default weather severities and assessment bands are explicit policy configuration, not universal physical limits. Phase 4 owns session continuation and temporal transitions; phase 5 owns Home Assistant integration and legacy removal.
