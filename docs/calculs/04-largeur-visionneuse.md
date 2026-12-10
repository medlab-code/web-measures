<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

### 8.8 Largeur dans la visionneuse (expérimental ; ex-« Bords sur la photo »)

Droite au sol tracée dans la photo (`App.nose_line`, `py/web_largeur.py`), que l'utilisateur ajuste aux bords (`src/largeur.js`).
- **Droite** : centre à `d` m devant la caméra sur son axe (cap entre les photos voisines, sinon cap de la photo), orientée
  perpendiculairement à la direction du trajet *à cet endroit* : interpolation angulaire (écart ramené à ±180°) entre l'axe à la photo
  (θ0) et l'axe à la photo suivante (θ1), θ = θ0 + t·(θ1 − θ0), t = `d` / distance entre les deux photos (bornée à [0, 1]). θ1 vient de
  la seule photo suivante : sur un arc de cercle, l'axe à la suivante est le symétrique de θ0 par rapport à la corde photo → suivante,
  θ1 = θ0 + 2·(c − θ0), c = cap de la corde (écarts ramenés à ±180°), |θ1 − θ0| borné à 45° ; θ0 si la suivante manque, est à moins de 1 m
  ou à plus de 20 m. Dans un giratoire de 20 m de rayon, la
  route a tourné de 13° entre la photo et la droite : sans cela elle serait oblique d'autant par rapport au rayon de l'anneau. Un
  écart de plus de 3° est rendu dans `virage` (degrés, pas encore affiché). Points de -12 à +12 m tous les 0,05 m, positifs à droite. En ligne droite (θ = θ0), un point de décalage `x` est au cap `atan2(x, d)` de l'axe et à
  l'élévation `-atan2(H − dz, hypot(x, d))` à sol plat (`dz` = 0 ; relief : voir **Sol**) (sinon, avec δ = θ − θ0 : à `x·cos δ` à droite et `d − x·sin δ` devant la caméra) ; `d` : 5 m par défaut ; les butées près sont 4,4 m (Renault Clio 5 blanche 1,93 m), 4,8 m (2,07 m), 4,5 m sinon, soit le capot de
  `src/dessus.js` (OUTLINES) plus 0,3 m. Direction rendue dans le repère de la photo par `Session._view_of` : calage compris
  (cap de la séquence, inclinaison calée ou lue).
- **Distance de la droite (glissement en profondeur)** : `nose_line(distance, …)` reçoit la distance `d` du centre de la droite devant la
  caméra (0 ou `None` : 5 m, `NOSE_START`, ramenés dans les butées). Butées (`Largeur._nose_range`) : `d_min` = distance du nez (ci-dessus) ; `d_max` = `d_min` + écart réel entre
  la photo et la suivante de la séquence (distance des positions, `_nose_gap`, 1 à 20 m, comme pour l'axe) + 1 m de recouvrement
  (`NOSE_OVERLAP`), soit `d_min` + 6 m (`NOSE_FAR_DEFAULT`) si la suivante n'est pas connue ; `d` est ramenée à [`d_min`, `d_max`] et rendue
  avec elles (`d`, `d_min`, `d_max`). Tout le reste (axe à `d`, virage, relief lu à `d`, élévations, extrémités sur la carte) se calcule comme ci-dessus
  à cette distance ; la droite reste perpendiculaire à l'axe (la rotation est un autre réglage). Côté `src/largeur.js`, les décalages
  latéraux des poignées restent en mètres quand `d` change (la largeur est la même différence, recalculée avec les `σ` de la distance),
  et la place des poignées dans l'image (`anchors`) est relue sur la nouvelle droite. Pendant le glissement le relief n'est pas relu
  (le dernier lu pour cette caméra sert, `_nose_ground` avec `read` faux), il l'est au relâchement ; aucun calage de la vue du dessus n'est lancé :
  l'inclinaison est celle que Python lit (calée si elle l'est). **Incertitude** : `commonErrors` utilise déjà `d` : l'erreur de tangage sur la
  largeur `(s₂ − s₁)·d·δ/H` est proportionnelle à `d` (δ = 0,5° ; H = 1,93 m ; 8 m de largeur : 0,16 m à 4,5 m, 0,36 m à 10 m). Couleur : droite
  rouge fluo (`#ff1f3d`) tant que la photo n'est pas calée par la vue du dessus (`Dessus.calibrated` ou calage de ce déplacement), verte fluo (`#39ff14`)
  ensuite, même règle sur la carte (propriété `couleur`). Poignée de profondeur (double flèche ⇕ sous la droite, `Traits` `double`) : sa place le long de la droite (`along`, en mètres, entre les poignées latérales, par défaut leur milieu) est indépendante de la mesure et gardée quand la droite glisse ; sur la photo, la distance suit l'élévation du pointeur (modèle de sol plat autour de
  l'élévation de la poignée, recalculé à chaque mouvement) et le mouvement horizontal déplace `along` ; sur la carte, écart du pointeur à la poignée le long du cap (distance) et le long de la droite (`along`). L'étiquette de largeur est décollée de 26 px au-dessus de la droite (la flèche est dessous) ; si elle sortait de la vue en haut, elle passe sous la flèche.
- **Rotation à la main** (`rotation` de `App.nose_line`, degrés, ±45°, 0° par défaut, remise à 0° au changement de photo) : la droite
  tourne autour de son point au droit de la caméra (x = 0, à `d` devant), dans le plan du sol ; rotation positive = sens trigonométrique vu du
  dessus (le côté droit avance vers l'avant). Direction de la droite = perpendiculaire au trajet tournée de la rotation : écart au cap de la
  caméra δ = (θ − θ0) − rotation, mêmes formules qu'en virage (`x·cos δ` à droite, `d − x·sin δ` devant), positions au sol, élévations (avec
  `dz` du MNT), extrémités géographiques et tracé de la carte suivent. Le relief est lu le long de la droite tournée, à l'angle arrondi
  à 0,5° (cache par angle) ; pendant le glissement (`relief` faux) aucune lecture : le relief déjà lu à l'angle précédent sert, puis il est
  relu au relâchement, la droite restant affichée. **Incertitude** : inchangée, l'angle est choisi par l'utilisateur ; la largeur est
  mesurée le long de la droite tournée, et une erreur d'angle α sur sa perpendicularité aux bords donne une largeur × (1/cos α − 1) en trop
  (1° : 0,015 %, 5° : 0,4 %, 10° : 1,5 %).
- **Carte** : `lonlat` rend les extrémités (-12 et +12 m) de la droite à partir de la position recalée de la photo si la séquence l'est ;
  la droite étant droite, tout décalage s'en déduit par interpolation linéaire. Les décalages des poignées sont continus : interpolation
  linéaire entre points consécutifs de la table, au point le plus proche du pointeur à l'écran.
- **Hauteur** `H` (`Largeur._nose_height`) et son incertitude `σH`, dans l'ordre de la vue du dessus (`layerOf`) : 1) celle que la vue du
  dessus **annonce** pour la photo (`height`, `height_sigma` de `App.birdeye_tilt_set`, avec l'inclinaison : calée, profil du véhicule de relevé, parallaxe
  entre photos ou RTK ; source « vue du dessus ») ; 2) sans calage de la vue du dessus, `Session.camera_of` : calée, **profil** du véhicule d'après la date
  (1,93 ou 2,07 m, ±0,04 m), altitude GPS moins sol LiDAR, réglage (1,90 m par défaut). Depuis le 27/11/2026 (#59) c'est l'ordre de toutes
  les mesures : l'écart RTK − sol n'est qu'une borne (il saute aussi au 24/06/2025, 1,93 → 2,11 m, et surestime d'environ 5 cm la hauteur
  après). Sur la photo
  8625c7ff-90c1-4865-b936-fd8952ac908f, l'altitude GPS moins le sol donnait 1,80 m contre 1,93 m (profil, parallaxe 1,92 m) : 7 % de
  largeur en moins (48 cm sur 6 m de bords à ±3 m).
- **Sol, quand la vue du dessus a calé la photo** : le terrain **lissé** de sa couche (maillage de 1 m, lissé sur 2 m le long de la
  route, 31 × 31 points, `ground` de `birdeye_tilt_set` ; `Largeur._birdeye_ground_dz`), interpolé bilinéairement comme `terrainAt`
  de `src/dessus.js`, `dz` = terrain au point moins le sol sous la caméra (`ref`, plan de la route sous le véhicule : `groundLevel`),
  sans lecture ni attente (source « LiDAR HD (vue du dessus) »). Le MNT brut au pas de 0,5 m (creux de la chaussée, caniveaux)
  rapprochait les bords de 12 cm sur 6 m. Avec la hauteur ci-dessus, la largeur ↔ de bords à ±3 m est celle de la vue du dessus
  (6,000 m, contre 6,564 m avant : écart de 7 %). Sans calage, ce qui suit.
- **Sol sans calage de la vue du dessus** : le relief du **MNT LiDAR HD** (pas de 0,5 m, repli RGE ALTI : `precision.fetch_terrain`, comme le profil et la vue du
  dessus), lu en une requête à la caméra et tous les 0,5 m le long de la droite (49 points, `Largeur._nose_ground`), gardé par droite. La
  droite reste définie en positions horizontales `(d, y)` ; chaque point a un écart de sol `dz(y)` = altitude du MNT au point moins
  altitude du MNT sous la caméra (relatif : pas de souci de géoïde), interpolé linéairement entre les points lus, et il est vu à
  l'élévation `−atan2(H − dz, distance horizontale)` au lieu de `−atan2(H, …)`. Les distances des bords restent les positions
  horizontales lues sur les poignées. La lecture est asynchrone (hôte JS) : tant que le relief n'est pas arrivé (`sol_en_lecture`), la droite
  n'est pas tracée (voir plus bas, position définitive) ; passé le délai, elle est posée sur un sol plat. MNT absent ou en erreur : sol plat, source « plat (relief indisponible) », sans erreur. Source rendue dans `sol`, écarts dans
  `sol_dz`, incertitude du MNT dans `sol_sigma` (0,08 m LiDAR HD, 0,30 m RGE ALTI ; absente à plat). L'encart donne la source et l'écart
  de sol aux deux poignées. Effet : une pente en long de 5 % met le point à 4,4 m à 22 cm au-dessus du sol de la caméra, soit 11 cm de
  hauteur apparente en moins sur 1,93 m.
- **Inclinaison de la photo** (`Largeur._nose_tilt`, qui lit `Calibration.tilt` : l'ordre unique des mesures et de la droite, § 1.3) :
  d'abord celle que **la vue du dessus** applique à cette photo quand elle la tire de
  la route (`groundTilt` de `src/dessus.js` : pente de la route sous le véhicule, part du dévers prise en roulis (100 % depuis le 10/12/2026, 70 % avant, plus un roulis réglé à la main en degrés, positif : penché à droite ; la part du dévers est affichée en degrés signés au-dessus de la réglette), tangage réglé à la main, sinon celui de la fiche, sinon lu sur les
  raccords s'ils sont demandés, roulis par défaut de la campagne 2025 ; `layerOf`, `groundUp`) : `src/dessus.js` l'annonce à
  la page à chaque image (`Dessus.onTilt`), `App.birdeye_tilt_set` la garde par photo (les 20 dernières), la droite est refaite
  quand elle change (même vue du dessus ouverte après la droite) **et les mesures déjà faites sur la photo sont recalculées**. Même convention que `Calibration.tilt` (verticale vraie vue de la
  caméra, `[est, nord, haut]`), sans conversion : mêmes signes, aucun roulis par défaut de la campagne 2025 ajouté en plus (déjà dedans). Incertitude :
  celle de la vue du dessus (route et virage, `LEAN`). Seul le **réglage à la main** (tangage ou roulis réglés, calage sur l'orthophoto : source « vue du dessus (réglée à la main) ») est annoncé comme
  inclinaison (`up`) et passe en tête (rang 1 de `Calibration.tilt`) ; la route que la vue applique sans réglage n'est annoncée qu'à part (champ `route`, témoin de la
  confiance) et n'est jamais retenue. Sinon l'ordre unique de `Calibration.tilt` s'applique (décision du 10/12/2026) : calée à la main (« clics »), puis verticales
  calculées sur la photo HD (fiables seulement : les verticales à seuil élargi ont été retirées), puis la **fiche** de la séquence avec la pente LiDAR (« route (LiDAR HD) + profil »
  avec le tangage et le roulis du profil), sinon, sans fiche, le modèle LiDAR de la séquence, puis le tangage lu sur les raccords (`pitch_read`) seulement si l'utilisateur l'a demandé
  (`Calibration.seam_pitch`, éteint par défaut), enfin la **route seule** (« route (LiDAR HD) + profil » sans fiche quand le sol est du LiDAR HD sans pont proche ni relief douteux, sinon le **roulis par défaut de la campagne 2025** seul
  (profil de campagne, champ `roll` : +1° pour les photos de relevé en 2025, véhicule penché à droite, plus 100 % du dévers du LiDAR HD hors pont, même effet que dans `groundUp` de
  `src/dessus.js`, qui reçoit la part par `roll_share` de la pose ; source « roulis de campagne », tangage inconnu ou celui du profil de campagne, incertitude 2°)), sinon rien (« aucune »). Le roulis par défaut n'est ajouté que seul (route seule, fiche) : jamais aux
  verticales, au LiDAR ni au réglage de la vue du dessus, qui le contient déjà. La droite est projetée comme les mesures (`Session._view_of`).
  **Calage de la vue du dessus au déplacement d'une poignée** (`src/largeur.js` : `needCalage`, `calibrated`, `reanchor` ; `Dessus.update(…, silent)` et
  `Dessus.onCalibrated` dans `src/dessus.js` ; `updateBirdeye` dans `src/resultats.js`). Le calcul de la droite en Python n'est pas
  modifié : il lisait déjà l'inclinaison de la vue du dessus quand elle existe (rang 1, ci-dessus), mais seulement si la vue avait été
  allumée. Désormais, au premier déplacement d'une poignée latérale sur une photo, la vue est calculée sans être affichée (terrain LiDAR,
  inclinaison par la route ou verticales ; ni voisines, ni position sur l'orthophoto, qui sont des réglages
  d'affichage) et annonce son inclinaison comme à l'ordinaire (`Dessus.onTilt` → `birdeye_tilt_set`) ; le calage est « fait » quand plus
  rien n'est en cours (`calage: { ok }` de la vue, repris avec `computed` : une photo déjà calée, par la vue allumée ou par un déplacement
  antérieur, n'attend pas). Le tangage n'étant plus lu sur les lignes de la route (retiré le 10/12/2026) ni sur les raccords sans demande, le calage est signalé « fait » dès que
  la vue n'a plus rien en cours (`Dessus.onCalibrated(pic, ok, final)`) : la largeur s'affiche aussitôt ; si le tangage par les raccords est demandé, ses passes
  se poursuivent en arrière-plan (la vue reste calculée, `calageFor` gardé jusqu'au signal final), chaque nouveau tangage est annoncé
  (`onTilt` → `largeur.changed`) et la largeur est recalculée sans repasser par « en cours » (poignées replacées sur l'image, `reanchor`).
  Pose de la vue du dessus pas encore prête au déplacement (photo tout juste affichée) : attente de sa pose, puis calage, avec le message « en cours ».
  À l'**activation** de l'outil, le terrain (`readGrid`, en cache) et le panorama (`Dessus.prefetch`) de la photo sont lus à l'avance, sans
  calage : celui-ci ne part qu'au déplacement d'une poignée latérale. Sans inclinaison de route ni verticales (`ok` faux) ou sans pose de la vue du dessus possible (photo hors 360°, sans cap ni position :
  `App.birdeye_impossible`, connu dès la demande, sans attente), ou, comme filet seulement, au-delà de 90 s (« trop long ») : largeur sans
  calage, avec message. Les grilles d'altitude lues en POST sont gardées d'une session à l'autre dans le cache géographique de `app.js`
  (clé synthétique `adresse#post-empreinte du corps` : position, portée et pas identiques), comme les réponses GET : rechargement sans requête
  d'altimétrie. Pendant le calage aucune largeur n'est affichée. À la fin les poignées déplacées à la main sont **replacées sur
  leur point de l'image** : le décalage en mètres d'une poignée est celui du point le plus proche, en direction (yaw, pitch) de la
  photo, de la droite recalculée avec l'inclinaison calée (`offsetOfDirection`), car l'inclinaison change la correspondance entre un pixel
  et sa position au sol ; la largeur est la différence des deux décalages. La poignée jamais déplacée garde sa distance en mètres.
  Les verticales sont demandées par `birdeye_request` à l'affichage de la droite : même
  calcul, mêmes résultats gardés par photo que la vue du dessus avec « Calage par les verticales » (aucun calcul en double) ; elles
  arrivent après la première réponse (`inclinaison_en_calcul`) : la droite n'est tracée qu'à leur arrivée, poignées gardées. Source rendue dans `inclinaison_source`.
  Position définitive (`src/largeur.js`, `shown`) : la droite, les poignées, l'étiquette et le tracé de la carte ne sont affichés
  que lorsque plus rien n'est attendu (`voisines` vrai, `sol_en_lecture` faux, `inclinaison_en_calcul` faux), ou après 12 s d'attente au
  plus (repli : meilleure droite disponible, l'encart dit ce qui manque). Une nouvelle attente (photo changée, clics de verticales) masque
  de nouveau la droite jusqu'à sa position définitive, poignées gardées. Les poignées ne se croisent pas : écart minimal de 0,10 m ; elles sont libres de part et d'autre de la caméra (trottoir, voie seule).
  **Incertitude de la largeur** : une seule règle, quel que soit le côté des bords. Les erreurs d'inclinaison, de roulis et de hauteur de la caméra sont communes aux deux bords : l'erreur de largeur due à chacune est `|f(s2) − f(s1)|` (différence signée des effets sur les deux bords, `s` négatif à gauche) ; l'altitude du MNT, lue en deux points, est indépendante par bord (quadrature) ; σ largeur = racine de la somme des carrés de tout (formules de `f` ci-dessous). L'étiquette de la photo et l'encart donnent la même valeur (arrondie au 0,05 m supérieur).
  Pourquoi : la droite est lue en distance latérale du bord ; une bande parallèle à l'axe, vue à travers un roulis ou un tangage faux,
  est lue à une autre place de la droite. Giratoire d'efbcbcd8-2ecb-4ea8-a731-a7ab55960e63 (RTK, verticales à ±0,30° : roulis -3,5°, tangage
  +0,5°, `d` = 4,4 m, `H` = 1,93 m) pour deux bandes à -2,5 m et +5,5 m (largeur 8,00 m) : roulis supposé -1° → bords lus à -2,24 et +6,26 m
  (8,50 m) ; verticale 0° (route plate) → -2,16 et +6,68 m (8,85 m) ; verticales → 8,00 m. L'erreur croît avec la distance (côté le
  plus loin) et le tangage joue aussi (±3° : de 6,9 à 8,9 m).
- **Incertitude d'un bord** à `s` m de l'axe (signé) : erreur latérale `f(s)` lue pour chaque source commune, au premier ordre. Le pixel fixe le rayon
  `(d, s, −H)` (devant, à droite, vers le bas) ; la vraie caméra est tournée ou plus haute, le rayon coupe le sol vrai et la position latérale devient `y'` :
  - **inclinaison** (tangage `δi` = 0,5°, rotation autour de l'axe latéral) : rayon `(d − δH, s, −H − δd)`, il touche le sol à l'échelle `H/(H + δd)` : `f = −s·d·δi/H` (le bord à `s = 0` n'est pas déplacé latéralement ; la droite, elle, avance ou recule de `(H² + d²)·δi/H`, sans effet sur une bande parallèle à l'axe) ;
  - **roulis restant** (`δr` = 0,5°, rotation autour de l'axe avant) : `y' = (s + δr·H)·H/(H − s·δr)` : `f = δr·(H + s²/H)` ;
  - **hauteur de caméra** (`σH`, sol vrai à `H + e`) : `f = s·σH/H` ;
  - **MNT** (indépendant par bord) : `σz` = précision (`sol_sigma`, 0,08 m LiDAR HD, 0,30 m RGE ALTI), sol de la caméra et du point lus ensemble, d'où √2 : `s·√2·σz/H`, absent à sol plat.

  Un bord seul : `σ = √( f_i² + f_r² + f_h² + (s·√2·σz/H)² )`. Largeur : `σ = √( (f_i(s2) − f_i(s1))² + (f_r(s2) − f_r(s1))² + (f_h(s2) − f_h(s1))² + (s1·√2·σz/H)² + (s2·√2·σz/H)² )`, arrondie au-dessus à 0,05 m. Vérifié par différences finies (reprojection avec l'erreur appliquée, `H` = 1,93 m, `d` = 4,4 m) : écarts de l'ordre de 1 à 2 % (termes du second ordre). Correction par rapport à la version précédente : l'inclinaison était comptée comme un décalage latéral constant `(H² + d²)·δi/H` (c'est le déplacement avant-arrière de la droite) ; le roulis n'avait pas son terme constant `δr·H` (sans effet sur la largeur).
  Estimation de départ, pas encore comparée à des bords relevés sur place.

