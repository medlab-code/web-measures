<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Mesures Panoramax (web-measures) — consignes pour les agents

Consignes communes à Claude Code (`CLAUDE.md` importe ce fichier) et à Antigravity. Mode d'emploi détaillé des
outils (Chrome sans fenêtre, serveurs, outils installés) : `docs/DEVELOPPEMENT.md`, à lire seulement au besoin.

Application web de mesure sur les photos Panoramax, pour les utilisateurs sans QGIS. Les calculs viennent du plugin
QGIS « Visionneuse Panoramax » (`~/claude/visionneuse_panoramax`) et vivent ici (`py/core/`, `py/web_app.py`).
Méthodes et validations : `docs/MESURES.md` et `docs/CALCULS.md`. Feuille de route : `docs/FEUILLE-DE-ROUTE.md`.
Auteur : Cédric COCHART.

## Économie de contexte

- Ne jamais lire en entier les gros fichiers : `index.html` (≈ 100 Ko), `docs/MESURES.md`, `docs/BIRDEYE.md`, `docs/VERSIONS.md`, `src/dessus.js`,
  `py/web_app.py`, `src/style.css`. Chercher le titre ou le symbole, puis lire la plage de lignes voulue.
  `docs/GUIDE.md` et `docs/CALCULS.md` ne sont plus que des sommaires : lire le chapitre voulu dans `docs/guide/`
  ou `docs/calculs/` (un fichier par chapitre, sous-titres et ancres listés dans le sommaire).
- Code JavaScript et Python : CodeGraph (`codegraph_explore`) pour comprendre un flux ou l'impact d'un changement ;
  quand l'emplacement est déjà connu, lire directement la plage de lignes.
- Sorties d'outils : passer par `tools/essais.sh`, qui ne montre que les bilans ; les journaux complets sont dans
  `${TMPDIR:-/tmp}/web-measures-essais/`, à lire seulement en cas d'échec.

## Règles

- Français partout : interface, messages, commentaires, documentation, messages de commit. Typographie française
  (« », espace avant `:`, `;`, `?`).
- En-tête SPDX dans chaque fichier (`GPL-2.0-or-later`, © Cédric COCHART).
- Identifiants de photos : toujours l'UUID entier, jamais 8 caractères (même dans une liste de pistes).
- Site statique : HTML, CSS, JavaScript, sans compilation, sauf le cœur Rust (`rust/`, voir `docs/COEUR-RUST.md`)
  compilé en local par `tools/wasm.sh` dans `src/wasm/`, gardé dans le dépôt ; servi par un serveur web (Cloudflare,
  ou `tools/serveur-essai.py` en local), jamais en `file://` (#62). Modules ES, point d'entrée `src/app.js` (seule balise
  `<script type="module">` d'`index.html`), pas d'objet global. `window.modules` (posé par `src/app.js`) donne les
  objets (`Carte`, `Dessus`…) aux pages d'essai et à la console ; une page qui attend la page testée attend aussi
  `w.modules`. Une page d'essai qui charge des `src/*.js` les importe dans un `<script type="module">`.
- Sources Python lues par `fetch` : liste `PY_FILES` de `src/calcul.js` (vérifiée par un test : tout fichier ajouté
  sous `py/` s'y ajoute). Web Worker de calcul : `src/worker-calcul.js`. Bibliothèques par CDN (jsDelivr), versions
  épinglées.
- Cache : `tools/construire.sh` ajoute `?v=<commit>` aux scripts et feuilles de style d'`index.html`, génère l'import
  map et remplit la balise `version-fichiers` ; en local, pas de `?v=`.
- Services appelés depuis le navigateur : ils doivent renvoyer les en-têtes CORS (OpenTopoData retiré pour ça, #1).
- Cœur de calcul (`py/core/`) : tests dans `tests/coeur/` (scènes synthétiques à réponse connue) ; tout correctif du
  cœur s'accompagne d'un test qui échoue sur l'ancien code.
- Bouton ou liste déroulante grisé (`disabled`) tant qu'il ne peut pas, ou plus, avoir d'effet (rien à exporter, à
  annuler…). Grisé plutôt que masqué ; état recalculé à chaque changement qui le concerne.
- Quand la manière de calculer une mesure change, mettre à jour dans le même changement les commentaires qui la
  décrivent, le guide (`docs/guide/01-…` à `06-…` pour « Utilisation », `docs/guide/07-precision.md` pour « Précision ») et
  `docs/calculs/` (chapitre de la mesure ; sommaire dans `docs/CALCULS.md`).
- Version mobile retirée le 27/11/2026 (#65) ; à recréer peut-être plus tard.

## Interface

- Carte en grand (body `carte-en-grand`) et carte détachée (`fenetre-carte`) : même configuration (fonctions,
  étiquettes, présentation, boutons). Une demande sur l'une vaut pour l'autre (sélecteurs
  `:is(.carte-en-grand, .fenetre-carte)`), vérifiée dans les deux.
- Visionneuse en petit (carte en grand) : seule l'étiquette de localisation s'y affiche ; toute autre étiquette,
  y compris future, est masquée (de préférence par une règle générale « tout sauf la localisation »).
- Mention « Version expérimentale X.Y.Z » : au moins une fois à l'écran, sur le plus grand élément (visionneuse, ou
  carte quand elle est en grand), sans doublon ; pas sur la carte détachée (#51). À revérifier à chaque changement
  de disposition.

## Données et références

- BD TOPO : sert à qualifier les voies (nature, importance, numéro, chaussées séparées, ponts, PR), jamais à caler
  la position de la vue du dessus ni à fonder un calcul sur `largeur_de_chaussee` (médiane 2 m d'erreur mesurée).
  Un repli sur elle se présente comme une hypothèse.
- Références de bords (relevés de l'auteur ; ancien banc `tools/banc-bords.py`, retiré le 28/11/2026) : estimations
  de l'auteur sur la photo ou en vue du dessus, pas des mesures de terrain. Dire « référence estimée », jamais « vrai
  bord » ni « fait foi » ; garder une marge de 0,1 à 0,4 m avant de conclure qu'un calcul est faux ; ne pas régler un
  seuil sur ces seules références.
- Documentation générale : pas de noms de lieux, d'organismes ni de marque de caméra, mais les noms des véhicules
  (Renault Clio 5 blanche, Captur bleu, Captur bicolore) restent : tout le calage est par véhicule.

## Travail avec l'auteur

- Commit : quand l'auteur dit être en remote (il ne voit pas 127.0.0.1), committer et pousser sur `dev` chaque
  modification terminée sans demander, et donner https://web-measures-dev.medlab-code.workers.dev/ pour l'essai.
  Sinon, committer seulement à sa demande. « ok » de l'auteur : le point est clos.
- Contrôles proportionnés : syntaxe et lint des fichiers touchés, `py-rapide` si `py/` change, au plus une page
  d'essai ciblée. Quand l'auteur valide (« OK », « ok pousse »), ne lancer aucun essai : les essais complets se font
  à la fusion `dev` → `main`, ou à sa demande.
- Listes de pistes : garder les explications (« Avant », « Problème », « Piste », « Gain », « Attention »), même pour
  les pistes faites (marquer *Fait (commit).*, sans rien retirer ni changer la forme). Après chaque modification
  validée qui touche une liste, renvoyer la liste à jour (fait / commencé / à faire, ordre proposé).
- Vérification de photos une à une : après chaque réponse de l'auteur, « Noté : … — Suivante : <date> <UUID> ».
- Navigateur avec fenêtre (Claude in Chrome, Chrome DevTools d'Antigravity) : permis pour reproduire à la main un
  bug d'interface ; les essais automatiques restent sans fenêtre.

## Contrôles et essais

Du plus rapide au plus long ; s'arrêter au premier niveau qui suffit.

- Syntaxe : `node --input-type=module --check < fichier` (`src/`), `ruff check` (Python), `shellcheck` (`tools/`),
  `cargo fmt --check` (`rust/`) ; `tools/essais.sh rust` quand `rust/` change (format, clippy, tests, `.wasm` à jour).
- `biome lint` à la racine : erreurs JavaScript, CSS et HTML (règles « correctness » et « suspicious »).
  Une bibliothèque de CDN s'ajoute à `javascript.globals` de `biome.json`, les globaux des essais à l'override `tests/**`.
- Calculs Python : `tools/essais.sh py-rapide [module…]` (cœur et modules visés, bilan seul) pendant la mise au
  point ; `tools/essais.sh py` (suite complète, ≈ 1 min avec pytest + xdist, ≈ 1 min 40 sans) avant de publier. Un cas court par correctif dans
  le fichier du thème, `tests/test_calculs_<thème>.py` (carte, dessus, bords, ponts) ; mesure de bout en bout : classe
  `Parcours` de `tests/aide_calculs.py` (aides communes), sous-classes dans `tests/test_calculs_parcours_*.py`.
- Chaque commit lance les contrôles de lefthook (biome, ruff, shellcheck, lychee) sur les fichiers indexés ; sur une
  nouvelle machine, `lefthook install` ; ne pas contourner par `--no-verify`.
- Pages d'essai dans le navigateur (minutes, réseau) : `tools/essais.sh <page>` pendant la mise au point,
  `rapide|birdeye|passages|complet|video` seulement avant une fusion. Un seul essai à la fois (ports et dossiers
  partagés ; verrou dans `essais.sh`) : avant un Chrome lancé à la main, `pgrep -af 'essais.sh|serveur-essai'` et
  `systemctl --user list-units 'essai*' --no-legend` doivent être vides. Code commun : `tests/commun.js` (`Essai` : `until`, `expect`, `expectSoon`, bilan par `fin()`) ;
  attendre une condition, pas une durée (attente fixe seulement pour un contrôle « rien ne change »).
- Chrome : celui du paquet Fedora, profil temporaire, dans un scope limité en mémoire ; n'arrêter que ce Chrome-là,
  jamais tous les Chrome par nom (détails : `docs/DEVELOPPEMENT.md`).
- Retirer les essais qui ne servent plus.
- Règle absolue (10/12/2026) : toujours au moins 3 Go libres sur le disque du cache (`/home`), sinon la session de
  l'auteur plante. Vérifier `df` avant tout téléchargement ou écriture de masse (photos, tuiles, compactage) ; s'arrêter
  sous ce seuil.

## Priorité du dépôt

À définir par l'auteur (voir `docs/FEUILLE-DE-ROUTE.md`).

## Git

- Branche de travail `dev`, publication sur `main` ; dépôt privé `medlab-code/web-measures`.
- Push sur `main` : site https://mesures-panoramax-web.medlab-code.workers.dev/ ; push sur `dev` :
  https://web-measures-dev.medlab-code.workers.dev/.
- Release : tag `vX.Y.Z` et `gh release create … --target main`. Dans le même commit : filigrane d'`index.html`
  (« Version expérimentale X.Y.Z », visible au moins une fois, sur le plus grand élément), rubrique « Version » du
  `README.md` et `docs/VERSIONS.md`.
