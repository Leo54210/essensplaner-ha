"""Rezepte von Webseiten übernehmen (Chefkoch und alle Seiten mit schema.org-Rezeptdaten)."""
from __future__ import annotations

import html
import ipaddress
import json
import logging
import re
from typing import Any
from urllib.parse import urlparse

import aiohttp

from .lebensmittel import bereich_raten, vorrat_raten, zeile_lesen

_LOGGER = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/126.0 Mobile Safari/537.36")
_LDJSON = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_OGBILD = re.compile(r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)', re.I)
_OGBILD2 = re.compile(r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']', re.I)
_DAUER = re.compile(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?", re.I)
_MIN = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:Min\b|Min\.|Minuten)", re.I)
_STD = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:Std\b|Std\.|Stunden?)", re.I)


class ImportFehler(Exception):
    """Verständliche Fehlermeldung für die App."""


def _sauber(t: Any) -> str:
    t = html.unescape(re.sub(r"<[^>]+>", " ", str(t or "")))
    return re.sub(r"\s+", " ", t).strip()


def _url_pruefen(url: str) -> str:
    url = (url or "").strip()
    m = re.search(r"https?://\S+", url)  # aus geteiltem Text ("Schau mal: https://…") die Adresse holen
    if m:
        url = m.group(0).rstrip(").,;!\"'")
    teile = urlparse(url)
    if teile.scheme not in ("http", "https") or not teile.hostname or "." not in teile.hostname:
        raise ImportFehler("Das ist kein gültiger Link.")
    try:
        ipaddress.ip_address(teile.hostname)
        raise ImportFehler("Bitte den Link einer Rezeptseite verwenden.")
    except ValueError:
        pass
    if teile.hostname in ("localhost",) or teile.hostname.endswith((".local", ".lan", ".internal")):
        raise ImportFehler("Bitte den Link einer Rezeptseite verwenden.")
    return url


def _rezept_finden(daten: Any) -> dict | None:
    if isinstance(daten, list):
        for x in daten:
            if (r := _rezept_finden(x)) is not None:
                return r
        return None
    if isinstance(daten, dict):
        typ = daten.get("@type")
        if typ == "Recipe" or (isinstance(typ, list) and "Recipe" in typ):
            return daten
        for k in ("@graph", "mainEntity", "itemListElement"):
            if k in daten and (r := _rezept_finden(daten[k])) is not None:
                return r
    return None


def _minuten(iso: Any) -> int | None:
    m = _DAUER.fullmatch(str(iso or "").strip())
    if not m or not any(m.groups()):
        return None
    t, h, mi = (int(x or 0) for x in m.groups())
    return t * 1440 + h * 60 + mi or None


def _portionen(y: Any) -> int:
    if isinstance(y, list):
        y = next((x for x in y if re.search(r"\d", str(x))), y[0] if y else None)
    m = re.search(r"\d+", str(y or ""))
    return max(1, min(50, int(m.group(0)))) if m else 4


def _bild(b: Any) -> str | None:
    if isinstance(b, list):
        b = b[0] if b else None
    if isinstance(b, dict):
        b = b.get("url") or b.get("contentUrl")
    return str(b) if b and str(b).startswith("http") else None


def _timer(text: str) -> int | None:
    werte = [float(x.replace(",", ".")) for x in _MIN.findall(text)] + [float(x.replace(",", ".")) * 60 for x in _STD.findall(text)]
    werte = [w for w in werte if w >= 1]
    return round(max(werte)) if werte else None


def _schritte(anl: Any) -> list[dict]:
    aus: list[dict] = []

    def rein(x: Any, abschnitt: str | None = None) -> None:
        if isinstance(x, str):
            for absatz in re.split(r"\n\s*\n|\r\n\r\n|\n", x):
                t = _sauber(absatz)
                if t:
                    aus.append({"text": t, "timerMin": _timer(t)})
            return
        if isinstance(x, list):
            for i, y in enumerate(x):
                rein(y, abschnitt if i == 0 else None)
            return
        if isinstance(x, dict):
            typ = x.get("@type")
            if typ == "HowToSection":
                start = len(aus)
                rein(x.get("itemListElement") or [], None)
                if len(aus) > start and x.get("name"):
                    aus[start]["abschnitt"] = _sauber(x["name"])
                return
            t = _sauber(x.get("text") or x.get("name") or "")
            if t:
                aus.append({"text": t, "timerMin": _timer(t)})

    rein(anl)
    return aus


def rezept_aus_ldjson(r: dict, url: str) -> dict:
    zutaten = []
    for z in r.get("recipeIngredient") or r.get("ingredients") or []:
        t = _sauber(z)
        if not t:
            continue
        e = zeile_lesen(t)
        e["name"] = re.sub(r"\((?:n|s|e|en|er|nen)\)", "", e["name"]).strip() or e["name"]
        zutaten.append({"menge": e["menge"], "einheit": e["einheit"], "name": e["name"],
                        "bereich": bereich_raten(e["name"]), "vorrat": vorrat_raten(e["name"])})
    tags: list[str] = []
    for quelle in (r.get("recipeCategory"), r.get("keywords")):
        werte = quelle if isinstance(quelle, list) else str(quelle or "").split(",")
        for w in werte:
            w = _sauber(w)
            if w and w not in tags and len(w) <= 30:
                tags.append(w)
    host = urlparse(url).hostname or ""
    quelle = "chefkoch" if "chefkoch" in host else "web"
    zeit = _minuten(r.get("totalTime")) or ((_minuten(r.get("prepTime")) or 0) + (_minuten(r.get("cookTime")) or 0)) or None
    return {
        "titel": _sauber(r.get("name")) or "Importiertes Rezept",
        "beschreibung": _sauber(r.get("description"))[:400],
        "portionen": _portionen(r.get("recipeYield")),
        "zeitMin": zeit, "schwierigkeit": "normal",
        "tags": (["Chefkoch"] if quelle == "chefkoch" else []) + tags[:5],
        "zutaten": zutaten, "schritte": _schritte(r.get("recipeInstructions")),
        "quelle": quelle, "url": url, "kategorieId": None,
        "_bild": _bild(r.get("image")),
    }


async def rezept_laden(session: aiohttp.ClientSession, url: str) -> dict:
    url = _url_pruefen(url)
    try:
        async with session.get(url, headers={"User-Agent": UA, "Accept-Language": "de-DE,de;q=0.9"},
                               timeout=aiohttp.ClientTimeout(total=25), max_redirects=5) as antwort:
            if antwort.status >= 400:
                raise ImportFehler(f"Die Seite antwortet nicht (Fehler {antwort.status}).")
            seite = await antwort.text(errors="replace")
            url = str(antwort.url)
    except ImportFehler:
        raise
    except Exception as err:  # noqa: BLE001
        raise ImportFehler(f"Die Seite konnte nicht geladen werden ({type(err).__name__}).") from err
    for block in _LDJSON.findall(seite):
        try:
            daten = json.loads(block.strip())
        except ValueError:
            continue
        if (r := _rezept_finden(daten)) is not None:
            rezept = rezept_aus_ldjson(r, url)
            if not rezept["_bild"]:  # Hauptfoto notfalls aus den Vorschau-Angaben der Seite
                m = _OGBILD.search(seite) or _OGBILD2.search(seite)
                rezept["_bild"] = html.unescape(m.group(1)) if m else None
            _LOGGER.info("Rezeptfoto gefunden: %s", rezept["_bild"])
            if not rezept["zutaten"] and not rezept["schritte"]:
                raise ImportFehler("Auf der Seite wurden keine Zutaten oder Schritte gefunden.")
            return rezept
    raise ImportFehler("Auf dieser Seite wurde kein Rezept gefunden.")


async def bild_laden(session: aiohttp.ClientSession, url: str, seite: str | None = None) -> tuple[bytes, str] | None:
    # JPEG/PNG bevorzugen – die lassen sich zuschneiden (AVIF kann Home Assistant nicht immer öffnen)
    kopf = {"User-Agent": UA, "Accept": "image/jpeg,image/png;q=0.9,image/webp;q=0.6,image/*;q=0.3"}
    if seite:
        kopf["Referer"] = seite
    try:
        async with session.get(url, headers=kopf, timeout=aiohttp.ClientTimeout(total=25)) as a:
            typ = a.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
            if typ in ("application/octet-stream", "binary/octet-stream"):
                typ = "image/jpeg"
            if a.status >= 400 or not typ.startswith("image/"):
                _LOGGER.warning("Rezeptfoto nicht ladbar (%s, %s): %s", a.status, typ, url)
                return None
            # Komplett lesen: content.read(n) liefert oft nur das erste Datenpaket – das Foto war dann abgeschnitten
            grenze, teile, groesse = 5 * 1024 * 1024, [], 0
            async for stueck in a.content.iter_chunked(65536):
                groesse += len(stueck)
                if groesse > grenze:
                    _LOGGER.warning("Rezeptfoto zu groß (> 5 MB): %s", url)
                    return None
                teile.append(stueck)
            daten = b"".join(teile)
            return (daten, typ) if daten else None
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Rezeptfoto %s nicht geladen: %s", url, err)
        return None
