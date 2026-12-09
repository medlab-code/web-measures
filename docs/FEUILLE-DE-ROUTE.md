<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Feuille de route

Date : 08/12/2026, mise à jour le 09/12/2026. Statut de chaque point : fait, en cours ou à faire.

## État au 09/12/2026

- Le calage par séquence est **fait et validé** : l'auteur a vérifié sur le site dev (09/12/2026) les fiches par séquence des 23/06, 24/06, 10/07 et 11/07/2025, écrites dans `donnees/profils-campagnes.json` (84bb146).
- Le tangage par raccord photo par photo de `tools/calage-campagne.py` est abandonné (non fiable) ; le tangage et le roulis viennent de l'ajustement commun (`tools/ajustement_fenetre.py`).
- **Passe sur la campagne 2025 entière** : après les corrections de méthode (section 2), la nuit du jeudi 10 au vendredi 11/12/2026 si elles sont prêtes, sinon reportée (décision de l'auteur).

## 1. Outil de calage par campagne (#77) : état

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

**À faire** :

- campagne 2025 entière par `--by-sequence`, à lancer la nuit du jeudi 10 au vendredi 11/12/2026 (section 2) ;
- intégrer l'ajustement commun dans `tools/calage-campagne.py` ;
- caler les seuils provisoires sur les décomptes du rapport.

## 2. Raccords : ajustement commun sur une fenêtre de photos (proposition du 08/12/2026)

### Mécanisme actuel

Il est dans `alignJoin` (`src/dessus-cv.js`) et `learnPitch` (`src/dessus.js:842`). Pour chaque voisine, une pose à 6 termes (décalages avant et gauche, tangage, lacet, échelle, roulis) est ajustée sur des correspondances de blocs. Le tangage est lu indirectement sur la pente du terme d'échelle en fonction de la position de la voisine : échelle = e + 0,9·δ·a/H.

### Problèmes

1. **Lecture indirecte** : l'échelle absorbe aussi l'erreur de hauteur, le relief mal modélisé et le tangage déjà porté par l'autre terme ; le 0,9 est empirique.
2. **Sol plan** : le bombement et le dévers réels de la chaussée déforment l'image selon la distance, comme un tangage ; d'où le besoin d'écarter les forts dévers.
3. **Lecture par photo** : il faut au moins un raccord accepté devant et un derrière (écart d'au plus 5 cm) ; les lectures manquent souvent (2 sur 20 le 24/06/2025).
4. **Circularité** : chaque voisine est projetée avec un tangage issu des lectures précédentes ; il faut plusieurs passes et les erreurs se propagent.

### Proposition

1. Prendre une fenêtre de 5 à 7 photos consécutives (25 à 35 m), avec les correspondances entre toutes les paires qui se recouvrent (bases d'environ 5 et 10 m), devant et derrière.
2. Inconnues communes à la fenêtre : tangage et roulis du montage (constants sur une journée d'après les études). Par photo : petit décalage GPS (a priori ± 3 cm) et cap (± 0,5°). La hauteur est fixée (parallaxe ou profil).
3. Modèle direct : chaque point du sol apparié est le croisement des deux rayons avec le relief LiDAR HD réel (grille de 1 m, et non un plan) ; moindres carrés robustes sur l'écart des points au sol. Le tangage est explicite dans la projection : plus de terme d'échelle ni de 0,9.
4. Hauteur et tangage séparés par leur signature : une erreur de hauteur agrandit tout uniformément, une erreur de tangage croît avec la distance. Avec des points de 4 à 10 m et deux longueurs de base, ils se séparent. L'ajustement donne son incertitude (covariance) et refuse une fenêtre mal conditionnée (points d'un seul côté, peu d'étendue en distance).
5. Correspondances sûres : vérification aller-retour (A→B puis B→A), corrélation minimale, HD dans l'outil, au-delà de 10 m écarté (flou).
6. Par journée : médiane pondérée des fenêtres, avec un contrôle indépendant par le tangage lu sur les lignes de marquage (`learnLines`, déjà dans la page).
7. Validation sur les photos de mire (flèches de 6,00 m, passages piétons) avant tout usage.

### Gains attendus (à mesurer)

Une mesure par fenêtre au lieu de rares photos ; moins de biais dû au bombement ; tangage et roulis stables parce que communs ; incertitude calculée.

### Étapes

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
   Fait : `tools/ajustement_fenetre.py --by-sequence --day AAAA-MM-JJ [--day …] --out DOSSIER` (fenêtres réparties sur toute la longueur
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
2. Comparaison avec la méthode actuelle et avec la vue du dessus sur le 24/06/2025, puis sur les mires.
3. Si la validation est bonne : portage dans la vue du dessus (`src/dessus-cv.js`).

### Suite planifiée (révisée le 09/12/2026 : corriger les méthodes avant de lancer, décision de l'auteur)

1. D'abord les améliorations A, B (diagnostic), C, D et G (fenêtre courte) de la sous-section « Améliorations de méthode » ci-dessous.
2. Si B débouche sur un modèle de décalage des objectifs réalisable rapidement, l'intégrer avant la passe.
3. Puis passe `--by-sequence` sur toutes les journées de la campagne 2025, la nuit du jeudi 10 au vendredi 11/12/2026 si les corrections sont prêtes, sinon reportée ; une passe à la fois.
4. Recalculer les 4 journées déjà validées (23/06, 24/06, 10/07, 11/07/2025) avec la nouvelle méthode et les comparer aux fiches validées.
5. Relire les reposes détectées et les séquences insuffisantes ; écrire les fiches dans `donnees/profils-campagnes.json` sur dev ; faire vérifier par l'auteur quelques photos par véhicule sur le site dev.

Plus tard : Clio 2026 ; intégrer l'ajustement dans `tools/calage-campagne.py` ; éventuellement le porter dans la page (`src/dessus-cv.js`).

### Enseignements des premiers essais (09/12/2026)

1. **Un raccord seul ne suffit pas pour le tangage** : tangage et hauteur se compensent (2 cm de hauteur donnent jusqu'à 1,5° de tangage). Il faut des points de sol à plusieurs distances, sur plusieurs photos (fenêtre). Le tangage lu photo par photo dans la page (`learnPitch`) a la même structure et est probablement bruité.
2. **La caméra change à chaque pose** (ventouses, refixée chaque jour), pas en cours de journée : une fiche par pose (en pratique par journée), hauteur par véhicule.
3. **Hauteur « utile » environ 2 % sous la hauteur physique** (Clio 1,90 m contre 1,94 m ; Captur 2,04 m contre 2,055 m), cohérente avec les mires du 03/12 (longueurs +2,5 % avec les anciennes fiches) ; c'est elle qui rend les mesures justes ; cause de l'écart inconnue.
4. **Le roulis reste faible** : dispersion de 0,3 à 0,7° entre fenêtres, utilisable en moyenne par journée seulement, sans référence indépendante. Les incertitudes internes sont optimistes : seule la dispersion entre fenêtres compte.

### Améliorations de méthode, à faire AVANT la passe sur la campagne entière

Dans l'ordre.

**A. Garder les observations brutes en cache** (nouveau, décidé le 09/12/2026)

- Avant : le cache `fenetres.jsonl` ne garde que les résultats ajustés.
- Problème : tout changement de méthode oblige à refaire les rendus et les appariements (le plus long).
- Gain : correspondances (directions dans i et j, paires, poses initiales, relief local) gardées par fenêtre ; un changement de modèle se réajuste en minutes sur toute la campagne.

**B. Cause du plancher d'écart (8 à 17 cm en réel, 0,4 cm en synthèse)**

- Avant et problème : erreur de modèle, pas du bruit ; piste principale : caméra à plusieurs objectifs dont les centres ne coïncident pas (jonctions du panorama) ; ce serait aussi la cause du roulis bruité et peut-être de l'écart de 2 % de hauteur.
- Gain : résidus tracés selon l'azimut dans le panorama ; s'ils se groupent aux jonctions, modéliser le décalage par objectif.

**C. Second tour à hauteur fixée**

- Avant : hauteur libre par fenêtre, mise en commun après coup.
- Problème : la compensation tangage/hauteur reste dans chaque fenêtre.
- Gain : tangage et roulis réajustés à la hauteur du véhicule, plus resserrés.

**D. Vitesse**

- Avant : 20 à 40 min par journée, fenêtres l'une après l'autre.
- Problème : environ 40 journées en 2025, soit 15 à 25 h, ce qui ne tient pas dans une nuit.
- Gain : fenêtres en parallèle sur les cœurs, 6 à 8 fenêtres par séquence (suffisant pour une moyenne à la journée), reprise par le cache : 4 à 6 h.

**E. Page : faire confiance à la fiche issue de l'ajustement plutôt qu'au raccord photo par photo** (À DÉCIDER par l'auteur : change le comportement de la page)

- Avant : la vue du dessus apprend son tangage sur les raccords de chaque photo.
- Problème : écarts d'environ 0,4° avec l'outil sur 2 photos sur 3, alors que les fiches sont à ± 0,05°.
- Gain : vue du dessus stable ; raccords gardés comme contrôle.

**F. Référence pour le roulis**

- Avant : aucune référence indépendante du roulis ; la période des bandes de passage piéton (intervalles parfois de 0,70 m) est trop irrégulière.
- Problème : le roulis n'est ni contrôlable ni calable (dispersion de 0,3 à 0,7°).
- Gain : mesurer la largeur des bandes de passage (0,50 m) plutôt que leur période, deux côtés sur la photo voisine ; ou noter les corrections faites à la main avec l'outil de calage visuel comme référence.

**G. Petits défauts**

- Avant : séquence courte sans fenêtre (`a3b60bcb-34d3-4c7f-939a-80956abccac7`, 25 photos) ; part du dévers dans le roulis (`lidar_roll`, 70 %) jamais mesurée ; la page a une fois chargé une autre photo que celle demandée (`8625c7ff-90c1-4865-b936-fd8952ac908f` au lieu de `74788e6e-5845-4d46-a837-cdb9d8b819f3`).
- Problème : la séquence de 25 photos est perdue pour l'ajustement ; la part du dévers peut fausser le roulis ; la cause du chargement d'une autre photo est inconnue.
- Gain : fenêtre plus courte pour les séquences courtes ; mesure de la part du dévers ; cause du chargement à chercher.

### Version réduite possible en attendant

Regrouper sur toute la journée les mesures d'échelle de tous les raccords (le tangage du montage est commun) et remplacer le plan par la grille LiDAR HD. Cela règle déjà le manque de lectures.

## 3. Hauteur par parallaxe : pistes

- **Fait** : 36 paires (k+1, k+2), diagnostic des échecs par cause.
- **Constats du 24/06/2025** : 22 échecs sur 36 : 9 dus aux ombres ou au contraste, 7 à une corrélation inférieure à 0,25, 6 à l'absence de convergence.
- **À faire** si les corrélations faibles dominent : images HD pour la parallaxe (sol plus net, calcul plus lent).

## 4. Précision RTK (#88)

**Fait** (028a6df, 25d6d54) : `VERIFIED_ACCURACY` à 0,10 m pour la position horizontale ; `VERIFIED_VERTICAL_ACCURACY` à 0,15 m pour l'altitude GPS (dérive verticale de ± 10 à 15 cm au fil d'une journée), utilisée pour la hauteur de chute sous un pont.

## 5. Carte détachée (#102)

**Fait** (d775b72, b806789) ; ticket fermé.
