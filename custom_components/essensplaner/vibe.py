"""KI-Vibe-Coding-Dashboard: Statistik zu App, Integration, Dashboards, Konfiguration und Google-Kontingent."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from .const import CONF_MONITORING

_LOGGER = logging.getLogger(__name__)

STATS_URL = "https://essensplaner-9d16e.web.app/stats.json"
HA_REPO = "Leo54210/essensplaner-ha"
PACIFIC = ZoneInfo("America/Los_Angeles")  # Google setzt das Firestore-Tageskontingent um Mitternacht Pazifikzeit zurück
FREI_LESEN, FREI_SCHREIBEN, FREI_LOESCHEN = 50_000, 20_000, 20_000
KOSTEN_DATASET = "abrechnung"  # BigQuery-Dataset mit dem Abrechnungsexport (Standardnutzungskosten)
SPRACHE = {".py": "Python", ".js": "JavaScript", ".json": "JSON", ".yaml": "YAML"}
HELFER = ("input_boolean", "input_number", "input_select", "input_text", "input_datetime", "input_button", "counter", "timer", "schedule")


def _b64(daten: bytes) -> str:
    return base64.urlsafe_b64encode(daten).rstrip(b"=").decode()


def _jwt(sa: dict) -> str:
    """Signiertes JWT für ein Google-Dienstkonto (nur Leserechte auf Monitoring)."""
    from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
    from cryptography.hazmat.primitives.asymmetric import padding  # noqa: PLC0415

    jetzt = int(time.time())
    kopf = _b64(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
    inhalt = _b64(json.dumps({"iss": sa["client_email"], "scope": "https://www.googleapis.com/auth/monitoring.read https://www.googleapis.com/auth/bigquery",
                              "aud": "https://oauth2.googleapis.com/token", "iat": jetzt, "exp": jetzt + 3600}).encode())
    schluessel = serialization.load_pem_private_key(sa["private_key"].encode(), None)
    signatur = schluessel.sign(f"{kopf}.{inhalt}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{kopf}.{inhalt}.{_b64(signatur)}"


def _code_zaehlen(ordner: str) -> dict:
    sprachen: dict[str, dict] = {}
    for wurzel, verz, dateien in os.walk(ordner):
        verz[:] = [v for v in verz if not v.startswith((".", "__"))]
        for n in dateien:
            s = SPRACHE.get(os.path.splitext(n)[1])
            if not s:
                continue
            try:
                with open(os.path.join(wurzel, n), encoding="utf-8", errors="ignore") as f:
                    zeilen = sum(1 for z in f if z.strip())
            except OSError:
                continue
            e = sprachen.setdefault(s, {"dateien": 0, "zeilen": 0})
            e["dateien"] += 1
            e["zeilen"] += zeilen
    return sprachen


def _yaml_zaehlen(config: str) -> dict:
    """YAML-Dateien der HA-Konfiguration (ohne .storage, Integrationen, Abhängigkeiten)."""
    dateien, zeilen = [], 0
    for wurzel, verz, namen in os.walk(config):
        verz[:] = [v for v in verz if not v.startswith(".") and v not in ("custom_components", "deps", "tts", "backups", "www", "node_modules", "__pycache__")]
        for n in namen:
            if not n.endswith((".yaml", ".yml")):
                continue
            p = os.path.join(wurzel, n)
            try:
                with open(p, encoding="utf-8", errors="ignore") as f:
                    z = sum(1 for _ in f)
                geaendert = os.path.getmtime(p)
            except OSError:
                continue
            zeilen += z
            dateien.append({"datei": os.path.relpath(p, config), "zeilen": z, "geaendert": datetime.fromtimestamp(geaendert, timezone.utc).isoformat()})
    dateien.sort(key=lambda d: d["geaendert"], reverse=True)
    return {"anzahl": len(dateien), "zeilen": zeilen, "dateien": dateien[:40]}


def _karten(knoten: Any) -> int:
    if isinstance(knoten, dict):
        n = 1 if "type" in knoten and knoten.get("type") not in ("grid", "sections", "masonry", "panel", "sidebar") and "path" not in knoten else 0
        return n + sum(_karten(v) for k, v in knoten.items() if k in ("cards", "card", "sections", "badges", "elements"))
    if isinstance(knoten, list):
        return sum(_karten(v) for v in knoten)
    return 0


ENTITAET = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")


def _sammeln(knoten: Any, typen: dict, entitaeten: set) -> None:
    """Kartentypen und referenzierte Entitäten eines Dashboards zählen."""
    if isinstance(knoten, dict):
        t = knoten.get("type")
        if isinstance(t, str) and "cards" not in knoten and "sections" not in knoten and t not in ("grid", "sections", "masonry", "panel", "sidebar"):
            typen[t] = typen.get(t, 0) + 1
        for k, v in knoten.items():
            if k in ("entity", "entity_id") and isinstance(v, str) and ENTITAET.match(v):
                entitaeten.add(v)
            elif k == "entities" and isinstance(v, list):
                for e in v:
                    if isinstance(e, str) and ENTITAET.match(e):
                        entitaeten.add(e)
                    else:
                        _sammeln(e, typen, entitaeten)
            elif isinstance(v, (dict, list)):
                _sammeln(v, typen, entitaeten)
    elif isinstance(knoten, list):
        for v in knoten:
            _sammeln(v, typen, entitaeten)


def _datum(text: str):
    try:
        return datetime.strptime(text, "%d.%m.%Y").date()
    except (TypeError, ValueError):
        return None


class VibeKoordinator(DataUpdateCoordinator[dict]):
    """Sammelt alle 15 Minuten die Kennzahlen (Google-Kontingent alle 15, der Rest seltener)."""

    def __init__(self, hass: HomeAssistant, entry, fb, session: aiohttp.ClientSession) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name="Essensplaner Vibe", update_interval=timedelta(minutes=15))
        self.entry, self.fb, self.session = entry, fb, session
        self._langsam_am = 0.0
        self._kosten_am = 0.0
        self._token: tuple[str, float] | None = None
        self.daten: dict[str, Any] = {}

    # ------------------------------------------------------------------ Hauptschleife
    async def _async_update_data(self) -> dict:
        jetzt = time.time()
        if jetzt - self._langsam_am > 3600 or not self.daten:
            self._langsam_am = jetzt
            for teil in (self._stats, self._integration, self._github, self._dashboards, self._konfiguration, self._bilder):
                try:
                    await teil()
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Vibe-Statistik %s fehlgeschlagen: %s", teil.__name__, err)
        if jetzt - self._kosten_am > 3 * 3600 or "kosten" not in self.daten:
            self._kosten_am = jetzt
            try:
                await self._kosten()
            except Exception as err:  # noqa: BLE001
                self.daten["kosten"] = {"fehler": str(err)[:200]}
                _LOGGER.info("Google-Kosten nicht lesbar: %s", err)
        try:
            await self._kontingent()
        except Exception as err:  # noqa: BLE001
            self.daten["kontingent"] = {"fehler": str(err)[:200]}
            _LOGGER.warning("Firestore-Kontingent nicht lesbar: %s", err)
        return dict(self.daten)

    # ------------------------------------------------------------------ App (stats.json aus dem Deploy)
    async def _stats(self) -> None:
        async with self.session.get(STATS_URL, timeout=aiohttp.ClientTimeout(total=20)) as r:
            r.raise_for_status()
            s = await r.json(content_type=None)
        heute = dt_util.now().date()
        woche = heute - timedelta(days=heute.weekday())
        versionen: dict[tuple[str, str], Any] = {}
        for e in s.get("zeitleiste", []):
            versionen[(e["art"], e["v"])] = _datum(e.get("datum"))
        s["updates_heute"] = sum(1 for d in versionen.values() if d == heute)
        s["updates_woche"] = sum(1 for d in versionen.values() if d and d >= woche)
        s["updates_gesamt"] = len(versionen)
        self.daten["app"] = s

    # ------------------------------------------------------------------ Integration (eigener Code)
    async def _integration(self) -> None:
        ordner = os.path.dirname(__file__)
        sprachen = await self.hass.async_add_executor_job(_code_zaehlen, ordner)
        def _version() -> str | None:
            with open(os.path.join(ordner, "manifest.json"), encoding="utf-8") as f:
                return json.load(f).get("version")

        version = await self.hass.async_add_executor_job(_version)
        self.daten["integration"] = {"version": version, "sprachen": sprachen,
                                     "zeilen": sum(v["zeilen"] for v in sprachen.values()), "dateien": sum(v["dateien"] for v in sprachen.values())}

    # ------------------------------------------------------------------ GitHub (Integration ist öffentlich)
    async def _github(self) -> None:
        async def anzahl(pfad: str) -> tuple[int, list]:
            async with self.session.get(f"https://api.github.com/repos/{HA_REPO}/{pfad}", params={"per_page": 1},
                                        headers={"Accept": "application/vnd.github+json"}, timeout=aiohttp.ClientTimeout(total=20)) as r:
                r.raise_for_status()
                inhalt = await r.json()
                m = re.search(r'[?&]page=(\d+)>; rel="last"', r.headers.get("Link", ""))
                return (int(m.group(1)) if m else len(inhalt)), inhalt

        commits, letzte = await anzahl("commits")
        releases, _ = await anzahl("releases")
        c = (letzte or [{}])[0].get("commit", {})
        self.daten["github"] = {"commits": commits, "releases": releases,
                                "letzter_commit": {"text": (c.get("message") or "").split("\n")[0], "am": (c.get("committer") or {}).get("date")}}

    # ------------------------------------------------------------------ Dashboards
    async def _dashboards(self) -> None:
        from homeassistant.components.lovelace.const import LOVELACE_DATA  # noqa: PLC0415
        import yaml  # noqa: PLC0415

        daten = self.hass.data.get(LOVELACE_DATA)
        speicher = self.hass.config.path(".storage")
        liste = []
        for url, dash in (daten.dashboards.items() if daten else []):
            try:
                cfg = await dash.async_load(False)
            except Exception:  # noqa: BLE001 – leeres/automatisches Dashboard
                continue
            meta = dash.config or {}
            titel = meta.get("title") or cfg.get("title") or ("Übersicht" if url is None else url)
            zeilen = (await self.hass.async_add_executor_job(lambda c=cfg: yaml.safe_dump(c, allow_unicode=True, sort_keys=False))).count("\n")
            typen: dict[str, int] = {}
            entitaeten: set[str] = set()
            _sammeln(cfg.get("views") or [], typen, entitaeten)
            datei = os.path.join(speicher, "lovelace" if url is None else f"lovelace.{meta.get('id') or url.replace('-', '_')}")
            geaendert = await self.hass.async_add_executor_job(lambda p=datei: os.path.getmtime(p) if os.path.exists(p) else None)
            liste.append({
                "titel": titel, "pfad": url or "lovelace", "icon": meta.get("icon") or "mdi:view-dashboard",
                "ansichten": len(cfg.get("views") or []), "ansicht_namen": [v.get("title") or v.get("path") or "?" for v in cfg.get("views") or []][:40],
                "karten": _karten(cfg.get("views") or []), "zeilen": zeilen, "entitaeten": len(entitaeten),
                "eigene_karten": sum(n for t, n in typen.items() if t.startswith("custom:")),
                "kartentypen": dict(sorted(typen.items(), key=lambda kv: -kv[1])[:8]),
                "geaendert": datetime.fromtimestamp(geaendert, timezone.utc).isoformat() if geaendert else None,
                "nur_admin": bool(meta.get("require_admin")),
            })
        liste.sort(key=lambda d: d["zeilen"], reverse=True)
        self.daten["dashboards"] = {"anzahl": len(liste), "karten": sum(d["karten"] for d in liste),
                                    "zeilen": sum(d["zeilen"] for d in liste), "liste": liste}

    # ------------------------------------------------------------------ Konfiguration
    async def _konfiguration(self) -> None:
        y = await self.hass.async_add_executor_job(_yaml_zaehlen, self.hass.config.config_dir)
        reg = er.async_get(self.hass)
        templates = sum(1 for e in reg.entities.values() if e.platform == "template")
        self.daten["konfiguration"] = {
            "yaml": y,
            "automationen": len(self.hass.states.async_entity_ids("automation")),
            "skripte": len(self.hass.states.async_entity_ids("script")),
            "szenen": len(self.hass.states.async_entity_ids("scene")),
            "helfer": sum(len(self.hass.states.async_entity_ids(d)) for d in HELFER),
            "templates": templates,
            "entitaeten": len(self.hass.states.async_entity_ids()),
            "integrationen": len(self.hass.config_entries.async_entries()),
        }

    # ------------------------------------------------------------------ Gemini-Bilder
    async def _bilder(self) -> None:
        eigene = await self.fb.liste("zutatbilder")
        verworfen = await self.fb.liste("verworfen")
        sortiert = lambda l: sorted(l, key=lambda b: str(b.get("am") or ""), reverse=True)  # noqa: E731
        self.daten["bilder"] = {
            "eigene": [{"name": b.get("name"), "url": b.get("url"), "am": b.get("am")} for b in sortiert(eigene)],
            "verworfen": [{"name": b.get("name"), "hinweis": b.get("hinweis"), "url": b.get("url"), "am": b.get("am")} for b in sortiert(verworfen)],
        }

    # ------------------------------------------------------------------ Google-Kontingent (Cloud Monitoring)
    async def _zugang(self, sa: dict) -> str:
        if self._token and self._token[1] > time.time() + 60:
            return self._token[0]
        jwt = await self.hass.async_add_executor_job(_jwt, sa)
        async with self.session.post("https://oauth2.googleapis.com/token", timeout=aiohttp.ClientTimeout(total=20),
                                     data={"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer", "assertion": jwt}) as r:
            d = await r.json(content_type=None)
            if r.status >= 400:
                raise RuntimeError(f"Anmeldung des Dienstkontos: {d.get('error_description') or d.get('error') or r.status}")
        self._token = (d["access_token"], time.time() + int(d.get("expires_in", 3600)))
        return self._token[0]

    async def _metrik(self, sa: dict, typen: tuple[str, ...], start: datetime, ende: datetime) -> dict[str, int]:
        """Summe pro Pazifik-Tag (Kontingent-Tag) einer Firestore-Metrik."""
        token = await self._zugang(sa)
        for typ in typen:
            params = {
                "filter": f'metric.type="{typ}"',
                "interval.startTime": start.isoformat().replace("+00:00", "Z"),
                "interval.endTime": ende.isoformat().replace("+00:00", "Z"),
                "aggregation.alignmentPeriod": "3600s",
                "aggregation.perSeriesAligner": "ALIGN_SUM",
                "aggregation.crossSeriesReducer": "REDUCE_SUM",
                "pageSize": "2000",
            }
            async with self.session.get(f"https://monitoring.googleapis.com/v3/projects/{sa['project_id']}/timeSeries", params=params,
                                        headers={"Authorization": f"Bearer {token}"}, timeout=aiohttp.ClientTimeout(total=30)) as r:
                d = await r.json(content_type=None)
                if r.status >= 400:
                    raise RuntimeError(f"Monitoring: {(d.get('error') or {}).get('message') or r.status}")
            reihen = d.get("timeSeries") or []
            if not reihen:
                continue
            tage: dict[str, int] = {}
            for p in reihen[0].get("points", []):
                zeit = datetime.fromisoformat(p["interval"]["endTime"].replace("Z", "+00:00")) - timedelta(seconds=1)
                tag = zeit.astimezone(PACIFIC).date().isoformat()
                tage[tag] = tage.get(tag, 0) + int(p["value"].get("int64Value") or p["value"].get("doubleValue") or 0)
            return tage
        return {}

    async def _kontingent(self) -> None:
        roh = (self.entry.options.get(CONF_MONITORING) or "").strip()
        if not roh:
            self.daten["kontingent"] = {"fehler": "Kein Dienstkonto hinterlegt"}
            return
        sa = json.loads(roh)
        jetzt = datetime.now(timezone.utc)
        ende = (jetzt + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
        start_pt = jetzt.astimezone(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=29)
        start = start_pt.astimezone(timezone.utc)
        heute = jetzt.astimezone(PACIFIC).date().isoformat()
        lesen = await self._metrik(sa, ("firestore.googleapis.com/document/read_ops_count", "firestore.googleapis.com/document/read_count"), start, ende)
        schreiben = await self._metrik(sa, ("firestore.googleapis.com/document/write_ops_count", "firestore.googleapis.com/document/write_count"), start, ende)
        loeschen = await self._metrik(sa, ("firestore.googleapis.com/document/delete_ops_count", "firestore.googleapis.com/document/delete_count"), start, ende)
        reset = (jetzt.astimezone(PACIFIC).replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)).astimezone(dt_util.get_default_time_zone())
        self.daten["kontingent"] = {
            "heute": heute, "naechster_reset": reset.isoformat(),
            "lesen": {"heute": lesen.get(heute, 0), "frei": FREI_LESEN, "tage": lesen},
            "schreiben": {"heute": schreiben.get(heute, 0), "frei": FREI_SCHREIBEN, "tage": schreiben},
            "loeschen": {"heute": loeschen.get(heute, 0), "frei": FREI_LOESCHEN, "tage": loeschen},
        }

    # ------------------------------------------------------------------ Google-Kosten (Abrechnungsexport in BigQuery)
    async def _kosten(self) -> None:
        roh = (self.entry.options.get(CONF_MONITORING) or "").strip()
        if not roh:
            self.daten["kosten"] = {"fehler": "Kein Dienstkonto hinterlegt"}
            return
        sa = json.loads(roh)
        projekt = sa["project_id"]
        token = await self._zugang(sa)
        sql = f"""
            SELECT service.description AS dienst,
                   FORMAT_DATE('%Y-%m-%d', DATE(usage_start_time, 'Europe/Berlin')) AS tag,
                   invoice.month AS monat,
                   SUM(cost) + SUM(IFNULL((SELECT SUM(c.amount) FROM UNNEST(credits) c), 0)) AS betrag,
                   ANY_VALUE(currency) AS waehrung
            FROM `{projekt}.{KOSTEN_DATASET}.gcp_billing_export_v1_*`
            WHERE usage_start_time >= TIMESTAMP_SUB(CURRENT_TIMESTAMP(), INTERVAL 400 DAY)
            GROUP BY dienst, tag, monat"""
        async with self.session.post(f"https://bigquery.googleapis.com/bigquery/v2/projects/{projekt}/queries",
                                     json={"query": sql, "useLegacySql": False, "location": "EU", "timeoutMs": 30000},
                                     headers={"Authorization": f"Bearer {token}"}, timeout=aiohttp.ClientTimeout(total=45)) as r:
            d = await r.json(content_type=None)
            if r.status >= 400:
                meldung = (d.get("error") or {}).get("message") or str(r.status)
                if "Not found" in meldung or "does not match any table" in meldung:
                    meldung = "Noch keine Abrechnungsdaten in BigQuery (der Export braucht nach dem Einrichten einige Stunden)."
                raise RuntimeError(meldung)
        zeilen = [[f.get("v") for f in z["f"]] for z in d.get("rows") or []]
        if not zeilen:
            # Tabelle existiert, Google hat aber noch nichts geliefert (Erstbefüllung dauert Stunden bis Tage)
            self.daten["kosten"] = {"fehler": "Der Abrechnungsexport ist eingerichtet, Google hat aber noch keine Kostendaten geliefert. "
                                              "Die erste Befüllung kann bis zu 5 Tage dauern.", "stand": dt_util.now().isoformat()}
            return
        heute = dt_util.now().date()
        monat = heute.strftime("%Y%m")
        vormonat = (heute.replace(day=1) - timedelta(days=1)).strftime("%Y%m")
        gesamt = {"monat": 0.0, "vormonat": 0.0, "gesamt": 0.0}
        dienste: dict[str, dict] = {}
        tage: dict[str, float] = {}
        tage_gemini: dict[str, float] = {}
        monate: dict[str, float] = {}
        monate_gemini: dict[str, float] = {}
        gemini = {"monat": 0.0, "vormonat": 0.0, "gesamt": 0.0}
        waehrung = "EUR"
        for dienst, tag, m, betrag, w in zeilen:
            b = float(betrag or 0)
            waehrung = w or waehrung
            ist_gemini = bool(re.search(r"gemini|generative", dienst or "", re.I))
            e = dienste.setdefault(dienst or "?", {"monat": 0.0, "vormonat": 0.0, "gesamt": 0.0})
            for ziel in (gesamt, e) + ((gemini,) if ist_gemini else ()):
                ziel["gesamt"] += b
                if m == monat:
                    ziel["monat"] += b
                elif m == vormonat:
                    ziel["vormonat"] += b
            if tag and tag >= (heute - timedelta(days=45)).isoformat():
                tage[tag] = tage.get(tag, 0.0) + b
                if ist_gemini:
                    tage_gemini[tag] = tage_gemini.get(tag, 0.0) + b
            if m:
                monate[m] = monate.get(m, 0.0) + b
                if ist_gemini:
                    monate_gemini[m] = monate_gemini.get(m, 0.0) + b
        runden = lambda x: {k: round(v, 2) for k, v in x.items()}  # noqa: E731
        self.daten["kosten"] = {
            "waehrung": waehrung, **runden(gesamt), "gemini": runden(gemini),
            "dienste": {k: runden(v) for k, v in sorted(dienste.items(), key=lambda kv: -kv[1]["gesamt"]) if round(v["gesamt"], 2)},
            "tage": {k: round(v, 3) for k, v in sorted(tage.items())},
            "tage_gemini": {k: round(v, 3) for k, v in sorted(tage_gemini.items())},
            "monate": {k: round(v, 2) for k, v in sorted(monate.items())},
            "monate_gemini": {k: round(v, 2) for k, v in sorted(monate_gemini.items())},
            "stand": dt_util.now().isoformat(),
        }
