<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

## Vue du dessus (essai, branche `birdeye`)

Explication d'ensemble (construction de l'image, recalages, pourquoi et comment) : `docs/BIRDEYE.md`. Ici, le
détail et les chiffres des essais.

Le sol de la photo 360° est reprojeté sur la mini-carte, à ±15 m de la caméra (`src/dessus.js`) : un
maillage de 1 m suit le MNT LiDAR HD lissé sur 2 m le long de la route et 0,5 m en travers (sinon un plan horizontal), posé à la hauteur de caméra sous la
photo. Lissage (`smoothTerrain`, 08/11/2026) : sur l'A38 (`f9f83571`), le MNT s'écarte d'une surface lisse de 1,7 cm
(écart type, 5 cm au plus) sous la chaussée, et la rive, à 5 m de la caméra, ondulait de 3,5 cm (13,7 au plus) ; lissé,
0,4 cm (0,8 au plus). Largeurs entre lignes comparées à l'orthophoto (22 vues, 2 500 largeurs) : écart médian 1,93 %
sans lissage, 1,85 % avec ; variation d'une même largeur le long de la route 0,49 puis 0,29 %. Lissage seulement le long de la route depuis le 14/11/2026 : lissés aussi en travers, le bombement et les caniveaux d'une rue (1 m de large, 15 à 19 cm de creux) disparaissaient, et les bouts des bandes d'un passage piéton à 5 m dérivaient de 30 cm (`57c93b75-964f-4645-9a9f-5a9000d549ca`, ville : écart au LiDAR brut de 4,5 à 2,6 cm, écart milieu-caniveau de 11 à 2,5 cm). L'inclinaison et la hauteur de la route sous le véhicule, et le tangage lu sur les lignes, gardent le lissage sur 2 m dans les deux sens. Chaque point y reçoit le pixel qui le voit, inclinaison et cap de la séquence compris
(rotation identique à `Calibration.uncorrect`). Image affichée de 2 048 px (1,5 cm par pixel, carte zoomable
jusqu'à 0,6 cm par pixel) ; les calculs (hauteur, raccords, position) gardent 1 024 px. La photo (12 288 px de large)
est plus fine jusqu'à 10 m : un pixel couvre au sol 0,2 cm en travers et 0,5 cm le long à 4 m, 0,5 et 2,6 cm à 10 m
(caméra à 2,05 m) ; les voisines, chargées à 6 144 px, deux fois plus. Cette vue sert à la mesure sur la carte (« longueur ») : un segment de droite tracé en deux clics sur la
carte, mise pour cela à la place et à la taille de la visionneuse (et inversement). Aucun point n'est ramené
sur une perpendiculaire à la route. La longueur rejoint les résultats de la séance (`App.add_map_length`,
`py/web_app.py`), avec son incertitude (`shownError`) et les photos qui ont fourni ses deux bouts. Un bout hors
de la vue : longueur sur le fond de carte seul, sans incertitude, marquée « hors vue », pour un contrôle rapide de
cohérence (orthophoto).
Zone idéale d'une largeur : ±4 m en face de la caméra (axe :
trajectoire entre les photos voisines, à défaut cap de la photo), sur ±8 m en travers, là où le tangage
pèse le moins (essai du 08/11 sur les lignes peintes, vue lissée contre orthophoto : écart de largeur 1,2 à
1,5 % jusqu'à 4 m en long, 2 % au-delà ; pas de dégradation en travers jusqu'à 9 m). L'incertitude affichée
vaut au moins 5 % de la longueur (écart à l'orthophoto, plus bas). Les 3,5 % qu'elle comptait en plus en travers
(bandes de passages piétons à 0,483 m pour 0,50 m) venaient du roulis de la caméra, corrigé depuis le 13/11/2026
(roulis par défaut de la campagne 2025, ci-dessous).

Les photos précédente et suivante complètent l'image sous le véhicule seulement : hors du masque du véhicule de la
photo affichée, celle-ci n'est pas retouchée. Masque au plus près (09/11/2026) : contour du véhicule dans le panorama,
lu sur 12 photos de la séquence pour les photos de relevé (`readOutline`, marge de 1,5°, forme symétrique sans encoche ; à défaut
celui du véhicule du profil de campagne, champ `outline`, `VEHICLE_OUTLINES` (#76), puis de sa hauteur de caméra, `OUTLINES`), sinon ellipse au sol de ±5,8 m en long et ±2,9 m en travers.
Dessous, la voisine où l'erreur due à l'inclinaison est la plus faible, comptée trois fois près de son propre véhicule
(`SHADE`, ombre portée et reflets) ; une voisine sans inclinaison ne sert qu'à défaut d'une autre. Chacune a sa position, sa hauteur et son
inclinaison, posées sur le même terrain. Une distance entre deux points de photos différentes
additionne l'erreur de chaque point et leur position relative (5 cm en RTK vérifié, sinon 30 cm).

Avec « Véhicule masqué » (éteint par défaut : la photo affichée seule), raccords recalés (`alignJoin` et
`blockShifts`, `src/dessus.js`) : une voisine qui ne
s'accorde pas avec la principale fait une marche au raccord. Les deux photos sont dessinées seules (3 cm par pixel),
filtrées en passe-haut ; dans leur zone commune sûre (hors véhicule et reflets, à moins de 11 m de chaque caméra), des
blocs de 48 px (1,4 m), tous les 20 px, sont cherchés de l'une à l'autre sur ±40 px par corrélation normée (transformée
de Fourier) : grain, marquages, plaques. Une quadrique ajustée autour du pic donne les directions où il est net : une
ligne en long ne fixe que le travers, un passage piéton ou une plaque les deux. Le déplacement d'un point du sol
(u devant, v à gauche de la voisine, hauteur H) dû à une petite erreur de sa pose vaut, en long,
`tu + t (H² + u²) / H + r u v / H + l v + e u` et, en travers, `tv + t u v / H + r (H² + v²) / H - l u + e v`
(t tangage, r roulis, l lacet, e échelle, tu et tv décalage). Ces six termes sont ajustés aux moindres carrés,
mauvaises correspondances écartées, avec un a priori qui garde près de 0 un terme mal déterminé (écarts types 0,3 m,
1°, 0,5 % : même caméra, même hauteur ; plus lâche, l'échelle se confondait avec le décalage le long de la
route et tordait l'image au-delà du raccord), **hors de la zone du raccord** (±1,5 m) : l'écart y est mesuré avant
et après, sur des blocs que
l'ajustement n'a pas vus. La correction est gardée si l'écart médian baisse et qu'elle reste dans des bornes
plausibles (1,2 m, 3°, 6 %). La voisine est alors dessinée au point déplacé ; la principale ne bouge pas, et son
erreur d'échelle reste à caler (tangage). Pas de recalage sans assez de sol net en commun.

Essai hors application du 07/11/2026 : écart médian au raccord de 10,8 à 2,9 cm sur 38 raccords de route (A38,
RD 1074, D33), de 17,6 à 3,9 cm sur 14 en agglomération (passage piéton, village), tous améliorés ; 6 paires de
village sur 20 sans assez de sol commun. Il remplace un recalage par les seules lignes en long (8,3 à 3,6 cm sur la
route, rien en ville). Sur les photos de référence (`tests/essai-dessus-reference.html`) : A38 5,3 → 1,6 et
7,3 → 3,2 cm, passage piéton (d946f2cf-cddc-4476-a414-35aee429c05a) 5,0 → 2,9 et 16,5 → 2,8 cm.

La hauteur de caméra est lue sur les photos elles-mêmes. Avec une hauteur fausse dans un rapport `k`, le
sol projeté depuis deux caméras distantes de `b` se décale de `b (1 - k)` : ce décalage, cherché par
corrélation dans le grain de la chaussée, donne la hauteur, indépendamment de l'orthophoto et de la
peinture. Il faut le terrain et l'inclinaison des deux photos ; une mesure n'est gardée que si elle se
stabilise (corrélation d'au moins 0,2, entre 1,5 et 2,6 m). La valeur retenue est la médiane des
mesures de la séquence dans la session ; sans mesure valable, l'image garde la hauteur RTK moins sol.
Sur 28 paires de 11 séquences de 2025 : environ 1,92 m du 21/05 au 09/06, environ 2,05 m du 26/06 au
10/07. Cette méthode mesure l'échelle en long ; plusieurs sites donnent environ 8 % de plus d'après
l'orthophoto, en travers, sans explication à ce jour.

L'erreur sur un point au sol à la distance `d` vaut environ `(H² + d²) / H × δ` pour une erreur
d'inclinaison `δ` (radians), et `d × Δz / H` pour un écart de sol `Δz`. L'image est donc grisée
au-delà de 10 m. L'incertitude affichée (un écart-type) combine l'inclinaison sur ses deux axes, la
hauteur de caméra et l'écart du sol (2 cm sur LiDAR, 10 cm sur sol plat). Cet écart est corrélé entre deux points proches
(gaussienne de portée 2 m, `GROUND_CORRELATION` : le terrain est lissé sur 2 m) : sur une courte distance, il agit comme une
échelle (`L × Δz / H`) ; compté indépendamment à chaque bout jusqu'au 13/11/2026, il donnait 7 à 13 cm pour une bande de
passage piéton de 0,50 m vue à 5 m (2,5 à 5 cm depuis, plancher de 5 % compris). Les objets en relief
s'étalent : seuls les points réellement au sol sont à leur place.

Scène de synthèse (`tests/essai-dessus.html`, sol en dévers de 3 %, caméra penchée) : traits de
peinture retrouvés à moins de 4 cm, aussi sous le véhicule et par-delà le raccord entre photos. Pas encore de comparaison à des longueurs mesurées sur le terrain.

Sans verticale à lire (rase campagne), l'inclinaison vient de la route : le véhicule est supposé posé sur le
plan ajusté au MNT sur ±2,5 m en long et ±1,5 m en travers. L'A38 penche d'environ 2,5 % en travers et 1,2 %
en long, ce qui expliquait l'écart entre tirets devant et derrière. Les verticales gardent la priorité.
Le roulis ne suit qu'une part du dévers (100 % depuis le 10/12/2026, 70 % avant ; fixe, `ROLL_SHARE` de `py/web_pose.py` repris par `src/dessus.js` ; elle sert aussi au roulis par défaut des mesures hors vue du dessus, rang 6 du § 1.3 ; l'option d'essai « Roulis » y ajoute un roulis en degrés, ±2°, 0° par défaut, positif : penché à droite, côté droit plus bas ; `groundUp` compte positif vers la gauche, d'où `gs = 1,0 × dévers + tan(défaut de campagne − réglage)`) : sur la RD 1074
(`81049c82-2ea6-481f-b0d0-a6a1864e5ea0`, véhicule dans la voie de droite), l'écart entre lignes de rive vaut 6,37 m sans roulis et 6,90 m
avec tout le dévers, pour 6,58 m sur l'orthophoto (environ 40 % du dévers) ; sur l'A38, environ 75 %. Le roulis
déplace surtout la ligne la plus éloignée de la caméra, d'où l'impression d'un milieu étiré. Le tangage suit la
pente entière (tirets de 3 m retrouvés devant et derrière).
Défaut de roulis par défaut de la campagne 2025 (profil de campagne daté, `CAMPAIGN_PROFILES` de `py/web_profils.py` : producteur, période, degrés), ajouté au roulis
tiré du dévers (`groundUp`) : campagne 2025, +1° (véhicule penché à droite). Une erreur de roulis δ fait varier la largeur d'une bande de
passage piéton (0,50 m) comme 1 + 2 s δ / H (s : écart en travers à la caméra, H : hauteur de caméra) : la pente des
largeurs en travers donne δ, indépendamment de l'échelle. Sur 25 passages piétons (13/11/2026), roulis restant
+0,98° en médiane par la route (23 vues), −0,08° par les verticales (15 vues), sans lien avec le dévers ; −1° le
ramène près de 0 (+1,08 → +0,12° et +0,26 → −0,27° sur deux sites). La triangulation des coins des bandes redonne
0,499 m (25 largeurs, ±5 cm par coin). À mesurer pour chaque campagne ou producteur.
Option d'essai « Tangage » : tangage ajouté à la pente (défaut de fixation de la caméra, ±2°). Sur la D33
(`dbdaa47b-6e4d-4416-b352-ab324cb14735`, 20/06/2025), la chaussée se resserre vers l'avant sans réglage (environ 5 % sur 12 m) ; à l'œil, le
meilleur roulis vaut 45 % du dévers sur la RD 1074 et 100 % sur l'A38, pour des dévers voisins (2,5 et 3 %).
Tangage réglé à l'œil par l'auteur : de -0,2 à +0,5° selon la séquence, sans règle par période, mais identique
(+0,2°) sur deux portions de l'A38 d'une même séquence. Roulis et tangage sont donc retenus par séquence, dans le
navigateur (`web-measures/dessus-reglages`) ; la barre d'état l'indique (« réglé à la main »). Sans réglage, le
tangage est celui de la fiche de la séquence (0 sans fiche) ; depuis le 10/12/2026 il n'est lu sur les raccords que si l'utilisateur le demande (`setSeamPitch`, éteint par défaut, jamais avec une fiche) (`learnPitch`, voir docs/BIRDEYE.md § 4.1 ; deux recalages appliqués seulement, écart
au raccord sous 5 cm, `JOIN_GOOD`) : échelle de la voisine avant moins celle de
l'arrière, environ 9,6 % pour 1° de tangage ; retenu et appliqué par photo (`web-measures/dessus-tangages`) : il bouge
sur une bosse ou un creux, que le plan de la route ne suit pas ; médiane de la séquence pour une photo sans le sien.

Photo marquée sur un pont par le cœur (`Session.mark_bridge`, BD TOPO à 8 m au plus dans le sens de la séquence : le même critère que pour
les mesures ; avant le 22/11/2026 la vue du dessus détectait elle-même un pont à moins de 20 m, dessus ou dessous), la vue se passe du terrain
LiDAR HD : le MNT n'a pas le tablier (sol sous le pont). Tablier supposé plan et horizontal
(maillage à plat, `deck`) : inclinaison par la route (tangage de la séquence et roulis par défaut de la campagne 2025 seulement,
±1,5° pour la pente du tablier, jusqu'à 3 %). Hauteur de caméra : pour les photos de relevé, son véhicule d'après la date
(profil de campagne, `py/web_profils.py` : 1,93 m avant le 24/06/2025, 2,07 m ensuite, ±0,04 m) ; autres photos, lue entre photos sur les
verticales, sinon calée pour la séquence, sinon le réglage. Avant le 13/11/2026 : sol plat sans inclinaison et 1,90 m par défaut, bandes
de passage piéton à 0,44 m au lieu de 0,50 (f2a245d0-aeea-4249-ba9c-fad83b442a23, pont A ; 7dcdccf9-3c52-4c54-bc5b-de72740a7967, D977 bis). Le même pont A (bbf7a0be-f532-4362-afb4-114268317258) : tangage lu sur les raccords à
-1,2° avec le MNT, raccords 33,5 → 1,3 cm sur sol plat.
**Sol supposé plat près d'un pont (depuis le 26/11/2026)** : pont BD TOPO à 15 m au plus de la photo à vol d'oiseau (`roads.flat_ground`, tablier le plus proche, tout sens) : plan horizontal à la hauteur de caméra à la place du relief (`pose.flat`) ; incertitude de sol `FLAT_SIGMA` = 0,1 m, inclinaison et mesures inchangées. Le remblai à moins de 15 m du tablier y passe ; le cas suivant ne vaut plus qu'au-delà.
Photo non marquée près d'un ouvrage (remblai en pente qui mène au tablier, 7dcdccf9-3c52-4c54-bc5b-de72740a7967 : LiDAR +3,2° de tangage, juste ;
le sol plat donnait 0°) : le terrain LiDAR est gardé ; ses points sous l'emprise de l'ouvrage (tronçon BD TOPO en pont orienté comme la
séquence, à moins de `roads.DECK_HALF_WIDTH` = 6 m de l'axe, entre ses extrémités : `roads.deck_mask`, `pose.deck`) sont écartés, car ils
décrivent le sol sous le tablier. Vue du dessus : maillage rempli par un tablier horizontal à l'altitude de la culée (terrain LiDAR au bord de l'emprise, côté photo, le long de l'axe), indisponible s'il en reste moins
de 60 %. Même écart (sans palier : plan ajusté sur les points gardés) dans le cœur, pour la grille `LIDAR_GRID` de l'inclinaison (`TiltChecker`, `calibration.lidar_slopes` : plan ajusté sur
les points gardés, aucune pente s'il en reste moins de `LIDAR_MIN_KEEP` = 10 sur 15) et pour le terrain web (`web_terrain.slopes`) : avec la portée
de 8 m du marquage, ces grilles étroites (±1,7 m, ±2,9 m) n'atteignent l'emprise que d'une photo à la culée non encore marquée.
Le calage du tangage sur l'orthophoto (lignes de peinture repérées sur elle et sur chaque photo, essai du 07/11/2026)
a été retiré le 08/11/2026 au profit du tangage lu sur les raccords. Le tangage lu sur les lignes et les bords de la route d'une photo seule (`linesPitch`, 13/11/2026 ; une erreur δ change l'échelle en travers de 1 + a δ / H à la distance a le
long) a été retiré le 10/12/2026, avec `learnLines`, `LINES_*` et `src/dessus-cv.js` `linesPitch` (historique : docs/BIRDEYE.md § 4.1).
**Ordre unique des sources d'inclinaison** (décision de l'auteur, 10/12/2026), le même que `Calibration.tilt` pour les mesures (`docs/calculs/01-communs.md`, § 1.3) :
1 réglage à la main (réglette de tangage ou de roulis, calage sur l'orthophoto : `manualTilt` de `src/dessus.js`), qui prime sur tout, même sur les verticales de la photo ;
2 verticales de la photo (case « Calage par les verticales », `verticalsOn`, `pose.up`) ; 3 fiche de la séquence (`pose.profile`) avec la pente et le dévers LiDAR sous la photo
(`groundUp`, tangage `pitch_default`) ; 4 modèle LiDAR sans fiche (`pose.up`, appliqué avec la case des verticales) ; 5 tangage lu sur les raccords (`learnPitch`)
seulement si l'utilisateur l'a demandé (`setSeamPitch`, éteint par défaut, jamais pris avec une fiche) ; 6 route seule (`groundUp`). Écarts avec le Python : la vue applique les
verticales (2) et le modèle LiDAR (4) seulement quand la case « Calage par les verticales » est cochée (coche d'office en zone d'habitation, décoché ailleurs : à revoir en phase 2), alors que les mesures les prennent toujours.
Option « Position calée sur l'orthophoto » (décochée par défaut depuis le 20/11/2026, à cocher dans les réglages de la vue du dessus ; `locate` et `orthoShift`) :
dès la photo principale prête, son profil en travers de la chaussée (6 m de part et d'autre, 9e décile le long, hors
véhicule) est corrélé à celui de l'orthophoto, sur ±1,2 m ; au-delà de 30 cm d'écart, la vue s'y pose (décalée en
travers), sinon la position GPS est gardée. Un appariement ligne à ligne ne convient pas ici :
herbe et bordures donnent des pics sur l'orthophoto (14 « lignes » sur la D33), la médiane des écarts tombait à
0,17 m pour 0,71 m. En cas d'écart, le GPS est à suspecter avant l'orthophoto : au même endroit de la D33, la
séquence du 04/07/2025 (photo 6c6e4972-f565-4198-84fe-24ab72d95398, « RTK vérifié ») est décalée de 0,71 à 0,75 m en travers, translation pure,
alors que celle du 20/06/2025 tombe sur l'orthophoto à 5 cm près. Écart trouvé sur les autres photos de référence :
A38 0,11 m, RD 1074 0,19 m, D33 0,02 m, petite RD sans peinture 0,31 m (calée, de justesse : bords d'enrobé seuls),
village sans accord (position gardée). Limite : un décalage de plus de 1,2 m serait pris pour celui d'une autre ligne. Le calage du tangage sur l'orthophoto trouvait, sur 6 photos réglées à l'œil par l'auteur (07/11/2026), 0 / +0,1 / +0,4
/ +0,2 / -0,2 / +0,2° pour +0,5 / +0,5 / +0,2 / +0,2 / -0,2 / 0°.

Photos de relevé : hauteur du véhicule d'après la date de prise de vue (profil de campagne, `py/web_profils.py`, 1,93 ou 2,07 m), avant toute
autre sauf une hauteur calée pour la séquence (voir docs/BIRDEYE.md § 4.2 ; ordre de `Session.camera_of`, #59). Autres photos, hauteur de caméra par séquence : médiane des hauteurs vérifiées (GPS RTK moins sol) des photos vues de la séquence, dès
3 photos, gardée dans le navigateur (`web-measures/dessus-hauteurs`) ; une même séquence de l'A38 allait de 1,83 à
2,36 m d'une photo à l'autre. Chaque caméra est posée à cette hauteur au-dessus du plan de la route sous le véhicule
(moyenne du terrain sur ±2,5 m x ±1,5 m), plutôt que sur un seul point du maillage.

Raccords entre photos (D33, `fb158480-3fc0-4382-ba1d-d5c962f81c71`) : des marches de 10 cm sur la rive (4,2 m de la caméra) et 3 à 5 cm sur l'axe
(1,6 m) viennent du tangage. Au raccord, la principale voit le point devant elle et la voisine derrière la sienne :
une erreur de tangage δ change leurs échelles en travers en sens opposés, d'environ 2 x 2,6 m x δ / H x s. Elles
disparaissent entre +0,3 et +0,5° (réglage à l'œil de l'auteur : +0,5° ; calage sur l'orthophoto : +0,1°).

Validation (07/11/2026, A38, 20 photos de relevé prises une à une, relevé automatique ; tirets de norme 3 m et 15 cm),
sans puis avec cette inclinaison : tirets à 4-9 m devant 3,29 puis 2,98 m, derrière 2,72 puis 3,03 m ; écart médian
à 3 m (4-14 m) 0,40 puis 0,21 m ; largeur 15,2 cm environ avant comme après. Écart entre lignes de rive comparé à
l'orthophoto IGN (écart médian par photo) : en face de la caméra 3,9 puis 2,7 %, à 4-6 m 4,2 puis 1,9 %, à 6-10 m
5,2 puis 2,4 %. Non validé hors autoroute, en virage ni sur un toit de chaussée marqué ; le MNT ignore les ponts.

L'orthophoto sert d'étalon pour un écart de plusieurs mètres : la période des tirets varie de moins de 0,1 % entre les
vols de 2017, 2020, 2023 et 2025, alors qu'elle va de 12,82 à 13,11 m selon le site (13 m en norme). Le marquage étant
repeint chaque année, l'écart entre lignes change un peu d'un vol à l'autre. Elle ne convient pas pour une largeur de
peinture (15 cm, pixel de 20 cm).

Essais à la main de l'auteur (07/11/2026, petite route départementale, en agglomération et en rase campagne) :
la chaussée de la vue se raccorde plutôt bien à celle de l'orthophoto. Elle montre aussi la chaussée cachée par
les arbres sur l'orthophoto.

Photos de référence de la vue du dessus (photos de relevé, choisies par l'auteur), à reprendre pour chaque changement :

| Cas | Photo | Séquence, date |
|---|---|---|
| A38, autoroute | `66d45404-a22d-4b07-8bc8-1f3edcdf1b8a` | `5bab4dc2`, 03/07/2025 |
| RD 1074 | `6f585daf-8e96-448d-9efb-2523927bc8c9` | `59d37636`, 07/07/2025 |
| D33, route propre, rives et axe marqués | `dbdaa47b-6e4d-4416-b352-ab324cb14735` | `a88c160e`, 20/06/2025 |
| Petite RD sans rive, axe en « éclair » souvent effacé | `894c3f0f-3d30-486b-b0f9-c7e6505d8d03` | `61b3aa24`, 10/06/2025 |
| Petite route de village | `e2d81cb7-f303-4cbf-93d7-8a2dbbc7c2b7` | `3e1d703f`, 28/05/2025 |

Essai répétable : `tests/essai-dessus-reference.html` (avec le réseau, quelques minutes) note pour chacune l'état
affiché, la hauteur de caméra et celle lue sur le décalage entre photos, l'inclinaison retenue, et dépose la vue
recomposée dans `tests/captures/` (hors dépôt) pour comparer d'un changement à l'autre. Premier passage
(07/11/2026) : 23 contrôles sur 23 ; hauteur et décalage d'accord à 1,4-2,2 % là où le décalage se mesure
(pas sur l'A38 ni au village).

### Écart d'échelle en long et en travers : essai sur marquages réels (03/12/2026)

But : vérifier l'écart d'environ 8 % entre l'échelle en travers et l'échelle en long, que le banc synthétique
attribuait à un tangage faux d'environ 1°.

Méthode : flèches de rabattement (6,00 m, échelle en long) et bandes de passage piéton (0,50 m, échelle en travers),
mesurées à la main dans la vue du dessus à 2 cm/px avec grille (page `tests/essai-calage-quadrillage.html`, photos
listées dans `tests/mire-calage.js`), profil de campagne choisi par la date. Longueur de flèche : de la pointe au bord
arrière de la queue, le long de la voie. La détection automatique des flèches (`tests/marquages.js`) s'est révélée peu
fiable (flèches coupées ou fusionnées : faux −5 %) ; celle des bandes de passage piéton est fiable.

| Véhicule | Flèches | Médiane | Échelle en long | Échelle en travers (bandes) |
|---|---|---|---|---|
| Clio 2025 | 10 | 6,07 m | ×1,011 | ×1,03 à ×1,05 |
| Clio 2026 | 4 | 6,18 m | ×1,030 | ×1,00 à ×1,025 |
| Captur bleu | 11 | 6,32 m | ×1,053 | ×1,03 à ×1,04 |
| Captur bicolore | 4 | 6,09 m | ×1,015 | ×1,03 |
| Ensemble | 29 | | ×1,028 (écart-type 3 %) | environ ×1,03 |

Deux flèches écartées (enrobé surexposé ou tête anormale).

Conclusions :
- Pas d'écart de 8 % entre long et travers : les deux échelles sont environ 3 % trop grandes, dans le même sens.
- Cause non établie : la hauteur de caméra des profils (1,93 / 2,07 m) est à moins de 1 % des montures mesurées
  (1,94 / 2,055 m) et ne l'explique pas.
- Une même flèche varie de 5 à 10 % d'une photo à l'autre, sans lien avec la distance à la caméra (tangage ou pente
  locale propres à chaque photo).
- Pas de mesure au terrain : la question est laissée là. Le réglage passe désormais par le calage visuel manuel sur
  l'orthophoto (commit d9e27de, #73).
