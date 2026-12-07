<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Synthèse d'analyse — limites, choix techniques et pistes ouvertes

État actualisé en décembre 2026 (base **`v0.8.3`**), remplaçant les notes de novembre 2026 (`analyse-mesures.md`, `detection-bords-devers.md`, `limites-structurelles.md`, `pistes-couche-sig.md`, `pistes-partage.md`, `pistes-profil.md`).

---

## 1. Limites structurelles des mesures

Les gains de précision majeurs ne viennent plus de simples seuils, mais de la nature des données d'entrée et du modèle de reconstruction :

| Axe structurel | Principe | Gain attendu | Difficulté |
|---|---|---|---|
| **Attitude native** | Enregistrer roulis, tangage et cap (`PosePitchDegrees` / `PoseRollDegrees`, XMP GPano / EXIF) | Supprime l'essentiel de l'erreur d'inclinaison (actuellement 0,5–3°) | Moyenne (chaîne de prise de vue) |
| **GNSS RTK/PPK + IMU + synchro** | Position ±2–5 cm et horloge synchronisée au ms près | Supprime le décalage temporel (~14 cm à 50 km/h pour 10 ms) | Élevée (matériel) |
| **Ajustement en bloc / SfM** | Optimiser simultanément poses et points 3D via points homologues sur un tronçon | Réduit dérive GPS et biais de cap ; précision relative centimétrique sur 50–100 m | Élevée |
| **Intersection directe nuage LiDAR** | Projeter les photos sur le nuage LiDAR (ou MNS) plutôt que sur un MNT interpolé | Profondeur et altitude bien plus fidèles | Moyenne à élevée |
| **Plans libres & covariance** | Plans définis par 3 points triangulés (toitures, talus) et propagation par matrice de covariance complète | Dépasse le plan vertical unique et la somme quadratique simplifiée | Moyenne |

**Priorisation réaliste** : 1. Attitude enregistrée en métadonnées → 2. Bundle adjustment / SfM → 3. Intersection systématique avec le nuage LiDAR → 4. RTK + synchronisation.

---

## 2. Mesures et ergonomie : pistes ouvertes

Les fondations (triangulation par moindres carrés pondérés, vérification RTK par écart GPS − sol LiDAR, calage automatique par verticales avec repli sur le profil de campagne, recalage sur carte, verrouillage des points triangulés dès la validation avec bouton « Recalculer ») sont en place. Pistes encore ouvertes :

- **Score de confiance unifié** : indicateur synthétique à 3 niveaux (`Fiable` / `À vérifier` / `Fragile`, vert / orange / rouge) avec `raisons` explicites (info-bulle dans `src/resultats.js`, colonnes `confiance` et `confiance_raisons` dans les exports CSV/GeoJSON en conservant `confiance_inclinaison`, reprise dans `src/fiche-pdf.js`).
  - *Piste privilégiée* : séparer **précision** (`± σ`, déjà affichée) et **confiance** (crédibilité des hypothèses / biais non modélisés : `Calibration.confidence`, `fragile`, RTK `precision.known`, sol `LiDAR HD` vs `RGE ALTI` / pont, croisement/résidu des visées) — alternative : règle « maillon faible » incluant aussi `σ / valeur` et `dist_photo_m`.
  - *Périmètre* : couvrir les hauteurs (`self.tool.measures()`), les points triangulés / objets relevés (`self.points`) et les largeurs validées depuis la visionneuse (`add_nose_width`, où `inclinaison_confiance` et la source du sol sont aujourd'hui perdus à l'enregistrement), sans score de triangulation sur les longueurs/surfaces tracées sur carte.
- **Accrochage intelligent sur la carte** : aimantation sur les arêtes du cadastre ou de la BD TOPO lors du déplacement d'un point.
- **Lissage d'inclinaison sur la séquence** : combiner les photos voisines pour stabiliser les vues pauvres en verticales (en complément des profils de campagne).
- **Unification des 3 méthodes LiDAR HD d'inclinaison** (`calibration.lidar`, `py/web_terrain.py`, `py/web_pose.py`) :
  - *Constat* : 3 chemins divergents aujourd'hui — `calibration.lidar` (grille `3 × 1,6 m` 15 pts, `ROLL_SHARE = 1.0`, sans filtre `RGE ALTI` / `relief` dans `lidar_model` et `auto_tilt`, plancher `0,3°`), `py/web_terrain.py` (grille `5 × 3 m` 55 pts, `ROLL_SHARE = 1.0`, sans diagnostic `relief`, modèle parallèle `relay_models`), et `py/web_pose.py` rang 6 (grille `3 × 1,6 m` avec garde-fous complets + `ROLL_SHARE = 0.7` + profil statique).
  - *Architecture cible* : un seul capteur terrain dans `py/core/calibration.py` (grille `5 × 3 m` retenue selon banc, filtres unifiés `LiDAR HD` strict, `roads.deck_mask`, hors pont, `core/relief.py` sain) et un seul modèle hiérarchique (niveau A : offset appris sur la séquence avec estimateur robuste médiane/Huber, `sigma_pitch`/`sigma_roll` séparés à planchers réalistes, leave-one-out pour `tilt_confidence`, et `_find_refs` injecté dans `calibration.auto` pour supprimer `py/web_terrain.py` ; niveau B : profil de campagne `web_profils.py` en repli avec incertitudes en quadrature). Point physique à trancher : part du dévers `ROLL_SHARE` (`1.0` vs `0.7`) unifiée entre cœur, `web_pose.py` et `src/dessus.js`.
  - *Étapes* : 1. Banc chiffré multi-séquences (`tools/banc-inclinaison-lidar.py`, ~80 photos non fragiles, **fait**) → 2. Unification cœur `py/core/calibration.py` (`G5x16` `5 × 1,6 m`, `LIDAR_ROLL_SHARE = 0.7`, filtres `LiDAR HD` + `relief` + `not fragile`, fusion profil/séquence `lidar_prior`, planchers `0,4°`/`0,6°`, profil Clio 2026 recalibré dans `py/web_profils.py`, **fait**) → 3. Fusion `py/web_terrain.py` → 4. Alignement `py/web_pose.py`.

---

## 3. Profils en travers, profils en long et bords de route

### Décisions clés déjà intégrées (`0.7.10` – `0.8.2`)
- **Validation synthétique et terrain** : 8 cas types sur terrain synthétique (`tests/test_calculs.py`), banc de comparaison sur routes réelles (`tools/banc-bords.py`).
- **Détection des bords et talus** :
  - Seuils conservés : rupture à > 8 points sur 3 pas, marche ≥ 5 cm sur 0,5 m, talus ≥ 10 % et ≥ 1/3 de la pente max, hauteur min 0,5 m, arrêt de chute à +1 m.
  - Prise en compte du bombement et des bords progressifs (largeur type prudente en repli, coupure d'une pente lisse / paroi quasi verticale).
- **Graphique et ergonomie** :
  - Profils en travers et en long tracés en SVG sans exagération des hauteurs en travers (×2 fixe en long), étiquettes placées automatiquement sans chevauchement (`src/profil-etiquettes.js`), travers tracés sur la carte, export PNG et PDF vectoriel (`src/profil-export.js`).
  - Outil **« Largeur dans la visionneuse »** (`py/web_largeur.py`, `src/largeur.js`) posé sur le relief LiDAR HD avec vue du dessus (`src/dessus.js`).

---

## 4. Couche SIG et partage entre collègues

### Couche SIG : optimisations conditionnelles
La couche est déjà stockée dans IndexedDB (`0.7.10`), le sol LiDAR est mis en cache par sommet, et le parcours / filtre / édition d'attributs / import CSV sont en place. Les essais de charge (`tests/essai-charge.html`, ~5 000 objets) montrent que deux optimisations restent optionnelles si de très grosses couches sont utilisées au quotidien :

- **Index spatial des objets (`overlay_marks`)** : découpage en grille de 100 m dans `set_overlay` pour ne parcourir que les 9 cases autour de la caméra (gain ~15 ms Python sur 5 000 objets).
- **Étiquettes de la carte en couche `symbol` WebGL** : remplacer les repères HTML au-dessus du zoom 16 pour garder 60 images/s lors de déplacements continus (au prix de l'écart sur mesure aux voies `awayFromRoad`).

### Partage entre collègues : pistes ouvertes
L'import commun par glisser-déposer et détection de contenu, les noms de fichiers explicites (`exportName`), l'export CSV avec `lieu` et `lien_photo` (`v0.8.3`) et le dossier de travail (`web-measures/dossier`) sont en place. Restent pour une phase de déploiement multi-utilisateurs :

- **Nom de l'opérateur** : réglage local écrit dans une colonne `auteur` des mesures, du relevé et des statuts de vérification.
- **Fusion des vérifications d'une même couche** : appariement par `id` à l'import (« Fusionner » à côté de « Remplacer ») pour réunir le travail de deux collègues avec détection de conflits.
- **Reprise modifiable des mesures** dans le dossier de travail (actuellement reprises en lecture seule comme résultats précédents, car `App` devrait sérialiser/rejouer l'ensemble des visées et réglages).
- **Export GeoPackage multi-tables** (via `sql.js`) pour QGIS.

### Protection face à QGIS (GeoJSON / attributs)
Les recalages d'objets sont stockés au niveau du `Feature` (`recalages`) et doublés dans l'attribut masqué `wm_recalages` de `properties` à l'export/enregistrement, afin de survivre à un réenregistrement sous QGIS et d'être relus automatiquement à l'import (`Couche.read`). Seuls les formats sans champs texte longs (Shapefile tronquant à 254 caractères) nécessitent de passer par le GeoJSON ou GeoPackage pour garder des recalages volumineux.
