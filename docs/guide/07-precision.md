<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

## Précision

**Incertitude non calculable** : si l'un des calculs de variante de la mesure échoue, l'incertitude n'est pas affichée en chiffres :
le texte dit « (incertitude non calculable) », l'étiquette sur la photo ne donne que la valeur (« ↕ 3,67 m »), et les exports CSV et
GeoJSON laissent le champ d'incertitude vide. La valeur mesurée reste donnée. Un point triangulé dont l'incertitude est infinie
(visées qui ne se croisent pas de façon mesurable) est traité de même : « incertitude non calculable », jamais « inf ».

**Hauteur : deux clics refusés** (message dans la bulle de la visionneuse, le sommet est à viser de nouveau) : un sommet à plus de
80° au-dessus de l'horizon (« Sommet trop près de la verticale : mesurez depuis une photo plus éloignée de l'objet. »), où la
hauteur devient démesurée et 1° d'erreur de visée change tout ; et une mesure dont l'incertitude dépasse 1,5 fois la valeur (« Mesure trop
imprécise (±85,39 m pour 83,05 m) : visez depuis une photo plus proche ou mieux placée. »). Une incertitude non calculable ne
provoque pas ce second refus. Le seuil est à 1,5 et non à 1 : à 5 m sans calage, l'incertitude d'une hauteur normale atteint déjà environ 0,8 fois sa valeur. Les très petites hauteurs (quelques centimètres) sont refusées : elles sont sous le bruit de la mesure.

**Hauteur, pied posé sur le cercle (une seule photo RTK, #81)** : la distance du pied vient de l'élévation visée, de la hauteur de
caméra et du relief LiDAR HD, sans seconde photo. Elle est donc moins sûre qu'une triangulation bien croisée, d'autant plus que le pied est loin.
L'incertitude affichée est la somme quadratique de : la **profondeur** (≈ d²/H·σ_e : d distance du pied, H hauteur de caméra, σ_e
précision de la visée, calage de l'inclinaison compris), qui regroupe trois parts (élévation, hauteur de caméra, sol LiDAR HD de ±0,08 m
au pied), de l'erreur de **cap** (rayon × précision du cap) et du **GPS** de la photo. Essai sur 17 sites de passages piétons (photos
RTK voisines, la position du passage lue sur deux photos différentes) : écart médian de 0,36 m entre 5 et 10 m (90e centile 0,69 m,
8 mesures) et de 0,20 m entre 10 et 12 m (90e centile 2,59 m, 9 mesures), biais médian de −0,2 m (vers la caméra). C'est un essai, pas une
garantie : il montre l'ordre de grandeur, pas une limite. Le pire écart (−2,59 m) était près d'un pont, où le relief LiDAR est écarté : d'où
le refus sur un pont. La limite de **12 m** (`ground.FOOT_MAX_DISTANCE`) vient de là : au-delà, la profondeur croît comme d² et dépasse vite
la valeur utile ; il faut alors trianguler le pied ou le recaler sur la carte.

**Inclinaison redressée à la main** (ligne bleue de la visionneuse, mode « appliqué au calage des calculs ») : source de rang 0, devant les verticales
calculées, le LiDAR et la vue du dessus, d'incertitude ±0,3° (jugée à l'œil sur un poteau ou un angle de mur, qui ne sont pas toujours droits). Elle
vaut ce que vaut la verticale choisie : à vérifier sur une seconde verticale de la photo avant de lui faire confiance. En mode « à l'affichage
seulement » (par défaut), la rotation ne touche aucun calcul et n'ajoute aucune incertitude.

**Inclinaison « fragile »** : le panneau de calage (voyant « A ») et le message disent « fragile » quand l'inclinaison
calculée par les verticales de la photo repose sur de mauvaises bases, même si elle est acceptée : arêtes toutes du même côté
(plus grand secteur sans verticale au-delà de 150°), moins de 8 arêtes distinctes, ou incertitude au-delà de 0,15° sur le
tangage ou le roulis (calculée par axe : des arêtes seulement devant et derrière précisent le roulis mais pas le tangage). Le
panneau donne le nombre d'arêtes et de segments, ce plus grand secteur et l'incertitude du roulis et du tangage. Ces seuils sont
provisoires, à caler sur des photos de référence ; « fragile » n'écarte rien, il invite à vérifier l'inclinaison.

**« Relief douteux » (vue du dessus)** : l'étiquette d'information de la vue du dessus donne, sous l'état, une ligne sur le relief LiDAR HD
sur lequel la photo est projetée : « Relief LiDAR HD : 98 % des points, écart au plan 3 cm ». En orange, « relief douteux » avertit
que ce relief est à prendre avec prudence : grille partielle (moins de 90 % des points reçus), relief irrégulier (écart au plan de la
chaussée devant la caméra au-delà de 10 cm), pente forte (au-delà de 8 %) ou rupture de pente (plus de 2° entre la partie proche
et la partie lointaine). C'est un voyant, pas une précision : les mesures et leurs incertitudes ne changent pas, et sur sol plat
(pont, option « Sol plat ») la ligne n'apparaît pas. Seuils provisoires, à caler sur des photos de référence.

**Ligne « Hauteur » (vue du dessus)** : au-dessus de la ligne du relief, l'étiquette met côte à côte les hauteurs de caméra connues de la photo :
« Hauteur : 2,04 m (Renault Captur bleu) ; lue entre photos 2,05 m ; écart RTK − sol 2,09 m (borne) » (hauteur retenue et son origine ; hauteur lue
entre photos avec « Véhicule masqué » ; écart RTK − sol LiDAR, une borne). En orange, l'une des deux dernières s'écarte de la hauteur retenue de plus de
15 cm : à vérifier (seuil provisoire).

**État de la validation (05/11/2026)** : les mesures de hauteur sont validées sur des objets connus. Les retours
de terrain sont encore attendus pour les mesures de largeur, les hauteurs de chute de pont, les dévers et les
largeurs de chaussée LiDAR (analyse fine) : ces valeurs n'ont pas encore été comparées à des relevés sur place.

**Vue du dessus près d'un pont** : à 15 m ou moins d'un pont, le sol est supposé plat (le relief y donne le fond de la vallée) ; l'erreur sur la largeur d'un objet dont le pied est plus haut ou plus bas que le plan de la caméra (talus, parapet, rive) n'est alors plus corrigée par le relief : comme sur un pont, à lire avec la même réserve (incertitude de sol de 0,1 m).

**Largeur dans la visionneuse : l'incertitude grandit avec la distance de la droite** (poignée de profondeur) : une erreur d'inclinaison (tangage) δ sur la photo déplace un bord latéral de s de `s·d·δ/H` (d : distance de la droite, H : hauteur de la caméra), donc la largeur de `(s₂ − s₁)·d·δ/H` ; l'incertitude de la largeur croît en gros comme distance / hauteur × erreur d'inclinaison (à ±0,5°, d = 10 m, H = 1,93 m et 8 m de largeur : environ 0,36 m contre 0,16 m à 4,5 m), et le roulis et la hauteur n'en dépendent pas. L'encart donne l'incertitude de la droite à sa distance du moment (l'étiquette de la photo ne la porte plus). Au-delà de 5 à 6 m du nez, la photo suivante, plus près des bords, les lit mieux. **Accord avec la vue du dessus** : une fois la photo calée par la vue du dessus (vue ouverte ou calage silencieux), la droite prend la hauteur de caméra et le terrain lissé de la vue du dessus : la largeur de mêmes bords est la même dans les deux, à 1 cm près (avant : 7 % de moins sur la photo 8625c7ff-90c1-4865-b936-fd8952ac908f, 6,00 m contre 6,56 m). Sans calage, la hauteur est la calée, sinon la monture du véhicule de relevé, avant l'altitude GPS (écart RTK − sol, une borne), le sol le MNT brut ; la largeur est alors moins sûre de quelques pour cent.

**Roulis par défaut sans verticale ni LiDAR retenu** (26/11/2026) : la photo reçoit le défaut de la campagne plus 100 % du dévers du LiDAR HD (0,7 avant le 10/12/2026) (hors pont, hors RGE ALTI), incertitude ±1° au moins. Effet d'1° de roulis : environ 37 cm sur un point au sol à 6 m pour une hauteur lue sur une photo ; jusqu'à environ 0,2 m sur une largeur quand le véhicule roule près d'un bord ; la triangulation y est presque insensible. Un roulis mesuré (verticales, vue du dessus, LiDAR du rang 4) passe toujours devant et n'y ajoute pas le dévers.

**Confiance de l'inclinaison** (22/11/2026) : l'inclinaison retenue pour une photo est confrontée à une source indépendante (image :
verticales ; terrain : LiDAR HD de la séquence, route de la vue du dessus ; méthode dans `docs/CALCULS.md` § 1.3). Où on la voit :
- **panneau d'information sur l'inclinaison** (clic sur la fiche d'inclinaison de l'onglet Informations), en tête : « Confiance de l'inclinaison : confirmée » (vert : les deux sources s'accordent),
  « désaccord : tangage 0,9° / roulis 1,6° entre verticales et LiDAR (retenue : verticales) » (orange : écart au-delà de la tolérance,
  à prendre avec prudence ; la source dite « retenue » est celle qui sert aux mesures ; tolérance : au moins 0,5° en tangage et 0,7° en
  roulis, qui suit l'incertitude des sources sans dépasser 1,0° et 1,2°), « non vérifiable : une seule source (LiDAR) » (gris : rien pour confirmer, pas forcément faux), « pont : inclinaison
  non vérifiable » (gris : sur un pont le LiDAR décrit le sol sous l'ouvrage).;
- **onglet Mesures** : sous chaque mesure, « inclinaison confirmée / non vérifiable / en désaccord / pont : inclinaison non
  vérifiable », telle qu'au moment de la mesure (mise à jour si l'inclinaison de sa photo change) ;
- **exports CSV et GeoJSON** : colonnes `confiance_inclinaison` (`confirmee`, `desaccord`, `non_verifiable`, `pont`), `ecart_tangage`
  et `ecart_roulis` (degrés, témoin moins retenue ; vides sans témoin) ; rien pour les mesures sur la carte ;
- **largeur ↔** : l'encart de lecture ajoute « (confirmée) », « (non vérifiable) » ou « (désaccord : tangage…, roulis…) » à la source de
  l'inclinaison. La route de la vue du dessus ne sert de témoin qu'une fois la vue calée sur la photo.

**Inclinaison utilisée** : un seul ordre pour les mesures et la largeur dans la visionneuse (20/11/2026) : réglage de la
vue du dessus pour la photo, verticales de la photo, tangage lu sur les raccords par la vue du dessus (depuis le 27/11/2026 : relatif à la route, ±0,2° en tangage), LiDAR sous le véhicule, verticales à seuil élargi, route seule (depuis le 27/11/2026, « route (LiDAR HD) + profil » : pente du LiDAR HD sous la caméra et tangage du profil, 100 % du dévers et défaut de roulis du profil, la même inclinaison que la vue du dessus par la route ; ±0,5° en tangage, ±1° en roulis, valeurs provisoires ; seulement avec un sol LiDAR HD, sans pont à 15 m ni relief douteux ; sinon le roulis de la campagne seul : tangage inconnu, ou celui du profil de campagne : +0,7° sur la monture basse du véhicule de relevé, +0,2° sur la haute ; ±2°), rien (±2°). Le tangage du profil n'est jamais ajouté à un tangage lu ; la vue du dessus le prend aussi comme valeur de départ de la réglette « Tangage » faute de tangage lu. Le roulis par défaut (rang « campagne ») ajoute au défaut de la campagne 100 % du dévers du LiDAR HD sous la photo (route qui monte à droite : véhicule penché à gauche), sauf sur un pont ou quand le sol vient du RGE ALTI ; il s'applique aussi en ville et hors photos de relevé, et ne remplace jamais un roulis mesuré (verticales, LiDAR du rang 4, vue du dessus). Elle est calculée en agglomération dense seulement (au moins 3 bâtiments BD TOPO de chaque côté de la route à moins de 30 m de la photo), dans tous les modes de mesure, hauteur et relevé d'objets compris, à l'activation de « Mesure » et au premier clic ; ailleurs elle n'est lancée qu'à la demande (vue du dessus, largeur dans la visionneuse) : la mesure prend alors l'inclinaison déjà calculée de la photo, sinon la vue du dessus, le tangage des raccords, le seuil élargi, la route et le profil de campagne, sinon aucune : ±2° ; un message le dit (« calcul automatique non lancé : peu de bâtiments (… gauche, … droite à moins de 30 m ; il en faut 3 de chaque côté) ») (pendant le calcul, une animation « Inclinaison de la photo… » s'affiche au centre de la visionneuse : icône de niveau à bulle, ondes jaunes, coche verte à l'arrivée du résultat, croix rouge si le calcul n'en donne pas ; aucun message texte n'accompagne l'attente) ; le message en donne la source et l'incertitude (par exemple « inclinaison calée
dans la vue du dessus (±0,8°) », « inclinaison non calée : route (LiDAR HD) + profil, tangage +3,2°, roulis -0,4° (±1,0°) », ou, sans route lisible, « inclinaison non calée : roulis par défaut (100 % du dévers + campagne 2025), tangage inconnu (±2,0°) » (ou « roulis par défaut de la campagne 2025 seul (dévers écarté : photo sur un pont) »), affichée seulement quand le calcul a été fait sans résultat ; avant, « inclinaison calculée à l'activation de la mesure ; roulis par défaut (100 % du dévers + campagne 2025) en attendant »). Voir
`docs/CALCULS.md` § 1.3. Les mesures déjà faites sur une photo se recalculent quand son inclinaison change (arrivée des
verticales, du tangage lu sur les raccords, réglage de la vue du dessus).

Essais sur deux photos imajbox à position RTK (±0,10 m) du cas de validation n° 1, distantes de
5 m, sur des cibles connues (`tests/essai-rtk.html`) :

| Mesure | Résultat | Attendu |
|---|---|---|
| Point de référence (visées croisées à 54°) | ±0,17 m | sur la cible |
| Hauteur | 3,46 m ± 0,11 m | 3,464 m |
| ~~Distance entre deux points~~ (mesure libre, retirée le 20/11/2026) | 3,60 m ± 0,24 m | 3,606 m |
| Objet relevé sur une seule photo, à 6 m (`essai-releve.html`) | ±0,2 à 0,8 m selon le calage de l'inclinaison | à moins de 1 m de la cible |

Inclinaison par le terrain (24/10/2026, 7 séquences de relevé) : 14 photos témoins hors des villages
de référence, prises en hameau ou en sortie de village à 56 à 67 km/h et calées par leurs
verticales (8 endroits distincts, 5 séquences), comparées à l'inclinaison tirée du terrain et du
décalage appris sur les photos de village de leur séquence (écart quadratique moyen) :

| Méthode | Pente | Dévers |
|---|---|---|
| Sans terrain (inclinaison moyenne des références) | 1,6° | 1,2° |
| Grille du cœur (±1,5 m × ±0,8 m) | 0,6° | 0,8° |
| **Grille large (±2,5 m × ±1,5 m), retenue** | **0,5°** | **0,6°** (0,7° à un témoin par endroit) |
| Grille large + roulis 3°/g, 4,5°/g, 6°/g | 0,5° | 0,6°, 0,7°, 0,9° |

En rase campagne, sans bâtiment, aucune photo n'a d'arêtes verticales : pas de témoin possible
à plus de 70 km/h. Le seul virage témoin (0,3 g) est mieux sans correction du roulis (+0,4°)
qu'avec (−1,1° à 4,5°/g), contrairement aux 16 photos de village du 23/10 : correction retirée.
À confirmer sur des longueurs connues en rase campagne (largeur de voie, tirets de 3 m),
mesurées l'option cochée et décochée.

Hauteur de chute (`tests/navigateur.html`, `tests/essai-ponts.html`, ticket #27), d'après les
profils LiDAR HD relevés autour des ponts : 6,4 m pour le pont de la D111 au-dessus de l'A6 ; 4,2 m pour la D977 bis au-dessus d'un canal (tablier à 361,4 m, eau à
357,4 m) ; tablier interpolé entre les photos du pont depuis le 02/11/2026 (avant : photo la plus proche, 6,3 et
4,3 m) ; 1,7 m pour la D114 au-dessus d'un ruisseau (lit
vers 314 m, route à 315,8 m). Le terrain lu à 1 m du bord seulement donnait 2 m et 0 m : il
tombait sur le talus de la culée. En secours par l'altitude GPS, l'erreur de la hauteur de caméra passe
telle quelle dans la chute : la hauteur du véhicule de relevé d'après la date (±4 cm, 15/11/2026) remplace le réglage
de 1,90 m (±15 cm), soit jusqu'à 17 cm de mieux sur les photos des Renault Captur (2,04 m).

Hauteur de caméra : la mesure de hauteur n'en dépend pas (essai du 15/11/2026 :
mêmes valeurs et incertitudes avec 1,90, 2,07 et 2,50 m) ; elle sert au tablier d'un pont (secours GPS),
au relevé sur une seule photo et aux objets posés au sol. Dans l'ordre (le même partout : mesures, chute, largeur dans la visionneuse, vue du dessus) :
calée pour la séquence, véhicule de relevé d'après la date (profil de campagne), altitude RTK moins sol LiDAR HD, réglage. Depuis le 27/11/2026 (#59), l'écart
RTK − sol passe après le profil : étude du 27/11/2026, il saute lui aussi au changement de véhicule du 24/06/2025 (1,93 → 2,11 m) et
surestime d'environ 5 cm la hauteur de caméra après elle, avec 10 cm de dispersion. Une seule hauteur de caméra par photo (calée, véhicule du profil, écart RTK − sol, réglage en dernier rang) sert à toutes les mesures qui en dépendent (distance au sol, hauteur sans triangulation), au profil en long et à l'export (#59, étape 2) ; le réglage « Hauteur de caméra » est grisé quand la photo affichée en a une autre, actif sinon (photo sans hauteur calée, monture connue ni écart RTK − sol, ou aucune photo) ; son infobulle donne la hauteur retenue pour la photo affichée et sa source. Dans l'étiquette de la vue du dessus, la ligne
« Hauteur : 2,04 m (Renault Captur bleu) ; lue entre photos 2,05 m ; écart RTK − sol 2,09 m (borne) » met les hauteurs côte à côte (chaque terme seulement
s'il est connu), en orange quand la hauteur lue ou l'écart RTK − sol s'écarte de la hauteur retenue de plus de 15 cm (`HEIGHT_ALERT`, provisoire : environ 2 σ d'une photo). Colonne `camera_m` de l'export : celle
de la photo du premier clic ; `camera_calee` : 0 réglage, 1 calée, 2 écart RTK − sol LiDAR (nommé « altitude GPS » dans le code), 3 monture (profil du véhicule) ;
`profil` (dernière colonne des mesures) : identifiant du profil de campagne daté de la photo du premier clic (hauteur du véhicule et défaut de
roulis de relevé ; depuis le 27/11/2026, #75, ids par véhicule : `cd21-2025-renault-clio5-blanche`, `cd21-2025-renault-captur-bleu`, `cd21-2025-renault-captur-bicolore`, `cd21-2026-renault-clio5-blanche`, au lieu de `cd21-2025-clio5-basse`, `cd21-2025-clio5-haute` et `cd21-2026-monture-basse` ; renommés de nouveau le 29/11/2026 pour nommer la marque du véhicule (anciens : `cd21-2025-clio5-blanche`, `cd21-2025-captur-bleu`, `cd21-2025-captur-bicolore`, `cd21-2026-clio5-blanche`), les anciens id ne restant que dans les exports téléchargés avant, `py/web_profils.py`, `docs/CALCULS.md` § 1.5), vide sans profil. La vue du dessus (ligne « Profil : … (du 24/06/2025 au 09/07/2025) » de
l'étiquette, infobulle : méthode et provenance) et le panneau de calage disent le profil appliqué ; rien à choisir.
L'écart RTK − sol LiDAR est une borne, pas la hauteur de la caméra : elle dépend du point de référence de l'antenne et du
référentiel vertical. Les textes disent la provenance (« parallaxe », « écart RTK − sol LiDAR », « calée », « monture », « réglage »).

Chute et dévers des bords de route : la chute est une différence de deux altitudes du même
modèle de terrain (±0,1 m en LiDAR HD, ±0,4 m en RGE ALTI). Le dévers est une pente moyenne,
du haut au pied du talus : le haut et le pied sont placés au pas des points près (0,5 m près
du bord, 0,6 m au-delà pour 10 m examinés, 1,9 m pour 30 m), ce qui pèse sur un talus court.
Le MNT LiDAR HD varie de moins de 1 cm d'un point au suivant sur une chaussée (mesuré sous trois
photos d'essai) : à ce bruit, sur des talus synthétiques de 20 à 100 %, le bord tombe à 5 cm près,
le dévers à 1 point près, et la chute est majorée de 3 à 4 cm (le point le plus bas est pris
au plus bas du bruit), sous l'incertitude affichée.
Sous des arbres ou un mur, le modèle de terrain est interpolé et adoucit la pente. Le bord de
la chaussée vient d'une rupture de pente du terrain, sinon des travers voisins ou de la largeur
BD TOPO. Pas encore
comparé à des talus de hauteur connue.

Pente en long (`tests/essai-bords.html`, photos 732c2c09, cd5e947c, d148d430 et 70b78dc8) : profils
cohérents avec la route vue sur la photo, arrêt à la fin de la D16, un seul carrefour autour d'un
îlot séparateur, tablier d'un pont interpolé, y compris quand le pont de la BD TOPO est plus court
que la brèche du terrain (70b78dc8 : 86 % sur 10 m avant correction, 4,7 % après), ou en creux peu profond sur un
ruisseau (92e3faf1). Le MNT donne la pente à quelques dixièmes de point près
sur 100 m ; sur un pont, le tablier est une droite d'une culée à l'autre, sans sa courbure.

Analyse fine (`tests/essai-nuage.html`, A38, RD903bis, D1074, RD700) : séparateur placé à la case du nuage près (0,25 m).
L'herbe du séparateur de l'A38 n'est pas reconnue, et l'eau
du nuage n'a été vue sur aucune photo d'essai.

Avec un GPS grand public
(±4 m), le point de référence est à plusieurs mètres près, et une hauteur à ±2 à 3 m.

### Limites

- Mesures fiables seulement sur des photos à position RTK vérifiée.
- Points projetés sur les autres photos que celle du clic : sol supposé plat, à la hauteur
  de caméra de la photo (affichage seulement, la mesure n'en dépend pas).
- Triangulation 3D validée sur des cas simulés seulement : à confirmer sur des points
  relevés sur le terrain.
- Mesures non rechargées à l'ouverture suivante : affichées en lecture seule et proposées à
  l'export pendant la session suivante seulement (dans ce navigateur), puis oubliées.

