"""The currency HeishaOpt shows prices and costs in: Home Assistant's own (Settings → System → General → Currency).

Every price is a plain number per kWh in that currency; nothing is converted. Internally the units are written with €
(settings.yaml, the panel's unit keys); `unit()` turns them into the user's currency for the entities and the forms,
and the panel gets `info()` (panel_data "currency") and does the same for what it shows. A currency's small unit
(`sub`) labels the price axis: ct for the euro, p (pence) for the pound."""
from __future__ import annotations

SIGNS = {"EUR": "€", "GBP": "£", "USD": "$", "CHF": "CHF", "SEK": "kr", "NOK": "kr", "DKK": "kr", "PLN": "zł",
         "CZK": "Kč"}
SUBS = {"EUR": "ct", "GBP": "p", "USD": "¢", "CHF": "Rp", "SEK": "öre", "NOK": "øre", "DKK": "øre", "PLN": "gr",
        "CZK": "h"}


def code(hass) -> str:
    """Home Assistant's currency (ISO 4217); EUR when not set."""
    return str(getattr(getattr(hass, "config", None), "currency", None) or "EUR").upper()


def sign(hass) -> str:
    c = code(hass)
    return SIGNS.get(c, c)


def unit(text: str | None, hass) -> str | None:
    """A unit written with € (e.g. "€/kWh") in the user's currency."""
    return text.replace("€", sign(hass)) if isinstance(text, str) else text


def info(hass) -> dict:
    """For the panel: {code, sign, sub}."""
    c = code(hass)
    return {"code": c, "sign": SIGNS.get(c, c), "sub": SUBS.get(c, "ct" if c == "EUR" else c)}
