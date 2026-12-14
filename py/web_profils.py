# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
"""Profils de campagne datés (ticket #70, #77) : ce que l'on sait d'une campagne de prise de vue (producteur, véhicule, caméra, période)
pour poser la caméra : hauteur, roulis, tangage. Une table unique, CAMPAIGN_PROFILES, lue depuis donnees/profils-campagnes.json ;
le profil d'une photo est le premier dont le producteur figure dans ses fournisseurs (providers) et dont la période contient sa date de
prise de vue (profile_of). Rien à choisir : le profil s'applique tout seul, et la vue du dessus, le panneau de l'inclinaison et l'export disent lequel.

Champs d'une fiche :
- id, label : identifiant stable (colonne « profil » de l'export) et nom court affichable ;
- producer : identifiant du producteur (providers[*].id de la photo) ; vehicle, camera : textes ;
- first : premier jour inclus, end : jour de fin exclu (AAAA-MM-JJ, la date de prise de vue seule est comparée) ;
- sequences : (facultatif) liste d'UUIDs de séquences Panoramax (collection) ; si renseignée, la fiche prime sur les fiches
  datées pour ces séquences (permet de différencier plusieurs véhicules roulant le même jour sous un même producteur) ;
- height, height_sigma : hauteur de la caméra au-dessus du sol et son incertitude (m) ;
- roll, roll_sigma : défaut de roulis (degrés ajoutés au roulis tiré du dévers ; convention de l'application : positif = véhicule
  penché à droite, voir web_pose.roulis_vehicule_depuis_camera) et sa dispersion d'une photo à l'autre (degrés) ;
- pitch, pitch_sigma : défaut de tangage de la caméra par rapport à la route (degrés ; convention de la réglette de tangage de la vue du
  dessus : positif = caméra relevée vers l'avant) et son incertitude (degrés) ; None (tous deux) : inconnu, rien appliqué. Appliqué
  seulement faute de tangage lu (raccords, verticales, réglage à la main) : voir web_pose._pitch_default ;
- outline : contour du véhicule masqué dans la vue du dessus (clé de VEHICLE_OUTLINES, src/dessus-terrain.js ; KNOWN_OUTLINES) : un par véhicule, pas par hauteur (#76) ;
- method, provenance : comment les valeurs ont été obtenues, d'où elles viennent."""

import json
from pathlib import Path

FLEET_PRODUCER = "8f943f10-a781-4e03-a18c-de035be6f6f8"  # CD21 : imajbox sur Renault Clio 5 puis Renault Captur
PROFILES_FILE = "donnees/profils-campagnes.json"

KNOWN_OUTLINES = ("clio5-blanche", "captur-bleu", "captur-bicolore")  # clés de VEHICLE_OUTLINES (src/dessus-terrain.js), vérifié par un test

HEIGHT_SIGMA_DEFAULT = 0.04  # m : incertitude de la hauteur d'un véhicule sans profil à lire (producteur sans fiche)
ROLL_SIGMA_DEFAULT = 1.0  # degrés : dispersion du roulis d'une photo à l'autre sans profil (docs/BIRDEYE.md : ±1°)

REQUIRED = ("id", "label", "producer", "vehicle", "camera", "first", "end", "height", "height_sigma", "roll", "roll_sigma",
            "method", "provenance")  # pitch et pitch_sigma : facultatifs (None : tangage inconnu), mais ensemble


def load_profiles(path=None):
    """Charge les fiches de profils depuis donnees/profils-campagnes.json (ou `path`)."""
    target = Path(path) if path is not None else Path(__file__).resolve().parent.parent / PROFILES_FILE
    data = json.loads(target.read_text(encoding="utf-8"))
    items = data["profiles"] if isinstance(data, dict) else data
    return tuple(dict(item) for item in items)


CAMPAIGN_PROFILES = load_profiles()


def check_profiles(profiles):
    """Liste des problèmes de la table (textes) : champ manquant, première date non antérieure à la fin,
    sequences invalide ou en double, ou deux périodes sans sequences qui se chevauchent pour un même producteur.
    Vide si la table est valide."""
    problems, seen, seen_seqs = [], set(), {}
    for k, p in enumerate(profiles):
        name = p.get("id") or f"fiche {k + 1}"
        missing = [f for f in REQUIRED if p.get(f) in (None, "")]
        if missing:
            problems.append(f"{name} : champ manquant ({', '.join(missing)})")
        if p.get("id") in seen:
            problems.append(f"{name} : identifiant en double")
        seen.add(p.get("id"))
        if (p.get("pitch") is None) != (p.get("pitch_sigma") is None):
            problems.append(f"{name} : pitch et pitch_sigma vont ensemble (tous deux renseignés, ou tous deux None)")
        if p.get("outline") is not None and p["outline"] not in KNOWN_OUTLINES:
            problems.append(f"{name} : contour inconnu ({p['outline']}), attendu l'un de {', '.join(KNOWN_OUTLINES)}")
        if not missing and p["first"] >= p["end"]:
            problems.append(f"{name} : le premier jour ({p['first']}) n'est pas avant la fin ({p['end']})")
        seqs = p.get("sequences")
        if seqs is not None:
            if not isinstance(seqs, list) or not seqs or not all(isinstance(s, str) and s for s in seqs):
                problems.append(f"{name} : sequences doit être une liste non vide de chaînes")
            else:
                for s in seqs:
                    if s in seen_seqs:
                        problems.append(f"{name} et {seen_seqs[s]} : séquence en double ({s})")
                    else:
                        seen_seqs[s] = name
    for k, a in enumerate(profiles):
        if a.get("sequences"):
            continue
        for b in profiles[k + 1:]:
            if b.get("sequences"):
                continue
            if all(q.get(f) not in (None, "") for q in (a, b) for f in ("producer", "first", "end")) and a["producer"] == b["producer"] \
                    and a["first"] < b["end"] and b["first"] < a["end"]:
                problems.append(f"{a.get('id')} et {b.get('id')} : périodes qui se chevauchent")
    return problems


def _date_of(item):
    return str(((item or {}).get("properties") or {}).get("datetime") or "")[:10]


def providers_of(item):
    """Fournisseurs d'une fiche STAC (racine ou properties.providers)."""
    return (item or {}).get("providers") or ((item or {}).get("properties") or {}).get("providers") or []


def profile_of(item, profiles=CAMPAIGN_PROFILES):
    """Profil de campagne de la photo (fiche STAC) : d'abord une fiche listant explicitement sa séquence (`collection`),
    sinon la première fiche sans `sequences` dont le producteur est un fournisseur et dont la période `[first, end[`
    contient la date de prise de vue ; None sinon."""
    date = _date_of(item)
    seq = (item or {}).get("collection")
    producers = {p.get("id") for p in providers_of(item)}
    if seq:
        by_seq = next((p for p in profiles if p["producer"] in producers and seq in (p.get("sequences") or ())), None)
        if by_seq is not None:
            return by_seq
    return next((p for p in profiles if not p.get("sequences") and p["producer"] in producers and p["first"] <= date < p["end"]), None)


def producer_profiles(producer, profiles=CAMPAIGN_PROFILES):
    """Profils d'un producteur, dans l'ordre de la table."""
    return [p for p in profiles if p["producer"] == producer]


def pitch_of(profile):
    """(tangage par défaut, incertitude) en degrés du profil, convention de la réglette de tangage (positif : caméra relevée vers
    l'avant, relatif à la route) ; (0.0, None) sans profil ni tangage connu."""
    if not profile or profile.get("pitch") is None:
        return 0.0, None
    return float(profile["pitch"]), float(profile["pitch_sigma"])


def fleet_height_sigma(producer, profiles=CAMPAIGN_PROFILES):
    """Incertitude (m) de la hauteur d'un véhicule du producteur, hors campagne connue : la plus grande de ses profils, ou
    HEIGHT_SIGMA_DEFAULT."""
    return max((p["height_sigma"] for p in producer_profiles(producer, profiles)), default=HEIGHT_SIGMA_DEFAULT)


_PROBLEMS = check_profiles(CAMPAIGN_PROFILES)
if _PROBLEMS:
    raise ValueError("Table CAMPAIGN_PROFILES invalide (py/web_profils.py) : " + " ; ".join(_PROBLEMS))
