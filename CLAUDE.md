# Mesures Panoramax (web-measures) — notes pour Claude Code

@AGENTS.md

## Propre à Claude Code

- Délégation : règle de l'auteur dans `~/.claude/CLAUDE.md` (seuil du 09/12/2026). Exception : une correction
  ambiguë (corriger le code ou l'essai, cause incertaine, plusieurs lectures possibles) se fait dans la session
  principale, sans sous-agent.
- Consigne d'un sous-agent : citer les règles d'`AGENTS.md` utiles (français, SPDX, un seul essai à la fois) et une
  limite de longueur du rapport.
- Serveur local de travail (port 8765) lancé et arrêté par les hooks de session de `.claude/settings.local.json`.
- Priorité du dépôt : à définir par l'auteur (voir `docs/FEUILLE-DE-ROUTE.md`).
