#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Cas de référence de l'inclinaison automatique pour le cœur Rust (docs/COEUR-RUST.md, étape 2b).

Pour chaque cas, écrit dans `~/.cache/web-measures/cas-rust/autotilt/` :
- `<nom>.f32` : la bande décodée (gris, float32 petit-boutiste, ligne par ligne), telle que la rend `decode_band` ;
- `<nom>.json` : `row0`, `height`, `width`, `rows`, `azimuth`, `resultat` (celui de `py/web_tilt.py` `estimate`, à bande
  égale) et `pairs` (liste des segments de `autotilt.segments`, étape intermédiaire : [[cap bas, élév. bas], [cap haut,
  élév. haut]]).
`rust/mesures-core/tests/autotilt_reference.rs` relit ces fichiers et compare le calcul Rust.

Cas : (a) les scènes synthétiques de `tests/coeur/test_autotilt.py` (reproduites ici) ; (b) des bandes de photos HD
réelles tirées du cache de `tools/controle-verticales.py` (`~/.cache/web-measures/controle-verticales/`, JPEG recadrés
sans perte, décodés comme `decode_band`), choisies pour couvrir succès, photo fragile, verticales « lâches » et échecs ;
(c) la photo routière `cd8cf3a0-6567-40f0-8805-94172a5dfc3c`, téléchargée par l'API Panoramax (HD ≈ 9 Mo) et décodée
par `decode_band` de `py/web_worker.py`. Les caps des photos du cache ne sont pas connus (le cache ne garde pas les
fiches) : un cap fictif, fixe pour chaque photo, sert d'azimut ; seule compte l'égalité des entrées Python et Rust.

    tools/cas-autotilt.py             # écrit les cas
    tools/cas-autotilt.py --temps     # chronomètre web_tilt.estimate à bande égale sur la photo routière
Nécessite numpy et Pillow (paquets du système).
"""

import argparse
import io
import json
import math
import re
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np
from PIL import Image

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "py"))

import web_tilt
import web_worker
from core import autotilt, calibration, host

CACHE = Path.home() / ".cache" / "web-measures"
SORTIE = CACHE / "cas-rust" / "autotilt"
BANDES = CACHE / "controle-verticales"
ROUTIERE = "cd8cf3a0-6567-40f0-8805-94172a5dfc3c"
API = "https://panoramax.ign.fr/api"
W, H = 2048, 1024  # image entière des scènes synthétiques
MARGE_DISQUE_GO = 3  # règle de l'auteur : au moins 3 Go libres sur /home


# --- (a) scènes synthétiques de tests/coeur/test_autotilt.py -----------------------------------------------------------

def vue(up, yaw, elev):
    """Direction vue par la caméra inclinée d'une direction vraie (`seen` de tests/coeur/test_calibration.py)."""
    v = calibration.vector(yaw, elev)
    k = (-up[1], up[0], 0.0)
    s = math.hypot(k[0], k[1])
    if s < 1e-12:
        return yaw % 360, elev
    k, c = (k[0] / s, k[1] / s, 0.0), up[2]
    kxv, kv = calibration._cross(k, v), calibration._dot(k, v)
    return calibration.angles(tuple(v[i] * c + kxv[i] * s + k[i] * kv * (1 - c) for i in range(3)))


def bande_synthetique(up, azimuts, width=W, height=H):
    """`band_image` du test : bande ELEV_MIN..ELEV_MAX d'une caméra de verticale vraie `up`, avec à chaque azimut un
    pan de mur clair de 3° de large. Rend (bande, première ligne)."""
    row0 = int((90 - autotilt.ELEV_MAX) / 180 * height)
    row1 = int((90 - autotilt.ELEV_MIN) / 180 * height)
    rows = np.arange(row0, row1)
    img = np.full((len(rows), width), 90.0, np.float32)
    xs = np.arange(width)[None, :]

    def arete(a):
        pts = [vue(up, a, e) for e in np.linspace(-5.0, 60.0, 40)]
        px = np.array([((yaw + 180) % 360) / 360 * width - 0.5 for yaw, _ in pts])
        py = np.array([(90 - elev) / 180 * height - 0.5 for _, elev in pts])
        ordre = np.argsort(py)
        return np.interp(rows, py[ordre], px[ordre])[:, None]

    for a in azimuts:
        gauche, droite = arete(a), arete(a + 3.0)
        img += 70.0 * np.clip(xs - gauche + 0.5, 0, 1) * np.clip(droite + 0.5 - xs, 0, 1)
    return img, row0


def cas_synthetiques():
    """Liste de (nom, bande, row0, height, width, azimut) : les essais de tests/coeur/test_autotilt.py."""
    cas = []
    tout_autour = list(range(5, 360, 9))
    for nom, avant, droite in (("incline-2-m1", 2.0, -1.0), ("incline-m05-15", -0.5, 1.5), ("de-niveau", 0.0, 0.0),
                               ("incline-1-m05", 1.0, -0.5)):
        up = calibration.up_from_components(avant, droite, 0.0)
        bande, row0 = bande_synthetique(up, tout_autour)
        cas.append((f"synth-{nom}", bande, row0, H, W, 0.0))
    up = calibration.up_from_components(2.0, 0.0, 0.0)
    bande, row0 = bande_synthetique(up, tout_autour)
    cas.append(("synth-cap-90", bande, row0, H, W, 90.0))  # test_heading_added
    up = calibration.up_from_components(1.0, -0.5, 0.0)
    bande, row0 = bande_synthetique(up, range(0, 80, 6))
    cas.append(("synth-un-seul-cote", bande, row0, H, W, 0.0))  # test_quality_one_side
    bande, row0 = bande_synthetique(up, [100.0])
    cas.append(("synth-un-mur", bande, row0, H, W, 0.0))  # test_refused
    up = calibration.up_from_components(0.5, 0.5, 0.0)
    azimuts = [a + d for a in (0, 180) for d in range(-12, 12, 3)]
    bande, row0 = bande_synthetique(up, azimuts)
    cas.append(("synth-devant-derriere", bande, row0, H, W, 0.0))  # test_quality_axes
    cas.append(("synth-devant-derriere-cap-90", bande, row0, H, W, 90.0))
    return cas


# --- (b) bandes du cache de controle-verticales.py ----------------------------------------------------------------------

def bande_du_cache(chemin, largeur_travail=autotilt.WIDTH):
    """(bande, row0, height, width) d'un JPEG recadré sans perte du cache (`decoder_bande_recadree` de
    tools/controle-verticales.py : même chaîne que `decode_band` de py/web_worker.py), ou None."""
    _uuid, reste = re.fullmatch(r"bande-(.{36})-([\d-]+)\.jpg", chemin.name).groups()
    r0, _r1, hauteur, largeur = (int(v) for v in reste.split("-"))
    img = Image.open(io.BytesIO(chemin.read_bytes()))
    cw, ch = img.size
    w = min(largeur_travail, largeur)
    if cw > w:
        img.draft("L", (w, round(w * ch / cw)))
    img = img.convert("L")
    bh = round(ch * w / cw)
    if img.size != (w, bh):
        img = img.resize((w, bh), Image.Resampling.BILINEAR)
    h = round(w * hauteur / largeur)
    row0, row1 = int((90 - autotilt.ELEV_MAX) / 180 * h), int((90 - autotilt.ELEV_MIN) / 180 * h)
    decal = round(r0 * w / largeur)
    if row0 < decal or row1 - decal > bh:
        return None
    return np.asarray(img.crop((0, row0 - decal, w, row1 - decal)), dtype=np.float32), row0, h, w


def estimer(bande, row0, height, width, azimut):
    """`web_tilt.estimate` à bande égale : la bande donnée remplace le décodage JPEG."""
    host.install(decode_band=lambda *_: (bande, row0, height, width))
    return web_tilt.estimate(b"", azimut)


def famille(resultat):
    """Famille d'un résultat de web_tilt.estimate, pour varier les photos choisies."""
    if "reason" not in resultat:
        return "succes-fragile" if resultat["fragile"] else "succes"
    if resultat.get("loose"):
        return "lache"
    return "trop-forte" if "trop forte" in resultat["reason"] else "echec"


def azimut_fictif(uuid):
    """Cap fictif et fixe d'une photo du cache (les fiches ne sont pas gardées) : de 0 à 359,9 °."""
    return (int(uuid.replace("-", "")[:8], 16) % 3600) / 10.0


def cas_du_cache(voulus):
    """Parcourt le cache à pas régulier, classe chaque photo par famille et garde `voulus` = {famille: nombre}."""
    fichiers = sorted(BANDES.glob("bande-*.jpg"))
    if not fichiers:
        print(f"Cache {BANDES} absent : pas de cas de photos du cache.")
        return []
    pas = max(1, len(fichiers) // 150)
    choisis, comptes = [], dict.fromkeys(voulus, 0)
    for chemin in fichiers[::pas]:
        if all(comptes[f] >= n for f, n in voulus.items()):
            break
        lu = bande_du_cache(chemin)
        if lu is None:
            continue
        uuid = chemin.name[6:42]
        resultat = estimer(*lu, azimut_fictif(uuid))
        fam = famille(resultat)
        if comptes.get(fam, 0) < voulus.get(fam, 0):
            comptes[fam] += 1
            choisis.append((f"photo-{fam}-{uuid}", *lu, azimut_fictif(uuid)))
            print(f"  gardée : {uuid} ({fam})")
    print("  familles trouvées :", comptes)
    return choisis


# --- (c) photo routière -------------------------------------------------------------------------------------------------

def telecharger(url):
    req = urllib.request.Request(url, headers={"User-Agent": "web-measures-cas-autotilt/1.0"})
    with urllib.request.urlopen(req, timeout=90) as rep:
        return rep.read()


def cas_routiere():
    """(nom, bande, row0, height, width, azimut) de la photo routière, décodée par `decode_band` de web_worker."""
    fiche = json.loads(telecharger(f"{API}/search?ids={ROUTIERE}"))["features"][0]
    azimut = float(fiche["properties"].get("view:azimuth") or 0.0)
    donnees = telecharger(fiche["assets"]["hd"]["href"])
    bande, row0, h, w = web_worker.decode_band(donnees, autotilt.WIDTH, autotilt.ELEV_MIN, autotilt.ELEV_MAX)
    return f"photo-routiere-{ROUTIERE}", bande, row0, h, w, azimut


# --- sortie --------------------------------------------------------------------------------------------------------------

def ecrire(cas):
    nom, bande, row0, height, width, azimut = cas
    bande = np.ascontiguousarray(bande, dtype="<f4")
    paires = autotilt.segments(bande, row0, height, width, azimut)
    resultat = estimer(bande, row0, height, width, azimut)
    SORTIE.mkdir(parents=True, exist_ok=True)
    (SORTIE / f"{nom}.f32").write_bytes(bande.tobytes())
    contenu = {"nom": nom, "row0": row0, "height": height, "width": width, "rows": bande.shape[0], "azimuth": azimut,
               "resultat": resultat, "pairs": [[list(bas), list(haut)] for bas, haut in paires]}
    (SORTIE / f"{nom}.json").write_text(json.dumps(contenu), encoding="utf-8")
    resume = resultat if "reason" in resultat else {"count": resultat["count"], "sigma": round(resultat["sigma"], 4)}
    print(f"{nom} : {len(paires)} segments, {famille(resultat)} {resume}")


def temps():
    """Chronomètre web_tilt.estimate à bande égale sur la photo routière (3 essais, le meilleur compte)."""
    chemin = SORTIE / f"photo-routiere-{ROUTIERE}"
    contenu = json.loads(chemin.with_suffix(".json").read_text(encoding="utf-8"))
    bande = np.fromfile(chemin.with_suffix(".f32"), dtype="<f4").reshape(contenu["rows"], contenu["width"])
    args = (bande, contenu["row0"], contenu["height"], contenu["width"], contenu["azimuth"])
    meilleurs = {"segments": math.inf, "estimate complet": math.inf}
    for _ in range(3):
        debut = time.perf_counter()
        autotilt.segments(*args)
        meilleurs["segments"] = min(meilleurs["segments"], time.perf_counter() - debut)
        debut = time.perf_counter()
        estimer(*args)
        meilleurs["estimate complet"] = min(meilleurs["estimate complet"], time.perf_counter() - debut)
    for nom, secondes in meilleurs.items():
        print(f"Python (numpy {np.__version__}), bande égale, {nom} : {secondes:.3f} s")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--temps", action="store_true", help="chronomètre web_tilt.estimate sur la photo routière")
    parser.add_argument("--sans-reseau", action="store_true", help="ne télécharge pas la photo routière")
    options = parser.parse_args()
    if options.temps:
        temps()
        return
    libre = shutil.disk_usage(Path.home()).free / 1e9
    if libre < MARGE_DISQUE_GO + 0.5:
        sys.exit(f"Seulement {libre:.1f} Go libres sur /home : arrêt (au moins {MARGE_DISQUE_GO} Go exigés).")
    cas = cas_synthetiques()
    print("Photos du cache :")
    cas += cas_du_cache({"succes": 3, "succes-fragile": 2, "lache": 2, "echec": 2, "trop-forte": 1})
    if not options.sans_reseau:
        cas.append(cas_routiere())
    for un_cas in cas:
        ecrire(un_cas)
    print(f"{len(cas)} cas écrits dans {SORTIE}")


if __name__ == "__main__":
    main()
