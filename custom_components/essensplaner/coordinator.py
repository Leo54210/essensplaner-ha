"""Holt Einkaufsliste und Essensplan aus der App und gleicht Cookidoo ab."""
from __future__ import annotations

import asyncio

import hashlib
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .cookidoo_import import aufraeumen, gespeicherte_rezepte, rezept_aus_eigenem, rezepte_importieren, schritte_auffrischen
from .const import (CONF_COOKIDOO_ABONNIERT, CONF_COOKIDOO_AUFRAEUMEN, CONF_COOKIDOO_KALENDER, CONF_COOKIDOO_REZEPTE, COOKIDOO_REZEPTE_ALLE, CONF_COOKIDOO_TODO, CONF_REFRESH, COOKIDOO_JEDE_N,
                    COOKIDOO_PLAN_JEDE_N, DOMAIN, INTERVALL, QUELLE_COOKIDOO)
from .firebase import AnmeldeFehler, Firebase, FirebaseFehler, neue_id
from .bild_tools import rand_entfernen, svg_raster, vollstaendig
from .foto_import import rezept_aus_fotos
from .bild_gen import zutat_bilder
from .picnic import picnic_details, picnic_final, picnic_vorschlagen, picnic_client, picnic_konten, picnic_vorname, picnic_entfernen, picnic_nachlegen, picnic_fuellen, picnic_suchen, picnic_tauschen
from .web_import import ImportFehler, bild_laden, rezept_laden
from .lebensmittel import basis_menge, bereich_raten, gelernte_setzen, ohne_optional, namens_schluessel, timer_minuten, timer_minuten_alt, zeile_lesen

_LOGGER = logging.getLogger(__name__)


class EssensplanerKoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, fb: Firebase) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=INTERVALL, config_entry=entry)
        self.fb = fb
        self.entry = entry
        self._picnic_sperre = asyncio.Lock()  # Warenkorb-Aufträge nacheinander, nie gleichzeitig
        self.einkauf: list[dict] = []
        self.bereiche: list[dict] = []
        self.plan: list[dict] = []
        self._versionen: dict[str, Any] = {}
        self._runde = 0
        self._signal = None  # letzte Version von meta/signal
        self._rezept_ids_cache: set[str] = set()
        self._rezept_ids_am: datetime | None = None
        self._voll_am = datetime.min.replace(tzinfo=timezone.utc)
        self._store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.cookidoo")
        self._bekannt: set[str] | None = None
        self._rezepte_import_am: datetime | None = None
        self._rezepte_import_laeuft = False
        self.letzter_import: dict[str, Any] = {}
        self._auftraege_laufen: set[str] = set()
        self.kochstaende: dict[str, dict[str, Any]] = {"aktiv": {}, "aktiv2": {}}
        self._ck_zeit = datetime.min.replace(tzinfo=timezone.utc)
        self._plan_zeit = datetime.min.replace(tzinfo=timezone.utc)
        # Cookidoo-Rezepte aus dem App-Wochenplan, die wir in den Cookidoo-Wochenplan geschrieben haben ("datum|rezeptId")
        self._push_store = Store(hass, 1, f"{DOMAIN}.{entry.entry_id}.cookidoo_plan_push")
        self._gepusht: set[str] | None = None
        self._push_pause: dict[str, datetime] = {}
        self._nacharbeit_laeuft = False
        self._nacharbeit_am = datetime.now(timezone.utc)
        self._ck_vorhanden: set[tuple[str, str]] | None = None  # (Tag, Cookidoo-ID) laut letztem Einlesen des Cookidoo-Plans

    # ------------------------------------------------------------ Hilfen
    def _option(self, key: str) -> str | None:
        return self.entry.options.get(key) or None

    def _token_merken(self) -> None:
        if self.fb.refresh_token != self.entry.data.get(CONF_REFRESH):
            self.hass.config_entries.async_update_entry(
                self.entry, data={**self.entry.data, CONF_REFRESH: self.fb.refresh_token})

    async def _rezept_ids(self, neu: bool = False) -> set[str]:
        """IDs aller Rezepte – zwischengespeichert (höchstens alle 6 Stunden frisch gelesen)."""
        jetzt = datetime.now(timezone.utc)
        if neu or self._rezept_ids_am is None or jetzt - self._rezept_ids_am > timedelta(hours=6):
            self._rezept_ids_cache = set(await self.fb.ids("rezepte", "quelle"))
            self._rezept_ids_am = jetzt
        return self._rezept_ids_cache

    async def _neu_laden(self, sammlung: str, erzwingen: bool = False) -> bool:
        meta = await self.fb.lesen(f"meta/{sammlung}")
        version = (meta or {}).get("version", 0)
        if not erzwingen and sammlung in self._versionen and self._versionen[sammlung] == version:
            return False
        daten = await self.fb.liste(sammlung)
        self._versionen[sammlung] = version
        setattr(self, sammlung, daten)
        return True

    # ------------------------------------------------------------ Hauptschleife
    async def _async_update_data(self) -> dict[str, Any]:
        self._runde += 1
        try:
            jetzt = datetime.now(timezone.utc)
            # Sparsam lesen: pro Runde nur meta/signal (die App erhöht es bei jeder Änderung). Nur wenn es sich
            # geändert hat – oder alle 5 Minuten zur Sicherheit (ältere App-Versionen) – werden die Einzelzähler gelesen.
            signal = ((await self.fb.lesen("meta/signal")) or {}).get("version", 0)
            voll = signal != self._signal or jetzt - self._voll_am >= timedelta(minutes=5)
            if signal != self._signal:
                # jemand benutzt gerade die App: auch nachts 15 Minuten lang schnell nachsehen
                self._aktiv_bis = jetzt + timedelta(minutes=15)
            self._signal = signal
            if voll:
                self._voll_am = jetzt
                if await self._neu_laden("einkauf"):
                    self._picnic_infos_nachladen()
                await self._neu_laden("plan")
                if await self._neu_laden("bereiche"):
                    gelernte_setzen(self.bereiche)
            if self._option(CONF_COOKIDOO_TODO) and jetzt - self._ck_zeit >= timedelta(seconds=30):
                self._ck_zeit = jetzt
                if await self._cookidoo_einkauf():
                    await self._neu_laden("einkauf", erzwingen=True)
            await self._plan_nach_cookidoo()
            await self._besuch_spiegeln()
            await self._picnic_status_melden()
            # Cookidoo-Wochenplan schonend abfragen (je Abgleich 5 Wochen = 5 Anfragen an Cookidoo):
            # tagsüber alle 15 Minuten, nachts (23–8 Uhr) stündlich – Home Assistant fragt Cookidoo ohnehin schon alle 90 s ab
            stunde_ck = dt_util.now().hour
            ck_abstand = timedelta(hours=1) if (stunde_ck >= 23 or stunde_ck < 8) else timedelta(minutes=15)
            if self._option(CONF_COOKIDOO_KALENDER) and jetzt - self._plan_zeit >= ck_abstand:
                self._plan_zeit = jetzt
                if await self._cookidoo_plan():
                    await self._neu_laden("plan", erzwingen=True)
            self._rezepte_import_starten()
            if not getattr(self, "_timer_gestartet", False):
                self._timer_gestartet = True
                self.config_entry.async_create_background_task(self.hass, self.timer_nachrechnen(), "essensplaner_timer_nachrechnen")
            if jetzt - self._nacharbeit_am >= timedelta(hours=6) and not self._nacharbeit_laeuft:
                self.config_entry.async_create_background_task(self.hass, self.fotos_nacharbeiten(), "essensplaner_fotos_nacharbeiten")
            if voll:
                await self._auftraege_pruefen()
            await self._kochen_lesen(voll)
        except AnmeldeFehler as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except FirebaseFehler as err:
            raise UpdateFailed(str(err)) from err
        except Exception as err:  # Netzwerk usw.
            raise UpdateFailed(f"{type(err).__name__}: {err}") from err
        finally:
            self._token_merken()
        return {"einkauf": self.einkauf, "plan": self.plan, "kochen": self.kochen}

    async def aktualisieren(self) -> None:
        """Nach eigenen Änderungen sofort neu laden."""
        await self._neu_laden("einkauf", erzwingen=True)
        await self._neu_laden("plan", erzwingen=True)
        self.async_set_updated_data({"einkauf": self.einkauf, "plan": self.plan})

    # ------------------------------------------------------------ Einkaufsliste aus HA bearbeiten
    async def eintrag_hinzufuegen(self, text: str, quellen: list | None = None, extra: dict | None = None,
                                  zusammenfassen: bool = True) -> None:
        e = zeile_lesen(text)
        e["name"] = ohne_optional(e["name"])
        menge, einheit = basis_menge(e["menge"], e["einheit"])
        schluessel = namens_schluessel(e["name"])
        if zusammenfassen:
            ziel = next((x for x in self.einkauf if not x.get("erledigt") and not x.get("cookidoo")
                         and x.get("schluessel") == schluessel and (x.get("einheit") or "") == einheit), None)
            if ziel:
                neu_menge = ziel.get("menge")
                if menge is not None:
                    neu_menge = (neu_menge or 0) + menge
                q = list(ziel.get("quellen") or [])
                for x in quellen or []:
                    if not any(y.get("id") == x.get("id") for y in q):
                        q.append(x)
                await self.fb.schreiben("einkauf", aendern=[{"id": ziel["id"], "menge": neu_menge, "quellen": q}])
                return
        await self.fb.schreiben("einkauf", neu=[{
            "name": e["name"], "menge": menge, "einheit": einheit, "bereich": e["bereich"],
            "schluessel": schluessel, "quellen": quellen or [], "erledigt": False, **(extra or {})}])

    async def eintrag_aendern(self, doc_id: str, *, name: str | None = None, erledigt: bool | None = None) -> None:
        alt = next((x for x in self.einkauf if x["id"] == doc_id), None)
        if not alt:
            return
        patch: dict[str, Any] = {"id": doc_id}
        if name is not None and name.strip() and name.strip() != alt.get("name"):
            e = zeile_lesen(name)
            patch |= {"name": e["name"], "schluessel": namens_schluessel(e["name"])}
            if e["menge"] is not None:
                patch["menge"], patch["einheit"] = basis_menge(e["menge"], e["einheit"])
            if not alt.get("bereich") or alt.get("bereich") == "sonstiges":
                patch["bereich"] = e["bereich"]
        if erledigt is not None and erledigt != bool(alt.get("erledigt")):
            patch["erledigt"] = erledigt
            patch["erledigtAm"] = datetime.now(timezone.utc).isoformat() if erledigt else None
        if len(patch) > 1:
            await self.fb.schreiben("einkauf", aendern=[patch])

    async def eintraege_loeschen(self, ids: list[str]) -> None:
        await self.fb.schreiben("einkauf", loeschen=ids)

    # ------------------------------------------------------------ Cookidoo-Einkaufsliste
    async def _cookidoo_einkauf(self) -> bool:
        entity = self._option(CONF_COOKIDOO_TODO)
        if self.hass.states.get(entity) is None:
            return False
        try:
            antwort = await self.hass.services.async_call(
                "todo", "get_items", {"entity_id": entity, "status": ["needs_action", "completed"]},
                blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Cookidoo-Liste nicht lesbar: %s", err)
            return False
        items = (antwort or {}).get(entity, {}).get("items", [])
        if self._bekannt is None:
            self._bekannt = set(await self._store.async_load() or [])
        docs = {d["cookidoo"]: d for d in self.einkauf if d.get("cookidoo")}
        neu, aendern, loeschen, ck_status = [], [], [], []
        gesehen = set()
        for it in items:
            uid, fertig = it["uid"], it.get("status") == "completed"
            gesehen.add(uid)
            d = docs.get(uid)
            if d is None:
                if uid in self._bekannt:
                    if not fertig:  # in der App gelöscht -> in Cookidoo abhaken
                        ck_status.append((uid, True))
                elif not fertig:
                    text = f"{it.get('description') or ''} {it.get('summary') or ''}".strip()
                    e = zeile_lesen(text)
                    menge, einheit = basis_menge(e["menge"], e["einheit"])
                    name = it.get("summary") or e["name"]
                    neu.append({"name": name, "menge": menge, "einheit": einheit, "bereich": bereich_raten(name),
                                "schluessel": namens_schluessel(name), "quellen": [QUELLE_COOKIDOO],
                                "erledigt": False, "cookidoo": uid, "cookidooErledigt": False})
                    self._bekannt.add(uid)
                continue
            self._bekannt.add(uid)
            app_fertig = bool(d.get("erledigt"))
            stand = d.get("cookidooErledigt")
            if app_fertig != stand:  # in der App geändert -> nach Cookidoo
                if app_fertig != fertig:
                    ck_status.append((uid, app_fertig))
                aendern.append({"id": d["id"], "cookidooErledigt": app_fertig})
            elif fertig != stand:  # in Cookidoo abgehakt: nur den Stand merken, die App-Liste bleibt unverändert
                aendern.append({"id": d["id"], "cookidooErledigt": fertig})
        for uid in list(self._bekannt - gesehen):  # in Cookidoo gelöscht: Eintrag bleibt in der App, nur die Verknüpfung fällt weg
            if uid in docs:
                aendern.append({"id": docs[uid]["id"], "cookidoo": None})
            self._bekannt.discard(uid)
        for uid, fertig in ck_status:
            try:
                await self.hass.services.async_call("todo", "update_item", {
                    "entity_id": entity, "item": uid, "status": "completed" if fertig else "needs_action"}, blocking=True)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Cookidoo-Eintrag %s nicht aktualisiert: %s", uid, err)
        await self._store.async_save(sorted(self._bekannt))
        if neu or aendern or loeschen:
            await self.fb.schreiben("einkauf", neu=neu, aendern=aendern, loeschen=loeschen)
            return True
        return False

    # ------------------------------------------------------------ Cookidoo-Speiseplan
    def _cookidoo_api(self):
        """Die angemeldete Cookidoo-Verbindung der offiziellen Cookidoo-Integration mitbenutzen (liefert Fotos)."""
        for e in self.hass.config_entries.async_entries("cookidoo"):
            api = getattr(getattr(e, "runtime_data", None), "cookidoo", None)
            if api is not None and hasattr(api, "get_recipes_in_calendar_week"):
                return api
        return None

    async def _cookidoo_plan_api(self, api, von: date) -> dict[str, dict] | None:
        soll: dict[str, dict] = {}
        try:
            for woche in range(5):
                tage = await api.get_recipes_in_calendar_week(von + timedelta(days=7 * woche))
                for tag in tage or []:
                    try:
                        datum = date.fromisoformat(str(getattr(tag, "id", ""))[:10]).isoformat()
                    except ValueError:
                        continue
                    for r in getattr(tag, "recipes", None) or []:
                        titel = getattr(r, "name", None) or "Cookidoo-Rezept"
                        bild = getattr(r, "image", None) or getattr(r, "thumbnail", None)
                        if bild:
                            bild = bild.replace("{transformation}", "t_web_rdp_recipe_584x480_1_5x")
                        try:
                            sek = float(getattr(r, "total_time", None) or 0)
                        except (TypeError, ValueError):
                            sek = 0
                        doc_id = "cookidoo-" + datum + "-" + hashlib.sha1(titel.encode()).hexdigest()[:8]
                        soll[doc_id] = {"id": doc_id, "datum": datum, "titel": titel, "quelle": "cookidoo",
                                        "zeitMin": round(sek / 60) if sek else None, "bild": bild,
                                        "url": getattr(r, "url", None), "cookidooId": getattr(r, "id", None),
                                        "_eigen": bool(getattr(r, "is_custom", False))}
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Cookidoo-Wochenplan über die API nicht lesbar: %s", err)
            return None
        self._ck_vorhanden = {(d["datum"], str(d.get("cookidooId"))) for d in soll.values() if d.get("cookidooId")}
        # Rezepte des Wochenplans in die Rezeptdatenbank übernehmen und verknüpfen (für Zutaten & Kochmodus)
        try:
            # Rezept-IDs aus dem Zwischenspeicher – früher wurden hier alle 5 Minuten zweimal alle Rezepte gelesen (~140.000 Lesezugriffe/Tag)
            vorhanden = await self._rezept_ids()
            fehlend = {d["cookidooId"]: [] for d in soll.values() if d.get("cookidooId") and not d["_eigen"] and f"ck-{d['cookidooId']}" not in vorhanden}
            neu = False
            if fehlend:
                await rezepte_importieren(api, self.fb, vorhanden, fehlend)
                neu = True
            for d in soll.values():
                if d["_eigen"] and d.get("cookidooId") and f"ckc-{d['cookidooId']}" not in vorhanden and hasattr(api, "get_custom_recipe"):
                    eigen = rezept_aus_eigenem(await api.get_custom_recipe(d["cookidooId"]))
                    await self.fb.schreiben("rezepte", setzen=[{**eigen, "erstelltAm": datetime.now(timezone.utc)}], zaehler=False)
                    neu = True
            if neu:
                vorhanden = await self._rezept_ids(neu=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Rezepte aus dem Cookidoo-Wochenplan nicht übernommen: %s", err)
        for d in soll.values():
            rid = ("ckc-" if d.pop("_eigen") else "ck-") + str(d.get("cookidooId"))
            d["rezeptId"] = rid if rid in vorhanden else None
        return soll

    # ------------------------------------------------------------ laufende Kochsitzung
    KEIN_FORTSCHRITT = timedelta(hours=2)
    SLOTS = ("aktiv", "aktiv2")

    @property
    def kochen(self) -> dict[str, Any]:
        return self.kochstaende.get("aktiv", {})

    def _letzte_aktivitaet(self, slot: str = "aktiv") -> datetime | None:
        """Letzter Schrittwechsel – ein noch laufender Timer zählt bis zu seinem Ende ebenfalls als Fortschritt."""
        k = self.kochstaende.get(slot) or {}
        zeiten = []
        for wert in [k.get("zuletzt")] + [t.get("ende") for t in (k.get("timer") or []) if not t.get("fertig")]:
            try:
                zeiten.append(datetime.fromisoformat(str(wert).replace("Z", "+00:00")))
            except (TypeError, ValueError):
                pass
        return max(zeiten) if zeiten else None

    def kocht(self, slot: str = "aktiv") -> bool:
        k = self.kochstaende.get(slot) or {}
        if not k.get("aktiv"):
            return False
        letzte = self._letzte_aktivitaet(slot)
        return letzte is None or datetime.now(timezone.utc) - letzte < self.KEIN_FORTSCHRITT

    async def _kochen_lesen(self, lesen: bool = True) -> None:
        for slot in self.SLOTS:
            if lesen:
                self.kochstaende[slot] = await self.fb.lesen(f"kochen/{slot}") or {}
            k = self.kochstaende.get(slot) or {}
            # 2 Stunden ohne Fortschritt: Kochvorgang automatisch beenden (auch für die App)
            if k.get("aktiv") and not self.kocht(slot):
                try:
                    await self.fb.schreiben("kochen", aendern=[{"id": slot, "aktiv": False, "beendet": "automatisch"}], zaehler=False)
                    k["aktiv"] = False
                    _LOGGER.info("Kochvorgang „%s“ nach 2 Stunden ohne Fortschritt automatisch beendet", k.get("titel"))
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Kochvorgang nicht beendet: %s", err)
        # während gekocht wird alle 2 Sekunden nachsehen, nachts (23–8 Uhr) alle 60 Sekunden – nach einer
        # Änderung aus der App aber 15 Minuten lang wie tagsüber –, sonst alle 10 Sekunden
        stunde = dt_util.now().hour
        if any(self.kocht(x) for x in self.SLOTS):
            self.update_interval = timedelta(seconds=2)
        elif (stunde >= 23 or stunde < 8) and datetime.now(timezone.utc) >= getattr(self, "_aktiv_bis", datetime.min.replace(tzinfo=timezone.utc)):
            self.update_interval = timedelta(seconds=60)
        else:
            self.update_interval = INTERVALL

    # ------------------------------------------------------------ Aufträge aus der App (Rezept-Import per Link)
    async def _auftraege_pruefen(self) -> None:
        meta = await self.fb.lesen("meta/auftraege")
        version = (meta or {}).get("version", 0)
        if self._versionen.get("auftraege") == version:
            return
        self._versionen["auftraege"] = version
        for a in sorted(await self.fb.liste("auftraege"), key=lambda x: str(x.get("am") or "")):
            if a.get("status") == "neu" and a["id"] not in self._auftraege_laufen:
                self._auftraege_laufen.add(a["id"])
                self.entry.async_create_background_task(self.hass, self._auftrag(a), f"essensplaner_auftrag_{a['id']}")

    def _picnic_infos_nachladen(self) -> None:
        """Für alle offenen, vorgemerkten Picnic-Artikel die Produktinfos im Hintergrund vorladen,
        damit sie in der App beim Antippen sofort da sind (auch für früher vorgemerkte Artikel)."""
        frisch = getattr(self, "_details_am", {})
        jetzt = datetime.now(timezone.utc)
        ids = []
        for e in self.einkauf or []:
            pid = str(((e.get("picnic") or {}).get("id")) or "")
            if pid and not e.get("erledigt") and pid not in ids and not (frisch.get(pid) and jetzt - frisch[pid] < timedelta(days=7)):
                ids.append(pid)
        if not ids or getattr(self, "_infos_laufen", False):
            return

        async def laden() -> None:
            self._infos_laufen = True
            try:
                for pid in ids:
                    async with self._picnic_sperre:
                        await self._details_vorladen(pid)
            finally:
                self._infos_laufen = False

        self.entry.async_create_background_task(self.hass, laden(), "essensplaner_picnic_infos")

    async def _details_merken(self, d: dict) -> None:
        """Produktinformationen in „picnicprodukte/<id>“ ablegen (Zwischenspeicher für die App)."""
        await self.fb.schreiben("picnicprodukte", setzen=[{**d, "id": d["id"], "am": datetime.now(timezone.utc)}], zaehler=False)
        self._details_am = getattr(self, "_details_am", {})
        self._details_am[d["id"]] = datetime.now(timezone.utc)

    async def _details_vorladen(self, produkt_id: str | None, konto: str | None = None) -> None:
        if not produkt_id:
            return
        am = getattr(self, "_details_am", {}).get(str(produkt_id))
        if am and datetime.now(timezone.utc) - am < timedelta(days=7):
            return
        try:
            d = await picnic_details(self.hass, str(produkt_id), konto)
            if not d:
                raise ValueError("keine Produktinfos")
            await self._details_merken(d)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Picnic-Details für %s nicht geladen: %s", produkt_id, err)
            # nicht bei jeder Runde neu versuchen – frühestens in einer Stunde wieder
            self._details_am = getattr(self, "_details_am", {})
            self._details_am[str(produkt_id)] = datetime.now(timezone.utc) - timedelta(days=7) + timedelta(hours=1)

    async def _picnic_status_melden(self) -> None:
        """Picnic-Anmeldestatus je Konto an die App melden (nur bei Änderung), damit sie zur Neuanmeldung auffordern kann.
        Passwort und SMS-Code gibt man in Home Assistant ein – sie laufen nie über die App."""
        from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState

        konten = []
        for e in picnic_konten(self.hass):
            if any(e.async_get_active_flows(self.hass, {SOURCE_REAUTH})):
                st = "abgemeldet"
            elif e.state is ConfigEntryState.LOADED:
                st = "ok"
            else:
                st = "nicht_bereit"
            konten.append({"id": e.entry_id, "titel": e.title, "status": st})
        sig = tuple((k["id"], k["titel"], k["status"]) for k in konten)
        if sig == getattr(self, "_picnic_status", None):
            return
        # Vornamen der Kontoinhaber (einmal je Konto), damit man in der App sein Konto erkennt
        namen = getattr(self, "_picnic_namen", {})
        self._picnic_namen = namen
        for k in konten:
            if k["status"] == "ok" and k["id"] not in namen:
                try:
                    namen[k["id"]] = await self.hass.async_add_executor_job(picnic_vorname, picnic_client(self.hass, k["id"]))
                except Exception:  # noqa: BLE001
                    namen[k["id"]] = None
            k["name"] = namen.get(k["id"]) or k["titel"]
        web = None
        try:
            from homeassistant.helpers.network import get_url
            web = get_url(self.hass, prefer_external=True) + "/config/integrations/integration/picnic"
        except Exception:  # noqa: BLE001
            pass
        status = "fehlt" if not konten else konten[0]["status"]
        await self.fb.schreiben("picnic", setzen=[{"id": "_status", "status": status, "konten": konten, "web": web,
                                                   "app": "homeassistant://navigate/config/integrations/integration/picnic"}], zaehler=False)
        self._picnic_status = sig
        _LOGGER.info("Picnic-Status an die App gemeldet: %s", ", ".join(f"{k['name']}={k['status']}" for k in konten) or "kein Konto")

    async def _picnic_auftrag(self, a: dict) -> None:
        """Einkaufsliste → Picnic-Warenkorb, Produktsuche und Produkttausch (nie bestellen).
        Zuordnung Artikel → Produkt in Firestore „picnic/<namensschluessel>“: {artikel, produktId, name, menge}."""
        typ = a.get("typ")
        if typ == "picnic-suche":
            treffer = await picnic_suchen(self.hass, str(a.get("suche") or "").strip(), a.get("konto"))
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "treffer": treffer}], zaehler=False)
            return
        if typ == "picnic-vorschlag":
            zuordnung = {d["id"]: {"id": d.get("produktId"), "name": d.get("name"), "menge": d.get("menge"), "bild": d.get("bild")}
                         for d in await self.fb.liste("picnic") if d.get("produktId") and d["id"] != "_status"}
            vorschlaege = await picnic_vorschlagen(self.hass, a.get("eintraege") or [], zuordnung, a.get("konto"))
            if vorschlaege:
                await self.fb.schreiben("einkauf", aendern=[{"id": eid, "picnic": p} for eid, p in vorschlaege.items()])
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "anzahl": len(vorschlaege)}], zaehler=False)
            # Produktinformationen gleich mit vorladen, damit sie beim Antippen sofort da sind
            for p in vorschlaege.values():
                await self._details_vorladen(p.get("id"), a.get("konto"))
            return
        if typ == "picnic-details":
            d = await picnic_details(self.hass, str(a.get("produktId") or ""), a.get("konto"))
            if d:
                try:
                    await self._details_merken(d)
                except Exception as err:  # noqa: BLE001 – Zwischenspeicher ist nur Komfort
                    _LOGGER.warning("Picnic-Produktinfos nicht gespeichert: %s", err)
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig" if d else "fehler", "details": d,
                                                          "meldung": None if d else "Produkt bei Picnic nicht gefunden"}], zaehler=False)
            return
        if typ == "picnic-final":
            ergebnisse = await picnic_final(self.hass, a.get("produkte") or [], a.get("konto"))
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "ergebnisse": ergebnisse}], zaehler=False)
            return
        if typ == "picnic-nachlegen":
            n = await picnic_nachlegen(self.hass, a.get("produkte") or [], a.get("konto"))
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "nachgelegt": n}], zaehler=False)
            _LOGGER.info("Picnic: %d weitere Packungen in den Warenkorb gelegt", n)
            return
        if typ == "picnic-entfernen":
            n = await picnic_entfernen(self.hass, a.get("produkte") or [], a.get("konto"))
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "entfernt": n}], zaehler=False)
            _LOGGER.info("Picnic: %d Produkte wieder aus dem Warenkorb genommen", n)
            return
        if typ == "picnic-tausch":
            p = a.get("produkt") or {}
            await picnic_tauschen(self.hass, a.get("altId"), p["id"], a.get("konto"))
            if a.get("schluessel"):
                await self.fb.schreiben("picnic", setzen=[{"id": a["schluessel"], "artikel": a.get("name"), "produktId": p["id"],
                                                           "name": p.get("name"), "menge": p.get("menge"), "bild": p.get("bild")}], zaehler=False)
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig"}], zaehler=False)
            return
        zuordnung = {d["id"]: {"id": d.get("produktId"), "name": d.get("name"), "menge": d.get("menge"), "bild": d.get("bild")}
                     for d in await self.fb.liste("picnic") if d.get("produktId") and d["id"] != "_status"}
        ergebnisse = await picnic_fuellen(self.hass, a.get("eintraege") or [], zuordnung, a.get("konto"))
        neu = [e for e in ergebnisse if (e.get("neu_zugeordnet") or e.get("bild_neu")) and e.get("ok") and e.get("schluessel")]
        if neu:
            await self.fb.schreiben("picnic", setzen=[{"id": e["schluessel"], "artikel": e["name"], "produktId": e["produktId"],
                                                       "name": e.get("produktName"), "menge": e.get("produktMenge"), "bild": e.get("produktBild")} for e in neu], zaehler=False)
        await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "ergebnisse": ergebnisse}], zaehler=False)
        _LOGGER.info("Picnic: %d von %d Artikeln in den Warenkorb gelegt", sum(1 for e in ergebnisse if e["ok"]), len(ergebnisse))

    async def _zutatbild_auftrag(self, a: dict, session) -> None:
        """Bildvorschläge für eine Zutat erzeugen (nur auf Knopfdruck in der App – kostet Geld)."""
        name = str(a.get("name") or "").strip()
        if not name:
            raise ImportFehler("Kein Zutatenname übergeben.")
        bilder = await zutat_bilder(self.hass, session, name, int(a.get("anzahl") or 1), str(a.get("hinweis") or ""))
        vorschlaege = []
        for i, b in enumerate(bilder):
            pfad = f"zutatbilder/{a['id']}/vorschlag-{i + 1}.jpg"
            vorschlaege.append({"pfad": pfad, "url": await self.fb.hochladen(pfad, b, "image/jpeg")})
        if not await self.fb.lesen(f"auftraege/{a['id']}"):
            # in der App abgebrochen – Vorschläge gleich wieder wegräumen
            for v in vorschlaege:
                try:
                    await self.fb.datei_loeschen(v["pfad"])
                except Exception:  # noqa: BLE001
                    pass
            return
        await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "vorschlaege", "vorschlaege": vorschlaege}], zaehler=False)
        _LOGGER.info("%d Bildvorschläge für „%s“ erzeugt", len(vorschlaege), name)

    async def _foto_auftrag(self, a: dict) -> None:
        """Rezept aus hochgeladenen Fotos per KI-Aufgabe lesen."""
        fotos = [f for f in (a.get("fotos") or []) if f.get("pfad")]
        if not fotos:
            raise ImportFehler("Es wurden keine Fotos übertragen.")
        bilder = [await self.fb.herunterladen(f["pfad"]) for f in fotos[:6]]
        rezept = await rezept_aus_fotos(self.hass, bilder)
        rid = a["id"]
        gericht = rezept.pop("_gericht_foto", False)
        rezept |= {"id": rid, "bild": None, "bildPfad": None, "erstelltVon": a.get("von"), "erstelltAm": datetime.now(timezone.utc),
                   "quellFotos": [{"url": f.get("url"), "pfad": f["pfad"]} for f in fotos]}
        if gericht and len(fotos) == 1:
            rezept["bild"], rezept["bildPfad"] = fotos[0].get("url"), fotos[0]["pfad"]
        await self.fb.schreiben("rezepte", setzen=[rezept], zaehler=False)
        await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "rezeptId": rid, "titel": rezept["titel"]}], zaehler=False)
        _LOGGER.info("Rezept „%s“ aus %d Foto(s) gelesen", rezept["titel"], len(fotos))

    async def _auftrag(self, a: dict) -> None:
        from homeassistant.helpers.aiohttp_client import async_get_clientsession
        session = async_get_clientsession(self.hass)
        try:
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "laeuft"}], zaehler=False)
            if a.get("typ") == "foto-import":
                await self._foto_auftrag(a)
                return
            if a.get("typ") == "zutatbild":
                await self._zutatbild_auftrag(a, session)
                return
            if a.get("typ") in ("picnic", "picnic-suche", "picnic-tausch", "picnic-entfernen", "picnic-nachlegen", "picnic-vorschlag", "picnic-final", "picnic-details"):
                async with self._picnic_sperre:
                    await self._picnic_auftrag(a)
                return
            rezept = await rezept_laden(session, a.get("url", ""))
            rid = neue_id()
            bild_url = rezept.pop("_bild", None)
            rezept |= {"id": rid, "bild": None, "bildPfad": None, "erstelltVon": a.get("von"), "erstelltAm": datetime.now(timezone.utc)}
            b = await bild_laden(session, bild_url, rezept.get("url")) if bild_url else None
            if b:
                b = await self.hass.async_add_executor_job(rand_entfernen, b[0], b[1])
            if bild_url and not b:
                rezept["bild"] = bild_url  # Foto direkt von der Seite anzeigen, wenn das Kopieren nicht klappt
            if bild_url and b:
                endung = "png" if "png" in b[1] else "webp" if "webp" in b[1] else "jpg"
                pfad = f"rezepte/{rid}/titel-import.{endung}"
                try:
                    rezept["bild"] = await self.fb.hochladen(pfad, b[0], b[1])
                    rezept["bildPfad"] = pfad
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Foto nicht hochgeladen, verwende Original-Link: %s", err)
                    rezept["bild"] = bild_url
            await self.fb.schreiben("rezepte", setzen=[rezept], zaehler=False)
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fertig", "rezeptId": rid, "titel": rezept["titel"]}], zaehler=False)
            _LOGGER.info("Rezept „%s“ von %s übernommen", rezept["titel"], rezept["url"])
        except ImportFehler as err:
            await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fehler", "meldung": str(err)}], zaehler=False)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Rezept-Import fehlgeschlagen: %s", err)
            try:
                await self.fb.schreiben("auftraege", aendern=[{"id": a["id"], "status": "fehler", "meldung": "Unerwarteter Fehler beim Import."}], zaehler=False)
            except Exception:  # noqa: BLE001
                pass
        finally:
            self._auftraege_laufen.discard(a["id"])

    # ------------------------------------------------------------ gespeicherte Cookidoo-Rezepte
    def _rezepte_import_starten(self, erzwingen: bool = False) -> None:
        if self._rezepte_import_laeuft or not self.entry.options.get(CONF_COOKIDOO_REZEPTE, True):
            return
        jetzt = datetime.now(timezone.utc)
        if not erzwingen and self._rezepte_import_am and jetzt - self._rezepte_import_am < COOKIDOO_REZEPTE_ALLE:
            return
        api = self._cookidoo_api()
        if api is None:
            return
        self._rezepte_import_am = jetzt
        self._rezepte_import_laeuft = True
        self.entry.async_create_background_task(self.hass, self._rezepte_import(api), "essensplaner_cookidoo_rezepte")

    async def _rezepte_import(self, api) -> None:
        try:
            ids, eigene = await gespeicherte_rezepte(api, self.entry.options.get(CONF_COOKIDOO_ABONNIERT, False))
            vorhanden = await self._rezept_ids(neu=True)
            neu = await rezepte_importieren(api, self.fb, vorhanden, ids, eigene)
            self._rezept_ids_am = None  # nach dem Import beim nächsten Bedarf frisch lesen
            if self.entry.options.get(CONF_COOKIDOO_AUFRAEUMEN, True) and len(ids) >= 10:  # Schutz vor leeren Antworten
                entfernt = await aufraeumen(self.fb, {f"ck-{i}" for i in ids} | {f"ckc-{d.id}" for d in eigene})
                if entfernt:
                    _LOGGER.info("%s Cookidoo-Rezepte entfernt, die in keiner übernommenen Liste mehr stehen", entfernt)
            aufgefrischt = await schritte_auffrischen(api, self.fb)
            if aufgefrischt:
                _LOGGER.info("Zubereitungsschritte von %s Cookidoo-Rezepten aufgefrischt", aufgefrischt)
            self.letzter_import = {"am": datetime.now(timezone.utc).isoformat(), "gespeichert": len(ids) + len(eigene), "neu": neu}
            _LOGGER.info("Cookidoo-Rezepte abgeglichen: %s gespeichert, %s neu übernommen", len(ids) + len(eigene), neu)
        except Exception as err:  # noqa: BLE001
            self.letzter_import = {"am": datetime.now(timezone.utc).isoformat(), "fehler": str(err)}
            _LOGGER.warning("Cookidoo-Rezepte nicht abgeglichen: %s", err)
        finally:
            self._rezepte_import_laeuft = False

    async def _cookidoo_plan(self) -> bool:
        entity = self._option(CONF_COOKIDOO_KALENDER)
        if self.hass.states.get(entity) is None:
            return False
        heute = dt_util.now().date()
        von = heute - timedelta(days=heute.weekday() + 7)  # Montag der Vorwoche
        bis = von + timedelta(days=34)
        if (api := self._cookidoo_api()) and (soll := await self._cookidoo_plan_api(api, von)) is not None:
            return await self._plan_abgleichen(soll, von, bis)
        try:
            antwort = await self.hass.services.async_call(
                "calendar", "get_events",
                {"entity_id": entity, "start_date_time": f"{von}T00:00:00", "end_date_time": f"{bis}T23:59:59"},
                blocking=True, return_response=True)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Cookidoo-Speiseplan nicht lesbar: %s", err)
            return False
        soll: dict[str, dict] = {}
        for ev in (antwort or {}).get(entity, {}).get("events", []):
            tag = str(ev.get("start", ""))[:10]
            titel = ev.get("summary") or "Cookidoo-Rezept"
            minuten = None
            beschr = ev.get("description") or ""
            if "Total Time:" in beschr:
                try:
                    minuten = round(float(beschr.split("Total Time:")[1].split()[0]) / 60)
                except (ValueError, IndexError):
                    pass
            doc_id = "cookidoo-" + tag + "-" + hashlib.sha1(titel.encode()).hexdigest()[:8]
            soll[doc_id] = {"id": doc_id, "datum": tag, "titel": titel, "quelle": "cookidoo", "zeitMin": minuten}
        return await self._plan_abgleichen(soll, von, bis)

    # ------------------------------------------------------------ bestehende Import-Fotos einmalig von Rändern befreien
    async def timer_nachrechnen(self) -> None:
        """Einmalig: Timer importierter Rezepte sekundengenau neu berechnen (früher auf ganze Minuten gerundet,
        z. B. „2 Min. 30 Sek.“ → 2 Min.). Geändert wird nur, was noch aus der alten Berechnung stammt –
        von Hand eingestellte Timer bleiben unangetastet."""
        store = Store(self.hass, 1, f"{DOMAIN}.{self.entry.entry_id}.timer_sekunden1")
        if await store.async_load():
            return
        try:
            alle = await self.fb.felder("rezepte", ["schritte", "quelle"])
            aendern = []
            for rid, d in alle.items():
                if d.get("quelle") not in ("cookidoo", "chefkoch", "web") or not isinstance(d.get("schritte"), list):
                    continue
                neu, geaendert = [], False
                for st in d["schritte"]:
                    st = dict(st) if isinstance(st, dict) else st
                    if isinstance(st, dict) and st.get("text"):
                        alt, besser = timer_minuten_alt(st["text"]), timer_minuten(st["text"])
                        bisher = st.get("timerMin")
                        if (bisher or None) == alt and besser != alt:
                            st["timerMin"] = besser
                            geaendert = True
                    neu.append(st)
                if geaendert:
                    aendern.append({"id": rid, "schritte": neu})
            for i in range(0, len(aendern), 20):
                await self.fb.schreiben("rezepte", aendern=aendern[i:i + 20])
            _LOGGER.info("Timer nachgerechnet: %d von %d Rezepten angepasst", len(aendern), len(alle))
            await store.async_save({"erledigt": True, "angepasst": len(aendern)})
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Timer nachrechnen fehlgeschlagen: %s", err)

    async def fotos_nacharbeiten(self) -> None:
        """Fotos importierter Rezepte (Chefkoch/Web und eigene Cookidoo-Rezepte) von einfarbigen Rändern befreien
        und in der App speichern. Jedes Rezept wird nur einmal bearbeitet; läuft beim Start und alle 6 Stunden."""
        if self._nacharbeit_laeuft:
            return
        self._nacharbeit_laeuft = True
        store = Store(self.hass, 1, f"{DOMAIN}.{self.entry.entry_id}.fotos_erledigt5")  # 5: abgeschnittene Fotos neu laden
        try:
            erledigt = set(await store.async_load() or [])
            alle = await self.fb.felder("rezepte", ["bildPfad", "bild", "quelle", "url"])
            session = async_get_clientsession(self.hass)
            geprueft = korrigiert = 0
            for rid, d in alle.items():
                pfad, bild = d.get("bildPfad") or "", d.get("bild") or ""
                eigen_ck = d.get("quelle") == "cookidoo" and rid.startswith("ckc-")
                if rid in erledigt or not bild or not (d.get("quelle") in ("chefkoch", "web") or eigen_ck):
                    continue
                try:
                    if pfad:
                        daten, typ = await self.fb.herunterladen(pfad)
                        if "svg" not in typ and not await self.hass.async_add_executor_job(vollstaendig, daten):
                            # früher beim Import abgeschnitten gespeichert: Foto von der Originalseite neu holen
                            quelle = None
                            if d.get("url") and d.get("quelle") in ("chefkoch", "web"):
                                try:
                                    quelle = (await rezept_laden(session, d["url"])).get("_bild")
                                except Exception as err:  # noqa: BLE001
                                    _LOGGER.info("Foto %s: Originalseite nicht lesbar: %s", rid, err)
                            b = await bild_laden(session, quelle, d.get("url")) if quelle else None
                            if not b:
                                _LOGGER.info("Foto %s ist abgeschnitten, Original nicht ladbar", rid)
                                continue
                            daten, typ = b
                            neu, neu_typ = await self.hass.async_add_executor_job(rand_entfernen, daten, typ)
                            neuer_pfad = f"rezepte/{rid}/titel-import-v{int(datetime.now().timestamp())}.jpg"
                            url = await self.fb.hochladen(neuer_pfad, neu, neu_typ)
                            await self.fb.schreiben("rezepte", aendern=[{"id": rid, "bild": url, "bildPfad": neuer_pfad}], zaehler=False)
                            _LOGGER.info("Foto %s war abgeschnitten – neu geladen (%d KB)", rid, len(neu) // 1024)
                            geprueft += 1
                            korrigiert += 1
                            erledigt.add(rid)
                            continue
                    elif bild.startswith("http") and "firebasestorage" not in bild:
                        b = await bild_laden(session, bild, d.get("url"))
                        if not b:
                            continue
                        daten, typ = b
                    else:
                        erledigt.add(rid)
                        continue
                    geprueft += 1
                    svg = "svg" in typ
                    if svg:
                        # SVG-Hülle (so liefert Cookidoo manche eigenen Fotos): das Foto darin herausholen
                        inner = svg_raster(daten)
                        if isinstance(inner, str):
                            inner = await bild_laden(session, inner, d.get("url"))
                        if not inner:
                            _LOGGER.info("Foto %s: SVG ohne eingebettetes Foto", rid)
                            erledigt.add(rid)
                            continue
                        daten, typ = inner
                    neu, neu_typ = await self.hass.async_add_executor_job(rand_entfernen, daten, typ)
                    if svg and neu is daten:
                        neu = bytes(daten)  # ausgepacktes Foto auf jeden Fall speichern
                    _LOGGER.info("Foto %s (%s, %d KB): %s", rid, typ, len(daten) // 1024, "aus SVG ausgepackt" if svg else "Rand entfernt" if neu is not daten else "kein Rand")
                    if neu is not daten:
                        neuer_pfad = f"rezepte/{rid}/titel-import-r.jpg"
                    elif not pfad and not eigen_ck:
                        neuer_pfad = f"rezepte/{rid}/titel-import.jpg"  # nur verlinktes Foto in der App sichern
                    else:
                        erledigt.add(rid)
                        continue
                    url = await self.fb.hochladen(neuer_pfad, neu, neu_typ)
                    await self.fb.schreiben("rezepte", aendern=[{"id": rid, "bild": url, "bildPfad": neuer_pfad}], zaehler=False)
                    korrigiert += neu is not daten
                    erledigt.add(rid)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.info("Foto von %s nicht nachbearbeitet: %s", rid, err)
            if geprueft:
                _LOGGER.info("Rezeptfotos nachbearbeitet: %d geprüft, %d mit Rand korrigiert", geprueft, korrigiert)
            await store.async_save(sorted(erledigt))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nacharbeit der Rezeptfotos fehlgeschlagen: %s", err)
        finally:
            self._nacharbeit_laeuft = False
            self._nacharbeit_am = datetime.now(timezone.utc)

    # ------------------------------------------------------------ Besuchsmodus an die App melden
    BESUCH_ENTITAET = "input_boolean.besuchsmodus"

    async def _besuch_spiegeln(self) -> None:
        """Den Besuchsmodus-Helfer nach Firestore (kochen/besuch) spiegeln: ist er an, legt die App beim Fertigkochen
        eines geplanten Gerichts einen Teilen-Link an, den die Kochkarte als QR-Code zeigt."""
        zustand = self.hass.states.get(self._option("besuch_entitaet") or self.BESUCH_ENTITAET)
        an = bool(zustand and zustand.state == "on")
        if getattr(self, "_besuch_gemeldet", None) == an:
            return
        try:
            await self.fb.schreiben("kochen", setzen=[{"id": "besuch", "aktiv": an, "seit": datetime.now(timezone.utc)}], zaehler=False)
            self._besuch_gemeldet = an
            _LOGGER.info("Besuchsmodus an die App gemeldet: %s", "an" if an else "aus")
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Besuchsmodus nicht gemeldet: %s", err)

    # ------------------------------------------------------------ App-Wochenplan -> Cookidoo-Wochenplan
    def _app_cookidoo_planung(self) -> dict[str, tuple[date, str, bool]]:
        """Cookidoo-Rezepte, die in der App (nicht aus Cookidoo) ab heute eingeplant sind: Schlüssel -> (Tag, Cookidoo-ID, eigenes Rezept)."""
        heute = dt_util.now().date()
        aus: dict[str, tuple[date, str, bool]] = {}
        for d in self.plan:
            rid = str(d.get("rezeptId") or "")
            if d.get("quelle") == "cookidoo" or not (rid.startswith("ck-") or rid.startswith("ckc-")):
                continue
            try:
                tag = date.fromisoformat(str(d.get("datum"))[:10])
            except ValueError:
                continue
            if heute <= tag <= heute + timedelta(days=60):
                aus[f"{tag.isoformat()}|{rid}"] = (tag, rid.split("-", 1)[1], rid.startswith("ckc-"))
        return aus

    async def _plan_nach_cookidoo(self) -> None:
        """Neu eingeplante Cookidoo-Rezepte in den Cookidoo-Wochenplan schreiben, entfernte/verschobene dort wieder austragen.
        Es werden nur Einträge angefasst, die diese Integration selbst angelegt hat."""
        api = self._cookidoo_api()
        if api is None or not hasattr(api, "add_recipes_to_calendar"):
            return
        if self._ck_vorhanden is None:
            return  # erst den Cookidoo-Plan einmal einlesen, damit nichts doppelt eingetragen wird
        if self._gepusht is None:
            self._gepusht = set(await self._push_store.async_load() or [])
        soll = self._app_cookidoo_planung()
        heute = dt_util.now().date().isoformat()
        jetzt = datetime.now(timezone.utc)
        geaendert = False
        for key, (tag, cid, eigen) in soll.items():
            if key in self._gepusht or self._push_pause.get(key, jetzt) > jetzt:
                continue
            if (tag.isoformat(), cid) in self._ck_vorhanden:
                continue  # steht in Cookidoo schon drin (z. B. dort selbst eingeplant) – nicht doppeln, nicht verwalten
            try:
                if eigen and hasattr(api, "add_custom_recipes_to_calendar"):
                    await api.add_custom_recipes_to_calendar(tag, [cid])
                else:
                    await api.add_recipes_to_calendar(tag, [cid])
                self._gepusht.add(key)
                geaendert = True
                _LOGGER.info("In den Cookidoo-Wochenplan eingetragen: %s", key)
            except Exception as err:  # noqa: BLE001
                self._push_pause[key] = jetzt + timedelta(minutes=10)
                _LOGGER.warning("Cookidoo-Wochenplan: %s nicht eingetragen: %s", key, err)
        for key in list(self._gepusht):
            tag_txt, rid = key.split("|", 1)
            if tag_txt < heute:
                self._gepusht.discard(key)  # Vergangenes nur vergessen, nicht löschen
                geaendert = True
                continue
            if key in soll or self._push_pause.get(key, jetzt) > jetzt:
                continue
            cid, eigen = rid.split("-", 1)[1], rid.startswith("ckc-")
            try:
                tag = date.fromisoformat(tag_txt)
                if eigen and hasattr(api, "remove_custom_recipe_from_calendar"):
                    await api.remove_custom_recipe_from_calendar(tag, cid)
                else:
                    await api.remove_recipe_from_calendar(tag, cid)
                _LOGGER.info("Aus dem Cookidoo-Wochenplan entfernt: %s", key)
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Cookidoo-Wochenplan: %s nicht entfernt (evtl. schon weg): %s", key, err)
            self._gepusht.discard(key)
            geaendert = True
        if geaendert:
            await self._push_store.async_save(sorted(self._gepusht))
            self._plan_zeit = datetime.min.replace(tzinfo=timezone.utc)  # Cookidoo-Plan gleich neu einlesen

    async def _plan_abgleichen(self, soll: dict[str, dict], von: date, bis: date) -> bool:
        # Gerichte, die aus dem App-Wochenplan stammen, nicht noch einmal als Cookidoo-Eintrag doppeln
        eigene = {(str(d.get("datum"))[:10], d.get("rezeptId")) for d in self.plan if d.get("quelle") != "cookidoo" and d.get("rezeptId")}
        soll = {k: d for k, d in soll.items() if (d.get("datum"), d.get("rezeptId")) not in eigene}
        ist = {d["id"]: d for d in self.plan if d.get("quelle") == "cookidoo"}
        setzen = [d for k, d in soll.items() if k not in ist
                  or any(ist[k].get(f) != d.get(f) for f in d if f != "id")]
        loeschen = [k for k, d in ist.items() if k not in soll and von.isoformat() <= str(d.get("datum")) <= bis.isoformat()]
        if setzen or loeschen:
            await self.fb.schreiben("plan", setzen=setzen, loeschen=loeschen)
            return True
        return False
