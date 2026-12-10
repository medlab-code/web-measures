<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

- **Chute et dévers des bords de route** (bouton « Profil en travers », en haut de la visionneuse, avec luminosité, contraste,
  hauteur et largeur ; ticket #31) :
  sur une photo hors pont, à moins de 15 m d'une route de la BD TOPO (orientée comme la route parcourue, à 45°
  près : à un carrefour, pas la voie qui croise), un appui sur « Profil en travers »
  calcule (une animation d'attente (icône du bouton seule) s'affiche au centre de la visionneuse pendant le calcul et
  laisse place au graphique ; la fiche du pont (onglet Informations) ne s'affiche que pour dire pourquoi le calcul n'a pas abouti : service
  injoignable, pas de route à moins de 15 m… ; l'animation montre alors une croix rouge) puis trace le profil en travers, qui donne pour chaque côté (vu dans le sens de la photo)
  qui descend d'au moins 0,5 m la hauteur de chute et le dévers du bord. La réglette « Jusqu'à » de la fenêtre du profil (en haut à droite, avant la croix de fermeture) fixe la
  distance examinée de part et d'autre du milieu de la chaussée (5 à 30 m par pas de 5 m, flèches du clavier comprises, 10 m par défaut ; 1 m au moins au-delà
  de chaque bord) : chute, dévers et graphique s'arrêtent là ; la changer, fenêtre ouverte, refait le calcul
  de la photo au lâcher de la réglette, avec l'animation d'attente au centre de la fenêtre (la réglette reste utilisable : le dernier lâcher
  gagne ; les curseurs des bords sont grisés pendant le calcul) ; fenêtre fermée, le prochain appui sur le bouton. Le bouton n'est pas grisé près d'un pont : la fenêtre s'ouvre alors sans calcul tant que « Autoriser le profil sur les ponts » est décochée (options avancées)
  et pendant la lecture ; enfoncé pendant le calcul (un second appui l'abandonne) et tant que la fenêtre du profil est ouverte ; quand le calcul
  est déjà fait pour cette photo et cette distance, un appui rouvre la fenêtre sans recalculer. Tant qu'elle est ouverte, la carte trace le travers de la photo, ses deux bords, le pied de la chute et le talus (mêmes couleurs que le graphique ; le travers voisin qui porte la chute, en gris ; les autres travers du profil, sans chute ni dévers retenus, tracés comme lui, en trait plein gris) ; tout disparaît à la fermeture. À 12 m au plus d'un carrefour
  avec une voie nommée (le long de la route), le graphique le signale (« Carrefour : bords peu sûrs », en orange en haut à droite, aussi dans le PNG et le PDF),
  la phrase entière (« Carrefour avec la D18 6 m devant : bords peu sûrs ») en tête de sa légende ; la chaussée s'y élargit et le bord
  n'y est pas continu, le calcul n'a pas de bonne réponse.
  Calcul :
  - **profils** : modèle de terrain LiDAR HD (RGE ALTI en secours) lu en travers de la route à
    −10, −5, 0, +5 et +10 m de la photo le long de la route, des deux côtés, depuis la caméra
    (séquence vérifiée RTK ; sinon depuis l'axe BD TOPO) : un point tous les 0,5 m jusqu'où la chute
    peut être lue ;
  - **bord de la chaussée** : premier point, à 1,5 m au moins de l'origine, d'où la pente du
    terrain sur 1 m s'écarte de plus de 8 points de celle de la chaussée sous l'origine, dans
    le même sens, sur trois pas de suite (fossé, talus), ou d'où le terrain fait une marche de 5 cm
    ou plus sur 0,5 m qui tient sur 1,5 m (bordure, accotement plus bas), avancé d'un pas si ce
    pas suit encore la pente de la chaussée (le dernier point de la chaussée) ; depuis la caméra, le
    sommet du bombement (ou le changement de dévers d'une voie à l'autre), à 1,25 m de l'axe au plus,
    n'est pas pris pour le bord ; sans rupture de pente
    (accotement de plain-pied), la demi-largeur type de la catégorie de la route (importance BD TOPO :
    7 m en importance 1 et 2, 6 m en 3, 5,5 m en 4, 3,5 m en 5 (valeurs prudentes du 20/11/2026) ; la largeur BD TOPO elle-même n'est pas
    fiable) ; l'infobulle dit où le bord
    a été trouvé, et comment ; dès 3 travers trouvés dans le relief d'un côté, un travers sans
    rupture de pente, ou au bord à plus de 3 m de leur médiane (une marche dans la chaussée, un bord
    flou), y est ramené : bord « d'après les travers voisins » ; **chaussées séparées**
    (autoroute, voie express : un tronçon BD TOPO par sens, de même nom, parallèle, son axe à 4 à
    40 m en travers, ticket #34) : du côté de l'autre chaussée, le bord est cherché au-delà de son
    axe et jusqu'à 9 m après son bord type (7 m par chaussée), pente de référence sous cet axe, sinon
    son bord extérieur type ; la plateforme comprend le séparateur de
    chaussée et l'autre chaussée ; **séparateur de chaussée** : entre deux marches de sens
    contraires (surélevé : montée puis descente ; en creux : l'inverse), large de 0,5 à 10 m, au
    milieu à 4 m au plus de celui que donnent les largeurs types, recoupé d'un travers à l'autre ;
    à défaut, une bosse étroite (1 ou 2 points, 4 cm au-dessus des voisins : assise de glissières dos
    à dos ou de muret, que le terrain LiDAR ne garde pas) au même endroit sur deux travers au moins ;
    sinon d'après la BD TOPO ;
  - **chute** : la plus grande descente entre le terrain au bord de la chaussée et le point le
    plus bas du profil, avec la distance de ce point (le plus proche du bord, à 5 cm près), écrite
    au décimètre sous 10 m, au mètre au-delà ;
    « chute ≥ … au-delà de 10 m du bord » quand le point le plus bas est au bout du profil (le
    terrain descend encore : pousser la réglette) ;
    la lecture s'arrête là où le terrain remonte de 1 m au-dessus du bord (talus, butte) : ce
    qu'il y a derrière n'est pas une chute (« pas de chute avant le terrain qui remonte… ») ;
    ne dépend pas de l'altitude GPS : pas besoin de RTK ;
  - **dévers** : pente moyenne du talus avant cet arrêt, sur le travers de la chute, de son haut à son pied
    (hauteur divisée par largeur, comme la chute : les deux chiffres portent sur le même talus), en % et en degrés,
    avec sa hauteur ; le talus est la suite de pentes lues sur 2 m d'au moins 10 %, prise entière ; son haut est le
    dernier point avant la descente, son pied le premier point à 5 cm du plus bas ; au-delà de 150 % (56°), « paroi
    quasi verticale (mur, enrochement) » avec sa hauteur, sans pourcentage (le MNT adoucit les murs : le chiffre ne
    serait pas une mesure) ; quand deux pentes nettes se succèdent (la plus raide au moins deux fois l'autre, chacune sur
    1 m de haut et 2 m de long au moins, bien au-delà du bruit du relevé), le talus est écrit en deux parties, chacune
    avec sa pente et sa hauteur, par exemple « talus 42 % » puis « paroi 121 % » (« paroi » dès 100 %) ; sans rupture
    nette, une seule pente, du bord au pied.

  Sinon s'affichent « Aucun bord ne descend de 0,5 m ou plus », « Pas de
  route de la BD TOPO à moins de 15 m » ou « Calcul impossible » avec sa cause.

  - **pente en long** : terrain (même modèle) lu tous les 2 m sur ±50 m autour de la photo, le long de la
    **trajectoire de la caméra** (photos de la même séquence, de rangs qui se suivent : là où elle a roulé, virage
    à un carrefour compris) ; à défaut, le long de l'axe BD TOPO prolongé par les tronçons voisins de la même route (lus jusqu'à
    60 m autour de la photo ; à un nœud, celui qui continue le plus dans l'alignement, à 60° près),
    à la même distance de l'axe que l'origine (l'axe peut s'écarter de la voie de quelques mètres) ;
    repères de la BD TOPO, placés le long de la route : « fin de la D16 » là où elle s'arrête (aucun tronçon de la
    même route ne continue : le profil s'arrête là aussi, même si la caméra a continué sur une autre route, et les
    pentes ne portent que sur la partie gardée), « carrefour avec D18 » là où une voie carrossable nommée (numéro ou nom) s'y
    raccorde (deux raccordements de la même voie à moins de 30 m, comme autour d'un îlot séparateur : un seul
    carrefour, au milieu), noms au-dessus du graphique, reliés au profil par un trait pointillé ; les voies sans numéro ni nom, les routes empierrées, chemins (nature BD TOPO, ou nom en « CHE » sans numéro, même classé route), sentiers et voies privées ou réservées aux ayants droit ne sont pas mentionnés ; ponts : le MNT y donne le fond
    franchi, remplacé par le **tablier** entre les deux bouts du pont de la BD TOPO, quelle que soit sa longueur (même plus long que la fenêtre
    de ±50 m) : d'après l'**altitude RTK des photos** de la séquence prises sur le pont (2 au moins : leur altitude moins l'écart RTK − sol
    de la séquence, jointes de l'une à l'autre et raccordées au terrain aux bouts) ; sinon une **droite** entre le terrain juste hors de chaque bout
    (marge de 3 m) ; sinon, un bout illisible, la **pente de l'approche** prolongée (20 m). Le fond brut du LiDAR est dessiné dessous, en remplissage plus
    clair, nommé « surface de l'eau (LiDAR) » si un cours d'eau de la BD TOPO passe sous le pont, « terrain naturel (LiDAR) » sinon ; la légende
    dit d'où vient le tablier (« tablier : altitude RTK des photos » ou « tablier : droite entre les culées »). Pentes et cassure sont celles du
    tablier. Hors des ponts de la BD TOPO, un creux (corde de 40 m au plus à plus de 0,1 m au-dessus du terrain, appuyée en haut des parois) est
    remplacé par cette corde si le terrain y plonge de plus de 20 % (une route : 15 % au plus), un vallon que la route suit restant tel quel (en tirets,
    « creux du terrain (pont ?) », pentes comprises) ; creux ouvert au bout du profil : coupé ; tunnels de la route (BD TOPO) : le dessus remplacé par la droite d'une tête
    à l'autre ; pente moyenne par les moindres
    carrés (montée ou descente dans le sens de la photo) ;
    un graphique (profil en long, 160 px de haut au moins) sous le profil en travers, hauteurs exagérées d'un facteur fixe ×2 (jamais ajusté au relief : la même pente a toujours la même inclinaison à l'écran ; le graphique grandit, jusqu'à 480 px, si le relief ne tient pas dans 160 px, et au-delà ce qui dépasse est coupé au cadre), repris dans l'image PNG : bande pâle de −10 à +10 m
    autour de la photo, graduée aux 5 travers du graphique du dessus (la photo en trait plus marqué) ; la pente en étiquette violette (voir ci-dessous),
    carrefours, fins de route et ponts nommés au-dessus du cadre, reliés par un pointillé à leur point du
    terrain (un repère hors de la bande n'a jamais son nom au-dessus d'elle) ; une ligne de légende dessous, reprise dans le PNG et sur la
    2e page du PDF.

  **Placement des étiquettes du graphique** (chute, dévers, travers voisins, séparateur, eau, canopée ; profil en travers et pente(s) du
  profil en long ; `Profil.etiquettes` dans `src/profil.js`, paramètres commentés en tête de `ETIQ`). Mode par défaut « enveloppe » : étiquettes
  horizontales rangées sur des rangées régulières (18 px), chacune sur la rangée la plus basse qui la laisse à 14 px au moins de toute courbe de
  données (terrain LiDAR, autres travers, végétation, herbe, eau) sur toute sa largeur, au-dessus de ce qu'elle nomme, jamais sur une autre
  étiquette ; un connecteur fin, vertical ou coudé, la relie à son point (couleur de la chute ou du dévers) et ne passe sur aucune autre étiquette ;
  une étiquette n'est jamais posée au-dessus du point d'une autre. Quand aucune rangée au-dessus n'est dégagée (canopée jusqu'en haut), repli sous
  l'élément, dans la terre. Les étiquettes qui touchent la chaussée (plateforme et son dévers, axe, caméra) et celle de la canopée gardent leur place.
  Autres modes, pour ajuster : « actuel » (placement d'origine), « degagement » (marge de 14 px, connecteurs droits plus longs), « rangee » (bande
  réservée en haut du cadre, hauteurs un peu réduites). Paramètres : `marge`, `margeCout`, `connecteurMin`, `pas`, `rangees`, `rangeCout`,
  `decalage`, `dessousCout`.

  **Pente du profil en long** : un calcul affiché en étiquette (« 3,1 % », « −1,4 % » : positif = montée dans le sens de la photo), la courbe restant
  celle du LiDAR (rien n'est lissé ni redessiné). Une seule valeur, ajustée par moindres carrés sur tout le profil affiché, et rien si elle est
  inférieure à 0,5 %. Si deux profils nets se dessinent (« cassure nette »), une étiquette par partie, au-dessus d'elle, et un petit trait
  vertical à leur limite. Cassure nette (`Profil.cassure`, constantes `CASSURE_*` provisoires) : le point de cassure est choisi au mieux (somme
  des carrés minimale) et toutes ces conditions sont remplies : chaque partie d'au moins 20 m et d'un quart du profil (donc pas de cassure sur
  moins de 40 m) ; écart de pente d'au moins 2 points ; écart RMS à deux droites au plus la moitié de celui d'une seule droite ; chaque partie
  bien droite (son RMS au plus le quart de la hauteur apportée par la cassure) ; écart de pente d'au moins 3 fois l'incertitude des deux pentes.
  La caméra n'est plus dessinée sur le profil en long (pas à l'échelle) ; le pointillé vertical du point 0 reste.

  La fenêtre du **profil en travers**, ouverte par le même bouton dès que le calcul est rendu, montre la coupe du terrain que ce calcul a lue (mesure LiDAR
  HD, ou RGE ALTI en secours), sur la distance de la réglette de part et d'autre du milieu de la chaussée (1 m au moins
  au-delà de chaque bord), là même où chute et dévers sont lus : travers de la photo en brun, les quatre autres en pointillés,
  plateforme entre les deux bords trouvés (et comment : rupture de pente, travers voisins ou largeur type ; un bord mesuré a un
  trait plein, un bord supposé, de largeur type ou d'après les travers voisins, des tirets longs et l'étiquette « bord supposé »), milieu du
  séparateur de chaussée sur une route à chaussées séparées (petite barre verticale ; la légende dit s'il a
  été trouvé dans le relief ou placé d'après la BD TOPO), flèche
  de la chute et droite rouge du talus (haut → pied ; une droite par partie quand il est en deux parties, chacune avec son étiquette) sur le travers où ils ont été mesurés,
  une clé de lecture d'une ou deux lignes sous le graphique (échantillon et mot pour chaque élément dessiné seulement : terrain, plateforme, bord mesuré ou supposé, chute, dévers, eau, herbe, végétation…, aussi dans le PNG et le PDF), valeurs au survol ou au toucher du graphique en travers (trait vertical, point sur le terrain de la photo et étiquette : distance à la caméra ou à l'axe, position par rapport au bord, hauteur par rapport à la plateforme ; une flèche de chute ou une droite de dévers proche du pointeur est mise en évidence avec son côté dans la légende ; rien de cela dans le PNG ni le PDF), hauteurs toujours à l'échelle des distances (ni exagération ni mention « Hauteurs ×N »), caméra dessinée à sa hauteur (réglage « Hauteur de caméra »). La case « Accotements » (cochée par défaut, retenue d'une
  session à l'autre, grisée sans bord affiché) montre ou masque les accotements : traits verts, noms, largeurs et flèches sur le graphique,
  ligne de légende, curseurs verts de la carte ; décochée, le cadre n'est plus élargi pour eux à l'ouverture, la hauteur du graphique
  ne change pas, et les largeurs recalées sont gardées et reviennent en recochant. Les commandes sous le graphique sont en quatre groupes : « Affichage » (« Accotements »,
  « Végétation », légende, loupe), « Nuage LiDAR » (« Analyse fine »), « Bords » (« Bords automatiques ») et « Enregistrer » (PNG, PDF, 2e page),
  et une croix en haut à droite ferme la fenêtre. Un bloc dépliable **« Options avancées »**, replié par défaut, regroupe une case par élément
  du graphique, toutes cochées par défaut et retenues d'une session à l'autre : « Coupes » (**coupes à ±5 m**, **coupes à ±10 m**),
  « Mesures » (chute, dévers de la plateforme, talus, largeur de la plateforme, pente en long, repère de cassure), « Terrain et objets » (cours d'eau,
  herbe, végétation, canopée, ponts, **terrain sous les ponts** (fond LiDAR sous le tablier du profil en long, grisée sans pont), peintures, séparateur, plateforme grise) et « Repères » (bords, caméra et point 0, carrefours et fins de route).
  **« Autoriser le profil sur les ponts »** (groupe « Coupes », **décochée par défaut**, retenue d'une session à l'autre) : près d'un pont (sur le
  pont, ou à 15 m au plus du tablier), le profil n'est calculé que si elle est cochée. Décochée, le bouton du profil reste actif mais la fenêtre
  s'ouvre SANS calcul (aucune lecture de terrain, pas de graphique) sur le message « Profil désactivé sur les ponts (relief LiDAR peut-être faux :
  dessous du pont ou abords). » et, dessous, la même case (même choix, les deux cases restent synchronisées) : la cocher lance aussitôt le calcul,
  avec l'attente habituelle, puis le graphique s'affiche. Cochée, le profil se calcule directement, la route de la coupe étant le pont lui-même (pas la voie
  franchie dessous), avec l'avertissement « ⚠ Pont : relief LiDAR peut-être faux (dessous du pont ou abords) » dans le coin du graphique, en tête de la
  légende, dans le PNG et le PDF (aucune autre option ne le masque). Décocher la case près d'un pont ramène au message. Hors pont, rien ne change ;
  la case n'est jamais grisée.
  **Photo sur un tablier relevé par le RTK** (pont dont le tablier est calculé à partir de l'altitude RTK des photos de la séquence, vu au profil en long) : le
  graphique dessine la plateforme **plate, à l'altitude du tablier** (le « 0 » des hauteurs), avec le terrain sous le pont dessous ; les bords sont posés
  à la largeur type de la route, en « bord supposé » (à recaler à la main sur la carte) ; les **chutes et dévers ne sont pas mesurés** (le relief lu est
  celui du fond, voir la hauteur de chute du pont) : la légende le dit, et l'avertissement devient « Sur le tablier : plateforme à l'altitude du tablier,
  relief dessous ». Pour qu'il ne flotte pas, il est dessiné comme un ouvrage : bloc de béton gris sous la chaussée (0,8 m d'épaisseur, débordant de 0,3 m de chaque côté), garde-corps de 1 m à chaque bord, vide franchi en remplissage plus clair jusqu'au terrain ; **épaisseur et garde-corps sont dessinés, non mesurés**. Tablier déduit du terrain (droite, pente) ou abords du pont : rien ne change.
  Décocher une **coupe** la retire du graphique ET du calcul : bords, plateforme, dévers, chute et talus sont refaits avec les seules
  coupes retenues (même attente au centre de la fenêtre que la réglette, le dernier choix gagne ; la coupe de la photo est toujours gardée, et
  le dévers reste calculé même avec elle seule) ; les bords recalés à la main restent tels quels, seules les valeurs qui en dépendent sont refaites. Décocher
  un autre élément le masque du graphique, de l'image PNG, du PDF et de la légende, sans rien recalculer : il n'est pas dessiné, les étiquettes
  restantes se replacent comme s'il n'existait pas. Une case est grisée quand elle n'a rien à faire sur ce profil (pas de cours d'eau, pas
  d'analyse fine pour l'herbe, la végétation, la canopée et les peintures, pas de pont…) ; la carte garde la trace de la coupe et des bords. « PNG » en fait une image
  avec son titre et sa légende ; « PDF » met le graphique et la légende (en petits caractères, sur deux
  colonnes) sur une page A4 paysage, en vectoriel, sous le lieu de la photo (route, PR, commune), et enregistre le fichier
  directement, sans boîte d'impression (boîte « Enregistrer sous » du navigateur, sinon téléchargement ; police Inter
  intégrée ; jsPDF et svg2pdf.js ne sont chargés qu'au premier clic, bouton grisé pendant la préparation ; textes sans liseré ; un QR code vers la photo Panoramax, de 19 mm de côté (comme celui des fiches) sur tous les profils, avec son adresse en lien cliquable à sa gauche, collé à la marge droite, posé au-dessus du filet du bas, sous la légende du profil en long (2e page ; le profil en long est centré dans la place au-dessus) ou, sans 2e page, sous celle du profil en travers (le graphique est réduit si la place manque) ; sans lui si la bibliothèque `qrcode-generator` ne se charge pas ; graduations du profil en long : marge droite élargie, « +50 m » entier) ; « Profil en long (2e page) » (choix retenu) y ajoute une page pour le profil en long ; la loupe agrandit le graphique (sans la légende) au mieux sur la
  grande zone (que la visionneuse ou la carte y soit, la fenêtre s'y met toujours) ; la légende est repliée à chaque ouverture, « Déplier la légende » l'affiche (le PNG et le PDF la gardent). Le fond du
  graphique descend à 1 m sous le point le plus bas du terrain si le haut du terrain (sans la caméra ni la végétation) reste alors dans
  la moitié basse du cadre, sinon à 0,3 m ; la place libre est en haut, pour la végétation. Le graphique et la
  légende donnent le **dévers de la plateforme** (LiDAR HD seulement), arrondi au point : un chiffre si elle penche d'un seul sens, sinon un
  par demi-chaussée, avec la pente moyenne pour un toit symétrique, ou « non déterminé » si les travers diffèrent trop. Sur une route à une
  chaussée, un toit reste difficile à reconnaître (voir `docs/CALCULS.md`, 8.7) : ce chiffre n'a pas été comparé à des mesures de terrain. Le bouton « Analyse fine » de la fenêtre n'est proposé que pour un profil calculé.


  **Recaler les bords** (groupe « Bords » de la fenêtre) : quand le bord trouvé est faux (talus, accotement, trottoir
  pris pour la chaussée), on le glisse sur la carte, sans mode à activer : tant que la fenêtre du profil est ouverte, un curseur par bord
  est posé sur la droite de coupe, à la place des points des bords : un trait cyan fin perpendiculaire à la droite, d'environ 28 px,
  cerné de clair pour rester lisible sur l'orthophoto, dans une zone de prise invisible (24 px de large, 44 px au toucher) sur toute
  sa longueur ; un clic ou un glissement à côté déplace la carte comme d'habitude. À l'ouverture de la fenêtre, la vue du dessus s'allume, pour voir les vrais bords sous la droite (sans elle, si la photo n'en a pas : le recalage marche quand même),
  avec « Bords gardés » cochée d'office si elle ne l'était pas (sinon la vue est coupée à 8 m de l'axe, et les accotements peuvent rester hors vue ; la case reste cochée à la fermeture),
  et la carte se recentre si les curseurs sont sous la fenêtre : le premier appui sur un curseur glisse aussitôt. Au survol d'un curseur, la molette le
  règle finement (1 cm par cran, 10 cm avec Maj ; vers le bas : à droite du profil, vers le haut : à gauche, quelle que soit
  l'orientation de la carte ; ailleurs, elle zoome la carte) et le calcul est refait une fois la molette arrêtée. On glisse un curseur **le long de la droite
  seulement** (le pointeur est projeté sur elle ; en biais, seul le déplacement le long de la droite compte) ; un repère en mètres
  suit le glissement (« bord droit : 3,42 m à droite de l'axe · largeur 6,84 m »). Pas d'aimant : le bord va, au centimètre, où on le
  lâche, dans le terrain lu, de son côté de l'axe (ou de la caméra) et à 0,10 m au moins de l'autre bord. Au lâcher, la plateforme et
  sa largeur, son dévers, la chute et le dévers du talus de chaque côté, les étiquettes et le graphique sont recalculés depuis ce
  bord, sur tous les travers, sans relire le terrain : la bande grise de la plateforme commence et finit exactement aux bords. Le bord
  recalé est tracé comme un bord mesuré, sans mention particulière. Il reste pour cette photo et cette coupe, même fenêtre fermée puis
  rouverte ; il est perdu avec la coupe (autre photo, autre position). « Bords automatiques » (grisé tant qu'aucun bord n'est recalé)
  remet les bords calculés, les accotements à 3 m **et** les talus calculés.

  **Accotements** : un repère de plus par côté, défini par sa **largeur depuis le bord de chaussée** du même côté, vers l'extérieur,
  3,00 m par défaut. Sur la carte, un curseur **vert et plus fin** que ceux des bords (même glissement le long de la droite, même
  molette, repère en mètres « accotement droit : 3,00 m depuis le bord de chaussée », 0,10 m au moins, dans le terrain lu) ; au
  lâcher, la largeur est gardée pour cette photo et cette coupe, comme les bords, sans relire le terrain. C'est la largeur qui est
  retenue, pas la position : si le bord est recalé ensuite (ou recalculé), l'accotement le suit en gardant sa largeur. Sur le
  graphique, un trait vert fin à sa position, nommé « accotement » en haut du cadre (rangée au-dessus des noms des bords), et une
  flèche double verte entre le trait du bord et le sien, avec l'écart (« 3,00 m »), écrit au milieu de la flèche, sur la ligne du nom quand le nom se pose vers l'extérieur ; s'il n'y a pas de place dehors, le nom est centré au-dessus de la flèche et l'écart dessous (en bande haute : « accotement 3,00 m » sur une ligne). L'accotement est un **repère dessiné et
  mesuré** : il ne change ni la plateforme, ni les chutes, ni les dévers (le profil n'a toujours que deux bords par côté de
  calcul). Les curseurs sont grisés pendant un recalcul ; « Bords automatiques » est actif dès qu'un bord, un accotement ou un talus est recalé.

  **Talus recalable** (ticket #93, b) : sur le graphique (pas sur la carte), la droite rouge du dévers d'un côté a **deux poignées**,
  des disques rouges à contour blanc à son **haut** et à son **pied**, posés sur le terrain du travers où le talus a été mesuré. Elles
  se glissent le long du terrain (le pointeur ne compte que dans le sens horizontal), ou se règlent à la molette ou aux flèches
  gauche et droite du clavier (1 cm, Maj 10 cm ; Tab pour passer de l'une à l'autre). Pendant le glissement, la droite est redessinée
  en pointillé avec la pente provisoire ; au lâcher (ou 300 ms après le dernier cran), le calcul relit **sans relire le terrain** la
  pente (hauteur divisée par distance, comme le calcul automatique), la hauteur et les altitudes entre ces deux points, sur le travers
  du talus. Le haut est entre le bord et le pied moins 0,10 m, le pied dans le terrain dessiné. Le talus recalé est **une seule
  droite** (plus de partage talus / paroi), nommé « talus N % (recalé) », et dit « recalé à la main » dans la liste ; la chute ne
  change pas. Haut et pied sont des distances **depuis le bord** : si le bord est recalé ensuite, ils le suivent. Les poignées sont
  grisées pendant un recalcul et ne figurent ni dans le PNG ni dans le PDF.

  **« Analyse fine »** (fenêtre du profil) : lit le nuage de points LiDAR HD de l'IGN (dalles COPC, à la volée,
  1 requête par seconde au plus : une vingtaine de secondes, 1 à 2 Mo ; morceaux gardés dans le cache des informations
  géographiques, relus sans attente) sur ±1 m le long de la route au travers
  de la photo. L'intensité du retour laser des points du sol distingue l'enrobé (sombre), les lignes blanches
  (bandes étroites très claires, 2 fois plus que leurs voisines au moins) et les surfaces non revêtues (herbe, gravillons, béton : larges et claires).
  Pas de bord de chaussée lu dans le nuage : les bords sont ceux du relief (l'option « Bord d'enrobé (expérimental) » a été retirée : bords d'enrobé et bordures souvent trop loin), à recaler à la main sur la carte si besoin. **Séparateur de chaussée** : la bande non revêtue entre les deux
  chaussées (glissières comprises, que le terrain seul ne voit pas), à 2 m au plus de celui du calcul, qu'elle
  remplace (« nuage LiDAR »). Les lignes blanches sont dessinées en petits carrés blancs ; une ligne à tirets absente du travers de la photo (vide entre deux tirets) est reprise si au moins 2 des 5 travers la voient. Le bouton est grisé
  pendant la lecture et une fois l'analyse faite pour ce profil. **Hachures vertes fines (3 px de haut)** : herbe au sol (classée « sol »
  par l'IGN) : bande non revêtue d'1 m au moins, en moyenne 3,5 fois plus claire que l'enrobé (le laser, en proche
  infrarouge, est très renvoyé par la végétation ; gravillons et béton : 2 à 3 fois), ou dont au moins 25 % des points (médiane des cases de 0,25 m) sont de la végétation (retours multiples, ou classe végétation près du sol : herbe haute). L'herbe rase d'un relevé d'hiver reste invisible au nuage : le LiDAR HD n'a pas de couleur. La case « Végétation » (cochée par défaut, choix retenu, grisée tant que l'analyse fine
  n'a pas été faite) montre ou masque le pointillé
  vert clair et la ligne verte. **Ligne verte** : hauteur maximale de la
  végétation (points classés herbe haute, arbustes et arbres par l'IGN), plus haut point à ±0,25 m près, coupée en
  haut du graphique (hauteurs à l'échelle : « canopée +18 m » si elle en sort, sa hauteur au-dessus de la plateforme) ; la légende dit, de chaque côté, où elle commence et sa hauteur au-dessus du sol (relevé LiDAR
  de 2021 à 2024 : fauchage, élagage ou repousse depuis). **Eau** : dès le calcul du profil en travers, cours d'eau de la BD
  TOPO croisés par le travers de la photo (triangle bleu nommé ; tronçons fictifs et souterrains écartés) et surfaces
  d'eau traversées (canal, plan d'eau : bande bleue posée sur le terrain, qui est sur l'eau au niveau de sa surface), sur 45 m de part et d'autre ; avec l'analyse
  fine, surface de l'eau lue dans le nuage (points classés eau par l'IGN, ligne bleue à leur altitude, au niveau du
  jour du relevé ; souvent absente : l'eau renvoie mal le laser). Pendant la lecture du nuage, une barre d'avancement
  (animée tant que le nombre de blocs à lire n'est pas connu, puis remplie bloc par bloc, pourcentage à côté). Essai : `tests/essai-nuage.html` (`#photos=<id>,…` : d'autres photos, sans contrôle de
  position ; un canal : 3b8811e4).
