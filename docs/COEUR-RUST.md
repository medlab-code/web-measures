<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Cœur de calcul en Rust compilé en WebAssembly : feuille de route

Date : 11/12/2026. Branche `coeur-rust` (partie de `dev` à 3ee8bec). Statut de chaque étape : fait, en cours ou à
faire. Rien n'est codé à cette date.

**Arrêtée le 11/12/2026** (décision de l'auteur) après les étapes 0 à 3, fusionnées dans `dev` (5cce9a8) ; reprise
seulement pour une application de bureau en Qt, iced ou egui (étapes 5 et 6).

## Objet

Remplacer les calculs Python exécutés par Pyodide (`py/core/`, `py/web_*.py`, ≈ 11 300 lignes) par un cœur écrit en
Rust, compilé en WebAssembly pour le site et utilisable plus tard en natif (application de bureau).
L'interface ne change pas : le JavaScript appelle les mêmes fonctions (`app.results`, `app.birdeye_pose`,
`capture`…), les mesures donnent les mêmes résultats.

## Gains attendus (estimation de départ ; mesures à l'étape 1)

- **Démarrage** : Pyodide, numpy et Pillow représentent plusieurs mégaoctets téléchargés et environ 1,3 s de
  processeur pour la compilation au chargement. Un module WebAssembly du cœur ferait quelques centaines de kilooctets
  et se compilerait en quelques dizaines de millisecondes.
- **Calculs en Python pur** (session, chutes, triangulation, calage, ponts) : les boucles en Rust sont en général
  10 à 50 fois plus rapides que le Python interprété dans Pyodide.
- **Calculs déjà en numpy** (inclinaison automatique, capture) : gain plus faible, 2 à 5 fois, surtout par
  l'absence de copies et de conversions entre JavaScript et Python.
- **Mémoire** : plus d'interpréteur Python dans le Worker (plusieurs dizaines de mégaoctets).
- **Un cœur réutilisable en natif** pour une éventuelle application de bureau. Le plugin QGIS n'est pas concerné :
  abandonné pour la mesure, il ne sert plus qu'à la navigation (décision de l'auteur, 11/12/2026).

Ce qui ne change pas : le rendu WebGL, la vue du dessus en JavaScript (`src/dessus.js`, `src/dessus-cv.js`), la
carte, la visionneuse et les temps réseau (photos, tuiles, services).

## Principes

- **Migration progressive, module par module** : Pyodide reste tant que tout n'est pas porté. Pendant la
  transition, le Python du Worker appelle les fonctions Rust par l'interface de Pyodide avec JavaScript ; chaque
  module porté est retiré de `PY_FILES` dans le même changement.
- **Mêmes résultats que Python, prouvé par essai** : pour chaque module, des cas d'entrée et de sortie générés par le
  Python actuel (fichiers JSON sous `tests/coeur-rust/`) sont rejoués par `cargo test`, avec une tolérance écrite
  pour chaque grandeur (par exemple 1 mm pour une longueur, 0,01° pour un angle). Les essais de `tests/coeur/` et
  `tests/test_calculs_*.py` restent la référence jusqu'à la fin.
- **Un module à la fois, gelé pendant son portage** : un correctif de calcul fait pendant le portage d'un module se
  fait dans les deux langages, avec son essai, sinon les deux versions divergent.
- **Appels groupés** : un passage entre JavaScript et WebAssembly coûte peu, mais un appel par point ou par pixel
  annulerait le gain ; les fonctions reçoivent des tableaux entiers (`Float64Array`, `Uint8Array`).
- **Images décodées par le navigateur** : Pillow ne sert qu'à décoder des images (`py/web_worker.py`) ; le Worker
  les décodera par `createImageBitmap` et `OffscreenCanvas`, et le cœur recevra les pixels bruts.
- Règles du dépôt inchangées : français, en-tête SPDX dans chaque fichier (`.rs`, `Cargo.toml`), un seul essai à la
  fois, au moins 3 Go libres sur `/home`.

## Décisions de l'auteur

1. **Où compiler le WebAssembly** — tranché (11/12/2026) : A pour commencer. `AGENTS.md` dit « sans
   compilation » ; dans les deux cas, il faut compiler en local pour essayer (serveur local, pages d'essai), seul le
   site déployé change :
   - *A, retenue pour commencer* : compiler en local par `tools/wasm.sh` et garder le `.wasm` dans le dépôt
     (`src/wasm/`) ; lefthook refuse un commit dont le `.wasm` ne correspond plus aux sources Rust. Déploiement
     inchangé, site utilisable sans Rust (autre machine, Antigravity) ; en contrepartie, quelques centaines de
     kilooctets dans l'historique git à chaque changement du cœur.
   - *B* : compiler sur Cloudflare dans `tools/construire.sh`. L'image de Workers Builds (Ubuntu 24.04, 2 processeurs,
     8 Go, 20 min au plus) n'a pas Rust : chaque déploiement l'installerait (téléchargement depuis Internet, permis
     en pratique mais non documenté) et recompilerait tout, sans cache documenté, soit environ 3 à 5 min au lieu de
     quelques secondes. Le dépôt ne garde que les sources. À reconsidérer à l'étape 6.
2. **Plugin QGIS** — tranché (11/12/2026) : non concerné, il ne sert plus qu'à la navigation.
3. **Points d'arrêt** — tranché (11/12/2026) : après les étapes 1 et 3, selon le gain mesuré.

## Étapes

### 0. Outillage — fait (11/12/2026)

- Installer Rust par `rustup` dans `~/.cargo` (≈ 1,5 Go ; vérifier `df` avant), la cible `wasm32-unknown-unknown`,
  `wasm-bindgen-cli` (même version que la bibliothèque) et `wasm-opt` (paquet Fedora `binaryen`).
- Dossier `rust/` : espace de travail Cargo avec deux crates :
  - `mesures-core` : le cœur en Rust pur, sans dépendance au navigateur (testable par `cargo test`, réutilisable en
    natif) ;
  - `mesures-wasm` : les fonctions exportées vers JavaScript (`wasm-bindgen`).
- `tools/wasm.sh` : compilation, `wasm-opt -O3` (vitesse avant taille), copie dans `src/wasm/`. Intégration à `tools/essais.sh`
  (`rust` : `cargo test --release` et `cargo clippy`, bilan seul) et à lefthook (`cargo fmt --check`, `clippy`).
- `LICENCES-TIERCES.md` : licences des crates utilisées (MIT ou Apache, compatibles avec la GPL).
- Documentation : `docs/DEVELOPPEMENT.md` (outils), règles adaptées dans `AGENTS.md`.

### 1. Mesure de référence — fait (11/12/2026)

Mesures faites le 11/12/2026 par `tools/essais.sh mesure-coeur` (page `tests/mesure-coeur.html`), dans Chrome 159 sans
fenêtre, sur AMD Ryzen 7 7735HS (16 fils logiques), cache de Chrome chaud (sauf la ligne de téléchargement à froid),
temps passé dans Python seulement (réseau des photos et des services exclu). Médianes de 3 répétitions quand le calcul
peut être relancé.

| Mesure | Python (Pyodide) | Rust (WebAssembly) |
|---|---|---|
| Démarrage du calcul (téléchargement et compilation) | page : `loadPyodide` 1,4 s, sources 22 ms, `web_host` 70 ms, `web_app` 220 ms, géoïde 190 à 230 ms, `App` < 1 ms, soit environ 2 s ; application prête (carte comprise) 2,5 s. Worker (second Pyodide, numpy et Pillow) : 1,5 s. Téléchargement à froid de 16 Mo (Pyodide, numpy, Pillow) : 0,3 à 0,4 s ici, très variable selon le réseau | — |
| Inclinaison automatique d'une photo (`autotilt`) | 1,3 s dans le Worker (aller-retour, photo HD de 8,6 Mo), 1,32 s dans la page ; le premier appel 1,5 à 2 s. numpy ≥ 64 % (`einsum` 0,65 s sur 1,57 s profilés) | — |
| Capture (`capture`) | 0,73 à 0,79 s (Worker, aller-retour 0,79 s) ; décodage Pillow 0,24 s, `_bilinear` 0,33 s ; numpy 3 %, Pillow 2 % (le reste en code Python et natif) | — |
| Pose de la vue du dessus (`birdeye_pose`, `birdeye_neighbours`) | `birdeye_pose` 0,11 ms, avec deux voisines 0,27 ms ; `birdeye_neighbours` 0,12 ms (sans lancer l'inclinaison, comptée plus haut) | — |
| Chutes et ponts d'un passage | ouverture d'un pont : 140 ms de Python profilé (environ 70 ms sans profil), dont `web_ponts.py` 6 ms ; bords de route (bouton « Profils ») : 290 ms profilés (environ 150 ms), dont `web_chutes.py` 36 ms, `roads.py` 30 ms, triangulation 34 ms | — |
| Résultats et export (`results`, `export_geojson`) | `results` 0,07 ms (20 mesures), `export_geojson` 0,19 ms, `releve_json` 0,01 ms | — |

Constats :

- Les calculs qui pèsent sont l'inclinaison automatique (1,3 s, dont les deux tiers dans `numpy.einsum` et `argmax`) et la
  capture HD (0,75 s, Pillow et boucle bilinéaire), tous deux déjà hors du fil de la page (Worker) ; viennent ensuite
  les bords de route (0,15 à 0,3 s, sur le fil de la page, une tâche longue de 84 ms mesurée).
- Le démarrage (environ 2 s pour la page, 1,5 s pour le Worker, plus le téléchargement) est le deuxième poste : il ne
  disparaît qu'avec le retrait de Pyodide (étape 6).
- Pose de la vue du dessus, ponts, résultats et exports : négligeables (moins d'une milliseconde, ou quelques dizaines
  de ms sur le fil de la page) ; le portage n'y gagne rien de perceptible.
- Limites : `cProfile` ralentit environ 2 fois (parts relatives seulement) et ne voit pas les opérateurs numpy
  (`a + b`), d'où des parts de numpy en borne basse ; chutes et ponts mesurés sur deux photos seulement (un pont, une
  route) ; résultats mesurés avec 20 longueurs sur la carte, sans hauteur ni relevé.

Décision (11/12/2026, premier point d'arrêt), d'après les deux tableaux et l'usage réel (vue du dessus et mesure en
largeur, sur des portables Core i3 de trois ans) : porter **l'inclinaison automatique et la capture** (étape 2), seul gain
perceptible ; ne pas porter les raccords, le masquage, la mesure en largeur ni le reste de l'application (étapes 4 à 6
en attente).

#### Vue du dessus (11/12/2026)

Scène : une photo routière et ses deux voisines, vue du dessus ouverte, « Véhicule masqué » coché, dans l'application
complète. Page `tests/mesure-dessus.html` (`tools/essais.sh mesure-dessus`) : trois ouvertures à froid (réglages appris,
tangages et base de l'application vidés), médiane ; une quatrième « chaude ». Cache de Chrome chaud : réseau des photos et
des tuiles de 0,1 à 0,4 s au total, compté à part. Profil par fonction : `tools/profil-mesure.py` (CDP `Profiler` sur le fil
de la page et les Workers, 200 µs, sans les déformer beaucoup). « Normale » : AMD Ryzen 7 7735HS, 16 fils. « Bridée »
(approximation d'un portable Core i3 à 2 cœurs et 4 fils, `--bride`) : Chrome limité aux processeurs logiques 0-3 par
`taskset` (2 cœurs physiques et leurs 2 fils chacun, 4 fils visibles) et ralentissement CDP `Emulation.setCPUThrottlingRate`
de 2 sur la page ; **les Workers échappent au ralentissement** (CDP : « pris en charge pour les pages seulement »), donc
Workers (vue du dessus, Python) ne subissent que la limite à 4 fils, et le fil de la page est ralenti au double en plus.

| Mesure | Normale | Bridée | Nature du calcul |
|---|---|---|---|
| Ouverture jusqu'à l'image finale (raccords et masquage faits), à froid | 6,6 s (7,4 ; 6,5 ; 6,7) | 10 à 11,2 s (11,5 ; 10,0 ; 9,9, puis 11,2 ; 10,4 ; 11,5 sur une 2e passe) | dont Python (inclinaison) ≈ 5 s ; chaude : 3,3 s, bridée 7 à 8,6 s |
| Première image affichée | 0,24 s | 0,7 à 0,8 s (2,6 s la première fois) | WebGL, décodage |
| Inclinaison automatique des photos (Worker Python), 3 appels à froid : la photo, puis chaque voisine, l'un après l'autre | 2,2 s puis 1,4 s et 1,4 s, soit 5,1 s cumulées | 2,7 s puis 1,8 s et 1,8 s, soit 6,2 à 6,6 s | Python (numpy `einsum`) ; **bloque le masquage** (les voisines attendent leur inclinaison), pas le fil de la page |
| Raccords, `alignJoin` ×2 en parallèle (un Worker par voisine) | 277 ms par appel, 546 ms cumulés, mur 344 ms ; `setMain` ×2 44 ms ; `lineOrBend` ×2 34 ms | 430 ms par appel, 830 ms cumulés, mur 555 ms ; `setMain` 72 ms ; `lineOrBend` 50 ms | JavaScript pur (`dessus-cv.js`) |
| Répartition dans les Workers (temps cumulé de l'ouverture) | `fft2` + `fftWithPlan` 435 ms (80 %), `boxBlur` 93 ms, `prepareRasterSums` 66 ms, `highPass` 116 ms, `blockShifts` propre 50 ms | `fft2` + `fftWithPlan` 570 ms, `boxBlur` 130 ms, `prepareRasterSums` 80 ms, `highPass` 163 ms | JavaScript pur, SIMD possible |
| Pool de Workers | 2 Workers utilisés sur 4 permis (2 voisines) ; en chaud 4 (voisines à deux pas pour le tangage) | idem (4 fils visibles) | |
| Masquage : WebGL (`readPixels` + `finish`) | 136 ms en 36 appels (fil de la page) ; `drawImage`, `texImage2D` (photos en texture) 0,5 à 0,6 s en plus | 148 ms ; `drawImage` + `texImage2D` 1,2 à 1,3 s | WebGL et natif Chrome, pas de gain |
| Masquage : JavaScript sur le fil de la page | hauteur de caméra par parallaxe (`estimateHeight`) 0,67 s dont `parallax` 0,29 s, `readGrain` 0,33 s, `boxBlur` 0,19 s, `fft2` 0,2 s, `scoreAt` 56 ms ; `renderBlended` 0,26 s | `estimateHeight` 1,36 s dont `parallax` 0,61 s, `boxBlur` 0,44 s ; `renderBlended` 0,36 s | JavaScript pur (candidat), hors Worker |
| Fil de la page : temps actif d'une ouverture | 2,4 s, dont `dessus-cv.js` 0,47 s, décodage et GL natifs 0,7 s | 4,8 s, dont `dessus-cv.js` 1,05 s, natifs 1,4 s | |
| Fil de la page : tâches longues (> 50 ms) | 5 tâches, 1,5 s, la plus longue 0,67 s | 7 tâches, 3,3 s, la plus longue 1,4 s | gêne l'interface |
| Autres fonctions de `dessus-cv.js` au-delà de 20 ms | `linesPitch` 2 appels, 169 ms (à chaud seulement ; 112 puis 58 ms) ; `roadHeading` et `lineField` < 35 ms | `linesPitch` non mesuré à froid | JavaScript pur |
| Mesure en largeur : `nose_line` | 3,1 à 3,2 ms par appel (que le relief soit lu ou non), soit ≈ 320 appels/s au plus ; réponse de 15 Ko | 7,4 à 8,1 ms, ≈ 125 à 135 appels/s | Python, sur le fil de la page |
| Validation d'une largeur (`add_nose_width`) | ≈ 0,1 à 0,3 ms | 0,3 ms | Python, négligeable |
| Démarrage : `loadPyodide` de la page | 1,4 s ; `web_app` 220 ms, géoïde 190 à 230 ms ; application prête (carte comprise) 2,5 s | `loadPyodide` 3,7 s ; `web_host` 0,19 s, `web_app` 0,62 s, géoïde 0,42 s ; application prête 6,8 s | Pyodide (disparaît à l'étape 6) |
| Démarrage : Worker Pyodide (numpy et Pillow) jusqu'au premier appel | 1,5 s | 1,95 s | Pyodide |
| Inclinaison automatique d'une photo HD, Worker (aller-retour) | 1,3 s (2 s le premier) | 1,47 s (2,2 s le premier) ; dans la page, ralentie 2 fois : 2,9 s | Python et numpy |
| Capture HD, Worker (aller-retour) | 0,79 s | 0,88 s ; dans la page 1,58 s | Python, Pillow |

Constats :

- À froid, la vue du dessus avec véhicule masqué met 6,6 s (normale) à 10 s ou plus (bridée) ; la première image arrive en
  0,24 s (0,7 s bridée). Les trois quarts du temps normal, 5 s sur 6,6, sont l'inclinaison automatique en Python (une
  photo après l'autre dans l'unique Worker Python, 1,4 à 2,2 s chacune) : le masquage des voisines l'attend. C'est le
  gain le plus fort du portage (Python vers Rust, numpy `einsum` en tête), plus que n'importe quel noyau JavaScript.
- Le recalage des raccords (`alignJoin`) est en JavaScript pur, déjà en parallèle (un Worker par voisine) : 0,55 s cumulée,
  0,34 s de mur en normale, 0,83 s et 0,55 s en bridée. 80 % tiennent dans `fft2` et `fftWithPlan` : bon candidat
  WebAssembly SIMD (gain typique 1,5 à 3 fois), soit 0,1 à 0,2 s de mur gagnés ; sur le fil de la page, `estimateHeight`
  (0,67 s normale, 1,4 s bridée, `parallax`, `boxBlur`, `fft2`) n'est pas dans un Worker et gêne l'interface (tâches
  longues de 0,67 s, 1,4 s bridée) : le déplacer dans le pool compte autant que le porter.
- WebGL et natif de Chrome : `readPixels` et `finish` pèsent 0,14 s, `drawImage` et `texImage2D` (photos en texture) 0,5 à
  0,7 s en normale, 1,2 à 1,4 s en bridée, sur le fil de la page : pas de gain à attendre du portage.
- Mesure en largeur : `nose_line` coûte 3 ms (7 à 8 ms bridée) par appel sur le fil de la page, soit 125 à 320 appels par
  seconde : suffisant pour suivre le curseur, rien de perceptible à gagner.
- Limites : une seule photo routière (deux voisines à froid) ; la passe bridée n'est qu'une approximation (le ralentissement
  CDP ne touche pas les Workers, les 4 fils sont ceux d'un Ryzen, plus rapides que ceux d'un i3 : un vrai i3 serait
  plus lent encore, le mur des Workers aussi) ; la première ouverture à froid inclut le démarrage des Workers ; les
  profils par fonction (CDP) ralentissent peu mais comptent le temps natif de Chrome dans « (program) » ; réseau (cache
  chaud) non représentatif d'un premier passage.

### 2. Inclinaison et capture en Rust, Worker sans Pyodide — fait, à vérifier par l'auteur (≈ 1 à 2 jours, plus les vérifications de l'auteur)

Le Worker de calcul (`src/worker-calcul.js`) ne fait que deux choses : l'inclinaison automatique
(`web_tilt.estimate`, appelée par `web_host.run_task` depuis `py/web_pose.py`) et la capture (`capture` de
`py/web_worker.py`). Les deux passent en Rust, et le Worker ne charge plus Pyodide, numpy ni Pillow.

- **Cœur** : `py/core/autotilt.py` (435 lignes, numpy, `einsum` en tête) et `py/core/capture.py` (207 lignes,
  interpolation bilinéaire) dans `mesures-core`, avec SIMD (`+simd128`) pour les boucles chaudes.
- **Images** : décodées par le navigateur dans le Worker (`createImageBitmap`, `OffscreenCanvas`), le cœur reçoit les
  pixels bruts (Pillow retiré).
- **Parallélisme** : les inclinaisons de la photo et de ses voisines, aujourd'hui l'une après l'autre dans l'unique
  Worker Python, tournent en parallèle dans un petit pool de Workers Rust (2 sur un i3, 4 au plus), un Worker coûtant
  quelques dizaines de ms à démarrer au lieu de 1,5 s.
- **Équivalence** : cas de référence générés par le Python actuel sur des photos réelles (photo routière de la mesure, et
  quelques photos de la campagne dont l'inclinaison est connue), rejoués par `cargo test` ; tolérance écrite (0,01°
  prévu ; 0,15° retenu, voir 2a). `tests/coeur/test_autotilt.py` et `test_capture.py` restent la référence.
- **Interface** : `web_host.run_task` et la capture gardent leurs signatures côté Python de la page ; seul le Worker
  change. `PY_FILES` du Worker retiré, `py/core/autotilt.py` et `capture.py` gardés tant que la page en a besoin
  (à vérifier : sinon retirés).
- **Mesure du gain** : `tools/essais.sh mesure-dessus` et `tools/profil-mesure.py --bride`, avant et après.
- Attendu (estimation, à mesurer) : ouverture à froid de la vue du dessus de 6,6 s à ≈ 2 s ; sur un i3, de plus de 10 s
  à ≈ 3 à 4 s ; démarrage du Worker de 1,5 s à quelques dizaines de ms ; numpy et Pillow plus téléchargés.

Point d'arrêt : vérification par l'auteur sur des photos réelles et sur un portable i3, puis fusion dans `dev`.

Sous-étapes (11/12/2026) :

- **2a. Décodage des photos** — fait (11/12/2026) : décodage en Rust retenu par l'auteur
  (`rust/mesures-core/src/decode.rs`, crate `jpeg-decoder`, réduction 1/2 dès le décodage, luminance BT.601 recalculée
  depuis le RVB). Mesures sur 6 photos HD réelles (JPEG baseline 4:2:0, cas de `tools/cas-decodage.py`, page
  `tests/essai-decodage.html`, Chrome sur 16 fils, Worker) : Rust en WebAssembly 330 à 390 ms et +233 Mo de pointe ;
  `createImageBitmap` avec `resizeWidth` 440 à 700 ms selon `resizeQuality` et +520 à +600 Mo (`pixelated` à écarter :
  jusqu'à 0,49° et une photo qui change de famille). Aucun décodeur ne reproduit Pillow au pixel près (IDCT réduite
  différente) ; ces écarts sont du bruit entre décodages également valables. Tolérance retenue : même famille de
  résultat et haut (`up`) à 0,15° au plus de Python (mesuré : 0,02 à 0,11°, sous l'incertitude des photos, 0,12 à
  0,37°), vérifiée par `rust/mesures-core/tests/decode_reference.rs`. Temps bridés non obtenus : Chrome refuse de
  ralentir un Worker (`setCPUThrottlingRate`), à mesurer sur un i3 réel (2e). Piste : décoder la seule luminance (pas de
  chrominance), ce que `jpeg-decoder` ne sait pas faire en 4:2:0.
- **2b. Inclinaison en Rust** — fait (11/12/2026), pas encore branché : `rust/mesures-core/src/autotilt.rs`. Cas écrits
  par `tools/cas-autotilt.py` (9 scènes synthétiques, 9 photos du cache de `controle-verticales`, la photo routière),
  rejoués par `cargo test --release -p mesures-core --test autotilt_reference` : 19 cas identiques à Python à 1e-9 près
  (segments, haut, incertitudes, arêtes, motif d'échec). Aucun cas « trop forte » dans le cache.
  Prévu : `segments`, `_refine`, `fit`, `_clusters`, `_gap` de `py/core/autotilt.py` et
  la logique de `py/web_tilt.py`, dans `mesures-core`. Équivalence à bande égale : scènes synthétiques de
  `tests/coeur/test_autotilt.py` portées, plus des bandes réelles tirées par Python (gardées hors du dépôt, dans
  `~/.cache/web-measures/cas-rust/`) ; tolérance écrite sur le haut (`up`), l'incertitude et le nombre de segments.
- **2c. Capture en Rust** — fait (11/12/2026), pas encore branché : `rust/mesures-core/src/capture.rs` (`render_view`,
  `_bilinear`, `_tilted_rays`, `_view_rays` de `py/core/capture.py`, en float32 comme numpy) et `decode_rgb` de
  `decode.rs` ; sortie RGBA 1920 × 1080 pour `ImageData`, JPEG encodé par le navigateur
  (`OffscreenCanvas.convertToBlob`). Cas de `tools/cas-capture.py` (11 vues de 2 photos HD : caps, tangages, champs de
  12 à 110°, `up` de 1 à 3°, couture ±180°, zénith ; 5 vues d'une photo classique synthétique) rejoués par
  `rust/mesures-core/tests/capture_reference.rs` : à source égale, identique à Python bit à bit (égalité exigée) ; de
  bout en bout, écart moyen 0,6 à 1,6 niveau (décodeur, voir 2a ; borne 2,5). Natif : 0,31 s (décodage 0,20, rendu 0,11)
  contre 0,44 s en Python (Pillow 0,14, numpy 0,26).
- **2d. Worker sans Pyodide** — fait (11/12/2026), à vérifier par l'auteur : `src/worker-calcul.js` appelle le wasm
  (`web_tilt.estimate`, `core.autotilt.estimate`, capture JPEG par `OffscreenCanvas.convertToBlob`) ; `src/calcul.js`
  tient un groupe de `clamp(hardwareConcurrency / 2, 1, 4)` Workers (2 sur un i3), le premier lancé au chargement sans
  attendre Pyodide, chacun arrêté après 30 s d'inactivité (la mémoire d'un wasm ne se rend pas). Le côté Python de la
  page ne change pas (`web_host.run_task`). Deux réglages, mesurés sous Node (même moteur que Chrome) sur une photo HD :
  SIMD 128 bits (`rust/.cargo/config.toml`, `wasm-opt --enable-simd`), inclinaison décodage compris de 1,17 à 0,53 s, à
  1e-4° près de la compilation sans SIMD (les essais natifs restent au bit près) ; chauffe du Worker au démarrage
  (inclinaison d'une bande factice de 60 lignes, ≈ 50 ms), car Chrome n'utilise le code optimisé qu'aux appels suivants
  d'une fonction : premier appel de 1,4 à 0,67 s. Pyodide faisait 1,3 s (2 s au premier appel), les photos l'une après
  l'autre. Page `tests/essai-capture.html` : capture 1920 × 1080 à 1,7 à 2,7 niveaux en moyenne de Python, photo
  illisible, inclinaison par le Worker.
- **2e. Mesure et vérification** — mesure faite (11/12/2026), vérification par l'auteur à faire. `tools/essais.sh
  mesure-dessus` (médiane de 3 ouvertures à froid) : image finale 3,69 s (6,6 s avant), inclinaison d'une photo dans le
  Worker 0,66 à 0,92 s aller-retour (2,2 puis 1,4 et 1,4 s l'une après l'autre avant), tâches longues du fil de la page
  1,35 s (3,3 s avant) ; ouverture chaude 3,77 s. Bridée (`tools/profil-mesure.py --bride`, mêmes réserves que plus haut
  : Workers non ralentis) : 5,25 s (10 à 11,2 s avant), inclinaison 0,84 à 0,88 s. La page de mesure ne voit pas le
  premier Worker de calcul, créé avant qu'elle n'instrumente la page : son décompte d'appels d'inclinaison est
  incomplet.
- **Bilan après portage (12/12/2026)** — `tools/essais.sh mesure-dessus` et `mesure-coeur`, `tools/profil-mesure.py`
  (normale et `--bride`). Vue du dessus à froid : image finale 2,97 s (3,0 à 3,3 s selon la passe), bridée 5,5 s ;
  chaude 1,9 à 2,1 s, bridée 4,1 s ; plus longue tâche du fil de la page 0,23 s (0,49 s bridée). Inclinaison en Rust
  0,55 s par photo dans le Worker (0,7 à 1 s pendant l'ouverture), capture 0,41 s (0,79 s en Python). Reste : raccords
  et parallaxe en JavaScript dans les Workers (mur 1,1 s, 1,7 s bridée ; FFT et flou, voir étape 4) ; sur le fil de la
  page, `drawImage` 0,48 s (1 s bridée) et `readPixels` 0,19 s, WebGL et natif, hors de portée d'un portage. Bords de
  route : 0,76 s jusqu'au résultat, surtout le réseau (BD TOPO, LiDAR), environ 0,14 s de Python sur le fil de la
  page, une tâche longue de 83 ms profilée : pas de Worker à prévoir. Démarrage : application prête en 2,5 s, dont
  1,4 s de `loadPyodide` (étape 5). Conclusion : rien d'autre à porter ; seul le retrait de Pyodide (étape 5)
  changerait encore quelque chose de perceptible.

### 3. Hors portage : hauteur de caméra par parallaxe dans un Worker — fait (4a57805, sur `dev`)

`estimateHeight` (`src/dessus.js`, JavaScript) tourne sur le fil de la page : 0,67 s, 1,4 s bridée, en une tâche
longue qui fige l'interface. Le déplacer dans le pool de `src/worker-dessus.js`, comme les raccords. Sans Rust,
indépendant de la branche.

Résultat (11/12/2026) : plus longue tâche du fil de la page 733 → 290 ms, total des tâches longues 1,58 → 1,03 s ;
ouverture à froid inchangée (≈ 7,2 s), dominée par l'inclinaison (étape 2).

### 4. Raccords en Rust SIMD — écarté (11/12/2026)

`alignJoin` (FFT surtout) est déjà en parallèle : 0,34 s de mur, 0,55 s bridée ; un portage SIMD n'y gagnerait que 0,1
à 0,2 s. À rouvrir seulement si les voisines se multiplient (plus de deux) ou si un vrai i3 montre un mur bien plus long.

### 5. Reste de l'application et retrait de Pyodide de la page — arrêtée (11/12/2026)

Mesures, calage, session, chutes, ponts, largeur (`py/core/measures.py`, `calibration.py`, `session.py`,
`py/web_*.py`…) : de moins d'1 ms à 0,15 s par calcul, rien de perceptible à gagner ; seul le démarrage de la page
(≈ 2 s, ≈ 3,7 s bridée pour `loadPyodide`) disparaîtrait, pour un portage de l'ordre de 1 à 2 semaines. À rouvrir si
ce démarrage devient gênant. Les étapes détaillées de la première version (pilote géométrie et triangulation, mesures et
calage, session et application, retrait de Pyodide) restent la base de ce travail le cas échéant.

### 6. Application de bureau — arrêtée (11/12/2026)

- Cœur natif pour une application de bureau en Qt (par cxx-qt), iced ou egui ; seule raison de reprendre cette
  feuille de route (décision de l'auteur, 11/12/2026), avec l'étape 5 comme préalable (cœur entièrement en Rust).

## Durée

Les étapes 0 et 1, prévues en 2 à 3 jours, ont pris environ 2 h (estimation faite en jours de développeur humain).
Étape 2 : ≈ 1 à 2 jours, plus les vérifications de l'auteur ; étape 3 : ≈ 2 h.

## Risques

- **Double maintenance** pendant la migration : tout correctif de calcul dans un module non encore porté reste en
  Python, dans un module porté se fait en Rust ; les deux ne doivent jamais coexister pour un même module.
- **Écarts numériques** (ordre des opérations, fonctions de numpy) : tolérances écrites et justifiées dans les cas
  de référence, jamais élargies pour faire passer un essai sans en comprendre la cause.
- **Branche longue** : `dev` continue d'avancer ; fusionner `dev` dans `coeur-rust` à chaque étape, et fusionner
  `coeur-rust` dans `dev` dès que l'étape 2 est complète et vérifiée.
- **Taille du `.wasm`** : à surveiller à chaque étape (`wasm-opt -O3`, pas de crate lourde sans besoin).
