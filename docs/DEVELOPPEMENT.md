<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Développement : mode d'emploi des outils

Complément d'`AGENTS.md`, à lire au besoin seulement (consignes chargées à chaque session : `AGENTS.md`).

## Outils installés sur le poste

- GDAL (`ogr2ogr`, `gdalinfo`), `pdal` (LiDAR `.laz`), `sqlite3`.
- Python : `pyproj`, `shapely`, `rasterio`, `websockets` (pilotage de Chrome par son port de débogage).
- `shellcheck` (scripts de `tools/`), `ruff` (Python), `tidy` (HTML), `entr`, `fd`, `hyperfine`, `pdftotext`.
- `pytest` + `pytest-xdist` (`pip install --user`) : `tools/essais.sh py` les utilise s'ils sont là (≈ 65 s).
- `lefthook` (contrôles à chaque commit, `lefthook.yml` ; `lefthook install` sur une nouvelle machine) et `lychee`
  (liens des `.md`, binaire GitHub dans `~/.local/bin`, absent de dnf).
- `ast-grep` (`npm i -g --prefix ~/.local @ast-grep/cli`, commande `ast-grep`, pas `sg` qui est l'outil système) ;
  `ccusage` (`ccusage daily` : consommation de tokens de Claude Code).
- Node 22, pour les outils seulement (la page n'en dépend pas) : `node --check`, ou
  `node --input-type=module --check < fichier` pour `src/` ; `gjs` aussi.
- `biome` (dans `~/.local`, installé par `npm i -g --prefix ~/.local`) : `biome lint` à la racine contrôle `src/`,
  `tests/` et `index.html` (`biome.json` : règles « correctness » et « suspicious » seulement, sans style ni mise en
  forme). `noUndeclaredVariables` est actif sur `src/` et `tests/` : une bibliothèque de CDN (`maplibregl`,
  `loadPyodide`…) s'ajoute à `javascript.globals`, les globaux des essais (`Essai`, `PassagesPietons`) à l'override
  de `tests/**`.
- `grammalecte` (`~/.local/bin`, archive de grammalecte.net) :
  `grammalecte -f <fichier> -owe -off apos nbsp unit typo esp maj num` (apostrophe droite et espace ordinaire avant
  `:` du dépôt). Les lignes coupées du Markdown sont lues comme des phrases : beaucoup de faux accords ; seulement
  pour relire un texte suspect.

## Cœur Rust

Sources dans `rust/` (voir `docs/COEUR-RUST.md`) ; le `.wasm` compilé est gardé dans `src/wasm/`.

- Installation : `rustup` sans modification du PATH (chaque commande commence par `. ~/.cargo/env`), composants
  `rustfmt` et `clippy` et cible `wasm32-unknown-unknown` (fixés par `rust/rust-toolchain.toml`),
  `cargo install --locked wasm-bindgen-cli --version 0.2.130` (même version que la bibliothèque),
  `sudo dnf install binaryen` (`wasm-opt`).
- `tools/wasm.sh` : compile, lie (`wasm-bindgen --target web`), optimise (`wasm-opt -O3`), écrit l'empreinte des sources
  dans `src/wasm/sources.sha256`. `tools/wasm.sh --verifier` : refuse (code 1) si `src/wasm/` ne correspond plus aux
  sources (aussi lancé par lefthook).
- `tools/essais.sh rust` : `cargo fmt --check`, `clippy`, `cargo test --release`, `--verifier` ; bilan seul.
- `rust/target/` (hors dépôt) peut grossir : `cargo clean` dans `rust/`.

## Caches

- Caches des outils de calage (`tools/ajustement_fenetre.py`, `tools/calage-campagne.py`) :
  `${XDG_CACHE_HOME:-~/.cache}/web-measures/` (sortis du dépôt le 09/12/2026, ticket 103 : 41 Go de photos).
- Caches HTTP et profils des essais : `~/.cache/web-measures-essais*`.

## Lanceur des essais (`tools/essais.sh`)

`tools/essais.sh py|py-rapide [module…]|rapide|birdeye|passages|complet|video|<page>[#…]` : durée et bilan par page,
journaux dans `${TMPDIR:-/tmp}/web-measures-essais/`, cache HTTP gardé entre essais, processeur graphique, Chrome
fermé proprement puis arrêté seul.

- Deux Chrome à la fois (voies : port, profil et cache HTTP chacun ; `ESSAIS_VOIES=n`, vidéo sur une seule) : essai
  complet environ 3 min 15 (plus lent au premier passage d'une voie, caches froids).
- Vue du dessus pendant la mise au point : `birdeye` (environ 3 min 30, dont 6 passages piétons). Les 7 photos de
  référence et `passages` (17 passages piétons, environ 6 min) seulement avant une fusion qui touche la vue du dessus.

## Chrome sans fenêtre

Google Chrome du paquet Fedora (`google-chrome`), profil temporaire, lancé dans son propre scope limité en mémoire :

```sh
systemd-run --user --scope --quiet --unit=essai-x -p MemoryMax=6G -p MemorySwapMax=1G setsid google-chrome …
systemctl --user stop essai-x.scope   # arrêt
```

Lancé dans le service de la session, un Chrome tué par manque de mémoire a fait tomber la session (06/11/2026).
À la fin, n'arrêter que ce Chrome-là (son scope, son groupe de processus, ou les processus portant son profil),
jamais tous les Chrome par nom (celui de l'utilisateur serait tué).

## Serveurs locaux

- Serveur de travail : `tools/serveur-local.sh start|stop|status|ouvrir` (sans cache, port 8765). Pour Claude Code,
  lancé et arrêté par les hooks de session de `.claude/settings.local.json` (personnel, non commité) ; pour
  Antigravity, par `.agents/hooks.json`.
- Essai sur un téléphone du même Wi-Fi : `tools/serveur-local.sh reseau` (second serveur, sur l'adresse IPv4 privée de
  la machine, port 8780), `reseau-stop` pour l'arrêter (arrêté aussi à la fin de la dernière session). En `http://` sur une
  adresse du réseau, le navigateur coupe le cache des données géographiques, la géolocalisation et parfois le
  presse-papiers ; pour tout avoir, pousser sur `dev`.
- Essai de bout en bout à la main : `tools/serveur-essai.py 8766` (s'arrête quand la page écrit « FIN » ou
  « ERREUR »), puis
  `google-chrome --headless=new --user-data-dir=/tmp/... --no-first-run --remote-debugging-port=0 --window-size=1400,1000 http://127.0.0.1:8766/tests/<page>` ;
  le journal s'affiche dans le terminal du serveur (bilan « contrôles : n réussis »).
- Capture de la page d'accueil : `--screenshot=` avec `--virtual-time-budget=8000`.

## Chrome avec fenêtre (Claude in Chrome)

Le plus coûteux en contexte (une capture ≈ 1 500 tokens, `read_page` renvoie de gros arbres) : réservé au constat
visuel d'un bug. Préférer `find` et `javascript_tool` (réponse courte) aux captures et à `read_page`.
