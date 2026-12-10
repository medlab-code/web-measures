#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Contrôle indépendant des fiches de calage (tangage, roulis par séquence) par les verticales de la photo (ticket #77).

Les fiches viennent des raccords entre photos, ajustés sur des fenêtres d'un tronçon droit, plat et sans croisement. Ce contrôle
les compare à une autre source : les verticales (bâtiments, poteaux) de la photo, ajustées par `core/autotilt.py`, comparées à la
route par le LiDAR HD (pente en long, dévers). Il se fait sur les photos prises aux croisements, que le calage écarte : ce sont
donc des photos que la fiche n'a jamais vues.

Source `--source sequence` (défaut) : les croisements sont cherchés sur toute la séquence de la fiche de la journée, en zone urbaine
(polygones BD TOPO `zone_d_habitation`, sans bâtiments pas de verticales) : une photo urbaine sur `--pas` passe `junction_reason` ;
les positifs successifs forment un croisement (photo du milieu + `--voisines` de chaque côté) ; au plus `--max-croisements` par journée,
répartis le long de la séquence. La BD TOPO ne sert ici qu'à qualifier les lieux.

Source `--source journal` : les journaux de `tools/ajustement_fenetre.py`. Une ligne « <jour>   fenêtre <UUID> écartée : croisement ou giratoire »
désigne une fenêtre ; l'UUID est celui de sa première photo (`pick_window` : 5 à 7 photos, 28 m, au moins 4 m entre deux). Le filtre
de croisement s'applique au milieu de la fenêtre (`run_window`) : le croisement est donc la photo du milieu de la fenêtre, avec
`--voisines` photos de part et d'autre dans la fenêtre.

Conventions (celles de `calage-campagne.py`, étape 4, et d'`expected_up`) : `tilt_components(verticale)` rend (vp, vr), tangage
et roulis de la verticale mesurée dans le repère de la route.
    d_pitch = vp - pente en long - tangage de la fiche
    d_roll  = (0 - (vr - lidar_roll(dévers, part))) - roulis de la fiche   (roulis de la fiche positif : véhicule penché à droite)
Un écart nul veut dire que la fiche et les verticales s'accordent.

Limites : les termes dynamiques (freinage au croisement : tangage +3,1 °/g ; roulis -4 °/g en virage) ne sont retirés que
avec `--kp` et `--kr` (°/g, défaut 0), photo par photo, d'après les accélérations de toute la séquence (`photo_accelerations` de
`ajustement_fenetre.py`) : d_pitch et d_roll sont alors mesurés moins (fiche + terme dynamique). Colonnes de `controle.jsonl` : a_long et
a_lat (g), d_pitch_dyn et d_roll_dyn (degrés retirés). Sans eux, aux croisements le véhicule ralentit ou tourne, l'écart attendu n'est donc pas nul. Aucun filtre de zone (pente, dévers, relief) :
les valeurs de pente et de dévers sont notées, à l'utilisateur de lire.

Sorties dans `--out` : `controle.jsonl` (une ligne par photo) et `controle.md` (tableau par journée et par véhicule).
Images : seule la bande de 3 à 45° d'élévation sert ; elle est découpée sans perte (jpegtran) et seule elle est gardée en cache."""

import argparse
import hashlib
import importlib.util
import io
import json
import math
import os
import random
import re
import shutil
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "py"))

import web_profils
from core import autotilt, calibration, metadata, precision


def _charger(nom, fichier):
    spec = importlib.util.spec_from_file_location(nom, ROOT / "tools" / fichier)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


aj = _charger("ajustement_fenetre", "ajustement_fenetre.py")
calage = aj.calage

CACHE_DEFAUT = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "web-measures" / "controle-verticales"
ITEMS_DEFAUT = aj.DEFAULT_CACHE  # listes de photos des séquences déjà téléchargées par l'ajustement des fenêtres (lecture seule)
JOURNAL_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\s+fenêtre\s+([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\s+écartée\s*:\s*(.*)$")
MARGE_LIGNES = 4  # lignes de marge autour de la bande recadrée


# --- Fonctions pures -------------------------------------------------------------------------------------------------------------------

def lire_journal(texte, motif="croisement"):
    """Fenêtres écartées d'un journal dont la raison contient `motif` : liste de (jour, UUID de la première photo, raison), sans doublon."""
    vues, sortie = set(), []
    for ligne in texte.splitlines():
        m = JOURNAL_RE.match(ligne.strip())
        if not m or motif not in m.group(3) or m.group(2) in vues:
            continue
        vues.add(m.group(2))
        sortie.append((m.group(1), m.group(2), m.group(3).strip()))
    return sortie


def ecarts(vp, vr, pente, deversement, tangage_fiche, roulis_fiche, part=calibration.LIDAR_ROLL_SHARE, dyn_pitch=0.0, dyn_roll=0.0):
    """(d_pitch, d_roll) en degrés : verticales (vp, vr) moins ce que la fiche prédit sur la route (pente en long, dévers LiDAR HD).
    Mêmes formules que `calage-campagne.py` (étape 4) et `expected_up` ; roulis de la fiche positif = véhicule penché à droite.
    `dyn_pitch`, `dyn_roll` : termes dynamiques de la photo (kp × a_long, kr × a_lat), ajoutés à la fiche (zéro : comme avant)."""
    d_pitch = vp - pente - (tangage_fiche + dyn_pitch)
    d_roll = (0.0 - (vr - calibration.lidar_roll(deversement, part))) - (roulis_fiche + dyn_roll)
    return d_pitch, d_roll


def _stats(valeurs):
    """{n, med, sd, sem} d'une liste (sd et sem None sous deux valeurs) ; None si vide."""
    if not valeurs:
        return None
    sd = statistics.stdev(valeurs) if len(valeurs) >= 2 else None
    return {"n": len(valeurs), "med": statistics.median(valeurs), "sd": sd, "sem": None if sd is None else sd / math.sqrt(len(valeurs))}


def agreger(lignes):
    """Agrège les lignes de `controle.jsonl` par (jour, fiche) : photos essayées et retenues (verticales non fragiles), puis statistiques
    de d_pitch et d_roll sur les photos et sur les croisements. Les photos voisines d'un même croisement ne sont pas indépendantes
    (même route, même virage, même freinage) : l'écart-type et l'erreur de la moyenne (écart-type / racine de n) se calculent donc sur
    les moyennes par croisement, pas sur les photos. Rend une liste triée de dicts."""
    groupes = defaultdict(list)
    for ligne in lignes:
        groupes[(ligne["jour"], ligne["fiche"])].append(ligne)
    sortie = []
    for (jour, fiche), items in sorted(groupes.items()):
        retenues = [x for x in items if x.get("d_pitch") is not None]
        par_croisement = defaultdict(list)
        for x in retenues:
            par_croisement[x["croisement"]].append(x)
        moyennes_p = [statistics.fmean(x["d_pitch"] for x in v) for v in par_croisement.values()]
        moyennes_r = [statistics.fmean(x["d_roll"] for x in v) for v in par_croisement.values()]
        sortie.append({
            "jour": jour, "fiche": fiche, "vehicule": items[0].get("vehicule"),
            "fiche_pitch": items[0].get("fiche_pitch"), "fiche_roll": items[0].get("fiche_roll"),
            "essayees": len(items), "retenues": len(retenues),
            "croisements_essayes": len({x["croisement"] for x in items}), "croisements": len(par_croisement),
            "photos_pitch": _stats([x["d_pitch"] for x in retenues]), "photos_roll": _stats([x["d_roll"] for x in retenues]),
            "croisements_pitch": _stats(moyennes_p), "croisements_roll": _stats(moyennes_r),
        })
    return sortie


def _fr(v, chiffres=2, signe=True):
    if v is None:
        return "—"
    return f"{v:+.{chiffres}f}".replace(".", ",") if signe else f"{v:.{chiffres}f}".replace(".", ",")


def rapport_md(agregats, motif, jours, comptes=None, termes=(0.0, 0.0)):
    """Texte de `controle.md`. `termes` : (kp, kr) des termes dynamiques retirés (°/g)."""
    out = ["# Contrôle des fiches de calage par les verticales de la photo (croisements)", "",
           (f"Critère de fiabilité : seules les verticales d'`autotilt.estimate` aux seuils stricts (au moins {autotilt.MIN_SEGMENTS} segments, "
            f"incertitude au plus {autotilt.MAX_SIGMA:g}°, inclinaison au plus {calibration.MAX_TILT:g}°) et non fragiles (`fragile` faux, comme "
            "`web_pose._verticals_fragile`) entrent dans les médianes, jamais le seuil élargi de la vue du dessus ; les autres photos sont des refus."), "",
           (("**Attention : les termes dynamiques ne sont pas retirés** (freinage au croisement : tangage +3,1 °/g ; roulis −4 °/g "
             "en virage). Un écart non nul n'est donc pas forcément une erreur de la fiche.") if not any(termes) else
            (f"Termes dynamiques retirés photo par photo : tangage + {_fr(termes[0])} °/g × accélération en long, roulis + {_fr(termes[1])} °/g × accélération "
             "latérale (positive vers la droite) ; d_pitch et d_roll sont mesurés moins (fiche + terme).")), "",
           (f"Photos : croisements « {motif} » (source séquence : BD TOPO, zones d'habitation et tronçons ; source journal : fenêtres écartées de l'ajustement des fenêtres) ; croisement = photo du milieu de "
           "la fenêtre, avec ses voisines. Écart = verticales de la photo moins ce que la fiche prédit sur la route (pente et dévers LiDAR HD) : "
           "d_pitch = vp − pente − tangage de la fiche ; d_roll = −(vr − roulis du dévers) − roulis de la fiche."), "",
           ("Écart-type et erreur de la moyenne (écart-type / √n) : calculés sur les moyennes par croisement et non sur les photos, car "
            "les voisines d'un même croisement ne sont pas indépendantes (même route, même freinage, même virage)."), ""]
    for jour in sorted({a["jour"] for a in agregats} | set(jours)):
        out += [f"## {jour}", ""]
        c = (comptes or {}).get(jour)
        if c:
            out += [f"Photos en zone urbaine : {c['urbaines']} ; croisements trouvés : {c['trouves']} ; croisements bâtis (au moins le minimum de bâtiments de chaque côté) : {c['batis']} ; croisements gardés (répartis sur la séquence) : {c['gardes']}.", ""]
        du_jour = [a for a in agregats if a["jour"] == jour]
        if not du_jour:
            out += ["Aucune photo.", ""]
            continue
        out += [("| véhicule (fiche) | fiche : tangage / roulis (°) | photos retenues / essayées | croisements retenus / essayés | "
                "d_pitch médiane (photos) | d_pitch médiane des croisements ± sem | écart-type | d_roll médiane (photos) | "
                "d_roll médiane des croisements ± sem | écart-type |"), "|" + "---|" * 10]
        for a in du_jour:
            cp, cr, pp, pr = a["croisements_pitch"], a["croisements_roll"], a["photos_pitch"], a["photos_roll"]
            out.append(
                f"| {a['vehicule']} ({a['fiche']}) | {_fr(a['fiche_pitch'])} / {_fr(a['fiche_roll'])} | {a['retenues']} / {a['essayees']} | "
                f"{a['croisements']} / {a['croisements_essayes']} | {_fr(pp and pp['med'])} | "
                f"{_fr(cp and cp['med'])} ± {_fr(cp and cp['sem'], 2, False)} | {_fr(cp and cp['sd'], 2, False)} | "
                f"{_fr(pr and pr['med'])} | {_fr(cr and cr['med'])} ± {_fr(cr and cr['sem'], 2, False)} | {_fr(cr and cr['sd'], 2, False)} |")
        out.append("")
    out += [("Chaque croisement compte pour sa moyenne sur ses photos retenues ; la valeur de la journée est la médiane de ces moyennes (robuste à un croisement aberrant). « — » : moins de deux croisements "
            "retenus (écart-type inconnu)."), ""]
    return "\n".join(out)


# --- Images : bande de 3 à 45° d'élévation ---------------------------------------------------------------------------------------------

def rangees_bande(hauteur, mcu):
    """(r0, r1) incluses : rangées de la bande ELEV_MIN..ELEV_MAX (avec marge), r0 alignée sur un bloc MCU, r1 fin de bloc."""
    ligne0 = int((90 - autotilt.ELEV_MAX) / 180 * hauteur) - MARGE_LIGNES
    ligne1 = int((90 - autotilt.ELEV_MIN) / 180 * hauteur) + MARGE_LIGNES
    r0 = max(0, ligne0 // mcu * mcu)
    r1 = min(hauteur - 1, -(-(ligne1 + 1) // mcu) * mcu - 1)
    return r0, r1


def decoder_bande_recadree(data, width, elev_min, elev_max, largeur, hauteur, r0):
    """Équivalent de `calage._decode_band` pour un JPEG recadré aux rangées r0.. d'un panorama largeur x hauteur : (bande, ligne0, h, w)."""
    img = Image.open(io.BytesIO(data))
    cw, ch = img.size
    w = min(width, largeur)
    if cw > w:
        img.draft("L", (w, round(w * ch / cw)))
    img = img.convert("L")
    bh = round(ch * w / cw)
    if img.size != (w, bh):
        img = img.resize((w, bh), Image.Resampling.BILINEAR)
    h = round(w * hauteur / largeur)
    row0, row1 = int((90 - elev_max) / 180 * h), int((90 - elev_min) / 180 * h)
    decal = round(r0 * w / largeur)
    if row0 < decal or row1 - decal > bh:
        return None
    band = np.asarray(img.crop((0, row0 - decal, w, row1 - decal)), dtype=np.float32)
    return band, row0, h, w


def bande_en_cache(uuid, cache):
    """(octets, largeur, hauteur, r0) du JPEG recadré en cache pour `uuid`, ou None."""
    for chemin in sorted(Path(cache).glob(f"bande-{uuid}-*.jpg")):
        try:
            r0, _, hauteur, largeur = (int(v) for v in chemin.stem.rsplit(uuid + "-", 1)[1].split("-"))
        except ValueError:
            continue
        return chemin.read_bytes(), largeur, hauteur, r0
    return None


def telecharger_bande(feat, cache):
    """Télécharge la HD de `feat`, ne garde en cache que la bande recadrée sans perte. Rend (octets, largeur, hauteur, r0) du recadré, ou
    (octets entiers, None, None, None) sans jpegtran, ou None sans image HD."""
    href = ((feat.get("assets") or {}).get("hd") or {}).get("href")
    if not href:
        return None
    donnees = calage._fetch_bytes(href, timeout=90)
    if not shutil.which("jpegtran"):
        return donnees, None, None, None
    try:
        with Image.open(io.BytesIO(donnees)) as im:
            largeur, hauteur = im.size
            mcu = 8 * int(im.layer[0][2])
    except Exception:  # noqa: BLE001
        return donnees, None, None, None
    r0, r1 = rangees_bande(hauteur, mcu)
    final = Path(cache) / f"bande-{feat['id']}-{r0}-{r1}-{hauteur}-{largeur}.jpg"
    final.parent.mkdir(parents=True, exist_ok=True)
    aj.ensure_free_space(final, 2 * len(donnees))
    source = final.with_name(final.name + f".{os.getpid()}.src")
    tmp = final.with_name(final.name + f".{os.getpid()}.tmp")
    try:
        source.write_bytes(donnees)
        if aj.jpegtran_crop(source, tmp, largeur, r0, r1) is not True:
            return donnees, None, None, None
        os.replace(tmp, final)
    finally:
        source.unlink(missing_ok=True)
        tmp.unlink(missing_ok=True)
    return final.read_bytes(), largeur, hauteur, r0


def estimer(feat, cache):
    """Verticales de la photo : (est, None) ou (None, raison de refus)."""
    cap = metadata.item_heading(feat)
    lu = bande_en_cache(feat["id"], cache) or telecharger_bande(feat, cache)
    if lu is None:
        return None, "image HD absente"
    donnees, largeur, hauteur, r0 = lu
    if largeur is None:
        calage.host.decode_band = calage._decode_band
    else:
        calage.host.decode_band = lambda d, w, e0, e1: decoder_bande_recadree(d, w, e0, e1, largeur, hauteur, r0)
    est = autotilt.estimate(donnees, cap)
    if not est:
        return None, "aucune verticale"
    # Critère de fiabilité (le même que la page : `web_pose._verticals_fragile`, fragile = `autotilt.fit`) : seuils stricts d'`autotilt.estimate`,
    # jamais le seuil élargi de `web_tilt` (LOOSE_SIGMA), et drapeau « fragile » explicitement faux. Vérifié ici une seconde fois.
    if est.get("fragile") is not False:
        return None, f"verticales fragiles : {est.get('fragile_reason')}"
    if est.get("count", 0) < autotilt.MIN_SEGMENTS or est.get("sigma", math.inf) > autotilt.MAX_SIGMA:
        return None, "verticales hors des seuils stricts (segments ou incertitude)"
    return est, None


# --- Photos ----------------------------------------------------------------------------------------------------------------------------

def photos_de_fenetre(items, debut, voisines):
    """Photos du croisement : milieu de la fenêtre commençant à l'indice `debut` (comme `run_window`) et `voisines` de part et d'autre."""
    fenetre = aj.pick_window(items, debut)
    if not fenetre:
        return None, []
    c = len(fenetre) // 2
    return fenetre[c]["id"], fenetre[max(0, c - voisines): c + voisines + 1]


# --- Source « séquence » : croisements en zone urbaine -----------------------------------------------------------------------------------

BOITE_ZONES = 0.05  # degré (~5 km) : côté des boîtes de lecture des zones d'habitation
ZONES_PAR_PAGE = 1000


def dans_anneau(lon, lat, anneau):
    """Vrai si (lon, lat) est dans l'anneau [(lon, lat), ...] (lancer de rayon)."""
    dedans = False
    j = len(anneau) - 1
    for i, (xi, yi) in enumerate(anneau):
        xj, yj = anneau[j]
        if (yi > lat) != (yj > lat) and lon < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            dedans = not dedans
        j = i
    return dedans


def dans_polygone(lon, lat, polygone):
    """Vrai si le point est dans `polygone` (liste d'anneaux GeoJSON : le premier est le contour, les autres des trous)."""
    return bool(polygone) and dans_anneau(lon, lat, polygone[0]) and not any(dans_anneau(lon, lat, t) for t in polygone[1:])


def polygones_de(data):
    """Polygones (avec leur boîte (lon min, lat min, lon max, lat max)) d'une réponse WFS GeoJSON : [(boîte, polygone)]."""
    sortie = []
    for f in (data or {}).get("features") or []:
        g = f.get("geometry") or {}
        polys = g.get("coordinates") or []
        for poly in (polys if g.get("type") == "MultiPolygon" else [polys]):
            if poly and poly[0]:
                xs, ys = [c[0] for c in poly[0]], [c[1] for c in poly[0]]
                sortie.append(((min(xs), min(ys), max(xs), max(ys)), poly))
    return sortie


def en_zone(lon, lat, polygones):
    """Vrai si le point est dans l'un des `polygones` de `polygones_de`."""
    return any(b[0] <= lon <= b[2] and b[1] <= lat <= b[3] and dans_polygone(lon, lat, poly) for b, poly in polygones)


def grouper_croisements(positifs, ecart_max):
    """Regroupe les indices de photos positifs (triés) en croisements : deux positifs successifs distants d'au plus `ecart_max` indices
    sont du même croisement. Rend [(indice du centre = photo du milieu du groupe, indices du groupe)]."""
    groupes = []
    for k in positifs:
        if groupes and k - groupes[-1][-1] <= ecart_max:
            groupes[-1].append(k)
        else:
            groupes.append([k])
    return [(g[len(g) // 2], g) for g in groupes]


def repartir(elements, plafond):
    """Au plus `plafond` éléments régulièrement répartis sur la liste (le début et la fin comptent autant), dans l'ordre."""
    if plafond <= 0 or len(elements) <= plafond:
        return list(elements)
    return [elements[int((k + 0.5) * len(elements) / plafond)] for k in range(plafond)]


def voisines_de(items, indice, par_cote):
    """Photos autour de `items[indice]` : `par_cote` de chaque côté, chacune à au moins `aj.WINDOW_MIN_STEP` m de la précédente."""
    centre = calage._lonlat(items[indice])
    sortie = {0: items[indice]}
    for sens in (-1, 1):
        derniere, k, n = centre, indice + sens, 0
        while 0 <= k < len(items) and n < par_cote:
            pos = calage._lonlat(items[k])
            if pos is not None and metadata.item_heading(items[k]) is not None:
                d = math.hypot(*aj.triangulation.local(pos[0], pos[1], derniere[0], derniere[1]))
                if d > 15.0:
                    break
                if d >= aj.WINDOW_MIN_STEP:
                    n += 1
                    sortie[sens * n] = items[k]
                    derniere = pos
            k += sens
    return [sortie[k] for k in sorted(sortie)]


def wfs_json(geo, url, cache):
    """JSON d'une requête WFS, lu dans `<cache>/wfs/` s'il y est déjà (les tronçons et les zones sont réutilisés d'une séquence et d'une passe à
    l'autre), sinon demandé (limiteur Géoplateforme) puis écrit de façon atomique. None si le service ne répond pas (rien n'est écrit)."""
    chemin = Path(cache) / "wfs" / (hashlib.sha1(url.encode()).hexdigest() + ".json")
    if chemin.exists():
        return json.loads(chemin.read_text(encoding="utf-8"))
    data = calage._fetch_json_geo(geo, url)
    if data is not None:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        aj.ensure_free_space(chemin, 1 << 20)
        aj._write_atomic(chemin, json.dumps(data).encode("utf-8"))
    return data


def zones_habitation(items, geo, cache):
    """Polygones des zones d'habitation BD TOPO sur l'emprise des photos (boîtes de BOITE_ZONES degré qui contiennent des photos)."""
    boites = set()
    for f in items:
        pos = calage._lonlat(f)
        if pos:
            boites.add((math.floor(pos[0] / BOITE_ZONES), math.floor(pos[1] / BOITE_ZONES)))
    polys = []
    for bx, by in sorted(boites):
        debut = 0
        while True:
            lon0, lat0 = bx * BOITE_ZONES, by * BOITE_ZONES
            url = aj.roads.WFS_URL + "?" + urlencode({
                "SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:zone_d_habitation",
                "OUTPUTFORMAT": "application/json", "SRSNAME": "EPSG:4326", "COUNT": ZONES_PAR_PAGE, "STARTINDEX": debut,
                "SORTBY": "cleabs", "BBOX": f"{lat0},{lon0},{lat0 + BOITE_ZONES},{lon0 + BOITE_ZONES},urn:ogc:def:crs:EPSG::4326"})
            data = wfs_json(geo, url, cache)
            if data is None:
                print(f"BD TOPO injoignable pour la boîte {lon0:.2f},{lat0:.2f} : zones d'habitation manquantes", file=sys.stderr)
                break
            polys += polygones_de(data)
            if len(data.get("features") or []) < ZONES_PAR_PAGE:
                break
            debut += ZONES_PAR_PAGE
    return polys


def croisements_de_sequence(items, geo, pas, plafond, cache):
    """Croisements en zone urbaine d'une séquence : (nombre de photos urbaines, [(indice du centre, indices du groupe)] trouvés,
    ceux gardés après répartition sur la séquence). Une photo urbaine sur `pas` passe `junction_reason` (tronçons BD TOPO par maille)."""
    polys = zones_habitation(items, geo, cache)
    urbaines = [i for i, f in enumerate(items) if calage._lonlat(f) and en_zone(*calage._lonlat(f), polys)]
    mailles, positifs = {}, []
    for i in urbaines[::pas]:
        lon, lat = calage._lonlat(items[i])
        cellule = aj.roads._cell(lon, lat)
        if cellule not in mailles:
            data = wfs_json(geo, aj.roads.wfs_url(cellule), cache)
            mailles[cellule] = aj.roads.parse_sections(data) if data is not None else None
        if mailles[cellule] is not None and calage.junction_reason(mailles[cellule], lon, lat):
            positifs.append(i)
    trouves = grouper_croisements(positifs, 2 * pas)
    return len(urbaines), trouves, repartir(trouves, plafond)


def sequences_du_jour(fiches, jour, producteur):
    """Séquences rattachées aux fiches (à clé `sequences`) du jour : [(identifiant de séquence, fiche)]."""
    return [(cid, fiche) for fiche in fiches if fiche["producer"] == producteur and fiche["first"] == jour
            for cid in fiche.get("sequences") or []]


class Sequences:
    """Listes de photos des séquences d'une journée, lues dans les caches de listes (`--items-cache`) avant le réseau."""

    def __init__(self, api, producteur, caches, cache):
        self.api, self.producteur, self.caches, self.cache = api, producteur, caches, cache
        self.collections = None
        self.listes = {}

    def liste(self, cid):
        if cid not in self.listes:
            for dossier in [*self.caches, self.cache]:
                chemin = Path(dossier) / f"items-{cid}.json"
                if chemin.exists():
                    self.listes[cid] = json.loads(chemin.read_text(encoding="utf-8"))
                    break
            else:
                self.listes[cid] = aj.cached_items(self.api, cid, self.cache)
        return self.listes[cid]

    def trouver(self, jour, uuid):
        """(collection, liste, indice) de la photo `uuid` de la journée `jour`, ou None."""
        if self.collections is None:
            self.collections = calage.list_producer_collections(self.producteur, self.api)
        for col in self.collections.get(jour) or []:
            liste = self.liste(col["id"])
            for i, f in enumerate(liste):
                if f["id"] == uuid:
                    return col["id"], liste, i
        return None


_ACCELERATIONS = {}


def _accelerations(sequences, cid):
    """Accélérations (g) des photos de la séquence `cid` : {id: (a_long, a_lat)}, calculées une fois par séquence."""
    if cid not in _ACCELERATIONS:
        _ACCELERATIONS[cid] = aj.photo_accelerations(sequences.liste(cid))
    return _ACCELERATIONS[cid]


def zone_lidar(feat, geo):
    """Pentes LiDAR HD (pente en long, dévers) sous la photo, ou None (comme `calage-campagne.py`, mode `--photos`)."""
    cap, pos = metadata.item_heading(feat), calage._lonlat(feat)
    if cap is None or pos is None:
        return None
    pts = calibration.lidar_points(pos[0], pos[1], cap, calibration.LIDAR_GRID)
    grille = precision._ground(calage._fetch_json_geo(geo, precision.lidar_url(pts, precision.LIDAR_RESOURCE)))
    return calibration.lidar_slopes(grille, calibration.LIDAR_GRID) if grille else None


def ligne_de_base(feat, croisement, jour, fiche):
    """Début de ligne de `controle.jsonl` : photo, croisement, fiche comparée."""
    return {"jour": jour, "croisement": croisement, "uuid": feat["id"], "sequence": feat.get("collection"),
            "fiche": fiche["id"], "vehicule": fiche.get("outline") or fiche["id"],
            "fiche_pitch": web_profils.pitch_of(fiche)[0], "fiche_roll": float(fiche.get("roll") or 0.0),
            "cap": metadata.item_heading(feat)}


def analyser_photo(feat, croisement, jour, fiche, args, geo, sequences=None):
    """Ligne de `controle.jsonl` d'une photo. Avec `sequences` : accélérations de la photo (`aj.photo_accelerations` sur toute sa séquence) ;
    les termes dynamiques `--kp` et `--kr` (°/g, défaut 0) en sont retirés photo par photo."""
    ligne = ligne_de_base(feat, croisement, jour, fiche)
    a_long = a_lat = None
    if sequences is not None and feat.get("collection"):
        accelerations = _accelerations(sequences, feat["collection"])
        a_long, a_lat = accelerations.get(feat["id"], (0.0, 0.0))
        ligne.update({"a_long": round(a_long, 4), "a_lat": round(a_lat, 4)})
    dyn_pitch, dyn_roll = (args.kp or 0.0) * (a_long or 0.0), (args.kr or 0.0) * (a_lat or 0.0)
    ligne.update({"d_pitch_dyn": round(dyn_pitch, 3), "d_roll_dyn": round(dyn_roll, 3)})
    pentes = zone_lidar(feat, geo)
    if not pentes:
        return {**ligne, "refus": "LiDAR HD absent"}
    ligne.update({"pente": round(pentes[0], 3), "deversement": round(pentes[1], 3)})
    est, raison = estimer(feat, args.cache)
    if raison:
        return {**ligne, "refus": raison}
    vp, vr = calibration.tilt_components(est["up"], ligne["cap"])
    d_pitch, d_roll = ecarts(vp, vr, pentes[0], pentes[1], ligne["fiche_pitch"], ligne["fiche_roll"], args.part_devers, dyn_pitch, dyn_roll)
    return {**ligne, "vp": round(vp, 3), "vr": round(vr, 3), "sigma_pitch": est.get("sigma_pitch"), "sigma_roll": est.get("sigma_roll"),
            "edges": est.get("edges"), "d_pitch": round(d_pitch, 3), "d_roll": round(d_roll, 3)}


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Contrôle des fiches de calage (tangage, roulis) par les verticales des photos prises aux croisements.")
    p.add_argument("--source", choices=("sequence", "journal"), default="sequence",
                   help="Croisements : cherchés en zone urbaine sur toute la séquence (défaut) ou lus dans les journaux de l'ajustement des fenêtres")
    p.add_argument("--journal", action="append", help="Source journal : journal d'une passe de tools/ajustement_fenetre.py (répétable)")
    p.add_argument("--day", action="append", help="Journée à garder, AAAA-MM-JJ (répétable ; obligatoire avec la source séquence)")
    p.add_argument("--fiches", default=str(ROOT / web_profils.PROFILES_FILE), help="Fiches de calage (défaut : donnees/profils-campagnes.json)")
    p.add_argument("--voisines", type=int, default=2, help="Photos voisines de part et d'autre du croisement (défaut : 2)")
    p.add_argument("--pas", type=int, default=5, help="Source séquence : une photo urbaine sur PAS testée pour le croisement (défaut : 5)")
    p.add_argument("--max-croisements", type=int, default=30, help="Source séquence : croisements gardés au plus par journée, répartis sur la séquence (défaut : 30)")
    p.add_argument("--rayon-batiments", type=float, default=30.0, help="Source séquence : rayon (m) autour du croisement où l'on compte les bâtiments (défaut : 30)")
    p.add_argument("--min-batiments", type=int, default=8, help="Source séquence : bâtiments au moins de chaque côté de la route pour garder le croisement (défaut : 8)")
    p.add_argument("--max-photos", type=int, default=None, help="Photos essayées au plus par journée (défaut : 40 avec la source journal, sans limite avec la source séquence)")
    p.add_argument("--motif", default="croisement", help="Source journal : raison d'écart cherchée (défaut : croisement)")
    p.add_argument("--kp", type=float, default=0.0, help="Termes dynamiques retirés : tangage par g d'accélération en long (°/g, défaut 0 ; mesuré +3,1)")
    p.add_argument("--kr", type=float, default=0.0, help="Termes dynamiques retirés : roulis par g d'accélération latérale (°/g, défaut 0 ; mesuré -4)")
    p.add_argument("--part-devers", type=float, default=calibration.LIDAR_ROLL_SHARE, help="Part du dévers prise en roulis (défaut : celle du cœur, 1,0)")
    p.add_argument("--producer", default=web_profils.FLEET_PRODUCER, help="UUID producteur Panoramax (défaut : CD21)")
    p.add_argument("--api", default=calage.DEFAULT_API)
    p.add_argument("--items-cache", action="append", help=f"Dossier de listes de photos lu avant le réseau (défaut : {ITEMS_DEFAUT})")
    p.add_argument("--out", default=str(CACHE_DEFAUT / "sortie"), help="Dossier de sortie (controle.jsonl, controle.md)")
    p.add_argument("--cache", default=str(CACHE_DEFAUT), help="Dossier du cache (bandes recadrées, listes de photos manquantes)")
    p.add_argument("--etude-densite", action="store_true", help="Étude : succès des verticales selon la densité de bâtiments (densite.jsonl, densite.md), photos quelconques")
    p.add_argument("--photos-par-jour", type=int, default=100, help="Étude de densité : photos par journée, un tiers hors zone d'habitation (défaut : 100)")
    p.add_argument("--graine", type=int, default=1012, help="Étude de densité : graine du tirage (défaut : 1012)")
    args = p.parse_args(argv)
    if args.source == "journal" and not args.journal:
        p.error("la source journal demande au moins un --journal")
    if args.source == "sequence" and not args.day:
        p.error("la source séquence demande au moins un --day")
    if args.max_photos is None and args.source == "journal":
        args.max_photos = 40
    return args


def _croisements_journal(args, sequences, jour, fenetres):
    """[(indice du centre, photos du croisement, séquence, liste)] d'une journée, d'après les fenêtres écartées des journaux."""
    sortie = []
    for _, uuid, _ in (f for f in fenetres if f[0] == jour):
        trouve = sequences.trouver(jour, uuid)
        if not trouve:
            print(f"{jour} : photo {uuid} introuvable dans les séquences du jour", file=sys.stderr)
            continue
        cid, liste, indice = trouve
        centre, photos = photos_de_fenetre(liste, indice, args.voisines)
        if photos:
            sortie.append((centre, photos, cid, None))
    return sortie, {}


centres_batiments = aj.roads.building_centers  # noms français des anciens appels ; le code est dans le cœur
compter_gauche_droite = aj.roads.count_sides
url_batiments = aj.roads.buildings_url


def batiments_du_croisement(feat, rayon, geo, cache):
    """(gauche, droite) autour de la photo `feat`, ou None si le service ne répond pas ou si le cap est inconnu."""
    pos, cap = calage._lonlat(feat), metadata.item_heading(feat)
    if pos is None or cap is None:
        return None
    data = wfs_json(geo, url_batiments(pos[0], pos[1], rayon), cache)
    return None if data is None else compter_gauche_droite(centres_batiments(data), pos[0], pos[1], cap, rayon)


def raison_batiments(comptes_gd, minimum):
    """None si le croisement est assez bâti (au moins `minimum` de chaque côté), sinon la raison."""
    if comptes_gd is None:
        return "bâtiments inconnus (BD TOPO injoignable)"
    if min(comptes_gd) < minimum:
        return f"trop peu de bâtiments ({comptes_gd[0]}, {comptes_gd[1]})"
    return None


def _croisements_sequence(args, sequences, jour, fiches, geo):
    """Comme `_croisements_journal`, par la source séquence ; rend aussi les comptes {urbaines, trouves, gardes} de la journée."""
    candidats, comptes = [], {"urbaines": 0, "trouves": 0, "batis": 0, "gardes": 0}
    for cid, _ in sequences_du_jour(fiches, jour, args.producer):
        liste = sequences.liste(cid)
        urbaines, trouves, _ = croisements_de_sequence(liste, geo, args.pas, 0, args.cache)
        print(f"{jour} séquence {cid} : {len(liste)} photos, {urbaines} urbaines, {len(trouves)} croisements", file=sys.stderr)
        comptes["urbaines"] += urbaines
        comptes["trouves"] += len(trouves)
        candidats += [(cid, liste, centre) for centre, _ in trouves]
    # Filtre par bâtiments (seulement pour les croisements trouvés), avant la répartition du plafond.
    batis = []
    for cid, liste, centre in candidats:
        gd = batiments_du_croisement(liste[centre], args.rayon_batiments, geo, args.cache)
        raison = raison_batiments(gd, args.min_batiments)
        if raison:
            print(f"{jour} croisement {liste[centre]['id']} écarté : {raison}", file=sys.stderr)
        else:
            batis.append((liste[centre]["id"], voisines_de(liste, centre, args.voisines), cid, None))
    comptes["batis"] = len(batis)
    sortie = repartir(batis, args.max_croisements)  # plafond de la journée, réparti sur les croisements bâtis
    comptes["gardes"] = len(sortie)
    return sortie, comptes


# --- Étude de densité bâtie -----------------------------------------------------------------------------------------------------------

RAYONS_ETUDE = (20, 30, 40, 60)
CLASSES_MIN = ((0, 0, "0"), (1, 1, "1"), (2, 2, "2"), (3, 3, "3"), (4, 5, "4-5"), (6, 9, "6-9"), (10, 10 ** 6, "10+"))
SEUILS_MAX = 10


def classe_de(valeur):
    """Libellé de la classe de `CLASSES_MIN` qui contient `valeur`."""
    return next(nom for bas, haut, nom in CLASSES_MIN if bas <= valeur <= haut)


def taux_par_classe(lignes, rayon, cle):
    """Succès fiable par classe de `cle` ('min' ou 'total') au rayon donné : [(classe, photos, succès)] ; classes vides omises.
    Une ligne porte `comptes` {rayon: [gauche, droite]} et `succes` (booléen)."""
    classes = {nom: [0, 0] for _, _, nom in CLASSES_MIN}
    for x in lignes:
        g, d = x["comptes"][str(rayon)]
        c = classes[classe_de(min(g, d) if cle == "min" else g + d)]
        c[0] += 1
        c[1] += bool(x["succes"])
    return [(nom, n, ok) for nom, (n, ok) in classes.items() if n]


def grille_seuils(lignes, rayon):
    """Seuils (minimum par côté k = 1..SEUILS_MAX, puis total t en paliers) : [(nom, lancées, succès parmi elles)] en effectifs pondérés
    (poids `poids` de chaque ligne : l'échantillon est stratifié par densité, le poids rend la part de la population)."""
    total = sum(x.get("poids", 1.0) for x in lignes)
    succes = sum(x.get("poids", 1.0) for x in lignes if x["succes"])
    sortie = []
    regles = [(f"min(G,D) >= {k}", lambda g, d, k=k: min(g, d) >= k) for k in range(1, SEUILS_MAX + 1)]
    regles += [(f"G+D >= {t}", lambda g, d, t=t: g + d >= t) for t in (4, 6, 8, 10, 15, 20, 30)]
    for nom, regle in regles:
        gardees = [x for x in lignes if regle(*x["comptes"][str(rayon)])]
        lancees = sum(x.get("poids", 1.0) for x in gardees)
        ok = sum(x.get("poids", 1.0) for x in gardees if x["succes"])
        sortie.append({"seuil": nom, "part_lancee": lancees / total if total else 0.0, "precision": ok / lancees if lancees else None,
                       "rappel": ok / succes if succes else None, "photos": len(gardees)})
    return sortie


def rapport_densite_md(lignes, jours):
    """Texte de `densite.md` : taux de succès par classe puis grille de seuils, pour chaque rayon."""
    def pct(v):
        return "-" if v is None else f"{100 * v:.0f} %"
    sortie = [f"# Densité bâtie et succès des verticales (journées {', '.join(jours)})", "",
              (f"{len(lignes)} photos ; succès = verticales aux seuils stricts d'`autotilt.estimate`, non fragiles. "
              "Bâtiments BD TOPO comptés (centre à moins de R m) de chaque côté du cap. Les effectifs sont ceux de l'échantillon (stratifié) ; "
              "la grille des seuils est pondérée pour retrouver la part de la population."), ""]
    for zone, nom in ((None, "toutes"), (True, "zone d'habitation"), (False, "hors zone")):
        sous = [x for x in lignes if zone is None or x["en_zone"] == zone]
        if sous:
            sortie.append(f"- {nom} : {len(sous)} photos, {sum(bool(x['succes']) for x in sous)} succès")
    for rayon in RAYONS_ETUDE:
        sortie += ["", f"## Rayon {rayon} m", ""]
        for cle, titre in (("min", "min(gauche, droite)"), ("total", "total gauche + droite")):
            sortie += [f"Succès par classe de {titre} :", "", "| Classe | Photos | Succès | Taux |", "|---|---|---|---|"]
            sortie += [f"| {c} | {n} | {ok} | {pct(ok / n)} |" for c, n, ok in taux_par_classe(lignes, rayon, cle)]
            sortie.append("")
        sortie += ["Seuils (pondérés) :", "", "| Seuil | Photos | Part lancée | Précision | Rappel |", "|---|---|---|---|---|"]
        sortie += [f"| {g['seuil']} | {g['photos']} | {pct(g['part_lancee'])} | {pct(g['precision'])} | {pct(g['rappel'])} |"
                   for g in grille_seuils(lignes, rayon)]
    return "\n".join(sortie) + "\n"


def echantillon_stratifie(candidats, quota, hasard):
    """Choisit `quota` candidats [(photo, comptes_gd)] en tournant sur les classes de min(gauche, droite) à 40 m (densités variées) ;
    rend [(photo, comptes_gd, poids)] où poids = candidats de la classe / choisis de la classe."""
    classes = defaultdict(list)
    for c in candidats:
        classes[classe_de(min(c[1][str(40)]))].append(c)
    for liste in classes.values():
        hasard.shuffle(liste)
    pris = defaultdict(list)
    ordre = [nom for _, _, nom in CLASSES_MIN if nom in classes]
    total = 0
    while total < min(quota, len(candidats)):
        for nom in ordre:
            if len(pris[nom]) < len(classes[nom]) and total < quota:
                pris[nom].append(classes[nom][len(pris[nom])])
                total += 1
    return [(*c, len(classes[nom]) / len(pris[nom])) for nom in pris for c in pris[nom]]


def comptes_etude(feat, geo, cache):
    """{rayon: [gauche, droite]} de la photo pour les rayons de l'étude (une requête au plus grand rayon), ou None."""
    pos, cap = calage._lonlat(feat), metadata.item_heading(feat)
    if pos is None or cap is None:
        return None
    data = wfs_json(geo, url_batiments(pos[0], pos[1], max(RAYONS_ETUDE)), cache)
    if data is None:
        return None
    centres = centres_batiments(data)
    return {str(r): list(compter_gauche_droite(centres, pos[0], pos[1], cap, r)) for r in RAYONS_ETUDE}


def etude_densite(args, sequences, fiches, geo, jours):
    """Échantillon de photos (zone d'habitation et hors zone, densités variées) : une ligne par photo de `densite.jsonl`."""
    hasard = random.Random(args.graine)
    lignes = []
    for jour in jours:
        liste = []
        for cid, _ in sequences_du_jour(fiches, jour, args.producer):
            for f in sequences.liste(cid):
                f.setdefault("collection", cid)
                liste.append(f)
        polys = zones_habitation(liste, geo, args.cache)
        valides = [f for f in liste if calage._lonlat(f) and metadata.item_heading(f) is not None and f.get("assets")]
        groupes = {True: [f for f in valides if en_zone(*calage._lonlat(f), polys)], False: []}
        en_zone_ids = {f["id"] for f in groupes[True]}
        groupes[False] = [f for f in valides if f["id"] not in en_zone_ids]
        quotas = {True: args.photos_par_jour - args.photos_par_jour // 3, False: args.photos_par_jour // 3}
        for zone, quota in quotas.items():
            pool = groupes[zone][::3]  # une photo sur trois : photos distantes d'une dizaine de mètres au moins
            hasard.shuffle(pool)
            candidats = []
            for f in pool[:max(quota * 3, 1)]:
                gd = comptes_etude(f, geo, args.cache)
                if gd is not None:
                    candidats.append((f, gd))
            print(f"{jour} {'zone' if zone else 'hors zone'} : {len(candidats)} candidats", file=sys.stderr)
            for feat, gd, poids in echantillon_stratifie(candidats, quota, hasard):
                feat.setdefault("providers", [{"id": args.producer}])
                try:
                    est, raison = estimer(feat, args.cache)
                except aj.DisquePlein:
                    raise
                except Exception as exc:  # noqa: BLE001
                    est, raison = None, f"{type(exc).__name__} : {exc}"
                lignes.append({"jour": jour, "uuid": feat["id"], "sequence": feat.get("collection"), "en_zone": zone, "cap": metadata.item_heading(feat),
                               "comptes": gd, "poids": round(poids, 3), "succes": est is not None, "raison": raison,
                               "sigma": est.get("sigma") if est else None, "segments": est.get("count") if est else None})
                print(f"{jour} {feat['id']} : {'succès' if est else 'refus : ' + str(raison)} {gd['40']}", file=sys.stderr)
    return lignes


def main(argv=None):
    args = parse_args(argv)
    args.items_cache = args.items_cache or [str(ITEMS_DEFAUT)]
    aj.ensure_free_space(Path(args.cache).parent)
    fiches = web_profils.load_profiles(args.fiches)
    fenetres = []
    for journal in args.journal or []:
        fenetres += lire_journal(Path(journal).expanduser().read_text(encoding="utf-8"), args.motif)
    jours = sorted(set(args.day or {j for j, _, _ in fenetres}))
    if args.source == "journal" and not [f for f in fenetres if f[0] in jours]:
        print("Aucune fenêtre à contrôler dans ces journaux.", file=sys.stderr)
        return 1
    Path(args.out).mkdir(parents=True, exist_ok=True)
    geo = calage.GeoRateLimiter()  # 0,3 s entre deux requêtes Géoplateforme
    sequences = Sequences(args.api, args.producer, [Path(c).expanduser() for c in args.items_cache], args.cache)
    if args.etude_densite:
        lignes = etude_densite(args, sequences, fiches, geo, jours)
        Path(args.out, "densite.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lignes), encoding="utf-8")
        Path(args.out, "densite.md").write_text(rapport_densite_md(lignes, jours), encoding="utf-8")
        print(f"{len(lignes)} photo(s), résultats dans {args.out}", file=sys.stderr)
        return 0
    lignes, comptes_jours = [], {}
    for jour in jours:
        if args.source == "sequence":
            croisements, comptes_jours[jour] = _croisements_sequence(args, sequences, jour, fiches, geo)
        else:
            croisements, _ = _croisements_journal(args, sequences, jour, fenetres)
        essayees = 0
        for centre, photos, cid, _ in croisements:
            for feat in photos:
                if args.max_photos and essayees >= args.max_photos:
                    break
                feat.setdefault("collection", cid)
                feat.setdefault("providers", [{"id": args.producer}])
                fiche = web_profils.profile_of(feat, fiches)
                if fiche is None:
                    print(f"{jour} : aucune fiche pour {feat['id']}", file=sys.stderr)
                    continue
                essayees += 1
                try:
                    ligne = analyser_photo(feat, centre, jour, fiche, args, geo, sequences)
                except aj.DisquePlein:
                    raise
                except Exception as exc:  # noqa: BLE001
                    ligne = {**ligne_de_base(feat, centre, jour, fiche), "refus": f"{type(exc).__name__} : {exc}"}
                lignes.append(ligne)
                detail = f"d_pitch {ligne['d_pitch']:+.2f}°, d_roll {ligne['d_roll']:+.2f}°" if "d_pitch" in ligne else f"refusée : {ligne['refus']}"
                print(f"{jour} {feat['id']} : {detail}", file=sys.stderr)
    Path(args.out, "controle.jsonl").write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in lignes), encoding="utf-8")
    Path(args.out, "controle.md").write_text(rapport_md(agreger(lignes), args.motif if args.source == "journal" else "croisement en zone urbaine",
                                                        jours, comptes_jours, (args.kp, args.kr)), encoding="utf-8")
    print(f"{len(lignes)} photo(s) essayée(s), résultats dans {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
