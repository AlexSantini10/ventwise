# Physical foundations and limits

All equations describe directional exchange under stated assumptions; they do not predict a room's future state without calibrated air flow, volume and source terms. Celsius, hPa, g/kg dry air, g/m³ moist air, ppm and seconds are canonical units. Reject nonfinite or physically impossible inputs. Derived values inherit the least reliable input quality.

## Temperature and moisture

For well-mixed air with exchange flow `Q` (m³/s) and room volume `V` (m³), a simplified sensible-air balance is `dT_i/dt = (Q/V)(T_o - T_i) + H/(rho*c_p*V)`. Without `Q`, `V`, heat gains `H`, envelope transfer and thermal mass, only the sign of the ventilation term is known: `sign(T_o-T_i)`. If `T_o=T_i` within measurement uncertainty, thermal contribution is indeterminate. This excludes a numeric cooling/warming time prediction.

Relative humidity is `RH=100 p_v/p_ws(T)`. Vapor pressure is `p_v=RH/100 × p_ws(T)`. Humidity ratio is `w=0.621945 p_v/(p-p_v)` kg/kg dry air, valid for `0≤p_v<p` and a compatible moist-air ideal-gas approximation. Absolute humidity is approximately `rho_v=216.7 p_v/(T+273.15)` g/m³ when `p_v` is hPa and `T` Celsius. `w` is the conserved mixing variable preferred for comparing moisture at different temperatures; equal RH at different temperatures does not imply equal water content. At a changed temperature with unchanged `w`, recompute `p_v=pw/(0.621945+w)` and `RH=100 p_v/p_ws(T)`. Thus cooling can raise RH even if ventilation removes water vapor. If pressure is absent, any standard-pressure calculation is marked estimated and cannot silently resolve a close decision near a boundary.

The current Magnus saturation equation (`6.112 exp(17.62T/(243.12+T))` hPa) is an approximation over liquid water. Near/below freezing, ice reference and equation choice matter; no universal accuracy tolerance is claimed. Product decisions use uncertainty intervals from sensor specifications where available. If intervals overlap a boundary, direction is unknown rather than forced by rounding. Numeric comparison tolerance must come from measurement resolution and validated model error, not an unexplained epsilon.

## CO2

Well-mixed single-zone balance: `V dC_i/dt = Q(C_o-C_i)+G`, with consistent concentration units and source `G`. Ventilation's dilution term is negative only when `C_o<C_i`; absent outdoor CO2, the usual low-outdoor assumption must be explicitly marked estimated. Occupancy/source `G` and `Q` are unknown here, so neither a fixed ppm reduction nor a guaranteed time-to-target is valid. CO2 is an indoor-air proxy, not a universal health diagnosis.

## Observation uncertainty

For any comparison `x_o-x_i`, propagate sensor and normalization ranges conservatively: `[x_o_low-x_i_high, x_o_high-x_i_low]`. A strict positive or negative sign requires the full interval to stay on one side of zero. Missing/stale/invalid input cannot establish a beneficial sign or clear a protective weather gate. Estimated inputs may support a labeled, lower-confidence advisory only under an explicit product rule. No probabilistic confidence is fabricated.

## Primary technical sources

- [NIST Engineering Metrology Toolbox: saturation vapor pressure formulations](https://emtoolbox.nist.gov/wavelength/documentation.asp) supports temperature-dependent vapor pressure and the need to identify the formula used.
- [US Department of Energy test procedure, Appendix X1](https://www.govinfo.gov/content/pkg/CFR-2024-title10-vol3/pdf/CFR-2024-title10-vol3-part430-subpartB-appX1.pdf) defines RH and saturation pressure in an official psychrometric procedure.
- [NIST CO2 demand-controlled ventilation study](https://tsapps.nist.gov/publication/get_pdf.cfm?pub_id=860846) derives single-zone CO2 mass balance and its assumptions.
- [CDC/NIOSH ventilation FAQ](https://www.cdc.gov/niosh/ventilation/faq/index.html/) cautions against a single CO2 target for all spaces and occupancies.

The exact saturation formula, validated temperature range, sensor tolerances and pressure fallback policy remain phase 2 decisions; product thresholds are not physical constants.

## Phase 2 implementation note

`src/ventwise_core/calculations/physical_effects.py` uses the existing liquid-water Magnus formula and humidity-ratio calculation, with an explicit `PressureBasis`. At 20 C the selected formula yields about 23.326 hPa saturation pressure; other accepted formulations yield slightly different values. The supported calculation domain is -80 to 70 C, inherited from the existing psychrometric primitive, and is a software validity range rather than a recommended room target. Missing pressure uses 1013.25 hPa with `ESTIMATED` status; invalid or stale pressure is rejected. Pressure uncertainty is not yet propagated into humidity-ratio intervals, so a near-boundary moisture result with estimated/uncertain pressure must remain qualified and cannot be treated as a definitive decision input. The new functions return directional contributions only and have no flow, time-to-target or net room-state predictions.
