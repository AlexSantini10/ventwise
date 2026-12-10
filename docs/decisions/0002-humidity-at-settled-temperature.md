# ADR 0002: Judge humidity at the settled temperature; no comfort close without contacts

Status: accepted

## Context

The humidity objective recomputed the relative humidity after an exchange at the
fully mixed temperature. The thermal objective already charges for that
cooling, so the cooling was counted twice, and cold, dry outdoor air looked
humidifying: a 22.1 °C / 68 % room with 3.3 °C / 88 % outside (5.3 against
13.3 g/m³) scored a brief ventilation at −0.51 and was never advised to air.

In rooms without window contacts the candidates also included `close`. Opening
fully is strongly negative in winter, so `close` scored its mirror image and
always outranked a small positive `ventilate`, although the engine cannot know
whether the window is open and no airing session can start without contacts.

## Decision

- After an exchange with fraction `f` the relative humidity is evaluated at
  `max(mixed, min(indoor, target))`: the room is assumed to be brought back
  towards the comfort target, never above its starting temperature.
- With `unknown` / `no_contacts` the comfort candidates are `open` and
  `ventilate` only. Safety hazards still close the window.

## Alternatives considered

- Evaluate at the indoor temperature: simplest and most generous, but it
  assumes perfect reheating and lowered the documented full-opening example
  from 2.38 to 0.87.
- Keep the mixed temperature and lower the humidity weight: leaves the double
  count in place.

## Consequences

- Winter ventilation against a humid room is advised; a dry heated room, a
  more humid outdoor air and hot, humid summer air are still not.
- The estimate remains directional. It over-estimates the benefit in a room
  that is not heated.
- Rooms without contacts no longer receive a comfort `close`. The stabilizer's
  reversal lockout and hold are now reached only through a physical transition
  or a hazard; they are covered by stabilizer-level tests.
