<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Cœur de calcul en Rust compilé en WebAssembly : feuille de route

Date : 11/12/2026. Branche `coeur-rust` (partie de `dev` à 3ee8bec). Statut de chaque étape : fait, en cours ou à
faire. Rien n'est codé à cette date.

## Objet

Remplacer les calculs Python exécutés par Pyodide (`py/core/`, `py/web_*.py`, ≈ 11 300 lignes) par un cœur écrit en
Rust, compilé en WebAssembly pour le site et utilisable plus tard en natif (application de bureau).
L'interface ne change pas : le JavaScript appelle les mêmes fonctions (`app.results`, `app.birdeye_pose`,
`capture`…), les mesures donnent les mêmes résultats.

## Gains attendus (à mesurer à l'étape 1 avant d'aller plus loin)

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
  (`rust` : `cargo test` et `cargo clippy`, bilan seul) et à lefthook (`cargo fmt --check`, `clippy`).
- `LICENCES-TIERCES.md` : licences des crates utilisées (MIT ou Apache, compatibles avec la GPL).
- Documentation : `docs/DEVELOPPEMENT.md` (outils), règles adaptées dans `AGENTS.md`.

### 1. Mesure de référence — à faire (1 à 2 jours)

Profil de performance Chrome et minuterie dans le Worker, sur la machine de l'auteur, pour :

| Mesure | Python (Pyodide) | Rust (WebAssembly) |
|---|---|---|
| Démarrage du calcul (téléchargement et compilation) | à mesurer | — |
| Inclinaison automatique d'une photo (`autotilt`) | à mesurer | — |
| Capture (`capture`) | à mesurer | — |
| Pose de la vue du dessus (`birdeye_pose`, `birdeye_neighbours`) | à mesurer | — |
| Chutes et ponts d'un passage | à mesurer | — |
| Résultats et export (`results`, `export_geojson`) | à mesurer | — |

Si aucun calcul ne se fait sentir à l'usage et que seul le démarrage compte, s'arrêter là et en rediscuter : le
retrait complet de Pyodide (étape 6) est alors le seul gain, et le plus long à obtenir.

### 2. Module pilote : géométrie et triangulation — à faire (3 à 5 jours)

`py/core/geometry.py` (103 lignes) et `py/core/triangulation.py` (434 lignes) : calcul pur, sans état, couverts par
`tests/coeur/test_geometry.py` et `test_triangulation.py`. Sert à valider toute la chaîne : génération des cas de
référence, `cargo test`, compilation, chargement du `.wasm` dans `src/worker-calcul.js`, appel depuis Python
pendant la transition, déploiement sur le site dev. Mesure du gain réel sur la triangulation.

### 3. Noyaux numériques — à faire (1 à 2 semaines)

`autotilt.py` (435 lignes, numpy), `capture.py` (207, numpy), `relief.py`, `ground.py`, `filters.py`, `geoid.py`,
décodage des bandes d'altitude (`decode_band` de `py/web_worker.py`). numpy remplacé par des boucles simples ou la
crate `ndarray` selon le cas ; Pillow retiré (images décodées par le navigateur). Point d'arrêt : si le gain sur
l'inclinaison automatique et la capture est faible, garder la suite en Python.

### 4. Mesures et calage — à faire (1 à 2 semaines)

`measures.py` (673), `calibration.py` (837), `precision.py` (403), `roads.py` (304), `tools.py` (324),
`metadata.py` (133), `host.py`. Lecture de `donnees/profils-campagnes.json` (serde).

### 5. Session et application — à faire (3 à 5 semaines)

La plus grosse part, avec l'état de l'application : `session.py` (1 696), `web_app.py` (1 575), `web_chutes.py`
(1 529), `web_pose.py` (852), `web_ponts.py` (538), `web_largeur.py` (349), `web_profils.py`, `web_tilt.py`,
`web_host.py`. Les méthodes `app.*` appelées par `src/*.js` deviennent des exports `wasm-bindgen` d'un objet
`App` ; le JavaScript les appelle directement, sans passer par Python. Les essais de bout en bout (`Parcours` de
`tests/aide_calculs.py`) sont portés en Rust ou rejoués par les pages d'essai du navigateur.

### 6. Retrait de Pyodide — à faire (≈ 1 semaine)

`src/worker-calcul.js` ne charge plus que le `.wasm` ; `PY_FILES`, `py/` et les essais Python retirés (ou gardés
dans un dossier de référence, à décider) ; `src/calcul.js`, `docs/calculs/` (noms de fonctions Python cités) et
`AGENTS.md` mis à jour. Essais complets (`tools/essais.sh complet`) avant la fusion dans `dev`.

### 7. Suite possible — à décider

- Cœur natif pour une application de bureau (Tauri, ou Qt par cxx-qt).
- Calculs en parallèle dans plusieurs Workers (inclinaison des voisines, vue du dessus) si le profil le justifie.

## Durée totale

Environ 2 à 3 mois de travail pour le retrait complet de Pyodide ; environ 3 semaines pour les étapes 0 à 3, qui
donnent déjà la mesure du gain sur les calculs les plus lourds.

## Risques

- **Double maintenance** pendant la migration : tout correctif de calcul dans un module non encore porté reste en
  Python, dans un module porté se fait en Rust ; les deux ne doivent jamais coexister pour un même module.
- **Écarts numériques** (ordre des opérations, fonctions de numpy) : tolérances écrites et justifiées dans les cas
  de référence, jamais élargies pour faire passer un essai sans en comprendre la cause.
- **Branche longue** : `dev` continue d'avancer ; fusionner `dev` dans `coeur-rust` à chaque étape, et fusionner
  `coeur-rust` dans `dev` dès qu'une étape est complète et vérifiée (étapes 2, 3, 4…), plutôt qu'en une fois à la
  fin.
- **Taille du `.wasm`** : à surveiller à chaque étape (`wasm-opt -O3`, pas de crate lourde sans besoin).
