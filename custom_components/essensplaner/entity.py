"""Gemeinsame Basis der Entitäten."""
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import EssensplanerKoordinator


class EssensplanerEntitaet(CoordinatorEntity[EssensplanerKoordinator]):
    _attr_has_entity_name = True

    def __init__(self, koordinator: EssensplanerKoordinator, schluessel: str) -> None:
        super().__init__(koordinator)
        self._attr_unique_id = f"{koordinator.entry.entry_id}_{schluessel}"
        self._attr_translation_key = schluessel
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, koordinator.entry.entry_id)},
            name="Essensplaner",
            manufacturer="Familie Franck",
            model="Essen- und Einkaufsplaner",
            entry_type=DeviceEntryType.SERVICE,
            configuration_url="https://essensplaner-9d16e.web.app",
        )
