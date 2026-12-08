"""Rezept aus Fotos lesen (auch Handschrift) – über eine KI-Aufgabe (ai_task) von Home Assistant."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from typing import Any

from homeassistant.core import HomeAssistant

from .lebensmittel import EINHEITEN, bereich_raten, namens_schluessel, vorrat_raten, zeile_lesen
from .web_import import ImportFehler

_LOGGER = logging.getLogger(__name__)

ANWEISUNG = """Du bekommst ein oder mehrere Fotos eines Rezepts (Kochbuchseite, Zeitschrift, Bildschirmfoto oder ein handgeschriebener Zettel).
Lies das Rezept vollständig und gib es als JSON zurück – ohne Erklärungen, ohne Markdown, nur das JSON-Objekt:
{
  "titel": "Name des Gerichts",
  "beschreibung": "ein kurzer Satz, falls vorhanden, sonst leer",
  "portionen": 4,
  "zeitMin": 30,
  "zutaten": [{"menge": 250, "einheit": "g", "name": "Mehl"}],
  "schritte": [{"text": "Arbeitsschritt in ganzen Sätzen", "timerMin": 10}],
  "tags": ["z. B. Kuchen", "vegetarisch"],
  "gericht_foto": false
}
Regeln:
- Alles auf Deutsch. Handschrift sorgfältig entziffern; Abkürzungen ausschreiben (z. B. "Pck." bleibt Einheit, "Msp." bleibt Einheit).
- "menge" ist eine Zahl (Brüche als Dezimalzahl, ½ = 0.5) oder null, wenn keine Menge dasteht ("Salz", "etwas Pfeffer").
- "einheit" ist genau eine dieser Angaben: EINHEITEN. Ohne Einheit (z. B. "2 Eier") eine leere Zeichenkette.
- "name" ohne Menge und Einheit, z. B. "Zwiebeln, gewürfelt".
- Jeder Arbeitsschritt ein eigener Eintrag in sinnvoller Länge; Wartezeiten/Garzeiten als "timerMin" in Minuten, sonst null. Sekunden als Dezimalbruch angeben:
  „2 Min. 30 Sek.“ → 2.5, „45 Sek.“ → 0.75 (unter 10 Minuten auf 10 Sekunden genau, ab 10 Minuten ganze Minuten).
- Zutaten in den Schritten als Platzhalter schreiben, damit sich die Mengen beim Ändern der Portionen mitrechnen:
  - Wird eine Zutat komplett verwendet, schreibe ihren Namen GENAU wie in "zutaten" in geschweiften Klammern – OHNE Menge davor.
    Beispiel: Zutat {"menge": 250, "einheit": "g", "name": "Mehl"} → Schritt: "{Mehl} und {Zucker} verrühren." (die App zeigt daraus "250 g Mehl").
  - Wird nur ein Teil verwendet, die Teilmenge in Klammern und den Namen dahinter: "{100 ml} Milch unterrühren, den Rest später zugeben."
  - Zutaten ohne Menge (Salz, Pfeffer) und Wörter wie "den Teig" ohne Klammern.
- GESAMTMENGEN, DIE AUF MEHRERE SCHRITTE VERTEILT WERDEN – sehr wichtig, besonders bei Backmischungen:
  Zutatenlisten wie "Nur noch hinzufügen: 250 g Butter, 4 Eier" nennen oft die GESAMTMENGE für das ganze Rezept, während die
  Schritte Teilmengen verwenden (z. B. Teig: 100 g Butter und 1 Ei, Belag: 150 g Butter und 3 Eier).
  Die Mengen in den Arbeitsschritten sind maßgeblich. Lies jeden Schritt genau und prüfe für jede Zutat, wie viel wo verwendet wird.
  Wird eine Zutat in mehreren Teilen verwendet, trage sie als GETRENNTE Zutaten mit dem Verwendungszweck in Klammern ein, z. B.
  {"menge": 100, "einheit": "g", "name": "Butter (Teig)"} und {"menge": 150, "einheit": "g", "name": "Butter (Belag)"},
  und schreibe in den Schritten "{Butter (Teig)}" bzw. "{Butter (Belag)}". Die Teilmengen müssen zusammen die Gesamtmenge ergeben.
  Schreibe NIE die Gesamtmenge in einen Schritt, der nur einen Teil verwendet.
- BACKMISCHUNGEN UND FERTIGPRODUKTE (z. B. Dr. Oetker, Kathreiner, Maggi Fix): Die Packung selbst ist EINE Zutat – mit Marke und
  Produktname, z. B. {"menge": 1, "einheit": "Pck.", "name": "Dr. Oetker Backmischung Käsekuchen"}.
  Die Bestandteile, die IN der Packung enthalten sind ("Dies enthält die Packung", "Packungsinhalt", z. B. "Backmischung für den Teig",
  "Mischung für den Belag", "Dekorzucker", Beutel/Tütchen), sind KEINE eigenen Zutaten – sie kommen nicht in "zutaten".
  In den Schritten nennst du diese Bestandteile einfach als Text ohne geschweifte Klammern ("die Backmischung für den Teig").
  In "zutaten" stehen also nur die Packung und alles, was man zusätzlich kaufen bzw. hinzufügen muss (z. B. Butter, Eier, Quark).
- "portionen" und "zeitMin" (Gesamtzeit in Minuten) als Zahl oder null, wenn nicht erkennbar – nicht raten.
- Höchstens 5 kurze Tags.
- "gericht_foto": true, wenn eines der Fotos das fertige Gericht appetitlich zeigt.
- Steht auf den Fotos kein Rezept, gib {"fehler": "kurze Begründung"} zurück."""


def _ki_entitaet(hass: HomeAssistant) -> str | None:
    """Bevorzugte KI-Aufgaben-Entität – sonst die erste vorhandene."""
    try:
        from homeassistant.components.ai_task import DATA_PREFERENCES  # type: ignore[attr-defined]
        pref = hass.data.get(DATA_PREFERENCES)
        if pref and getattr(pref, "gen_data_entity_id", None):
            return pref.gen_data_entity_id
    except Exception:  # noqa: BLE001
        pass
    # Reine Bild-KIs (Bildmodell) nach hinten – die lesen Text schlechter
    staende = [s for s in hass.states.async_all("ai_task") if s.state != "unavailable"]
    staende.sort(key=lambda s: (bool(int(s.attributes.get("supported_features") or 0) & 4), s.entity_id))
    return staende[0].entity_id if staende else None


def _json_aus(text: Any) -> dict:
    if isinstance(text, dict):
        return text
    t = str(text or "").strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    a = t.find("{")
    if a < 0:
        _LOGGER.warning("KI-Antwort ohne JSON: %s", t[:500])
        raise ImportFehler("Die KI hat kein lesbares Rezept geliefert.")
    t = t[a:]
    b = t.rfind("}")
    try:
        return json.loads(t[:b + 1])
    except json.JSONDecodeError:
        # Abgeschnittene Antwort: nie teilweise übernehmen – lieber neu anfragen bzw. Fehler melden
        _LOGGER.warning("KI-Antwort nicht lesbar (%d Zeichen): %s … %s", len(t), t[:300], t[-300:])
        raise ImportFehler("Die Antwort der KI war unvollständig – bitte nochmal versuchen.") from None


def _zahl(x: Any) -> float | None:
    if x is None or x == "":
        return None
    try:
        z = float(str(x).replace(",", "."))
        return int(z) if z == int(z) else round(z, 3)
    except (TypeError, ValueError):
        return None


_ZAHL_TEIL = r"(\d+(?:[.,]\d+)?|½|¼|¾)"
_BRUCH = {"½": 0.5, "¼": 0.25, "¾": 0.75}


def _teilmengen_ausgleichen(zutaten: list[dict], schritte: list[dict]) -> None:
    """Sicherheitsnetz gegen verteilte Gesamtmengen (z. B. 250 g Butter = 100 g Teig + 150 g Belag).
    Wird eine Zutat in einem Schritt mit Teilmenge („{100 g} Butter“) und in einem anderen komplett („{Butter}“)
    verwendet, ist „komplett“ in Wahrheit der Rest – sonst landet die Gesamtmenge doppelt im Rezept."""
    for z in zutaten:
        menge, name = z.get("menge"), z.get("name") or ""
        if not isinstance(menge, (int, float)) or not name:
            continue
        einheit = z.get("einheit") or ""
        teil_muster = re.compile(r"\{" + _ZAHL_TEIL + r"\s*" + re.escape(einheit) + r"\.?\}\s*" + re.escape(name), re.I)
        voll_muster = re.compile(r"\{" + re.escape(name) + r"\}", re.I)
        teile = []
        for s in schritte:
            for m in teil_muster.finditer(s["text"]):
                teile.append(_BRUCH.get(m.group(1)) or float(m.group(1).replace(",", ".")))
        voll = [s for s in schritte if voll_muster.search(s["text"])]
        if not teile or len(voll) != 1:
            continue
        rest = round(menge - sum(teile), 3)
        if rest <= 0:
            continue
        rest = int(rest) if rest == int(rest) else rest
        text = f"{rest} {einheit}".strip()
        voll[0]["text"] = voll_muster.sub(lambda _m: "{" + text + "} " + name, voll[0]["text"], count=1)
        _LOGGER.info("Foto-Import: „%s“ – Restmenge %s statt Gesamtmenge %s %s eingesetzt", name, text, menge, einheit)


def _rezept_aufbereiten(d: dict) -> dict:
    if d.get("fehler"):
        raise ImportFehler(f"Kein Rezept erkannt: {d['fehler']}")
    zutaten = []
    for z in d.get("zutaten") or []:
        if isinstance(z, str):
            e = zeile_lesen(z)
        else:
            name = str(z.get("name") or "").strip()
            if not name:
                continue
            einheit = str(z.get("einheit") or "").strip()
            if einheit not in EINHEITEN:
                # unbekannte Einheit: Zeile wie Freitext lesen lassen
                e = zeile_lesen(f"{z.get('menge') or ''} {einheit} {name}".strip())
            else:
                e = {"menge": _zahl(z.get("menge")), "einheit": einheit, "name": name}
        zutaten.append({"menge": e["menge"], "einheit": e["einheit"], "name": e["name"],
                        "bereich": bereich_raten(e["name"]), "vorrat": vorrat_raten(e["name"])})
    schritte = []
    for s in d.get("schritte") or []:
        text = (s if isinstance(s, str) else s.get("text") or "").strip()
        if text:
            t = None if isinstance(s, str) else _zahl(s.get("timerMin"))
            if t and t > 0:
                t = int(round(t)) if t >= 10 else round(round(t * 6) / 6, 3)
                t = int(t) if t == int(t) else t
            schritte.append({"text": text, "timerMin": t if t and t > 0 else None})
    # Platzhalter prüfen: {Zutat} muss eine Zutat sein, {150 g} eine Menge – sonst Klammern entfernen
    namen = {z["name"].strip().lower() for z in zutaten} | {namens_schluessel(z["name"]) for z in zutaten}
    def pruefen(m: re.Match) -> str:
        inhalt = m.group(1).strip()
        if inhalt.lower() in namen or namens_schluessel(inhalt) in namen or re.match(r"^[\d½¼¾⅓⅔]", inhalt):
            return "{" + inhalt + "}"
        return inhalt
    for s in schritte:
        s["text"] = re.sub(r"\{([^{}\n]{1,60})\}", pruefen, s["text"])
    _teilmengen_ausgleichen(zutaten, schritte)
    if not zutaten and not schritte:
        raise ImportFehler("Auf den Fotos wurde kein Rezept erkannt.")
    portionen = _zahl(d.get("portionen"))
    zeit = _zahl(d.get("zeitMin"))
    return {
        "titel": str(d.get("titel") or "").strip()[:120] or "Rezept vom Foto",
        "beschreibung": str(d.get("beschreibung") or "").strip()[:400],
        "portionen": int(portionen) if portionen and portionen > 0 else 4,
        "zeitMin": int(zeit) if zeit and zeit > 0 else None,
        "schwierigkeit": "normal",
        "tags": ["Foto"] + [str(t)[:30] for t in (d.get("tags") or []) if str(t).strip()][:5],
        "zutaten": zutaten, "schritte": schritte,
        "quelle": "foto", "url": None, "kategorieId": None,
        "_gericht_foto": bool(d.get("gericht_foto")),
    }


async def rezept_aus_fotos(hass: HomeAssistant, bilder: list[tuple[bytes, str]]) -> dict:
    """Bilder (Inhalt, MIME-Typ) per KI-Aufgabe in ein Rezept verwandeln."""
    entitaet = _ki_entitaet(hass)
    if not entitaet:
        raise ImportFehler("In Home Assistant ist keine KI eingerichtet. Bitte z. B. „Google Gemini“ hinzufügen "
                           "(Einstellungen → Geräte & Dienste) – dann klappt das Lesen von Fotos.")
    medien = hass.config.media_dirs or {"local": hass.config.path("media")}
    schluessel, ordner = next(iter(medien.items()))
    ziel = os.path.join(ordner, "essensplaner-import")
    namen = [f"{uuid.uuid4().hex}.{'png' if 'png' in typ else 'jpg'}" for _, typ in bilder]

    def schreiben() -> None:
        os.makedirs(ziel, exist_ok=True)
        for (inhalt, _), n in zip(bilder, namen):
            with open(os.path.join(ziel, n), "wb") as f:
                f.write(inhalt)

    def aufraeumen() -> None:
        for n in namen:
            try:
                os.remove(os.path.join(ziel, n))
            except OSError:
                pass

    await hass.async_add_executor_job(schreiben)
    daten_aufruf = {
        "task_name": "Essensplaner: Rezept vom Foto",
        "entity_id": entitaet,
        "instructions": ANWEISUNG.replace("EINHEITEN", ", ".join(f'"{e}"' for e in EINHEITEN if e)),
        "attachments": [{"media_content_id": f"media-source://media_source/{schluessel}/essensplaner-import/{n}",
                         "media_content_type": "image/png" if n.endswith("png") else "image/jpeg"} for n in namen],
    }
    antwort = None
    rezept: dict = {}
    try:
        # Die KI-Dienste sind manchmal kurz überlastet (503) – dann mit Pausen erneut versuchen
        for versuch, pause in enumerate((0, 4, 12, 30)):
            if pause:
                await asyncio.sleep(pause)
            try:
                antwort = await hass.services.async_call("ai_task", "generate_data", daten_aufruf, blocking=True, return_response=True)
            except Exception as err:  # noqa: BLE001
                text = str(err)
                voruebergehend = any(x in text for x in ("503", "UNAVAILABLE", "overloaded", "high demand", "429", "RESOURCE_EXHAUSTED", "500", "timeout", "Timeout"))
                _LOGGER.warning("KI-Aufgabe fehlgeschlagen (Versuch %d): %s", versuch + 1, text[:300])
                if not voruebergehend or versuch == 3:
                    if voruebergehend:
                        raise ImportFehler("Die KI ist gerade überlastet. Bitte in ein paar Minuten nochmal versuchen.") from err
                    raise ImportFehler(f"Die KI konnte das Foto nicht lesen ({text[:200]}).") from err
                continue
            # Antwort muss vollständig lesbar sein – sonst neu anfragen (höchstens zweimal)
            try:
                rezept = _rezept_aufbereiten(_json_aus((antwort or {}).get("data")))
                break
            except ImportFehler as err:
                unvollstaendig = "unvollständig" in str(err) or "kein lesbares" in str(err)
                if not unvollstaendig or versuch >= 2:
                    raise
                _LOGGER.warning("KI-Antwort unvollständig – frage erneut an (Versuch %d)", versuch + 1)
    finally:
        await hass.async_add_executor_job(aufraeumen)
    return rezept
