<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Feuille de route

Date : 08/12/2026, mise à jour le 14/12/2026. Statut de chaque point : fait, en cours ou à faire.

## État au 14/12/2026

- Calage par campagne (#77), ajustement commun et hauteur par parallaxe : **clos**. L'outil de calage est fait et a
  produit des fiches par journée, mais leur résultat est inférieur au calcul par les raccords, qui reste la méthode de
  référence de la vue du dessus (point E tranché : la page ne passe pas à la fiche). Texte détaillé, constats et
  résultats : [analyses/CALAGE-HISTORIQUE.md](analyses/CALAGE-HISTORIQUE.md).
- Cœur Rust : étapes 0 à 3 fusionnées dans `dev` (5cce9a8) ; arrêté là, repris seulement pour une application de
  bureau (Qt, iced ou egui).
- Revue de code (14/12/2026) : **fait** (points 1 à 38 faits sur `dev`, voir section 7).

## 1. Outil de calage par campagne (#77)

**Fait** (11/12/2026) : `tools/calage-campagne.py`, `tools/ajustement_fenetre.py`, passe sur la campagne 2025 faite et
fiches par journée créées. Calcul par les
raccords gardé comme référence. Historique : [analyses/CALAGE-HISTORIQUE.md](analyses/CALAGE-HISTORIQUE.md).

## 2. Raccords : ajustement commun sur une fenêtre de photos

**Clos** (11/12/2026) : essayé, moins bon que les raccords photo par photo ; non porté dans la page. Proposition,
étapes et améliorations de méthode (A à G) : [analyses/CALAGE-HISTORIQUE.md](analyses/CALAGE-HISTORIQUE.md).

## 3. Hauteur par parallaxe

**Clos** (11/12/2026) ; hauteur par parallaxe dans les Workers faite (4a57805).

## 4. Précision RTK (#88)

**Fait** (028a6df, 25d6d54) : `VERIFIED_ACCURACY` à 0,10 m pour la position horizontale ; `VERIFIED_VERTICAL_ACCURACY` à 0,15 m pour l'altitude GPS (dérive verticale de ± 10 à 15 cm au fil d'une journée), utilisée pour la hauteur de chute sous un pont.

## 5. Carte détachée (#102)

**Fait** (d775b72, b806789) ; ticket fermé.

## 6. Cœur de calcul en Rust compilé en WebAssembly

**Arrêté** (11/12/2026, décision de l'auteur) : étapes 0 à 3 faites et fusionnées dans `dev` (5cce9a8 : inclinaison,
décodage et capture en Rust, Workers sans Pyodide) ; étape 4 (raccords en SIMD) écartée. Étapes 5 (retrait de
Pyodide de la page) et 6 (application de bureau) reprises seulement pour une application de bureau en Qt, iced ou
egui. Détail : `docs/COEUR-RUST.md`.

## 7. Revue de code — bugs, logique et optimisations

**Fait** (14/12/2026) : points 1 à 38 faits sur `dev` (`caf5cab..266214d`, 38 commits atomiques).

### Fait (1 à 25)

1. *Fait (caf5cab).* Boucle réseau infinie dans `Chutes._track_line` sur erreur Panoramax (`py/web_chutes.py`).
2. *Fait (48aae89).* Annulation des tâches Worker d'inclinaison (`Pose._run_tilt`) et jeton dans `TiltChecker.got_lidar` (`py/web_pose.py`, `py/core/autotilt.py`).
3. *Fait (19e68b1).* `TypeError` dans `Session._recompute_reference` si `uncertainty` vaut `None` (`py/core/session.py`).
4. *Fait (171b15b).* Restauration de `Measure.overrides` et `Measure.reference` sur clic refusé, `reject_last` ou `relocate` (`py/core/measures.py`).
5. *Fait (975fb23).* Invalidation de `Calibration._cameras`, garde `None` dans `pose()` et validation dans `load()` (`py/core/calibration.py`, `py/web_pose.py`, `py/web_largeur.py`).
6. *Fait (9d3d9c6).* Pool Workers désactivé à tort sur échec d'un seul slot et fuite de minuteurs (`src/calcul.js`).
7. *Fait (9976594).* Fuites mémoire WASM, pointeurs nuls et recyclage sur trap dans `laz-perf` (`src/worker-nuage.js`, `src/nuage.js`).
8. *Fait (d5b097f).* Préservation des sprites vectoriels (`planv` / `ofm`) dans `Carte.loadNames()` (`src/carte.js`).
9. *Fait (348505f).* Double attachement dans `attachViewer()` et courses `picture-loaded` (`src/visionneuse.js`).
10. *Fait (77f76b0).* Effacement de `#lieu` et du surlignage route/PR au changement et à la fermeture de photo (`src/choix.js`).
11. *Fait (0d880b3).* Hauteur déjà validée non rouverte après abandon d'une mesure en cours (`py/web_app.py`, `tests/test_calculs_parcours_hauteur.py`).
12. *Fait (e2abd3b).* Garde `None` dans `Pose._campaign_tilt` et déblocage du relais terrain sans cap dans `_find_refs` (`py/web_pose.py`, `tests/test_calculs_parcours_inclinaison.py`).
13. *Fait (bb29dac).* Découpe circulaire des grappes sur doublons d'azimut en Python et en Rust (`py/core/autotilt.py`, `rust/mesures-core/src/autotilt.rs`, `tests/coeur/test_autotilt.py`, `src/wasm/`).
14. *Fait (a91597c).* Conservation des zéros des valeurs entières dans `PhotoFilter.describe` (`py/core/filters.py`, `tests/coeur/test_filters.py`).
15. *Fait (1c8d8d9).* Gardes dans `render_view` contre une image vide, tronquée ou un champ invalide (`rust/mesures-core/src/capture.rs`, `src/wasm/`).
16. *Fait (9ab8fbc).* Perte de contexte WebGL, initialisation atomique et anisotropie bornée (`src/dessus-webgl.js`).
17. *Fait (6a944b0).* Courses `resume` / `prefetch` et limite des reprises `fetchImage` (`src/dessus.js`).
18. *Fait (c145b87).* Mise à jour atomique et garde `mainRaster` / `mainPrep` dans le Worker (`src/worker-dessus.js`).
19. *Fait (eb0491b).* Gardes `zoneRect`, `view`, `uncertainty`, `lateralOf` et parabole concave dans `parallax` (`src/dessus-terrain.js`, `src/dessus-cv.js`, `src/dessus.js`, `tests/test_modules_purs.mjs`).
20. *Fait (6ddfe4f).* Interpolation circulaire, gardes de glissement et changement de photo dans `Largeur` et `Redresse` (`src/largeur.js`, `src/redresse.js`, `src/app.js`).
21. *Fait (7bf6e01).* Synchronisation de `HauteurCurseur` sur tous les rafraîchissements et clôture de `turn` (`src/hauteur-curseur.js`, `src/app.js`).
22. *Fait (b5ff9bd).* Synchronisation de la carte détachée (`data-theme`, `profil-recalcul`, `freeCursors`, `Escape`, `cancelAnimationFrame`) (`src/choix.js`, `src/app.js`, `src/reglages.js`, `src/fiche.js`).
23. *Fait (4856d9e).* Instance Panoramax figée durant les requêtes et gardes `since` / `collection` (`src/panoramax-api.js`, `src/services.js`).
24. *Fait (c586481).* Jetons et verrous anti-courses asynchrones dans l'interface (`src/choix.js`, `src/mesure.js`, `src/favoris.js`, `src/objets.js`, `src/requeteur.js`, `src/app.js`, `src/reglages.js`, `src/releve.js`).
25. *Fait (0f69ac8).* `adminCache`, nettoyage complet de `curseursTravers`, grosses couches, réessai QR code et modales (`src/carte.js`, `src/couche.js`, `src/objets.js`, `src/pdf.js`, `src/app.js`, `src/fiche.js`, `tests/test_modules_purs.mjs`).

### Fait — Fautes de logique métier (26 à 32)

26. *Fait (1bc515c).* `releve_single` (`py/web_app.py`) : `heading_error` mis à `0°` au lieu de `triangulation.heading_error(s)` et `tilt()` appelé sans `hand=True`.
27. *Fait (17b3047).* `triangulation._result3d` (`py/core/triangulation.py`) : normalisation de `spread` 3D par l'écart-type latéral seul.
28. *Fait (dd6b0d5).* `autotilt.fit` (`py/core/autotilt.py`, `rust/mesures-core/src/autotilt.rs`, `src/wasm/`) : désynchronisation de `keep` après 8 itérations IRLS non convergées.
29. *Fait (38d8ba0).* `_bottom_under` (`py/web_chutes.py`) : pont entièrement sur large étendue d'eau classé `"sec"`.
30. *Fait (a53f225).* Caches d'erreurs réseau et métadonnées : caches sans `retry_at` (`py/web_largeur.py`, `py/web_app.py`), 404 en fin de séquence marqué `transient=True` (`py/web_app.py`), et `properties.providers` ignoré (`py/web_profils.py`, `py/web_pose.py`).
31. *Fait (76ce059).* Logique vue du dessus / CV / nuage (`src/dessus.js`, `src/dessus-cv.js`, `src/dessus-terrain.js`, `src/nuage.js`) : double lissage `wideTerrain`, repli `JOIN_SHIFT_ONLY` court-circuité, `deck()` avec `groundTilt = true` sans LiDAR, `lengthTo()` en mode `silent`, `diagnoseRelief()` affichant « 0 cm », séparateur fusionné à travers un trou et éviction LRU dans `Nuage.bridgeFall()`.
32. *Fait (8d2cee8).* Logique carte / profils / exports (`src/carte.js`, `src/profil.js`, `src/profil-long.js`, `src/lieu.js`, `src/requeteur.js`, `src/fiche-pdf.js`, `src/favoris.js`) : signe de `map.getBearing()` dans le cône de vue, croix caméra dans `Carte.capture()` malgré `cross = false`, `.legende-long` sur mention d'accotement, légende de dévers coupé, `yAt()` en débordement à droite, longueur sur polyligne bouclée, colonnes négatives dans `layoutTable()`, déduplication sensible à la casse dans `importFavorites()`.

### Fait — Optimisations (33 à 38)

33. *Fait (dffb333).* Pic mémoire WASM (−56 à −75 Mo) et décodage JPEG (`rust/mesures-core/src/decode.rs`, `src/wasm/`) : `decode_rgb` zéro-copie, `decode_band` sur la seule bande `row0..row1`.
34. *Fait (cff451d).* Capture HD sans tampon intermédiaire ni double compression JPEG (`rust/mesures-core/src/capture.rs`, `src/worker-calcul.js`, `src/calcul.js`, `src/fiche.js`, `src/wasm/`).
35. *Fait (7458e82).* Accélération `autotilt.rs` (`rust/mesures-core/src/autotilt.rs`, `src/wasm/`) : `copy_from_slice`, boucle sans `rem_euclid`, `break` dans `refine`, `select_nth_unstable_by`.
36. *Fait (ef4b356).* Python (`py/core/session.py`, `py/core/calibration.py`, `py/web_chutes.py`, `py/geoid.py`) : `_view_projector(hand=True)` dans `_vertical_line` / `height_cursor` (142× → 1×), cache `_solve_pose` par séquence, éviter les doubles requêtes RGE ALTI dans `Chutes._terrain`, décodage par tranches dans `geoid.py`.
37. *Fait (6010c12).* Vue du dessus WebGL / CV (`src/dessus-webgl.js`, `src/dessus-cv.js`, `src/dessus.js`, `src/worker-dessus.js`) : FBO réutilisable `1024×1024` et cache `blendBoth`, tampons réutilisés dans `measureShifts()`, `highPass(main)` calculé une seule fois, `bDenom` précalculé dans `blockShifts()`.
38. *Fait (266214d).* Interface (`src/profil-etiquettes.js`, `src/profil.js`, `src/reglages.js`, `src/visionneuse.js`, `src/app.js`, `src/traits.js`, `src/objets.js`) : `declutter()` borné, lissage `O(N)` dans `profil.js`, arrêt du `setInterval` 1 Hz sur `anisotropic`, tampon `Float32Array` dans `Traits.draw()`, `debounce` + cache colonnes dans `Objets`.
