# Mesures et calage

Ce document explique en détail comment l'application mesure à partir des photos 360° : le modèle de caméra, le moteur de calcul commun à toutes les mesures, chaque mode de mesure, le recalage d'une mesure dans un plan défini sur la carte, les fonctions de calage des photos, les sources d'erreur et les pistes d'amélioration. Le mode d'emploi se trouve dans le [guide](GUIDE.md) (présentation courte : [README](../README.md)).

> **Refonte d'octobre 2026 : mesures appuyées sur des points triangulés.** Malgré le calage, la profondeur tirée d'une seule photo (sol, plan vertical) rendait les mesures trop sensibles au moindre décalage. Les mesures de l'interface s'appuient désormais sur des **points triangulés** (section [0](#0-mesures-appuyées-sur-des-points-triangulés)) ; la logique est dans `core/session.py`. La largeur et la longueur sur une seule photo, la façade du cadastre, le calage de la hauteur de caméra et « Mesure sur un pont » sont retirés de l'interface : les sections qui les décrivent (4.1, 4.2, la façade en 4.3, 5, 6.2) restent comme référence des calculs. Le 17/10/2026, le code de la façade du cadastre (`buildings.py`) et du profil du terrain (`terrain.py` : LiDAR HD le long de la visée, RGE ALTI, service de secours Open-Meteo) a été retiré du cœur : sans eux, un clic sur une seule photo suppose un sol plat sous la caméra ; ce qui en est dit en 3.1, 4.3 et 8 est historique. Le LiDAR HD sert encore à vérifier la précision GPS (2.7) et, en secours, à l'inclinaison automatique (6.1 bis). Le 19/10/2026, l'option « Sur un pont » revient sous une autre forme (`Session.set_bridge`, ticket web-measures #16) : le MNT LiDAR HD donne le terrain sous l'ouvrage (5 à 6 m sous le tablier sur deux ponts de routes départementales au-dessus d'une autoroute), ce qui rejetait loin le long des visées les points au sol triangulés en 3D. Cochée, elle cale ces points sur le sol tiré des photos (altitude GPS des caméras moins leur hauteur) au lieu de l'altitude LiDAR lue au point, et l'inclinaison automatique se passe de la pente LiDAR (verticales de la photo seulement). Le 19/10/2026 aussi, le **RGE ALTI** (1 m, tout le territoire) sert de secours là où le LiDAR HD n'est pas encore publié (`precision.fetch_terrain`) : pour la vérification RTK, l'altitude au point visé (incertitude 0,30 m au lieu de 0,08 m, `triangulation.RGE_ALTI_ERROR`) et l'inclinaison automatique ; la source est affichée (« LiDAR HD » ou « RGE ALTI »). Cas réel : photo eb5ece3a-381a-47f6-963e-6f3d7ad0029b (photo de relevé, imajbox 360 HD, pont sur une route départementale), hors LiDAR HD, signalée « sans RTK » ; avec le RGE ALTI, la séquence est vérifiée (caméra à 2,02 m, constante à 6 cm près sur 20 photos, à 130 m de la photo ; sur le pont, 10,7 m : portion écartée). « Sur un pont » coupe aussi le RGE ALTI. Les relectures du sol au point convergent désormais (`tools.solve_on_ground` : altitude acceptée aussi quand elle a été lue près du point qu'elle donne) : un sol qui déplaçait le point de plus d'1 m le faisait aller et venir.

> **Compléments du 18/10/2026 (version 1.5.0).** Triangulation **en 3D** des points au sol quand les visées sont presque alignées (section [4.4](#44-triangulation-dun-objet)), avec l'altitude du sol lue au point dans le LiDAR HD ; **recalcul** des visées, du point de référence et des mesures quand la vérification RTK, l'inclinaison ou un calage arrivent après les clics ([0.6](#06-ordre-darrivée-des-données-et-recalcul)) ; **prise de mesure guidée** (photo de référence, photos proposées, visées des autres photos tracées dans la photo, retour et cadrage, [0.5](#05-prise-de-mesure-guidée)) ; **bord opposé triangulé** pour la largeur (mode retiré le 21/11/2026, [0.2](#02-affichage-et-noms-des-points)) ; pied d'une hauteur sur la visée de la photo de mesure ([0.1](#01-hauteur-dun-objet)) ; « Effacer » retire le dernier point posé.

Sommaire :

0. [Mesures appuyées sur des points triangulés](#0-mesures-appuyées-sur-des-points-triangulés)
1. [Vue d'ensemble](#1-vue-densemble)
2. [Le modèle de caméra](#2-le-modèle-de-caméra)
3. [Le moteur de mesure](#3-le-moteur-de-mesure)
4. [Les modes de mesure](#4-les-modes-de-mesure)
5. [Recaler une mesure dans un plan défini sur la carte](#5-recaler-une-mesure-dans-un-plan-défini-sur-la-carte)
6. [Le calage des photos](#6-le-calage-des-photos)
7. [Affichage et gestion des mesures](#7-affichage-et-gestion-des-mesures)
8. [Sources d'erreur et ordres de grandeur](#8-sources-derreur-et-ordres-de-grandeur)
9. [Pistes d'amélioration des calculs](#9-pistes-damélioration-des-calculs)
10. [Pistes d'amélioration de la prise de vues](#10-pistes-damélioration-de-la-prise-de-vues)
11. [Annexe : paramètres du code](#11-annexe--paramètres-du-code)

---

## 0. Mesures appuyées sur des points triangulés

Un **point triangulé** est visé depuis au moins deux photos (un clic par photo) ; sa position est l'intersection pondérée des visées (section [4.4](#44-triangulation-dun-objet)), avec son incertitude. Il donne la **profondeur** que la photo seule donnait mal, sans terrain ni hauteur de caméra.

### 0.1 Hauteur d'un objet

Le point de référence est le **pied** de l'objet, triangulé. Sur une photo qui a servi à le viser, le pied est cette visée ; l'utilisateur clique seulement le sommet (sur une autre photo : pied puis sommet). La mesure (`measures.Measure`, plan vertical face à la caméra) est ensuite **calée sur le point de référence** (`Measure.anchor`) : le pied est placé à sa position horizontale, le sommet dans le plan vertical qui passe par lui, chacun à l'altitude de son rayon de visée à cette distance. Pied et sommet étant vus de la même caméra, la hauteur vaut `d · (tan e_sommet − tan e_pied)`, où `d` est la distance horizontale de la caméra au point : **ni le terrain ni la hauteur de caméra n'interviennent**. L'incertitude combine l'inclinaison de la photo, la visée des clics et la position du point de référence, déplacée d'un bloc (pied et sommet ensemble) de ±son incertitude. Un même point de référence sert à plusieurs hauteurs (objets superposés au même endroit), depuis n'importe quelle photo.

Avec trois visées ou plus, le point triangulé est un compromis qui s'écarte un peu de chacune, y compris de celle de la photo de mesure. Le pied n'est donc pas placé sur le point lui-même, mais **sur la visée du pied de la photo de mesure, à la profondeur du point triangulé** (projection du point sur cette visée, `Session._anchor_on`) : la croix du pied reste là où on l'a visé, et la hauteur, qui ne dépend que de la distance `d`, n'en change presque pas. Un pied recalé à la main (clic, flèches) devient le pied du point de référence sur cette photo : les hauteurs suivantes depuis lui (« Nouvelle mesure depuis A ») en repartent.

### 0.2 Affichage et noms des points

*Retrait du 21/11/2026 :* le mode « Largeur perpendiculaire à la chaussée » (droite de mesure perpendiculaire à l'axe de la route, bord opposé, trait bleu sur la carte) a été retiré du site et du code. Une largeur se mesure par le bouton ↔ « Largeur dans la visionneuse » (droite au nez du véhicule, `docs/CALCULS.md`, section 8.8).

**Affichage.** Sur une photo qui a servi à viser le pied `A`, sa croix est là où il a été visé (`Session._aim_anchor`) ; ailleurs, il est projeté au sol supposé plat, avec la hauteur de caméra de la photo (altitude RTK moins sol LiDAR) et son calage. Le calcul, lui, part toujours des positions triangulées.

**Noms des points.** Le sommet d'une hauteur reçoit la lettre suivante des points gardés (`Session._provisional_name`), affichée sur une étiquette **grise** tant qu'il reste provisoire (il n'est pas triangulé). Dans la photo, l'étiquette d'une hauteur est posée au **point d'arrivée** (à droite du sommet), ouverte par le nom de ce point en pastille (grise s'il est provisoire), puis les noms des deux bouts dans l'ordre alphabétique (« [B] A↔B 3,50 m ± 0,20 m ») ; ce nom n'est plus affiché à part (`viewer_marks` : « end », « names »). Dans l'application web, les étiquettes qui se chevauchent sont écartées vers le bas, l'ordre gardé, avec un trait de renvoi vers leur croix. Ce nom provisoire n'est qu'affiché : il n'est pas exporté. Les autres noms (point de référence, points du relevé d'objets) sont placés du côté de leur croix opposé à l'autre bout de la mesure ; s'il tombe à l'intérieur du trait d'une autre mesure (sommet d'une hauteur plus courte), il passe à côté du trait (`_beside_line`).

### 0.3 Mesure libre (retirée)

Distance horizontale entre deux points triangulés successifs, incertitudes des deux points combinées : retirée le 20/11/2026, remplacée par la mesure sur la carte (longueur et surface).

### 0.4 Validation

Deux photos imajbox réelles à position RTK (±0,10 m), distantes de 5 m, et une cible fictive de position connue ; les visées sont calculées par l'essai de l'application web `tests/essai-rtk.html` (v0.7.11, 78 contrôles réussis), non cliquées sur le terrain : contrôle des calculs, pas validation sur objets mesurés sur place. Point de référence à ±0,17 m, à 1,1 cm de la cible (visées croisées à 54°) ; incertitude annoncée avant la 2e visée ±0,166 m, obtenue ±0,175 m ; trois hauteurs comparées à la valeur géométrique calculée par l'essai (accord exigé à 2 cm près) : 3,78 m ± 0,12 m pour 3,769 m, 3,17 m ± 0,10 m pour 3,175 m, 3,47 m ± 0,11 m pour 3,470 m. Les anciens chiffres (hauteur 3,46 m pour 3,464 m, distance 3,60 m pour 3,606 m, sur les photos d'un cas de validation antérieur) venaient d'une version antérieure de l'essai ; la mesure libre de distance est retirée. Avec un GPS grand public (±4 m), le point de référence est à ±5 m et une hauteur à ±2 à 3 m : les mesures restent possibles mais sont signalées comme probablement incohérentes.

Panneau « 30 » (cas de validation n° 4, route départementale, photos 507b4204-ff1f-411b-93ed-63c88df9e513 et e9933b05-b637-4629-b726-e8747317d12f, visées croisées à 32°) : 2,18 m en plan ; le calcul 3D, qui s'appliquait alors à tout croisement, donnait 2,14 m et tirait la croix du pied de côté. D'où la limite du calcul 3D aux visées croisées sous 20° (section 4.4).

### 0.5 Prise de mesure guidée

Méthode conseillée, que l'application accompagne (`Session.guide`, `take_goto`, `take_frame`) :

1. **Photo de référence** : celle de la première visée (pied de l'objet). La mesure se fera sur elle ; choisir celle d'où l'objet se voit le mieux.
2. **Photos proposées** pour les visées suivantes, par des boutons sous la consigne :
   - **hauteur** : la photo précédente et la suivante de la référence, puis, pour une 3e visée facultative, celle de l'autre côté de la référence ;

   Les boutons sont nommés par rapport à la photo affichée (« photo précédente », « 2 photos en arrière »…), avec une flèche selon leur direction dans la vue (◀ ▶ sur le côté, ▲ devant, ▼ derrière). Les flèches de la visionneuse restent utilisables pour un autre choix.
3. **Visées des autres photos tracées dans la photo** (relevé d'objets) : chaque visée déjà faite est dessinée, en pointillés, comme une demi-droite de l'espace vue de la photo affichée (ligne épipolaire, `Session._epipolar_mark`). L'objet visé est sur ce trait : on clique là où il croise la bordure, ce qui fixe la profondeur sans repère visuel. Un clic hors du trait révèle une erreur de visée (autre point de la bordure, poteau voisin).
4. **Validation** manuelle (« ✔ Valider le point triangulé »), depuis n'importe quelle photo : l'application revient alors sur la photo de référence et cadre la vue sur `A`.
5. **Alerte** : avec trois visées ou plus, une visée qui s'écarte des autres de plus de 3 fois son erreur attendue (cap, GPS) est signalée : elle vise sans doute un autre objet ; la viser à nouveau depuis sa photo la remplace.

« Effacer », sans rien en cours, retire le dernier point posé : le sommet de la dernière hauteur, puis le point de référence lui-même (sa lettre resservira).

### 0.6 Ordre d'arrivée des données et recalcul

La vérification RTK d'une séquence, l'inclinaison automatique d'une photo et le sol LiDAR au point arrivent après coup (réseau, calcul en arrière-plan), souvent après les clics ; un calage peut aussi être fait à la main, chargé ou importé après les mesures. Pour que le résultat ne dépende pas de cet ordre, visées et clics gardent leur **direction brute** et la position GPS d'origine de leur photo, et la session garde la fiche des photos affichées (`Session.photo_items`). À chaque arrivée ou changement (`Session._recompute`) :

- les visées et clics des photos concernées sont recalculés depuis leur direction brute (inclinaison, cap, position recalée, altitude RTK, sol LiDAR, précision vérifiée) ;
- le point en cours de triangulation est recalculé ;
- le point de référence est **triangulé à nouveau, même si des mesures s'appuient sur lui**, et ses hauteurs sont recalées dessus. Seule exception : un point de référence déplacé à la main garde sa place ;

Conséquence visible : une hauteur peut changer d'elle-même une ou deux secondes après la mesure, à l'arrivée de l'inclinaison d'une photo de visée.

---

## 1. Vue d'ensemble

### 1.1 Deux sources complémentaires

Une photo et une carte ne donnent pas la même information :

| Source | Ce qu'elle donne bien | Ce qu'elle donne mal |
|---|---|---|
| **Photo 360°** | une **direction** très précise pour chaque pixel : un angle de fenêtre, un seuil de porte, un sommet, vus de côté | la **distance** : une direction seule ne dit pas à quelle profondeur se trouve l'objet |
| **Carte** (orthophoto, cadastre) | la **position horizontale** des objets vus de haut : bords de bâtiments, bordures, marquages | les détails vus de côté (fenêtres, seuils, sommets), les hauteurs, ce qui est caché par une toiture ou un arbre |

Toutes les mesures reposent sur ce partage : la photo donne la direction, une **surface** donne la profondeur. Cette surface est d'abord une hypothèse (le sol, un plan vertical), que la carte permet ensuite de corriger.

### 1.2 Le principe commun

Un clic dans la photo est une demi-droite partant de la caméra (le **rayon de visée**). Le point mesuré est l'**intersection de ce rayon avec une surface** :

- le **sol**, pour les longueurs ;
- le **plan vertical face à la caméra** passant par le pied d'un objet, pour une hauteur ;
- le **plan d'une façade du cadastre**, pour la hauteur d'un bâtiment au pied caché ;
- le **plan calé sur la carte**, une fois la mesure recalée (section 5).

La mesure est ensuite un simple calcul sur deux points 3D : distance, composante horizontale, verticale, le long de la route ou en travers.

### 1.3 Les modes

| Mode | Surface des points | Grandeur affichée |
|---|---|---|
| Hauteur d'un objet | pied au sol, sommet dans le plan vertical face à la caméra | composante verticale |
| Triangulation d'un objet | aucune : visées depuis plusieurs photos | position sur la carte |
| Calage : inclinaison (à la main sur des objets verticaux, ou automatique) | — | corrections appliquées ensuite à toutes les mesures (le calage du cap et de la position par repères et celui de la hauteur de caméra n'ont plus d'entrée dans la page : sections 6.2 et 6.3, comme référence de calcul ; calage par clics retiré le 16/10/2026, seuls les calages gardés ou importés sont relus) |

Les modes de mesure au sol ou en plan partagent le même moteur de calcul : un point est le même quel que soit le mode. La **mesure libre 3D** (points sur une façade définie à la main, un plan horizontal, ou triangulés entre deux photos) a été retirée le 15/10/2026 : elle donnait des résultats trop incohérents.

---

## 2. Le modèle de caméra

### 2.1 Ce que fournit une photo

| Information | Source | Qualité typique |
|---|---|---|
| Position (lon, lat) | GPS de la caméra | 2 m (matériel de relevé, GPS corrigé) à 4–5 m (caméras grand public, téléphones), indiquée par Panoramax dans `quality:horizontal_accuracy` |
| Cap du centre de l'image | `view:azimuth` (arrondi au degré par l'API) ou EXIF `GPSImgDirection` (au centième quand l'appareil le fournit) | 0,3° (centrale inertielle de relevé) à plusieurs degrés (boussole de téléphone) |
| Image équirectangulaire | photo 360° assemblée | chaque pixel correspond à une direction |

L'application ne connaît ni la **hauteur de la caméra** au-dessus du sol, ni son **inclinaison**. Il suppose une caméra de niveau, à la hauteur du réglage « Hauteur de caméra (réglage) » (1,90 m par défaut, `DEFAULT_CAMERA_HEIGHT`), jusqu'à ce que ces valeurs soient calées ou connues par ailleurs (section 6 ; ordre des hauteurs : 2.5).

### 2.2 Repère et directions

- Les calculs se font dans un **repère local** (est, nord, altitude) en mètres, centré sur la mesure : sur quelques centaines de mètres, l'erreur due à la projection est négligeable devant la précision du GPS.
- Une **direction** est un couple (cap, élévation) en degrés : cap 0 = nord, sens horaire ; élévation positive vers le haut. Son vecteur unitaire est `(sin cap · cos élév, cos cap · cos élév, sin élév)`.

### 2.3 D'un clic à une direction

- **Visionneuse web** (Photo Sphere Viewer) : la visionneuse calcule par lancer de rayon sur la sphère la position du clic dans la photo. Le cap absolu vaut cet angle plus le cap de la photo. Un second calcul, à partir de la position du clic à l'écran, sert de contrôle (journal de la page).
- **Visée au réticule** (triangulation) : direction du centre de la vue.

### 2.4 Cap précis

L'API Panoramax arrondit `view:azimuth` au degré, soit jusqu'à 0,5° d'erreur de visée (17 cm à 20 m). Quand l'EXIF contient `GPSImgDirection` au centième et qu'il concorde à moins de 1° avec `view:azimuth` (même mesure, non arrondie), l'application l'utilise. La visionneuse s'oriente sur la valeur arrondie : l'application corrige l'écart dans ses calculs.

Sur les photos IMAJING imajbox 360 HD à position RTK, le cap EXIF suit la trajectoire du véhicule à 0,33° près (écart-type sur 700 photos en ligne droite), avec un décalage constant de 3,2° dû au montage de la caméra : l'EXIF décrit bien l'orientation de l'image (vérifié sur le point de fuite d'une route droite).

### 2.5 Position de la caméra

Le centre optique d'une photo est :

- en plan, à la position de la photo (recalée si un calage de position existe, section 6.3) ;
- en altitude, à `z_caméra = z_sol + h`, somme de deux termes **indépendants**, chacun avec une seule source :

| Terme | Ce que c'est | Source |
|---|---|---|
| `z_sol` | altitude du sol sous la photo | profil de terrain (section 3.1) du **premier clic fait sur cette photo** dans la mesure |
| `h` | hauteur de la caméra au-dessus de ce sol | pour une photo à **position vérifiée précise** (section 2.7), altitude NGF de la caméra moins `z_sol` ; sinon, dans l'ordre (`Session.camera_of`, `py/core/session.py:515`) : hauteur **calée pour la séquence** (section 6.2) si elle existe, monture connue du véhicule d'après la date (profil de campagne, `docs/CALCULS.md` § 1.3), écart altitude RTK − sol LiDAR HD, enfin le réglage « Hauteur de caméra (réglage) » du panneau |

Aucun calage ne modifie `z_sol`, et le terrain ne modifie pas `h` : le calage de hauteur de caméra n'est donc pas en concurrence avec le profil de terrain, il remplace seulement la valeur de `h` qui serait prise sans lui.

`z_sol` est figé au premier clic, puis le même pour tous les clics de la photo, y compris pour les points au sol : le profil d'un clic garde sa pente dans la direction visée, mais il est recalé verticalement sur `z_sol`. Le profil d'un clic dépend en effet de la direction visée (de quelques centimètres à quelques décimètres d'écart sous la caméra d'une direction à l'autre) : chaque clic aurait sinon sa propre altitude de caméra, ce qui fausserait les hauteurs mesurées sur un plan et les dénivelés entre points au sol, et décalerait le repère du point dans la visionneuse (7,6° plus haut pour 0,6 m d'écart sur un point au sol à 4 m de la photo).

### 2.6 Corrections appliquées à chaque clic

Dans cet ordre :

1. **inclinaison** de la photo (calée à la main sur des objets verticaux, sinon calculée automatiquement : section 6.1 bis) ;
2. **décalage de cap** de la séquence (calage par repères) ;
3. **position recalée** de la photo (calage par repères, à partir de trois repères) ;
4. **hauteur de caméra** calée pour la séquence.

---

### 2.7 Précision GPS vérifiée et mode dégradé

Panoramax annonce souvent une précision générique (2 m pour le matériel de relevé), alors que certaines photos ont une position recalée en post-traitement (GNSS RTK et centrale inertielle), comme celles de l'imajbox 360 HD à position RTK. L'application vérifie la précision de chaque séquence d'après les **métadonnées des photos** (`core/precision.py`) :

- si l'EXIF déclare une précision (`GPSHPositioningError`) d'au plus 0,20 m, elle est retenue telle quelle ;
- sinon, si la position a reçu une **correction différentielle** (`GPSDifferential`), la vérification se fait sur les photos voisines de la séquence (jusqu'à 20, à moins de 60 m) : leur altitude GPS (`GPSAltitude`, ellipsoïdale), convertie en altitude NGF-IGN69 par la grille du géoïde **RAF20** de l'IGN (téléchargée à la demande), moins le sol LiDAR HD sous chaque photo, donne la hauteur de la caméra. Constante à 20 cm près (écart-type) sur au moins 8 photos, **la même sur les deux moitiés** de la portion vérifiée à 15 cm près (un GPS non recalé peut être lisse sur quelques photos, mais il dérive), et plausible (0,5 à 4 m), elle prouve une position recalée : la séquence est jugée précise à **0,15 m** (dérive verticale RTK de ±10 à 15 cm, #88 ; 0,10 m avant). Les photos dont la hauteur s'écarte de plus de 4 écarts médians absolus (pont, défaut du LiDAR) sont écartées avant le calcul. Un GPS simple ou un DGPS varie de plusieurs décimètres. Sur la séquence imajbox RTK du cas de validation n° 1 : 2 cm sur 20 photos, caméra à 1,87 m. Les seuils, d'abord de 10 cm, refusaient 5 points sur 72 dans le cas de validation n° 1 (sept séquences imajbox RTK) : 10,5 à 19,8 cm d'écart-type, ou 11 cm de dérive. Le sol LiDAR HD (±10 cm), les bordures, le dévers et la suspension du véhicule suffisent à faire varier la hauteur de caméra de plus de 10 cm. Si la portion autour de la photo est refusée alors que le LiDAR HD y est publié, **deux autres portions** de la même séquence, choisies à moins d'un kilomètre et les plus éloignées possible, sont essayées l'une après l'autre : une seule vérifiée suffit pour toute la séquence, relevée avec le même matériel. Le RTK peut perdre sa correction par endroits (arbres, façades hautes) ; sur les imajbox, la centrale inertielle limite alors l'écart.

La vérification se fait une fois par séquence, en arrière-plan à l'affichage de la photo (deux requêtes : fiches des photos voisines, environ 100 Ko ; altitudes LiDAR, moins de 1 Ko), et son résultat est gardé pour la session.

Pour une photo vérifiée précise :

- **Précision de position** : 0,15 m (ou celle déclarée) au lieu de celle annoncée par Panoramax, dans la triangulation (poids des visées, incertitude) et le calage par repères.
- **Hauteur de caméra sans calage** : `h` = altitude NGF de la caméra − `z_sol`, propre à chaque photo, à environ ±5 cm. Elle n'est retenue que si le sol vient du LiDAR HD (le RGE ALTI, au mètre et plus ancien, peut être décalé de 0,2 à 0,5 m sous la caméra, soit 10 à 25 % d'erreur sur toutes les distances ; le service de secours est plus grossier encore) et si elle est plausible ; sinon, la hauteur calée, la monture du véhicule ou le réglage du panneau s'applique. Le résultat l'indique : « caméra à 1,87 m (altitude GPS) ». Depuis l'étude du 27/11/2026, elle passe **après** une hauteur calée pour la séquence et après la monture connue du véhicule (`Session.camera_of`, `py/core/session.py:515-535` : l'écart RTK − sol est une borne qui saute avec les montures et surestime d'environ 5 cm).
- **Proposé pour le champ « Hauteur de caméra (réglage) » (écart RTK − sol LiDAR, une borne et non la hauteur de la caméra)** : quand la hauteur se calcule ainsi (médiane de la séquence vérifiée, ou photo de précision déclarée, avec le LiDAR HD sous la photo), un bouton « Écart RTK − sol LiDAR : 1,87 m (borne) : le prendre comme hauteur de caméra » apparaît sous le champ (`#camera-gps`, `src/app.js:875-883` ; grisé quand la photo a déjà une autre hauteur). Le champ n'est jamais modifié sans ce clic. Il sert quand la hauteur propre à chaque photo ne peut pas être calculée, par exemple avec l'option « Mesure sur un pont » (sol plat, sans altitude IGN sous la caméra), et pour les photos suivantes d'une autre séquence de la même caméra.

**Mode dégradé.** Les mesures ne sont pleinement fiables qu'avec **à la fois** une position vérifiée précise et le **LiDAR HD** sous la photo. S'il manque l'un ou l'autre, les mesures dépendent de la hauteur de caméra (à caler), de l'inclinaison et, sans LiDAR, d'un sol approximatif (RGE ALTI) : l'outil est en mode dégradé. Quand la vérification conclut à l'absence de position RTK, une **fenêtre** « Position GPS trop imprécise » (`RTK_ALERT`, `py/core/session.py:43`) s'ouvre à l'activation de la mesure sur la photo, une seule fois par séquence (bouton « J'ai compris » ; pas de case pour ne plus l'afficher). Un **état** rappelle en permanence la précision de la position et la présence du LiDAR HD, dans la liste « Position » de l'onglet Informations (`#qualite`, `src/app.js:812` ; textes de `py/core/precision.py:178-188`, par exemple « Position GPS vérifiée (±0,15 m) · LiDAR HD », ou « ⚠ Position GPS non vérifiée (±4 m annoncés) · LiDAR HD : mode de mesure dégradé »). La présence du LiDAR HD est contrôlée pour toute photo, y compris quand sa précision est déclarée dans l'EXIF.

L'**inclinaison** (roulis et tangage), mesurée par la centrale, n'est pas transmise dans les métadonnées des photos, et les photos ne sont pas mises à niveau : sur les photos du cas de validation n° 1, la caméra penche de 1 à 3° avec le véhicule. Elle devient la principale source d'erreur : l'application la calcule automatiquement (section 6.1 bis) et la liste « Position » l'indique (« inclinaison calée (verticales de la photo, ±0,1°) », « inclinaison en cours de calcul… », ou « ⚠ … inclinaison non calée : calez-la sur deux objets verticaux » ; `py/core/precision.py:188`).

## 3. Le moteur de mesure

### 3.1 Point au sol

**Principe.** On suit le rayon de visée jusqu'à ce qu'il passe sous le terrain. Sur sol plat, la distance horizontale du point vaut `d = h / tan(−e)`, avec `h` la hauteur de caméra et `e` l'élévation du clic.

**Profil du terrain.** L'application demande l'altitude du terrain le long de la visée, de 10 m derrière la photo à 25 m devant, à l'une des sources suivantes, essayées dans l'ordre (5 s maximum chacune) :

1. **service d'altimétrie de l'IGN**, 71 points tous les 0,5 m : MNT du **LiDAR HD** (50 cm) là où il est publié, sinon **RGE ALTI** (1 m, France). Le LiDAR HD décrit la chaussée elle-même (bordures, caniveaux) ; tant qu'il n'est pas publié à un endroit, le repli sur le RGE ALTI est silencieux ;
2. **Open-Meteo Copernicus 90 m** (monde), dont seule la pente générale a un sens (OpenTopoData EU-DEM 25 m, qui ne répondait plus, a été retiré) ;
3. à défaut, **sol plat**.

Avec l'option « **Mesure sur un pont** », le sol est pris plat et horizontal sous la caméra, sans interroger les services : sous un pont, le modèle de terrain nu donne le fond du cours d'eau.

**Profil réel avec le LiDAR HD, droite de pente sinon.** Avec le MNT LiDAR HD (50 cm), le sol suit le **profil réel** le long de la visée, depuis la photo : bordures, caniveau et dévers y figurent. Les altitudes sont lissées par une médiane glissante sur trois échantillons (1,5 m), qui écarte les points isolés aberrants ; le profil est prolongé au-delà des données (25 m) par la droite de pente. S'il manque plus de 20 % des altitudes, ou s'il n'y en a pas de part et d'autre de la photo, la droite de pente est retenue. Sur un cas de validation, un point au sol visé à 6 m était retrouvé entre 5,37 m et 6,31 m selon la direction avec la droite de pente, et à 6,00 m (5,93 m au pire) avec le profil réel. Avec le RGE ALTI ou le service de secours, l'application retient la droite de pente. L'application retient la **droite de pente** du terrain ajustée par la méthode de **Theil-Sen** (pente médiane des paires de points, ordonnée médiane des résidus). Un modèle de terrain nu contient fossés, talus et bruit ; un creux d'un mètre sous la visée allongerait les distances de moitié. La médiane ignore ces accidents tant qu'ils couvrent moins d'un tiers de la fenêtre, soit une dizaine de mètres. La fenêtre reste courte pour suivre le sol de la rue près des points mesurés : ajustée auparavant sur 120 m (de 30 m derrière à 90 m devant), la droite suivait le relief lointain ; sur ce même cas, le sol modélisé à 6 m était jusqu'à 0,3 m trop haut vers une colline, et les mesures de ce côté 15 % trop courtes. Sur 35 m, l'écart y reste sous 0,1 m dans l'axe de la rue et sous 0,2 m de côté. Le service de secours, qui est un modèle de surface (bâtiments compris), est écarté si sa pente dépasse 12 %. Sur la photo étudiée du panneau « 30 » (cas de validation n° 4), le terrain réel reste à moins de 10 cm de la droite retenue jusqu'à 15 m, devant comme sur le côté.

**Intersection.** Le terrain étant linéaire entre deux échantillons, l'intersection est exacte. Un point qui ne touche pas le sol dans les 60 m est refusé.

**Sensibilité.** `δd ≈ d² / h · δe` (δe en radians). Avec une caméra à 2 m, 0,5° d'erreur d'élévation déplace un point à 8 m de 0,28 m, et un point à 15 m de 0,98 m.

**Le piège du pied mal cliqué.** Le point est sur le sol **là où le rayon le touche**. Si le clic n'est pas exactement au contact du sol (un peu au-dessus sur le mur, ou sur un trottoir, une voiture qui masque le pied), le rayon traverse le mur et ne touche le sol que derrière : le point tombe sur la carte **au-delà de la façade**, et la distance est trop grande. C'est la principale raison d'être du recalage sur la carte (section 5).

### 3.2 Point sur un plan

Le rayon `C + t·u` (centre optique `C`, direction unitaire `u`) coupe le plan passant par `A` de normale `n` en

```
t = n·(A − C) / n·u        point = C + t·u
```

Plans utilisés :

| Plan | Définition |
|---|---|
| Plan vertical face à la caméra | vertical, passant par un point (le pied d'un objet), de normale horizontale dirigée vers la caméra |
| Façade du cadastre | vertical, passant par le bord du bâtiment coupé par la visée (section 4.3) |
| Plan calé sur la carte | vertical, passant par les points glissés sur la carte (section 5) |

**Contrôles.** Visée parallèle au plan, point derrière le plan ou à plus de 100 m : refusés. Une **incidence rasante** (moins de 15° entre la visée et le plan) est signalée : l'erreur croît alors comme `1/sin(incidence)`.

### 3.3 Grandeurs

Entre deux points `P` et `Q`, le moteur calcule la distance 3D, sa composante horizontale, le dénivelé (de `P` à `Q`) et, si l'axe de la route est connu, les composantes le long de la route et en travers. L'**axe de la route** est la direction de la séquence, calculée entre la photo précédente et la suivante ; à défaut, l'orientation de la photo.

### 3.4 Incertitude affichée

Chaque source d'erreur indépendante est prise à ±1 écart-type ; l'écart de la grandeur qu'elle produit (le plus grand des deux sens) entre dans une **somme quadratique** :

- **inclinaison de chaque photo, commune à tous ses clics**, en tangage et en roulis : l'incertitude du calage appliqué (calcul automatique : 0,05 à 0,25° ; LiDAR HD : environ 0,5° ; calage à la main), ou **2°** pour une photo non calée (1 à 3° mesurés sur l'imajbox) ;
- **hauteur de caméra de chaque photo** : ±5 cm par l'altitude GPS d'une position vérifiée, l'incertitude de la hauteur calée, ou ±15 cm pour la valeur saisie ;
- **visée de chaque clic** : ±0,1° en élévation et en cap ;
- la position de chaque point recalé sur la carte de ±0,5 m (section 5) ;
- la **façade du cadastre** d'une hauteur : ±0,5 m si le LiDAR HD la confirme, ±1 m sinon.

L'inclinaison est commune aux clics d'une photo : une erreur de tangage allonge ou raccourcit tous ses points ensemble, et son effet sur une distance prise entre deux points devant la caméra est double de celui d'un seul clic. Ordres de grandeur, pour une distance mesurée de 7 m à 10 m devant la caméra : **±1,7 m** sur une photo non calée, ±0,55 m calée avec la hauteur de caméra saisie, moins de ±0,3 m calée avec la hauteur par l'altitude GPS.

Elle ne compte pas l'erreur du GPS, qui déplace la mesure entière sans changer sa longueur (section 8).

---

## 4. Les modes de mesure

### 4.1 Largeur perpendiculaire à la chaussée (retirée)

Retirée le 21/11/2026 (clics sur les deux bords, composante de la distance en travers de l'axe de la route lu dans la BD TOPO, sinon sur la trajectoire de la séquence). La largeur reste mesurable par le bouton ↔ de la visionneuse (`docs/CALCULS.md`, section 8.8).

### 4.2 Longueur parallèle à la route (retirée)

Retirée le 21/11/2026 (distance 3D entre deux points au sol ; plus aucun mode de la page ne la proposait). Une longueur se mesure sur la carte (outil « Longueur », `docs/GUIDE.md`).

### 4.3 Hauteur d'un objet

- **Clics.** Pied de l'objet, **exactement au contact du sol**, puis sommet, sur la même photo.
- **Calcul.** Le pied est un point au sol ; le sommet est pris dans le **plan vertical face à la caméra qui passe par le pied**. À l'écart de cap `Δ` entre pied et sommet, il est à la distance horizontale `d / cos Δ`. Pour un objet fin (poteau, `Δ ≈ 0`), c'est la distance du pied ; pour un mur face à la caméra, le sommet peut être cliqué un peu de côté sans fausser la hauteur. Un sommet à plus de 45° de côté, ou sous le pied, est refusé. La hauteur affichée est la composante verticale.
- **Sensibilité.** Sur sol plat, `H = h · (1 + tan e_sommet / tan(−e_pied))` : la hauteur est proportionnelle à la hauteur de caméra, et très sensible au clic du pied. Quand le pied est caché, le recalage sur la carte (section 5) la rend indépendante de l'un et de l'autre.
- **Façade du cadastre** (case du même nom, `core/buildings.py`), pour un bâtiment dont le pied est caché (voiture, haie, muret). Le mur est le premier bord de bâtiment du cadastre (Parcellaire Express, service WFS de la Géoplateforme) coupé par la visée horizontale du pied ; le pied est pris **au bas de ce mur, à l'altitude du sol** (profil de terrain), même si le clic tombe sur la voiture devant, et le sommet sur le plan du mur. La façade s'affiche sur la carte (tirets violets « façade du cadastre ») ; glisser le pied sur la carte reprend la main. Le résultat indique la distance du mur et son contrôle par le LiDAR HD (ci-dessous).

#### Validation des façades (12/10/2026)

Référence : points de façades triangulés entre deux photos imajbox RTK consécutives (5 m d'écart, inclinaison automatique calée), appariés automatiquement (SIFT) et regroupés en plans verticaux ; erreur sur la distance au mur, en médiane (90 % des points sous) :

| | Cas n° 1 (14 façades) | Cas n° 2 (21) | Cas n° 3 (90) |
|---|---|---|---|
| Cadastre | 0,79 m (1,3 m) | 0,08 m (0,85 m) | **0,18 m (0,83 m)** |
| MNS du LiDAR HD, visée prolongée | 0,87 m trop près | LiDAR non publié | 0,83 m trop près (0 à 2,2 m selon le débord de toit) |
| BD TOPO bâtiments | 0,65 m (2,5 m) | 0,59 m (1,1 m) | 0,70 m (1,2 m) |

Sur la hauteur d'un point de façade à 7–16 m de la photo, le cadastre donne 3 cm en médiane (90 % sous 19 cm) en ville. Il a aussi des erreurs grossières (2 à 18 m) quand le mur visé n'y figure pas (annexe, clôture, autre bâtiment) : d'où le contrôle par le LiDAR et l'affichage sur la carte. Un pied bien visible et bien cliqué reste plus sûr (environ 10 à 20 cm).

#### Contrôle de la façade par le LiDAR HD

Seuls les bâtiments en dur du cadastre servent (pas les constructions légères : abris, appentis, serres). Le MNS du LiDAR HD (surface, bâti compris ; WMS de la Géoplateforme, grille de 0,5 m lue en flottants) marque le bord du toit, pas la façade. Le long de la visée, à partir de 3 m avant la façade du cadastre (un arbre, une haie ou un véhicule plus proche est ignoré), le bâti commence là où le MNS dépasse le MNT de 2 m. La façade est **confirmée** si le cadastre est de 0,5 m avant à 2 m après ce point (débord de toit) ; sinon « cadastre et LiDAR HD divergent de … m : contrôlez la façade sur la carte ». Sans LiDAR publié (une agglomération en 2026), la façade est utilisée sans contrôle, et c'est signalé. Sur deux cas de validation, 145 visées sur 153 sont confirmées.

### 4.4 Triangulation d'un objet

**But.** Positionner sur la carte un objet visible de plusieurs photos (panneau, poteau, regard), sans hypothèse sur le sol.

**Visées.** Réticule sur l'objet (clic dans la photo), puis même chose depuis une autre photo décalée sur le côté (relevé d'objets, ou pied d'une hauteur : section 0.5). Chaque visée est une demi-droite horizontale (planimétrique).

**Calcul.** Moindres carrés pondérés :

```
Σ wᵢ (I − uᵢ uᵢᵀ) X = Σ wᵢ (I − uᵢ uᵢᵀ) Pᵢ        wᵢ = 1 / σᵢ²,   σᵢ² = (tᵢ · tan εᵢ)² + aᵢ²
```

avec `tᵢ` la distance de la photo au point, `εᵢ` l'erreur de visée (1°, 0,5° pour le matériel de relevé, ou celle issue du calage du cap) et `aᵢ` la précision de position de la photo (GPS, 3 m si inconnue, ou position recalée). Une visée lointaine ou une photo mal positionnée compte moins ; le calcul est itéré (4 passes).

**Contrôles.** Visées presque parallèles (moins de 3°), point derrière une photo ou à plus de 500 m : refusés. Croisement inférieur à 15° ou GPS moins bon que ±5 m : signalés.

**Erreurs communes.** Les photos d'une même séquence ont presque le même décalage de position GPS et la même erreur de cap (fixation de la caméra) : ces erreurs déplacent le point d'un bloc et ne se compensent pas en multipliant les visées. Quand toutes les visées viennent d'une même séquence, l'incertitude ne descend pas sous cette part commune.

**Résultats.** Distances, angle de croisement, incertitude (grand axe de l'ellipse de covariance, au moins la part commune d'une même séquence), écart des visées (à partir de 3), précision GPS. « Valider le point triangulé » le garde dans la liste des résultats (export CSV et GeoJSON), ou dans la couche du relevé d'objets (`docs/GUIDE.md`).

**Géométrie favorable.** L'erreur vaut à peu près `σ / sin θ` (θ : angle de croisement) : viser avec au moins 30° de croisement, idéalement 60 à 90°, depuis des photos proches de l'objet.

**Triangulation 3D des points au sol (version 1.5.0).** Quand les photos se suivent sur la même ligne et que l'objet est loin devant (bord de trottoir visé vers l'avant), les visées sont presque parallèles et le point glisse de plusieurs mètres le long d'elles. Si toutes les photos ont une **altitude de caméra vérifiée** (RTK) et que les visées se croisent **sous 20°** (`STRONG_ANGLE`), chaque visée garde aussi son **inclinaison** (élévation corrigée du calage) et devient une demi-droite de l'espace (`triangulation.solve3d`) :

- moindres carrés 3D, chaque visée pesant selon deux erreurs : latérale (cap et GPS, comme en plan) et verticale (inclinaison calée `elev_error`, 2° sans calage, plus 0,1° de pointé, et 5 cm d'altitude relative des caméras) ;
- pour un point **au sol** (pied, bord de chaussée), l'altitude du point est contrainte : celle du **MNT LiDAR HD lue au point** (±8 cm, relue si le point bouge de plus d'un mètre), sinon celle du sol sous les photos (altitude RTK moins hauteur de caméra médiane de la séquence), prolongée le long de leur alignement, à `√(0,10² + dispersion² + (0,02 · prolongement)²)` ;
- l'incertitude ajoute la **part commune de l'inclinaison** des photos d'une séquence (±0,1° calée, ±2° sinon), obtenue en décalant ensemble leurs inclinaisons : elle ne se compense pas entre visées.

Au-delà de 20°, les caps fixent bien le point, et une inclinaison un peu fausse ne ferait que le tirer de côté : on garde le calcul en plan. Sans altitude vérifiée sur toutes les photos, aussi. Le message des visées dit quelle méthode a servi, et prévient en plan sous 15° que le point peut glisser le long des visées.

Ordres de grandeur simulés (deux photos à 5 m, bord à 13 m devant et 3 m sur le côté, caps à ±0,5°) : erreur médiane 1,0 m en plan, 0,47 m en 3D sans contrainte de sol, 0,31 m avec le sol à ±10 cm. Une inclinaison fausse de 1° coûte 0,3 à 0,6 m. À valider sur des points relevés sur le terrain.

**Ordre de grandeur.** Sur 15 points simulés à partir de vraies photos imajbox à position RTK (visées à 5–30 m), l'écart médian au point visé est de 3 cm (11 cm au plus) avec le cap EXIF précis et la pondération, contre 8 cm (29 cm) auparavant. Ces écarts sont relatifs aux positions GPS des photos : la position absolue reste à la précision du GPS, sauf recalage (section 6.3).

---

## 5. Recaler une mesure dans un plan défini sur la carte

### 5.1 Le problème

Les mesures au sol et les hauteurs reposent sur le point où le rayon touche le sol. Or ce point est souvent mal placé :

- pied **masqué** (voiture, trottoir, végétation) ou cliqué **un peu haut** sur le mur : le rayon rejoint le sol derrière la façade ;
- **hauteur de caméra** fausse ou **inclinaison** non calée : toutes les distances sont faussées en proportion ;
- **terrain** mal décrit (bordure, trottoir surélevé).

Sur la carte, ces erreurs se voient immédiatement : les croix jaunes des points tombent dans les bâtiments ou les jardins au lieu d'être sur le bord du bâti.

### 5.2 Le principe : la carte fixe le plan, la photo place le point

La carte vue de haut ne permet qu'un placement grossier, mais elle donne de façon fiable **la profondeur** d'un point : la distance de la caméra au mur, au poteau, à la bordure. La photo, elle, ne donne pas la profondeur, mais donne la **position fine** du point vu de côté (un angle de fenêtre, un seuil, un sommet).

Le recalage combine les deux en deux gestes, que l'on peut alterner librement :

1. **Sur la carte**, on **glisse** les points de la mesure à peu près à leur place (sur le bord du bâtiment de l'orthophoto ou du cadastre) : cela définit le **plan calé** de la mesure ;
2. **Dans la visionneuse**, on **vise à nouveau** chaque point avec précision : il est replacé à l'intersection de la nouvelle visée et du plan calé.

### 5.3 Glisser un point sur la carte

**Poignées de la carte.** Pendant une mesure de hauteur (`GROUND_MODES`), chaque point de la mesure a sur la carte une poignée déplaçable (marqueur MapLibre, infobulle « Glisser pour recaler ce point sur la carte », `Carte.showHandles`, `src/carte.js:1811`) :

- **glisser une poignée** recale le point à l'endroit où on la lâche (la croix, les traits et l'étiquette suivent pendant le glisser, le calcul est refait au lâcher : `Session.move_handle`, `py/core/session.py:873`) ;
- **glisser ailleurs** déplace la carte, la molette zoome, comme d'habitude.

Si le recalage donne un calcul impossible, il est annulé avec le message de l'erreur.

**Points concernés.** Tous les points des mesures affichées (`Measure.picks`), mesures terminées comprises. Pour une hauteur (plan vertical face à la caméra), seul le **pied** se glisse, mais le **sommet le suit du même décalage** : la mesure garde sa forme sur la carte, seule sa place change, et les deux points sont recalés. Une nouvelle visée de l'un ou l'autre dans la visionneuse reste ensuite à cette profondeur (section 5.5).

**Calcul d'un point glissé.** Sa position horizontale est celle de la carte ; son altitude est celle du **rayon de visée** à cette distance de la caméra :

```
z = z_caméra + distance · tan(élévation)
```

Le point reste donc sur la direction cliquée dans la photo, à la profondeur lue sur la carte. Pour une hauteur, il en résulte

```
H = distance · (tan e_sommet − tan e_pied)
```

qui ne dépend plus ni du terrain, ni de la hauteur de caméra : seulement de la distance lue sur la carte et des deux angles visés.

### 5.4 Le plan calé de la mesure

Glisser des points définit un **plan vertical**, mémorisé avec la mesure :

| Points glissés | Plan calé |
|---|---|
| un seul | vertical, passant par lui, de normale horizontale orientée vers la photo qui avait visé ce point (elle reste fixe ensuite, même si l'on vise depuis une autre photo) |
| deux (ou plus) | vertical, passant par les deux premiers : c'est **le mur tracé sur la carte** (s'ils sont distants d'au moins 20 cm ; sinon, comme pour un seul point) |

Le plan reste mémorisé jusqu'au prochain glisser, qui le redéfinit. Pour une largeur le long d'un mur, il faut glisser **les deux** points : avec un seul, le plan est face à la caméra et non le long du mur.

### 5.5 Viser à nouveau dans la visionneuse

**Sélection.** Entre deux mesures (pas au milieu de l'une d'elles), **clic droit** dans la visionneuse sur la croix d'un point, à 8 pixels au plus d'elle (`CROSS_PX`, `src/visionneuse.js:77` ; en degrés, `SELECT_ANGLE` = 1° dans le calcul) : un **cercle jaune** l'entoure. Le message indique s'il sera placé dans le plan calé ou sur sa surface d'origine.

**Nouvelle visée.** Le **clic gauche suivant**, même tout près du repère (une correction fine l'est toujours), remplace le clic d'origine du point :

- si la mesure a un plan calé, le point est pris à l'**intersection du nouveau rayon et du plan calé**, qu'il ait été lui-même glissé ou non : la carte donne la profondeur, la photo la position dans le plan, latérale et en hauteur ;
- sinon, il est simplement visé à nouveau sur la surface de la mesure (le sol, par exemple).

**Annuler.** « Effacer », tant qu'un point est sélectionné, annule la sélection sans effacer la mesure.

**Alterner.** On peut glisser à nouveau sur la carte (le point repart à la position lâchée et le plan est redéfini), puis viser à nouveau, autant de fois que nécessaire.

### 5.6 Ce que montre la visionneuse

Chaque repère est **reprojeté** là où la caméra voit le point 3D :

- un point glissé **le long de sa visée** (plus près ou plus loin) ne bouge pas dans l'image : la caméra le voit toujours dans la même direction, seule la valeur change ;
- un point glissé **de côté** se déplace dans l'image, et le trait avec lui ;
- l'étiquette prend toujours la nouvelle valeur.

Le message de l'action en cours rappelle le nombre de points recalés et visés à nouveau, et chaque résultat se termine par « Point mal placé : glissez-le sur la carte. » (`py/core/measures.py:479`)

### 5.7 Déroulés types

**Hauteur d'une porte dont le pied est caché par une voiture.**

1. Mode « Hauteur d'un objet » : cliquer le pied (sur la voiture, faute de mieux), puis le haut de la porte.
2. Sur la carte, glisser le pied sur le bord du bâtiment, devant la porte.
3. Dans la visionneuse, clic droit sur la croix du pied (cercle jaune), puis clic gauche sur le seuil de la porte.

Sur scène simulée (porte de 2,10 m dans un mur à 6 m, hauteur de caméra fausse de 40 cm) : 1,69 m avec les clics bruts, 1,97 m une fois le pied glissé sur la carte à 30 cm près, puis **2,11 m** après avoir visé le seuil, le pied étant placé à 3 cm de sa vraie position.

**Largeur d'une fenêtre ou d'un portail le long d'un mur** : exemple retiré avec la longueur parallèle à la route (21/11/2026).

**Poteau dont le pied est cliqué trop haut.** Glisser le pied à sa place sur la carte suffit : sur scène simulée (pied cliqué 20 cm trop haut, caméra fausse de 40 cm), le pied passe de 5,3 m à 6,0 m de la photo et la hauteur entre le point cliqué et le sommet est retrouvée exactement (2,80 m). Pour la hauteur depuis le vrai pied, viser ensuite ce pied dans la photo.

### 5.8 Précision et limites

- **Incertitude.** Chaque point glissé est supposé placé à ±0,5 m sur la carte : sur une hauteur à 6 m, cela fait environ 8 %. Viser à nouveau ne la réduit que dans le plan (position latérale et hauteur) ; la profondeur reste celle de la carte. Elle est d'autant meilleure que l'orthophoto est précise et bien calée, et que le bord du bâtiment y est net.
- **Bord de toiture.** Sur l'orthophoto, on voit souvent le **débord de toit**, pas le pied du mur ; le cadastre ou la BD TOPO donnent mieux l'emprise au sol. Un débord de 50 cm à 6 m fausse une hauteur d'environ 8 %.
- **Décalage de l'orthophoto.** Une orthophoto non vraie (« ortho » classique) décale les bâtiments hauts, leur sommet étant vu de biais.
- **Plan vertical uniquement.** Le plan calé est vertical : il ne convient pas à un objet incliné (toiture, talus).
- **Pas de reprise après fermeture.** Les résultats gardés (liste « Mesures », export CSV ou GeoJSON) ne contiennent ni les clics ni les points recalés : une mesure ne peut plus être recalée après la fermeture de la page. Le calage à la main des photos, lui, est conservé dans le navigateur (section 6).

---

## 6. Le calage des photos

Les calages mesurent les défauts propres à une photo ou une séquence, à partir d'éléments connus de la scène. Ils s'appliquent ensuite automatiquement à toutes les mesures et visées, sont rappelés dans la liste « Position » de l'onglet Informations, et le calage à la main est **conservé dans le navigateur** (stockage local de la page, clé `calage`, `src/app.js:929`), d'une session à l'autre, jusqu'à ce qu'il soit refait ou effacé (seules les observations sont stockées : verticales cliquées ; les corrections en sont recalculées). Le panneau « Calage manuel » retire les verticales d'une photo, ou de toutes les photos (`calage_purge_photo`, `calage_purge_all`). Les mesures déjà faites sont recalculées après un nouveau calage (section 0.6).

Le recalage d'une mesure sur la carte (section 5) et le calage des photos sont complémentaires : le premier corrige **une mesure** après coup ; le second corrige **la photo ou la séquence** pour toutes les mesures à venir.

### 6.1 Inclinaison (objets verticaux), par photo

**But.** Trouver la vraie verticale dans le repère de la photo. Un véhicule penche (dévers d'environ 2 %, soit 1,1°, freinage, trottoir), et une caméra est rarement de niveau : 0,5° suffit à fausser d'un mètre un point au sol à 15 m. Le roulis fausse surtout les mesures prises sur le côté du véhicule.

**Clics.** Pied puis sommet d'objets bien verticaux (poteau, angle de façade, montant de portail), montant d'au moins 3° dans l'image, pied et sommet à moins de 30° de cap l'un de l'autre.

**Calcul.** Les directions du pied `b` et du sommet `s` définissent un plan contenant la vraie verticale, de normale `n = b × s`. La verticale `v = (a, b, 1)` doit vérifier `n · v = 0` pour chaque objet ; ces équations sont résolues par moindres carrés (avec un amortissement minime qui donne la plus petite correction compatible). Toute direction est ensuite tournée (formule de Rodrigues) de la rotation qui ramène `v` au zénith.

**Un ou deux objets.** Un objet ne corrige que l'inclinaison vue de côté dans sa direction (correction partielle, signalée) ; deux objets à environ 90° l'un de l'autre corrigent l'inclinaison complète ; au-delà, le résidu contrôle la cohérence. Une inclinaison de plus de 10° est refusée.

**Vérification.** Caméra simulée penchée de 2,5° : retrouvée exactement avec deux poteaux, un point au sol étant ensuite corrigé au centième de degré.

Le calage à la main sur deux objets ou plus l'emporte sur l'inclinaison automatique (section 6.1 bis). Sur **un seul objet**, il la complète au lieu de l'écraser : l'inclinaison automatique sert d'a priori (pondéré par son incertitude), l'objet corrige la composante qu'il voit, l'autre reste celle du calcul automatique. « Effacer » retire le calage à la main et rend la main au calcul automatique.

### 6.1 bis Inclinaison automatique, par photo

**Constat.** Diagnostic du 12/10/2026 sur 28 photos imajbox (cas de validation n° 1) : les panoramas ne sont pas mis à niveau. La caméra penche de 1 à 3° avec le véhicule ; le tangage suit la pente de la route (corrélation 0,95), le roulis son dévers. Sans correction, un point au sol à 6 m est déplacé d'environ 37 cm par degré.

**Quand.** Depuis le 20/11/2026 : à l'activation de « Mesure » pour la photo affichée, puis au premier clic sur une autre photo, sauf en hauteur et en relevé depuis le 29/11/2026 (calcul à la demande, en calage vertical) ; ordre unique des sources d'inclinaison dans `Calibration.tilt`, `docs/CALCULS.md` § 1.3. L'application télécharge la photo HD (7 à 8 Mo pour l'imajbox) et calcule en arrière-plan (3 à 5 s). Seule la dernière photo cliquée est analysée : si l'on clique sur une autre photo avant la fin, le téléchargement de la première est interrompu et rien n'est enregistré (elle sera reprise au prochain clic sur elle). Le résultat est gardé en mémoire pour la session (`Calibration.auto`, une entrée par photo analysée) : une photo n'est analysée qu'une fois. Les clics faits sur la photo avant la fin du calcul sont corrigés à son arrivée, et leurs mesures recalculées.

**1. Verticales de la photo** (`core/autotilt.py`). Sur une photo de niveau, les arêtes verticales du monde (angles de façades, poteaux, encadrements) restent verticales dans l'image équirectangulaire ; la caméra penchée, elles s'inclinent selon une loi connue. La photo est décodée à 6 144 px de large, dans la bande de 3 à 45° au-dessus de l'horizon (le sol, les véhicules et la voiture de prise de vue sont en dessous). Par bandes de 2,5° : sommes du gradient horizontal le long de droites de pentes variées (transformée de Radon locale) pour repérer les arêtes rectilignes, puis position de l'arête sur chaque ligne (centre du gradient) et droite des moindres carrés. Chaque segment est traité comme un objet vertical cliqué (6.1) ; moindres carrés sur toutes, avec rejet itératif à 3 écarts-types (arbres, toits, objets penchés). Pentes cherchées jusqu'à ±6,8° : une verticale vue à 45° au-dessus de l'horizon penche de deux fois l'inclinaison de la caméra. Résultat retenu avec au moins 40 segments et une incertitude de moins de 0,25°, calculée dans la direction la moins contrainte (verticales toutes du même côté : une composante mal connue) et en comptant les arêtes distinctes, une même arête donnant un segment par bande.

**2. Pente et dévers du LiDAR HD**, faute de verticales (campagne). Plan du sol ajusté sur 15 points du LiDAR HD sous le véhicule (1,5 m devant et derrière, 0,8 m de chaque côté, sous les roues) : le tangage suit la pente, le roulis le dévers. Cette estimation n'est utilisée que sur une séquence où **au moins trois photos calées par leurs verticales** confirment que la caméra suit le véhicule (écart-type de moins de 0,8°) : une caméra portée à pied ou stabilisée n'est pas concernée. Le décalage moyen entre verticales et LiDAR (fixation de la caméra) est ajouté.

**Validation (cas de validation n° 1, photos réelles).**

| | Résultat |
|---|---|
| Inclinaison imposée à une photo réelle (1° en long, 1° en travers) | retrouvée à 0,05–0,2° près |
| Photos calées par leurs verticales | 19 sur 28 (cas n° 1, centre-ville), 21 sur 28 (cas n° 2, bourgs et quartiers pavillonnaires, ciel couvert) ; ±0,05 à 0,24° annoncés |
| Comparaison avec un détecteur de segments de référence (OpenCV LSD) | 0,11° d'écart médian, 0,48° au plus |
| LiDAR comparé aux verticales, en validation croisée (18 photos) | 0,4° en long, 0,5° en travers ; décalage de fixation +0,2° et −0,2° |
| Photos de campagne (10 sur 28) | estimées par le LiDAR, ±0,5° |

**Limites.** Calcul seulement pour les photos 360° (équirectangulaires) ; numpy est nécessaire ; sans numpy, seule l'estimation LiDAR reste possible, et seulement si la séquence a déjà été validée. Une photo sans verticales sur une séquence non validée reste non calée : la liste « Position » le signale.

### 6.2 Hauteur de caméra (longueur connue), par séquence

**But.** Mesurer la hauteur réelle de la caméra, dont les mesures au sol dépendent proportionnellement.

*Calage par clics retiré de la page le 16/10/2026 ; seuls les calages gardés ou importés sont relus.*

**Référence.** « au sol » (deux extrémités : place de stationnement de 2,30 à 2,50 m, bande de passage piéton de 0,50 m, trait de marquage, longueur mesurée sur l'orthophoto) ou « en hauteur » (pied puis sommet d'un objet de hauteur connue), avec sa longueur réelle.

**Calcul.** Recherche par dichotomie, entre 0,3 et 6 m, de la hauteur qui redonne la longueur connue, avec le vrai profil de terrain et les clics corrigés de l'inclinaison. Incertitude : inclinaison de la photo (commune aux deux clics, voir 3.5) et visée de chaque clic (±0,1°), en somme quadratique. Plusieurs références se combinent (moyenne pondérée par `1/σ²`).

**Recalculée.** Les clics bruts, leur profil de terrain et la longueur connue sont conservés : la hauteur est recalculée quand le calage de la photo change (inclinaison automatique arrivée ensuite, calage refait). Un calage fait par une version précédente, qui n'enregistrait que la valeur, reste utilisé tel quel ; le rappel du calage invite à le refaire.

**Conseils.** Référence proche (moins de 10–15 m) et, au sol, **en travers** de la vue : dans l'axe, une longueur est la différence de deux distances et elle est bien moins précise.

**Effet.** La hauteur calée remplace la valeur saisie de `h` pour les mesures de la séquence, sauf pour les photos à position vérifiée précise, dont la hauteur vient de l'altitude GPS (section 2.7) (l'altitude du sol `z_sol` reste celle du profil de terrain, section 2.5), (ce calage n'a plus d'entrée dans la page : la hauteur calée n'existe qu'à titre de référence de calcul, `Calibration.camera`). Sur scène simulée (caméra à 2,30 m, panneau à 1,90 m) : 2,30 m retrouvés, et une voie de 3,50 m mesurée 3,50 m au lieu de 2,89 m.

### 6.3 Cap et position (repères sur la carte), par séquence

**But.** Corriger le cap de la séquence et, avec assez de repères, la position GPS des photos, par **relèvement**.

*Calage par clics retiré de la page le 16/10/2026 ; seuls les calages gardés ou importés sont relus.*

**Clics.** Un repère net (poteau, angle de bâtiment, borne) cliqué dans la photo, puis sur la carte (glisser pour déplacer la carte, Échap pour annuler). Ce calage n'a plus d'entrée dans la page depuis le 16/10/2026 (`CALIBRATION_MODES`, `py/core/session.py:32`) : la section reste comme référence de calcul.

**Calcul.** Trois inconnues communes aux photos des repères, le décalage de cap `θ` et le décalage de position `(sx, sy)`, ajustées par moindres carrés (Gauss-Newton) sur

```
gisement(Mᵢ − Pᵢ − s) = yᵢ + θ
```

avec un **a priori** sur chaque inconnue : cap juste à ±0,5° (matériel de relevé) ou ±3° (autres appareils), position GPS juste à ±sa précision. Chaque repère est pondéré par la précision de sa visée (clic à ±0,1°, repère sur la carte à ±0,5 m).

**Conséquences.**

- **Un repère** corrige surtout le cap, sans jamais le dégrader ; pour le cap, choisir un repère **lointain** (à 100 m, 2 m d'erreur GPS faussent déjà le cap de plus de 1°).
- **Trois repères ou plus, bien répartis** autour de la photo recalent aussi la **position** ; des repères **proches** y sont alors utiles.
- À partir du quatrième, un repère incohérent avec ce que prévoient les autres (plus de quatre écarts-types et de 1°) est refusé.
- Le recalage ne vaut que pour les photos à **moins de 300 m** de celles qui l'ont servi (le GPS dérive au fil d'une séquence). Il part toujours de la position GPS d'origine.

**Ordre de grandeur (simulation).** GPS faussé de 1,7 m et cap de 1°, cinq repères à 30–120 m pointés à ±0,5 m : erreur de position médiane ramenée de 1,70 m à 0,29 m sur 200 tirages, aucun bon repère refusé. Un objet triangulé ensuite depuis deux photos passe de 1,40 m à 0,44 m d'erreur. (calage par clics retiré de la page le 16/10/2026 ; seuls les calages gardés ou importés sont relus)

### 6.4 Ordre conseillé

1. **Inclinaison**, qui intervient dans tous les autres calculs : automatique en général (6.1 bis) ; à caler à la main quand la liste « Position » l'indique non calée.
2. Hauteur de caméra : connue par la monture du véhicule ou l'écart RTK − sol (section 2.5), sinon à régler à la main (le calage de la hauteur par longueur connue, 6.2, et celui du cap et de la position par repères, 6.3, n'ont plus d'entrée dans la page ; calage par clics retiré le 16/10/2026, seuls les calages gardés ou importés sont relus).
3. Puis mesurer, et **recaler sur la carte** les mesures qui le demandent (section 5).

---

## 7. Affichage et gestion des mesures

- **Mesures conservées.** Une mesure terminée reste affichée dans la visionneuse (sur la photo où elle a été prise) et sur la carte quand on en commence une autre, qu'on change de mode ou qu'on arrête de mesurer.
- **Effacer et refaire.** « Effacer » (↶, ou Ctrl+Z) annule le dernier geste de mesure (point, sommet, sélection d'un point) ; « Refaire » (↷, ou Ctrl+Y) rend ce que le dernier « Effacer » a retiré (`Session.undo`, `redo`). **Tout effacer** supprime les mesures affichées, les points gardés et les visées de la session (`Session.clear_all`) ; les résultats déjà validés de la liste se retirent un à un par leur croix « × ».
- **Garder les mesures.** Une hauteur terminée n'entre dans la liste « Mesures » qu'après « Valider la mesure » ; un point triangulé, après « Valider le point triangulé ». La liste s'exporte en CSV (point-virgule, virgule décimale) ou en GeoJSON (boutons de l'onglet Mesures) ; la dernière série reste proposée à la visite suivante (« Résultats précédents », avec leurs propres exports CSV et GeoJSON). Il n'y a ni couche GeoPackage « Panoramax – mesures », ni enregistrement d'un fichier de couche : le relevé d'objets a sa propre couche SIG (`docs/GUIDE.md`).
- **Visionneuse.** Croix jaune vif (`#ffeb00`) aux points cliqués, bien visibles sur la peinture routière, trait de mesure rouge (`#e53935`, 4 px, `src/mesure.js:360`) devant les croix, étiquette de la valeur (à côté du trait pour une hauteur), cercle jaune autour d'un point sélectionné.
- **Carte.** Mêmes croix jaunes aux points cliqués, trait rouge de la mesure (`#e53935`, `src/carte.js:13`) et étiquette, poignées déplaçables en mesure de hauteur (section 5.3).

---

## 8. Sources d'erreur et ordres de grandeur

| Source | Ordre de grandeur | Effet principal | Remède |
|---|---|---|---|
| Pied masqué ou cliqué au-dessus du sol | quelques dizaines de cm à plusieurs mètres de profondeur | point au sol derrière le mur, distance et hauteur trop grandes | glisser le point sur la carte, viser à nouveau (section 5) |
| Hauteur de caméra | ±10 à 20 % si non calée | hauteurs proportionnelles | hauteur de la monture ou calée (2.5) ; recalage sur la carte, qui l'élimine (5.3) |
| Inclinaison de la caméra | 0,5 à 3° (1 à 3° sur l'imajbox) | mesures au sol : `δd ≈ d²/h · δe`, surtout sur le côté (roulis) | inclinaison automatique (6.1 bis : ±0,1 à 0,2°, ±0,5° par le LiDAR) ; calage d'inclinaison à la main (6.1) ; recalage sur la carte |
| Terrain | creux, bosses, ponts, bordures | distances au sol | pente de Theil-Sen (3.1) ; recalage sur la carte |
| Position GPS de la photo | 2 m (relevé) à 5 m et plus | position absolue des points ; peu d'effet sur les longueurs prises sur une photo | pondération (4.4) ; recalage par repères (6.3, plus d'entrée dans la page) |
| Cap de la photo | 0,3° à plusieurs degrés ; +0,5° si arrondi | triangulation : `t · tan ε` de décalage latéral | cap EXIF précis (2.4) ; recalage du cap (6.3, plus d'entrée dans la page) |
| Position sur la carte | ±0,5 m (orthophoto), débord de toit | profondeur d'un point recalé | choisir le cadastre ou la BD TOPO plutôt que le bord de toit |
| Incidence rasante sur un plan | erreur en `1/sin(incidence)` | hauteur sur une façade vue de biais | photo plus en face ; avertissement sous 15° |
| Précision du clic | 1 pixel = 0,03° sur une image de 12 288 px, bien plus sans zoom | toutes les mesures | zoomer avant de cliquer |
| Assemblage 360° | quelques pixels près des raccords | décalages locaux | éviter les raccords |
| Décalage temporel GPS / prise de vue | à 50 km/h, 10 ms = 14 cm | position le long de la route | recalage par repères (6.3, plus d'entrée dans la page) |

---

## 9. Pistes d'amélioration des calculs

### Exploiter mieux les données existantes

- **Inclinaison fournie par la caméra** : lire `PosePitchDegrees` et `PoseRollDegrees` (XMP GPano) quand ils sont renseignés et non nuls.
- **Inclinaison lissée le long de la séquence** : l'inclinaison du véhicule varie lentement d'une photo à l'autre (5 m) ; combiner les photos voisines réduirait le bruit des photos pauvres en verticales.
- **Cap lissé** : combiner le cap EXIF avec la direction de la trajectoire et un décalage de montage constant.
- **Axe de la route** ajusté sur plusieurs photos, ou cliqué par l'utilisateur.

### Recalage sur la carte

- **Accrochage** : accrocher les points glissés aux sommets et aux arêtes des couches de bâtiments (cadastre, BD TOPO), avec des outils d'accrochage.
- **Plan calé depuis une couche** : prendre directement le plan dans l'arête de bâtiment la plus proche, sans glisser.
- **Plan incliné** défini par trois points connus en 3D (triangulés), pour les toitures, talus et rampes.

### Mesures sans hypothèse de sol ni de hauteur de caméra

- **Points réutilisables** : relier les points mesurés entre eux (polyligne, surface, angle) et les enregistrer avec leur altitude.

### Modèles et données plus riches

- **LiDAR HD de l'IGN** : MNT à 50 cm (ponts et ouvrages mieux traités) et nuage de points ou modèle de surface, pour intersecter un clic avec la façade ou l'objet réellement visé.
- **Ajustement en bloc** de toutes les photos d'un tronçon à partir de points homologues détectés automatiquement (structure à partir du mouvement), contraint par le GPS et quelques repères.
- **Dérive GPS modélisée** le long de la séquence au lieu d'une portée fixe de 300 m.
- **Décalage temporel** estimé par séquence.

### Incertitudes et contrôle

- **Propagation complète** des covariances (terrain, axe de la route, corrélations entre sources) au-delà de la somme quadratique d'écarts à ±1 écart-type.
- **Clic assisté** : accrochage sur un bord détecté dans l'image, affinage sous-pixel.
- **Contrôle croisé** automatique sur deux photos voisines.

---

## 10. Pistes d'amélioration de la prise de vues

### Matériel

- **GNSS corrigé** (RTK ou PPK, centimétrique) : le plus grand gain pour la triangulation et le report sur la carte.
- **Centrale inertielle** enregistrant cap, roulis et tangage dans les métadonnées (`GPSImgDirection` au centième, `PosePitchDegrees`, `PoseRollDegrees`), plutôt qu'une boussole perturbée par la carrosserie.
- **Caméra haute définition** à l'assemblage soigné (faible parallaxe entre objectifs).
- **Synchronisation** des horloges de la caméra et du GNSS.

### Installation

- **Fixation rigide et de niveau**, vérifiée au niveau à bulle : l'inclinaison est la première source d'erreur des mesures au sol.
- **Hauteur connue et constante**, mesurée au mètre ruban et indiquée dans la description de la séquence.
- **Raccords d'assemblage** orientés vers des zones sans intérêt pour la mesure.

### Acquisition

- **Espacement de 2 à 5 m** entre photos, pour des visées sous des angles variés.
- **Vitesse modérée** : moins de flou, moins de décalage temporel.
- **Plusieurs passages** (aller et retour, voies différentes) pour des visées croisées et des GPS indépendants.
- **Bonnes conditions** : lumière diffuse, chaussée sèche ; éviter les assemblages HDR qui créent des images fantômes.
- **Repères de contrôle** visibles : bornes géodésiques, marques de dimensions connues, points levés au GNSS.
- **Pieds de façade dégagés** autant que possible (éviter les rues encombrées de véhicules), pour des pieds visibles au contact du sol.

### Publication

- **Conserver les métadonnées précises** à l'envoi : cap au centième, précision GPS, inclinaison.
- **Pleine résolution.**
- **Décrire la séquence** : caméra, hauteur de montage, support, GNSS.

---

## 11. Annexe : paramètres du code

| Paramètre | Valeur | Rôle | Fichier |
|---|---|---|---|
| `DEFAULT_CAMERA_HEIGHT` | 1,90 m | hauteur de caméra par défaut (réglage) | `core/measures.py` |
| `AIM_ERROR`, `UNCALIBRATED`, `OBJECT_ERROR` | 0,1°, 2°, 0,2° | visée d'un clic ; inclinaison d'une photo non calée ; écart d'un objet vertical cliqué | `core/calibration.py` |
| `CAMERA_ERRORS` | 5 cm (altitude GPS), 15 cm (saisie) | incertitude de la hauteur de caméra | `core/measures.py` |
| `MAX_DISTANCE` | 60 m | portée maximale d'un point au sol | `core/ground.py` |
| `MAX_TOP_OFFSET` | 45° | écart de cap maximal entre pied et sommet d'une hauteur | `core/ground.py` |
| `MAX_RANGE` | 100 m | portée maximale d'un point sur un plan | `core/geometry.py` |
| `GRAZING` | 15° | incidence sous laquelle une visée sur un plan est signalée | `core/geometry.py` |
| `SELECT_ANGLE` | 1° | écart maximal entre un clic et un repère pour le sélectionner, en degrés (le clic droit de la page passe par `CROSS_PX`) | `core/measures.py` |
| `CROSS_PX` | 8 px | distance maximale entre un clic droit et une croix pour la sélectionner | `src/visionneuse.js` |
| `MAP_ERROR` | 0,5 m | précision d'un point placé sur la carte (recalage, repères, façade) | `core/calibration.py` |
| `AIM_ERROR` | 0,1° | précision d'un clic dans la photo zoomée | `core/calibration.py` |
| `HEADING_ERROR` | 1° | erreur de visée supposée en triangulation | `core/triangulation.py` |
| `SURVEY_HEADING_ERROR`, `SURVEY_ACCURACY` | 0,5°, 2 m | matériel de relevé | `core/triangulation.py` |
| `GPS_ACCURACY`, `GPS_WARNING` | 3 m, 5 m | précision GPS supposée, seuil d'avertissement | `core/triangulation.py` |
| `MIN_ANGLE`, `MAX_DISTANCE` | 3°, 500 m | croisement minimal et distance maximale d'un point triangulé | `core/triangulation.py` |
| `STRONG_ANGLE`, `WEAK_ANGLE` | 20°, 15° | croisement sous lequel le calcul 3D sert ; sous lequel le calcul en plan prévient | `core/triangulation.py` |
| `ELEV_ERROR`, `CLICK_ERROR`, `ALT_ERROR` | 2°, 0,1°, 5 cm | inclinaison non calée, pointé, altitude relative des caméras (calcul 3D) | `core/triangulation.py` |
| `GROUND_ERROR`, `GROUND_SLOPE_ERROR`, `LIDAR_ERROR` | 10 cm, 2 cm/m, 8 cm | sol tiré des photos (dévers, prolongement) ; sol LiDAR lu au point | `core/triangulation.py` |
| `COMMON_TILT` | 0,1° | part commune de l'inclinaison calée des photos d'une séquence | `core/triangulation.py` |
| `SPREAD_WARNING` | 3 | visée écartée des autres de plus de 3 fois son erreur : signalée | `core/triangulation.py` |
| `GROUND_REUSE`, `GROUND_ASKS` | 1 m, 3 | sol LiDAR lu gardé à moins de cette distance ; lectures successives au plus | `core/tools.py` |
| `MAX_TILT`, `MIN_SPAN`, `MAX_LEAN` | 10°, 3°, 30° | contrôles du calage d'inclinaison | `core/calibration.py` |
| `MAX_DISTANCE`, `TANGENT` | 15 m, ±10 m | choix du tronçon BD TOPO et direction locale | `core/roads.py` |
| `CELL`, `RETRY` | 0,001° (~100 m), 30 s | maille de lecture des tronçons, nouvel essai après une panne | `core/roads.py` |
| `ELEV_MIN`, `ELEV_MAX`, `BAND_DEG` | 3°, 45°, 2,5° | bande et bandes d'analyse des verticales | `core/autotilt.py` |
| `MAX_SLOPE`, `EDGE_BIN` | 0,12 (6,8°), 0,3° | pente maximale d'une verticale dans l'image ; segments d'une même arête | `core/autotilt.py` |
| `WIDTH` | 6 144 px | largeur de décodage de la photo | `core/autotilt.py` |
| `MIN_SEGMENTS`, `MAX_SIGMA` | 40, 0,25° | conditions pour retenir l'inclinaison des verticales | `core/autotilt.py` |
| `LIDAR_ALONG`, `LIDAR_ACROSS` | 1,5 m, 0,8 m | grille LiDAR sous le véhicule | `core/calibration.py` |
| `LIDAR_MIN_PHOTOS`, `LIDAR_MAX_SIGMA` | 3, 0,8° | validation du modèle LiDAR d'une séquence | `core/calibration.py` |
| `REACH` | 300 m | portée du recalage | `core/calibration.py` |
| `CAMERA_MIN`, `CAMERA_MAX` | 0,3 m, 6 m | plage de recherche de la hauteur de caméra | `core/calibration.py` |
