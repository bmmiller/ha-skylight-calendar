# Skylight Calendar for Home Assistant

[![Validate](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/validate.yml/badge.svg)](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/validate.yml)
[![Tests](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/tests.yml/badge.svg)](https://github.com/bmmiller/ha-skylight-calendar/actions/workflows/tests.yml)

A Home Assistant custom integration (installable through HACS) that shows your Skylight
grocery and to-do lists as Home Assistant **to-do lists**. You can view each list, add items,
check them off or back on, rename them, and delete them, from the Home Assistant app, the
**To-do lists** panel, dashboards, automations or Assist ("add milk to my Grocery List").

Changes made in the Skylight app or on the frame show up in Home Assistant within about a minute.

> Unofficial: this uses Skylight's private app API through
> [pyskylight](https://pypi.org/project/pyskylight/). Skylight can change that API at any time.

## What you get

- One to-do entity per Skylight list, e.g. `todo.<household>_grocery_list`, `todo.<household>_costco`.
- The entity's state is the number of unchecked items.
- Supported actions: add, check off / uncheck, rename, delete, and **Clear completed**
  (deletes every checked-off item in one request; this removes them from Skylight too).
- Lists you create in Skylight later appear automatically.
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

## Using it

- **To-do lists panel** (sidebar): open *Grocery List* to see unchecked items, tick items off,
  or type in the box to add one.
- **Dashboard card**: add a **To-do list** card and pick the Skylight list entity.
- **Assist**: "Add eggs to my Grocery List".
- **Automations / scripts**: use the `todo.add_item`, `todo.update_item`, `todo.remove_item`
  and `todo.get_items` actions, for example:

  ```yaml
  action: todo.add_item
  target:
    entity_id: todo.home_grocery_list
  data:
    item: Milk
  ```

## Notes

- Skylight keeps checked-off items on the list, so a long-used list can hold hundreds of
  completed items. Home Assistant shows them under *Completed*; **Clear completed** deletes them
  from Skylight permanently.
- Item sections (e.g. "Dairy") are not shown, and moving items within a list is not supported.
- The integration polls Skylight every 60 seconds, and refreshes immediately after any change
  you make from Home Assistant.

## Development

Tests run against a simulated Skylight using Home Assistant's test harness:

```bash
python3.13 -m venv .venv
.venv/bin/pip install -r requirements_test.txt ruff
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## License

Public domain ([The Unlicense](LICENSE)): copy, modify and use it for anything, no conditions.
