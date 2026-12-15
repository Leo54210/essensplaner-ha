"""Essensplaner: Einkaufsliste und Essensplan der Familien-App in Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError, ServiceValidationError
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .backup import SAMMLUNGEN, EssensplanerBackup
from .const import CONF_REFRESH, DOMAIN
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
    koordinator.backup = EssensplanerBackup(hass, entry, fb)
    await koordinator.backup.starten()
    _dienste_anmelden(hass)
    await hass.config_entries.async_forward_entry_setups(entry, PLATTFORMEN)
    entry.async_on_unload(entry.add_update_listener(_optionen_geaendert))
    entry.async_create_background_task(hass, koordinator.fotos_nacharbeiten(), "essensplaner_fotos_nacharbeiten")
    return True


async def _optionen_geaendert(hass: HomeAssistant, entry: EssensplanerEintrag) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: EssensplanerEintrag) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATTFORMEN)


# ---------------------------------------------------------------- Aktionen (Datensicherung)
def _backup(hass: HomeAssistant) -> EssensplanerBackup:
    for e in hass.config_entries.async_loaded_entries(DOMAIN):
        b = getattr(e.runtime_data, "backup", None)
        if b:
            return b
    raise ServiceValidationError("Die Essensplaner-Integration ist nicht geladen.")


SCHEMA_WIEDER = vol.Schema({
    vol.Required("bestaetigung"): cv.boolean,
    vol.Optional("datum"): cv.string,
    vol.Optional("sammlungen"): vol.All(cv.ensure_list, [vol.In(SAMMLUNGEN)]),
    vol.Optional("dokumente"): vol.All(cv.ensure_list, [cv.string]),
    vol.Optional("modus", default="ueberschreiben"): vol.In(["nur_fehlende", "ueberschreiben", "ersetzen"]),
    vol.Optional("bilder", default=True): cv.boolean,
})


def _dienste_anmelden(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, "sicherung_erstellen"):
        return

    async def erstellen(call: ServiceCall) -> ServiceResponse:
        b = _backup(hass)
        if b.laeuft:
            raise ServiceValidationError("Es läuft gerade schon eine Sicherung oder Wiederherstellung.")
        try:
            return await b.sichern()
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(f"Sicherung fehlgeschlagen: {err}") from err

    async def wiederherstellen(call: ServiceCall) -> ServiceResponse:
        if not call.data["bestaetigung"]:
            raise ServiceValidationError("Bitte „Bestätigung“ einschalten – die Wiederherstellung überschreibt Daten der App.")
        b = _backup(hass)
        if b.laeuft:
            raise ServiceValidationError("Es läuft gerade schon eine Sicherung oder Wiederherstellung.")
        try:
            return await b.wiederherstellen(call.data.get("datum"), call.data.get("sammlungen"), call.data["modus"],
                                            call.data["bilder"], call.data.get("dokumente"))
        except ValueError as err:
            raise ServiceValidationError(str(err)) from err
        except Exception as err:  # noqa: BLE001
            raise HomeAssistantError(f"Wiederherstellung fehlgeschlagen: {err}") from err

    hass.services.async_register(DOMAIN, "sicherung_erstellen", erstellen, schema=vol.Schema({}),
                                 supports_response=SupportsResponse.OPTIONAL)
    hass.services.async_register(DOMAIN, "sicherung_wiederherstellen", wiederherstellen, schema=SCHEMA_WIEDER,
                                 supports_response=SupportsResponse.OPTIONAL)
