"""Rezeptfotos aufbereiten: einfarbige Ränder (z. B. weiße Balken in Chefkoch-Fotos) abschneiden."""
from __future__ import annotations

import io
import logging

_LOGGER = logging.getLogger(__name__)


def svg_raster(daten: bytes) -> tuple[bytes, str] | str | None:
    """Aus einer SVG-Hülle das eingebettete Foto holen: (Inhalt, Typ) bei data:-URI, sonst die verlinkte Adresse."""
    import base64
    import re
    text = daten.decode("utf-8", "ignore")
    m = re.search(r'<image[^>]+(?:xlink:)?href\s*=\s*["\']([^"\']+)["\']', text, re.I)
    if not m:
        return None
    href = m.group(1).strip()
    d = re.match(r"data:(image/[\w.+-]+);base64,(.*)", href, re.S)
    if d:
        try:
            return base64.b64decode(re.sub(r"\s+", "", d.group(2))), d.group(1)
        except Exception:  # noqa: BLE001
            return None
    return href if href.startswith("http") else None


def vollstaendig(daten: bytes) -> bool:
    """False, wenn die Bilddatei abgeschnitten oder unlesbar ist (Browser zeigen dann nur einen Streifen)."""
    try:
        from PIL import Image
    except ImportError:
        return True
    try:
        Image.open(io.BytesIO(daten)).load()
        return True
    except Exception:  # noqa: BLE001
        return False


def rand_entfernen(daten: bytes, typ: str) -> tuple[bytes, str]:
    """Gibt das Bild ohne einfarbigen Rand zurück – oder unverändert, wenn es keinen gibt."""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return daten, typ
    try:
        bild = Image.open(io.BytesIO(daten))
        bild.load()
        if bild.mode in ("RGBA", "LA", "P"):
            # Transparenz wie im Browser auf Weiß legen
            rgba = bild.convert("RGBA")
            grund = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
            grund.alpha_composite(rgba)
            rgb = grund.convert("RGB")
        else:
            rgb = bild.convert("RGB")
        b, h = rgb.size
        if b < 50 or h < 50:
            return daten, typ
        ecken = [rgb.getpixel(p) for p in ((0, 0), (b - 1, 0), (0, h - 1), (b - 1, h - 1))]
        # häufigste Eckfarbe als Randfarbe (mindestens zwei Ecken müssen passen)
        def nah(a, c):
            return sum(abs(x - y) for x, y in zip(a, c)) < 40
        rand = max(ecken, key=lambda c: sum(nah(c, d) for d in ecken))
        _LOGGER.debug("Rezeptfoto %dx%d %s, Ecken %s", b, h, bild.mode, ecken)
        if sum(nah(rand, d) for d in ecken) < 2:
            _LOGGER.info("Rezeptfoto %dx%d: keine einheitliche Randfarbe (Ecken %s)", b, h, ecken)
            return daten, typ
        diff = ImageChops.difference(rgb, Image.new("RGB", rgb.size, rand)).convert("L").point(lambda p: 255 if p > 28 else 0)
        box = diff.getbbox()
        if not box:
            _LOGGER.info("Rezeptfoto %dx%d: einfarbig – nicht zugeschnitten", b, h)
            return daten, typ
        l, o, r, u = box
        # nur zuschneiden, wenn wirklich ein Rand da ist (> 2 %) und genug Bild übrig bleibt (> 40 %)
        if max(l, b - r) < b * 0.02 and max(o, h - u) < h * 0.02:
            return daten, typ
        if (r - l) < 40 or (u - o) < 40:
            _LOGGER.info("Rezeptfoto %dx%d: Inhalt zu klein (%dx%d) – nicht zugeschnitten", b, h, r - l, u - o)
            return daten, typ
        aus = io.BytesIO()
        rgb.crop((l, o, r, u)).save(aus, "JPEG", quality=90, optimize=True)
        _LOGGER.info("Rezeptfoto: Rand entfernt (%dx%d → %dx%d)", b, h, r - l, u - o)
        return aus.getvalue(), "image/jpeg"
    except Exception as err:  # noqa: BLE001
        _LOGGER.info("Rezeptfoto nicht lesbar (%s): %s", typ, err)
        return daten, typ
