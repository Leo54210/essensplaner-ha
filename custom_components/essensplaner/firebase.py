"""Schlanker Firebase-Zugang über die REST-Schnittstellen (Anmeldung + Firestore)."""
from __future__ import annotations

import json
import logging
import secrets
import string
import time
from datetime import datetime, timezone
from typing import Any

import aiohttp

from urllib.parse import quote

from .const import API_KEY, BUCKET, PROJEKT

_LOGGER = logging.getLogger(__name__)

AUTH_URL = "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
TOKEN_URL = "https://securetoken.googleapis.com/v1/token"
DB = f"projects/{PROJEKT}/databases/(default)/documents"
FS_URL = f"https://firestore.googleapis.com/v1/{DB}"


class AnmeldeFehler(Exception):
    """E-Mail/Passwort falsch oder Sitzung abgelaufen."""


class FirebaseFehler(Exception):
    """Sonstiger Fehler bei Firebase."""


async def anmelden(session: aiohttp.ClientSession, email: str, passwort: str) -> dict:
    async with session.post(AUTH_URL, params={"key": API_KEY},
                            json={"email": email, "password": passwort, "returnSecureToken": True}) as r:
        daten = await r.json(content_type=None)
        if r.status != 200:
            raise AnmeldeFehler(daten.get("error", {}).get("message", r.status))
        return daten  # idToken, refreshToken, localId, expiresIn


# ---------------------------------------------------------------- Werte umwandeln
def zu_fs(wert: Any) -> dict:
    if wert is None:
        return {"nullValue": None}
    if isinstance(wert, bool):
        return {"booleanValue": wert}
    if isinstance(wert, int):
        return {"integerValue": str(wert)}
    if isinstance(wert, float):
        return {"integerValue": str(int(wert))} if wert.is_integer() else {"doubleValue": wert}
    if isinstance(wert, str):
        return {"stringValue": wert}
    if isinstance(wert, datetime):
        return {"timestampValue": wert.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")}
    if isinstance(wert, (list, tuple)):
        return {"arrayValue": {"values": [zu_fs(v) for v in wert]}}
    if isinstance(wert, dict):
        return {"mapValue": {"fields": {k: zu_fs(v) for k, v in wert.items()}}}
    return {"stringValue": str(wert)}


def von_fs(v: dict) -> Any:
    if "stringValue" in v:
        return v["stringValue"]
    if "integerValue" in v:
        return int(v["integerValue"])
    if "doubleValue" in v:
        return float(v["doubleValue"])
    if "booleanValue" in v:
        return v["booleanValue"]
    if "nullValue" in v:
        return None
    if "timestampValue" in v:
        return v["timestampValue"]
    if "arrayValue" in v:
        return [von_fs(x) for x in v["arrayValue"].get("values", [])]
    if "mapValue" in v:
        return {k: von_fs(x) for k, x in v["mapValue"].get("fields", {}).items()}
    return None


def dokument(roh: dict) -> dict:
    d = {k: von_fs(v) for k, v in roh.get("fields", {}).items()}
    d["id"] = roh["name"].rsplit("/", 1)[-1]
    return d


def neue_id() -> str:
    zeichen = string.ascii_letters + string.digits
    return "".join(secrets.choice(zeichen) for _ in range(20))


# ---------------------------------------------------------------- Sitzung
class Firebase:
    def __init__(self, session: aiohttp.ClientSession, refresh_token: str) -> None:
        self._session = session
        self.refresh_token = refresh_token
        self._id_token: str | None = None
        self._ablauf = 0.0
        self.uid: str | None = None

    async def _token(self) -> str:
        if self._id_token and time.time() < self._ablauf - 120:
            return self._id_token
        async with self._session.post(TOKEN_URL, params={"key": API_KEY},
                                      data={"grant_type": "refresh_token", "refresh_token": self.refresh_token}) as r:
            daten = await r.json(content_type=None)
            if r.status in (400, 401, 403):
                raise AnmeldeFehler(daten.get("error", {}).get("message", r.status))
            if r.status != 200:
                raise FirebaseFehler(f"Token: HTTP {r.status}")
        self._id_token = daten["id_token"]
        self.refresh_token = daten["refresh_token"]
        self.uid = daten["user_id"]
        self._ablauf = time.time() + int(daten.get("expires_in", 3600))
        return self._id_token

    async def _anfrage(self, methode: str, url: str, **kw) -> Any:
        token = await self._token()
        async with self._session.request(methode, url, headers={"Authorization": f"Bearer {token}"},
                                         timeout=aiohttp.ClientTimeout(total=20), **kw) as r:
            if r.status == 404:
                return None
            daten = await r.json(content_type=None) if r.content_length != 0 else {}
            if r.status in (401, 403):
                meldung = (daten or {}).get("error", {}).get("message", "")
                raise FirebaseFehler(f"Keine Berechtigung ({r.status}): {meldung}")
            if r.status >= 400:
                raise FirebaseFehler(f"HTTP {r.status}: {daten}")
            return daten

    async def lesen(self, pfad: str) -> dict | None:
        roh = await self._anfrage("GET", f"{FS_URL}/{pfad}")
        return dokument(roh) if roh else None

    async def liste(self, sammlung: str) -> list[dict]:
        aus, token = [], None
        while True:
            params = {"pageSize": 300}
            if token:
                params["pageToken"] = token
            roh = await self._anfrage("GET", f"{FS_URL}/{sammlung}", params=params) or {}
            aus += [dokument(d) for d in roh.get("documents", [])]
            token = roh.get("nextPageToken")
            if not token:
                return aus

    async def ids(self, sammlung: str, feld: str) -> dict[str, Any]:
        """Nur ein Feld aller Dokumente lesen (spart Datenvolumen)."""
        aus, token = {}, None
        while True:
            params: list = [("pageSize", 300), ("mask.fieldPaths", feld)]
            if token:
                params.append(("pageToken", token))
            roh = await self._anfrage("GET", f"{FS_URL}/{sammlung}", params=params) or {}
            for d in roh.get("documents", []):
                dd = dokument(d)
                aus[dd["id"]] = dd.get(feld)
            token = roh.get("nextPageToken")
            if not token:
                return aus

    async def hochladen(self, pfad: str, daten: bytes, typ: str) -> str:
        """Datei nach Firebase Storage laden, gibt die Download-Adresse zurück."""
        token = await self._token()
        url = f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o"
        async with self._session.post(url, params={"uploadType": "media", "name": pfad}, data=daten,
                                      headers={"Authorization": f"Firebase {token}", "Content-Type": typ,
                                               "Cache-Control": "public,max-age=31536000"},
                                      timeout=aiohttp.ClientTimeout(total=40)) as r:
            antwort = await r.json(content_type=None)
            if r.status >= 400:
                raise FirebaseFehler(f"Upload: HTTP {r.status} {antwort}")
        dl = (antwort.get("downloadTokens") or "").split(",")[0]
        return f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o/{quote(pfad, safe='')}?alt=media&token={dl}"

    async def datei_loeschen(self, pfad: str) -> None:
        """Datei aus Firebase Storage löschen (fehlt sie schon, ist das in Ordnung)."""
        token = await self._token()
        url = f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o/{quote(pfad, safe='')}"
        async with self._session.delete(url, headers={"Authorization": f"Firebase {token}"}, timeout=aiohttp.ClientTimeout(total=20)) as r:
            if r.status >= 400 and r.status != 404:
                raise FirebaseFehler(f"Löschen: HTTP {r.status}")

    async def herunterladen(self, pfad: str) -> tuple[bytes, str]:
        """Datei aus Firebase Storage laden (Inhalt, MIME-Typ)."""
        token = await self._token()
        url = f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o/{quote(pfad, safe='')}"
        async with self._session.get(url, params={"alt": "media"}, headers={"Authorization": f"Firebase {token}"},
                                     timeout=aiohttp.ClientTimeout(total=40)) as r:
            if r.status >= 400:
                raise FirebaseFehler(f"Download: HTTP {r.status}")
            return await r.read(), r.headers.get("Content-Type", "image/jpeg")

    async def felder(self, sammlung: str, felder: list[str]) -> dict[str, dict]:
        """Einige Felder aller Dokumente lesen."""
        aus, token = {}, None
        while True:
            params: list = [("pageSize", 300)] + [("mask.fieldPaths", f) for f in felder]
            if token:
                params.append(("pageToken", token))
            roh = await self._anfrage("GET", f"{FS_URL}/{sammlung}", params=params) or {}
            for d in roh.get("documents", []):
                dd = dokument(d)
                aus[dd["id"]] = dd
            token = roh.get("nextPageToken")
            if not token:
                return aus

    async def schreiben(self, sammlung: str, *, neu: list[dict] = (), aendern: list[dict] = (),
                        setzen: list[dict] = (), loeschen: list[str] = (), zaehler: bool = True) -> None:
        """Mehrere Änderungen in einem Rutsch; erhöht den Änderungszähler meta/<sammlung>,
        damit die App und HA wissen, dass neu geladen werden muss."""
        jetzt = datetime.now(timezone.utc)
        writes = []
        for d in neu:
            felder = {**d, "erstelltAm": jetzt, "geaendertAm": jetzt, "geaendertVon": self.uid}
            felder.pop("id", None)
            writes.append({"update": {"name": f"{DB}/{sammlung}/{d.get('id') or neue_id()}",
                                      "fields": {k: zu_fs(v) for k, v in felder.items()}},
                           "currentDocument": {"exists": False}})
        for d in setzen:  # komplett schreiben (anlegen oder überschreiben) mit fester ID
            felder = {**d, "geaendertAm": jetzt, "geaendertVon": self.uid}
            felder.pop("id", None)
            writes.append({"update": {"name": f"{DB}/{sammlung}/{d['id']}",
                                      "fields": {k: zu_fs(v) for k, v in felder.items()}}})
        for d in aendern:
            felder = {k: v for k, v in d.items() if k != "id"}
            felder |= {"geaendertAm": jetzt, "geaendertVon": self.uid}
            writes.append({"update": {"name": f"{DB}/{sammlung}/{d['id']}",
                                      "fields": {k: zu_fs(v) for k, v in felder.items()}},
                           "updateMask": {"fieldPaths": [f"`{k}`" if not k.isidentifier() else k for k in felder]},
                           "currentDocument": {"exists": True}})
        for doc_id in loeschen:
            writes.append({"delete": f"{DB}/{sammlung}/{doc_id}"})
        if not writes:
            return
        if zaehler:
            writes.append({"transform": {"document": f"{DB}/meta/{sammlung}", "fieldTransforms": [
            {"fieldPath": "version", "increment": {"integerValue": "1"}},
                {"fieldPath": "am", "setToServerValue": "REQUEST_TIME"}]}})
        for i in range(0, len(writes), 450):
            await self._anfrage("POST", f"{FS_URL}:commit", json={"writes": writes[i:i + 450]})


    # ------------------------------------------------------------ Rohzugriff (für die Datensicherung)
    async def roh_liste(self, pfad: str) -> list[dict]:
        """Alle Dokumente einer (Unter-)Sammlung unverändert im Firestore-Format (Typen bleiben erhalten)."""
        aus, token = [], None
        while True:
            params = {"pageSize": 300}
            if token:
                params["pageToken"] = token
            roh = await self._anfrage("GET", f"{FS_URL}/{pfad}", params=params) or {}
            aus += roh.get("documents", [])
            token = roh.get("nextPageToken")
            if not token:
                return aus

    async def roh_commit(self, writes: list[dict]) -> None:
        if writes:
            await self._anfrage("POST", f"{FS_URL}:commit", json={"writes": writes})

    async def storage_liste(self, prefix: str) -> list[str]:
        """Alle Dateipfade unter einem Ordner in Firebase Storage (rekursiv)."""
        token = await self._token()
        url = f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o"
        aus, offen = [], [prefix]
        while offen:
            ordner, seite = offen.pop(), None
            while True:
                params = {"prefix": ordner, "delimiter": "/", "maxResults": 1000}
                if seite:
                    params["pageToken"] = seite
                async with self._session.get(url, params=params, headers={"Authorization": f"Firebase {token}"},
                                             timeout=aiohttp.ClientTimeout(total=30)) as r:
                    daten = await r.json(content_type=None)
                    if r.status >= 400:
                        raise FirebaseFehler(f"Liste {ordner}: HTTP {r.status}")
                aus += [i["name"] for i in daten.get("items", [])]
                offen += daten.get("prefixes", [])
                seite = daten.get("nextPageToken")
                if not seite:
                    break
        return aus

    async def storage_info(self, pfad: str) -> dict | None:
        """Metadaten einer Datei (Größe, Typ, md5Hash, downloadTokens)."""
        token = await self._token()
        url = f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o/{quote(pfad, safe='')}"
        async with self._session.get(url, headers={"Authorization": f"Firebase {token}"}, timeout=aiohttp.ClientTimeout(total=20)) as r:
            if r.status == 404:
                return None
            daten = await r.json(content_type=None)
            if r.status >= 400:
                raise FirebaseFehler(f"Info {pfad}: HTTP {r.status}")
            return daten

    async def hochladen_mit_token(self, pfad: str, daten: bytes, typ: str, dl_token: str | None) -> str:
        """Datei wiederherstellen und dabei möglichst den alten Download-Token behalten, damit alte Links gültig bleiben.
        Gibt den Token zurück, den Storage tatsächlich vergeben hat."""
        token = await self._token()
        url = f"https://firebasestorage.googleapis.com/v0/b/{BUCKET}/o"
        meta = {"name": pfad, "contentType": typ, "cacheControl": "public,max-age=31536000"}
        if dl_token:
            meta["metadata"] = {"firebaseStorageDownloadTokens": dl_token}
        grenze = "essensplaner" + neue_id()
        koerper = (f"--{grenze}\r\nContent-Type: application/json; charset=utf-8\r\n\r\n".encode()
                   + json.dumps(meta).encode() + f"\r\n--{grenze}\r\nContent-Type: {typ}\r\n\r\n".encode()
                   + daten + f"\r\n--{grenze}--".encode())
        async with self._session.post(url, params={"name": pfad}, data=koerper,
                                      headers={"Authorization": f"Firebase {token}", "X-Goog-Upload-Protocol": "multipart",
                                               "Content-Type": f"multipart/related; boundary={grenze}"},
                                      timeout=aiohttp.ClientTimeout(total=60)) as r:
            antwort = await r.json(content_type=None)
            if r.status >= 400:
                raise FirebaseFehler(f"Upload {pfad}: HTTP {r.status} {antwort}")
        return (antwort.get("downloadTokens") or "").split(",")[0]
