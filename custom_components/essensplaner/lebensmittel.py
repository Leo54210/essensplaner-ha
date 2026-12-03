"""Gleiche Logik wie public/js/lebensmittel.js der App (Mengen, Bereiche, Erkennen gleicher Zutaten)."""
from __future__ import annotations

import json
import re
from pathlib import Path

_DATEN = json.loads((Path(__file__).parent / "lebensmittel.json").read_text(encoding="utf-8"))
STICHWORTE: list = _DATEN["stichworte"]
EINHEITEN: list[str] = _DATEN["einheiten"]
BEREICHE: dict[str, str] = {b["id"]: b["name"] for b in _DATEN["bereiche"]}
VORRAT: list[str] = _DATEN.get("vorrat", [])

_ALIAS = {"liter": "l", "gramm": "g", "kilo": "kg", "kilogramm": "kg", "stück": "Stk.", "stk": "Stk.",
          "packung": "Pck.", "päckchen": "Pck.", "pck": "Pck.", "esslöffel": "EL", "teelöffel": "TL"}
_EINH = sorted(list(_ALIAS) + [e for e in EINHEITEN if e], key=len, reverse=True)
_RE = re.compile(r"^\s*([\d.,/½¼¾⅓⅔ ]+)?\s*(" + "|".join(re.escape(e).replace(r"\.", r"\.?") for e in _EINH)
                 + r")?(?:en|n|e|s)?\.?\s+(.+)$", re.IGNORECASE)
_RE2 = re.compile(r"^(.+?)\s+([\d.,/½¼¾⅓⅔]+)\s*(" + "|".join(re.escape(e).replace(r"\.", r"\.?") for e in _EINH)
                  + r")?(?:en|n|e|s)?\.?$", re.IGNORECASE)
_BRUECHE = [(0.25, "¼"), (0.5, "½"), (0.75, "¾"), (1 / 3, "⅓"), (2 / 3, "⅔")]


# Vom Benutzer in der App festgelegte Bereiche (Firestore „bereiche“, Schlüssel = namens_schluessel)
GELERNT: dict[str, str] = {}


def gelernte_setzen(liste: list[dict]) -> None:
    GELERNT.clear()
    GELERNT.update({d["id"]: d["bereich"] for d in liste if d.get("id") and d.get("bereich")})


OPTIONAL_KLAMMER = re.compile(r"\(\s*(optional|nach belieben|nach wunsch|nach geschmack)\s*\)", re.I)
OPTIONAL_WORT = re.compile(r"[,;]?\s*\b(optional|nach belieben|nach wunsch)\b\s*:?", re.I)


def ohne_optional(name: str) -> str:
    """„Kräuterbutter (optional)“ → „Kräuterbutter“ (für die Einkaufsliste)."""
    n = OPTIONAL_WORT.sub(" ", OPTIONAL_KLAMMER.sub(" ", name or ""))
    n = re.sub(r"\s+", " ", n).strip(" ,;")
    return n or (name or "").strip()


def bereich_raten(name: str) -> str:
    n = (name or "").lower().strip()
    if not n:
        return "sonstiges"
    gelernt = GELERNT.get(namens_schluessel(name))
    if gelernt:
        return gelernt
    worte = re.split(r"[^a-zäöüß]+", n)
    for bereich, woerter in STICHWORTE:
        for w in woerter:
            if (w in worte) if len(w) <= 3 else (w in n):
                return bereich
    return "sonstiges"


def zahl_lesen(s) -> float | None:
    if isinstance(s, (int, float)):
        return float(s)
    t = str(s or "").strip().replace(",", ".")
    if not t:
        return None
    summe = 0.0
    for z, v in {"½": 0.5, "¼": 0.25, "¾": 0.75, "⅓": 1 / 3, "⅔": 2 / 3}.items():
        if z in t:
            summe += v
            t = t.replace(z, "")
    t = t.strip()
    try:
        if "/" in t:
            a, b = t.split("/", 1)
            summe += float(a) / float(b)
        elif t:
            summe += float(t)
    except (ValueError, ZeroDivisionError):
        pass
    return summe or None


def zeile_lesen(text: str) -> dict:
    """'2 l Milch' -> {menge: 2, einheit: 'l', name: 'Milch', bereich: 'kuehl'}"""
    text = (text or "").strip()
    menge, einheit, name = None, "", text
    m = _RE.match(text)
    if m and (m.group(1) or m.group(2)):
        menge = zahl_lesen(m.group(1)) if m.group(1) else None
        if m.group(2):
            k = m.group(2).lower().replace(".", "")
            einheit = _ALIAS.get(k) or next((e for e in EINHEITEN if e.lower().replace(".", "") == k), m.group(2))
        name = m.group(3).strip()
    elif h := _RE2.match(text):  # Menge hinten: "Butter 500g"
        name, menge = h.group(1).strip(), zahl_lesen(h.group(2))
        if h.group(3):
            k = h.group(3).lower().replace(".", "")
            einheit = _ALIAS.get(k) or next((e for e in EINHEITEN if e.lower().replace(".", "") == k), h.group(3))
    if not einheit and menge is not None:
        einheit = "Stk."
    return {"menge": menge, "einheit": einheit, "name": name, "bereich": bereich_raten(name)}


def basis_menge(menge, einheit: str) -> tuple[float | None, str]:
    m = None if menge in (None, "") else float(menge)
    if einheit == "kg":
        return (None if m is None else m * 1000, "g")
    if einheit == "l":
        return (None if m is None else m * 1000, "ml")
    return (m, einheit or "")


def namens_schluessel(name: str) -> str:
    n = re.sub(r"\(.*?\)", "", (name or "").lower())
    n = re.sub(r"\s+", " ", re.sub(r"[^a-zäöüß ]", " ", n)).strip()
    sonder = {"eier": "ei", "äpfel": "apfel", "tomaten": "tomate", "kartoffeln": "kartoffel"}
    aus = []
    for w in n.split(" "):
        if w in sonder:
            w = sonder[w]
        elif len(w) > 4 and w.endswith("en"):
            w = w[:-2]
        elif len(w) > 4 and w[-1] in "ens":
            w = w[:-1]
        aus.append(w)
    return " ".join(aus)


def menge_text(wert, einheit: str | None) -> str:
    if wert in (None, ""):
        return ""
    w, e = float(wert), einheit or ""
    if e == "g" and w >= 1000:
        w, e = w / 1000, "kg"
    if e == "ml" and w >= 1000:
        w, e = w / 1000, "l"
    if e in ("g", "ml"):
        txt = str(round(w / 5) * 5 if w >= 100 else round(w))
    elif e in ("Stk.", "Zehe", "Dose", "Pck.", "Becher", "Bund", "Scheibe", "Zweig", ""):
        ganz = int(w)
        rest = w - ganz
        bruch = next((b for v, b in _BRUECHE if abs(rest - v) < 0.06), None)
        if rest < 0.06:
            txt = str(ganz or (1 if w > 0 else 0))
        elif bruch:
            txt = (f"{ganz} " if ganz else "") + bruch
        else:
            txt = str(round(w, 1)).replace(".", ",")
    else:
        txt = (str(round(w, 2)).rstrip("0").rstrip(".") if "." in str(round(w, 2)) else str(round(w, 2))).replace(".", ",")
    return f"{txt} {e}" if e else txt


def vorrat_raten(name: str) -> bool:
    n = (name or "").lower().strip()
    if bereich_raten(n) == "gewuerze":
        return True
    return any(n == w or n.startswith(w + " ") or n.endswith(" " + w) for w in VORRAT)
