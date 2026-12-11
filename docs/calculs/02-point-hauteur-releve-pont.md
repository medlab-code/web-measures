<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

## 2. Point triangulé

Toutes les mesures partent d'un **point triangulé** : le même point visé depuis au moins deux
photos. Sa position est l'intersection des visées par moindres carrés pondérés :

```
Σ wᵢ (I − uᵢ uᵢᵀ) X = Σ wᵢ (I − uᵢ uᵢᵀ) Pᵢ        wᵢ = 1 / σᵢ²,   σᵢ² = (tᵢ · tan εᵢ)² + aᵢ²
```

Dans cette formule, `tᵢ` est la distance de la photo au point, `εᵢ` l'erreur de visée et `aᵢ`
la précision de position de la photo. Une visée lointaine ou une photo mal placée compte moins.

- **Refus** : visées presque parallèles (moins de 3°), point derrière une photo ou à plus de
  500 m. **Signalé** : croisement sous 15°, GPS moins bon que ±5 m, et, dès trois visées, une
  visée à plus de 3 fois son erreur attendue des autres (autre objet visé ?).
- **En 3D** : si toutes les photos ont une altitude vérifiée et que les visées se croisent sous
  20° (photos en file, point loin devant), chaque visée garde son inclinaison. L'altitude d'un
  point au sol est alors contrainte par le MNT lu au point (±8 cm). Au-delà de 20°, le calcul en
  plan suffit.
- **Incertitude** : grand axe de l'ellipse d'erreur. Elle ne descend pas sous la part commune
  aux photos d'une même séquence (même décalage GPS, même erreur de cap), que plus de visées ne
  compensent pas.
- **Géométrie** : l'erreur vaut à peu près `σ / sin θ` (θ : angle de croisement). Viser avec au
  moins 30° de croisement, depuis des photos proches.

Ailleurs que sur leurs photos de visée, les points sont projetés au sol supposé plat, à la
hauteur de caméra de la photo. Cela ne sert qu'à l'affichage : la mesure n'en dépend pas.

## 3. Hauteur d'un objet

Le point triangulé est le **pied**. Sur une photo qui a servi à le viser, le pied est placé sur
la visée de cette photo, à la profondeur du point triangulé. Le **sommet** est cliqué sur la même
photo, dans le plan vertical qui passe par le pied :

```
hauteur = d · (tan e_sommet − tan e_pied)
```

où `d` est la distance horizontale de la caméra au pied et `e` l'élévation de chaque clic. Ni
le terrain ni la hauteur de caméra n'interviennent : le pied est posé sur le point triangulé
avant tout calcul (`Measure.add_click(…, anchor=…)`), sans intersection avec le sol, donc sans la
limite de 60 m du terrain (`ground.MAX_DISTANCE`) quand le point triangulé est plus loin. L'incertitude combine l'inclinaison de la
photo, la visée des clics et la position du pied, déplacé d'un bloc avec le sommet. Les flèches
↑ ↓ recalent le sommet par pas de 1 cm sur la verticale. Quand l'une des variantes du calcul de l'incertitude échoue
(une visée déplacée qui ne coupe plus le sol, par exemple), l'incertitude est « non calculable » (`None` dans le cœur, jamais
infinie) : le texte dit « Hauteur : 3,92 m (incertitude non calculable) », l'étiquette donne la valeur seule (« ↕ 3,67 m »)
et les exports laissent le champ vide (`null` en GeoJSON, case vide en CSV). La valeur, elle, reste donnée.

**Deux refus** (clic refusé, le sommet est à viser de nouveau ; message dans la bulle de la visionneuse, `Session.refusal`) :

- **sommet trop près de la verticale** : élévation du sommet (repère vrai, après calage de l'inclinaison) au-delà de
  `measures.MAX_TOP_ELEVATION` (80° au-dessus de l'horizon). Passé 80°, `tan e` explose (86° : 83 m ± 85 m ; 89,99° : plus de
  60 km) et 1° d'erreur de visée change tout : « Sommet trop près de la verticale : mesurez depuis une photo plus éloignée de
  l'objet. » ;
- **mesure trop imprécise** : quand l'incertitude calculable dépasse 1,5 fois la valeur mesurée (`measures.MAX_RELATIVE_UNCERTAINTY`), la mesure n'est pas
  significative (un seuil à 1 refuserait des hauteurs normales : dans la scène d'essai, un objet à 5 m sans calage a déjà une
  incertitude d'environ 0,8 fois sa valeur) :
  « Mesure trop imprécise (±85,39 m pour 83,05 m) : visez depuis une photo plus proche ou mieux placée. » Une incertitude non
  calculable (`None`) n'entraîne pas ce refus. La hauteur est la seule mesure sur plan vertical ; le refus s'applique aussi à une
  mesure recalée ou recalibrée (elle perd alors son résultat). Les très petites hauteurs (quelques centimètres, bien sous le
  bruit de 10 à 15 cm de la hauteur de caméra et de la visée) sont donc refusées dès que l'incertitude dépasse 1,5 fois la valeur.

**Point triangulé d'incertitude infinie** (covariance singulière, variante sans croisement) : `triangulation.solve` rend
`uncertainty = None` (non calculable), jamais `inf`. Le texte du point dit « incertitude non calculable », sa hauteur calée dit
« calée sur le point triangulé A (incertitude non calculable) » et la hauteur elle-même est « non calculable » ; les exports
(`incert_m`) restent vides.

### 3.1 Pied posé sur un cercle au sol (une seule photo RTK, #81)

Sans point triangulé, le pied est posé sur une seule photo (`Session.circle_state`, `Session.circle_height`). Conditions : position
RTK vérifiée de la photo, hors pont (relief LiDAR écarté), aucun point de référence déjà posé.

**Géométrie.** Le cercle est au sol, centré sur la caméra, de rayon horizontal `r` réglé par l'utilisateur jusqu'au pied de
l'objet. Le sommet est visé au cap `ψ` ; le pied est le point du cercle **au même cap** (même verticale que le sommet), à la distance `r`
(`triangulation.offset`). Son élévation `e_pied` est lue sur le relief LiDAR HD (tracé du cercle : `Largeur.circle_line`, `App.circle_line`),
et la hauteur vient de la formule habituelle `d · (tan e_sommet − tan e_pied)` avec `d = r`. Le point de référence est posé sans
visées (`methode_pied: "photo RTK"`, `ref["circle"] = r`) ; il n'est jamais verrouillé : chaque sommet cliqué ensuite donne une nouvelle
hauteur depuis lui, « Nouveau point de référence » le change.

**`ground.foot`** (`py/core/ground.py`) donne la profondeur du pied d'après l'élévation visée : le profil du relief (`anchored`, plat à
défaut) est coupé par la visée (`intersect`) à la hauteur de caméra `H`. Incertitude par variation, demi-écart maximal des deux sens
(`half_range`) : l'élévation ± `σ_e` (`√(AIM_ERROR² + σ_inclinaison²)`), la hauteur de caméra ± `σ_H` (profil de campagne) et le sol au pied ± `LIDAR_ERROR`
(0,08 m, modélisé comme un décalage de `H`). La profondeur totale `σ_s` est la somme quadratique des trois ; l'erreur croît à peu près
comme `d²/H · σ_e`. Une variante qui ne touche plus le sol rend `None` (« non calculable »), jamais `inf`.

**Incertitude du pied** : `σ = √(σ_s² + (r·σ_cap)² + σ_GPS²)`, avec `σ_cap = √(AIM_ERROR² + σ_inclinaison² + erreur de cap de la séquence)` en radians et
`σ_GPS` la précision de la photo (`triangulation.GPS_ACCURACY` à défaut). Elle devient l'incertitude du point de référence, puis entre dans
celle de la hauteur comme celle d'un point triangulé (pied déplacé d'un bloc avec le sommet). Un `σ_s` non calculable refuse le pied (« triangulez-le depuis deux photos »).

**Limite et refus.** `FOOT_MAX_DISTANCE = 12 m` : au-delà, refus (« Pied à plus de 12 m… »), comme pour une photo sans RTK vérifié, sur un pont, un rayon
inférieur à `CIRCLE_MIN_RADIUS` (0,5 m) ou un pied au-dessus de l'horizon. Le pied peut ensuite être recalé à la main sur la carte
(`Measure.relocate`) : la hauteur est recalculée et l'export dit « recalé sur la carte ».

**Essai de viabilité** (`tests/essai-profondeur.html`, 17 sites de passages piétons, photos RTK voisines ; position du passage lue depuis deux
photos) : écart médian 0,36 m (90e centile 0,69 m) entre 5 et 10 m sur 8 mesures, 0,20 m (90e centile 2,59 m) entre 10 et 12 m sur 9 mesures ;
biais médian −0,2 m (vers la caméra). Le pire écart (−2,59 m) était près d'un pont, d'où le refus sur un pont. Essai, pas garantie.
Une tentative au début du projet n'avait pas permis de caler assez la profondeur ; celle-ci s'appuie sur des photos RTK seulement, la
hauteur de caméra du profil de campagne et le relief LiDAR HD.

**Export** : colonne `methode_pied` des hauteurs et de leur point de référence : « triangulé », « photo RTK », ou « recalé sur la carte »
(hauteur dont le pied a été déplacé à la main, quelle que soit la méthode d'origine ; `App._foot_method`).

## 4. Largeur perpendiculaire à la chaussée (retirée)

Mode retiré le 21/11/2026 (droite de mesure perpendiculaire à l'axe de la route, bord opposé cliqué ou
triangulé, option « Droite de mesure tracée sur la carte »). La largeur se mesure par le bouton ↔ de la
visionneuse (§ 8.8). La numérotation des sections est gardée.

## 5. Mesure libre (retirée)

Distance horizontale entre deux points triangulés successifs : retirée le 20/11/2026, remplacée par
la mesure sur la carte (longueur et surface). La triangulation (§ 2) reste celle des hauteurs
et du relevé d'objets.

## 6. Relevé d'objets

Chaque objet est placé d'une de ces trois façons :

- **triangulé** (§ 2) : la façon normale ;
- **sur une seule photo** (« Garder sur cette seule photo ») : là où la visée touche le sol,
  supposé plat à la hauteur de caméra sous la photo (calée, sinon véhicule de relevé d'après la date, sinon
  altitude RTK moins sol LiDAR, sinon le réglage : `Session.camera_of`, ordre unique depuis le 27/11/2026, #59 : l'écart RTK − sol n'est qu'une
  borne, il saute aussi au changement de véhicule du 24/06/2025, 1,93 → 2,11 m, et surestime d'environ 5 cm la hauteur après elle, avec
  10 cm de dispersion ; l'incertitude de la visée suit la source : `camera_of`). Les mesures qui dépendent de la hauteur de caméra (`MeasureTool.camera_full`, par le crochet `Session._click_camera`) et le profil en long (`etat.cameraUsed`) prennent la même hauteur, pour la photo de chacun de leurs clics ; le réglage n'est lu qu'en dernier rang (source `None`, champ actif), sinon grisé. La visée doit descendre d'au moins 2° sous
  l'horizon, soit 70 m au plus pour une caméra à 2,5 m. L'incertitude vient surtout de
  l'inclinaison : ±0,2 à 0,8 m pour un objet à 6 m selon son calage ;
- **sur la carte** (« Placer sur la carte ») : le clic sur la mini-carte, à ±1 m (précision des
  orthophotos IGN), sans visée (`nb_visees` 0).

La voie, le PR et la commune sont ceux de la BD TOPO et des PR au point. `z_ngf` est l'altitude
du point triangulé en 3D, ou du sol à la verticale des photos RTK. Elle sert à dessiner l'objet
sur les autres photos, à 100 m au plus.

Une **couche importée** est dessinée à l'altitude de son fichier (z, en NGF). Sinon, elle est
posée sur le MNT lu sous la caméra et sous chaque objet (lignes redécoupées tous les 5 m). Ce
n'est qu'un affichage. Le **recalage dans la photo** est un décalage angulaire propre à la photo
(pas de 0,05°, un cran de molette). La position de l'objet sur la carte ne change pas.

### 6.1 Cadastre (mini-carte)

Le **Parcellaire Express** (IGN) est un plan numérisé : ses limites peuvent être à plusieurs mètres
du terrain. L'écart moyen d'une feuille aux raccords avec ses voisines (`dst_raccor`, qualité du
géoréférencement de la BD Parcellaire) vaut 1,5 m en médiane sur les feuilles étudiées, et plus de 5,8 m pour un
quart des feuilles. Les feuilles au-delà de 2 m étaient cernées de tirets sur la carte jusqu'au
15/11/2026 : retirées, à la demande de l'auteur.

La projection dans la photo a été essayée puis abandonnée (30/10/2026). Sur un cas d'essai, la
limite apparaissait au-dessus du sol au pied des façades. Trois causes y concourent : le plan du
cadastre (0,46 m de décalage avec les bâtiments de la BD TOPO), le sol interpolé sous les
bâtiments (0,8 m plus bas que le trottoir) et l'inclinaison de la photo, calculée alors seulement au
premier clic (depuis le 20/11/2026 : à l'activation de « Mesure » pour la photo affichée ; depuis le 29/11/2026, plus
d'elle-même en hauteur : voir § 1.3).

## 7. Hauteur de chute sur un pont

**Mode « sur un pont » automatique** (depuis le 20/11/2026, plus de case ni de question). Critère « sur le pont » (`roads.on_bridge`) : un tronçon
de la BD TOPO de niveau supérieur à 0 (franchissement) à 8 m au plus de la photo (demi-chaussée et précision GPS), et, l'axe de la séquence
étant connu, orienté dans son sens à 30° près (une photo prise dessous, sur la voie franchie, n'est pas dessus ; un chemin parallèle à plus de 8 m non
plus). En mesure, ce critère active le mode (`set_bridge(True)` : sol tiré des photos au lieu du modèle de terrain, inclinaison sans la pente du
terrain), dit « sur un pont (détecté) » dans la ligne « Position ». Sortie : photo à plus de 30 m (`roads.BRIDGE_LEFT`) de tout tronçon en pont (les
photos d'approche visent encore le tablier : pas de bascule avant). Les tronçons sont lus par le réseau (WFS) : le critère est réévalué à chaque
rafraîchissement, donc à leur arrivée. Un pont seulement proche n'active pas ce mode. La vue du dessus a son propre critère, plus large, pour le modèle de sol seulement (depuis le 26/11/2026) : pont à 15 m au plus à vol d'oiseau (`roads.BRIDGE_FLAT_RADIUS`, `roads.flat_ground`, distance au tablier le plus proche, tout sens), sol supposé plat à la hauteur de caméra au lieu du relief ; voir § Vue du dessus.

Ce calcul est automatique sur une photo prise sur un pont de la BD TOPO. La méthode qui a donné la valeur est affichée à sa
suite : « LiDAR » ou « RTK ».

**Par le nuage LiDAR HD** (`Nuage.bridgeFall`, une fois par pont, sans GPS ni hauteur de caméra), quand il y a des points
classés pont (classe 17) à 15 m au plus de la photo :

- **Tablier** : cases de 2 m d'au moins 3 points classés pont, altitude médiane de la case, reliées à 12 m près (un canal
  a 8 m sans point classé au milieu du pont). La lecture suit le tablier, au-delà du tronçon BD TOPO s'il le faut.
  La rangée de bord est écartée (parapets, flancs).
- **Dessous** : sol (classe 2 ; deuxième point le plus bas de la case, pour écarter un point aberrant) ou eau (classe 9 ;
  médiane de la case), sous le tablier et jusqu'à 10 m de son bord.
- **Hauteur** : la plus grande différence sur tout le tablier, chaque case avec sa propre altitude (pont bombé), identique sur
  toutes les photos du pont. Incertitude : deux lectures LiDAR. Au-dessus de l'eau, c'est le niveau le jour du relevé, et
  seulement si des points d'eau existent à cet endroit (le laser en renvoie peu) : sinon la berge, donc un peu moins. Sous
  0,5 m, la valeur est « non mesurée ». Un fossé profond à moins de 10 m peut augmenter la valeur.

**Par l'altitude GPS, en secours** (pas de points classés pont, ou nuage illisible). Les tronçons en pont
qui se touchent à 1 m près forment un seul ouvrage.

- **Tablier** : altitude GPS des photos de la séquence prises sur le pont, convertie en NGF,
  moins la hauteur de caméra. En chaque point, l'altitude est interpolée entre les deux photos
  consécutives (rangs dans la séquence) dont le segment passe au plus près (pont long et pentu ; une
  seule photo : son altitude ; `web_app._deck_at`). La hauteur de
  caméra est celle **calée** pour la séquence, sinon pour une photo de relevé la **hauteur du véhicule d'après la date** (1,90 m jusqu'au
  23/06/2025, 2,04 m ensuite, ±4 cm, profil de campagne de `py/web_profils.py`, comme la vue du dessus), sinon celle **mesurée sur la
  séquence** vérifiée (médiane de l'altitude RTK moins le sol LiDAR, photos du pont écartées : une borne, voir § 6). Une photo de précision
  déclarée n'a que sa propre hauteur, prise au-dessus du sol sous elle : sur un pont, le fond
  franchi. Le réglage « Hauteur de caméra » ne sert alors que si l'utilisateur l'accepte (bouton de
  l'encadré du pont).
- **Dessous** : MNT lu en travers du pont, un point tous les 0,5 m depuis l'axe BD TOPO, et pris à
  1, 3, 6 et 10 m au-delà du **bord du tablier**, des deux côtés. Ce bord se lit dans la couche
  LiDAR : quand le MNT contient le tablier (classé sol dans le nuage : petits ponts, comme la D114
  sur un ruisseau, photo e375c98e-31c5-426a-ba93-c63ac344d675), le terrain sous
  l'axe est au niveau du tablier (0,5 m près) et le bord se trouve comme celui d'une route (§ 8.2) ;
  sinon (MNT au fond franchi), demi-largeur type de la route (§ 8.2), jamais la largeur BD TOPO,
  qui n'est pas fiable. Un travers tous les 2 m le long du pont (plus espacé sur un long pont),
  6 requêtes au plus. Sous un tablier absent du MNT, celui-ci est interpolé à sa hauteur : le
  fond se lit à l'écart. Le terrain lu à 1 m seulement tombait sur le talus de la culée. Avec des
  points classés pont, le calcul par le nuage (ci-dessus) passe avant et lit le tablier lui-même.
- **Hauteur** : la plus grande différence entre les deux. Incertitude : hauteur mesurée sur la
  séquence, le biais vertical du GPS s'annule (tablier = altitude moins (altitude moins sol)) et
  restent la dispersion de cette hauteur, le sol sous les photos et le terrain sous le pont ;
  hauteur calée ou réglage, l'altitude GPS RTK compte (0,15 m : dérive verticale, #88), avec l'incertitude de la hauteur
  (calage, ou 0,15 m pour le réglage). Au-dessus de l'eau, c'est le niveau de l'eau le jour du
  relevé LiDAR.

Dans ce secours, rien n'est affiché sans position RTK vérifiée : l'altitude du tablier serait fausse de plusieurs
mètres. Sous 0,5 m, la valeur est « non mesurée » (végétation, buse). Un fossé profond à moins
de 10 m de la chaussée peut augmenter la valeur.

