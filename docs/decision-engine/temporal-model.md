# Temporal model

## State and events

Per room, persist `observed_window_state` with timestamp/quality, `strategy` (`IDLE`, `SUSTAINED`, `BOUNDED`), session start, pending transition and last accepted recommendation. Notification markers are separate. Evaluation uses an injected timezone-aware instant; readings in the future or older than their configured freshness interval are not current. A forecast has separate fetch time and valid time. Wall-clock jump/restart must not extend an expired session.

Events: source update, contact change, forecast update, scheduled recheck, configuration change and restart. Every accepted opening starts a recheck obligation. A bounded session ends at the earlier of verified protection/worsening, configured endpoint, or explicit user stop; expiration triggers evaluation even without a sensor update. If contact confirms closed, clear an active session. Without contact, preserve “unverified” and never report that the physical window changed.

## Anti-oscillation

Transitions based on small sensor changes require a configured deadband derived from sensor uncertainty and a stability window. A pending action starts when its full evidence becomes true; any contrary or stale evidence resets it. A protection close bypasses ordinary hold and notification cooldown. A lockout must never suppress a verified protective close. After restart, persisted times are checked against the injected clock; invalid/future timestamps are discarded with a trace. Stability and cooldown are different: stability controls environmental recommendation transitions if configured; cooldown controls only notification delivery. Do not freeze an invalid previous environmental recommendation merely to avoid notification churn.

No arbitrary duration, hold, deadband or lockout is established in phase 1; each must be a named product parameter justified by sensor characteristics, user preference or observed behavior. Acceptance tests use symbolic configured intervals and exact boundary instants.
