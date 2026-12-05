# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Capture « virtuelle » Full HD de la vue affichée : calcul de l'image.

Plutôt qu'une capture d'écran (limitée à la taille du panneau), on recalcule la
vue à partir de la photo originale en haute définition, avec le même cadrage
que la visionneuse : cap, inclinaison et champ de vision.

- Photo 360° (équirectangulaire) : projection perspective de la sphère.
- Photo classique : reprojection de l'image plane selon la vue demandée.

Tableaux numpy RGB (numpy importé à l'usage : le cœur s'importe sans lui). Décodage,
cartouche et enregistrement : la page (src/app.js, capture HD).
"""

import datetime as _dt
import math
import re

OUT_W, OUT_H = 1920, 1080
BACKGROUND = (40, 40, 40)


def _view_rays(heading, pitch, vfov, width, height):
    """Directions (unitaires) de chaque pixel de la vue, en repère monde.

    Repère : x = est, y = haut, z = nord. heading en degrés (0 = nord),
    pitch en degrés (positif = vers le haut), vfov = champ vertical en degrés.
    """
    import numpy as np

    f = np.float32((height / 2.0) / math.tan(math.radians(vfov) / 2.0))
    u = (np.arange(width, dtype=np.float32) + np.float32(0.5 - width / 2.0)) / f
    v = (np.float32(height / 2.0 - 0.5) - np.arange(height, dtype=np.float32)) / f
    x, y = np.meshgrid(u, v)
    z = np.ones_like(x)
    # inclinaison (rotation autour de l'axe x)
    p = math.radians(pitch)
    cp, sp = np.float32(math.cos(p)), np.float32(math.sin(p))
    y2 = y * cp + z * sp
    z2 = -y * sp + z * cp
    # cap (rotation autour de l'axe vertical, sens horaire depuis le nord)
    h = math.radians(heading)
    ch, sh = np.float32(math.cos(h)), np.float32(math.sin(h))
    x3 = x * ch + z2 * sh
    z3 = -x * sh + z2 * ch
    n = np.sqrt(x3 * x3 + y2 * y2 + z3 * z3)
    return x3 / n, y2 / n, z3 / n


def _bilinear(src, xs, ys, valid=None):

    import numpy as np
    h, w, _ = src.shape
    x0 = np.floor(xs).astype(np.int32)
    y0 = np.floor(ys).astype(np.int32)
    fx = (xs - x0).astype(np.float32, copy=False)[..., None]
    fy = (ys - y0).astype(np.float32, copy=False)[..., None]
    x1, y1 = x0 + 1, y0 + 1
    if valid is None:  # 360° : bouclage horizontal
        x0 %= w
        x1 %= w
    else:
        x0 = np.clip(x0, 0, w - 1)
        x1 = np.clip(x1, 0, w - 1)
    y0 = np.clip(y0, 0, h - 1)
    y1 = np.clip(y1, 0, h - 1)
    one_fx = 1.0 - fx
    one_fy = 1.0 - fy
    out = src[y0, x0].astype(np.float32) * (one_fx * one_fy)
    out += src[y0, x1] * (fx * one_fy)
    out += src[y1, x0] * (one_fx * fy)
    out += src[y1, x1] * (fx * fy)
    if valid is not None:
        out[~valid] = BACKGROUND
    return out


def _tilted_rays(dx, dy, dz, up):
    """Directions vraies (x = est, y = haut, z = nord) exprimées dans le repère d'une caméra
    penchée dont la verticale vraie est `up` (est, nord, haut ; voir core/calibration.py) : rotation
    qui amène le zénith sur up, inverse de calibration.untilt."""
    ux, uy, uz = up
    s = math.hypot(ux, uy)
    if s < 1e-12:
        return dx, dy, dz
    kx, ky = -uy / s, ux / s  # zénith × up, normé
    c = uz
    ve, vn, vu = dx, dz, dy
    kv = kx * ve + ky * vn
    re = ve * c + (ky * vu) * s + kx * kv * (1 - c)
    rn = vn * c + (-kx * vu) * s + ky * kv * (1 - c)
    ru = vu * c + (kx * vn - ky * ve) * s
    return re, ru, rn


def render_view(src, azimuth, is360, heading, pitch, vfov, photo_hfov=None,
                width=OUT_W, height=OUT_H, up=None):
    """Calcule la vue (tableau numpy RGB) à partir de la photo source. up : verticale vraie de
    la photo (calage de l'inclinaison), pour une vue redressée (verticales verticales)."""
    import numpy as np

    dx, dy, dz = _view_rays(heading, pitch, vfov, width, height)
    if up is not None:
        dx, dy, dz = _tilted_rays(dx, dy, dz, up)
    sh, sw, _ = src.shape
    a = math.radians(azimuth or 0.0)
    ca, sa = np.float32(math.cos(a)), np.float32(math.sin(a))
    # Directions exprimées dans le repère de la photo (centre de l'image = azimut)
    px = dx * ca - dz * sa
    pz = dx * sa + dz * ca
    py = dy
    if is360:
        lon = np.arctan2(px, pz)  # -pi..pi, 0 = centre de l'image
        lat = np.arcsin(np.clip(py, np.float32(-1.0), np.float32(1.0)))
        xs = (lon / np.float32(2 * math.pi) + np.float32(0.5)) * np.float32(sw) - np.float32(0.5)
        ys = (np.float32(0.5) - lat / np.float32(math.pi)) * np.float32(sh) - np.float32(0.5)
        return _bilinear(src, xs, ys)
    # Photo classique : plan image perpendiculaire à l'axe de prise de vue
    hfov = photo_hfov or 70.0
    f = np.float32((sw / 2.0) / math.tan(math.radians(hfov) / 2.0))
    with np.errstate(divide="ignore", invalid="ignore"):
        xs = np.float32(sw / 2.0 - 0.5) + f * px / pz
        ys = np.float32(sh / 2.0 - 0.5) - f * py / pz
    valid = (pz > np.float32(1e-6)) & (xs >= 0) & (xs <= sw - 1) & (ys >= 0) & (ys <= sh - 1)
    xs = np.where(valid, xs, np.float32(0.0))
    ys = np.where(valid, ys, np.float32(0.0))
    return _bilinear(src, xs, ys, valid)


def caption_for(item, heading):
    """Texte d'attribution : auteur, date, cap, licence (obligation des licences Panoramax)."""
    props = item.get("properties", {}) or {}
    providers = props.get("providers") or item.get("providers") or []
    names = [p.get("name") for p in providers if isinstance(p, dict) and p.get("name")]
    author = names[0] if names else None
    date = french_date(props.get("datetime"))
    lic = license_name(item)
    parts = ["Panoramax"]
    if author:
        parts.append("© " + author)
    if date:
        parts.append(date)
    if heading is not None:
        parts.append(f"cap {heading % 360:.0f}°")
    if lic:
        parts.append(str(lic))
    return "  ·  ".join(parts)


def french_date(stamp):
    """Date de prise de vue à l'heure de Paris (UTC+1, UTC+2 l'été), en toutes lettres (23 mai 2025) ; date lue telle
    quelle si l'heure manque ou ne se lit pas, "" sans date. Règle européenne d'heure d'été écrite ici :
    zoneinfo n'a pas toujours ses données dans le navigateur."""
    stamp = stamp or ""
    try:
        when = _dt.datetime.fromisoformat(stamp)
    except ValueError:
        when = None
    if when is None or when.tzinfo is None:
        try:
            return long_date(_dt.date.fromisoformat(stamp[:10]))
        except ValueError:
            return stamp[:10]
    when = when.astimezone(_dt.UTC).replace(tzinfo=None)

    def last_sunday(month):  # dernier dimanche du mois, 1 h UTC : changement d'heure
        day = _dt.datetime(when.year, month, 31, 1)
        return day - _dt.timedelta(days=(day.weekday() + 1) % 7)
    summer = last_sunday(3) <= when < last_sunday(10)
    return long_date(when + _dt.timedelta(hours=2 if summer else 1))


MONTHS = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre",
          "novembre", "décembre")


def long_date(day):
    """23 mai 2025, 1er juin 2025."""
    return "{} {} {}".format("1er" if day.day == 1 else day.day, MONTHS[day.month - 1], day.year)


def license_name(item):
    """Licence de la photo, réduite à sa catégorie (« etalab-2.0 », « CC-BY-SA-4.0 ») : champ
    license de la fiche, sinon le code entre parenthèses du titre du lien (« License for this
    object (etalab-2.0) »), sinon d'après l'adresse de la licence. None si inconnue."""
    props = item.get("properties", {}) or {}
    lic = props.get("license") or item.get("license")
    if lic and lic != "proprietary":
        return str(lic)
    for link in item.get("links", []) or []:
        if link.get("rel") == "license":
            title = link.get("title") or ""
            code = re.search(r"\(([^()]+)\)\s*$", title)
            return code.group(1) if code else (title or _license_label(link.get("href", "")))
    return str(lic) if lic else None


def _license_label(href):
    h = href.lower()
    if "by-sa/4.0" in h:
        return "CC BY-SA 4.0"
    if "by/4.0" in h:
        return "CC BY 4.0"
    if "etalab" in h or "licence-ouverte" in h:
        return "Licence Ouverte 2.0"
    return href
