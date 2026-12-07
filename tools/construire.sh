#!/bin/sh
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
# Construction du site sur Cloudflare (Workers Builds, commande « sh tools/construire.sh ») : les fichiers suivis par git
# copiés dans dist/ ; le filigrane de version de la page reçoit la branche (hors main) et la date du dernier commit ;
# les fichiers locaux de la page (src/…) et ceux que src/calcul.js lit (py/…, worker) reçoivent ?v=<commit> (cache).
set -e
cd "$(dirname "$0")/.."
rm -rf dist
mkdir dist
git archive HEAD -- index.html _headers src py polices donnees LICENSE LICENCES-TIERCES.md | tar -x -C dist
branch=${WORKERS_CI_BRANCH:-$(git rev-parse --abbrev-ref HEAD 2>/dev/null || true)}
# Filigrane de version : « Version expérimentale X.Y.Z », puis (branche) hors de main, puis date et heure du dernier commit (heure de Paris) ;
# sans git, ni branche ni date. Les numéros de version de main restent ceux des releases (voir CLAUDE.md).
suffixe=
if [ -n "$branch" ] && [ "$branch" != HEAD ] && [ "$branch" != main ]; then suffixe=" ($branch)"; fi
date=$(TZ=Europe/Paris git log -1 --format=%cd --date=format-local:'%d/%m/%Y %H:%M' 2>/dev/null || true)
if [ -n "$date" ]; then suffixe="$suffixe – $date"; fi
if [ -n "$suffixe" ]; then
  sed -i "s|Version expérimentale \([0-9.]*\)</span>|Version expérimentale \1$suffixe</span>|g" dist/index.html
  grep -q "Version expérimentale [0-9.]*$suffixe</span>" dist/index.html  # filigrane introuvable : construction en échec plutôt que muette
fi
# Favicon propre à la branche birdeye (faucon) : index.html garde l'équerre, une fusion dans main ne l'emporte pas
if [ "$branch" = birdeye ]; then
  sed -i 's|href="src/favicon.svg"|href="src/faucon.svg"|' dist/index.html
  grep -q 'href="src/faucon.svg"' dist/index.html  # lien introuvable : construction en échec plutôt que muette
fi
version=$(git rev-parse --short HEAD 2>/dev/null || true)
if [ -z "$version" ] && [ -n "${WORKERS_CI_COMMIT_SHA:-}" ]; then
  version=$(printf '%.7s' "$WORKERS_CI_COMMIT_SHA")
fi
build_date=$(TZ=Europe/Paris date +'%d/%m/%Y à %H:%M')
build_label="Build ${version:-local}"
if [ -n "$branch" ] && [ "$branch" != HEAD ] && [ "$branch" != main ]; then build_label="$build_label ($branch)"; fi
sed -i -e "s|<p id=\"info-build\">[^<]*</p>|<p id=\"info-build\">$build_label</p>|" \
  -e "s|<p id=\"info-build-date\">[^<]*</p>|<p id=\"info-build-date\">$build_date</p>|" dist/index.html
grep -F -q "<p id=\"info-build\">$build_label</p>" dist/index.html
grep -F -q "<p id=\"info-build-date\">$build_date</p>" dist/index.html
# Version dans l'adresse des fichiers : après une mise en ligne, un visiteur ne mêle pas d'anciens fichiers (cache) aux nouveaux.
# Balise version-fichiers (lue par src/calcul.js pour les .py et le worker), ?v= sur le <script type="module" src="src/app.js"> et les
# <link href="src/…">, et import map (modules ES : leurs « import "./x.js" » n'ont pas de ?v=) qui associe « ./src/x.js » à « ./src/x.js?v=… »
# pour chaque src/*.js sauf app.js (point d'entrée, déjà versionné) et les workers (versionnés par leur appelant) ; les adresses des CDN ne changent pas. Sans git : rien (les fichiers restent sans ?v=).
if [ -n "$version" ]; then
  carte=
  for f in dist/src/*.js; do
    nom=$(basename "$f")
    case "$nom" in app.js|init.js|worker-calcul.js|worker-nuage.js|worker-dessus.js) continue ;; esac
    carte="$carte\"./src/$nom\":\"./src/$nom?v=$version\","
  done
  carte=${carte%,}
  sed -i "s|<script type=\"importmap\">{\"imports\":{}}</script>|<script type=\"importmap\">{\"imports\":{$carte}}</script>|" dist/index.html
  grep -q "\"./src/carte.js\":\"./src/carte.js?v=$version\"" dist/index.html  # import map introuvable : construction en échec plutôt que muette
  sed -i -e "s|<meta name=\"version-fichiers\" content=\"\">|<meta name=\"version-fichiers\" content=\"$version\">|" \
    -e "s|\(<script [^>]*src=\"src/[^\"?]*\)\"|\1?v=$version\"|g" \
    -e "s|\(<link [^>]*href=\"src/[^\"?]*\)\"|\1?v=$version\"|g" dist/index.html
  grep -q "content=\"$version\"" dist/index.html  # balise introuvable : construction en échec plutôt que muette
  grep -q "src=\"src/init.js?v=$version\"" dist/index.html
  grep -q "src=\"src/app.js?v=$version\"" dist/index.html
  hash_empty=$(printf '%s' '{"imports":{}}' | openssl dgst -sha256 -binary | openssl base64 -A)
  hash_map=$(printf '%s' "{\"imports\":{$carte}}" | openssl dgst -sha256 -binary | openssl base64 -A)
  sed -i "s|'sha256-$hash_empty'|'sha256-$hash_map'|g" dist/_headers
  grep -F -q "'sha256-$hash_map'" dist/_headers
fi
