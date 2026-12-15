"""Datensicherung der Essensplaner-App in Home Assistant.

Jede Nacht (03:30) werden alle Firestore-Sammlungen unverändert (mit Datentypen) als gzip-JSON gesichert und alle
Bilder aus Firebase Storage heruntergeladen. Ablage: /config/essensplaner_backup (NICHT /config/www, damit nichts
öffentlich erreichbar ist). Weil der Ordner in /config liegt, steckt er auch in jeder Home-Assistant-Sicherung.

Aufbau:
  essensplaner_backup/
    dateien/<pfad in Storage>        Bilder, einmal geladen und danach nur noch bei Änderung (inkrementell)
    2026-12-15/daten.json.gz         Stand der Datenbank an diesem Tag + Liste der Bilder (mit md5 und Token)
    2026-12-15_1130_vor_wiederherstellung/daten.json.gz
Aufbewahrung: die letzten 14 Tage, dazu der erste Stand jedes Monats für 12 Monate; Sicherungen vor einer
Wiederherstellung 30 Tage.
"""
from __future__ import annotations

import asyncio
import base64
import gzip
import hashlib
import json
import logging
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import unquote

from homeassistant.components import persistent_notification
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .firebase import DB, Firebase, FirebaseFehler

_LOGGER = logging.getLogger(__name__)

ORDNER = "essensplaner_backup"
# Sammlungen der App. Bewusst nicht dabei: auftraege (kurzlebig), picnicprodukte (Zwischenspeicher, lädt HA neu),
# meta (Zähler), freigaben (nur einzeln lesbar).
SAMMLUNGEN = ["rezepte", "plan", "einkauf", "bereiche", "kategorien", "personen", "abstimmungen", "zutatbilder",
              "verworfen", "picnic", "timer", "kochen", "benutzer"]
UNTER = {"rezepte": ["verlauf", "fotos", "kochlog"]}
STORAGE_ORDNER = ["rezepte/", "zutatbilder/", "ergebnisse/"]
# Nur wiederherstellen, wenn ausdrücklich gewählt: Konten (darf das HA-Konto meist nicht) und der Live-Kochstand
NUR_AUSDRUECKLICH = {"benutzer", "kochen"}
TAGE_BEHALTEN = 14
MONATE_BEHALTEN = 12
VOR_WIEDERHERSTELLUNG_TAGE = 30


class EssensplanerBackup:
    def __init__(self, hass: HomeAssistant, entry, fb: Firebase) -> None:
        self.hass = hass
        self.entry = entry
        self.fb = fb
        self.basis = hass.config.path(ORDNER)
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.backup")
        self._sperre = asyncio.Lock()
        self.status: dict[str, Any] = {}
        self._hoerer: list = []
        self.laeuft: str | None = None  # "sicherung" / "wiederherstellung"

    # ------------------------------------------------------------ Start / Zeitplan
    async def starten(self) -> None:
        self.status = await self._store.async_load() or {}
        self.status["sicherungen"] = await self.hass.async_add_executor_job(self._sicherungen_auflisten)
        self.entry.async_on_unload(async_track_time_change(self.hass, self._nachts, hour=3, minute=30, second=0))
        letzte = self.status.get("letzte_erfolgreich")
        if not letzte or dt_util.utcnow() - dt_util.parse_datetime(letzte) > timedelta(hours=26):
            # Nachholen, wenn HA zur geplanten Zeit aus war (mit Abstand zum Start)
            self.entry.async_on_unload(async_call_later(self.hass, 600, self._nachholen))
        self._melden()

    @callback
    def _nachts(self, _jetzt) -> None:
        self.entry.async_create_background_task(self.hass, self.sichern(), "essensplaner_backup")

    @callback
    def _nachholen(self, _jetzt) -> None:
        self.entry.async_create_background_task(self.hass, self.sichern(), "essensplaner_backup_nachholen")

    @callback
    def hoeren(self, fn) -> callable:
        self._hoerer.append(fn)
        return lambda: self._hoerer.remove(fn)

    @callback
    def _melden(self) -> None:
        for fn in list(self._hoerer):
            fn()

    async def _speichern(self) -> None:
        await self._store.async_save({k: v for k, v in self.status.items() if k != "sicherungen"})

    # ------------------------------------------------------------ Sichern
    async def sichern(self, name: str | None = None) -> dict[str, Any]:
        async with self._sperre:
            self.laeuft = "sicherung"
            self._melden()
            beginn = dt_util.utcnow()
            try:
                ergebnis = await self._sichern(name)
            except Exception as err:  # noqa: BLE001 - jede Panne melden, HA soll weiterlaufen
                _LOGGER.exception("Datensicherung fehlgeschlagen")
                self.status["letzter_fehler"] = f"{dt_util.now():%d.%m. %H:%M}: {err}"
                persistent_notification.async_create(
                    self.hass, f"Die nächtliche Sicherung des Essensplaners ist fehlgeschlagen:\n\n`{err}`",
                    title="Essensplaner: Sicherung fehlgeschlagen", notification_id="essensplaner_backup")
                raise
            else:
                self.status.update({"letzte_erfolgreich": beginn.isoformat(), "letzter_fehler": None, **ergebnis,
                                    "dauer_s": round((dt_util.utcnow() - beginn).total_seconds())})
                persistent_notification.async_dismiss(self.hass, "essensplaner_backup")
                return ergebnis
            finally:
                self.laeuft = None
                self.status["sicherungen"] = await self.hass.async_add_executor_job(self._sicherungen_auflisten)
                await self._speichern()
                self._melden()

    async def _sichern(self, name: str | None) -> dict[str, Any]:
        dokumente: list[dict] = []
        anzahl: dict[str, int] = {}
        for s in SAMMLUNGEN:
            try:
                docs = await self.fb.roh_liste(s)
            except FirebaseFehler as err:
                if "Berechtigung" in str(err):
                    _LOGGER.warning("Sicherung: keine Leserechte für %s", s)
                    continue
                raise
            anzahl[s] = len(docs)
            for d in docs:
                pfad = d["name"].split("/documents/", 1)[1]
                dokumente.append({"pfad": pfad, "fields": d.get("fields", {})})
                for u in UNTER.get(s, []):
                    for ud in await self.fb.roh_liste(f"{pfad}/{u}"):
                        dokumente.append({"pfad": ud["name"].split("/documents/", 1)[1], "fields": ud.get("fields", {})})
                        anzahl[f"{s}/{u}"] = anzahl.get(f"{s}/{u}", 0) + 1

        # Bilder: nur neue oder geänderte herunterladen
        dateien: dict[str, dict] = {}
        bekannt: dict[str, str] = self.status.get("md5", {})  # Pfad → md5 der lokal liegenden Datei
        neu = 0
        pfade: set[str] = set()
        for ordner in STORAGE_ORDNER:
            try:
                pfade |= set(await self.fb.storage_liste(ordner))
            except FirebaseFehler as err:
                _LOGGER.warning("Sicherung: Ordner %s nicht auflistbar (%s), nehme die Links aus der Datenbank", ordner, err)
        # Zusätzlich alle Bilder, auf die die Datenbank verlinkt (falls Auflisten nicht erlaubt ist oder etwas fehlt)
        for treffer in re.findall(r"firebasestorage\.googleapis\.com/v0/b/[^/]+/o/([^?\"\\\s]+)", json.dumps(dokumente)):
            pfad = unquote(treffer)
            if any(pfad.startswith(o) for o in STORAGE_ORDNER):
                pfade.add(pfad)
        if True:
            for pfad in sorted(pfade):
                info = await self.fb.storage_info(pfad)
                if not info:
                    continue
                ziel = os.path.join(self.basis, "dateien", pfad)
                m = info.get("md5Hash")
                vorhanden = bekannt.get(pfad) == m and m and await self.hass.async_add_executor_job(os.path.exists, ziel)
                if not vorhanden:
                    inhalt, _typ = await self.fb.herunterladen(pfad)
                    await self.hass.async_add_executor_job(self._datei_schreiben, ziel, inhalt)
                    m = m or base64.b64encode(hashlib.md5(inhalt).digest()).decode()
                    neu += 1
                bekannt[pfad] = m
                dateien[pfad] = {"md5": info.get("md5Hash"), "typ": info.get("contentType"),
                                 "groesse": int(info.get("size") or 0),
                                 "token": (info.get("downloadTokens") or "").split(",")[0] or None}

        jetzt = dt_util.now()
        ordnername = name or f"{jetzt:%Y-%m-%d}"
        inhalt = {"format": 1, "erstellt": jetzt.isoformat(), "projekt_db": DB, "anzahl": anzahl,
                  "dokumente": dokumente, "dateien": dateien}
        await self.hass.async_add_executor_job(self._stand_schreiben, ordnername, inhalt)
        await self.hass.async_add_executor_job(self._aufraeumen)
        groesse = await self.hass.async_add_executor_job(self._ordnergroesse)
        _LOGGER.info("Essensplaner gesichert: %s Dokumente, %s Bilder (%s neu) → %s", len(dokumente), len(dateien), neu, ordnername)
        self.status["md5"] = {k: v for k, v in bekannt.items() if k in dateien}
        return {"dokumente": len(dokumente), "dateien": len(dateien), "dateien_neu": neu, "anzahl": anzahl,
                "groesse_mb": round(groesse / 1048576, 1), "letzter_ordner": ordnername}

    # ------------------------------------------------------------ Dateisystem (Executor)
    @staticmethod
    def _datei_schreiben(ziel: str, inhalt: bytes) -> None:
        os.makedirs(os.path.dirname(ziel), exist_ok=True)
        tmp = ziel + ".tmp"
        with open(tmp, "wb") as f:
            f.write(inhalt)
        os.replace(tmp, ziel)

    def _stand_schreiben(self, ordnername: str, inhalt: dict) -> None:
        ziel = os.path.join(self.basis, ordnername)
        os.makedirs(ziel, exist_ok=True)
        tmp = os.path.join(ziel, "daten.json.gz.tmp")
        with gzip.open(tmp, "wt", encoding="utf-8") as f:
            json.dump(inhalt, f, ensure_ascii=False)
        os.replace(tmp, os.path.join(ziel, "daten.json.gz"))
        with open(os.path.join(self.basis, "LIESMICH.txt"), "w", encoding="utf-8") as f:
            f.write("Datensicherung der Essensplaner-App (automatisch von Home Assistant, jede Nacht 03:30).\n"
                    "Wiederherstellen: Entwicklerwerkzeuge → Aktionen → „Essensplaner: Sicherung wiederherstellen“.\n"
                    "Ordner dateien/ = Bilder, Datumsordner = Stand der Datenbank. Bitte nicht nach /config/www kopieren.\n")

    def _sicherungen_auflisten(self) -> list[str]:
        if not os.path.isdir(self.basis):
            return []
        return sorted((n for n in os.listdir(self.basis)
                       if n[:4].isdigit() and os.path.exists(os.path.join(self.basis, n, "daten.json.gz"))), reverse=True)

    def _aufraeumen(self) -> None:
        heute = dt_util.now().date()
        tage = [n for n in self._sicherungen_auflisten() if len(n) == 10]
        behalten = set(tage[:TAGE_BEHALTEN])
        monate: dict[str, str] = {}
        for n in sorted(tage):  # ältester Stand je Monat
            monate.setdefault(n[:7], n)
        behalten |= set(sorted(monate.values(), reverse=True)[:MONATE_BEHALTEN])
        for n in self._sicherungen_auflisten():
            try:
                datum = datetime.strptime(n[:10], "%Y-%m-%d").date()
            except ValueError:
                continue
            weg = (n not in behalten) if len(n) == 10 else (heute - datum).days > VOR_WIEDERHERSTELLUNG_TAGE
            if weg:
                shutil.rmtree(os.path.join(self.basis, n), ignore_errors=True)

    def _ordnergroesse(self) -> int:
        summe = 0
        for wurzel, _o, dateien in os.walk(self.basis):
            summe += sum(os.path.getsize(os.path.join(wurzel, d)) for d in dateien)
        return summe

    def _stand_laden(self, ordnername: str) -> dict:
        with gzip.open(os.path.join(self.basis, ordnername, "daten.json.gz"), "rt", encoding="utf-8") as f:
            return json.load(f)

    # ------------------------------------------------------------ Wiederherstellen
    async def wiederherstellen(self, datum: str | None, sammlungen: list[str] | None, modus: str,
                               dateien: bool, dokument_ids: list[str] | None = None) -> dict[str, Any]:
        verfuegbar = await self.hass.async_add_executor_job(self._sicherungen_auflisten)
        if not verfuegbar:
            raise ValueError("Es gibt noch keine Sicherung.")
        ordner = datum or next((n for n in verfuegbar if len(n) == 10), verfuegbar[0])
        if ordner not in verfuegbar:
            raise ValueError(f"Keine Sicherung „{ordner}“. Vorhanden: {', '.join(verfuegbar[:20])}")
        stand = await self.hass.async_add_executor_job(self._stand_laden, ordner)

        # Zuerst den jetzigen Zustand sichern, damit sich die Wiederherstellung rückgängig machen lässt
        vorher = f"{dt_util.now():%Y-%m-%d_%H%M}_vor_wiederherstellung"
        await self.sichern(vorher)

        async with self._sperre:
            self.laeuft = "wiederherstellung"
            self._melden()
            try:
                ergebnis = await self._wiederherstellen(stand, sammlungen, modus, dateien, dokument_ids)
            finally:
                self.laeuft = None
                self._melden()
        ergebnis |= {"sicherung": ordner, "vorher_gesichert_als": vorher}
        self.status["letzte_wiederherstellung"] = {"am": dt_util.utcnow().isoformat(), **{k: v for k, v in ergebnis.items() if k != "fehler_details"}}
        await self._speichern()
        self._melden()
        return ergebnis

    async def _wiederherstellen(self, stand: dict, sammlungen: list[str] | None, modus: str, mit_dateien: bool,
                                dokument_ids: list[str] | None) -> dict[str, Any]:
        def gewaehlt(pfad: str) -> bool:
            teile = pfad.split("/")
            if sammlungen and teile[0] not in sammlungen:
                return False
            if not sammlungen and teile[0] in NUR_AUSDRUECKLICH:
                return False
            return not dokument_ids or teile[1] in dokument_ids

        docs = [d for d in stand["dokumente"] if gewaehlt(d["pfad"])]

        # 1) Bilder, die in Storage fehlen, wieder hochladen. Vergibt Storage einen neuen Token, werden die Links
        #    in den Dokumenten entsprechend umgeschrieben.
        token_neu: dict[str, str] = {}
        bilder_hoch = bilder_fehler = 0
        if mit_dateien:
            text = json.dumps(docs)
            for pfad, info in stand.get("dateien", {}).items():
                if dokument_ids and not any(i in pfad for i in dokument_ids):
                    continue
                if await self.fb.storage_info(pfad):
                    continue
                lokal = os.path.join(self.basis, "dateien", pfad)
                if not os.path.exists(lokal):
                    bilder_fehler += 1
                    continue
                inhalt = await self.hass.async_add_executor_job(lambda p=lokal: open(p, "rb").read())
                try:
                    tok = await self.fb.hochladen_mit_token(pfad, inhalt, info.get("typ") or "image/jpeg", info.get("token"))
                except FirebaseFehler as err:
                    _LOGGER.warning("Bild %s nicht wiederhergestellt: %s", pfad, err)
                    bilder_fehler += 1
                    continue
                bilder_hoch += 1
                if info.get("token") and tok and tok != info["token"]:
                    token_neu[info["token"]] = tok
            if token_neu:
                for alt, neu in token_neu.items():
                    text = text.replace(alt, neu)
                docs = json.loads(text)

        # 2) Aktuellen Bestand nur lesen, wenn der Modus ihn braucht
        aktuell: set[str] = set()
        if modus in ("nur_fehlende", "ersetzen"):
            aktuell = await self._aktuelle_pfade(sammlungen or SAMMLUNGEN)
        if modus == "nur_fehlende":
            docs = [d for d in docs if d["pfad"] not in aktuell]

        # 3) Dokumente zurückschreiben (Elterndokumente vor Unterdokumenten)
        docs.sort(key=lambda d: d["pfad"].count("/"))
        writes = [{"update": {"name": f"{DB}/{d['pfad']}", "fields": d["fields"]}} for d in docs]

        # 4) „ersetzen“: alles löschen, was es in der Sicherung nicht gab (nur gewählte Sammlungen, nie Benutzerkonten)
        geloescht = 0
        if modus == "ersetzen":
            im_backup = {d["pfad"] for d in docs}
            for pfad in sorted(aktuell, key=lambda x: -x.count("/")):
                teile = pfad.split("/")
                if teile[0] == "benutzer" or pfad in im_backup or not gewaehlt(pfad):
                    continue
                writes.append({"delete": f"{DB}/{pfad}"})
                geloescht += 1

        ok = fehler = 0
        fehler_je: dict[str, int] = {}
        for i in range(0, len(writes), 100):
            block = writes[i:i + 100]
            try:
                await self.fb.roh_commit(block)
                ok += len(block)
                continue
            except FirebaseFehler:
                pass
            for w in block:  # einzeln, damit ein verbotenes Dokument nicht den ganzen Block kippt
                try:
                    await self.fb.roh_commit([w])
                    ok += 1
                except FirebaseFehler:
                    fehler += 1
                    name = (w.get("update") or {}).get("name") or w.get("delete", "")
                    teile = name.split("/documents/", 1)[-1].split("/")
                    schluessel = teile[0] if len(teile) <= 2 else f"{teile[0]}/{teile[2]}"
                    fehler_je[schluessel] = fehler_je.get(schluessel, 0) + 1

        # 5) App und HA Bescheid geben, dass neu geladen werden muss
        signal = [{"transform": {"document": f"{DB}/meta/{z}", "fieldTransforms": [
            {"fieldPath": "version", "increment": {"integerValue": "1"}},
            {"fieldPath": "am", "setToServerValue": "REQUEST_TIME"}]}} for z in ("einkauf", "plan", "bereiche", "signal")]
        try:
            await self.fb.roh_commit(signal)
        except FirebaseFehler:
            pass

        ergebnis = {"modus": modus, "geschrieben": ok, "geloescht": geloescht, "fehler": fehler, "fehler_je_sammlung": fehler_je,
                    "bilder_hochgeladen": bilder_hoch, "bilder_fehler": bilder_fehler, "links_umgeschrieben": len(token_neu)}
        if fehler:
            ergebnis["hinweis"] = ("Einige Dokumente durfte das Home-Assistant-Konto nicht schreiben (z. B. Benutzer, Zutatbilder "
                                   "oder fremde Fotos/Kochprotokolle). Für eine vollständige Wiederherstellung dem HA-Konto in der "
                                   "App vorübergehend die Rolle „Admin“ geben und die Aktion erneut ausführen.")
        _LOGGER.info("Essensplaner wiederhergestellt: %s", ergebnis)
        return ergebnis

    async def _aktuelle_pfade(self, sammlungen: list[str]) -> set[str]:
        pfade: set[str] = set()
        for s in sammlungen:
            try:
                docs = await self.fb.roh_liste(s)
            except FirebaseFehler:
                continue
            for d in docs:
                pfad = d["name"].split("/documents/", 1)[1]
                pfade.add(pfad)
                for u in UNTER.get(s, []):
                    try:
                        pfade |= {x["name"].split("/documents/", 1)[1] for x in await self.fb.roh_liste(f"{pfad}/{u}")}
                    except FirebaseFehler:
                        pass
        return pfade
