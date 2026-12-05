# Standalone engine evaluator

`ventwise_core` is the canonical, dependency-free VentWise decision package.
Home Assistant imports the same top-level package that local tools execute;
there is no second decision-engine implementation in the integration.
Local tools can evaluate the engine without Docker, Home Assistant, a database,
or an HA profile.

## Input

The evaluator accepts a JSON object with:

- `evaluated_at`: ISO-8601 timestamp;
- `config`: fields from `DecisionConfig`;
- `rooms`: normalized observations and room targets;
- `outdoor`: normalized outdoor observations and safety configuration.

Every observation contains `value`, `unit`, `observed_at`, and `source_id`.
Optional quality fields are `validity`, `availability`, `freshness_seconds`,
`quality_reason`, and `provenance`.

## CLI

From the repository root:

```powershell
$env:PYTHONPATH = "src"
python -m ventwise_core scenario.json
Get-Content scenario.json | python -m ventwise_core
```

The output is stable JSON containing `schema_version`, `config`,
`normalized_input`, and independent `room_results`. The current schema is
`ventwise.rules.v1`. Localized presentation strings are not part of the
comparison contract.

Each room result exposes exactly one environmental action (`open`,
`ventilate`, `close`, or `none`), ordered reason codes, independent rule
assessments, and input-quality information. No scores, ranked candidates, or
aggregate action are produced.

Home Assistant diagnostics expose the same normalized snapshot and core
result, together with per-room `delivered_result`. Quiet hours, cooldown,
channel availability, and stability filter notifications only. Parity is
compared between standalone and Home Assistant room results, not between core
evaluation and notification delivery.
