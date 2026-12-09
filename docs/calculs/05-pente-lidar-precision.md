<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

## 9. « Profils » : pente en long

- **Ligne suivie** : la **trajectoire de la caméra** (photos de la même séquence, de rangs qui
  se suivent, un trou d'une photo admis), orientée dans le sens de la photo. C'est là où le
  véhicule a roulé, virage à un carrefour compris. À défaut, l'axe BD TOPO prolongé (§ 8.1) : à
  un nœud, le tronçon qui continue le plus dans l'alignement (60° au plus), à la même distance
  de l'axe que l'origine, car l'axe peut s'écarter de la voie de quelques mètres.
- **Lecture** : MNT tous les **2 m** sur **±50 m**. Le 0 est le sol sous la caméra.
- **Fin de la route** : là où aucun tronçon de la même route ne continue, le profil s'arrête
  (« fin de la D16 »), même si la caméra a continué sur une autre route. Les pentes ne portent
  que sur la partie gardée.
- **Carrefours** : « carrefour avec D18 » là où une voie **carrossable** et **nommée** (numéro ou nom) se raccorde
  à la route, placé le long de la route (nom au-dessus du graphique, relié par un trait pointillé). Deux raccordements de la même voie à moins de 30 m
  (îlot séparateur) font un seul carrefour, au milieu. Les voies sans numéro ni nom ne sont pas
  mentionnées, ni, d'après la BD TOPO, les routes empierrées, chemins, sentiers, pistes cyclables et
  escaliers, les voies privées ou réservées aux ayants droit. La BD TOPO ne distingue pas les voies
  communales : le tri se fait sur la nature et l'accès, et sur le nom pour les chemins classés « Route à 1 chaussée »
  (« CHE DU HAMEAU ») : un nom en « CHE » sans numéro n'est pas mentionné, même s'il est revêtu.
- **Carrefour près de la photo** : un carrefour (même définition) à **12 m** au plus de la photo le long de la route
  est aussi signalé en tête des résultats des bords (« Carrefour avec … : bords peu sûrs ») : les travers vont jusqu'à
  ±10 m et la voie qui arrive a quelques mètres de large ; la chaussée s'y élargit, le bord n'y est pas continu, et ni
  le relief ni l'analyse fine n'y ont de bonne réponse (D16 d946f2cf-cddc-4476-a414-35aee429c05a, 20/11/2026).
- **Ponts de la BD TOPO** : le MNT n'a pas les ponts, il donne le fond franchi (eau, vallon). Les tronçons en pont de la même
  route (chaînés par `_chained`, jusqu'à 60 m de plus de chaque côté) qui se touchent (à 2 m près) ne font qu'un pont ; seules
  ses **extrémités** comptent, quelle que soit sa longueur (144 m pour le pont A, plus long que la fenêtre de ±50 m). Le **tablier** qui
  remplace le fond, de 3 m avant le bout à 3 m après l'autre (marge `BRIDGE_MARGIN`, hors des murs des culées), vient de, dans cet ordre
  (`App._deck`) :
  1. **l'altitude RTK des photos** de la séquence situées sur le pont (2 au moins, à 8 m de l'axe au plus) : altitude NGF de la
     photo (`host.ngf_altitude`, EXIF) moins l'**écart RTK − sol de la séquence** (`quality["height"]`, celui qu'utilisent déjà la
     hauteur de caméra et `rtk_height` : la médiane de NGF − sol LiDAR des photos vérifiées hors du pont, pas de deuxième lecture) ;
     ces altitudes, jointes de l'une à l'autre, se raccordent au terrain lu à 3 m hors de chaque bout. Photos lues avec la
     trajectoire de la caméra (`_track_line`), sans autre requête. Sans position vérifiée (écart RTK − sol inconnu), ce n'est pas possible ;
  2. **une droite entre le terrain juste hors de chaque bout** (3 m de marge), quelle que soit la longueur du pont ; le terrain
     des bouts hors de la fenêtre est lu à part (`_bridge_reads`, une lecture de plus à la suite du profil en long) ;
  3. **la pente de l'approche** (moindres carrés sur les 20 m avant le bout lisible) prolongée sur le pont, quand un bout est
     illisible, au lieu de couper le profil.
  Le profil en long, la pente moyenne, la plus forte pente sur 10 m et la cassure sont ceux du **profil corrigé**, donc du tablier :
  les murs des culées et un petit pont voisin n'y laissent aucune fausse pente. Sur un pont de 144 m (D905, étude du 28/11/2026),
  l'ancienne méthode (cordes de 40 m) laissait des rampes artificielles de 30 à 40 m, un milieu au niveau de l'eau et des pentes fausses
  (+1 % au lieu de −1 % au milieu, −6,5 % au lieu de +3 % à la culée ouest) ; le tablier par les photos RTK s'écarte de 0,3 m au plus du
  tablier de l'étude (arc de 187,5 m aux culées à 188,95 m à la clé), la droite (repli 2) d'environ 1,5 m à la clé.
  Le **fond LiDAR brut** est renvoyé à côté (`ouvrages[].relief`, de 3 m avant à 3 m après le pont) et dessiné sous le tablier, avec son nom
  (`ouvrages[].fond`) : « surface de l'eau (LiDAR) » si un cours d'eau ou une surface d'eau de la BD TOPO (hors souterrains et tronçons
  fictifs) croise la route entre les bouts, « terrain naturel (LiDAR) » sinon, « fond (LiDAR) » tant que la BD TOPO n'est pas lue (`App._bottom_under`,
  lu à part comme l'eau du travers). `ouvrages[].tablier` dit d'où vient le tablier (« rtk », « droite », « pente »).
- **Creux sans pont BD TOPO** (secours, `App._bridged`) : au-dessus de chaque point, on cherche la
  **corde** la plus haute tendue entre deux points du terrain distants de **40 m** au plus. Là où
  elle passe à plus de **0,1 m** au-dessus du terrain, il y a un creux. Sa corde est celle qui
  passe au-dessus du point le plus profond, resserrée tant que le point suivant est encore sur
  elle (à 0,1 m près) : ses appuis sont les culées, en haut des parois. Le creux n'est comblé (la
  corde remplace le terrain, en tirets) que s'il contient une **plongée de plus de 20 %** d'un point au suivant,
  alors qu'une route ne dépasse pas 15 % (« creux du terrain (pont ?) »). Un vallon que la route suit
  elle-même n'est ni l'un ni l'autre : il reste tel quel. Une plongée de plus de 20 % qui reste
  (creux de plus de 40 m) est comblée du bord jusqu'au retour au niveau de la route. Un creux
  ouvert au bout du profil (pas d'autre bord) y est coupé. Un pont de la BD TOPO dont aucun bout n'est lisible y passe aussi.
- **Tunnels** de la route (BD TOPO) : le MNT y donne le dessus, remplacé par la droite d'une tête
  à l'autre. Un tunnel au bout du profil n'a qu'une tête : rien n'est dessiné dessus.
- **Pentes** : pente moyenne par les moindres carrés (montée ou descente dans le sens de la
  photo), affichée en étiquette seule. Deux pentes (une par partie) si une **cassure nette** se dessine : parties d'au moins 20 m
  et d'un quart du profil, écart de pente d'au moins 2 points, écart RMS à deux droites au plus la moitié de celui d'une seule, chaque
  partie bien droite (RMS au plus le quart de la hauteur apportée par la cassure), écart de pente d'au moins 3 fois son incertitude
  (`Profil.cassure`, seuils provisoires). La pente la plus forte sur 10 m reste calculée, plus affichée.

## 10. Analyse fine : nuage LiDAR HD

Elle se lance à la demande (bouton « Analyse fine » du profil) et lit le **nuage de points LiDAR
HD** de l'IGN (dalles COPC, trouvées par le WFS des métadonnées). Les blocs utiles sont lus à la
volée, une requête par seconde au plus : une vingtaine de secondes, 1 à 2 Mo. Les points sont
gardés sur ±1 m le long de la route autour du travers de la photo, ±32 m en travers, en cases de
0,25 m.

L'**intensité** du retour laser des points classés sol (classe 2) distingue les surfaces. Le
laser est en proche infrarouge :

- **enrobé** : sombre, sous 1,6 fois l'intensité sous l'origine ;
- **ligne blanche** : bande étroite (0,75 m au plus) au moins 3 fois plus claire que l'enrobé et
  2 fois plus claire que ses cases voisines ;
- **surface non revêtue** (herbe, gravillons, béton) : bande d'au moins 1 m plus claire que
  l'enrobé ;
- **herbe au sol** : bande non revêtue en moyenne **3,5 fois** plus claire que l'enrobé. La
  végétation renvoie beaucoup l'infrarouge, les gravillons et le béton 2 à 3 fois seulement ;
  second critère, pour l'herbe qui a de la hauteur : bande non revêtue d'au moins 1 m dont la part
  médiane de points de végétation par case de 0,25 m atteint **25 %** (cases d'au moins 8 points). Un
  point est « de végétation » s'il a plusieurs retours (NumberOfReturns > 1) ou s'il est classé 3, 4 ou 5
  à 0,5 m au plus au-dessus du sol de la case. Relevés du 20/11/2026 : 0 % sur l'enrobé, 29 à 78 % sur
  l'herbe de D119E (droit dès +2,75 m) et de D33 (dès +4,25 m). Les deux règles donnent la même bande.
  L'herbe rase d'un relevé d'hiver (0,6 à 1,9 fois l'enrobé, sans retours multiples) reste invisible au
  nuage : le LiDAR HD n'a pas de couleur.

**Bords recalés** (`App.use_manual_edges`, curseurs de la carte, voir `docs/GUIDE.md`) : le bord d'un côté imposé par l'utilisateur
(m depuis l'origine de la coupe, au centimètre) prime sur le relief. Une seule méthode de calcul : il passe par
le même chemin que le bord du relief (`_edge_reads` ramène l'indice du bord à l'échantillon le plus proche, `_edge_falls` écrit le bord imposé,
puis `platform_slope`, la chute et le dévers du talus se relisent depuis lui), sans relire le terrain. Chaque travers porte `manuel` et le
profil la liste des côtés recalés . Les deux bords sont à `MANUAL_GAP` = 0,10 m l'un de l'autre au moins
(`ValueError` sinon). Les bords sont rangés sous le repère du profil : perdus avec la coupe, gardés pour la même photo et la même coupe.
Test : `BordsMain` de `tests/test_calculs_bords.py`. Au dessin, la bande de la plateforme va exactement du bord gauche au bord droit du résultat
(terrain interpolé aux deux bouts) ; le bord recalé est tracé comme un bord mesuré.

Ce que l'analyse en tire :

- **Lignes blanches à tirets** : le travers de la photo (±1 m le long de la route, soit 2 m) peut
  tomber entre deux tirets (f478a847 : tirets tous les 6,5 m environ, 4 m de vide à la photo). Une ligne
  absente de ce travers est reprise si elle se voit sur au moins 2 des 5 travers de −4 à +4 m, à
  0,5 m près d'un travers à l'autre, et seulement sur la chaussée (hors séparateur), à sa position au
  travers le plus proche de la photo. Elle ne sert qu'au dessin. Limite : une ligne à tirets très espacés (10 m de vide) peut encore échapper.
- **Séparateur** : la bande non revêtue entre les deux chaussées (0,5 à 12 m, glissières
  comprises, que le MNT ne voit pas), son milieu à 2 m au plus de celui du § 8.3, qu'elle
  remplace.
- **Végétation haute** : plus haut point des classes 3 à 5 (herbe haute, arbustes, arbres) à
  ±0,25 m près. La ligne est lissée sur ±1 m. La légende dit où elle commence de chaque côté, et
  sa hauteur au-dessus du sol au moment du relevé LiDAR (2021 à 2024 : fauchage, élagage ou
  repousse depuis). Si elle sort du cadre : « canopée +18 m », plus haut point
  de la ligne de ce côté au-dessus de la plateforme.
- **Eau** : points de la classe 9, à leur altitude (niveau du jour du relevé). Souvent absents,
  car l'eau renvoie mal le laser.

Précision : celle du nuage (±0,1 m en altitude) et des cases (0,25 m en travers). Le bord de chaussée n'est plus lu dans le nuage
(option « Bord d'enrobé (expérimental) » retirée : bords d'enrobé et bordures trouvés souvent trop loin, accotements et trottoirs
en enrobé comptés dans la chaussée) ; les bords sont ceux du relief (§ 8.2), recalables à la main sur la carte.

## 11. Accélération latérale et vitesse max ARP (fonction retirée)

*Fonction retirée le 03/12/2026 avec la vidéo du parcours (#44) ; méthode conservée pour référence, plus aucun code dans l'application.*
Elle donnait, image par image d'une vidéo, l'accélération latérale ressentie (en mG) et la vitesse maximale « verte » au sens de
l'ARP (*Aménagement des Routes Principales*, guide technique du SETRA, août 1994, chapitre 3, § 3.1 a et d).

- **Courbure** : trajectoire = positions GPS des photos en ligne brisée, abscisse curviligne `x` ; cap lissé `course(x)` = direction de
  la corde de `x − 15 m` à `x + 15 m` ; κ = |cap(x + 5 m) − cap(x − 5 m)| / 10 m (1/R), signe = sens du virage. Le lissage sous-estime
  les virages de moins de 30 m de rayon ; en RTK (±2 cm), la courbure d'un virage de 200 m est juste à 4 % près.
- **Dévers** : MNT LiDAR HD (jamais le RGE ALTI : 7,7° d'écart quadratique sur le dévers, ticket #29), 15 points autour de la caméra
  (−1,5 à +1,5 m en travers, −1,5, 0, +1,5 m le long du cap lissé), plan des moindres carrés, `pente = Σ c·z / Σ c²`, positive si la
  droite est plus basse ; vers l'intérieur du virage : tel quel à droite, opposé à gauche. Faux sur un pont (terrain sous le tablier).
- **Accélération** `a = v² · κ`, en mG : `1000 · a / 9,81` ; ressentie : `|a / g − d|`, `d` = dévers vers l'intérieur (0 sans dévers lu).
  Exemple à 90 km/h : virage de 200 m, 319 mG ; déversé à 5 %, 269 mG ressentis.
- **Classement ARP** : frottement transversal mobilisé `f = V² / (127 · R) − d` (127 = 3,6² × 9,81), comparé à celui du rayon non
  déversé (`d = −0,025` : 0,072 à 60 km/h, 0,081 à 80, 0,086 à 100) et du rayon minimal (`d = 0,07` : 0,166, 0,140, 0,115) ; seuils
  interpolés entre 60 et 100 km/h, constants au-delà. Vert : `f` sous le premier ; jaune : entre les deux ; rouge : au-dessus du second.
  Rayons de l'ARP : minimal 120 / 240 / 425 m (R 60 / T 80 et R 80 / T 100), au dévers minimal 450 / 650 / 900 m, non déversé
  600 / 900 / 1 300 m.
- **Vitesse max ARP** : la plus haute vitesse entière (km/h) pour laquelle l'image serait verte. Exemple : virage de 200 m, vert
  jusqu'à 42 km/h sans dévers, 60 km/h à 7 % ; ce n'est pas une vitesse limite, mais une vitesse de confort.

## 12. Récapitulatif de la précision

| Calcul | Ordre de grandeur | Ce qui la limite |
|---|---|---|
| Point triangulé (RTK, croisement de 54°) | ±0,17 m | croisement, cap, GPS |
| Hauteur | ±0,1 m | inclinaison, position du pied |
| Objet sur une seule photo, à 6 m | ±0,2 à 0,8 m | inclinaison, sol supposé plat |
| Objet placé sur la carte | ±1 m | orthophoto |
| Chute (pont, bords de route) | ±0,1 m LiDAR HD, ±0,4 m RGE ALTI | MNT ; sur un pont, nuage LiDAR HD, sinon altitude RTK |
| Dévers | pas des points (0,5 m près du bord, 0,6 m à 10 m, 1,9 m à 30 m) | talus court, MNT interpolé sous arbres et murs |
| Pente en long | MNT ±0,1 m sur 100 m | tablier des ponts interpolé en droite, creux sans pont BD TOPO ni plongée de 20 % non comblés, ponts de plus de 40 m en pente douce |
| Bord, séparateur (nuage) | 0,25 m | cases du nuage, marquage effacé |
| Accélération latérale (fonction retirée, § 11) | courbure à 4 % près en RTK sur un virage de 200 m ; dévers ±2 % au plus (MNT ±0,08 m par point, 15 points sur 3 m ; moins si ses erreurs sont liées) | lissage sur 30 m (virages de moins de 30 m sous-estimés), GPS hors RTK, ponts |

Avec un GPS grand public (±4 m), le point de référence est à plusieurs mètres près, et une
hauteur à ±2 à 3 m. Les essais et leurs valeurs attendues sont dans le guide (docs/GUIDE.md, « Précision »).

