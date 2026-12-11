<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Calculs des mesures

Ce document explique, mode par mode, comment l'application calcule ce qu'elle affiche, avec
les seuils retenus et ce qui limite la précision. Le mode d'emploi est dans le
[guide](GUIDE.md) (« Utilisation »), et les essais chiffrés dans sa partie « Précision ».
Les calculs de base (triangulation, inclinaison, vérification RTK) sont
détaillés dans [`MESURES.md`](MESURES.md), sections 0, 2.7,
4.4 et 6.1 bis. Ici, ils sont résumés. Les calculs propres à l'application (pont, « Profils »,
analyse fine, relevé) sont décrits en entier.

Code : cœur de calcul dans `py/core/` (tests : `tests/coeur/`), calculs propres à
l'application dans `py/web_app.py` (chutes et dévers : `py/web_chutes.py`), analyse fine du nuage dans `src/nuage.js`, dessin du profil
dans `src/profil.js`.

## Sommaire

- [1. Ce qui sert à tous les modes](calculs/01-communs.md) (241 lignes)
  - [1. Ce qui sert à tous les modes](calculs/01-communs.md#1-ce-qui-sert-à-tous-les-modes)
  - [1.1 D'un clic à une visée](calculs/01-communs.md#11-dun-clic-à-une-visée)
  - [1.2 Position vérifiée (voyant RTK)](calculs/01-communs.md#12-position-vérifiée-voyant-rtk)
  - [1.3 Inclinaison de la photo](calculs/01-communs.md#13-inclinaison-de-la-photo)
  - [1.4 Terrain](calculs/01-communs.md#14-terrain)
  - [1.5 Profils de campagne datés (#70)](calculs/01-communs.md#15-profils-de-campagne-datés-70)
- [2 à 7 : point triangulé, hauteur, relevé, hauteur de chute sur un pont](calculs/02-point-hauteur-releve-pont.md) (216 lignes)
  - [2. Point triangulé](calculs/02-point-hauteur-releve-pont.md#2-point-triangulé)
  - [3. Hauteur d'un objet](calculs/02-point-hauteur-releve-pont.md#3-hauteur-dun-objet)
  - [3.1 Pied posé sur un cercle au sol (une seule photo RTK)](calculs/02-point-hauteur-releve-pont.md#31-pied-posé-sur-un-cercle-au-sol-une-seule-photo-rtk-81)
  - [4. Largeur perpendiculaire à la chaussée (retirée)](calculs/02-point-hauteur-releve-pont.md#4-largeur-perpendiculaire-à-la-chaussée-retirée)
  - [5. Mesure libre (retirée)](calculs/02-point-hauteur-releve-pont.md#5-mesure-libre-retirée)
  - [6. Relevé d'objets](calculs/02-point-hauteur-releve-pont.md#6-relevé-dobjets)
  - [6.1 Cadastre (mini-carte)](calculs/02-point-hauteur-releve-pont.md#61-cadastre-mini-carte)
  - [7. Hauteur de chute sur un pont](calculs/02-point-hauteur-releve-pont.md#7-hauteur-de-chute-sur-un-pont)
- [8 (8.1 à 8.7) : profil en travers](calculs/03-profil-en-travers.md) (189 lignes)
  - [8. « Profils » : profil en travers](calculs/03-profil-en-travers.md#8--profils---profil-en-travers)
  - [8.1 Profils lus](calculs/03-profil-en-travers.md#81-profils-lus)
  - [8.2 Bord de la chaussée](calculs/03-profil-en-travers.md#82-bord-de-la-chaussée)
  - [8.3 Chaussées séparées et séparateur](calculs/03-profil-en-travers.md#83-chaussées-séparées-et-séparateur)
  - [8.4 Chute et dévers](calculs/03-profil-en-travers.md#84-chute-et-dévers)
  - [8.5 Eau](calculs/03-profil-en-travers.md#85-eau)
  - [8.6 Caméra](calculs/03-profil-en-travers.md#86-caméra)
  - [8.7 Dévers de la plateforme](calculs/03-profil-en-travers.md#87-dévers-de-la-plateforme)
- [8.8 : largeur dans la visionneuse](calculs/04-largeur-visionneuse.md) (122 lignes)
  - [8.8 Largeur dans la visionneuse (expérimental ; ex-« Bords sur la photo »)](calculs/04-largeur-visionneuse.md#88-largeur-dans-la-visionneuse-expérimental--ex--bords-sur-la-photo-)
- [9 à 12 : pente en long, analyse fine, accélération, récapitulatif de la précision](calculs/05-pente-lidar-precision.md) (159 lignes)
  - [9. « Profils » : pente en long](calculs/05-pente-lidar-precision.md#9--profils---pente-en-long)
  - [10. Analyse fine : nuage LiDAR HD](calculs/05-pente-lidar-precision.md#10-analyse-fine--nuage-lidar-hd)
  - [11. Accélération latérale et vitesse max ARP (fonction retirée)](calculs/05-pente-lidar-precision.md#11-accélération-latérale-et-vitesse-max-arp-fonction-retirée)
  - [12. Récapitulatif de la précision](calculs/05-pente-lidar-precision.md#12-récapitulatif-de-la-précision)
- [Vue du dessus](calculs/06-vue-du-dessus.md) (214 lignes)
  - [Vue du dessus (essai, branche `birdeye`)](calculs/06-vue-du-dessus.md#vue-du-dessus-essai-branche-birdeye)
  - [Écart d'échelle en long et en travers : essai sur marquages réels (03/12/2026)](calculs/06-vue-du-dessus.md#écart-déchelle-en-long-et-en-travers--essai-sur-marquages-réels-03122026)
