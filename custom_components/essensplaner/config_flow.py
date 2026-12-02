"""Einrichtung: Anmeldung mit dem App-Konto für Home Assistant, Optionen für Cookidoo."""
from __future__ import annotations

import json

from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import BooleanSelector, EntitySelector, EntitySelectorConfig, TextSelector, TextSelectorConfig, TextSelectorType

from .const import CONF_MONITORING, CONF_COOKIDOO_ABONNIERT, CONF_COOKIDOO_AUFRAEUMEN, CONF_COOKIDOO_KALENDER, CONF_COOKIDOO_REZEPTE, CONF_COOKIDOO_TODO, CONF_EMAIL, CONF_REFRESH, CONF_UID, DOMAIN
from .firebase import AnmeldeFehler, Firebase, anmelden

CONF_PASSWORT = "password"


async def _pruefen(hass, email: str, passwort: str) -> tuple[dict | None, str | None]:
    session = async_get_clientsession(hass)
    try:
        daten = await anmelden(session, email, passwort)
    except AnmeldeFehler:
        return None, "anmeldung"
    except Exception:  # noqa: BLE001
        return None, "verbindung"
    fb = Firebase(session, daten["refreshToken"])
    try:
        profil = await fb.lesen(f"benutzer/{daten['localId']}")
    except Exception:  # noqa: BLE001
        profil = None
    if not profil:
        return None, "kein_profil"
    if profil.get("rolle") not in ("admin", "bearbeiter"):
        return None, "keine_rechte"
    return {CONF_EMAIL: email, CONF_REFRESH: fb.refresh_token, CONF_UID: daten["localId"]}, None


def _cookidoo_vorschlag(hass, domain: str, endung: str) -> str | None:
    for s in hass.states.async_all(domain):
        if "cookidoo" in s.entity_id and s.entity_id.endswith(endung):
            return s.entity_id
    return None


class EssensplanerConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fehler: dict[str, str] = {}
        if user_input is not None:
            daten, f = await _pruefen(self.hass, user_input[CONF_EMAIL].strip(), user_input[CONF_PASSWORT])
            if f:
                fehler["base"] = f
            else:
                await self.async_set_unique_id(daten[CONF_UID])
                self._abort_if_unique_id_configured()
                optionen = {}
                if todo := _cookidoo_vorschlag(self.hass, "todo", "einkaufsliste"):
                    optionen[CONF_COOKIDOO_TODO] = todo
                if kal := _cookidoo_vorschlag(self.hass, "calendar", "speiseplan"):
                    optionen[CONF_COOKIDOO_KALENDER] = kal
                return self.async_create_entry(title="Essensplaner", data=daten, options=optionen)
        return self.async_show_form(step_id="user", errors=fehler, data_schema=vol.Schema({
            vol.Required(CONF_EMAIL): TextSelector(TextSelectorConfig(type=TextSelectorType.EMAIL, autocomplete="username")),
            vol.Required(CONF_PASSWORT): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")),
        }))

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        eintrag = self._get_reauth_entry()
        fehler: dict[str, str] = {}
        if user_input is not None:
            daten, f = await _pruefen(self.hass, eintrag.data[CONF_EMAIL], user_input[CONF_PASSWORT])
            if f:
                fehler["base"] = f
            else:
                return self.async_update_reload_and_abort(eintrag, data=daten)
        return self.async_show_form(step_id="reauth_confirm", errors=fehler,
                                    description_placeholders={"email": eintrag.data[CONF_EMAIL]},
                                    data_schema=vol.Schema({vol.Required(CONF_PASSWORT): TextSelector(
                                        TextSelectorConfig(type=TextSelectorType.PASSWORD))}))

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EssensplanerOptionen()


class EssensplanerOptionen(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            fehler = {}
            roh = (user_input.get(CONF_MONITORING) or "").strip()
            if roh:
                try:
                    sa = json.loads(roh)
                    if not isinstance(sa, dict) or not all(sa.get(k) for k in ("client_email", "private_key", "project_id")):
                        raise ValueError
                except ValueError:
                    fehler[CONF_MONITORING] = "dienstkonto_ungueltig"
            if not fehler:
                return self.async_create_entry(data={k: v for k, v in user_input.items() if v or k in (CONF_COOKIDOO_REZEPTE, CONF_COOKIDOO_ABONNIERT, CONF_COOKIDOO_AUFRAEUMEN)})
        else:
            fehler = {}
        o = self.config_entry.options
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Optional(CONF_COOKIDOO_TODO, description={"suggested_value": o.get(CONF_COOKIDOO_TODO)}):
                EntitySelector(EntitySelectorConfig(domain="todo")),
            vol.Optional(CONF_COOKIDOO_KALENDER, description={"suggested_value": o.get(CONF_COOKIDOO_KALENDER)}):
                EntitySelector(EntitySelectorConfig(domain="calendar")),
            vol.Optional(CONF_COOKIDOO_REZEPTE, default=o.get(CONF_COOKIDOO_REZEPTE, True)): BooleanSelector(),
            vol.Optional(CONF_COOKIDOO_ABONNIERT, default=o.get(CONF_COOKIDOO_ABONNIERT, False)): BooleanSelector(),
            vol.Optional(CONF_COOKIDOO_AUFRAEUMEN, default=o.get(CONF_COOKIDOO_AUFRAEUMEN, True)): BooleanSelector(),
            vol.Optional(CONF_MONITORING, description={"suggested_value": o.get(CONF_MONITORING)}):
                TextSelector(TextSelectorConfig(multiline=True)),
        }), errors=fehler)
