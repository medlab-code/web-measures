#!/usr/bin/env python3
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Cas de référence du décodage JPEG pour le cœur Rust (docs/COEUR-RUST.md, étape 2a).

Télécharge dans `~/.cache/web-measures/cas-rust/hd/` le JPEG HD entier (12 288 × 6 144) de 6 photos réelles, celles des
cas de `tools/cas-autotilt.py` (`~/.cache/web-measures/cas-rust/autotilt/photo-*.json`, dont la photo routière), sans
re-télécharger ce qui est déjà là. Pour chaque photo, écrit dans `~/.cache/web-measures/cas-rust/decodage/` :
- `<uuid>.f32` : la bande de Pillow (`decode_band` de `py/web_worker.py`), float32 petit-boutiste, ligne par ligne ;
- `<uuid>.json` : `row0`, `height`, `width`, `rows`, `azimuth` (cap réel de la fiche), `resultat` (celui de
  `web_tilt.estimate` sur cette bande), `temps_pillow` (s, meilleur de 3), `progressif`, `sous_echantillonnage`.
`rust/mesures-core/tests/decode_reference.rs` relit les JPEG et ces fichiers et compare le décodage Rust.

    tools/cas-decodage.py
Nécessite numpy et Pillow (paquets du système).
"""

import json
import shutil
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE / "py"))

import web_tilt
import web_worker
from core import autotilt, host

CACHE = Path.home() / ".cache" / "web-measures" / "cas-rust"
CAS_AUTOTILT = CACHE / "autotilt"
HD = CACHE / "hd"
SORTIE = CACHE / "decodage"
API = "https://panoramax.ign.fr/api"
MARGE_DISQUE_GO = 3  # règle de l'auteur : au moins 3 Go libres sur /home
ROUTIERE = "cd8cf3a0-6567-40f0-8805-94172a5dfc3c"
# Combien de photos réelles de chaque famille (préfixe `photo-<famille>-` des cas d'inclinaison), routière en plus.
FAMILLES = {"succes": 2, "succes-fragile": 1, "lache": 1, "echec": 1}


def choisir():
    """UUID des 6 photos : la routière, puis les premières de chaque famille dans `cas-rust/autotilt/`."""
    choisis = [ROUTIERE]
    for famille, nombre in FAMILLES.items():
        # `photo-succes-` ne doit pas prendre `photo-succes-fragile-` : l'UUID suit directement la famille.
        trouves = [p.stem[len(f"photo-{famille}-"):] for p in sorted(CAS_AUTOTILT.glob(f"photo-{famille}-*.json"))]
        trouves = [u for u in trouves if len(u) == 36]
        choisis += trouves[:nombre]
    return choisis


def telecharger(url):
    req = urllib.request.Request(url, headers={"User-Agent": "web-measures-cas-decodage/1.0"})
    with urllib.request.urlopen(req, timeout=120) as rep:
        return rep.read()


def fiche(uuid):
    return json.loads(telecharger(f"{API}/search?ids={uuid}"))["features"][0]


def nature_jpeg(data):
    """(progressif, sous-échantillonnage de chrominance) lus dans le marqueur SOF du JPEG."""
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marqueur = data[i + 1]
        if marqueur in (0xC0, 0xC1, 0xC2):
            n = data[i + 9]
            facteurs = [(data[i + 11 + 3 * k] >> 4, data[i + 11 + 3 * k] & 15) for k in range(n)]
            if n == 3:
                (h, v), (hc, vc) = facteurs[0], facteurs[1]
                sous = {(1, 1): "4:4:4", (2, 1): "4:2:2", (2, 2): "4:2:0", (1, 2): "4:4:0", (4, 1): "4:1:1"}
                nom = sous.get((h // hc, v // vc), f"{h}x{v}/{hc}x{vc}")
            else:
                nom = f"{n} composante(s)"
            return marqueur == 0xC2, nom
        if marqueur in (0xD8, 0x01) or 0xD0 <= marqueur <= 0xD7:
            i += 2
        else:
            i += 2 + (data[i + 2] << 8 | data[i + 3])
    return None, "inconnu"


def traiter(uuid):
    chemin = HD / f"{uuid}.jpg"
    infos = fiche(uuid)
    azimut = float(infos["properties"].get("view:azimuth") or 0.0)
    if not chemin.exists():
        print(f"{uuid} : téléchargement")
        chemin.write_bytes(telecharger(infos["assets"]["hd"]["href"]))
    donnees = chemin.read_bytes()
    progressif, sous = nature_jpeg(donnees)
    meilleur = float("inf")
    for _ in range(3):
        debut = time.perf_counter()
        lu = web_worker.decode_band(donnees, autotilt.WIDTH, autotilt.ELEV_MIN, autotilt.ELEV_MAX)
        meilleur = min(meilleur, time.perf_counter() - debut)
    bande, row0, h, w = lu
    bande = np.ascontiguousarray(bande, dtype="<f4")
    host.install(decode_band=lambda *_: (bande, row0, h, w))
    resultat = web_tilt.estimate(b"", azimut)
    (SORTIE / f"{uuid}.f32").write_bytes(bande.tobytes())
    contenu = {"nom": uuid, "row0": row0, "height": h, "width": w, "rows": bande.shape[0], "azimuth": azimut,
               "resultat": resultat, "temps_pillow": meilleur, "progressif": progressif,
               "sous_echantillonnage": sous}
    (SORTIE / f"{uuid}.json").write_text(json.dumps(contenu), encoding="utf-8")
    print(f"{uuid} : {w}x{h}, progressif={progressif}, {sous}, Pillow {meilleur:.3f} s, "
          f"{'échec : ' + resultat['reason'] if 'reason' in resultat else 'succès'}")


def main():
    libre = shutil.disk_usage(Path.home()).free / 1e9
    if libre < MARGE_DISQUE_GO + 0.5:
        sys.exit(f"Seulement {libre:.1f} Go libres sur /home : arrêt (au moins {MARGE_DISQUE_GO} Go exigés).")
    if not CAS_AUTOTILT.exists():
        sys.exit(f"{CAS_AUTOTILT} absent : lancer d'abord tools/cas-autotilt.py")
    HD.mkdir(parents=True, exist_ok=True)
    SORTIE.mkdir(parents=True, exist_ok=True)
    for uuid in choisir():
        traiter(uuid)
    print(f"Cas écrits dans {SORTIE} (JPEG dans {HD})")


if __name__ == "__main__":
    main()
