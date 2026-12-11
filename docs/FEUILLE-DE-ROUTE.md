<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

# Feuille de route

Date : 08/12/2026, mise à jour le 10/12/2026. Statut de chaque point : fait, en cours ou à faire.

## État au 09/12/2026

- Le calage par séquence est **fait et validé** : l'auteur a vérifié sur le site dev (09/12/2026) les fiches par séquence des 23/06, 24/06, 10/07 et 11/07/2025, écrites dans `donnees/profils-campagnes.json` (84bb146).
- Le tangage par raccord photo par photo de `tools/calage-campagne.py` est abandonné (non fiable) ; le tangage et le roulis viennent de l'ajustement commun (`tools/ajustement_fenetre.py`).
- **Passe sur la campagne 2025 entière** : après l'essai réel des tuiles, D (vitesse) et la collecte des fenêtres en courbe ; le reste (C, termes dynamiques, roulis général) se fait ensuite par `--refit` sur les observations en cache (ordre révisé le 10/12/2026, décision de l'auteur).
- 10/12/2026 : A (observations en cache, `--refit`) et B (écarts selon l'azimut) faits (f9bd9d9) ; images en bande de tuiles HD, cache compacté (41 → 19 Go) ; part du dévers mesurée et portée à 1,0, fiches réajustées (ab666b2).

## 1. Outil de calage par campagne (#77) : état

Historique détaillé de cette section (faits, constats, résultats des passes) : [analyses/CALAGE-HISTORIQUE.md](analyses/CALAGE-HISTORIQUE.md).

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

1. Fait : `tools/ajustement_fenetre.py` (ajustement commun, option `--by-sequence`), fiches par séquence des 23/06, 24/06, 10/07 et 11/07/2025 validées par l'auteur le 09/12/2026 (84bb146). Résultats détaillés dans l'archive.
2. Comparaison avec la méthode actuelle et avec la vue du dessus sur le 24/06/2025, puis sur les mires.
3. Si la validation est bonne : portage dans la vue du dessus (`src/dessus-cv.js`).

### Suite planifiée (révisée le 10/12/2026, décision de l'auteur)

Principe : grâce à A, tout ce qui ne change que le modèle se refait après la passe par `--refit` (minutes, sans images) ; seul ce qui touche au téléchargement ou au choix des fenêtres doit être prêt avant.

1. Essai réel du chargement en tuiles (`--bande`) sur une petite séquence, dans un cache vide à part.
2. D (vitesse) : mesurer où part le temps et accélérer ce qui domine.
3. Fenêtres en courbe (virage > 3°) : calculer et garder leurs observations sans les compter dans les fiches, pour mesurer plus tard l'effet du virage sans retélécharger. *Fait (10/12/2026).*
   Option `--courbes N` (6 par défaut, 0 : aucune) : fenêtres en courbe gardées par séquence, hors fiches ; clés ajoutées au npz de toutes les fenêtres : `virage` (angle maximal, °), `dates` (datetime des photos, pour la vitesse et les accélérations), `courbe` (vrai si gardée au titre des courbes).
   Le dévers n'est plus filtré pour les fenêtres en courbe (constaté le 10/12/2026 sur la passe de campagne : 0 courbe gardée, une route en courbe étant presque toujours relevée) ; passe dédiée `--courbes-seules` (avec `--by-sequence`) : seulement des fenêtres en courbe choisies sans réseau (virage > 3°, sans recouvrement, réparties sur la séquence), sans fiche ni complément.
4. Passe `--by-sequence` sur toutes les journées de la campagne 2025, en tuiles, de nuit ; une passe à la fois ; au moins 3 Go libres sur le disque du cache.
   Si une séquence retient trop peu de fenêtres, la recherche est étendue (grille de candidates deux fois plus fine, volume au plus ×2, `SEQ_EXTEND_FACTOR`) ; `a-refaire.json` (et la section « À refaire en fractionné » de `sortie.md`) liste les séquences et journées encore insuffisantes ou interrompues, pour les refaire en fractionné.
   `--une-sequence` : une seule séquence par journée et par véhicule, la plus longue, complétée au besoin par les suivantes (cible : le manque), puis par la grille fine ; volume ×2 au plus ; `a-refaire.json` par groupe (journée et véhicule : séquence principale, compléments, séquences non calculées).
   Puis, par `--refit` : C (second tour à hauteur fixée) ; termes dynamiques (roulis ≈ −4 °/g d'accélération latérale, tangage au freinage) si l'effet se confirme sur les fenêtres en courbe ; roulis général de campagne réestimé avec la part du dévers 1,0. Remarque de l'auteur (10/12/2026) : en entrée de courbe, surtout marquée, le conducteur freine, et en sortie il accélère ; les termes dynamiques se modélisent donc par photo (tangage + kp × accélération en long, roulis + kr × accélération latérale), accélérations tirées de toute la séquence autour de chaque photo (heures au millième, une photo toutes les 0,28 s, lissage sur 1 à 2 s), et non par fenêtre.
   B a montré un décalage propre à la caméra de ±3 à 5 cm selon l'azimut, faible part du plancher d'écart : pas de modèle des objectifs sans accord de l'auteur.
   Puis passe des verticales aux croisements (idée de l'auteur, 10/12/2026), comme contrôle indépendant de C, des termes dynamiques et du roulis général : le calage par les verticales donne roulis et tangage par rapport à la verticale vraie, sans le mélange dévers/roulis et pente/tangage du calage par la route, et marche le mieux aux croisements en agglomération (façades de face). Photos de départ : les fenêtres « écartée : croisement ou giratoire » du journal de la passe ; pas de LiDAR ni d'ajustement, seulement le calage par les verticales ; quand il a un résultat, comparer son roulis et son tangage à la fiche de la séquence plus les termes dynamiques prévus pour la photo (freinage en entrée, accélération en sortie, roulis si l'on tourne). Comparaison en moyenne sur plusieurs photos (bâtiments à quelques dixièmes de degré de la verticale) ; contrôle d'abord, pas donnée de l'ajustement tant que sa précision n'est pas mesurée.
   Outil `tools/controle-verticales.py` (10/12/2026) : croisements BD TOPO en zone d'habitation sur toute la séquence, gardés si au moins 4 bâtiments de chaque côté à moins de 40 m (critère de l'auteur : sans bâtiments, pas de verticales), au plus 30 par journée ; seulement les verticales fiables (seuils stricts d'`autotilt.estimate`, non fragiles). Premier passage, 4 journées validées, termes dynamiques non retirés : tangage confirmé à 0,1° près (+0,02 à +0,10° ± 0,05 à 0,07°) ; roulis : 10/07 0,00 ± 0,11°, 11/07 −0,38 ± 0,13°, 24/06 −0,40 ± 0,28°, 23/06 trop dispersé (−0,07 ± 0,42°). À refaire après le `--refit` (termes dynamiques retirés) pour départager virage aux croisements, part du dévers et roulis des fiches.
5. Recalculer les 4 journées déjà validées (23/06, 24/06, 10/07, 11/07/2025) avec la nouvelle méthode et les comparer aux fiches validées.
6. Relire les reposes détectées et les séquences insuffisantes ; écrire les fiches dans `donnees/profils-campagnes.json` sur dev ; faire vérifier par l'auteur quelques photos par véhicule sur le site dev.
7. Enfin G (petits défauts restants), puis décision sur E selon son critère.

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
- Commencé (10/12/2026). Mesuré : environ 14,5 s par fenêtre, dont le calcul 68 % (`match_blocks` laissé pour plus tard) ; 5 fenêtres écartées sur 6 ne l'étaient qu'après le chargement des images ; tuiles et HD entière + jpegtran prennent le même temps, mais le recadré fait 4,6 Mo contre 8 Mo pour les tuiles. Fait : (1) `--jobs N` (défaut 3), journées en parallèle (processus), limiteur Géoplateforme, échéance et `fenetres.jsonl` partagés sans collision, écritures de cache atomiques ; (2) pente et dévers testés dès le terrain chargé, avant les images ; (3) image HD téléchargée puis découpée par jpegtran, seul le recadré gardé (tuiles en repli).

**E. Page : faire confiance à la fiche issue de l'ajustement plutôt qu'au raccord photo par photo** (À DÉCIDER par l'auteur : change le comportement de la page ; 10/12/2026 : décision à la fin de la feuille de route, adopté si la fiche fait mieux par défaut sur plus d'une part de photos à définir ; critère : écart de la vue du dessus sur les photos de référence (mires, passages piétons), tangage de la fiche contre tangage des raccords ; le relief LiDAR reste appliqué photo par photo dans les deux cas)

- Avant : la vue du dessus apprend son tangage sur les raccords de chaque photo.
- Problème : écarts d'environ 0,4° avec l'outil sur 2 photos sur 3, alors que les fiches sont à ± 0,05°.
- Gain : vue du dessus stable ; raccords gardés comme contrôle.

**F. Référence pour le roulis**

- Avant : aucune référence indépendante du roulis ; la période des bandes de passage piéton (intervalles parfois de 0,70 m) est trop irrégulière.
- Problème : le roulis n'est ni contrôlable ni calable (dispersion de 0,3 à 0,7°).
- Gain : mesurer la largeur des bandes de passage (0,50 m) plutôt que leur période, deux côtés sur la photo voisine ; ou noter les corrections faites à la main avec l'outil de calage visuel comme référence.

**G. Petits défauts**

- Avant : séquence courte sans fenêtre (`a3b60bcb-34d3-4c7f-939a-80956abccac7`, 25 photos) ; part du dévers dans le roulis (`lidar_roll`, 70 %) jamais mesurée *(Fait le 10/12/2026 : mesurée sur 236 fenêtres de l'ajustement par fenêtre des 23/06, 24/06, 10/07 et 11/07/2025, régression roulis/dévers 0,95 [0,89 ; 1,00] et 1,02 [0,97 ; 1,06] avec l'accélération latérale, dispersion du roulis entre fenêtres 0,47° à 0,7 contre 0,37° à 1,0 ; part portée à 1,0, fiches des 4 journées réajustées)* ; la page a une fois chargé une autre photo que celle demandée (`8625c7ff-90c1-4865-b936-fd8952ac908f` au lieu de `74788e6e-5845-4d46-a837-cdb9d8b819f3`).
- Problème : la séquence de 25 photos est perdue pour l'ajustement ; la part du dévers peut fausser le roulis ; la cause du chargement d'une autre photo est inconnue.
- Gain : fenêtre plus courte pour les séquences courtes ; mesure de la part du dévers ; cause du chargement à chercher.

### Version réduite possible en attendant

Regrouper sur toute la journée les mesures d'échelle de tous les raccords (le tangage du montage est commun) et remplacer le plan par la grille LiDAR HD. Cela règle déjà le manque de lectures.

## 3. Hauteur par parallaxe : pistes

- **À faire** si les corrélations faibles dominent : images HD pour la parallaxe (sol plus net, calcul plus lent).

## 4. Précision RTK (#88)

**Fait** (028a6df, 25d6d54) : `VERIFIED_ACCURACY` à 0,10 m pour la position horizontale ; `VERIFIED_VERTICAL_ACCURACY` à 0,15 m pour l'altitude GPS (dérive verticale de ± 10 à 15 cm au fil d'une journée), utilisée pour la hauteur de chute sous un pont.

## 5. Carte détachée (#102)

**Fait** (d775b72, b806789) ; ticket fermé.

## 6. Cœur de calcul en Rust compilé en WebAssembly

À faire (11/12/2026), sur la branche `coeur-rust` : feuille de route détaillée dans `docs/COEUR-RUST.md`.
