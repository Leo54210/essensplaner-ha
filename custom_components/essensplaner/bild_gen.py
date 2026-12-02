"""Zutatenbilder per KI erzeugen (ai_task.generate_image) – nur auf ausdrücklichen Wunsch aus der App."""
from __future__ import annotations

import asyncio
import io
import logging
import os
import uuid

from homeassistant.core import HomeAssistant

from .web_import import ImportFehler

_LOGGER = logging.getLogger(__name__)

BILD_FEATURE = 4  # AITaskEntityFeature.GENERATE_IMAGE
STIL_VORLAGEN = ("tomato.png", "garlic.png")
SPOON = "https://img.spoonacular.com/ingredients_250x250/"

ANWEISUNG = """Create a photorealistic product photo of ONE item from a German supermarket shopping list, for an app icon.
Item (German name): "{name}".
{hinweis}Rules:
- If it is food: show the food itself. Sauces, liquids, spices, powders or spreads go in a small plain white bowl or glass. No packaging.
- If it is a household or non-food product (cleaning agent, toilet product, hygiene item, etc.): show a generic, unbranded version of the product. Never show it as food.
- Never show brand logos, labels or any text.
- Pure white background (#FFFFFF), soft even studio light, only a very subtle soft shadow.
- Slightly elevated three-quarter view, centered, the item fills about 75 % of a square frame.
- Crisp and clean, like a stock product photo.
{vorlage}{variante}"""
HINWEIS = "What the user means by it (German, follow this closely): \"{text}\"\n"
VORLAGE = "- The attached images show OTHER items. Match only their photographic style (lighting, angle, white background, scale). Do not draw those ingredients.\n"
VARIANTEN = ("", "- Variation: a slightly different arrangement.\n", "- Variation: a different angle.\n",
             "- Variation: a different portion or piece size.\n", "- Variation: a more top-down view.\n")


def bild_entitaet(hass: HomeAssistant) -> str | None:
    """KI-Aufgaben-Entität, die Bilder erzeugen kann (bevorzugt die in HA eingestellte)."""
    try:
        from homeassistant.components.ai_task import DATA_PREFERENCES  # type: ignore[attr-defined]
        pref = hass.data.get(DATA_PREFERENCES)
        if pref and getattr(pref, "gen_image_entity_id", None):
            return pref.gen_image_entity_id
    except Exception:  # noqa: BLE001
        pass
    ids = sorted(s.entity_id for s in hass.states.async_all("ai_task")
                 if s.state != "unavailable" and int(s.attributes.get("supported_features") or 0) & BILD_FEATURE)
    return ids[0] if ids else None


def _aufbereiten(inhalt: bytes) -> bytes:
    """Auf ein weißes Quadrat 512×512 bringen und als JPEG speichern."""
    from PIL import Image  # noqa: PLC0415

    bild = Image.open(io.BytesIO(inhalt))
    if bild.mode in ("RGBA", "LA", "P"):
        bild = bild.convert("RGBA")
        weiss = Image.new("RGBA", bild.size, (255, 255, 255, 255))
        weiss.alpha_composite(bild)
        bild = weiss
    bild = bild.convert("RGB")
    bild.thumbnail((512, 512))
    quadrat = Image.new("RGB", (512, 512), (255, 255, 255))
    quadrat.paste(bild, ((512 - bild.width) // 2, (512 - bild.height) // 2))
    aus = io.BytesIO()
    quadrat.save(aus, "JPEG", quality=88)
    return aus.getvalue()


def _bild_lesen(hass: HomeAssistant, media_id: str) -> bytes:
    """Von ai_task gespeichertes Bild (media-source://ai_task/image/<datei>) lesen und danach löschen."""
    datei = os.path.basename(media_id.rstrip("/"))
    if not datei or "/image/" not in media_id:
        raise ImportFehler(f"Unerwartete Bildadresse: {media_id[:120]}")
    ordner = list((hass.config.media_dirs or {"local": hass.config.path("media")}).values())[0]
    pfad = os.path.join(ordner, "ai_task", "image", datei)
    with open(pfad, "rb") as f:
        inhalt = f.read()
    try:
        os.remove(pfad)
    except OSError:
        pass
    return inhalt


async def zutat_bilder(hass: HomeAssistant, session, name: str, anzahl: int, hinweis: str = "") -> list[bytes]:
    """Erzeugt bis zu `anzahl` Bildvorschläge (JPEG). Fehler einzelner Bilder werden übersprungen."""
    entitaet = bild_entitaet(hass)
    if not entitaet:
        raise ImportFehler("In Home Assistant ist keine Bild-KI eingerichtet (KI-Aufgabe mit Bildmodell, z. B. „Google AI Bilder“).")

    # Stilvorlagen (zwei vorhandene Zutatenbilder) in den Medienordner legen
    medien = hass.config.media_dirs or {"local": hass.config.path("media")}
    schluessel, ordner = next(iter(medien.items()))
    ziel = os.path.join(ordner, "essensplaner-import")
    vorlagen: list[str] = []
    for datei in STIL_VORLAGEN:
        try:
            async with session.get(SPOON + datei, timeout=15) as r:
                if r.status == 200:
                    inhalt = await r.read()
                    n = f"stil-{uuid.uuid4().hex}.png"

                    def schreiben(inhalt=inhalt, n=n) -> None:
                        os.makedirs(ziel, exist_ok=True)
                        with open(os.path.join(ziel, n), "wb") as f:
                            f.write(inhalt)

                    await hass.async_add_executor_job(schreiben)
                    vorlagen.append(n)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Stilvorlage %s nicht geladen: %s", datei, err)

    def aufraeumen() -> None:
        for n in vorlagen:
            try:
                os.remove(os.path.join(ziel, n))
            except OSError:
                pass

    ergebnisse: list[bytes] = []
    letzter_fehler = ""
    try:
        for i in range(max(1, min(5, anzahl))):
            aufruf = {
                "task_name": "Essensplaner Zutatenbild",
                "entity_id": entitaet,
                "instructions": ANWEISUNG.format(name=name, hinweis=HINWEIS.format(text=hinweis.replace('"', "'")[:300]) if hinweis.strip() else "", vorlage=VORLAGE if vorlagen else "", variante=VARIANTEN[i % len(VARIANTEN)]),
            }
            if vorlagen:
                aufruf["attachments"] = [{"media_content_id": f"media-source://media_source/{schluessel}/essensplaner-import/{n}",
                                          "media_content_type": "image/png"} for n in vorlagen]
            for versuch, pause in enumerate((0, 5, 15)):
                if pause:
                    await asyncio.sleep(pause)
                try:
                    antwort = await hass.services.async_call("ai_task", "generate_image", aufruf, blocking=True, return_response=True)
                    inhalt = await hass.async_add_executor_job(_bild_lesen, hass, str(antwort.get("media_source_id") or ""))
                    ergebnisse.append(await hass.async_add_executor_job(_aufbereiten, inhalt))
                    break
                except Exception as err:  # noqa: BLE001
                    letzter_fehler = str(err)
                    voruebergehend = any(x in letzter_fehler for x in ("503", "UNAVAILABLE", "overloaded", "429", "RESOURCE_EXHAUSTED", "500", "imeout"))
                    _LOGGER.warning("Zutatenbild %d/%d fehlgeschlagen (Versuch %d): %s", i + 1, anzahl, versuch + 1, letzter_fehler[:300])
                    if not voruebergehend:
                        break
    finally:
        await hass.async_add_executor_job(aufraeumen)
    if not ergebnisse:
        if "limit: 0" in letzter_fehler or "free_tier" in letzter_fehler.lower() or "billing" in letzter_fehler.lower():
            raise ImportFehler("Google erlaubt Bildgenerierung nur mit kostenpflichtigem API-Tarif. Bitte den Gemini-Schlüssel in Google AI Studio auf „Paid“ umstellen.")
        raise ImportFehler(f"Die KI hat kein Bild erzeugt ({letzter_fehler[:200] or 'unbekannter Fehler'}).")
    return ergebnisse
