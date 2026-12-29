# Skylight Calendar for Home Assistant

[![Validate](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/validate.yml/badge.svg)](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/validate.yml)
[![Tests](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/tests.yml/badge.svg)](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/tests.yml)

A Home Assistant custom integration (installable through HACS) that shows your Skylight
grocery and to-do lists as Home Assistant **to-do lists**. You can view each list, add items,
check them off or back on, rename them, and delete them, from the Home Assistant app, the
**To-do lists** panel, dashboards, automations or Assist ("add milk to my Grocery List").
It also shows your Skylight **calendar** in Home Assistant's Calendar panel.

Changes made in the Skylight app or on the frame show up in Home Assistant within about a minute.

> Unofficial: this uses Skylight's private app API through
> [pyskylight](https://pypi.org/project/pyskylight/). Skylight can change that API at any time.

## What you get

- One to-do entity per Skylight list, e.g. `todo.skylight_grocery_list`, `todo.skylight_costco`.
- The entity's state is the number of unchecked items.
- Supported actions: add, check off / uncheck, rename, delete, and **Clear completed**
  (deletes every checked-off item in one request; this removes them from Skylight too).
- Lists you create in Skylight later appear automatically.
- Calendars that mirror Skylight's colors and profiles (read-only). Home Assistant colors whole
  calendars rather than single events, so Skylight's profiles and categories become calendars,
  created in their Skylight color, and **every event is shown in exactly one of them**, so you can
  show them all in the Calendar panel without duplicates:
  - one per family-member profile, e.g. `calendar.skylight_alex`. An event for several people goes in the
    first person's calendar (in Skylight's profile order) with everyone named in the title,
    e.g. "Pageant rehearsal (Alex, Sam)";
  - one per other Skylight category (e.g. a synced team schedule) for its events that have no
    person assigned;
  - **Other events** for events with neither;
  - **All events** with every event, for automations. It is hidden by default; if you
    show it in the Calendar panel, every event appears twice.

  A calendar's state is **on** while one of its events is happening, and its attributes describe
  the current or next event, so it works with calendar triggers in automations. You can change a
  calendar's color in its entity settings.
- If Skylight stops accepting your password, Home Assistant asks you to sign in again.

## Requirements

- Home Assistant 2025.2 or newer, with [HACS](https://hacs.xyz/) installed.
- A Skylight account **with a password**. If you only sign in with Google or Apple, set a
  password first with "Forgot password" on the Skylight login screen.

## Install with HACS

1. In Home Assistant, open **HACS**, then the **⋮** menu (top right) → **Custom repositories**.
2. Repository: `https://github.com/bmmiller/ha-skylight-calendar`, Type: **Integration** → **Add**.
3. Search HACS for **Skylight Calendar**, open it and select **Download**.
4. Restart Home Assistant.
5. Go to **Settings → Devices & services → Add integration**, search for **Skylight Calendar**,
   and sign in with your Skylight email and password. If your account has several households,
   choose one.

### Manual install (without HACS)

Copy `custom_components/skylight_calendar` from this repository into your Home Assistant
`config/custom_components/` folder, restart, then add the integration as in step 5.

## Settings

- **Sync the Skylight calendar** (on by default): creates the calendar entities described above.
  Set it while adding the integration, or later under **Settings → Devices & services →
  Skylight Calendar → Configure**. Turning it off stops fetching calendar data and removes the
  calendar entities together with any settings you gave them (names, colors, hidden state);
  turning it back on recreates them in their Skylight colors. Lists are always synced.
- **Checked-off items to show per list** (default 50, under **Configure**): Skylight keeps every
  checked-off item, and a list with thousands of them opens slowly. Home Assistant shows the
  unchecked items plus the most recently added checked-off ones, up to this number (0 hides
  them). **Clear completed** only deletes the checked-off items that are shown.

## Using it

- **To-do lists panel** (sidebar): open *Grocery List* to see unchecked items, tick items off,
  or type in the box to add one.
- **Dashboard card**: add a **To-do list** card and pick the Skylight list entity.
- **Assist**: "Add eggs to my Grocery List".
- **Calendar panel** (sidebar): the Skylight calendar appears alongside your other calendars.
  Use the `calendar.get_events` action to read events in scripts, or a **Calendar** trigger
  ("when an event starts") in automations.
- **Automations / scripts**: use the `todo.add_item`, `todo.update_item`, `todo.remove_item`
  and `todo.get_items` actions, for example:

  ```yaml
  action: todo.add_item
  target:
    entity_id: todo.skylight_grocery_list
  data:
    item: Milk
  ```

## Notes

- Entities belong to a device named **Skylight**, and their names start with it
  ("Skylight Grocery List", "Skylight Alex"). Rename the device to change that prefix.
- Skylight keeps checked-off items on the list, so a long-used list can hold hundreds of
  completed items. Home Assistant shows them under *Completed*; **Clear completed** deletes them
  from Skylight permanently.
- Item sections (e.g. "Dairy") are not shown, and moving items within a list is not supported.
- The integration polls Skylight every 60 seconds. Changes you make in Home Assistant show at
  once, and the changed list is re-fetched from Skylight in the background a moment later.
- Calendar events are refreshed every 5 minutes; the Calendar panel fetches the range you are
  viewing directly from Skylight. Events can't be created or edited from Home Assistant yet.

## Development

Tests run against a simulated Skylight using Home Assistant's test harness:

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## Releasing

Versions follow calendar versioning, **`YYYY.M.X`**: the year, the month without zero padding,
and a number starting at 1 for each release in that month, e.g. `2026.12.1`, `2026.12.2`,
`2027.1.1`.

Set `version` in `custom_components/skylight_calendar/manifest.json` and push to `main`. The
Release workflow runs the tests and, if they pass, publishes release `v<version>` (HACS offers
releases as updates). It refuses a version that isn't `YYYY.M.X` or isn't newer than the latest
release, and skips versions that already have a release.

## License

Public domain ([The Unlicense](LICENSE)): copy, modify and use it for anything, no conditions.
