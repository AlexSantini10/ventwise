# ADR 0003: A separate air-quality section for CO₂ and moisture

Status: accepted

## Context

CO₂ and humidity were terms inside the comfort benefit. CO₂ could be cancelled
by a thermal cost and needed valid outdoor temperature; a rapid humidity rise
(a shower) could not be recognised at all because the engine saw one instant.
Comfort is about "inside or outside is more comfortable"; air quality is about
"this room needs fresh air".

## Decision

- Add an air-quality section per room, with its own advice (`air`), reason and
  score, produced by `air.py`. CO₂ moves out of comfort entirely; comfort keeps
  its humidity objective.
- Needs: CO₂ ≥ threshold; indoor RH ≥ 65 % (high humidity); indoor absolute
  humidity up ≥ 2 g/m³ in 15 minutes at RH ≥ 55 % (surge). Moisture needs only
  apply when the outdoor air is drier by at least 1 g/m³. Each need is latched
  with hysteresis.
- The engine keeps the last 30 minutes of indoor absolute humidity per room
  (not persisted).
- While a window is open and a need persists, comfort does not ask to close it
  and an advised airing is not ended, for at most 30 minutes.
- The adapter exposes the section as two sensors per room, notifies it as an
  independent stream, and the global recommendation shows the most urgent advice
  across both sections.

## Alternatives considered

- Keep CO₂ and humidity in the comfort score with a larger weight: still
  coupled to thermal cost and unable to see a rise over time.
- One merged recommendation with new reasons: smaller public change, but the
  two kinds of advice cannot be read or notified separately.

## Consequences

- New public entities, notification keys and reasons; translations for all
  locales.
- Without contacts the engine cannot know whether a window is open, so the
  extension rules do not apply there.
- The thresholds are engine constants, not user options (YAGNI); they can be
  exposed later.
- A need that persists after a closed airing is advised again; delivery
  cooldown limits the notifications.
