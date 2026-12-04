"""Einkaufsliste → Picnic-Warenkorb (über die offizielle Picnic-Integration von Home Assistant).

Es wird nie bestellt – nur der Warenkorb gefüllt. Welches Picnic-Produkt zu einem Artikel gehört,
merken wir uns in Firestore („picnic/<namensschluessel>“), damit beim nächsten Mal dasselbe Produkt kommt.
"""
from __future__ import annotations

import asyncio
import base64
import io
import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .web_import import ImportFehler

_LOGGER = logging.getLogger(__name__)
BILD_URL = "https://storefront-prod.de.picnicinternational.com/static/images"
BILD_QUELLEN = [f"https://storefront-prod.{land}.picnicinternational.com/static/images/{{id}}/{datei}"
                for land in ("de", "nl") for datei in ("small.png", "medium.png", "tile-small.webp")]


def picnic_konten(hass: HomeAssistant) -> list:
    """Alle Picnic-Integrationen in Home Assistant (eine je Picnic-Konto)."""
    return list(hass.config_entries.async_entries("picnic"))


def picnic_client(hass: HomeAssistant, konto: str | None = None):
    """Client des gewünschten Picnic-Kontos (Eintrags-ID); ohne Angabe oder wenn unbekannt das erste geladene."""
    eintraege = [e for e in picnic_konten(hass) if getattr(e, "runtime_data", None)]
    if not eintraege:
        raise ImportFehler("Picnic ist in Home Assistant nicht eingerichtet (Einstellungen → Geräte & Dienste → Picnic).")
    if konto:
        passend = [e for e in eintraege if e.entry_id == konto]
        if not passend:
            if any(e.entry_id == konto for e in picnic_konten(hass)):
                raise ImportFehler("Dein Picnic-Konto ist in Home Assistant gerade nicht angemeldet.")
            _LOGGER.info("Picnic-Konto %s nicht gefunden – nehme das erste", konto)
        else:
            return passend[0].runtime_data.picnic_api_client
    return eintraege[0].runtime_data.picnic_api_client


def picnic_vorname(client) -> str | None:
    try:
        return getattr(client.get_user(), "firstname", None)
    except Exception:  # noqa: BLE001
        return None


def _produkt(item: Any) -> dict:
    """Suchtreffer der Picnic-API in ein schlankes dict übersetzen."""
    preis = getattr(item, "display_price", None)
    if isinstance(preis, (int, float)):
        preis = round(preis / 100, 2)
    bild = getattr(item, "image_id", None)
    return {"id": str(getattr(item, "id", "")), "name": getattr(item, "name", "") or "",
            "menge": getattr(item, "unit_quantity", "") or "", "preis": preis,
            "bild": f"{BILD_URL}/{bild}/small.png" if bild else None, "_bild_id": bild}


def _klein_jpeg(daten: bytes, groesse: int = 160) -> str | None:
    """Produktbild auf 160 px verkleinern (weißer Hintergrund) und als data-URL zurückgeben."""
    from PIL import Image  # in Home Assistant enthalten

    try:
        img = Image.open(io.BytesIO(daten))
        img = img.convert("RGBA")
        hg = Image.new("RGB", img.size, (255, 255, 255))
        hg.paste(img, mask=img.split()[3])
        hg.thumbnail((groesse, groesse))
        aus = io.BytesIO()
        hg.save(aus, "JPEG", quality=80)
        return "data:image/jpeg;base64," + base64.b64encode(aus.getvalue()).decode()
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Picnic-Bild nicht lesbar: %s", err)
        return None


async def _bild_laden(hass: HomeAssistant, bild_id: str | None, groesse: int = 160) -> str | None:
    """Bild über Home Assistant holen – die App darf die Picnic-Bilder nicht direkt laden."""
    if not bild_id:
        return None
    sitzung = async_get_clientsession(hass)
    quellen = sorted(BILD_QUELLEN, key=lambda v: "medium" not in v) if groesse > 160 else BILD_QUELLEN
    for vorlage in quellen:
        url = vorlage.format(id=bild_id)
        try:
            async with sitzung.get(url, timeout=10, headers={"User-Agent": "Mozilla/5.0"}) as r:
                if r.status != 200:
                    continue
                daten = await r.read()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Picnic-Bild %s: %s", url, err)
            continue
        jpeg = await hass.async_add_executor_job(_klein_jpeg, daten, groesse)
        if jpeg:
            return jpeg
    _LOGGER.info("Picnic-Bild %s nicht ladbar", bild_id)
    return None


async def bilder_einbetten(hass: HomeAssistant, produkte: list[dict]) -> list[dict]:
    """Bild-URL durch eingebettete Bilddaten ersetzen (wenn ladbar)."""
    daten = await asyncio.gather(*(_bild_laden(hass, p.get("_bild_id")) for p in produkte))
    aus = []
    for p, d in zip(produkte, daten):
        p = {k: v for k, v in p.items() if k != "_bild_id"}
        if d:
            p["bild"] = d
        aus.append(p)
    _LOGGER.info("Picnic: %d von %d Produktbildern geladen", sum(1 for d in daten if d), len(daten))
    return aus


def _preis_im_korb(korb: Any, produkt_id: str) -> tuple[float | None, int | None]:
    """Aktuellen Stückpreis (Euro) und Höchstmenge eines Produkts aus dem Warenkorb lesen."""
    try:
        for zeile in getattr(korb, "items", None) or []:
            for art in getattr(zeile, "items", None) or []:
                if str(getattr(art, "id", "")) == str(produkt_id):
                    preis = getattr(art, "price", None)
                    return (round(preis / 100, 2) if isinstance(preis, (int, float)) else None), getattr(art, "max_count", None)
    except Exception:  # noqa: BLE001
        pass
    return None, None


def _bild_id_suchen(client, text: str, produkt_id: str | None) -> str | None:
    """Für ältere Zuordnungen ohne Bild: Produkt per Suche wiederfinden und seine Bild-ID nehmen."""
    try:
        for i in getattr(client.search(text), "items", None) or []:
            if str(getattr(i, "id", "")) == str(produkt_id):
                return getattr(i, "image_id", None)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Picnic-Bildsuche %s: %s", text, err)
    return None


def _alle_einheiten(knoten: Any, aus: dict) -> None:
    """Alle „sellingUnit“-Einträge der Suchseite einsammeln – auch aus Kacheltypen, die die Bibliothek nicht kennt."""
    if isinstance(knoten, dict):
        su = knoten.get("sellingUnit")
        if isinstance(su, dict) and su.get("id") and su.get("name") and su["id"] not in aus:
            aus[su["id"]] = su
        for v in knoten.values():
            _alle_einheiten(v, aus)
    elif isinstance(knoten, list):
        for v in knoten:
            _alle_einheiten(v, aus)


def _suchen(client, text: str, anzahl: int = 30) -> list[dict]:
    ergebnis = client.search(text)
    items = [i for i in (getattr(ergebnis, "items", None) or []) if getattr(i, "name", None)]
    gesehen = {str(i.id) for i in items}
    weitere: dict = {}
    _alle_einheiten(getattr(ergebnis, "raw", None), weitere)
    produkte = [_produkt(i) for i in items]
    for su in weitere.values():
        if str(su["id"]) not in gesehen:
            produkte.append(_produkt(type("Einheit", (), su)))
    _LOGGER.info("Picnic-Suche „%s“: %d Treffer (Bibliothek %d)", text, len(produkte), len(items))
    return produkte[:anzahl]


async def picnic_suchen(hass: HomeAssistant, text: str, konto: str | None = None) -> list[dict]:
    client = picnic_client(hass, konto)
    treffer = await hass.async_add_executor_job(_suchen, client, text)
    return await bilder_einbetten(hass, treffer)


async def picnic_fuellen(hass: HomeAssistant, eintraege: list[dict], zuordnung: dict[str, dict], konto: str | None = None) -> list[dict]:
    """Artikel in den Warenkorb legen. Gibt je Artikel das Ergebnis zurück."""
    client = picnic_client(hass, konto)
    ergebnisse = []
    for e in eintraege:
        name = (e.get("name") or "").strip()
        aus = {"eid": e.get("id"), "name": name, "schluessel": e.get("schluessel") or "", "ok": False}
        try:
            produkt = zuordnung.get(aus["schluessel"])
            if not produkt:
                treffer = await bilder_einbetten(hass, await hass.async_add_executor_job(_suchen, client, name, 1))
                produkt = treffer[0] if treffer else None
                aus["neu_zugeordnet"] = bool(produkt)
            elif not str(produkt.get("bild") or "").startswith("data:"):
                m = re.search(r"static/images/([0-9a-f]{16,})/", str(produkt.get("bild") or ""))
                bild_id = m.group(1) if m else await hass.async_add_executor_job(
                    _bild_id_suchen, client, produkt.get("name") or name, produkt.get("id"))
                daten = await _bild_laden(hass, bild_id) if bild_id else None
                if daten:
                    produkt = {**produkt, "bild": daten}
                    aus["bild_neu"] = True
                _LOGGER.info("Picnic: Bild für „%s“ %s", name, "geladen" if daten else "nicht gefunden")
            if not produkt or not produkt.get("id"):
                aus["fehler"] = "nicht gefunden"
            else:
                korb = await hass.async_add_executor_job(client.add_product, produkt["id"], 1)
                preis, max_anzahl = _preis_im_korb(korb, produkt["id"])
                aus.update(ok=True, produktId=produkt["id"], produktName=produkt.get("name"), produktMenge=produkt.get("menge"),
                           produktBild=produkt.get("bild"), produktPreis=preis if preis is not None else produkt.get("preis"),
                           maxAnzahl=max_anzahl)
        except Exception as err:  # noqa: BLE001
            aus["fehler"] = str(err)[:120]
            _LOGGER.warning("Picnic: „%s“ nicht in den Warenkorb gelegt: %s", name, err)
        ergebnisse.append(aus)
    return ergebnisse


async def picnic_tauschen(hass: HomeAssistant, alt_id: str | None, neu_id: str, konto: str | None = None) -> None:
    client = picnic_client(hass, konto)
    if alt_id:
        try:
            await hass.async_add_executor_job(client.remove_product, alt_id, 1)
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("Picnic: altes Produkt %s nicht entfernt: %s", alt_id, err)
    await hass.async_add_executor_job(client.add_product, neu_id, 1)


def _anzahl_im_korb(korb: Any) -> dict[str, int]:
    """Wie oft liegt welches Produkt im Warenkorb?"""
    aus: dict[str, int] = {}
    for zeile in getattr(korb, "items", None) or []:
        for art in getattr(zeile, "items", None) or []:
            pid = str(getattr(art, "id", "") or "")
            if not pid:
                continue
            menge = next((d.quantity for d in getattr(art, "decorators", None) or []
                          if getattr(d, "type", None) == "QUANTITY" and getattr(d, "quantity", None)), 1)
            aus[pid] = aus.get(pid, 0) + int(menge)
    return aus


async def picnic_nachlegen(hass: HomeAssistant, produkte: list[dict], konto: str | None = None) -> int:
    """Nach „Übernehmen“: Warenkorb auf die gewünschte Anzahl je Produkt bringen.

    „anzahl“ ist die Soll-Menge. Wir lesen den Warenkorb und legen nur die Differenz nach –
    so stimmt das Ergebnis auch, wenn vorher etwas schiefging oder doppelt ankam."""
    client = picnic_client(hass, konto)
    ist = _anzahl_im_korb(await hass.async_add_executor_job(client.get_cart))
    n = 0
    for p in produkte:
        pid, soll = str(p.get("id") or ""), int(p.get("anzahl") or 0)
        fehlt = soll - ist.get(pid, 0)
        if not pid or fehlt < 1:
            continue
        try:
            await hass.async_add_executor_job(client.add_product, pid, fehlt)
            n += fehlt
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Picnic: %d× %s nicht nachgelegt: %s", fehlt, pid, err)
    _LOGGER.info("Picnic nachlegen: Soll %s, vorher %s", {str(p.get("id")): p.get("anzahl") for p in produkte},
                 {str(p.get("id")): ist.get(str(p.get("id")), 0) for p in produkte})
    return n


async def picnic_entfernen(hass: HomeAssistant, produkte: list[dict], konto: str | None = None) -> int:
    """Rückgängig: zuvor hineingelegte Produkte wieder aus dem Warenkorb nehmen."""
    client = picnic_client(hass, konto)
    n = 0
    for p in produkte:
        if not p.get("id"):
            continue
        try:
            await hass.async_add_executor_job(client.remove_product, str(p["id"]), int(p.get("anzahl") or 1))
            n += 1
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Picnic: Produkt %s nicht entfernt: %s", p.get("id"), err)
    return n


def _aktuell(client, name: str, produkt_id: str) -> dict | None:
    """Gemerktes Produkt mit aktuellem Preis und Bild wiederfinden (per Suche nach seinem Namen)."""
    try:
        for i in getattr(client.search(name), "items", None) or []:
            if str(getattr(i, "id", "")) == str(produkt_id):
                return _produkt(i)
    except Exception as err:  # noqa: BLE001
        _LOGGER.debug("Picnic: %s nicht wiedergefunden: %s", name, err)
    return None


async def picnic_vorschlagen(hass: HomeAssistant, eintraege: list[dict], zuordnung: dict[str, dict],
                             konto: str | None = None) -> dict[str, dict]:
    """Für jeden Artikel ein Picnic-Produkt vormerken – es wird NICHTS in den Warenkorb gelegt.
    Gemerkte Zuordnung zuerst, sonst der erste Suchtreffer. Ergebnis: {eintrags_id: produkt}."""
    client = picnic_client(hass, konto)
    aus: dict[str, dict] = {}
    for e in eintraege:
        name = (e.get("name") or "").strip()
        if not name or not e.get("id"):
            continue
        try:
            gemerkt = zuordnung.get(e.get("schluessel") or "")
            produkt = None
            if gemerkt and gemerkt.get("id"):
                produkt = await hass.async_add_executor_job(_aktuell, client, gemerkt.get("name") or name, gemerkt["id"])
                if not produkt:
                    produkt = {"id": gemerkt["id"], "name": gemerkt.get("name"), "menge": gemerkt.get("menge"),
                               "preis": None, "bild": gemerkt.get("bild")}
                    m = re.search(r"static/images/([0-9a-f]{16,})/", str(produkt.get("bild") or ""))
                    if m:
                        produkt["_bild_id"] = m.group(1)
            else:
                treffer = await hass.async_add_executor_job(_suchen, client, name, 1)
                produkt = treffer[0] if treffer else None
            if produkt:
                if not str(produkt.get("bild") or "").startswith("data:") and not produkt.get("_bild_id"):
                    m = re.search(r"static/images/([0-9a-f]{16,})/", str(produkt.get("bild") or ""))
                    produkt["_bild_id"] = m.group(1) if m else None
                [produkt] = await bilder_einbetten(hass, [produkt])
                aus[e["id"]] = produkt
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Picnic-Vorschlag für „%s“ fehlgeschlagen: %s", name, err)
    _LOGGER.info("Picnic: %d von %d Artikeln vorgemerkt", len(aus), len(eintraege))
    return aus


async def picnic_final(hass: HomeAssistant, produkte: list[dict], konto: str | None = None) -> list[dict]:
    """Die vorgemerkten Produkte jetzt wirklich in den Warenkorb legen (je mit ihrer Anzahl). Bestellt wird nie."""
    client = picnic_client(hass, konto)
    ergebnisse = []
    for p in produkte:
        aus = {"eid": p.get("eid"), "name": p.get("name"), "ok": False}
        anzahl = max(1, int(p.get("anzahl") or 1))
        try:
            if not p.get("id"):
                raise ValueError("kein Picnic-Produkt gewählt")
            await hass.async_add_executor_job(client.add_product, str(p["id"]), anzahl)
            aus.update(ok=True, anzahl=anzahl)
        except Exception as err:  # noqa: BLE001
            aus["fehler"] = str(err)[:120]
            _LOGGER.warning("Picnic: „%s“ nicht in den Warenkorb gelegt: %s", p.get("name"), err)
        ergebnisse.append(aus)
    _LOGGER.info("Picnic: %d von %d vorgemerkten Artikeln in den Warenkorb gelegt", sum(1 for e in ergebnisse if e["ok"]), len(ergebnisse))
    return ergebnisse


_FARBE = re.compile(r"#\([^)]*\)")
_BEKANNT = ("product-page-description", "product-page-highlights", "product-page-bundle-item", "category-button",
            "product-details-page-root-main-container", "product-page-header", "product-page-image-gallery",
            "product-page-labels", "product-page-actions", "product-page-mood-images")
_TITEL = {"ingredient": "Zutaten", "zutat": "Zutaten", "nutri": "Nährwerte", "naehr": "Nährwerte", "allerg": "Allergene",
          "storage": "Aufbewahrung", "lager": "Aufbewahrung", "origin": "Herkunft", "herkunft": "Herkunft",
          "usage": "Verwendung", "prepar": "Zubereitung", "manufactur": "Hersteller", "hersteller": "Hersteller",
          "warning": "Warnhinweise", "info": "Weitere Informationen"}


def _texte(knoten: Any, aus: list) -> None:
    if isinstance(knoten, dict):
        for k in ("markdown", "text"):
            v = knoten.get(k)
            if isinstance(v, str):
                t = _FARBE.sub("", v).strip()
                if t and t not in aus:
                    aus.append(t)
        for v in knoten.values():
            _texte(v, aus)
    elif isinstance(knoten, list):
        for v in knoten:
            _texte(v, aus)


def _abschnitte(seite: Any, art: Any) -> list[dict]:
    """Weitere Abschnitte der Produktseite (Zutaten, Nährwerte, Allergene …) einsammeln, soweit Picnic sie mitliefert.
    Picnic liefert die Seite als Baum mit IDs; alles mit einer ID „product-page-…“, das wir nicht schon auswerten."""
    if not isinstance(seite, dict):
        return []
    schon = {art.name, art.product_name, art.producer, art.unit_quantity, art.price_per_unit, art.description, *(art.highlights or [])}
    gefunden: list[dict] = []
    ids: list[str] = []

    def suchen(n: Any) -> None:
        if isinstance(n, dict):
            nid = n.get("id")
            if isinstance(nid, str) and nid.startswith("product-page-") and not nid.startswith(_BEKANNT):
                ids.append(nid)
                texte: list = []
                _texte(n, texte)
                texte = [t for t in texte if t not in schon]
                if texte:
                    titel = next((v for k, v in _TITEL.items() if k in nid.lower()), None) or texte[0][:40]
                    if titel == texte[0][:40] and len(texte) > 1:
                        texte = texte[1:]
                    gefunden.append({"titel": titel, "text": "\n".join(texte)[:3000]})
                return
            for v in n.values():
                suchen(v)
        elif isinstance(n, list):
            for v in n:
                suchen(v)

    suchen(seite)
    _LOGGER.info("Picnic-Produktseite: Abschnitte %s", ids or "keine weiteren")
    return gefunden[:12]


def _details(client, produkt_id: str) -> dict | None:
    art = client.get_article(str(produkt_id))
    if art is None:
        return None
    cent = lambda x: round(x / 100, 2) if isinstance(x, (int, float)) else None  # noqa: E731
    return {"id": str(produkt_id), "name": art.name, "produkt": art.product_name, "marke": art.producer,
            "menge": art.unit_quantity, "grundpreis": art.price_per_unit, "preis": cent(art.price),
            "altpreis": cent(art.original_price), "beschreibung": art.description, "merkmale": list(art.highlights or []),
            "mehrfachpack": bool(art.bundle_variant_ids), "_bild_id": art.image_id,
            "abschnitte": _abschnitte(getattr(art, "raw", None), art)}


async def picnic_details(hass: HomeAssistant, produkt_id: str, konto: str | None = None) -> dict | None:
    """Produktinformationen von Picnic (Name, Marke, Preis, Grundpreis, Beschreibung, Merkmale, großes Bild)."""
    client = picnic_client(hass, konto)
    d = await hass.async_add_executor_job(_details, client, produkt_id)
    if not d:
        return None
    bild_id = d.pop("_bild_id", None)
    d["bild"] = await _bild_laden(hass, bild_id, 360) if bild_id else None
    return d
