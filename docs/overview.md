# Project Overview

VentWise is a Home Assistant integration that gives explainable, advisory
recommendations for indoor ventilation. It evaluates thermal, moisture, and
optional CO2 needs against supported outdoor observations and explicit
operational/weather constraints.

The pure Python core is independent of Home Assistant and uses ordered
categorical rules instead of scores. Each room is evaluated independently;
window sessions are based on observed contacts and explicit timestamps.
Notification delivery is separate from the environmental decision.

VentWise is installable through HACS, configured through Home Assistant UI,
and does not actuate windows or execute user automations. See the
[master specification](decision-engine/master-specification.md) for the
normative behavior and limitations.
