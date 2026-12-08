# Notifications

Notifications are an **adapter concern**. The core decides what to advise; the
notification policy only decides whether that already-computed advice may be
*delivered* now. Quiet hours, cooldown, stability and duplicate suppression
never change a room's recommendation entity — only delivery.

The pure policy is `custom_components/ventwise/application/notifications/policy.py`
(`evaluate_delivery`); the coordinator plans deliveries after every committed
engine step.

## Evaluation order

For each room with an active advice other than `none`, the first matching rule
suppresses delivery:

| # | Rule | Suppressed as |
|---|---|---|
| 1 | Active advice is `none` | `no_recommendation` |
| 2 | Notifications disabled, or no channel configured | `notification_channel` |
| 3 | Same action, reason and severity as the last delivered | `duplicate` |
| 4 | The room's other stream (comfort/air) already notified this action within the cooldown (safety and immediate bypass) | `covered` |
| 5 | Quiet hours active (safety may bypass, see below) | `quiet_hours` |
| 6 | Advice stable for less than the stability window | `stability` |
| 7 | Cooldown active | `cooldown` |
| 8 | Advice score below the minimum score | `minimum_score` |

Rules 6 and 7 do not apply to **safety** advice or to **immediate** advice
(`airing_complete`): those are delivered as soon as they appear.

## Markers and duplicates

Each room has one marker: the last delivered action, reason, severity band and
time. Two advices are equivalent when action, reason and severity match.
Severity comes from the advice score: `normal` below 0.55, `elevated` from 0.55
to below 0.75, `urgent` from 0.75.

Equivalent advice is suppressed even after the cooldown; the user is told again
only when something about the advice changed. The cooldown additionally holds
back non-urgent changes of reason or severity. The cooldown is bypassed by:

- a different action (after the stability window);
- safety advice;
- immediate advice.

The marker is **reserved** when delivery is planned and **rolled back** if the
send fails, so a retry is possible and several engine steps cannot produce
duplicates while a notifier is slow. Markers survive restarts in `Store`.

## Stability window vs. the engine stabilizer

Two different mechanisms with similar names:

| | Stabilizer (core) | Stability window (adapter) |
|---|---|---|
| Purpose | Stop the *advice itself* from flip-flopping | Stop a brief advice from becoming a *notification* |
| Scope | Per room, reversals only | Per room, all non-immediate advice |
| Defaults | Lockout 30 min, hold 5 min | 10 min |
| Affects entities | Yes | No |

## Quiet hours and safety

Quiet hours (default 22:00–07:00 when enabled) suppress delivery only. Safety
notifications ignore stability and cooldown but, by default, still respect
quiet hours. **Allow safety notifications during quiet hours** lets urgent
safety alerts through overnight. Identical safety alerts remain deduplicated.

## Channels

- Notify-service targets resolved from the selected devices.
- Home Assistant persistent notifications, one per room, replaced in place.

Delivery runs in Home Assistant **background tasks**; a hanging or failing
notifier is logged and never blocks state updates or setup.

## Manual and debug requests

- **Receive recommendation now** evaluates the current state and sends it
  informationally, ignoring stability and cooldown. If nothing is advised it
  says so. It always posts a persistent notification.
- **Debug mode** adds per-room buttons that send a forced open or close notice
  for testing automations. They bypass delivery timing and do not suppress later
  real advice.

## Diagnostics

With the diagnostic level set to *diagnostic*, VentWise raises a persistent
notice when no room is enabled or the outdoor data is unavailable, and dismisses
it when the condition clears.

## Text

Each room has two independent notification streams: **comfort** and **air
quality** (CO₂ and moisture). They have their own duplicate, cooldown and
stability tracking and their own persistent notice, so a CO₂ advice is not
suppressed by a recent comfort advice, nor the other way round. The same
delivery filters above apply to both.

When both streams of a room pass the filters with the **same action** in the
same step (for example both `ventilate`), only one notice is sent, with the more
specific air-quality text. Both markers are reserved and both are rolled back if
the send fails. The two streams can become eligible in different steps, so the
rule is not limited to one step: once one stream has notified an action, the
other stream stays silent for that same action (it records its marker without
sending, so it does not fire either when the cooldown expires) until the action
changes. Different actions (for example comfort `open`, air `ventilate`)
stay two notices.

Notification text is localised from `translations/notifications/<language>.json`
(`de`, `en`, `es`, `fr`, `it`, `ru`, `zh-hans`); English is the fallback.
Every advice reason has a message, including `airing_complete` and the
air-quality reasons `co2_ventilation`, `humidity_high` and `humidity_surge`.
