# Updating from 0.27

HeishaOpt 0.27.0 was the last version before the panel. Everything since then, from 2026.12.0b1 on, works
differently: a panel in the sidebar instead of the YAML dashboard, one model for every heat pump, fewer entities and a simpler
setup. The update converts your installation by itself, but your own cards, automations and scripts may need work. This
page lists what to do, in order.

## Before you update

- **Take a Home Assistant backup** (Settings → System → Backups). The update converts your settings once, and 0.27
  cannot read them afterwards: the backup is your only way back.
- **Check your Model** on [Supported Models](supported-models.md). HeishaOpt now steers only Models whose frequency
  limits are verified; other supported Models get a plan in shadow mode, and a Model that is not supported gets neither.
  If yours steered on 0.27 but only plans now, your own automations or the heat pump's heating curve stay in charge
  for now.

## Updating

1. **Marketplace** (Home Assistant 2026.11 and newer): the update shows under Settings → Updates; for a beta, first
   switch on the *Pre-release* entity of the HeishaOpt device (Settings → Devices & services → Marketplace; enable the
   entity, it is disabled at first). The Marketplace checks a custom repository only every 48 hours: Settings →
   Marketplace → *HeishaOpt* → ⋮ → *Install another version* picks a version straight away.
   **HACS** (2026.10 and older): open HeishaOpt, then ⋮ → **Update information** (HACS fetches new versions only every
   few hours), and **Download** the newest version; for a beta: ⋮ → Redownload and pick the newest `2026.12.0bN`.
2. Install it.
3. **Restart Home Assistant.**
4. Reload the browser page (Ctrl+F5). **HeishaOpt** appears in the sidebar.

No HeishaOpt in the sidebar? Look under Settings → Devices & services → HeishaOpt for an error, and under
Settings → System → Repairs. See also [Troubleshooting](troubleshooting.md).

## What changes by itself

At the first start after the update, HeishaOpt:

- **renames entity IDs** to their new names, with their history and statistics (an ID you chose yourself stays). For
  example `sensor.wpo_capacity_table` becomes `sensor.wpo_model` and `sensor.wpo_net_heat_power` becomes
  `sensor.wpo_house_heat_power`. A repair issue lists every rename.
- **removes most setting entities.** Only the 17 settings of daily use stay entities: the Mode, the room target, the
  night reduction, the comfort bands, the power limits and the steering switches. The values of the others move into
  HeishaOpt's own settings; nothing you set is lost. A few rarely changed settings are now fixed values.
- **drops the weather sources** it no longer uses: the weather entity and the separate outdoor, wind, sun and
  humidity sensors. The forecast and the weather history come from Open-Meteo, the outdoor temperature from HeishaMon.
- **deletes its own history files.** Everything is read from Home Assistant's statistics.

## What you do after the update

1. **Open Settings → System → Repairs.** HeishaOpt lists what was renamed, and every automation or script that still
   uses a removed entity, with where that setting lives now. Fix those automations first: an automation that used a
   removed entity may otherwise act on a value that no longer changes.
2. **Remove the old YAML dashboard.** The panel replaces it: *Now & plan*, *Heat pump*, *Costs*, *Weather*,
   *What it learned*, *Explore*, *Settings* and *Contribute*. Your own cards need the new entity IDs.
3. **Check the panel's Settings tab once.** Every setting is there. The setup's own questions (HeishaMon, Model,
   room sensor, tariff and the optional sources) are under ⋮ → **Reconfigure** on the integration.
4. **Check the Model** in Reconfigure. HeishaOpt reads it from HeishaMon; choose it by hand only when HeishaMon reports
   an unknown Model.
5. **Start in shadow mode.** HeishaOpt keeps what it learned about your house, but the plan now comes from the
   fitted model. In shadow mode it shows what it would send without sending it; after a few days, switch the Mode to
   `on`: [First days](first-days.md).

## Things that are gone

- **Test mode** is now the service `wp_optimizer.test_run` (target, frequency and minutes), instead of its switch and
  numbers.
- **Defrost steering** (*Steer defrosts*, *Defrost (deice rule)*) is removed. The HeishaMon fallback rules still force
  defrosts while the alternative outdoor sensor is on.
- **Learning frequency limits on site** and the **Export hardware data** button are removed. Frequency limits come
  from the table shipped with HeishaOpt; you can help with the frequency report on the panel's *Contribute* tab.
- The **local heat-pump fits** are replaced by the [fitted model](heat-pump-model.md).

The full list, with every entity, is under 2026.12.0b1 → *Breaking* in the
[CHANGELOG](https://github.com/Heronimonimo/HeishaOpt/blob/dev/CHANGELOG.md).

## Going back to 0.27

Restore the backup you made before updating. Installing 0.27 over the new version is not enough, because it cannot
read the converted settings.
