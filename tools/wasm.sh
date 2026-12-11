#!/bin/sh
# SPDX-FileCopyrightText: 2026 Cédric COCHART
# SPDX-License-Identifier: GPL-2.0-or-later
#
# Compile le cœur de calcul Rust (rust/) en WebAssembly et met le résultat dans src/wasm/.
# Décision (docs/COEUR-RUST.md) : le .wasm est compilé en local et gardé dans le dépôt ; le site reste statique,
# sans compilation au déploiement.
#
#   tools/wasm.sh            # cargo build --release, wasm-bindgen (--target web), wasm-opt -O3, empreinte des sources
#   tools/wasm.sh --verifier # compare l'empreinte des sources Rust à src/wasm/sources.sha256 (lefthook, essais.sh rust)
set -eu

racine=$(cd "$(dirname "$0")/.." && pwd)
cd "$racine"
if ! command -v cargo > /dev/null 2>&1 && [ -f "$HOME/.cargo/env" ]; then
  # shellcheck disable=SC1091
  . "$HOME/.cargo/env"
fi

# Empreinte : sha256 de la liste triée des sha256sum de tous les fichiers de rust/ hors rust/target/.
empreinte() {
  find rust -path rust/target -prune -o -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | LC_ALL=C sort | sha256sum | cut -d' ' -f1
}

if [ "${1:-}" = "--verifier" ]; then
  if [ ! -f src/wasm/sources.sha256 ] || [ "$(empreinte)" != "$(cat src/wasm/sources.sha256)" ]; then
    echo "src/wasm/ ne correspond plus aux sources Rust : lancer tools/wasm.sh" >&2
    exit 1
  fi
  echo "src/wasm/ correspond aux sources Rust."
  exit 0
fi
[ $# -eq 0 ] || { echo "Usage : tools/wasm.sh [--verifier]" >&2; exit 2; }

if ! command -v wasm-opt > /dev/null 2>&1; then
  echo "wasm-opt manque : installer binaryen : sudo dnf install binaryen" >&2
  exit 1
fi

(cd rust && cargo build --release --target wasm32-unknown-unknown -p mesures-wasm)
wasm-bindgen --target web --out-dir src/wasm --no-typescript \
  rust/target/wasm32-unknown-unknown/release/mesures_wasm.wasm
wasm-opt -O3 --enable-simd src/wasm/mesures_wasm_bg.wasm -o src/wasm/mesures_wasm_bg.wasm

# En-tête SPDX en tête du JavaScript généré
{
  printf '%s\n%s\n' '// SPDX-FileCopyrightText: 2026 Cédric COCHART' '// SPDX-License-Identifier: GPL-2.0-or-later'
  cat src/wasm/mesures_wasm.js
} > src/wasm/mesures_wasm.js.tmp
mv src/wasm/mesures_wasm.js.tmp src/wasm/mesures_wasm.js

empreinte > src/wasm/sources.sha256
echo "mesures_wasm_bg.wasm : $(wc -c < src/wasm/mesures_wasm_bg.wasm) octets"
