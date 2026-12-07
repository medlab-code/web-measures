---
trigger: always_on
description: Priorité à CodeGraph MCP (codegraph_explore) pour explorer le code JS/Python et évaluer le rayon d'impact avant édition.
---

# Utilisation de CodeGraph (`codegraph_explore`)

Lorsque le serveur MCP `codegraph` (`codegraph_explore`) est disponible dans la session, l'utiliser en priorité (avec `projectPath` pointant sur la racine du dépôt) avant toute boucle `grep` + `read_file` pour :

- **Explorer et localiser** le code JavaScript et Python (`src/`, `py/`, `tests/`).
- **Tracer un flux multi-fichiers** entre plusieurs fonctions ou modules (callbacks et appels indirects compris).
- **Diagnostiquer un bug ou préparer un refactoring** en inspectant la source et le rayon d'impact (*blast radius* : appelants et tests concernés) avant toute modification.

Conserver `read_file` / `grep` pour :

- Les fichiers non indexés dans le graphe (`index.html`, `src/style.css`, `docs/`, `README.md`, `tests/*.html`, `tools/*.sh`, fichiers JSON/config).
- Vérifier un fichier tout juste modifié si CodeGraph signale qu'une resynchronisation d'index est en attente.

CodeGraph sert à la compréhension et à l'analyse d'impact : valider systématiquement les modifications avec les outils du projet (`biome lint`, `ruff check`, `node --test`, `unittest`, `tools/essais.sh`, Chrome MCP).
