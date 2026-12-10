<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

## 8. « Profils » : profil en travers

Ce calcul se lance d'un appui sur le bouton « Profil en travers » de la visionneuse, sur une photo hors pont (près d'un pont : seulement avec l'option « Autoriser le profil sur les ponts », ci-dessous), à moins de 15 m
d'une route de la BD TOPO. Il ne dépend pas de l'altitude GPS et n'a donc pas besoin du RTK.

### 8.1 Profils lus

La route est celle du tronçon BD TOPO au sol le plus proche parmi ceux orientés comme la route
parcourue, à 45° près (sens de la trajectoire de la caméra au droit de la photo, sinon son cap) :
à un carrefour, la voie qui croise peut passer plus près. Elle est prolongée par les tronçons voisins de même
nom (lus jusqu'à 60 m autour de la photo, mailles voisines comprises). Le MNT est lu en travers à
**−10, −5, 0, +5 et +10 m** de la photo le long de la route, des deux côtés. Les travers partent
de la caméra (séquence vérifiée RTK), sinon de l'axe BD TOPO. Un point est lu tous les **0,5 m**
jusqu'où la chute peut être lue (réglette de 2 à 30 m, 10 m par défaut, plus la moitié de la zone de recherche du
bord, 3 m au-delà du bord type, § ci-dessous) ; avant le 20/11/2026, 16 points seulement au-delà de la zone de
recherche, espacés de 1,9 m à 30 m. Chute, dévers et graphique s'arrêtent à la distance de la réglette du
milieu de la chaussée (entre les deux bords du travers), 1 m au moins au-delà du bord (choix de l'auteur,
20/11/2026 : ce qui est dessiné est ce qui est mesuré).

**Profil sur les ponts** (option « Autoriser le profil sur les ponts », `App.set_edge_bridges`, décochée par défaut). Zone « pont et abords » : sur le
pont, `roads.on_bridge` (tronçon en pont à 8 m, dans le sens de la séquence, § 7), ou, plus largement, `roads.flat_ground` (pont à
`BRIDGE_FLAT_RADIUS` = 15 m au plus du tablier, tout sens) : l'option ne crée pas de distance nouvelle. Décochée, dans cette zone, `fall()` ne lit aucun
terrain et ne calcule aucun profil : il rend `profil_bloque` (avec, sur le pont, la hauteur de chute du pont), le bouton ouvre la fenêtre du profil sans calcul, avec
son message et la case. Cochée, `_edges` prend le pont de la photo pour la route de la
coupe (au lieu du tronçon au sol le plus proche, qui serait la voie franchie ou une autre route), le range avec les ouvrages de la route (creux du MNT sous le
tablier, profil en long, § 8.1) et calcule le profil comme ailleurs, sans méthode propre au pont ; le résultat porte `profile["pont"]`
(vrai dans la zone), d'où l'avertissement du graphique : le relief LiDAR y donne le dessous du pont (tablier retiré) ou le talus d'approche, pas
la chaussée.

**Photo sur un tablier relevé par le RTK** (ticket #93, point e). Quand le profil en long (`_long_profile`, § 8.1) donne un pont qui couvre
d = 0 (`de` ≤ 0 ≤ `a`, la photo ou l'axe sous elle) et dont le tablier vient du RTK des photos (`tablier == "rtk"`, `App._deck_under`), le terrain
lu en travers est le fond franchi, non la plateforme. `_compute_edges` pose alors `profile["tablier"]` = `{z, source, de, a}` (`z` : altitude du
tablier à d = 0, lue sur les points du profil en long ; conservé au recalcul après un recalage des bords à la main) et change le résultat : bords
posés à la demi-largeur type de la catégorie de la route (« supposés », sauf ceux recalés à la main, qui priment) ; chutes, dévers de talus et dévers de
plateforme **non mesurés** (`resultats` vide, `plateforme` à `None`, texte « Sur le tablier : chutes et dévers non mesurés (voir la hauteur de chute du
pont) »). Les ponts dont le tablier est déduit du terrain (« droite », « pente »), les abords (pont qui ne couvre pas d = 0, `profile["pont"]` seul) et
l'absence de profil en long ne changent rien. Côté page, la plateforme est dessinée plate à l'altitude du tablier (origine des hauteurs : le tablier), le
terrain sous le pont restant dessiné.

**Coupes retenues** (« Options avancées » de la fenêtre du profil, `App.set_edge_along`) : les coupes à ±5 m et à ±10 m
peuvent être écartées, ensemble par distance (celle de la photo, à 0 m, est toujours gardée). Une coupe écartée n'est
ni lue, ni dessinée, et n'entre dans aucun résultat : bords (médiane des travers, § 8.2), séparateur, plateforme et son
dévers (§ 8.7), chute et dévers du talus (§ 8.4) sont refaits avec les seules coupes retenues, par la même méthode ; la
chute (la plus grande des coupes) et le talus du travers de la chute ne viennent plus que des coupes encore dessinées.
Moins de 3 coupes : la médiane des bords (3 travers dans le relief au moins) n'a plus lieu, un travers sans rupture de
pente garde le bord supposé (largeur type) ; le dévers de la plateforme exige alors toutes les coupes retenues (au
plus 3, `PLATFORM_MIN_CROSSINGS`), jusqu'à la coupe de la photo seule. Les bords recalés à la main restent tels quels
(ils tiennent au repère du profil, pas aux coupes) : seules les valeurs qui en dépendent sont refaites. Le choix
(`edges_asked` : largeur et coupes) est demandé au calcul comme la réglette : le dernier gagne, une lecture de terrain
d'un choix périmé est jetée. Le profil en long est lu le long de la trajectoire de la caméra, sans rapport avec
ces coupes.

### 8.2 Bord de la chaussée

Sur chaque travers, à 1,5 m au moins de l'origine, le bord est le premier point :

- où la pente sur 1 m s'écarte de plus de **8 points** de celle de la chaussée sous l'origine,
  dans le même sens, sur **trois pas de suite** (fossé, talus). Un seul pas tiendrait du bruit
  du MNT (±5 cm), et le bombement fait environ 5 points ;
- ou à une **marche** de 5 cm ou plus sur 0,5 m qui tient sur 1,5 m (bordure, accotement plus
  bas).

La pente sur 1 m voit la rupture jusqu'à 1 m avant elle : le bord avance d'un pas (0,5 m) si la
pente de ce pas est encore celle de la chaussée (8 points près). C'est le dernier point de la
chaussée ; avant, le bord tombait 0,5 m trop tôt (jusqu'à 0,9 m), la plateforme était donc trop
étroite d'environ 1 m (terrain synthétique, `BordsTalus`).

Depuis la caméra (séquence RTK), la recherche du bord du côté opposé à sa voie franchit l'axe : le
sommet du bombement, ou le changement de dévers d'une voie à l'autre, y fait une rupture de pente.
Une rupture ou une marche à **1,25 m** au plus de l'axe BD TOPO, suivie d'une pente de chaussée
(10 % au plus, qui tient à 8 points près sur **1,5 m**), est prise pour lui : la pente qui suit
devient la référence et la recherche continue, 3 m plus loin que d'ordinaire (chaussées souvent
plus larges que leur type), au pas de 0,5 m ; une marche n'y compte que si elle est plus nette que les
pas voisins (moins de la moitié de son saut : une pente soutenue de plus de 10 % ou un défaut de
la chaussée font aussi 5 cm par pas). Sans autre rupture ensuite, le bord est cette première
rupture. Seulement sur une chaussée de 4 m au moins de largeur type (deux voies possibles). Sur 61 côtés
de 42 photos réparties sur le département d'essai, comparés alors au bord d'enrobé de l'analyse fine (fonction retirée depuis), 28 bords
tombaient sur l'enrobé, 25 depuis, sans aucun côté dégradé (`BordsBombement`).

Sans rupture de pente (accotement de plain-pied), le bord est à la demi-**largeur type** de la
catégorie de la route (importance BD TOPO) : 7 m (importance 1 et 2), 6 m (3), 5,5 m (4), 3,5 m
(5), 7 m par chaussée d'une route à chaussées séparées, 6 m sinon. La largeur de chaussée de la
BD TOPO n'est pas fiable : une valeur par catégorie, trop faible (7 m en importance 2 pour 7,6 à
17,3 m d'enrobé mesurés par l'analyse fine, 5,5 m en 3 pour 5,4 à 9,7 m, 4 m en 4 pour 3,7 à
11 m ; 42 photos du département d'essai) ; les médianes mesurées (9 m en 1-2, 6,5 m en 3, 6 m en 4) comptaient à tort trottoirs et gravier (P21) : le 20/11/2026,
valeurs prudentes choisies par l'auteur, à refaire sur des largeurs vérifiées à la main. Ce bord
reste une hypothèse : « largeur type » sur le graphique. Dès que 3 travers au moins d'un côté trouvent leur bord dans le relief, leur
**médiane** (basse : le bord le plus proche) sert aux autres : un travers sans rupture de pente, ou
dont le bord est à plus de **3 m** d'elle, y est ramené. Ce bord est dit « d'après les travers
voisins » (graphique, infobulle) : il n'a pas été trouvé dans le relief de ce travers.

**Accotement (repère, sans effet sur les mesures).** Le profil garde deux bords par côté pour tout calcul. L'accotement est un
repère de plus, posé à une largeur depuis le bord de chaussée du même côté, vers l'extérieur : `SHOULDER_DEFAULT` = 3,00 m par défaut,
`SHOULDER_MIN` = 0,10 m au moins quand il est recalé à la main (`App.use_manual_shoulders`). On garde la largeur, pas la position :
`profile["accotements"]` = `{côté: {"largeur", "manuel"}}`, et sa position vaut le bord (calculé ou recalé) plus ou moins la largeur ;
un bord déplacé l'entraîne. Le recalcul passe par le même chemin que celui des bords (`_redo_edges`, sans relire le terrain) ;
`use_manual_edges("{}")` (« Bords automatiques ») le remet à 3 m. Ni plateforme, ni chute, ni dévers n'en dépendent. Sur le graphique, la case « Accotements » les montre ou les masque (affichage seul : les largeurs recalées sont gardées).

### 8.3 Chaussées séparées et séparateur

L'autre chaussée est reconnue à son tronçon BD TOPO : même nom, au sol, parallèle (à 30° près), son axe
à 4 à 40 m en travers et en face du point, pas au bout d'un tronçon décalé. De ce côté, le bord
est cherché au-delà de son axe et jusqu'à 9 m au-delà de son bord type (7 m par chaussée). La pente de référence est prise sous cet axe. La plateforme
comprend le séparateur et l'autre chaussée.

Le **séparateur de chaussée** est cherché :

1. entre deux **marches** de sens contraires (surélevé : montée puis descente ; en creux :
   l'inverse), large de 0,5 à 10 m, son milieu à 4 m au plus de celui que donnent les largeurs
   types, et recoupé d'un travers à l'autre (médiane, 3 m) ;
2. à défaut, à une **bosse étroite** (1 ou 2 points, 4 cm au-dessus des voisins) au même endroit
   sur deux travers au moins : l'assise de glissières dos à dos ou d'un muret, que le MNT ne garde
   pas ;
3. sinon d'après la **BD TOPO** (milieu entre les deux chaussées, de largeur type).

Le profil dit d'où il vient : « (relief) », « (BD TOPO) » ou « (nuage LiDAR) » (§ 10).

### 8.4 Chute et dévers

- **Chute** : la plus grande descente entre le terrain au bord de la chaussée et le point le
  plus bas du profil. La distance donnée est celle du point le plus bas le plus proche du bord, à
  5 cm près. La lecture s'arrête là où le terrain remonte de **1 m** au-dessus du bord (talus,
  butte) : ce qu'il y a derrière n'est pas une chute. Si le point le plus bas est au bout du
  profil, la valeur est « chute ≥ … » : pousser la réglette. Un côté est affiché s'il descend de
  0,5 m au moins.
  Prise au plus bas, elle est majorée par le bruit du MNT : 3 à 4 cm au bruit mesuré sur chaussée
  (moins de 1 cm d'un point au suivant), 6 cm à 2 cm de bruit (fossé synthétique de 1 m, 200 tirages),
  sous l'incertitude affichée. Le plus bas est gardé : c'est le cas le plus défavorable.
- **Dévers** : pente moyenne du talus d'un travers (0,5 m de haut au moins) avant cet arrêt, de son haut à son pied
  (hauteur divisée par largeur, comme la chute), en % et en degrés. Le talus est la suite de pentes lues sur 2 m
  d'au moins 10 % ; il est pris **entier**, sans resserrage autour de la pente la plus forte (l'ancien cœur de talus,
  pentes d'au moins le tiers de la plus forte, raccourcissait un versant bruité à pointe raide : sur la D70, photo
  7af95369-e007-4f15-b189-a908a82a78c7, côté droit, le haut passait du bord à +12 m et la pente de 65 à 89 %).
  Les pentes sur 2 m débordent sur le plat du haut et du fond : le haut avance tant que le pas suivant descend de moins de
  5 %, le pied est le premier point à **5 cm** du plus bas (un talus de 1 m à 50 % se lisait 33 % sans cela ; `BordsTalus`
  dans `tests/test_calculs_bords.py`). Le talus retenu est celui du **travers de la chute** (même point bas, même hauteur : les
  deux chiffres portent sur le même terrain), et non plus le plus raide des cinq, qui favorisait un segment court et raide
  d'un travers bruité ; sans talus sur ce travers, la médiane des pentes des travers. Au-delà de **150 %** (56°), le dévers
  s'écrit « paroi quasi verticale (mur, enrochement) », avec sa hauteur et sans pourcentage : le MNT adoucit les parois (un
  mur de 2 m y fait 100 à 200 %) et le pas de 0,5 m plafonne la pente lue à 400 % (76°) ; le chiffre serait une fausse
  précision. La chute, elle, reste juste.
  **Deux parties** (`App._split_talus`, sur le modèle de `Profil.cassure` du profil en long) : à l'intérieur du talus,
  deux droites des moindres carrés sont ajustées aux points, séparées en un point mesuré ; la meilleure coupure
  qui est nette est gardée. Nette : chaque partie a au moins `TALUS_MIN_HAUT` (1 m) de dénivelé et `TALUS_MIN_PART`
  (le quart) de celui du talus, et `TALUS_MIN_LONG` (2 m) de long ; la partie raide a au moins `TALUS_RAPPORT` (2)
  fois la pente de l'autre (pentes hauteur / distance) ; l'écart des deux droites aux points est d'au plus `TALUS_GAIN`
  (0,75) fois celui d'une seule (du bruit seul : 0,9 et plus) ; les deux pentes ajustées diffèrent d'au moins
  `TALUS_SIGMAS` (3) fois leur incertitude. Le critère porte sur les droites, non sur des pentes locales. Chaque partie a
  sa pente et sa hauteur ; une partie de `TALUS_PAROI` (100 %) ou plus s'appelle « paroi », sinon « talus ». Sans rupture
  nette : une seule pente, du bord au pied. D70, même photo : talus de 65 % (10,7 m) en deux parties, 42 % sur 3,1 m puis
  84 % sur 7,6 m.

**Talus recalé à la main** (ticket #93, b ; `App.use_manual_talus`, poignées du graphique). Le haut et le pied du talus d'un côté
sont imposés en m **depuis le bord** (`self.taluses[repère][côté] = (haut, pied)`, donc ils suivent le bord s'il est recalé) :
0 ≤ haut, pied ≥ haut + `TALUS_MANUAL_MIN` (0,10 m), pied dans la zone lue, sinon `ValueError`. Le recalcul (`_redo_edges`, sans
relire le terrain) remplace le talus calculé par celui du même travers (à défaut, celui de la chute) : altitudes du haut et du pied
interpolées entre les points lus, pente = hauteur / distance (même définition que le talus calculé, § ci-dessus), une seule partie
(pas de partage talus / paroi, `_manual_talus`), `devers[9]` vrai et `profile["talus_manuels"]`. Sans pente descendante entre les
deux points, ou hors du terrain lu, le talus calculé est gardé. La chute n'en dépend pas. `use_manual_edges("{}")` les remet au calcul.

### 8.5 Eau

Cours d'eau de la BD TOPO croisés par le travers de la photo, sur 45 m de part et d'autre : les
tronçons fictifs et souterrains sont écartés. Les surfaces d'eau traversées (canal, plan d'eau)
sont dessinées sur le terrain : le MNT y donne la surface de l'eau le jour du relevé. Un plan d'eau plus large que
la portée (45 m), dont un bout du travers est dans l'eau, est fermé à ce bout (ticket #93, d).

### 8.6 Caméra

La caméra est dessinée à sa hauteur (réglage « Hauteur de caméra ») au-dessus du sol sous
l'origine. Le graphique du profil en travers est toujours à l'échelle des distances (plus d'exagération des hauteurs). Le profil en long (§ 8.1), lui, est exagéré d'un facteur fixe ×2 (`LONG_EXAGERATION`, `src/profil.js` : 682 px pour 100 m, donc 13,64 px/m en hauteur) : seule sa hauteur change (160 px au moins, 480 au plus) quand le relief ne tient pas dans la fenêtre normale de 11,6 m, avec 25 % de marge ; au plafond, la fenêtre est centrée sur le terrain le long de la route et le reste est coupé au cadre.

### 8.7 Dévers de la plateforme

Sur chaque travers, une droite des moindres carrés est ajustée sur la plateforme entière et sur
chaque moitié (coupée au milieu entre les bords, ou de part et d'autre du séparateur, exclu), puis
les pentes sont moyennées sur les travers, trois au moins (ou tous les travers retenus s'il y en a moins : coupes retenues, § 8.1). Sur une chaussée, seules des moitiés de
sens opposés d'au moins 0,8 point chacune donnent deux chiffres ; sur des chaussées séparées, aussi
un écart d'au moins 1 point entre elles. Elles forment un toit si chacune descend vers son bord :
pente moyenne affichée si leurs pentes diffèrent de 1 point au plus. Sinon, un seul chiffre, celui
de la plateforme entière. Au-delà de 1 point d'écart type entre travers sur la valeur utilisée, le
dévers est « non déterminé ». Rien en RGE ALTI, trop imprécis. Affichage arrondi au point.

Essai du 05/11/2026 sur 31 photos LiDAR HD, sans mesure de terrain (stabilité, pas exactitude) :
écart médian entre travers de 0,55 point sur la plateforme entière d'une chaussée, 1,17 point par
moitié, soit trop pour reconnaître sûrement un toit à 2,5 % sur 6 m (2,2 cm d'écart à une droite,
2,1 cm de résidu médian) ; 0,1 à 0,8 point par moitié sur des chaussées séparées. Les bords sont ceux
de la détection (§ 8.2), accotement parfois compris, sans l'analyse fine.

