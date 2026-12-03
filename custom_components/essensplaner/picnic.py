"""Einkaufsliste → Picnic-Warenkorb (über die offizielle Picnic-Integration von Home Assistant).

Es wird nie bestellt – nur der Warenkorb gefüllt. Welches Picnic-Produkt zu einem Artikel gehört,
merken wir uns in Firestore („picnic/<namensschluessel>“), damit beim nächsten Mal dasselbe Produkt kommt.
"""
from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .web_import import ImportFehler

_LOGGER = logging.getLogger(__name__)
BILD_URL = "https://storefront-prod.nl.picnicinternational.com/static/images"


def picnic_client(hass: HomeAssistant):
    eintraege = [e for e in hass.config_entries.async_entries("picnic") if getattr(e, "runtime_data", None)]
    if not eintraege:
        raise ImportFehler("Picnic ist in Home Assistant nicht eingerichtet (Einstellungen → Geräte & Dienste → Picnic).")
    return eintraege[0].runtime_data.picnic_api_client


def _produkt(item: Any) -> dict:
    """Suchtreffer der Picnic-API in ein schlankes dict übersetzen."""
    preis = getattr(item, "display_price", None)
    if isinstance(preis, (int, float)):
        preis = round(preis / 100, 2)
    bild = getattr(item, "image_id", None)
    return {"id": str(getattr(item, "id", "")), "name": getattr(item, "name", "") or "",
            "menge": getattr(item, "unit_quantity", "") or "", "preis": preis,
            "bild": f"{BILD_URL}/{bild}/small.png" if bild else None}


def _suchen(client, text: str, anzahl: int = 8) -> list[dict]:
    ergebnis = client.search(text)
    items = getattr(ergebnis, "items", None) or []
    return [_produkt(i) for i in items if getattr(i, "name", None)][:anzahl]


async def picnic_suchen(hass: HomeAssistant, text: str) -> list[dict]:
    client = picnic_client(hass)
    return await hass.async_add_executor_job(_suchen, client, text)


async def picnic_fuellen(hass: HomeAssistant, eintraege: list[dict], zuordnung: dict[str, dict]) -> list[dict]:
    """Artikel in den Warenkorb legen. Gibt je Artikel das Ergebnis zurück."""
    client = picnic_client(hass)
    ergebnisse = []
    for e in eintraege:
        name = (e.get("name") or "").strip()
        aus = {"eid": e.get("id"), "name": name, "schluessel": e.get("schluessel") or "", "ok": False}
        try:
            produkt = zuordnung.get(aus["schluessel"])
            if not produkt:
                treffer = await hass.async_add_executor_job(_suchen, client, name, 1)
                produkt = treffer[0] if treffer else None
                aus["neu_zugeordnet"] = bool(produkt)
            if not produkt or not produkt.get("id"):
                aus["fehler"] = "nicht gefunden"
            else:
                await hass.async_add_executor_job(client.add_product, produkt["id"], 1)
                aus.update(ok=True, produktId=produkt["id"], produktName=produkt.get("name"), produktMenge=produkt.get("menge"),
                           produktBild=produkt.get("bild"))
        except Exception as err:  # noqa: BLE001
            aus["fehler"] = str(err)[:120]
            _LOGGER.warning("Picnic: „%s“ nicht in den Warenkorb gelegt: %s", name, err)
        ergebnisse.append(aus)
    return ergebnisse


async def picnic_tauschen(hass: HomeAssistant, alt_id: str | None, neu_id: str) -> None:
    client = picnic_client(hass)
    if alt_id:
        try:
            await hass.async_add_executor_job(client.remove_product, alt_id, 1)
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("Picnic: altes Produkt %s nicht entfernt: %s", alt_id, err)
    await hass.async_add_executor_job(client.add_product, neu_id, 1)
