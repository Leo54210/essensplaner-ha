"""Sensor: aktueller Schritt des gerade gekochten Rezepts."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .entity import EssensplanerEntitaet


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([KochSchritt(entry.runtime_data, "aktiv"), KochSchritt(entry.runtime_data, "aktiv2")])


BEKANNT = {"id", "aktiv", "fertig", "rezeptId", "titel", "bild", "schritt", "anzahl", "portionen", "text", "naechster", "abschnitt",
           "thermomix", "timerMin", "timer", "wer", "weitere", "uid", "gestartet", "zeitMin", "zuletzt", "geaendertAm", "geaendertVon", "beendet"}


class KochSchritt(EssensplanerEntitaet, SensorEntity):
    """Zustand = Schrittnummer (0 = es wird gerade nicht gekocht)."""

    _attr_icon = "mdi:chef-hat"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, koordinator, slot: str = "aktiv") -> None:
        super().__init__(koordinator, "kochschritt" if slot == "aktiv" else "kochschritt_2")
        self._slot = slot

    @property
    def native_value(self) -> int:
        k = self.coordinator.kochstaende.get(self._slot) or {}
        return int(k.get("schritt") or 0) if self.coordinator.kocht(self._slot) else 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        k = self.coordinator.kochstaende.get(self._slot) or {}
        aktiv = self.coordinator.kocht(self._slot)
        if not aktiv:
            f = k.get("fertig") or {}
            return {"status": "kocht nicht", "zuletzt_rezept": k.get("titel"), "zuletzt": k.get("zuletzt"),
                    "automatisch_beendet": k.get("beendet") == "automatisch",
                    # fertig gekochtes Gericht im Besuchsmodus: die Kochkarte zeigt dazu einen QR-Code zum Rezept
                    "fertig_titel": f.get("titel"), "fertig_wer": f.get("wer"), "fertig_link": f.get("link"),
                    "fertig_um": f.get("um"), "fertig_bild": f.get("bild"), "fertig_cookidoo": bool(f.get("cookidoo"))}
        n = int(k.get("anzahl") or 0)
        s = int(k.get("schritt") or 0)
        timer = [t for t in (k.get("timer") or []) if not t.get("fertig")]
        return {
            "status": "kocht",
            "rezept": k.get("titel"),
            "rezept_id": k.get("rezeptId"),
            "anzahl_schritte": n,
            "fortschritt": round(s / n * 100) if n else 0,
            "text": k.get("text"),
            "naechster_schritt": k.get("naechster") or None,
            "weitere_schritte": k.get("weitere") or [],
            "abschnitt": k.get("abschnitt"),
            "thermomix": k.get("thermomix") or None,
            "timer_vorschlag_min": k.get("timerMin"),
            "portionen": k.get("portionen"),
            "timer": timer,
            "naechster_timer_ende": min((t["ende"] for t in timer if t.get("ende")), default=None),
            "wer": k.get("wer"),
            "gestartet": k.get("gestartet"),
            "rezept_zeit_min": k.get("zeitMin"),
            "bild": k.get("bild"),
            "rezept_link": f"https://essensplaner-9d16e.web.app/#/rezept/{k.get('rezeptId')}" if k.get("rezeptId") else None,
            "zuletzt": k.get("zuletzt"),
            # alles Weitere, was die App künftig meldet, ohne neue HA-Version durchreichen
            **{f"app_{x}": v for x, v in k.items() if x not in BEKANNT},
        }
