<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

## 1. Ce qui sert à tous les modes

Les calculs se font en mètres dans un **plan tangent local** (est, nord) autour d'une photo ou
d'un point. Le passage des degrés GPS aux mètres suit l'**ellipsoïde WGS 84** : rayon du
parallèle vers l'est, rayon de courbure du méridien vers le nord, à la latitude du point
(`_local`, `_geographic` de `core/triangulation.py`, `toLocal`, `toLonLat` de `src/dessus.js`).
Jusqu'au 14/11/2026, une sphère de 6 371 km faussait les longueurs de 0,3 % en est-ouest et de
0,05 % en nord-sud vers 47° N (3 cm sur une largeur de 10 m) ; la vue du dessus était étirée
d'autant en est-ouest sur la carte.

### 1.1 D'un clic à une visée

Un clic dans la photo 360° donne une direction depuis la caméra. Elle est tirée du **cap EXIF**
(juste à 0,3° près sur les photos de relevé, alors que le `view:azimuth` de Panoramax est
arrondi) et corrigée par l'**inclinaison** de la photo (§ 1.3). La position de la caméra est
celle du GPS de la photo.

### 1.2 Position vérifiée (voyant RTK)

Panoramax annonce souvent une précision générique. La séquence est jugée précise à **±0,10 m**
si l'EXIF déclare 0,20 m ou moins. Sinon, il faut une position corrigée (`GPSDifferential`) et
une hauteur de caméra constante sur les photos voisines (jusqu'à 20, à moins de 60 m). Cette
hauteur vaut l'altitude GPS, convertie en NGF-IGN69 par la grille RAF20, moins le sol LiDAR HD.
Elle est jugée constante si son écart-type est d'au plus 20 cm sur 8 photos au moins, si elle
est la même à 15 cm près sur les deux moitiés de la portion et si elle reste plausible (0,5 à
4 m). Si la portion autour de la photo est refusée, deux autres portions de la séquence sont
essayées.

Sans position vérifiée, les mesures restent possibles mais sont signalées comme probablement
incohérentes. La hauteur de chute d'un pont n'est pas calculée.

> **Dérive verticale RTK (#88, 07/12/2026) :** même sur une séquence vérifiée RTK, l'altitude GPS
> présente une dérive lente d'environ **±10 à 15 cm** (constatée sur 271 collections CD21 entre
> séquences d'un même jour comme au fil d'une même séquence — par exemple `067905af` du 27/05/2025 :
> `2,15 m` en début de trajet puis `1,78–2,02 m`, médiane globale `1,946 m` sur 1 852 points pour
> un profil Clio 5 à `1,93 m`). L'écart `RTK − sol LiDAR HD` ne sert donc que de borne indicative
> et passe après le profil de campagne et la hauteur calée pour la hauteur de caméra.

### 1.3 Inclinaison de la photo

Les panoramas ne sont pas mis à niveau : la caméra penche de 1 à 3° avec le véhicule, et 1°
déplace d'environ 37 cm un point au sol à 6 m. L'inclinaison automatique est calculée en
arrière-plan à la demande : en calage vertical, à l'activation de « Mesure » pour la photo
affichée, puis au premier clic sur une autre photo (`App.set_active`, `_check_tilt`) ; la vue du
dessus et la largeur dans la visionneuse la lancent à l'affichage (`birdeye_request`). Elle n'est
plus lancée d'elle-même en hauteur ni en relevé d'objets (`App._no_auto_tilt`, depuis le
29/11/2026) : ces modes utilisent l'inclinaison déjà calculée de la photo, sinon la suite de
l'ordre ci-dessous (fiche avec la pente LiDAR, modèle LiDAR sans fiche, raccords si demandés, route seule), sinon rien (±2°).

**Un seul ordre de priorité** (décision de l'auteur, 10/12/2026), défini à un endroit, `Calibration.tilt` (`py/core/calibration.py`),
pour les mesures (hauteur, relevé, visées) comme pour la largeur dans la visionneuse
(§ 8.8) ; la vue du dessus applique le même ordre (`layerOf` de `src/dessus.js`, voir `docs/calculs/06-vue-du-dessus.md`). Les sources propres à la page sont fournies par `App`
(`_ground_tilt`, `_sheet_tilt`, `_has_sheet`, `_seam_tilt`, `_campaign_tilt`, `py/web_pose.py`) et rangées par les crochets
`ground_tilt`, `sheet_tilt`, `has_sheet`, `seam_tilt`, `campaign_tilt` de `Calibration` :

1. **réglage à la main**. (a) Le réglage de la vue du dessus pour cette photo, SEULEMENT s'il est réglé à la main (réglette de tangage ou de roulis, calage sur
   l'orthophoto : `birdeye_ground`, `App.birdeye_tilt_set`, champ `manual`) ; il contient déjà le roulis par défaut de la campagne : il
   n'est pas ajouté une seconde fois ; source « vue du dessus (réglée à la main) ». La route que la vue du dessus applique sans réglage n'est plus
   une inclinaison retenue : elle reste annoncée à part (champ `route`), comme témoin de la confiance. (b) Dessous, le **calage à la main** : pied et sommet de deux objets verticaux à environ 90° l'un de l'autre
   (« clics », mode « Calage vertical »). Avec un seul objet, il est complété par la source suivante de la liste (« clics +
   verticales », « clics + route (LiDAR HD) + profil », « clics + lidar » ou « clics + roulis de
   campagne ») ;
2. **verticales de la photo** : arêtes verticales (façades, poteaux) repérées entre 3 et 45°
   au-dessus de l'horizon, puis moindres carrés avec rejet des arêtes penchées. Le résultat est
   retenu avec 40 segments au moins et une incertitude sous 0,25° (±0,05 à 0,25°)  ;
   **indicateurs de qualité** (`autotilt.fit`, sans effet sur l'estimation ni sur les refus ; ticket #66) : `edges` (arêtes
   distinctes : pieds regroupés en grappes de 1,5° au plus (`EDGE_MERGE`), distinct du compte à 0,3° du σ), `gap` (plus grand secteur d'azimut sans arête, degrés), `sigma_pitch` et `sigma_roll`
   (incertitude par axe : covariance σ²·A⁻¹ de la verticale, avec le facteur √(segments/arêtes) du σ global, projetée sur les
   axes de `calibration.tilt_components` : avant (sin h, cos h), droite (cos h, −sin h), h = cap de la photo ; des arêtes
   seulement devant et derrière contraignent le roulis, pas le tangage), et `fragile` avec sa raison : secteur sans arête
   au-delà de 150° (« verticales d'un seul côté »), moins de 8 arêtes (« peu d'arêtes distinctes »), ou incertitude par
   axe au-delà de 0,15° (« incertitude élevée sur le tangage / le roulis »). Seuils `FRAGILE_GAP`, `FRAGILE_EDGES`,
   `FRAGILE_SIGMA` : provisoires, à caler sur des photos de référence. Gardés avec les verticales de la photo (absents des
   anciennes entrées : affichage inchangé). Les verticales à seuil élargi (incertitude jusqu'à 0,5°, `LOOSE_SIGMA`) ont été retirées le 10/12/2026 : seules les verticales fiables servent ;
3. **fiche de la séquence avec la pente LiDAR** (`has_sheet`, `sheet_tilt`) quand la séquence a une fiche (profil de campagne daté) et que la route est lisible ; sans fiche, la même route sert de **route seule** au rang 6.
   **« route (LiDAR HD) + profil »** (depuis le 27/11/2026 ; `_route_ground`, `_campaign_tilt`, `_route_up` de `py/web_pose.py`) : la même inclinaison que la vue
   du dessus par la route (`groundUp` de `src/dessus.js`). Tangage = pente du LiDAR HD le long du cap sous la caméra (`auto[pic]["lidar"][0]`, plan de 15 points,
   `LIDAR_GRID`, la lecture déjà faite pour le dévers : aucune requête de plus pour elle) + tangage du profil (0 sans), tangentes ajoutées ; roulis = défaut du
   profil + 100 % du dévers (`_roll_default`). Incertitude : tangage `ROUTE_PITCH_SIGMA` = 0,5°, roulis `ROUTE_ROLL_SIGMA` = 1,0° (provisoires ; mires du 27/11/2026 :
   flèches de rabattement, route seule avec tangage du profil, écart résiduel de 0,3 à 0,4° ; passages piétons, roulis à ±1°) ; `sigma` = 1,0° (l'axe le moins sûr),
   `sigma_pitch` et `sigma_roll` à côté. Conditions, toutes : sol **LiDAR HD** (ni RGE ALTI ni source inconnue), photo ni sur un pont ni à `BRIDGE_FLAT_RADIUS`
   (15 m) d'un pont (`flat_ground`, BD TOPO ; ponts encore inconnus : non), relief **non douteux** : le diagnostic #67 de la vue du dessus, porté dans `py/core/relief.py`
   (mêmes seuils, relus dans `src/dessus.js` par `tests/coeur/test_relief.py` : `RELIEF_MIN_VALID` 0,9, `RELIEF_MAX_RMS` 0,10 m, `RELIEF_MAX_SLOPE` 8 %, `RELIEF_MAX_BREAK` 2°), lu
   par `TiltChecker` (une requête LiDAR HD de plus par photo analysée : 91 points, zone de 12 m devant × ±3 m, `autotilt.fetch_relief`) et gardé dans l'entrée `auto`
   (« relief »). Écarts avec la vue du dessus : la part de points reçus est comptée sur la zone utile (pas sur la grille de ±15 m) et un plan illisible (moins de 6
   points) compte comme douteux ; une entrée gardée par une version précédente n'a pas de diagnostic (relief non diagnostiqué : le cas ci-dessous). Source
   « route (LiDAR HD) + profil », repérée « fallback » (pas une inclinaison calée ; même au rang 3 : le voyant « Inclinaison » reste rouge ou jaune), famille « constante » (ni témoin
   ni contre-témoin). Ligne d'état : « inclinaison non calée : route (LiDAR HD) + profil, tangage +3,2°, roulis -0,4° (±1,0°) ».
4. **modèle LiDAR de la séquence, sans fiche** (pente et dévers du MNT LiDAR HD, plus le décalage de la fixation
   appris sur la séquence par ses verticales, § 6.1 bis de `docs/MESURES.md` ; **jamais pris quand la séquence a une fiche** : la fiche du rang 3 passe devant, `Calibration.has_sheet` ; le modèle reste alors un témoin de la confiance, `tilt_sources`) ; ou, option expérimentale quand les
   verticales manquent, **terrain hors agglomération** : pente et dévers du MNT LiDAR HD sous la
   caméra (grille de ±2,5 m × ±1,5 m, 55 points), plus le décalage de la fixation appris sur des
   photos de village de la même séquence, calées par leurs verticales (3 au plus, 12 analysées
   au plus). Précision environ ±0,6° ;
   **Photo sur un pont** (depuis le 22/11/2026) : le LiDAR décrit le sol sous l'ouvrage, pas le tablier. La photo est marquée à son
   ouverture, même hors mesure (`Session._mark_bridge`, BD TOPO `roads.on_bridge`, `Calibration.bridge_pics`, enregistré avec le
   calage) : son LiDAR (brut, modèle de la séquence et option « terrain hors agglomération ») n'est jamais retenu au rang 4, et elle
   n'entre pas dans le modèle LiDAR de sa séquence (`Calibration.lidar_model` : son écart verticales − LiDAR serait aberrant). Ses
   verticales (rang 2) restent valables ; sans elles, la chaîne passe aux rangs 3, 5 et 6, ou à rien. Auparavant, seul le mode
   « sur un pont » de la mesure (`set_bridge`, proposé en mesure seulement) écartait le LiDAR : une photo regardée hors mesure gardait
   un tangage LiDAR de +3° sur le tablier (2eed13c0-cb03-437f-9752-2f3b6b0d0478, 7dcdccf9-3c52-4c54-bc5b-de72740a7967) ;
5. **tangage lu sur les raccords, seulement si l'utilisateur l'a demandé** (depuis le 27/11/2026, plus jamais automatique depuis le 10/12/2026 : `Calibration.seam_pitch`, `set_seam_pitch` ; côté page `setSeamPitch` de `src/dessus.js`, éteint par défaut, l'interface de l'option viendra ; `_seam_tilt` de `py/web_pose.py`, source « tangage lu sur les raccords »). La vue du dessus lit le
   tangage de la photo sur les raccords avec ses voisines (`learnPitch` de `src/dessus.js` : au moins deux raccords recalés, une voisine devant et une
   derrière, lecture de 2° au plus ; la vue l'applique et l'affiche « lu sur les raccords de la photo ») et l'annonce avec le reste (champ `pitch_read` de
   `App.birdeye_tilt_set`, gardé dans `birdeye_pitch` : 60 photos, il survit à une annonce nulle de la vue, pas au rechargement de la page ; absent si le
   tangage est réglé à la main, si la séquence a une fiche ou si l'option n'est pas demandée). Le tangage lu est **relatif à la route** : la pente du LiDAR HD sous la caméra s'y ajoute
   (tangentes ajoutées, comme `groundUp`), sans le tangage du profil de campagne (la lecture est absolue). Roulis : celui de la route, défaut du profil + 100 %
   du dévers. Elle ne s'applique que si la route est lisible (mêmes conditions que la route du rang 3, ci-dessus) : sinon la pente à lui ajouter est
   inconnue. Incertitude : tangage `RACCORD_PITCH_SIGMA` = 0,2° (provisoire, mires du 27/11/2026 : tangage lu sur les raccords juste à 0,1 à 0,2° près), roulis
   `ROUTE_ROLL_SIGMA` = 1,0° ; le cœur n'a qu'une incertitude par inclinaison : l'axe le moins sûr, le roulis, la donne (`sigma` = 1,0°) ; `sigma_pitch` et `sigma_roll`
   sont rendus à côté. Elle passe devant la route seule (6), jamais devant le réglage à la main, les clics, les verticales de la photo (2), la fiche (3) ni le modèle LiDAR (4) (une photo avec une fiche ne la prend jamais), et n'entre pas dans `photo_only` (la vue du dessus ne relit pas ce qu'elle a produit). Un objet cliqué est complété par elle
   (« clics + tangage lu sur les raccords »). Famille « mixte » pour la confiance (ni image ni terrain : jamais témoin). Les mesures déjà faites sur la photo
   sont recalculées à l'arrivée ou au changement de la lecture, comme pour les autres sources (`birdeye_tilt_set` rend « changé », `_recompute`) : une mesure
   n'a pas de valeur figée, elle suit l'inclinaison retenue de sa photo ;
6. **route seule** : sans fiche, « route (LiDAR HD) + profil » ci-dessus (tangage nul), puis, route non lisible (conditions non remplies), avec ou sans fiche :
   **roulis par défaut seul** (`_roll_default` de `py/web_pose.py`, source « roulis de campagne » en interne), en degrés, véhicule penché à droite
   positif : **défaut de campagne** (champ `roll` du profil de campagne daté, `py/web_profils.py`, par exemple +1° pour les photos de relevé en 2025) **moins la part du dévers**, `−atan(ROLL_SHARE · tan(dévers))`
   avec `ROLL_SHARE` = 1,0 (0,7 avant le 10/12/2026 ; mesurée le 10/12/2026 sur 236 fenêtres de l'ajustement par fenêtre des 23/06, 24/06, 10/07 et 11/07/2025 : régression roulis/dévers 0,95 [0,89 ; 1,00], 1,02 [0,97 ; 1,06] avec l'accélération latérale ; dispersion du roulis entre fenêtres 0,47° à 0,7 contre 0,37° à 1,0 ; un véhicule à l'arrêt repose sur le plan de la route) et le dévers du LiDAR HD sous la photo (`auto[pic]["lidar"][1]`, positif : droite plus haute ; route qui monte vers la
   droite : véhicule penché à gauche, roulis négatif, comme `groundUp`). Le dévers n'est pris que si le sol vient du LiDAR HD (`lidar_source`
   de l'entrée `auto`, pas RGE ALTI ni une entrée sans source) et que la photo n'est pas sur un pont ; sinon le défaut de campagne seul. S'applique aussi
   en ville et hors campagne (défaut 0 : la part du dévers seule) ; rien (rang 7) si le roulis par défaut vaut 0 sans dévers. Ce sont les rangs 1 à 5 qui priment :
   jamais de double application du dévers (le LiDAR du rang 4 le contient déjà à 100 %, les verticales le mesurent). La verticale est vue penchée de ce roulis
   vers la gauche du cap (signe changé pour le cœur, voir la convention du roulis ci-dessus), le
   tangage est inconnu ; incertitude de tangage `UNCALIBRATED` (2°), au moins celle du roulis
   (champ `roll_sigma` du profil, ±1° d'une photo à l'autre ; `ROLL_SIGMA_DEFAULT` sans profil). **Tangage de la campagne** (depuis le 27/11/2026) : au lieu d'un tangage nul,
   ce cas du rang 6 donne le tangage du profil (`pitch`, `pitch_sigma`, `_pitch_default` de `py/web_pose.py`, 0 sans profil ; degrés, positif : caméra relevée vers l'avant par
   rapport à la route, comme la réglette de la vue du dessus) : Renault Clio 5 blanche (2025 et 2026) +0,7 ± 0,3°, Renault Captur (bleu et bicolore) +0,2 ± 0,3°. La pente de la route n'est pas lue dans ce cas :
   l'incertitude de tangage reste `UNCALIBRATED` (au moins `pitch_sigma`). Sans profil, rien ne change. Ce tangage n'est **jamais ajouté** à un tangage lu (rangs 1, 2, 4 et 5 :
   réglage à la main, clics, verticales, LiDAR du rang 4, qui contient déjà le décalage de fixation appris sur la séquence, raccords). Mire des flèches de rabattement thermocollées
   (27/11/2026, 17 photos de 8 flèches, cote IISR 6,00 m) : avec un tangage lu sur les raccords ou les verticales la flèche sort à 6,00 ± 0,1 m ; sans tangage lu (route seule),
   il manquait +0,7° (+0,65, +0,69, +0,83° sur 3 photos). Ce n'est pas une inclinaison calée : le
   voyant « Inclinaison » reste rouge ou jaune et la ligne d'état dit « roulis par défaut (100 % du dévers + campagne 2025), tangage inconnu » (ou, avec un profil qui donne un tangage, « … tangage +0,7° de la campagne (profil, ±0,3°) » ; ou « … (100 % du dévers) » hors campagne, ou « … de la campagne 2025 seul (dévers
   écarté : photo sur un pont, terrain RGE ALTI…) »). Le défaut de campagne général 2025 (+1,0° ±1,0) a été estimé avec 70 % du dévers et n'a pas été réestimé avec 100 % : il reste une approximation (±1,0°) ; les fiches par séquence (champ `sequences` des profils), elles, ont été réajustées avec 100 % le 10/12/2026 ;
7. **rien** : photo non inclinée, incertitude `UNCALIBRATED` (2°).

**Convention du roulis** : dans l'application (`src/dessus.js`, profils de campagne, panneau de calage, lignes d'état, encart de la droite), le roulis du
véhicule est positif quand il est penché à **droite** (côté droit plus bas, vu dans le sens de la marche), négatif à gauche. Le cœur
(`Calibration.tilt_components`, `up_from_components`, `d_roll`) a la convention d'une rotation de caméra, opposée :
positif quand la verticale vraie paraît penchée vers la droite, soit la caméra penchée à gauche. Le signe est changé en un seul endroit,
`roulis_vehicule_depuis_camera` (`py/web_pose.py`, sa propre inverse), appliqué aux frontières : roulis rendu au panneau de calage et
écart `d_roll` de la confiance (cœur vers véhicule), défaut de la campagne donné au cœur par le rang 6 (véhicule vers cœur). Le calcul
de la route de `groundUp` (`src/dessus.js`) est écrit dans la convention du véhicule : une route qui monte vers la droite penche le
véhicule à gauche (roulis dû au dévers négatif).

La vue du dessus lit, pour ses propres calculs, ce que la photo donne elle-même
(`Calibration.tilt(pic, photo_only=True)` : clics, verticales, modèle LiDAR sans fiche) : elle applique elle-même le réglage à la main, la fiche, les raccords
requis et la route (avec le roulis de campagne) et ne relit pas son propre réglage.

Quand l'inclinaison change (automatique arrivée, réglage à la main de
la vue du dessus modifié), tout est recalculé : une mesure peut changer d'elle-même une ou
deux secondes après.

**Calcul automatique écarté** (`Calibration.auto_off`, « Réinitialiser » du panneau « Calage manuel ») : pour une photo, le rang 2
(verticales de la photo) est sauté, les rangs suivants (fiche, LiDAR sans fiche, route seule) prennent le relais ; les verticales à la main et le réglage de la vue du dessus (rang 1) ne changent pas. Gardé avec le calage (`auto_off`,
liste de photos), repris par l'import et la fusion. Les verticales à la main complètes (au moins deux objets non alignés) passent déjà
devant le calcul automatique ; une seule verticale le complète (« clics + verticales »).

**Jugement des verticales tracées à la main** (`calibration.vertical_report`, panneau « Calage manuel », docs/GUIDE.md) : un
écart automatique ne s'applique à aucune mesure, il sert seulement à signaler (et, sur demande, à retirer) les verticales qui
contredisent les autres. Chaque verticale définit un plan (caméra, pied, sommet) qui doit contenir la verticale vraie ; son écart
est l'angle entre ce plan et un *consensus* : la meilleure verticale vraie tirée d'une paire de verticales (somme des écarts tronqués
à 3 × 0,3°), réajustée sur les verticales qui s'y accordent. L'écart à l'inclinaison de toutes les verticales serait trompeur : une
verticale fausse la tire vers elle et fait paraître fausses les bonnes (essai à 5 verticales dont une de 3° : avec elle, les bonnes
s'écartent de 1,4 à 2,4° ; avec le consensus, de 0°). Échelle = max(0,3°, 1,4826 × médiane des écarts) ; douteuse au-delà de 2
échelles, aberrante au-delà de 3 (constantes `JUDGE_FLOOR`, `DOUBT_FACTOR`, `OUTLIER_FACTOR`). Jugement à partir de 3 verticales (la
plus éloignée seule peut être douteuse), complet à 4 (`JUDGE_MIN`). L'effet d'une verticale est l'angle entre l'inclinaison avec et
sans elle.

**Confiance de l'inclinaison** (`Calibration.tilt_sources`, `tilt_confidence`, `Calibration.confidence` ; 22/11/2026). Une
inclinaison n'est sûre que si une source indépendante la retrouve. Seules deux familles le sont : **image** (verticales à la
main, verticales automatiques) et **terrain** (LiDAR HD par le modèle de la séquence, route de la
vue du dessus = LiDAR + 1,0 × dévers + défaut de campagne). Le LiDAR brut n'est pas un témoin (sans le décalage de caméra
appris sur la séquence) ; le roulis par défaut de la campagne 2025 est une constante, pas un témoin (famille « constante » ; « mixte » : clics
complétés par le terrain, aucun témoin). `tilt_sources(pic, heading)` rend toutes les sources disponibles de la photo (nom,
famille, `up`, `sigma`, tangage et roulis), pas seulement la retenue. Le **LiDAR modèle est calculé sans la photo** (leave-one-out :
`lidar_model` des autres photos de la séquence) : avec elle, son décalage verticales − LiDAR contiendrait ses propres verticales
et les redonnerait, sans les vérifier. La route est celle que la vue du dessus annonce (`birdeye_tilt_set`, champ `route`),
**même quand les verticales priment** (src/dessus.js, `announceTilt`) ; sans vue du dessus ouverte sur la photo, elle manque.
`tilt_confidence(sources, retained, bridge)` (fonction pure) compare la source retenue au meilleur témoin (plus petite
incertitude) de l'AUTRE famille : accord si |Δtangage| ≤ min(1,0°, max(0,5°, 2·√(σ₁² + σ₂²))) ET |Δroulis| ≤ min(1,2°, max(0,7°,
2·√(σ₁² + σ₂²))) (`TILT_AGREE_PITCH`, `TILT_AGREE_ROLL`, `TILT_AGREE_K`, plafonds `TILT_AGREE_PITCH_MAX`, `TILT_AGREE_ROLL_MAX` : au-delà,
l'accord ne garantit plus une mesure utile ; sans eux, la route à ±1° ouvrirait le seuil à 2° ; planchers d'après l'étude de 33 photos : écart médian image/terrain 0,2 à
0,3° en tangage, 0,33 à 0,37° en roulis, au plus 1,07° et 3,08°). États : `confirmee`, `desaccord`, `non_verifiable` (une seule
famille, ou seulement une constante), `pont` (photo de `bridge_pics` : état propre même avec des verticales, le terrain y
décrivant le sol sous l'ouvrage). Hôte : `App.tilt_confidence_of`, recalculée à chaque changement d'inclinaison ; chaque mesure
garde l'état de la photo de son premier clic (`m.confiance`), refait si l'inclinaison de cette photo change. Limites : une mesure
sur plusieurs photos ne garde que l'état de la première ; la route manque tant que la vue du dessus n'a pas calé la photo ; un
accord prouve la cohérence de deux sources, pas leur exactitude.

### 1.4 Terrain

**MNT LiDAR HD** de l'IGN (sol nu à 50 cm, ±0,1 m ; ponts et ouvrages retirés), sinon
**RGE ALTI** (1 m, ±0,4 m) là où il n'est pas encore publié. Les altitudes d'un même calcul
viennent toutes de la même source : lues par paquets de 160 points, elles sont toutes relues en
RGE ALTI dès qu'un paquet a dû y passer (un point manquant en LiDAR HD). Le MNT sert à vérifier la position
(§ 1.2), à l'inclinaison (§ 1.3), à fixer l'altitude d'un point au sol triangulé en 3D (§ 2) et à
tous les profils (§ 7 à 9). Les tronçons de route, ponts, cours d'eau et zones d'habitation
viennent de la **BD TOPO** (WFS de la Géoplateforme).

### 1.5 Profils de campagne datés (#70)

Ce que l'on sait d'une campagne de prise de vue vit dans une table unique, `CAMPAIGN_PROFILES` (`py/web_profils.py`), une fiche par
producteur, véhicule, caméra et période : `id`, `label` (nom court affiché), `producer`, `vehicle`, `camera`, `first` (premier jour
inclus), `end` (jour de fin exclu), `height` et `height_sigma` (hauteur de caméra, m), `roll` et `roll_sigma` (défaut de roulis et
dispersion, degrés ; positif : véhicule penché à droite), `pitch` et `pitch_sigma` (tangage, `None` : inconnu), `outline` (contour du véhicule masqué de la vue du dessus : un par véhicule, #76), `method` et
`provenance` (comment les valeurs ont été obtenues). `profile_of(item)` donne le premier profil dont le producteur figure dans les
fournisseurs (`providers`) de la photo et dont la période contient sa date de prise de vue (la date seule, sans l'heure) ; `None`
sinon. Le profil s'applique tout seul, sans choix : hauteur de caméra du véhicule (`_fleet_mount`, `_mount_height`), défaut de roulis
(`_roll_defect`, § 1.3 rang 6) et son incertitude (`_campaign_tilt`), libellé du roulis par défaut (`_roll_label`, l'année vient de
`first`). `check_profiles` (champ manquant, `first` non antérieur à `end`, chevauchement de deux périodes d'un même producteur) est
exécuté à l'import du module : une table invalide empêche le chargement. Sans profil : hauteur et roulis de campagne inchangés
(réglage, 0°, incertitude `ROLL_SIGMA_DEFAULT` de 1°). Le profil appliqué est dit dans l'étiquette de la vue du dessus
(« Profil : … (du 24/06/2025 au 09/07/2025) »), dans le panneau de calage (« Profil : … ») et dans la colonne `profil` de l'export.
Quatre fiches aujourd'hui, une par véhicule (#75 : la hauteur de la caméra suit le véhicule, pas un montage ; une seule sangle, le
« dispositif large » du 16/06/2025 était une paire de chaussures calant la sangle, sans effet mesuré sur la hauteur ; étude des véhicules
du 27/11/2026 : toit au bas des panoramas, reflets dans les vitrines, parallaxe) : `cd21-2025-renault-clio5-blanche` « CD21 2025, Renault Clio 5 blanche »
(du 01/01 au 23/06/2025, 1,93 m ±0,04, roulis +1,0° ±1,0, tangage +0,7° ±0,3), `cd21-2025-renault-captur-bleu` « CD21 2025, Renault Captur bleu »
(du 24/06 au 09/07/2025, aucune prise de vue le 09/07 ; 2,07 m ±0,04, roulis +1,0° ±1,0, tangage +0,2° ±0,3),
`cd21-2025-renault-captur-bicolore` « CD21 2025, Renault Captur bicolore (2019) » (du 10/07 au 31/12/2025, mêmes valeurs ; le 10/07/2025, premier jour
du véhicule, tangage décalé d'environ −0,6° d'après 9 photos de 4 flèches de rabattement, donc incertain ce jour-là, noté dans la
provenance) et `cd21-2026-renault-clio5-blanche` « CD21 2026, Renault Clio 5 blanche » (du 01/01 au 11/06/2026, fin
exclue au 12/06 : seul le 11/06/2026 est observé, séquence 7d66f208-acb4-46f6-bb23-65d8717557a7 ; 1,93 m ±0,05, roulis +1,0° ±1,0
repris de 2025, non mesuré en 2026 ; à étendre quand d'autres séquences 2026 seront publiées). Les hauteurs possibles de relevé hors campagne connue (`pose.mounts`) sont les hauteurs distinctes des fiches du producteur
(1,93 et 2,07 m, sans doublon) ; l'incertitude de la hauteur (`pose.mount_sigma`) est celle de la fiche de la photo (±0,04 m en 2025, ±0,05 m en 2026) ; hors campagne connue, `fleet_height_sigma`, la plus grande des fiches du producteur (±0,05 m).
Fiches par séquence (#77, 09/12/2026) : la caméra étant posée à la main sur le toit (ventouses) et refixée chaque jour, les journées
des 23/06, 24/06, 10/07 et 11/07/2025 ont chacune une fiche à clé `sequences` (`cd21-seq-AAAA-MM-JJ-véhicule-1`), issue de
l'ajustement commun des raccords de `tools/ajustement_fenetre.py --by-sequence` : tangage et roulis du jour, hauteur par véhicule (Clio 1,90 m,
Captur bleu et bicolore 2,04 m). Ces fiches priment sur les fiches par date pour leurs séquences (`profile_of`) ; la repose est détectée
sur le seul tangage, le roulis du groupe étant la moyenne pondérée de toutes ses fenêtres. Valeurs à vérifier avec l'outil de calage visuel.

