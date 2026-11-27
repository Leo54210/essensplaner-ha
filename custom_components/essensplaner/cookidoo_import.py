"""Cookidoo-Rezepte (gespeicherte Sammlungen, eigene Rezepte, Wochenplan) in die Rezeptdatenbank der App übernehmen."""
from __future__ import annotations

import asyncio
import html
import logging
import re
from datetime import datetime, timezone
from typing import Any

from .lebensmittel import bereich_raten, vorrat_raten, zeile_lesen

_LOGGER = logging.getLogger(__name__)

SCHRITTE_VERSION = 2  # erhöhen, wenn sich das Übernehmen der Schritte ändert -> vorhandene Rezepte werden aufgefrischt
_beispiele = 0
SCHWIERIGKEIT = {"easy": "einfach", "medium": "normal", "advanced": "anspruchsvoll", "difficult": "anspruchsvoll"}
_TAG = re.compile(r"<[^>]+>")
_MIN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:Min\b|Min\.|Minuten)", re.IGNORECASE)
_STD = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:Std\b|Std\.|Stunden?)", re.IGNORECASE)


def _zahl(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def _bild(url: str | None) -> str | None:
    return url.replace("{transformation}", "t_web_rdp_recipe_584x480_1_5x") if url else None


def _text(roh: Any) -> str:
    t = getattr(roh, "text", None) or getattr(roh, "formatted_text", None) or (roh if isinstance(roh, str) else "")
    t = _TAG.sub("", str(t)).replace(" ", " ")
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def _timer(text: str) -> int | None:
    """Längste Zeitangabe eines Schritts in Minuten (Thermomix: '20 Min./100°C/Stufe 1')."""
    werte = [float(m.replace(",", ".")) for m in _MIN.findall(text)] + [float(h.replace(",", ".")) * 60 for h in _STD.findall(text)]
    werte = [w for w in werte if w >= 1]
    return round(max(werte)) if werte else None


def _zutat(text: str, name: str | None = None, zusatz: str | None = None) -> dict:
    e = zeile_lesen(text)
    n = (name or e["name"]).strip()
    if zusatz:
        n = f"{n}, {zusatz.strip()}"
    return {"menge": e["menge"], "einheit": e["einheit"], "name": n,
            "bereich": bereich_raten(name or e["name"]), "vorrat": vorrat_raten(name or e["name"])}


def schritte_aus_details(d: Any) -> list[dict]:
    global _beispiele
    schritte = []
    gruppen = getattr(d, "step_groups", None) or []
    for gruppe in gruppen:
        titel = (getattr(gruppe, "title", "") or "").strip()
        for i, st in enumerate(getattr(gruppe, "recipe_steps", None) or []):
            roh = str(getattr(st, "formatted_text", "") or "")
            if _beispiele < 4 and roh:
                _beispiele += 1
                _LOGGER.debug("Beispiel Cookidoo-Schritt (Rohformat) %s: title=%r text=%r", getattr(d, "id", "?"), getattr(st, "title", None), roh)
            t = _text(st)
            if not t:
                continue
            schritt = {"text": t, "timerMin": _timer(t), "original": roh}
            if titel and i == 0 and len(gruppen) > 1:
                schritt["abschnitt"] = titel
            schritte.append(schritt)
    return schritte


def rezept_aus_details(d: Any, extra_tags: list[str] | None = None) -> dict:
    """CookidooShoppingRecipeDetails -> Rezept der App"""
    zutaten = [_zutat(f"{getattr(i, 'description', '') or ''} {getattr(i, 'name', '')}".strip(),
                      getattr(i, "name", None), getattr(i, "preparation", None))
               for i in getattr(d, "ingredients", None) or []]
    schritte = schritte_aus_details(d)
    tags = ["Thermomix"]
    for c in getattr(d, "categories", None) or []:
        n = getattr(c, "name", None)
        if n and n not in tags:
            tags.append(n)
    for n in extra_tags or []:
        if n and n not in tags:
            tags.append(n)
    hinweise = [_text(n) for n in getattr(d, "notes", None) or [] if _text(n)]
    sek = _zahl(getattr(d, "total_time", None))
    return {
        "id": f"ck-{d.id}", "titel": d.name, "beschreibung": " ".join(hinweise[:2])[:400],
        "bild": _bild(getattr(d, "image", None) or getattr(d, "thumbnail", None)), "bildPfad": None,
        "portionen": int(getattr(d, "serving_size", None) or 4), "zeitMin": round(sek / 60) if sek else None,
        "schwierigkeit": SCHWIERIGKEIT.get(str(getattr(d, "difficulty", "")).lower(), "normal"),
        "tags": tags[:6], "zutaten": zutaten, "schritte": schritte,
        "quelle": "cookidoo", "cookidooId": d.id, "url": getattr(d, "url", None), "schritteVersion": SCHRITTE_VERSION,
        "cookidooListen": list(extra_tags or []),
    }


def rezept_aus_eigenem(d: Any) -> dict:
    """CookidooCustomRecipe (selbst erstellt) -> Rezept der App"""
    zutaten = [_zutat(str(z)) for z in getattr(d, "ingredients", None) or [] if str(z).strip()]
    schritte = [{"text": t, "timerMin": _timer(t)} for t in (_text(x) for x in getattr(d, "instructions", None) or []) if t]
    sek = _zahl(getattr(d, "total_time", None))
    return {
        "id": f"ckc-{d.id}", "titel": d.name, "beschreibung": " ".join(_text(h) for h in getattr(d, "hints", None) or [])[:400],
        "bild": _bild(getattr(d, "image", None) or getattr(d, "thumbnail", None)), "bildPfad": None,
        "portionen": int(getattr(d, "serving_size", None) or 4), "zeitMin": round(sek / 60) if sek else None,
        "schwierigkeit": "normal", "tags": ["Thermomix", "Eigene Rezepte"], "zutaten": zutaten, "schritte": schritte,
        "quelle": "cookidoo", "cookidooId": d.id, "url": getattr(d, "url", None),
    }


async def gespeicherte_rezepte(api: Any, abonniert: bool = False) -> tuple[dict[str, list[str]], list[Any]]:
    """Alle Rezept-IDs aus den gespeicherten Sammlungen (-> Sammlungsnamen) und die eigenen Rezepte."""
    ids: dict[str, list[str]] = {}

    async def sammlungen(zaehlen: str, holen: str) -> None:
        if not hasattr(api, holen):
            return
        seiten = 1
        if hasattr(api, zaehlen):
            try:
                _, seiten = await getattr(api, zaehlen)()
            except Exception:  # noqa: BLE001
                seiten = 1
        for seite in range(max(1, int(seiten or 1))):
            for samml in await getattr(api, holen)(seite) or []:
                anzahl = sum(len(getattr(k, "recipes", None) or []) for k in getattr(samml, "chapters", None) or [])
                _LOGGER.info("Cookidoo-Sammlung [%s] „%s“: %s Rezepte", "eigene Liste" if "custom" in holen else "abonniert",
                             samml.name, anzahl)
                for kap in getattr(samml, "chapters", None) or []:
                    for r in getattr(kap, "recipes", None) or []:
                        ids.setdefault(r.id, [])
                        if samml.name not in ids[r.id]:
                            ids[r.id].append(samml.name)

    await sammlungen("count_custom_collections", "get_custom_collections")
    if abonniert:
        await sammlungen("count_managed_collections", "get_managed_collections")
    eigene: list[Any] = []
    if hasattr(api, "list_custom_recipes"):
        try:
            eigene = await api.list_custom_recipes() or []
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Eigene Cookidoo-Rezepte nicht lesbar: %s", err)
    _LOGGER.info("Cookidoo gesamt: %s verschiedene Rezepte aus Sammlungen, %s selbst erstellte Rezepte", len(ids), len(eigene))
    return ids, eigene


async def rezepte_importieren(api: Any, fb: Any, vorhandene: set[str], nur: dict[str, list[str]],
                              eigene: list[Any] = ()) -> int:
    """Fehlende Rezepte holen und in Firestore schreiben. Gibt die Zahl neuer Rezepte zurück."""
    jetzt = datetime.now(timezone.utc)
    neu: list[dict] = []
    for rid, sammlungen in nur.items():
        if f"ck-{rid}" in vorhandene:
            continue
        try:
            d = await api.get_recipe_details(rid)
            neu.append(rezept_aus_details(d, sammlungen))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Cookidoo-Rezept %s nicht übernommen: %s", rid, err)
        await asyncio.sleep(0.3)  # Cookidoo nicht überlasten
        if len(neu) >= 25:
            await fb.schreiben("rezepte", setzen=[{**r, "erstelltAm": jetzt} for r in neu], zaehler=False)
            neu = []
    for d in eigene:
        if f"ckc-{d.id}" not in vorhandene:
            try:
                neu.append(rezept_aus_eigenem(d))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Eigenes Cookidoo-Rezept %s nicht übernommen: %s", getattr(d, "id", "?"), err)
    if neu:
        await fb.schreiben("rezepte", setzen=[{**r, "erstelltAm": jetzt} for r in neu], zaehler=False)
    gesamt = sum(1 for rid in nur if f"ck-{rid}" not in vorhandene) + sum(1 for d in eigene if f"ckc-{d.id}" not in vorhandene)
    return gesamt


async def schritte_auffrischen(api: Any, fb: Any) -> int:
    """Bei schon übernommenen Cookidoo-Rezepten nur die Schritte neu holen (Ordner und Änderungen bleiben)."""
    alle = await fb.felder("rezepte", ["quelle", "cookidooId", "schritteVersion"])
    alt = [d for k, d in alle.items() if k.startswith("ck-") and d.get("quelle") == "cookidoo"
           and d.get("cookidooId") and d.get("schritteVersion") != SCHRITTE_VERSION]
    puffer, fertig = [], 0
    for d in alt:
        try:
            det = await api.get_recipe_details(d["cookidooId"])
            puffer.append({"id": d["id"], "schritte": schritte_aus_details(det), "schritteVersion": SCHRITTE_VERSION})
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Schritte von %s nicht aufgefrischt: %s", d["id"], err)
        await asyncio.sleep(0.3)
        if len(puffer) >= 25:
            await fb.schreiben("rezepte", aendern=puffer, zaehler=False)
            fertig += len(puffer)
            puffer = []
    if puffer:
        await fb.schreiben("rezepte", aendern=puffer, zaehler=False)
        fertig += len(puffer)
    return fertig


async def aufraeumen(fb: Any, behalten: set[str]) -> int:
    """Cookidoo-Rezepte entfernen, die in keiner übernommenen Quelle mehr stehen – aber nur, wenn die Familie
    sie nicht angefasst hat (kein Ordner, nicht bearbeitet, nicht im Wochenplan)."""
    rezepte = await fb.felder("rezepte", ["quelle", "kategorieId", "geaendertVon"])
    im_plan = {d.get("rezeptId") for d in (await fb.felder("plan", ["rezeptId"])).values() if d.get("rezeptId")}
    weg = [k for k, d in rezepte.items()
           if d.get("quelle") == "cookidoo" and (k.startswith("ck-") or k.startswith("ckc-")) and k not in behalten
           and not d.get("kategorieId") and k not in im_plan and d.get("geaendertVon") in (None, fb.uid)]
    for i in range(0, len(weg), 400):
        await fb.schreiben("rezepte", loeschen=weg[i:i + 400], zaehler=False)
    return len(weg)
