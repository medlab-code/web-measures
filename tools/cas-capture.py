#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Cas de référence de la capture HD pour le cœur Rust (docs/COEUR-RUST.md, étape 2c).

Écrit dans `~/.cache/web-measures/cas-rust/capture/` :
- `src-<source>.rgb` : une source décodée en RVB 8 bits brut (ligne par ligne) ; les photos HD sont décodées par
  `_open` de `py/web_worker.py` (Pillow, réduction au décodage à 6144 de large), la source classique est synthétique
  (640 × 480, rapport 4:3, motif déterministe) ;
- `<cas>.json` : paramètres de `render_view` (azimut, cap, tangage, champ vertical, `photo_hfov`, `up`), source
  (nom, largeur, hauteur) et, pour les photos HD, le JPEG d'origine (`jpeg`) ;
- `<cas>.egal.rgb` : `render_view` à source égale, sortie `np.clip(...).astype(np.uint8)` en RVB 1920 × 1080 ;
- `<cas>.bout.rgb` : (photos HD) sortie de bout en bout de `capture` de `py/web_worker.py`, sans l'encodage JPEG.
Les photos HD sont celles de `tools/cas-decodage.py` (`~/.cache/web-measures/cas-rust/hd/`).
`rust/mesures-core/tests/capture_reference.rs` relit ces fichiers et compare le calcul Rust.

    tools/cas-capture.py          # écrit les cas
    tools/cas-capture.py --temps  # chronomètre Python (Pillow + numpy) sur une photo HD
Nécessite numpy et Pillow (paquets du système).
"""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np
from PIL import Image

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "py"))

import web_worker
from core import capture as calc

CACHE = Path.home() / ".cache" / "web-measures" / "cas-rust"
HD = CACHE / "hd"
SORTIE = CACHE / "capture"
MARGE_DISQUE_GO = 3  # règle de l'auteur : au moins 3 Go libres sur /home
PHOTOS_HD = {"hd-a": "cd8cf3a0-6567-40f0-8805-94172a5dfc3c", "hd-b": "02dce482-e979-46ab-afd0-7eb83fed13b1"}
UP_1 = [0.0175, -0.0087, None]  # ≈ 1,2 ° d'inclinaison (la 3e composante est complétée : vecteur unitaire)
UP_3 = [-0.0262, 0.0349, None]  # ≈ 3,3 °


def unitaire(up):
    """Complète la verticale vraie (est, nord, haut) en vecteur unitaire."""
    return [up[0], up[1], float(np.sqrt(1.0 - up[0] ** 2 - up[1] ** 2))]


# (nom, source, azimut, cap, tangage, champ vertical, up, photo_hfov)
CAS = [
    ("a-droit", "hd-a", 40.0, 40.0, 0.0, 60.0, None, None),
    ("a-cap-tangage-haut", "hd-a", 40.0, 130.0, 25.0, 50.0, None, None),
    ("a-tangage-bas", "hd-a", 40.0, 300.0, -30.0, 70.0, None, None),
    ("a-vfov-etroit", "hd-a", 40.0, 85.0, 5.0, 12.0, None, None),
    ("a-vfov-large", "hd-a", 40.0, 220.0, -10.0, 110.0, None, None),
    ("a-up-1", "hd-a", 40.0, 40.0, 0.0, 60.0, unitaire(UP_1), None),
    ("a-up-3-couture", "hd-a", 40.0, 200.0, 10.0, 60.0, unitaire(UP_3), None),
    ("a-couture-180", "hd-a", -170.0, 180.0, 0.0, 80.0, None, None),
    ("b-couture-m180", "hd-b", 175.0, -178.0, 15.0, 45.0, unitaire(UP_1), None),
    ("b-up-2-tangage-bas", "hd-b", 10.0, 95.0, -20.0, 65.0, unitaire([0.0349, 0.0, None]), None),
    ("b-zenith", "hd-b", 0.0, 0.0, 80.0, 70.0, None, None),
    ("c-classique-hfov", "classique", 10.0, 10.0, 0.0, 40.0, None, 60.0),
    ("c-classique-sans-hfov", "classique", 10.0, 15.0, 3.0, 45.0, None, None),
    ("c-classique-sort", "classique", 10.0, 50.0, -5.0, 50.0, None, 60.0),
    ("c-classique-up", "classique", 0.0, -5.0, 2.0, 35.0, unitaire(UP_1), 70.0),
    ("c-classique-derriere", "classique", 0.0, 180.0, 0.0, 40.0, None, 60.0),
]


def source_classique():
    """Photo classique synthétique 640 × 480 : dégradés, damier, disque, bruit déterministe."""
    h, w = 480, 640
    y, x = np.mgrid[0:h, 0:w]
    img = np.stack([x * 255 // (w - 1), y * 255 // (h - 1), (x + y) * 255 // (w + h - 2)], axis=-1).astype(np.float64)
    img[((x // 40 + y // 40) % 2) == 0] *= 0.6
    img[(x - 320) ** 2 + (y - 240) ** 2 < 90 ** 2] = (250, 220, 30)
    img += np.random.RandomState(7).randint(-6, 7, img.shape)
    return np.clip(img, 0, 255).astype(np.uint8)


def ecrire(nom, tableau):
    (SORTIE / nom).write_bytes(np.ascontiguousarray(tableau, dtype=np.uint8).tobytes())


def bout_en_bout(data, azimut, cap, tangage, vfov, hfov, up):
    """`capture` de py/web_worker.py sans l'encodage JPEG : (tableau RVB de sortie)."""
    img = web_worker._open(data, web_worker.CAPTURE_WIDTH).convert("RGB")
    is360 = img.size[0] >= 1.9 * img.size[1]
    sortie = calc.render_view(np.asarray(img), azimut, is360, cap, tangage, vfov, None if is360 else hfov, up=up)
    return np.clip(sortie, 0, 255).astype(np.uint8)


def temps():
    chemin = HD / f"{PHOTOS_HD['hd-a']}.jpg"
    data = chemin.read_bytes()
    meilleur = {"décodage": 1e9, "rendu": 1e9, "total": 1e9}
    for _ in range(3):
        debut = time.perf_counter()
        img = web_worker._open(data, web_worker.CAPTURE_WIDTH).convert("RGB")
        src = np.asarray(img)
        t1 = time.perf_counter()
        sortie = calc.render_view(src, 40.0, True, 40.0, 0.0, 60.0)
        np.clip(sortie, 0, 255).astype(np.uint8)
        t2 = time.perf_counter()
        for cle, v in (("décodage", t1 - debut), ("rendu", t2 - t1), ("total", t2 - debut)):
            meilleur[cle] = min(meilleur[cle], v)
    for cle, v in meilleur.items():
        print(f"Python (numpy {np.__version__}, Pillow {Image.__version__}), HD, {cle} : {v:.3f} s")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--temps", action="store_true", help="chronomètre Python sur une photo HD")
    options = parser.parse_args()
    if options.temps:
        temps()
        return
    libre = shutil.disk_usage(Path.home()).free / 1e9
    if libre < MARGE_DISQUE_GO + 0.5:
        sys.exit(f"Seulement {libre:.1f} Go libres sur /home : arrêt (au moins {MARGE_DISQUE_GO} Go exigés).")
    SORTIE.mkdir(parents=True, exist_ok=True)
    sources, jpegs = {}, {}
    for nom, uuid in PHOTOS_HD.items():
        chemin = HD / f"{uuid}.jpg"
        if not chemin.exists():
            sys.exit(f"{chemin} absent : lancer tools/cas-decodage.py")
        jpegs[nom] = chemin
        sources[nom] = np.asarray(web_worker._open(chemin.read_bytes(), web_worker.CAPTURE_WIDTH).convert("RGB"))
    sources["classique"] = source_classique()
    for nom, src in sources.items():
        ecrire(f"src-{nom}.rgb", src)
    for nom, source, azimut, cap, tangage, vfov, up, hfov in CAS:
        src = sources[source]
        is360 = source != "classique"
        sortie = calc.render_view(src, azimut, is360, cap, tangage, vfov, None if is360 else hfov, up=up)
        ecrire(f"{nom}.egal.rgb", np.clip(sortie, 0, 255).astype(np.uint8))
        meta = {"nom": nom, "source": source, "src_w": src.shape[1], "src_h": src.shape[0], "azimuth": azimut,
                "is360": is360, "heading": cap, "pitch": tangage, "vfov": vfov, "photo_hfov": hfov, "up": up}
        if source in jpegs:
            meta["jpeg"] = str(jpegs[source])
            data = jpegs[source].read_bytes()
            ecrire(f"{nom}.bout.rgb", bout_en_bout(data, azimut, cap, tangage, vfov, hfov, up))
        (SORTIE / f"{nom}.json").write_text(json.dumps(meta), encoding="utf-8")
        print(f"{nom} : écrit")
    print(f"{len(CAS)} cas écrits dans {SORTIE}")


if __name__ == "__main__":
    main()
