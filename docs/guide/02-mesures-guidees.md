<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

**Prise de mesure guidée** :

1. La photo de la première visée est la **photo de référence** : la mesure se fera sur elle ;
   choisir celle d'où l'objet se voit le mieux.
2. Des boutons sous la consigne proposent les photos à viser ensuite : en hauteur, la
   précédente et la suivante de la référence, puis celle de l'autre côté pour une 3e visée. Ils sont nommés par rapport à la photo affichée
   (« photo précédente », « 2 photos en arrière »…), avec une flèche selon leur direction dans
   la vue (◀ ▶ ▲ ▼) ; ils clignotent en bleu (couleur des visées), avec une onde en écho, pour ne pas être manqués.
3. La vue de chaque nouvelle photo est
   tournée vers le point visé.
4. Après « Valider le point triangulé », la page revient sur la photo de référence et cadre la
   vue sur le point.

Une visée qui s'écarte nettement des autres est signalée (autre objet visé ?). Quand les
visées sont presque alignées et les photos RTK, le point est triangulé en 3D (inclinaison des
visées, sol LiDAR HD lu au point). Si la vérification RTK ou l'inclinaison automatique arrivent
après les clics, tout est recalculé : une mesure peut changer d'elle-même une ou deux secondes
après.

- **Hauteur d'un objet** (bouton **↕ « Hauteur »**, en haut de la visionneuse, avec luminosité, contraste et largeur : il
  lance la mesure en mode hauteur, mode à l'ouverture de la page, et un second appui l'arrête ; grisé sans photo. Une seule de ces
  fonctions (hauteur, profil en travers, largeur, relevé, calage) est active à la fois : en lancer une arrête les autres ; un bouton de
  mode pressé pendant une mesure dans un autre mode change de mode sans sortir de la mesure)
  1. Viser le **pied** de l'objet depuis au moins deux photos (un clic par photo, lecteur
     de séquence ou carte pour changer de photo), puis « Valider le point triangulé » (bouton orange qui clignote en écho dès que les visées donnent un point) : c'est le point de référence,
     et le pied de la hauteur.
  2. Poser le **sommet** en glissant son curseur, depuis une photo qui a servi à la visée : le pied est la
     visée faite depuis elle, à la profondeur du point triangulé : le point triangulé peut être
     au-delà de 60 m (portée du sol), la hauteur ne dépend pas du terrain. Dans la photo, une **droite verte** (la verticale vraie du
     pied, de −2 m sous le pied à 12 m au-dessus ; trait vert épais, comme la largeur) porte des curseurs rouges à point blanc, des traits
     horizontaux qui dépassent de chaque côté de la droite, comme les poignées de la mesure en largeur : celui du **pied** (h = 0) et celui du
     **sommet**, qui attend à 2 m. Glissez le sommet le long de la droite (à 8 px près du trait ;
     22 px au doigt) : la hauteur s'affiche en direct à côté du curseur, et seul le relâchement la mesure. Une **loupe** ronde (×3) s'ouvre
     pendant le glisser, avec l'échelle au sol et la hauteur ; la **molette** au-dessus du curseur règle finement (un cran = un pixel de la
     photo affichée, vers le haut de l'écran en roulant vers le haut ; la hauteur est mesurée une fraction de seconde après le dernier cran).
     Le **pied** se recale de la même façon (glisser ou molette, loupe « pied », jusqu'à 2 m de part et d'autre, sans passer le sommet) : la
     droite suit en direct, avec la hauteur résultante (ou, sans sommet posé, « pied +0,12 m »). Au relâchement, le sommet garde sa place dans
     l'image, la hauteur change, et le pied corrigé devient celui du point de référence sur cette photo : les hauteurs suivantes en partent.
     Sans hauteur faite, le sommet se pose ensuite à partir du pied recalé. Le pied et le sommet les plus proches du pointeur sont saisis en
     premier. Ni croix jaunes ni trait rouge ne sont tracés pour cette hauteur (les croix bleues des visées de la triangulation restent).
     Une hauteur faite garde ce style partout (droite verte du pied au sommet, curseurs rouges fixes), y compris après « Nouveau point de
     référence » ou une fois la mesure arrêtée.
     Un simple clic ne pose plus le sommet. Pendant les visées, la hauteur est verrouillée (pas de curseur du sommet). Un sommet refusé
     (derrière le plan de mesure…) affiche sa raison et la consigne de l'étape dans la bulle de la visionneuse (7 s).

  3. **« Valider la mesure »** : une hauteur terminée (sommet posé) est d'abord **en attente** : dessinée dans la visionneuse et sur la
     carte, affichée en grand dans la fiche « Action en cours » (onglet Informations) avec, à sa droite, le bouton « Valider la mesure »,
     mais absente de l'onglet **Mesures**, du compteur et des exports. Seule la validation l'y envoie (« Hauteur gardée : 3,77 m ») ; le nom du sommet (« B »), grisé tant que la hauteur est en attente, devient rouge comme celui du pied. Recalée
     avant (sommet ou pied), elle est recalculée et le résultat en attente suit. Le bouton est grisé sans hauteur terminée, et après la
     validation (pas de doublon : un recalage ultérieur met à jour la même ligne de la liste). « Nouvelle mesure depuis A » garde la hauteur en
     attente (validée d'office) : son sommet B reste sur la droite verte en curseur fixe, rouge, et le curseur du point suivant (C) apparaît
     entre le pied et B. Sans validation, la hauteur est abandonnée, sans question, dès qu'on lance « Nouveau point de référence », qu'on
     change d'outil ou de photo, ou qu'on arrête la mesure ; « Effacer » retire une hauteur en attente. Une hauteur validée se retire par la corbeille de la liste (ou « Effacer »,
     qui retire la dernière hauteur depuis le point de référence). Les points triangulés (« Valider le point triangulé ») ne sont pas concernés.

  **Redresser la verticale de l'image** (hauteur seulement) : la droite verte de la mesure est une poignée. Elle reste fixe à l'écran pendant le
  glisser et c'est l'image qui tourne : saisissez le corps de la droite au-dessus du plus haut sommet (entre le pied et les sommets, le
  redressement est désactivé, pour ne pas tourner l'image en réglant une hauteur), bouton gauche maintenu, et glissez
  jusqu'à ce que le poteau ou l'angle de mur s'aligne sur elle. Au survol, le curseur devient
  deux flèches en cercle et une bulle dit « Glisser : redresser la verticale » ; vers la droite, l'image tourne dans le sens des aiguilles d'une
  montre, vers la gauche dans l'autre sens (0,1° pour 10 px ; la bulle donne la rotation, « ↻ +2,5° · sens des aiguilles d'une montre ») ; relâchez
  quand la verticale de l'objet suit la droite (la verticale enregistrée est la direction de la droite verte telle que vous l'avez vue figée pendant le glisser : la droite ne pivote pas au relâchement et n'est pas forcément verticale à l'écran si la photo avait déjà un calage ; elle suit seulement le pied, qui reste attaché à l'image). Le glisser ne pose jamais de point ni de visée. Plusieurs glissers se composent (à des caps différents, ils
  redressent le roulis et le tangage). Un double clic sur la droite verte, ou « Rétablir l'image » dans la fiche, remet l'image telle que la photo. Le
  case « Forcer le calage manuel vertical » de la fiche (gardée dans le navigateur) choisit ce que fait la rotation. **Décochée** (par défaut),
  l'image, les traits, les croix et les étiquettes tournent ensemble ; la rotation devient l'inclinaison de la photo (source « redressée à la
  main (droite verte) », incertitude ±0,3°) pour la seule mesure de hauteur et sa triangulation ; la vue du dessus et les mesures de largeur ne
  la voient pas (un poteau n'est pas toujours droit). **Cochée**, la rotation passe devant toutes les autres inclinaisons de la photo, pour tous
  les calculs. Les mesures et les visées de la
  photo sont recalculées. La case est grisée tant que l'image n'est pas tournée ; son état est gardé. Dans les deux cas, la rotation reste
  attachée à la photo pendant la session : en revenant sur la photo de départ après la triangulation, l'image est redressée comme vous l'aviez
  laissée. La fiche affiche « Rotation de l'image : +2,5° (mesure de hauteur seulement) » ou « (imposée à tous les
  calculs) ». La droite verte sert aussi pendant la **triangulation** : chaque photo d'où l'on vise le pied se redresse de même, et, case cochée ou non,
  ses visées suivent son inclinaison.

  Une fois la hauteur faite, les curseurs du sommet et du pied servent à l'ajuster (glisser ou molette, sur la photo de la mesure).
  Le point de référence se recale de même dès qu'il est validé, sur sa verticale, par le curseur du pied. Pour une autre hauteur depuis le même point, depuis n'importe
  quelle photo, cliquer « ↺ Nouvelle mesure depuis A » dans la visionneuse (elle repart du pied
  recalé, s'il l'a été) ; pour un autre point, « Nouveau point de référence ». Une verticale
  verte le repère dans la photo, tracée selon le calage de l'inclinaison. Sur la photo de la
  première hauteur depuis ce point, le sommet des suivantes se pose de même sur la droite verte : les sommets déjà faits y restent en
  curseurs fixes, et un nouveau curseur apparaît à mi-chemin entre le pied et le sommet déjà fait le plus bas (à 2 m s'il n'y en a pas). Le réticule de mesure disparaît de la visionneuse tant que les curseurs sont réglables (le clic ne pose pas de sommet) ; il revient pendant les visées. Pour les visées, de préférence un repère net (fin de tiret, joint, regard).
  Sur une photo calée, avec le sol LiDAR HD, si les visées touchent le sol à plus de 0,6 m l'une de l'autre,
  un avertissement propose d'en réviser une, et ce désaccord s'ajoute au « ± ».

  Le sommet reçoit la lettre suivante des points gardés (B…), sur une étiquette grise tant qu'il est
  provisoire ; l'étiquette de la mesure nomme ses deux points (« A↕C 3,20 m »).

  *Historique (21/11/2026) :* le mode « Largeur perpendiculaire à la chaussée » (droite de mesure
  perpendiculaire à l'axe de la route, bord opposé, droite tracée sur la carte) a été retiré. La largeur
  d'une chaussée se mesure par le bouton ↔ « Largeur dans la visionneuse » (droite au nez du véhicule).

  Pendant les mesures (visée et étape 2 comprises), les flèches au sol de la visionneuse sont masquées
  (elles gênent les clics de mesure) : on change de photo par le lecteur de séquence ou la carte ; elles reviennent hors mesure.
- **Mode « sur un pont »** (automatique, sans case ni question depuis le 20/11/2026 : l'ancienne case « Sur un pont » et sa fenêtre sont
  retirées) : sur une photo prise SUR un pont de la BD TOPO (tronçon en pont à 8 m au plus de la photo et orienté comme la séquence, à
  30° près), en mesure, le mode s'active tout seul : le sol vient des photos (altitude GPS des caméras moins leur hauteur) et non du modèle de
  terrain, qui donne le terrain sous l'ouvrage. La ligne « Position » du panneau écrit alors « sur un pont (détecté) ». Il se désactive tout seul à
  plus de 30 m de tout pont. Une photo seulement près d'un pont (à plus de 8 m, ou sur la voie franchie, dessous, dont le sens diffère) ne
  l'active pas. **Marque par photo, dès l'ouverture** (même hors mesure, depuis le 22/11/2026) : une photo sur un pont est repérée à son
  ouverture ; son LiDAR (pente et dévers du sol sous l'ouvrage) n'est jamais retenu pour l'inclinaison (la chaîne passe aux verticales à
  seuil élargi, puis au roulis par défaut de la campagne 2025 seul, sans la part du dévers) ni appris par le modèle LiDAR de la séquence ; ses verticales restent valables. La vue du dessus suppose le sol plat, à la hauteur de la caméra, dès qu'un pont est à 15 m ou moins de la photo (avant, sur ou après l'ouvrage ; distance à vol d'oiseau au tablier le plus proche) : près d'un pont, le relief donne le fond de la vallée ou la rivière, pas le tablier. L'étiquette indique « Sol supposé plat (pont à moins de 15 m) » ; l'inclinaison de la caméra et les mesures de la vue du dessus (largeurs) restent calculées de la même manière, sur ce sol plat. Le marquage « sur un pont » ci-dessus, plus étroit (8 m), reste celui des mesures. Les tronçons arrivent par le réseau : l'état suit à leur arrivée, à chaque changement de photo.
- **Hauteur de chute sur un pont** (automatique, sans clic) : sur une photo prise sur un pont
  de la BD TOPO, le nom du pont, ce qu'il franchit et la hauteur de chute la plus grande sur
  toute sa longueur s'affichent dans la fiche « Cette photo » de l'onglet Informations, en tête (nom en vert, « Au-dessus de… » en bleu ; pas pendant la lecture de
  la séquence), suivie de la méthode qui l'a donnée (« LiDAR » ou « RTK »). Calcul par le nuage LiDAR HD, une fois par pont, même valeur sur toutes ses photos, sans GPS ni hauteur de caméra :
  plus grande différence entre le tablier (points classés pont, altitude de chaque case de 2 m, parapets écartés) et le sol ou l'eau
  sous lui et jusqu'à 10 m de son bord ; lecture de quelques secondes à une demi-minute selon la longueur (au-dessus de l'eau :
  niveau au relevé, seulement là où le laser a renvoyé des points d'eau, sinon la berge). Sans points classés pont, ou nuage illisible,
  en secours :
  - **tablier** : altitude GPS des photos de la séquence prises sur le pont, convertie en
    altitude NGF, moins la hauteur de caméra (calée pour la séquence, sinon pour une photo de relevé la
    véhicule d'après la date (profil), 1,90 ou 2,04 m à ±4 cm, sinon l'écart RTK − sol LiDAR médian de la séquence vérifiée, une borne ; à défaut, le réglage
    « Hauteur de caméra », seulement après un appui sur le bouton de l'encadré : une photo de précision
    déclarée n'a que sa hauteur au-dessus du fond franchi) ; pour chaque point,
    interpolée entre les deux photos consécutives les plus proches (pont long et pentu) ;
  - **dessous** : modèle de terrain LiDAR HD (RGE ALTI en secours) lu en travers du pont, à 1,
    3, 6 et 10 m au-delà du bord du tablier, des deux côtés, tous les 2 m (plus espacé sur un
    long pont) ; le bord du tablier est lu dans le relief quand le modèle de terrain contient le
    tablier (petits ponts, tablier classé sol dans le nuage LiDAR), sinon à la demi-largeur type
    de la route (pas la largeur BD TOPO, qui n'est pas fiable) ; l'infobulle dit lequel ; sous un
    tablier absent du modèle de terrain, celui-ci est interpolé à sa hauteur : le fond se lit à
    l'écart ;
  - **hauteur** : la plus grande différence entre les deux, avec son incertitude (altitude RTK,
    tablier tiré des photos : dévers, bordure ; terrain) ; l'infobulle dit où elle est. Au-dessus de l'eau, c'est le
    niveau de l'eau le jour du relevé LiDAR, pas le fond.

  Dans ce secours, pas de valeur sans position RTK vérifiée (l'altitude du tablier serait fausse de plusieurs
  mètres) ; « non mesurée » sous 0,5 m (terrain non distingué du tablier : végétation, buse) ;
  « calcul impossible » avec sa cause (service injoignable, pas d'altitude GPS sur le pont, pas
  de modèle de terrain). Un creux sans rapport avec ce que franchit le pont, à moins de 10 m de
  la chaussée (fossé profond), augmente la valeur.
