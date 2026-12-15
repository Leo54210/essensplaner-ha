"""Sensor: aktueller Schritt des gerade gekochten Rezepts."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN

from .entity import EssensplanerEntitaet


async def async_setup_entry(hass: HomeAssistant, entry, async_add_entities: AddEntitiesCallback) -> None:
    async_add_entities([KochSchritt(entry.runtime_data, "aktiv"), KochSchritt(entry.runtime_data, "aktiv2")])
    if getattr(entry.runtime_data, "backup", None):
        async_add_entities([BackupSensor(entry.runtime_data)])
    vibe = getattr(entry.runtime_data, "vibe", None)
    if vibe:
        async_add_entities([VibeSensor(vibe, *b) for b in VIBE])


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


# ---------------------------------------------------------------- KI-Vibe-Coding-Dashboard
def _g(d: dict, *pfad, standard=None):
    for p in pfad:
        d = d.get(p) if isinstance(d, dict) else None
        if d is None:
            return standard
    return d


def _kont(art: str):
    def wert(d):
        return _g(d, "kontingent", art, "heute")

    def attr(d):
        k = d.get("kontingent") or {}
        e = k.get(art) or {}
        frei = e.get("frei") or 0
        return {"kostenlos_pro_tag": frei, "prozent": round((e.get("heute") or 0) / frei * 100, 1) if frei else None,
                "tage": e.get("tage") or {}, "kontingent_tag": k.get("heute"), "naechster_reset": k.get("naechster_reset"), "fehler": k.get("fehler")}
    return wert, attr


# (Schlüssel, Symbol, Einheit, Zustand, Attribute)
VIBE = [
    ("vibe_app_version", "mdi:cellphone-arrow-down", None, lambda d: _g(d, "app", "app", "version"),
     lambda d: {"versionen": _g(d, "app", "app", "versionen"), "zeitleiste": (_g(d, "app", "zeitleiste") or [])[:60], "stand": _g(d, "app", "erzeugt")}),
    ("vibe_integration_version", "mdi:home-assistant", None, lambda d: _g(d, "integration", "version"),
     lambda d: {"versionen": _g(d, "app", "integration", "versionen"), "releases": _g(d, "github", "releases")}),
    ("vibe_updates_heute", "mdi:rocket-launch", "Updates", lambda d: _g(d, "app", "updates_heute"), lambda d: {}),
    ("vibe_updates_woche", "mdi:calendar-week", "Updates", lambda d: _g(d, "app", "updates_woche"), lambda d: {"gesamt": _g(d, "app", "updates_gesamt")}),
    ("vibe_app_codezeilen", "mdi:code-braces", "Zeilen", lambda d: _g(d, "app", "app", "zeilen"),
     lambda d: {"dateien": _g(d, "app", "app", "dateien"), "sprachen": _g(d, "app", "app", "sprachen")}),
    ("vibe_integration_codezeilen", "mdi:language-python", "Zeilen", lambda d: _g(d, "integration", "zeilen"),
     lambda d: {"dateien": _g(d, "integration", "dateien"), "sprachen": _g(d, "integration", "sprachen")}),
    ("vibe_app_commits", "mdi:source-commit", "Commits", lambda d: _g(d, "app", "app", "commits"),
     lambda d: {"letzter_commit": _g(d, "app", "app", "letzter_commit", "text"), "letzter_commit_am": _g(d, "app", "app", "letzter_commit", "am"),
                "erster_commit_am": _g(d, "app", "app", "erster_commit"), "commits_pro_tag": _g(d, "app", "app", "commits_tage")}),
    ("vibe_integration_commits", "mdi:source-commit", "Commits", lambda d: _g(d, "github", "commits"),
     lambda d: {"letzter_commit": _g(d, "github", "letzter_commit", "text"), "letzter_commit_am": _g(d, "github", "letzter_commit", "am"), "releases": _g(d, "github", "releases")}),
    ("vibe_dashboards", "mdi:view-dashboard", None, lambda d: _g(d, "dashboards", "anzahl"),
     lambda d: {"karten": _g(d, "dashboards", "karten"), "liste": _g(d, "dashboards", "liste") or []}),
    ("vibe_dashboard_zeilen", "mdi:format-list-numbered", "Zeilen", lambda d: _g(d, "dashboards", "zeilen"), lambda d: {}),
    ("vibe_yaml_dateien", "mdi:file-code", "Dateien", lambda d: _g(d, "konfiguration", "yaml", "anzahl"),
     lambda d: {"zeilen": _g(d, "konfiguration", "yaml", "zeilen"), "dateien": _g(d, "konfiguration", "yaml", "dateien") or [],
                "entitaeten": _g(d, "konfiguration", "entitaeten"), "integrationen": _g(d, "konfiguration", "integrationen"), "szenen": _g(d, "konfiguration", "szenen")}),
    ("vibe_automationen", "mdi:robot", None, lambda d: _g(d, "konfiguration", "automationen"), lambda d: {}),
    ("vibe_skripte", "mdi:script-text", None, lambda d: _g(d, "konfiguration", "skripte"), lambda d: {}),
    ("vibe_helfer", "mdi:toggle-switch", None, lambda d: _g(d, "konfiguration", "helfer"), lambda d: {}),
    ("vibe_template_entitaeten", "mdi:code-json", None, lambda d: _g(d, "konfiguration", "templates"), lambda d: {}),
    ("vibe_zutatbilder", "mdi:image-auto-adjust", "Bilder", lambda d: len(_g(d, "bilder", "eigene") or []), lambda d: {"bilder": (_g(d, "bilder", "eigene") or [])[:60]}),
    ("vibe_verworfen", "mdi:image-remove", "Bilder", lambda d: len(_g(d, "bilder", "verworfen") or []), lambda d: {"bilder": (_g(d, "bilder", "verworfen") or [])[:60]}),
    ("vibe_kosten_monat", "mdi:currency-eur", "EUR", lambda d: _g(d, "kosten", "monat"),
     lambda d: {"dienste": _g(d, "kosten", "dienste"), "tage": _g(d, "kosten", "tage"), "tage_gemini": _g(d, "kosten", "tage_gemini"),
                "monate": _g(d, "kosten", "monate"), "monate_gemini": _g(d, "kosten", "monate_gemini"), "stand": _g(d, "kosten", "stand"), "fehler": _g(d, "kosten", "fehler")}),
    ("vibe_kosten_vormonat", "mdi:currency-eur", "EUR", lambda d: _g(d, "kosten", "vormonat"), lambda d: {}),
    ("vibe_kosten_gesamt", "mdi:cash-multiple", "EUR", lambda d: _g(d, "kosten", "gesamt"), lambda d: {"seit": min((_g(d, "kosten", "tage") or {"": 0}).keys()) or None}),
    ("vibe_gemini_kosten_monat", "mdi:creation", "EUR", lambda d: _g(d, "kosten", "gemini", "monat"),
     lambda d: {"vormonat": _g(d, "kosten", "gemini", "vormonat"), "gesamt": _g(d, "kosten", "gemini", "gesamt")}),
    ("vibe_firestore_lesen", "mdi:database-eye", "Zugriffe", *_kont("lesen")),
    ("vibe_firestore_schreiben", "mdi:database-edit", "Zugriffe", *_kont("schreiben")),
    ("vibe_firestore_loeschen", "mdi:database-remove", "Zugriffe", *_kont("loeschen")),
]


class VibeSensor(CoordinatorEntity, SensorEntity):
    """Kennzahl fürs KI-Vibe-Coding-Dashboard (eigenes Gerät „KI-Vibe-Coding“)."""

    _attr_has_entity_name = True

    def __init__(self, koordinator, schluessel, symbol, einheit, wert, attribute) -> None:
        super().__init__(koordinator)
        self._wert, self._attribute = wert, attribute
        self._attr_unique_id = f"{koordinator.entry.entry_id}_{schluessel}"
        self._attr_translation_key = schluessel
        self._attr_icon = symbol
        self._attr_native_unit_of_measurement = einheit
        if einheit or schluessel in ("vibe_dashboards", "vibe_automationen", "vibe_skripte", "vibe_helfer", "vibe_template_entitaeten"):
            self._attr_state_class = SensorStateClass.MEASUREMENT
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{koordinator.entry.entry_id}_vibe")}, name="KI-Vibe-Coding",
                                            manufacturer="Familie Franck & Claude", model="Vibe-Coding-Statistik", entry_type=DeviceEntryType.SERVICE)

    @property
    def native_value(self):
        try:
            return self._wert(self.coordinator.data or {})
        except Exception:  # noqa: BLE001
            return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        try:
            # „fehler“ immer mitliefern (auch leer), damit Dashboards es abfragen können, ohne dass Spook meckert
            return {k: v for k, v in self._attribute(self.coordinator.data or {}).items() if v is not None or k == "fehler"}
        except Exception:  # noqa: BLE001
            return {}


class BackupSensor(EssensplanerEntitaet, SensorEntity):
    """Zeitpunkt der letzten erfolgreichen Datensicherung."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:database-check"

    def __init__(self, koordinator) -> None:
        super().__init__(koordinator, "sicherung")
        self._b = koordinator.backup

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._b.hoeren(self.async_write_ha_state))

    @property
    def native_value(self):
        from homeassistant.util import dt as dt_util
        w = self._b.status.get("letzte_erfolgreich")
        return dt_util.parse_datetime(w) if w else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        st = self._b.status
        return {
            "laeuft": self._b.laeuft,
            "dokumente": st.get("dokumente"),
            "bilder": st.get("dateien"),
            "bilder_neu": st.get("dateien_neu"),
            "groesse_mb": st.get("groesse_mb"),
            "dauer_s": st.get("dauer_s"),
            "anzahl": st.get("anzahl"),
            "sicherungen": st.get("sicherungen", []),
            "letzter_fehler": st.get("letzter_fehler"),
            "letzte_wiederherstellung": st.get("letzte_wiederherstellung"),
            "ordner": "/config/essensplaner_backup",
        }
