"""Essensplan der App als Kalender mit Ganztagsterminen."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .entity import EssensplanerEntitaet


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([Essensplan(entry.runtime_data)])


def _termine(plan: list[dict]) -> list[CalendarEvent]:
    aus = []
    for p in plan:
        try:
            tag = date.fromisoformat(str(p.get("datum"))[:10])
        except ValueError:
            continue
        teile = [x for x in (p.get("mahlzeit"), p.get("notiz")) if x]
        if p.get("quelle") == "cookidoo":
            teile.insert(0, "Cookidoo-Rezept" + (f" · {p['zeitMin']} Min." if p.get("zeitMin") else ""))
        if p.get("rezeptId"):
            teile.append(f"https://essensplaner-9d16e.web.app/#/rezept/{p['rezeptId']}")
        aus.append(CalendarEvent(start=tag, end=tag + timedelta(days=1), summary=p.get("titel") or "Essen",
                                 description="\n".join(teile) or None, uid=p["id"]))
    return sorted(aus, key=lambda e: e.start)


class Essensplan(EssensplanerEntitaet, CalendarEntity):
    _attr_icon = "mdi:silverware-fork-knife"

    def __init__(self, koordinator) -> None:
        super().__init__(koordinator, "essensplan")

    @property
    def event(self) -> CalendarEvent | None:
        heute = dt_util.now().date()
        kommende = [e for e in _termine(self.coordinator.plan) if e.end > heute]
        return kommende[0] if kommende else None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime) -> list[CalendarEvent]:
        von, bis = start_date.date(), end_date.date()
        return [e for e in _termine(self.coordinator.plan) if e.end > von and e.start <= bis]
