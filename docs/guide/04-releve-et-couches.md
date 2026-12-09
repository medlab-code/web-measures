<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

- **Mesure libre par triangulation** : retirée le 20/11/2026 (remplacée par la mesure sur la carte :
  longueur et surface, voir « Mesure sur la carte »).
- **Relevé d'objets (couche SIG)** (bouton épingle de la visionneuse, qui entre en mesure en mode relevé ; un second appui l'arrête) : viser chaque objet (un arbre d'un alignement, par exemple)
  depuis au moins deux photos, puis « Valider le point triangulé » ; après une seule visée,
  « Garder sur cette seule photo » propose de le poser là où la visée touche le sol, avec sa
  précision (sol supposé plat, plus imprécise que la triangulation : sinon, viser depuis une autre
  photo). « 📍 Placer sur la carte », puis un clic sur la mini-carte, pose un objet sans le viser
  (`nb_visees` 0, ±1 m : précision des orthophotos IGN ; projeté au sol dans les photos). Au premier
  objet, on définit les champs du relevé (nom, type : texte, nombre, date,
  oui/non, liste de valeurs) ; ils reviennent pour chaque objet suivant (✎ dans les résultats pour
  les modifier), avec un commentaire, et d'autres peuvent s'y ajouter en cours de route (vides pour
  les objets déjà relevés) ; un champ texte propose dans une liste les valeurs déjà
  saisies sur les autres objets. Voie, PR et commune de l'objet s'ajoutent d'eux-mêmes.
  **Modèles de champs** : au premier objet, la liste « Modèle » remplit les champs d'un modèle
  enregistré (modifiables ensuite) ; des champs nouveaux (aucun modèle identique) peuvent être
  gardés comme modèle d'une case à cocher, à l'enregistrement de l'objet. Dans l'onglet Couche, le
  bouton ▤ enregistre les colonnes de la couche comme modèle (sans celles que remplit
  l'application, ni la position, ni les colonnes techniques d'un KML converti, casse ignorée ; type
  d'après les valeurs : nombre, oui/non, date AAAA-MM-JJ, liste s'il y a 12 valeurs de 40 caractères
  au plus, chacune deux fois en moyenne, sinon texte). Les modèles restent dans le
  navigateur ; « Exporter » et « Importer » les échangent par un fichier JSON avec un autre poste
  (un modèle importé remplace celui de même nom).
  Le relevé terminé, « Envoyer dans Couche » l'affiche dans l'onglet Couche
  (couleurs et étiquettes selon ses champs, recalage, export GeoJSON ou CSV : colonnes `id`, champs,
  `voie`, `pr`, `commune`, `commentaire`, puis le reste, dont `z_ngf`) ; une couche déjà chargée
  peut être enregistrée avant d'être remplacée. Le relevé reste dans le navigateur d'une séance à
  l'autre jusqu'à « Vider » ; « Tout effacer » (corbeille, en haut de la visionneuse) ne le retire que depuis ce mode ; hors de ce mode, s'il n'y a rien d'autre à effacer, il est grisé. Il efface aussi l'objet vertical du calage en cours (clics non validés), pas les calages déjà validés.
  Chaque objet se voit sur toutes les photos à 100 m au plus : là où il a été visé, sinon à son
  altitude (photos RTK : `z_ngf`, exportée), et projeté au sol seulement sans elle.

Repères visuels :

| | Visées (triangulation) | Prise de mesure | Calage |
|---|---|---|---|
| Liseré de la visionneuse (la navigation y est désactivée : message « Navigation désactivée dans la visionneuse pendant une mesure » ; aussi pendant la largeur ↔) | jaune | jaune | jaune |
| Liseré de la carte ou de la vue du dessus, pendant une longueur ou une surface (sans message : la carte se déplace et se zoome toujours) | — | jaune | — |
| Pastille animée, dans l'en-tête de la fiche « Action en cours » (onglet Informations) | « Triangulation en cours » | « Mesure en cours » | — |
| Bouton qui a lancé la mesure (↕, relevé, calage, ↔, longueur ou surface) | halo jaune qui pulse tant que la mesure est active | idem | idem |
| Cercle du pointeur | bleu | jaune (vert si l'inclinaison est calée) | orange |
| Croix | bleues | jaunes | — |

Points, traits et étiquettes restent visibles sur toutes les photos (là où ils ont été
cliqués, ou projetés au sol sur les autres photos). Dans la photo, la verticale d'une hauteur
est en tirets verts ; sur la carte, les
visées de triangulation sont en tirets rouges.

**Effacer** (bouton ↶ en haut de la visionneuse, à droite des outils de mesure, ou **Ctrl+Z**, aussi dans la carte détachée) : annule le dernier geste
(**Refaire**, bouton ↷, Ctrl+Y ou Ctrl+Maj+Z le rétablit, si rien n'a été fait depuis). La
dernière visée seule (les autres restent),
le dernier clic de l'objet vertical du calage, la sélection ou la mesure en cours ; sans rien en
cours, le dernier point posé (sommet, puis le point de référence ; en relevé d'objets,
le dernier point gardé). Quand la photo affichée est à plus de 100 m des mesures, la page propose
de tout effacer pour repartir de zéro. Échap annule le tracé d'une droite sur la carte.

**Fiche PDF** : bouton « 📄 Fiche » d'un point de référence dans les résultats, puis le choix de la
photo : « Cadrage automatique » (ci-dessous) ou « Vue actuelle » (la visionneuse telle qu'affichée,
sans changer de photo : la fenêtre se ferme, on recadre la vue et la mini-carte sous les cadres jaunes de
la photo et de la carte de la fiche, tracés dès l'ouverture de la fenêtre, puis « Valider le cadrage » ; la
mini-carte est alors reprise telle que recadrée), et un titre libre (« point de référence A » par défaut, après
« Fiche de mesure — »). Le PDF est fabriqué dans la page (jsPDF, `src/fiche-pdf.js`, police Inter intégrée ; la boîte
« Enregistrer sous » est demandée au clic du choix, nom `Fiche_<commune>_<route>_<PR>_<JJ-MM-AAAA>.pdf`, `Fiche-objet-<nom>_…` pour un objet ;
sans cette boîte, téléchargement) : plus de fenêtre ni de boîte d'impression. Pendant la préparation, l'animation d'attente est
montrée au centre de la visionneuse (icône de document, ondes, sans titre : l'étape en cours en ligne principale, « Ouverture de la photo », « Cadrage sur la mesure », « Mini-carte », « Mise en page » ; fiches de plusieurs objets : « Photos des objets », « Objet … (n / N) : … », « Fiche n sur N terminée » ; pas de pourcentage), et les boutons de fiche sont grisés. Fermer la boîte « Enregistrer sous » renonce sans
message ; bibliothèques non chargées (réseau) : « Fiche impossible : bibliothèques du PDF non chargées (réseau ?) ». Une page A4
(plusieurs si le tableau ou la méthode ne tiennent pas : leur fin passe sur la page suivante, sous le même
en-tête marqué « (suite) » et avec les mêmes en-têtes de colonnes, jamais une ligne seule d'un côté de la coupure).
La page contient la photo d'où la plus grande mesure du point a été prise, cadrée
sur ses deux bouts (une hauteur sur 75 % de la hauteur de l'image ; une largeur avec 10 % de
marge, puis dézoomée de deux crans de molette), l'image recentrée sur
la mesure, avec ses repères ; la localisation (sur un pont, son nom et ce qu'il franchit après la
commune) ; le tableau du point et de ses mesures, avec les
commentaires ; la méthode et la précision, en lignes courtes (position de la photo,
puis par mesure ce qui n'est pas dans le tableau : distance et caméra, ou axe et angle de visée,
sans répéter ce qui est déjà dit, ni le nom de la mesure) ; la mini-carte centrée sur le point, les mesures et la photo, au zoom choisi dans la page
(même échelle qu'à l'écran), avec le cône de vue et le nom du fond de carte et de son producteur ; l'identifiant de la photo,
son attribution et son lien Panoramax, aussi en QR code (vectoriel ; sans lui si la bibliothèque `qrcode-generator` ne se charge pas). La mini-carte manque si elle est repliée.

**Cadastre** (réglage « Cadastre sur la carte », Réglages › Affichage, décoché par défaut ; ticket #36) : parcelles
du Parcellaire Express (IGN) sur la mini-carte dès le zoom 16, chaque parcelle numérotée teintée d'orange clair (le domaine public,
voirie et cours d'eau, n'a pas de parcelle : il reste sans teinte), bornes de limite de propriété et étiquette de chaque parcelle (section au-dessus du numéro, « B » pour la
section 0B) dès le zoom 17, en tuiles vectorielles de l'IGN (nettes à tout zoom) ; plan numérisé : limites indicatives. La parcelle que regarde la photo est allumée en vert (contour et
fond) : la première que coupe la ligne de cap en partant de la caméra, à 50 m au plus (parcelles lues autour de la caméra au
WFS du cadastre : son étiquette reste dans la visionneuse quel que soit le zoom de la mini-carte) ; elle suit la vue quand on la
tourne, rien n'est allumé en vert dans l'axe d'une rue (domaine public) ni avec la vue du dessus (pas de ligne de cap). La
parcelle où se tient la caméra (cour, chemin privé), s'il y en a une, est allumée en jaune, et jamais en vert. Dans la
visionneuse, la section et le numéro de la parcelle verte s'affichent comme sur la mini-carte (section au-dessus du numéro, en violet), centrés à 1,50 m du sol au milieu
de la partie de la parcelle vue directement : milieu du segment qui joint ses limites gauche et droite, là où la visée
cesse de la rencontrer en premier (parcelle voisine, domaine public, ou rien à moins de 50 m) ; sol lu sur le LiDAR HD (MNT à 50 cm du
service d'altimétrie de l'IGN, RGE ALTI s'il manque ; pas le nuage de points) sous ce point et sous la caméra, calage de
la photo compris ; de niveau avec celui de la caméra le temps de la lecture. L'étiquette reste à ce point tant que la
vue balaie la même parcelle. Une croix fine et transparente marque le centre de la vue (la ligne de cap) tant que le
cadastre est coché, pour viser les parcelles. Réglage « Parcelle visée dans la visionneuse » (coché par défaut, grisé sans
le cadastre) : décoché, ni étiquette ni croix dans la visionneuse, le cadastre reste sur la carte. Limites indicatives. Pas de projection dans la photo : un
essai l'a montrée trop imprécise au pied des façades (plan, sol interpolé sous les bâtiments, inclinaison de la photo).

**Couche importée** (onglet « Couche » du panneau : bouton « Importer un fichier… », ou fichier glissé sur
l'onglet) : un fichier GeoJSON, Shapefile (en .zip, ou le
.shp choisi avec son .dbf et son .prj ; reprojeté d'après le .prj) ou GeoPackage (table au choix s'il
en a plusieurs) ou CSV (tableur : séparateur « ; », tabulation ou « , », virgule décimale acceptée, UTF-8 ou Windows-1252
d'Excel ; position en colonnes X et Y, lon et lat, longitude et latitude…, reconnues par leur nom, ou en WKT dans une
colonne `wkt` comme dans l'export CSV ; nombres reconnus sauf les codes commençant par 0 ; lignes sans position
écartées), en WGS 84 ou en Lambert 93 (converti, reconnu d'après les valeurs pour un CSV), dessiné sur la mini-carte et dans la photo, à l'altitude du fichier (z, en NGF) ou posé
sur le sol LiDAR HD, lu sous la caméra et sous les objets (lignes redécoupées tous les 5 m pour
suivre le terrain ; à plat à la hauteur de caméra en attendant, ou sans LiDAR) : points en pastilles, lignes et contours des polygones en traits, pour les objets à moins
de 100 m de la photo. Couleur selon une colonne : une couleur par valeur (palette Set1 de ColorBrewer
sans son gris, prolongée de huit couleurs : seize valeurs, les plus fréquentes, puis par ordre alphabétique, les autres et les vides en gris), ou, pour une
colonne numérique d'au moins 11 valeurs, dégradé entre les couleurs du minimum et du maximum choisies
dans la légende (chaque objet prend leur mélange pondéré par sa valeur), étiquette d'une colonne dans la photo, précédée de son intitulé si la case est cochée (« essence : tilleul ») et suivie d'un texte fixe au choix (unité : « 12 cm »), plus une 2e étiquette d'une autre colonne, aux mêmes réglages, sur une 2e ligne, étiquette de la mini-carte (à partir du zoom 16) d'une autre colonne au choix, « id » par défaut (sans tenir compte de la casse), sinon la première, légende (un clic sur une pastille : palette ; « Couleurs par défaut »).
Étiquettes en texte seul, de la couleur de l'objet éclaircie de moitié, liseré noir, jamais recouvertes
par une pastille, placées de l'objet le plus proche de la photo au plus lointain : remontées en cas
de chevauchement, masquées s'il faudrait les remonter de plus d'une fois et demie leur hauteur. Sa fiche, en tête de l'onglet, donne le nombre d'objets, le système de
coordonnées et le nombre d'objets recalés ; son œil masque la couche sans la retirer, ses icônes l'exportent,
la remplacent par un autre fichier ou la retirent. Le dégradé se règle par les pastilles aux deux bouts de sa
barre. Un œil sur chaque valeur de la légende masque ses objets sur la carte et dans la photo (gardé avec
la couche, par colonne ; l'export garde tous les objets). Une couche à la fois, gardée avec ses réglages dans le
navigateur d'une session à l'autre (IndexedDB, jusqu'à des centaines de Mo ; sans place, un message le dit) ; « Retirer »
l'efface. **Enregistrer** (disquette, grisée tant que rien n'a changé) : les recalages sont réécrits dans le
fichier GeoJSON importé (Chrome, Edge : fichier choisi par « Importer » ou glissé, retrouvé à l'ouverture suivante, en
WGS 84), sans rien demander s'il n'a pas changé depuis l'import ou le dernier enregistrement (sinon : écraser,
enregistrer sous, ou annuler ; effacé ou déplacé : « Enregistrer sous » aussitôt ; le navigateur demande l'autorisation d'écrire une fois par séance) ; sinon (Firefox, Shapefile, GeoPackage, relevé envoyé), « Enregistrer sous » en GeoJSON, puis ce fichier-là.
**Fiche PDF d'un objet** (hors mesure) : clic droit sur sa pastille ou son étiquette dans la
photo (photo cadrée sur l'objet ou vue actuelle, tableau de ses attributs, mini-carte) ; les données
affichées et leur ordre (flèches ou glissé-déposé) se choisissent dans la fenêtre de la fiche et restent pour les objets suivants de la
couche, et le texte ajouté après la valeur de l'étiquette y est repris. **Fiches PDF de tous les objets** : bouton
« Fiches PDF des N objets » de la couche, un seul PDF (un seul « Enregistrer sous », nom `Fiches_<couche>_<N>-objets_<JJ-MM-AAAA>.pdf`), une page par objet (et ses suites). Toutes les photos sont prises dans une même
séquence Panoramax, chaque objet sur la plus proche de cette séquence. « Cadrage automatique » : séquence de la photo du
1er objet. « Cadrage type » : la photo du 1er objet s'ouvre ; zoom, hauteur de vue et photo (tant de photos avant ou
après dans la séquence, par les flèches de la visionneuse) s'y règlent, puis sont repris pour chaque objet, le cap
tourné vers lui avec le même décalage de cap qu'au réglage ; l'image de chaque fiche est exactement le contenu du cadre tracé dans la visionneuse (au milieu de la visionneuse, au format de la photo de la fiche), l'objet n'y est pas recentré. La mini-carte de chaque fiche reprend de même le cadre « Fiche » tracé sur la carte : même zoom, même orientation, et l'objet y est à la place qu'occupait l'objet de référence dans le cadre validé (le cadre « avance » avec chaque objet). Un objet sans photo trouvée est sauté et signalé. **Recalage dans la photo** (hors mesure) : clic sur la pastille ou l'étiquette d'un objet,
puis clic à sa place vue dans la photo, qui le pose et finit le recalage (le clic suivant ne le bouge plus) ; pour
l'ajuster, clic sur l'objet, molette de la souris (0,05° par cran, partout sur la page ; Maj + molette pour le sens horizontal), Entrée pour finir ; un second clic sur l'objet choisi le désélectionne ; Suppr pour le remettre à sa place calculée ; décalage propre à cette photo, la carte n'est pas modifiée. Gardé
avec la couche ; « Exporter » écrit un GeoJSON (WGS 84) où chaque objet porte ses
recalages (membre `recalages` du Feature, hors attributs, ignoré par les SIG : décalage, position et
séquence de la photo) : importé sur un autre poste, les objets y reviennent à leur place. À l'import,
ou en ouvrant une photo à moins de 30 m d'une photo recalée d'une autre séquence (même voie, autre
sens ou autre passage) sans recalage sur la sienne, une fenêtre propose d'aller sur la photo recalée
(une fois par séquence refusée).

**Filtre par attribut** (onglet Couche, sous « Fiches PDF ») : une colonne, une condition (=, ≠, <, >, vide, non
vide) et une valeur ; les objets hors filtre ne sont plus ni sur la carte, ni dans la photo, ni dans le tableau du
parcours (◀ / ▶ compris), ni cochés pour les fiches PDF de tous les objets. Nombres comparés en nombres (virgule
acceptée), textes sans tenir compte des majuscules ; « ≠ » garde les objets sans valeur (« verif ≠ vérifié » : ceux
pas encore vus). Nombre d'objets gardés affiché dessous ; filtre gardé avec la couche, « Effacer » le retire.
L'export garde tous les objets.

**Parcours des objets** (rubrique repliable de l'onglet Couche) : tableau des objets (nom, colonne de l'étiquette,
statut), trié par un clic sur un intitulé et filtré par la recherche (identifiant ou n'importe quel attribut). Un clic
sur une ligne, ou ◀ / ▶ dans l'ordre du tableau, ouvre la photo de l'objet (celle de son recalage, sinon la plus
proche) tournée vers lui. Son statut (« vérifié », « à revoir », « absent » : arbre abattu, panneau déposé…) et un commentaire s'écrivent dans les colonnes `verif`
et `verif_note`, ajoutées à la couche au premier statut : gardées avec elle, enregistrées et exportées comme ses autres
colonnes, et proposées pour la couleur ou l'étiquette. **Modification de la couche**, dans la même rubrique : les attributs de l'objet
choisi (ligne du tableau, ou clic sur l'objet dans la photo) se modifient sous son statut (vide : sans valeur ; nombre
si la colonne en a déjà, virgule acceptée ; texte : les valeurs des autres objets sont proposées en liste, une valeur
nouvelle peut être tapée ; nombre : rien de proposé ; colonne oui / non : case à cocher). « Supprimer l'objet » le retire après confirmation ; « ＋ Ajouter un objet »
pose un point d'un clic sur la mini-carte (Échap annule), puis ses attributs se saisissent ; une colonne « id » reçoit
d'elle-même le plus grand numéro existant + 1 (« 012 » → « 013 » ; vide si aucun id n'est un nombre). Gardé avec la couche ; le
fichier ne change qu'à « Enregistrer ».

**Résultats gardés** : ils sont enregistrés dans le navigateur à chaque changement ; à
l'ouverture suivante, ceux de la session précédente qui n'ont pas été exportés sont proposés à
l'export (CSV, GeoJSON) ou à l'oubli, et affichés en lecture seule : liste sous les résultats,
traits et points gris sur la carte. Ils ne redeviennent pas des mesures modifiables, et sont
oubliés à la fermeture de cette session-là s'ils n'y ont pas été exportés.

