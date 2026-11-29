"""Einkaufsliste der App als To-do-Liste in Home Assistant (in beide Richtungen)."""
from __future__ import annotations

from homeassistant.components.todo import TodoItem, TodoItemStatus, TodoListEntity, TodoListEntityFeature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import EssensplanerEntitaet
from .lebensmittel import BEREICHE, menge_text

BEREICH_REIHE = list(BEREICHE)


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([Einkaufsliste(entry.runtime_data)])


class Einkaufsliste(EssensplanerEntitaet, TodoListEntity):
    _attr_icon = "mdi:cart-outline"
    _attr_supported_features = (TodoListEntityFeature.CREATE_TODO_ITEM | TodoListEntityFeature.UPDATE_TODO_ITEM
                                | TodoListEntityFeature.DELETE_TODO_ITEM)

    def __init__(self, koordinator) -> None:
        super().__init__(koordinator, "einkaufsliste")

    @property
    def todo_items(self) -> list[TodoItem]:
        def reihe(e):
            b = e.get("bereich") or "sonstiges"
            return (BEREICH_REIHE.index(b) if b in BEREICH_REIHE else 99, (e.get("name") or "").lower())
        aus = []
        for e in sorted(self.coordinator.einkauf, key=reihe):
            teile = []
            m = " + ".join(x for x in [menge_text(e.get("menge"), e.get("einheit"))]
                           + [menge_text(w.get("menge"), w.get("einheit")) for w in (e.get("weitere") or [])] if x)
            if m:
                teile.append(m)
            quellen = [q.get("titel") for q in (e.get("quellen") or []) if q.get("titel")]
            if quellen:
                teile.append("für " + ", ".join(quellen))
            aus.append(TodoItem(
                uid=e["id"], summary=e.get("name") or "?",
                status=TodoItemStatus.COMPLETED if e.get("erledigt") else TodoItemStatus.NEEDS_ACTION,
                description=" · ".join(teile) or None))
        return aus

    async def async_create_todo_item(self, item: TodoItem) -> None:
        await self.coordinator.eintrag_hinzufuegen(item.summary or "")
        await self.coordinator.aktualisieren()

    async def async_update_todo_item(self, item: TodoItem) -> None:
        await self.coordinator.eintrag_aendern(
            item.uid, name=item.summary,
            erledigt=None if item.status is None else item.status == TodoItemStatus.COMPLETED)
        await self.coordinator.aktualisieren()

    async def async_delete_todo_items(self, uids: list[str]) -> None:
        await self.coordinator.eintraege_loeschen(uids)
        await self.coordinator.aktualisieren()
