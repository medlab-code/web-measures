<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

**Prise de mesure guidée** :

1. La photo de la première visée est la **photo de référence** : la mesure se fera sur elle ;
   choisir celle d'où l'objet se voit le mieux.
2. Des boutons sous la consigne proposent les photos à viser ensuite : en hauteur, la
   précédente et la suivante de la référence, puis celle de l'autre côté pour une 3e visée. Ils sont nommés par rapport à la photo affichée
   (« photo précédente », « 2 photos en arrière »…), avec une flèche selon leur direction dans
   la vue (◀ ▶ ▲ ▼).
3. Les visées déjà faites depuis les autres photos sont tracées en trait plein vert dans la
   photo, à partir de 2 m de la caméra qui les a faites : l'objet visé est sur leur trait, il suffit de cliquer là où il croise la bordure (en
   hauteur, le bon montant parmi des objets semblables). La vue de chaque nouvelle photo est
   tournée vers le point visé, et un trait vertical au centre de la vue suit le même cap que le
   trait de la mini-carte, pour repérer dans la photo un objet vu sur la carte.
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
     de séquence ou carte pour changer de photo), puis « Valider le point triangulé » : c'est le point de référence,
     et le pied de la hauteur.
  2. Cliquer seulement le **sommet**, depuis une photo qui a servi à la visée : le pied est la
     visée faite depuis elle, à la profondeur du point triangulé : le point triangulé peut être
     au-delà de 60 m (portée du sol), la hauteur ne dépend pas du terrain. Depuis une autre photo,
     cliquer le pied puis le sommet. Un clic refusé (hors de portée du sol, derrière le plan de mesure…)
     affiche sa raison et la consigne de l'étape dans la bulle de la visionneuse (7 s).

  3. **« Valider la mesure »** : une hauteur terminée (sommet posé) est d'abord **en attente** : dessinée dans la visionneuse et sur la
     carte, affichée en grand dans la fiche « Action en cours » (onglet Informations) avec, à sa droite, le bouton « Valider la mesure »,
     mais absente de l'onglet **Mesures**, du compteur et des exports. Seule la validation l'y envoie (« Hauteur gardée : 3,77 m »). Recalée
     avant (sommet ou pied), elle est recalculée et le résultat en attente suit. Le bouton est grisé sans hauteur terminée, et après la
     validation (pas de doublon : un recalage ultérieur met à jour la même ligne de la liste). Sans validation, la hauteur est abandonnée,
     sans question, dès qu'on lance « Nouvelle mesure depuis A » ou « Nouveau point de référence », qu'on change d'outil ou de photo, ou
     qu'on arrête la mesure ; « Effacer » retire une hauteur en attente. Une hauteur validée se retire par la corbeille de la liste (ou « Effacer »,
     qui retire la dernière hauteur depuis le point de référence). Les points triangulés (« Valider le point triangulé ») ne sont pas concernés.

  **Redresser la verticale de l'image** (hauteur et relevé) : la ligne bleue au centre de la visionneuse est une poignée. Amenez-la sur une
  verticale de la photo (poteau, angle de mur), puis glissez dessus, bouton gauche maintenu : au survol, elle s'épaissit, le curseur devient
  deux flèches en cercle et une bulle dit « Glisser : redresser la verticale » ; vers la droite, l'image tourne dans le sens des aiguilles d'une
  montre, vers la gauche dans l'autre sens (0,1° pour 10 px ; la bulle donne la rotation, « ↻ +2,5° · sens des aiguilles d'une montre ») ; relâchez
  quand la verticale suit la ligne. Le glisser ne pose jamais de point ni de visée. Plusieurs glissers se composent (à des caps différents, ils
  redressent le roulis et le tangage). Un double clic sur la ligne, ou « Rétablir l'image » dans la fiche, remet l'image telle que la photo. Le
  réglage « Redressement » de la fiche (gardé dans le navigateur) choisit ce que fait la rotation : **à l'affichage seulement** (par défaut), l'image,
  les traits, les croix, les étiquettes et le cercle tournent ensemble et les calculs ne changent pas (un poteau n'est pas toujours droit : c'est
  pour que la droite de mesure paraisse juste à l'œil ; la rotation est oubliée au changement de photo) ; **appliqué au calage des calculs**,
  la rotation devient l'inclinaison de la photo (source « redressée à la main (ligne bleue) », incertitude ±0,3°, devant toutes les autres
  sources), les mesures de la photo sont recalculées, et la rotation reste attachée à la photo pendant la session. La fiche affiche « Rotation de
  l'image : +2,5° (à l'affichage) » ou « (appliquée aux calculs) ».

  Une fois la hauteur faite, les clics ne servent plus qu'à l'ajuster (clic sur une de ses
  croix, puis nouveau clic sur la photo de la mesure ou molette : 1 cm par cran sur la verticale).
  Le point de référence se recale de même dès qu'il est validé, sur sa verticale (seule
  l'élévation du clic compte). Pour une autre hauteur depuis le même point, depuis n'importe
  quelle photo, cliquer « ↺ Nouvelle mesure depuis A » dans la visionneuse (elle repart du pied
  recalé, s'il l'a été) ; pour un autre point, « Nouveau point de référence ». Une verticale
  verte le repère dans la photo, tracée selon le calage de l'inclinaison. Sur la photo de la
  première hauteur depuis ce point, le sommet des suivantes est pris sur le prolongement de sa
  ligne (pied–sommet), au plus près du clic : le réticule y glisse, avec un trait jaune en
  travers (un clic sur une croix la sélectionne toujours).
  **Pied sur cette photo (RTK)** (ticket #81, sans triangulation) : quand une seule photo montre l'objet, ou qu'il n'y a pas de
  seconde photo à viser, la fiche de la hauteur propose, tant qu'aucun pied n'est posé, le choix **« Pied : triangulé (deux
  photos) / sur cette photo (RTK) »**. Le second est grisé et la raison affichée si la photo n'a pas de position RTK vérifiée, si elle est
  sur un pont (relief LiDAR écarté) ou si un point de référence est déjà posé (« Nouveau point de référence » d'abord).
  1. Choisir « sur cette photo (RTK) » : un **cercle vert** apparaît sur le sol, centré sur la caméra (8 m au départ), tracé sur le
     relief LiDAR HD, avec son rayon près du centre de la vue (« ◯ 9,2 m »). La photo est **voilée** (50 %) au-delà du cercle.
  2. Régler le rayon pour que le cercle passe **au pied de l'objet** : molette sur la visionneuse (0,1 m par cran ; Maj : 0,01 m ;
     Ctrl : zoom habituel) ou flèches ↑ ↓ (Maj : 0,01 m). Le cercle devient **rouge au-delà de 12 m** : la profondeur n'y est plus assez sûre.
  3. Viser le **sommet** au-dessus du cercle : la verticale verte en tirets et un losange vert montrent le point du cercle au même cap (le
     pied), le voile s'éclaircit (25 %). Le clic donne le pied (point de référence, sans visées) et la hauteur d'un coup ; le cercle
     reste, atténué. Un clic sous le cercle est refusé.
  Les **hauteurs suivantes** se font depuis le même pied : cliquer un autre sommet donne une nouvelle hauteur, sans « Nouvelle mesure
  depuis A » ; seul « Nouveau point de référence » change le pied. Le pied peut être **recalé à la main sur la carte** comme celui d'une
  hauteur triangulée (poignée du pied ; la hauteur est recalculée). Refus, avec leur raison dans la bulle : photo sans RTK vérifié, photo
  sur un pont, pied à plus de 12 m (triangulez-le alors depuis deux photos), pied au-dessus de l'horizon. Précision : voir
  [Précision](07-precision.md). Les exports ont une colonne `methode_pied` (« triangulé », « photo RTK », « recalé sur la carte »).
  **Visées suivantes** : à moins de 12 pixels du trait vert de la visée déjà faite, le
  réticule s'y cale, pour retomber au même endroit d'un bord ou d'un montant, qui n'a pas de repère le long de son
  tracé ; la touche Maj le libère. De préférence, viser un repère net (fin de tiret, joint, regard).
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
