"""Essensplaner: Einkaufsliste und Essensplan der Familien-App in Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_REFRESH
from .coordinator import EssensplanerKoordinator
from .firebase import AnmeldeFehler, Firebase
from .vibe import VibeKoordinator

PLATTFORMEN = [Platform.TODO, Platform.CALENDAR, Platform.SENSOR]

type EssensplanerEintrag = ConfigEntry[EssensplanerKoordinator]


async def async_setup_entry(hass: HomeAssistant, entry: EssensplanerEintrag) -> bool:
    fb = Firebase(async_get_clientsession(hass), entry.data[CONF_REFRESH])
    koordinator = EssensplanerKoordinator(hass, entry, fb)
    try:
        await koordinator.async_config_entry_first_refresh()
    except AnmeldeFehler as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    entry.runtime_data = koordinator
    # Statistik fürs KI-Vibe-Coding-Dashboard (Fehler hier dürfen den Essensplaner nicht aufhalten)
    koordinator.vibe = VibeKoordinator(hass, entry, fb, async_get_clientsession(hass))
    entry.async_create_background_task(hass, koordinator.vibe.async_refresh(), "essensplaner_vibe_start")
    await hass.config_entries.async_forward_entry_setups(entry, PLATTFORMEN)
    entry.async_on_unload(entry.add_update_listener(_optionen_geaendert))
    entry.async_create_background_task(hass, koordinator.fotos_nacharbeiten(), "essensplaner_fotos_nacharbeiten")
    return True


async def _optionen_geaendert(hass: HomeAssistant, entry: EssensplanerEintrag) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EssensplanerEintrag) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATTFORMEN)
