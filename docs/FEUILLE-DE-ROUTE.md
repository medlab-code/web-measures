<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Feuille de route

Date : 08/12/2026, mise à jour le 11/12/2026. Statut de chaque point : fait, en cours ou à faire.

## État au 11/12/2026

- Calage par campagne (#77), ajustement commun et hauteur par parallaxe : **clos**. L'outil de calage est fait et a
  produit des fiches par journée, mais leur résultat est inférieur au calcul par les raccords, qui reste la méthode de
  référence de la vue du dessus (point E tranché : la page ne passe pas à la fiche). Texte détaillé, constats et
  résultats : [analyses/CALAGE-HISTORIQUE.md](analyses/CALAGE-HISTORIQUE.md).
- Cœur Rust : étapes 0 à 3 fusionnées dans `dev` (5cce9a8) ; arrêté là, repris seulement pour une application de
  bureau (Qt, iced ou egui).
- Feuille de route arrêtée le 11/12/2026 : plus rien en cours.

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
