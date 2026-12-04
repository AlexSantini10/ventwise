# VentWise User Guide

VentWise is a Home Assistant custom integration that suggests when opening or
closing windows may improve indoor comfort. It is beta software and provides
recommendations only: always check the actual conditions before acting. Read
the [safety notice](NOTICE.md) before using it in a real home.

## Before You Start

You need a working Home Assistant installation and at least one Home Assistant
`weather` entity. For useful room-level recommendations, prepare one indoor
temperature sensor for each room you want to configure. Humidity, CO2, and
window contacts are optional.

VentWise does not directly open or close windows, change a thermostat, execute
Home Assistant automations, or replace a safety, weather-protection, or
security system. If you want an action to happen automatically, create and
maintain that Home Assistant automation yourself using VentWise's recommendation
entities.

## Install with HACS

This is the easiest installation method when HACS is already installed.

[![Add VentWise to HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=AlexSantini10&repository=ventwise&category=integration)

1. Open the button from a device and browser that can reach your Home Assistant instance.
2. Let HACS add or open the VentWise custom repository.
3. Select **Download** and choose the latest stable release.
4. Restart Home Assistant if HACS asks you to do so.
5. Go to **Settings > Devices & services > Add integration**, search for **VentWise**, and complete the setup.

VentWise can be installed this way before it appears in HACS's public catalogue.
HACS still asks for your confirmation; the button never installs or restarts
anything silently.

## Manual Installation

Use this method when you do not use HACS.

1. Download `ventwise.zip` from the [latest GitHub release](https://github.com/AlexSantini10/ventwise/releases/latest).
2. In your Home Assistant configuration directory, create this path if it does not already exist:

   ```text
   custom_components/ventwise/
   ```

3. Extract the contents of `ventwise.zip` directly into that `ventwise` directory.
4. Restart Home Assistant.
5. Add **VentWise** from **Settings > Devices & services > Add integration**.

The Home Assistant configuration directory is commonly `/config` on Home
Assistant OS, the directory mounted as `/config` for Container installations,
and `~/.homeassistant` for Home Assistant Core. Use the directory configured
for your own installation if it differs.

## First Setup

The setup form asks for a weather entity, a comfort temperature and humidity
target, display units, and notification channels. Notification delivery defaults
off for new entries. Ordinary recommendations use the documented fixed
persistence behavior; there is no user stability or score setting.

After initial setup, open **Configure** on the VentWise integration to add a
room. Give it a clear name and select its indoor temperature and humidity
sensors. The **Rooms** screen lists saved rooms followed by **Add room**. Select
a saved room to edit or remove it; each room change is saved immediately, and
removal always requires explicit confirmation. **Done** closes the screen
without making another change.
If your room has door or window contacts, select them in the room form as well.
VentWise treats the room as open when any selected contact is open, and only
asks you to open or close windows when that action has not already happened.
The room's **Window state** entity shows whether contacts are open, closed,
unknown, or not configured. A recommendation never confirms that a contact
changed.

VentWise reads each source sensor's Home Assistant `unit_of_measurement` and
converts supported units to its canonical calculation units. After selecting
the entities, the configuration flow shows a separate **Sensor units** step:
valid units are preselected, while missing or unrecognised units must be chosen
before the configuration can be saved. The global temperature and wind-speed
settings control the units used for manual values and displayed VentWise
entities; source-unit selections remain per sensor.

Every configuration save uses Home Assistant's config-entry reload path:
VentWise reloads the runtime, refreshes the coordinator, and updates its
entities from the saved settings. A disabled, removed, or unavailable source
therefore cannot remain valid in the dashboard after the reload completes.

This applies to every user setting exposed by VentWise, including comfort,
units, weather sources, room sensors, CO₂, rooms, overrides, notifications,
quiet hours, and thresholds. The same reload path is used by switches, number
controls, and time controls on the VentWise devices. Changes made by the source
sensors themselves are different: those are delivered through the coordinator's
normal Home Assistant state-event refresh path.

To use indoor CO₂ for a room, select its optional CO₂ sensor and enable **Use
CO₂ for this room**. The room's CO₂ entity is then shown in ppm and contributes
to recommendations when it reaches the configured global threshold. Clear the
sensor selector to remove the source; VentWise keeps the room's derived CO₂
entity but clears its source binding. It then reports the entity as unconfigured
until a new source is selected, without deleting the original Home Assistant
sensor. The same rule applies to optional humidity and window-contact entities.

## Everyday Use

VentWise exposes an aggregate recommendation and one recommendation sensor per
room. A room recommendation has state `open`, `ventilate`, `close`, or `none`;
attributes explain the rule, active needs, physical effects, constraints,
assumptions, missing/stale data, window state, and any observed session.
Temperature, humidity, CO???, outdoor context, and window contacts are exposed
only as readings; the integration no longer publishes a score or inferred
comfort/psychrometric proxies.

Ordinary recommendations use the fixed 60-second temporal persistence.
Protective stops bypass ordinary stabilization. A bounded `ventilate` strategy
uses a maximum five-minute precautionary cap, not an estimated optimal airing
time. Elapsed duration is shown only when opening was observed by a configured
contact. Without contact, advice remains conditional and VentWise does not
claim an observed session or duration.

Configure comfort targets, room overrides, notification channels, cooldown,
and quiet hours from **Configure**. Notification filters never alter the
environmental recommendation. Protective close notifications bypass ordinary
persistence, cooldown, and quiet hours, while still respecting disabled
notifications and unavailable channels.

### Receive a recommendation now

The VentWise device includes a **Receive recommendation now** button. Use it
when you want an immediate answer to “what is best right now?”
It refreshes the available weather and room data and sends the current advice
through enabled notification channels. It does not change recommendation
persistence or fabricate a window/session observation. The notification is informational
and contains no action that VentWise can use to execute a Home Assistant
automation.

### Build your own Home Assistant automation

Use the room recommendation sensor as the trigger for any action you want to
automate. Its state is one of `open`, `close`, `ventilate`, or `none`; the
sensor attributes contain the applied rule, reason, needs, impacts, constraints,
and input quality used by the decision. For example, an automation can trigger when
`sensor.<room>_recommendation` changes to `open`, then apply its own safety
conditions and actions:

```yaml
alias: VentWise open-window reminder
triggers:
  - trigger: state
    entity_id: sensor.bedroom_recommendation
    to: "open"
conditions:
  - condition: state
    entity_id: binary_sensor.bedroom_window
    state: "off"
actions:
  - action: notify.mobile_app_phone
    data:
      title: VentWise
      message: Open the bedroom window when convenient.
```

The entity ID and actions are examples owned by the user. VentWise does not
store, validate, or execute that automation.

## Update

With HACS, open VentWise in HACS and select **Update** when an update is
available, then restart Home Assistant if requested. With manual installation,
download the newer `ventwise.zip`, replace the integration files in
`custom_components/ventwise/`, and restart Home Assistant.

Back up your Home Assistant configuration before a manual update. VentWise
migrates supported config entries to version 8. This release removes legacy
score settings, entity IDs, and session markers. Review dashboards and
automations that used those fields. See the [migration guide](decision-engine/migration.md).
If a migration cannot be performed safely, the problem is reported in the
Home Assistant logs.

## Remove VentWise

1. Remove the VentWise integration entry from **Settings > Devices & services**.
2. If you used HACS, remove VentWise from HACS as well.
3. For a manual installation, delete only `custom_components/ventwise/` from
   your Home Assistant configuration directory.
4. Restart Home Assistant.

Removing the integration stops its recommendations. Review any automations,
dashboards, or notifications that refer to VentWise entities after removal.

## Get Help or Report a Problem

VentWise records setup failures, notification-delivery failures, and changes
in the availability of the data it needs in the Home Assistant log. Normal
recommendation changes, a disabled integration, and optional forecast data are
not errors. Log entries are deliberately limited to diagnostic context and do
not include credentials or sensor values, but Home Assistant logs can still
contain personal information from other integrations.

For a problem that is already visible, open **Settings > System > Logs** and
look for `VentWise` or `custom_components.ventwise`. Home Assistant retains a
short list of recent warnings and errors there, with a full raw log available
from the same page.

For a problem that needs more detail:

1. Go to **Settings > Devices & services**, open the VentWise integration, and
   use the three-dot menu to select **Enable debug logging**.
2. Reproduce the problem once, noting the approximate time.
3. Return to the same menu, select **Disable debug logging**, then download or
   copy the relevant log entries from **Settings > System > Logs**.

If the integration menu is unavailable, temporarily add this to
`configuration.yaml`, restart Home Assistant, reproduce the problem, then
remove the entry (or change it back to `warning`) and restart again:

```yaml
logger:
  logs:
    custom_components.ventwise: debug
```

Open a [GitHub issue](https://github.com/AlexSantini10/ventwise/issues) with:

- VentWise and Home Assistant versions;
- the weather and room sensor types involved, without their real names;
- clear steps to reproduce, expected behavior, actual behavior, and the time
  it occurred; and
- only the relevant, sanitized VentWise log lines and traceback.

Never publish credentials, access tokens, exact address information, device
identifiers, entity IDs that reveal personal details, complete configuration
files, or an unfiltered full Home Assistant log.
