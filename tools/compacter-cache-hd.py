#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Compactage sans perte du cache HD de l'outil de calage (ticket #77).

Les panoramas HD entiers (12288×6144) du cache de `tools/ajustement_fenetre.py` pèsent lourd, alors que le calage n'en lit que
la bande utile (`band_rows`). Ce script recadre chaque `img-<UUID>-hd.jpg` avec `jpegtran -crop` (recadrage JPEG sans recompression,
les coefficients DCT sont recopiés) et écrit `img-<UUID>-bande-<r0>-<r1>-<H>.jpg`, que le chargeur « bande »
(`ajustement_fenetre._cropped_band`) relit à la place de l'HD entière.

Bande : rangées de tuiles entières (`band_tile_span`) avec la grille de la fiche STAC de la photo quand les `items-*.json` du cache la
donnent, sinon grille par défaut 16×8 déduite de l'image. Avec `--serree` : seulement `band_rows(H)`, arrondie vers l'extérieur à la
hauteur de MCU (16 en 4:2:0, 8 en 4:4:4).

Sécurité : l'original n'est jamais modifié ni supprimé (aucune option de suppression) ; le recadré est écrit dans un fichier temporaire
puis renommé ; il est ensuite comparé à l'original (niveaux de gris, lignes `band_rows(H)`) et supprimé s'il diffère. Les lignes de
bord de la bande peuvent différer d'un niveau (suréchantillonnage de la chrominance en 4:2:0) : ce n'est pas une erreur tant que
`band_rows(H)` est identique.

Usage :
    tools/compacter-cache-hd.py [--cache DOSSIER] [--jobs 4] [--limite N] [--uuid UUID] [--serree] [--verifier]
"""

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ajustement_fenetre as af

CACHE_DEFAUT = Path("~/.cache/web-measures/ajustement-fenetre").expanduser()
GRILLE_DEFAUT = (16, 8)  # colonnes, rangées de tuiles


def grilles_des_fiches(cache, uuids):
    """{UUID: grille} pour les photos de `uuids` trouvées dans les items-*.json du cache."""
    voulus, trouvees = set(uuids), {}
    for path in sorted(Path(cache).glob("items-*.json")):
        try:
            fiches = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for fiche in fiches:
            if fiche.get("id") in voulus and fiche["id"] not in trouvees:
                grille = af.tile_grid(fiche)
                if grille is not None:
                    trouvees[fiche["id"]] = grille
    return trouvees


def hauteur_mcu(image):
    """Hauteur de MCU d'un JPEG PIL (8 × facteur vertical de la luminance)."""
    return 8 * int(image.layer[0][2])


def bande_a_garder(uuid, largeur, hauteur, mcu, grille, serree):
    """(r0, r1, grille utilisée) de la bande à garder."""
    if serree:
        r0, r1 = af.band_rows(hauteur)
        r0 -= r0 % mcu
        r1 = min(hauteur - 1, -(-(r1 + 1) // mcu) * mcu - 1)
        return r0, r1, grille
    if grille is None:
        grille = {"cols": GRILLE_DEFAUT[0], "rows": GRILLE_DEFAUT[1], "tile_w": largeur // GRILLE_DEFAUT[0],
                  "tile_h": hauteur // GRILLE_DEFAUT[1]}
    span = af.band_tile_span(grille, hauteur)
    return span[0], span[1], grille


def recadre_existant(cache, uuid, hauteur):
    """Premier JPEG recadré du cache qui couvre `band_rows(hauteur)`, sinon None."""
    need = af.band_rows(hauteur)
    for path in sorted(Path(cache).glob(f"img-{uuid}-bande-*-*-*.jpg")):
        try:
            r0, r1, h = (int(v) for v in path.stem.rsplit("-bande-", 1)[1].split("-"))
        except ValueError:
            continue
        if h == hauteur and r0 <= need[0] and r1 >= need[1]:
            return path
    return None


def verifier(original, recadre, r0, hauteur):
    """(identique sur band_rows, écart maximal sur toute la bande recadrée) en niveaux de gris."""
    entiere = np.asarray(Image.open(original).convert("L"))
    bande = np.asarray(Image.open(recadre).convert("L"))
    if bande.shape[0] != entiere[r0:r0 + bande.shape[0]].shape[0] or bande.shape[1] != entiere.shape[1]:
        return False, -1
    need = af.band_rows(hauteur)
    ecart = int(np.abs(entiere[r0:r0 + bande.shape[0]].astype(int) - bande.astype(int)).max())
    return np.array_equal(entiere[need[0]:need[1] + 1], bande[need[0] - r0:need[1] - r0 + 1]), ecart


def traite(tache):
    """Traite une photo ; rend un dictionnaire de bilan."""
    cache, uuid, grille, serree, reverifier = tache
    original = Path(cache) / f"img-{uuid}-hd.jpg"
    res = {"uuid": uuid, "avant": original.stat().st_size, "apres": 0, "etat": "", "info": ""}
    with Image.open(original) as im:
        largeur, hauteur = im.size
        mcu = hauteur_mcu(im)
    existant = recadre_existant(cache, uuid, hauteur)
    if existant is not None:
        res["apres"] = existant.stat().st_size
        if not reverifier:
            res["etat"] = "saute"
            return res
        r0 = int(existant.stem.rsplit("-bande-", 1)[1].split("-")[0])
        ok, ecart = verifier(original, existant, r0, hauteur)
        res.update(etat="saute" if ok else "echec", info=f"revérifié, écart max {ecart}" + ("" if ok else " : band_rows DIFFÉRENT"))
        return res
    r0, r1, grille = bande_a_garder(uuid, largeur, hauteur, mcu, grille, serree)
    if r0 % mcu:
        res.update(etat="echec", info=f"r0 = {r0} n'est pas un multiple de la hauteur de MCU ({mcu})")
        return res
    nom = f"img-{uuid}-bande-{r0}-{r1}-{hauteur}.jpg"
    final = Path(cache) / nom
    tmp = final.with_name(f"{nom}.{os.getpid()}.tmp")
    try:
        af.ensure_free_space(original, original.stat().st_size)  # règle des 3 Go libres (le recadré fait moins que l'original)
        cmd = ["jpegtran", "-crop", f"{largeur}x{r1 - r0 + 1}+0+{r0}", "-copy", "none", "-optimize", "-outfile", str(tmp), str(original)]
        sortie = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if sortie.returncode != 0 or not tmp.exists():
            res.update(etat="echec", info=f"jpegtran : {sortie.stderr.strip()[:200]}")
            return res
        os.replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)  # seulement notre fichier temporaire
    ok, ecart = verifier(original, final, r0, hauteur)
    if not ok:
        final.unlink(missing_ok=True)  # le recadré fautif, jamais l'original
        res.update(etat="echec", info=f"recadré supprimé : band_rows différent (écart max {ecart})")
        return res
    res.update(etat="traite", apres=final.stat().st_size, info=f"lignes {r0}-{r1}/{hauteur}, MCU {mcu}, écart max {ecart}")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", type=Path, default=CACHE_DEFAUT, help="dossier du cache (défaut : %(default)s)")
    ap.add_argument("--jobs", type=int, default=4, help="processus en parallèle (défaut : 4)")
    ap.add_argument("--limite", type=int, help="ne traiter que N photos")
    ap.add_argument("--uuid", help="ne traiter que cette photo (UUID entier)")
    ap.add_argument("--serree", action="store_true", help="bande band_rows arrondie à la MCU au lieu des rangées de tuiles entières")
    ap.add_argument("--verifier", action="store_true", help="revérifier les recadrés existants")
    args = ap.parse_args()
    cache = args.cache.expanduser()
    uuids = sorted(p.name[4:-7] for p in cache.glob("img-*-hd.jpg"))
    if args.uuid:
        uuids = [u for u in uuids if u == args.uuid]
    if args.limite:
        uuids = uuids[:args.limite]
    if not uuids:
        print("Aucune image HD à traiter.")
        return 0
    grilles = {} if args.serree else grilles_des_fiches(cache, uuids)
    if not args.serree:
        print(f"Grille : fiche STAC pour {len(grilles)} photo(s), grille par défaut 16×8 pour {len(uuids) - len(grilles)}.")
    taches = [(str(cache), u, grilles.get(u), args.serree, args.verifier) for u in uuids]
    bilan = {"traite": 0, "saute": 0, "echec": 0}
    avant = apres = 0
    with concurrent.futures.ProcessPoolExecutor(max_workers=max(1, args.jobs)) as pool:
        for res in pool.map(traite, taches):
            bilan[res["etat"]] += 1
            if res["etat"] != "saute" or res["apres"]:
                avant += res["avant"]
                apres += res["apres"]
            if res["etat"] != "saute" or "revérifié" in res["info"]:
                print(f"{res['etat']:6} {res['uuid']} : {res['avant']} -> {res['apres']} octets ; {res['info']}", flush=True)
    print(f"Bilan : {bilan['traite']} traité(s), {bilan['saute']} sauté(s), {bilan['echec']} en échec ; "
          f"octets (photos recadrées ou déjà recadrées) {avant} -> {apres}"
          + (f" ({100 * apres / avant:.0f} %)" if avant else "") + ".")
    return 1 if bilan["echec"] else 0


if __name__ == "__main__":
    sys.exit(main())
