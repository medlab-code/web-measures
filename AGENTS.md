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
- Identifiants de photos : toujours l'UUID entier, jamais 8 caractères.
- Site statique : HTML, CSS, JavaScript, sans compilation, servi par un serveur web (Cloudflare, ou
  `tools/serveur-essai.py` en local), jamais en `file://` (#62). Modules ES, point d'entrée `src/app.js` (seule balise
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

## Contrôles et essais

Du plus rapide au plus long ; s'arrêter au premier niveau qui suffit.

- Syntaxe : `node --input-type=module --check < fichier` (`src/`), `ruff check` (Python), `shellcheck` (`tools/`).
- `biome lint` à la racine : erreurs JavaScript, CSS et HTML (règles « correctness » et « suspicious »).
  Une bibliothèque de CDN s'ajoute à `javascript.globals` de `biome.json`, les globaux des essais à l'override `tests/**`.
- Calculs Python : `tools/essais.sh py-rapide [module…]` (cœur et modules visés, bilan seul) pendant la mise au
  point ; `tools/essais.sh py` (suite complète, ≈ 1 min 40) avant de publier. Un cas court par correctif dans
  le fichier du thème, `tests/test_calculs_<thème>.py` (carte, dessus, bords, ponts) ; mesure de bout en bout : classe
  `Parcours` de `tests/aide_calculs.py` (aides communes), sous-classes dans `tests/test_calculs_parcours_*.py`.
- Pages d'essai dans le navigateur (minutes, réseau) : `tools/essais.sh <page>` pendant la mise au point,
  `rapide|birdeye|passages|complet|video` seulement avant une fusion. Un seul essai à la fois (ports et dossiers
  partagés). Code commun : `tests/commun.js` (`Essai` : `until`, `expect`, `expectSoon`, bilan par `fin()`) ;
  attendre une condition, pas une durée (attente fixe seulement pour un contrôle « rien ne change »).
- Chrome : celui du paquet Fedora, profil temporaire, dans un scope limité en mémoire ; n'arrêter que ce Chrome-là,
  jamais tous les Chrome par nom (détails : `docs/DEVELOPPEMENT.md`).
- Retirer les essais qui ne servent plus.

## Priorité du dépôt

À définir par l'auteur (voir `docs/FEUILLE-DE-ROUTE.md`).

## Git

- Branche de travail `dev`, publication sur `main` ; dépôt privé `medlab-code/web-measures`.
- Push sur `main` : site https://mesures-panoramax-web.medlab-code.workers.dev/ ; push sur `dev` :
  https://web-measures-dev.medlab-code.workers.dev/.
- Release : tag `vX.Y.Z` et `gh release create … --target main`. Dans le même commit : filigrane d'`index.html`
  (« Version expérimentale X.Y.Z », visible au moins une fois, sur le plus grand élément), rubrique « Version » du
  `README.md` et `docs/VERSIONS.md`.
