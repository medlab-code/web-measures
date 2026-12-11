<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

**Revoir une mesure exportée** : le fichier de mesures GeoJSON importé (bouton d'import, flèche vers le haut, de l'onglet
**Mesures**, ou import de l'onglet **Couche**, où il s'affiche) s'ouvre sur la photo d'où la première hauteur a été prise, cadrée sur elle,
la mesure dessinée telle qu'elle était à l'écran (colonnes `photo_ref` et `vue_ref`), avec sa valeur
en étiquette (colonne `etiquette`). Un clic sur une autre mesure de la mini-carte la montre de même.
En lecture seule ; les fichiers exportés avant la version 0.6.6 n'ont pas ces colonnes.

**Recaler un point** : **clic** (gauche ou droit) sur sa croix pour le sélectionner (à 8 pixels près, quel que
soit le zoom ; ailleurs, le clic est un point de mesure), puis :

- clic gauche : nouvelle position (hauteur : sur la photo de la mesure ; le point de référence
  se recale de même dès qu'il est validé, sur sa verticale) ;
- molette de la souris sur la visionneuse, par pas de 1 cm (un cran, ou un seuil de défilement cumulé pour un pavé tactile ; la visionneuse ne zoome pas tant que le point est sélectionné) : hauteur, un cran vers le haut monte le point, vers le bas le descend ;
- **Entrée** pour terminer.

**Inclinaison des photos** : calculée automatiquement d'après les verticales de la photo (en arrière-plan), sinon estimée par les autres sources
de l'ordre unique de `Calibration.tilt` (vue du dessus, raccords, LiDAR HD, verticales à seuil élargi, roulis par défaut de la campagne). Le calage à
la main sur des objets verticaux cliqués (bouton équerre de la visionneuse, mode « Calage : inclinaison », panneau « Calage manuel » avec
« Écarter les aberrantes », « Purger la photo » et « Réinitialiser », « Réglages › Calage manuel › Purger tout ») a été **retiré le 10/12/2026**.
Une inclinaison fausse se corrige dans la vue du dessus (réglettes de tangage et de roulis, ou calage sur l'orthophoto). Le calage du cap et de la position
(repères sur la carte) n'est pas proposé : le cap n'entre presque pas dans les hauteurs, et le cap EXIF des photos de relevé est déjà juste à 0,3° près. Un calage de cap et de position contenu dans un fichier importé reste appliqué.

Le calage est gardé d'une visite à l'autre, et peut être exporté ou importé (onglet « Photo »). **Anciens calages** : un calage enregistré
(navigateur, fichier exporté, dossier de travail) qui contient des verticales tracées à la main est lu sans elles ; l'application dit une fois
« Calage vertical manuel retiré : verticales enregistrées ignorées. » (au chargement, ou à l'import du fichier) et le calage gardé dans le navigateur est réécrit
sans elles. Les repères de cap, les hauteurs de caméra et le calcul automatique de ce calage sont repris ; le choix « Réinitialiser » (calcul
automatique écarté pour une photo) est ignoré lui aussi. Pas de migration : les verticales ignorées ne sont pas converties.

**Fiche et panneau d'information sur l'inclinaison** : la fiche d'inclinaison de l'onglet Informations (roulis et tangage de l'inclinaison retenue, et sa source) ouvre,
d'un clic, un panneau sous la barre de la visionneuse (un second clic, ✕ ou Échap le ferme ; il se ferme aussi quand la photo n'a plus rien à dire). Il donne,
en tête, la **confiance de l'inclinaison** (voir « Précision »), puis, quand un calcul automatique existe pour la photo (retenu ou non), « Inclinaison
calculée automatiquement : n arêtes (n segments), plus grand secteur sans verticale x°, roulis x° ±σ, tangage y° » (« fragile : raison » en orange si le calcul est peu sûr ; « Non retenue » si
une autre source passe devant ; seuil élargi : verticales moins sûres), puis la source de l'inclinaison retenue quand elle ne vient pas des verticales (LiDAR HD, route, roulis par défaut…) et le profil de campagne de la photo.
Rien à régler dans ce panneau : l'inclinaison se règle dans la vue du dessus.

**Inclinaison par le terrain hors agglomération** (« Réglages », expérimental, décochée par
défaut) : en rase campagne, les verticales de la photo manquent presque toujours (2 % des photos
calées hors zone d'habitation) et l'inclinaison reste à ±2°. Cochée, quand les verticales
échouent, la page :
1. lit le terrain LiDAR HD sous la caméra sur une grille de ±2,5 m × ±1,5 m (55 points, une
   requête) : sa pente et son dévers ;
2. cherche dans la même séquence des photos de village (zones d'habitation de la BD TOPO à
   moins de 15 km, jusqu'à 3 photos par zone, des plus proches aux plus lointaines) et les cale
   par leurs verticales en arrière-plan, jusqu'à 3 réussies (12 analysées au plus, environ 9 Mo
   chacune ; une fois par séquence) ;
3. en tire le décalage de la fixation de la caméra (inclinaison des références moins leur
   terrain), et l'ajoute au terrain sous la photo.

Le message dit l'étape (« calcul par le terrain en cours (photos de référence : 2 calées sur
6 analysées) »), puis « inclinaison calée par le terrain, expérimental (±0,6°) », ou la cause d'un
échec (pas de LiDAR HD sous la photo, trop peu de photos de village calées). L'incertitude des
mesures en tient compte. Le roulis du véhicule en virage n'est pas corrigé ; le RGE ALTI n'est
pas utilisé (talus et murs pris pour la route).

**Autour de la mesure** :

- plus de voyants en haut à droite de la visionneuse (RTK, LiDAR HD, inclinaison retirés) : précision RTK et modèle de terrain restent
  dans la liste « Position » du panneau, l'inclinaison est dite par la fiche d'inclinaison de l'onglet Informations ;
- fonds de carte, choisis dans le panneau du bouton en forme de carte pliée (ancien « i ») de la carte : 1. Orthophoto + (par défaut) ; 2. Plan IGN ; 3. Orthophoto ; 4. Ortho-express (année de la photo) ; 5. LiDAR MNT ; 6. LiDAR MNS ; 7. LiDAR MNH ; 8. OpenFreeMap ; recherche de lieux ; points de repère
  (PR) des routes ; requêteur route + PR (+ distance), à listes qui se réduisent à la frappe  ; la distance peut être négative (« -300 » : 300 m avant le PR), le libellé du repère est ramené au dernier PR passé comme l'étiquette de la visionneuse, et au début ou à la fin du tracé de la section le point est borné, un message le dit ;
- lieu de la photo incrusté en bas à gauche de la visionneuse : route, PR et distance mesurée
  le long du filaire IGN depuis le dernier PR passé, nom de la voie précédé du numéro de l'adresse
  la plus proche dans la même rue (à 40 m au plus, base adresse nationale ; approximatif : le côté
  pair ou impair peut être celui d'en face ; sans numéro si aucune adresse de cette rue), hameau ou quartier (zone
  d'habitation de la BD TOPO qui contient la photo, sinon la plus proche à moins de 100 m, sauf
  le bourg), commune ; hors route
  départementale, la véloroute suivie et l'écluse la plus proche (chemins de halage) ;
- bas de la visionneuse, trois pastilles de même style que les boutons du haut : lieu à gauche, lecteur de séquence (1x à 16x) au centre,
  attribution (date et producteur) à droite ;
- carte cadrée automatiquement sur la mesure en cours ;
- carte **détachable** dans une fenêtre à part, à placer sur un second écran (bouton de la fenêtre à part, sous
  l'échange des vues, tous les navigateurs) : c'est une fenêtre ordinaire (pas une fenêtre « toujours au-dessus »), reliée à la page ;
  sa position et sa taille sont retenues d'une ouverture à l'autre ; sous Chrome, la première ouverture demande l'autorisation
  « gestion des fenêtres » pour la placer sur l'autre écran s'il y en a un (sinon, ou sous Firefox, elle s'ouvre où le navigateur la met) ;
  si le navigateur bloque les fenêtres, la barre d'état le dit ; fermer la fenêtre, ou
  « Remettre la carte ici » dans la colonne, la remet en place ; fermer ou recharger la page ferme la fenêtre ; pas de carte détachée en mode mobile (portrait ou paysage de téléphone) (bouton masqué, carte ramenée dans la page si l'on y passe) ;
- **filtre des photos** (date, type, précision GPS, producteur) et choix de l'**instance**
  Panoramax : les photos écartées ne s'ouvrent pas, ni par la carte ni par les flèches ;
- captures, deux boutons en forme d'appareil photo en haut à droite de la visionneuse, à gauche du plein écran (« Image seule » : appareil photo ;
  « Avec annotations » : appareil photo marqué d'une mesure) : vue recalculée en Full HD depuis la photo originale, ou visionneuse avec ses
  annotations (« Avec annotations » : mesures, largeur dans la visionneuse (droite, repères et valeur), étiquette de la parcelle visée, objets de la couche ;
  PNG, copiée dans le presse-papiers), active dès qu'une annotation est affichée. Les deux captures reprennent les réglages de luminosité et de contraste de la photo (sur la photo seule : traits, étiquettes et cartouches gardent leurs couleurs ; la fiche PDF aussi). « Image seule » est active dès qu'une photo est ouverte et que le calcul
  en arrière-plan est prêt (un moment après le chargement de la page). Pendant l'export, le bouton est grisé (infobulle « Capture en cours ») et ne peut pas
  être relancé, et une animation d'attente (icône du bouton seule, ondes jaunes, sans texte) s'affiche au centre de la visionneuse ; à la fin, une coche verte la remplace un
  instant et une bulle sur la visionneuse donne le fichier écrit ; en cas d'échec, croix rouge et message en bulle sur la
  visionneuse. L'export garde ses propres copies (photo, vue, localisation relues au clic) : fermer la visionneuse ou changer
  de photo ne le gêne pas ; fermer l'onglet pendant l'export demande confirmation ;
- liste des résultats avec commentaire et effacement de chacun ; **export CSV**
  (point-virgule, virgule décimale) et **GeoJSON** : valeur, incertitude, composantes,
  distance à la photo, hauteur de caméra, axe de la route, photos, date, commentaire, photo
  d'où la mesure a été prise et repères vus dessus (pour la revoir), et attributs des points
  triangulés (visées, croisement, précision GPS).

