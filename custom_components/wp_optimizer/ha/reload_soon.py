"""One reload for several changes in a row on the panel's Settings tab: a change is stored at once, HeishaOpt reloads
RELOAD_WAIT_S after the last one. Each reload hands the heat pump back first (DHW only, the tank target, the alternative
sensor) and takes it over again, so five changes should not do that five times. Reconfigure and the options flow still
reload at once."""
from __future__ import annotations

from ..config import CFG

RELOAD_WAIT_S = CFG["timing"]["reload_wait_s"]


def store(hass, entry, opts: dict) -> None:
    """The options stored now, the reload they need soon (the update listener, __init__._reload, asks take())."""
    coord = getattr(entry, "runtime_data", None)
    if coord is not None:
        coord.reload_soon = True                     # before the update: Home Assistant may call the listener within it
    if hass.config_entries.async_update_entry(entry, options=opts) is False and coord is not None:
        coord.reload_soon = False                    # nothing changed: the listener is not called


def take(coord) -> bool:
    """True when the options change that is being handled may wait (once per change)."""
    soon = bool(getattr(coord, "reload_soon", False))
    if soon:
        coord.reload_soon = False
    return soon


def pending(coord) -> bool:
    return bool(getattr(coord, "reload_pending", False))


def schedule(hass, entry, coord) -> None:
    """Reload RELOAD_WAIT_S from now; an earlier wait starts again."""
    from homeassistant.helpers.event import async_call_later
    cancel(coord)

    async def _due(_now) -> None:
        coord.reload_timer = None
        await now(hass, entry, coord)
    coord.reload_pending = True
    coord.reload_timer = async_call_later(hass, RELOAD_WAIT_S, _due)


def cancel(coord) -> None:
    """Stop the wait (HeishaOpt unloads: the next start reads the stored options)."""
    timer = getattr(coord, "reload_timer", None)
    coord.reload_timer = None
    if timer is not None:
        timer()


async def now(hass, entry, coord) -> None:
    """The waiting reload now, e.g. before a HeishaMon action that needs the new settings."""
    if not pending(coord):
        return
    cancel(coord)
    try:
        await hass.config_entries.async_reload(entry.entry_id)
    finally:
        coord.reload_pending = False
