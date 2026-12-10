<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Calage par campagne : historique clos

Texte déplacé mot pour mot de [../FEUILLE-DE-ROUTE.md](../FEUILLE-DE-ROUTE.md) le 09/12/2026 (économie de tokens, #103). L'état courant et les priorités restent dans la feuille de route.

## Section 1 : outil de calage par campagne (#77), parties faites (état au 09/12/2026)

**Fait** (commits f31d25d, 20e6ee2, f6f934f, 13c7795) :

- profils rangés dans `donnees/profils-campagnes.json`, outil `tools/calage-campagne.py` ;
- valeurs non mesurées reprises de la fiche (champ `unmeasured`) ;
- noms de contour = clés de `VEHICLE_OUTLINES` (`KNOWN_OUTLINES`) ;
- parallaxe avec la pente LiDAR HD et le tangage du profil, sur toutes les séquences et toutes les photos ;
- contour retiré de la discrimination des véhicules (le 23/06/2025, une même Clio était coupée à tort par le contour) ;
- filtres de zones douteuses : ombres et contraste, carrefours, îlots, giratoires et bretelles de la BD TOPO, pente et dévers, virages ;
- 36 paires de parallaxe par groupe (k+1 et k+2) ;
- tangage sur les raccords (portage simplifié de `learnPitch`) ;
- roulis du montage par symétrie du contour (refait : le code de l'étude du 28/11 était perdu).

**Constats du 24/06/2025 (Captur bleu)** (état au 09/12/2026 : la hauteur par parallaxe tient, 2,05 m ± 0,11 le 24/06 ; le tangage par raccord photo par photo est **non fiable**, car très sensible à la hauteur, jusqu'à 1,5° pour 2 cm d'écart ; il est remplacé, pour le tangage et le roulis, par l'ajustement commun de la section 2) :

- hauteur 2,04 m ± 0,12 (14 paires) pour 2,07 m attendu ;
- tangage −0,27° sur 2 photos pour +0,2° attendu (signe suspect) ;
- roulis du montage +0,06° ± 0,66 pour −0,4° attendu (étude) ;
- verticales : aucune mesure ;
- filtres de pente trop sévères (60 % de la route ordinaire écartée) : passés à 5 % de dévers et 6 % de pente.

**Abandonné** : comparaison du tangage de l'outil avec celui de la vue du dessus sur des photos du 24/06 (signe, et coefficient 2 contre 0,9), devenue sans objet avec l'ajustement commun.

**Fait depuis** (09/12/2026) : journées du 23/06, 24/06, 10/07 et 11/07/2025 relancées par l'ajustement commun ; contrôle par les mires (voir section 2) ; profil par séquence, la caméra étant refixée à chaque pose.


## Section 2, étapes, point 1 : état de l'ajustement commun (08 et 09/12/2026)

1. Dans l'outil (Python, numpy), hors de la page : module séparé, tests synthétiques (en cours depuis le 08/12/2026).
   État du 08/12/2026 : `tools/ajustement_fenetre.py` fait (tangage, roulis, hauteur libre en option, relief LiDAR HD). Zone d'appariement
   portée à 4 à 15 m (2 200 observations par fenêtre au lieu de 160), corrélation minimale 0,4, paires à 2 à 16 m. Refus ajoutés :
   incertitude du roulis au-dessus de 0,5°, écart quadratique au-dessus de 10 cm. Le roulis est rendu dans la convention des fiches
   (positif : véhicule penché à droite), vérifié par un test. Reste : l'écart quadratique réel plafonne vers 10 à 20 cm (médiane des
   résidus 10 cm, même à forte corrélation), donc le seuil de 10 cm refuse presque toutes les fenêtres réelles ; cause à chercher.
   État du 08/12/2026 (soir) : seuil porté à 13 cm (plancher réel de 8 à 17 cm, cause inconnue). Sur 20 fenêtres, 17 à 18 retenues par journée :
   23/06/2025 tangage +0,69° (écart-type 0,11), roulis +0,56° (0,59), hauteur 1,894 m ; 24/06 +0,40° / +0,75° (0,57) / 2,026 m ; 10/07 -0,20° /
   +0,45° / 2,047 m. La dispersion entre fenêtres (roulis 0,4 à 0,6°) est l'incertitude réelle ; les sigma par fenêtre sont internes, optimistes.
   Le tangage varie d'un jour à l'autre pour un même véhicule (Captur : +0,40° le 24/06, -0,08° le 07/07, -0,20° le 10/07, -0,82° le 11/07).
   Contrôle par les passages piétons (`tools/echelle_passages.py`, testé) : la mesure automatique des bandes n'est fiable que sur une
   minorité de photos (5 sur 34 avec au moins un côté exploitable : passages de carrefour, intervalle de 1,2 m au lieu de 1,0 m sur d'autres) ;
   échelle moyenne fiche environ 1,02, ajustement environ 1,00 sur 3 photos : indice, pas une preuve.
   Pose à la main et profil par séquence (09/12/2026) : l'auteur précise que la caméra CD21 est posée à la main sur le toit par des
   ventouses triples, sans calage précis, et refixée probablement chaque jour : la hauteur en dépend peu (Clio environ 1,89 m, Captur
   environ 2,04 m, à 1 ou 2 cm près), le tangage et le roulis changent à chaque pose. Le profil utile est donc par séquence, pas par date.
   Fait : `tools/ajustement_fenetre.py --by-sequence --day AAAA-MM-JJ [--day …] --out DOSSIER [--jobs 3]` (journées en parallèle depuis le 10/12/2026 ; fenêtres réparties sur toute la longueur
   de chaque séquence, min(12, longueur / 35 m) visées et au moins 4 ; séquence « insuffisante » sous 4 fenêtres retenues : valeur de la
   journée, à défaut la fiche ; hauteur mise en commun par véhicule ; repose détectée si |Δtangage| > max(0,15°, 3·√(e1²+e2²)) ou
   |Δroulis| > max(0,4°, …) entre séquences successives, regroupement des séquences compatibles). Sortie : `sortie.md` et
   `propositions-sequences.json` (fiches à clé `sequences`, vérifiées par `check_profiles`, jamais écrites dans
   `donnees/profils-campagnes.json`). Testé sans réseau (`tests/test_ajustement_fenetre.py`). Passes réelles du 09/12/2026 (4 jours, 17 séquences de 10 photos ou plus, 12 fenêtres retenues par séquence en général,
   environ 40 min par jour) : tangage stable dans une journée (Clio +0,72 à +0,78° le 23/06 ; Captur bleu +0,33° le 24/06 ; bicolore
   -0,08 à -0,24° le 10/07 et -0,81 à -0,90° le 11/07), donc une seule pose par jour pour le tangage ; roulis dispersé (écart-type
   entre fenêtres 0,3 à 0,7°) : le détecteur de repose (seuil 0,4°) coupe 2 fois le 23/06 et 1 fois le 10/07 sur le roulis seul, sans
   saut de tangage, ce qui est plus probablement du bruit que des reposes. Hauteur par véhicule : Clio 1,901 m (76 fenêtres), Captur
   bleu 2,017 m (12), bicolore 2,041 m (145), écart-type 2 cm. Sept fiches proposées (`propositions-sequences.json`), acceptées par
   `check_profiles`, non intégrées. Reste : décider du seuil de roulis, intégrer les fiches, contrôler sur les passages piétons.
   Décision de l'auteur (09/12/2026) : repose détectée sur le tangage seul (|Δtangage| > max(0,15°, 3·√(e1²+e2²))), roulis du groupe =
   moyenne pondérée de toutes les fenêtres retenues du groupe, avec l'erreur de la moyenne. Passe commune relancée (cache de fenêtres,
   sans nouvel ajustement) sur les 4 jours : un seul groupe par jour, aucune repose. Groupes : Clio 23/06 (7 séquences, 76 fenêtres,
   tangage +0,74°, roulis +0,60° ± 0,05), Captur bleu 24/06 (1 séquence, +0,33° / +0,59° ± 0,14), bicolore 10/07 (7 séquences, 72
   fenêtres, -0,13° / +0,48° ± 0,05) et 11/07 (7 séquences, 73 fenêtres, -0,83° / +0,74° ± 0,06). Fiches des 4 journées appliquées dans
   `donnees/profils-campagnes.json` sur la branche dev (tangage et roulis arrondis à 0,05°, hauteur Clio 1,90 m, Captur 2,04 m, sigma
   de roulis 0,3° au moins, de tangage 0,1° au moins) ; à vérifier par l'auteur avec son outil de calage visuel.
   Constat de fond (auteur, 09/12/2026) : caméra posée à la main par ventouses triples et refixée chaque jour ; la hauteur est stable par
   véhicule, le tangage et le roulis changent à chaque pose, d'où des fiches par séquence ou par journée. Le tangage est stable dans une
   journée (au plus 0,06° entre séquences) et change d'un jour à l'autre (Captur bicolore -0,15° le 10/07, -0,85° le 11/07) ; le roulis par
   séquence est bruité (0,3 à 0,7° entre fenêtres) et n'est utilisable que moyenné sur la journée. Hauteur par véhicule : Clio 1,90 m,
   Captur 2,04 m (fiches précédentes 1,93 et 2,07), en accord avec l'essai des mires du 03/12 (échelle +2,5 % avec les anciennes fiches).
   Contrôle par les passages piétons (`tools/echelle_passages.py`, cc18d8d) : trop pauvre (5 photos sur 34 mesurables ; échelle moyenne
   1,042 puis 1,003 sur 3 photos ; gauche et droite non contrôlables) ; la vérification se fait par l'outil de calage visuel de l'auteur.
   **Validé le 09/12/2026** : l'auteur a vérifié les fiches par séquence des 4 journées sur le site dev (84bb146).
   Plancher d'écart robuste de 8 à 17 cm, cause inconnue (pistes : assemblage du panorama, MNT, objets au sol).

## Section 3 : hauteur par parallaxe, parties faites (24/06/2025)

- **Fait** : 36 paires (k+1, k+2), diagnostic des échecs par cause.
- **Constats du 24/06/2025** : 22 échecs sur 36 : 9 dus aux ombres ou au contraste, 7 à une corrélation inférieure à 0,25, 6 à l'absence de convergence.
