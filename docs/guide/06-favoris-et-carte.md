<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

**Ajouter depuis l'onglet Favoris** : l'étoile du titre ajoute la photo affichée aux favoris ; grisée quand aucune photo
n'est affichée ou que la photo est déjà en favori (étoile alors pleine).

**Réordonner les favoris** : glisser une ligne et la déposer entre deux autres, au-dessus de la première ou sous la dernière (trait
repère dessiné à l'endroit de l'insertion) ; l'ordre est gardé dans le navigateur, suivi par l'export, et un nouveau favori s'ajoute à la fin.

**Renommer un favori** : le bouton ✎ de sa ligne remplace le nom par un champ (200 caractères au plus) ; Entrée ou un
clic ailleurs enregistre, Échap annule. Le titre s'affiche sur la première ligne et le lieu automatique reste dessous, en
plus petit ; champ vidé, le favori reprend son nom automatique. Le titre est le champ `titre` du fichier exporté (`name`,
le lieu, n'est jamais modifié) ; à l'import, un favori déjà présent garde le sien.

Fichiers exportés (mesures, captures, favoris, calage, couche) : boîte d'enregistrement du système sous
Chrome et Edge (emplacement et nom au choix, demandés dès le clic pour une capture). Firefox n'en donne
pas l'accès aux pages : le fichier est téléchargé, avec sa boîte si « Toujours vous demander où
enregistrer les fichiers » est coché (Paramètres › Général › Fichiers et applications). Noms proposés : la sorte,
la route et le PR de la photo affichée pour les mesures, et la date du jour (« mesures D123 PR12 2026-11-15.csv »,
« calage 2026-11-15.json », « favoris … », « modeles-releve … ») ; la couche garde le nom de son fichier.

**Import commun** : un fichier glissé n'importe où sur la page, ou choisi par n'importe quel bouton d'import, est
reconnu par son contenu et rangé à sa place : couche (GeoJSON, mesures exportées comprises, Shapefile, GeoPackage,
CSV), modèles de champs, calage ou favoris, avec le message habituel de chacun. Plusieurs fichiers de
sortes différentes peuvent être glissés ensemble. Un fichier JSON non reconnu est signalé (par le bouton d'une sorte :
son message d'erreur habituel).

**Dossier de travail** (Réglages › Dossier de travail) : « Exporter le dossier… » écrit en un seul fichier tout le
travail gardé dans ce navigateur : couche et ses réglages (recalages, statuts, couleurs, étiquettes, filtre), relevé et
ses champs, calage, favoris, modèles de champs et photo ouverte (« dossier D123 PR12
2026-11-15.json ») ; grisé tant qu'il n'y a rien à y mettre. Importé (bouton, ou fichier glissé sur la page), une
fenêtre liste ses parties, chacune avec une case et ce qu'elle fera : la couche et le relevé remplacent les vôtres
(décochés par défaut si vous en avez déjà), le calage complète le vôtre, favoris et modèles s'ajoutent, la
photo se rouvre. Les mesures n'y sont pas : elles ne pourraient revenir qu'en lecture seule, sans intérêt (le second
bord d'une largeur s'affichait seul) ; elles s'exportent à part (Mesures), et viendront dans le dossier quand elles
pourront être reprises modifiables. Les réglages personnels (thème, fond de carte…) ne sont pas repris.

Les calculs (cœur Python) sont exécutés dans le navigateur par Pyodide (environ 10 Mo au
premier chargement, puis en cache) ; les calculs lourds (inclinaison automatique, capture
Full HD) tournent en arrière-plan, dans le cœur Rust compilé en WebAssembly. La page vérifie aussi l'accès aux
services depuis le poste (bouton « Services » en bas du panneau).

La page n'est servie que par un serveur web (Cloudflare, ou `tools/serveur-essai.py` en local), jamais
ouverte par double-clic. Modules JavaScript (ES), point d'entrée `src/app.js` ; les fichiers Python sont lus par
`fetch` (liste dans `src/calcul.js`, vérifiée par un test) pendant le chargement de Pyodide. En ligne, les
fichiers du site portent `?v=<commit>` dans leur adresse (import map pour les modules) : un visiteur ne mêle pas d'anciens fichiers
(cache) aux nouveaux.

### Mesure sur la carte : longueur et surface (essai, branche `birdeye`)

« Vue du dessus » (allumée par le bouton faucon de la carte : au sommet de l'étiquette verticale (sans bouton de capture) quand la carte est à sa place, dans l'étiquette unique de la barre quand elle est en grand ou détachée, entre deux séparateurs fins)
reprojette le sol de la photo sur la mini-carte, pour la photo affichée seulement (une autre photo l'éteint : rien
n'est calculé sans le demander) ; ses réglages
d'essai sont dans un panneau repliable sur la carte en grand ou détachée ; « Haute résolution » double la finesse de l'image
(0,7 cm par pixel, quelques secondes de plus). Le bouton d'échange (deux flèches) de la carte échange la carte et la visionneuse, chacune à la place et à la taille
de l'autre (la visionneuse, à la petite place, ne garde que la pastille de localisation : curseurs, outils, captures, lecteur et consigne de mesure sont masqués ; tout revient quand les vues reprennent leur place ; à l'échange, dans les deux sens, rien ne s'arrête : outil et mesures en cours ou terminées (hauteur, relevé, calage, largeur ↔ avec sa droite, profil, mesure sur la carte) gardent leurs tracés sur la photo et sur la carte, redessinés à la nouvelle taille ; la vue du dessus est conservé, avec ses réglages ; une mesure sur la carte ne bloque rien dans la visionneuse (réticule, flèches, lecteur) ; carte en grand ou détachée : annuler, refaire et tout effacer sont repris sur la carte, dans la même étiquette que les boutons de mesure) ; les deux boutons de repli restent actifs sur la carte en grand : celui de la colonne (poignée de droite) la masque, et la carte prend toute la largeur (la petite visionneuse disparaît avec elle) ; celui de la poignée sous la petite visionneuse (« Masquer la visionneuse », « Afficher la visionneuse » une fois repliée) la replie pour laisser toute la hauteur aux onglets, comme il replie la carte à sa place. Le repli de la visionneuse n'est pas mémorisé : elle redevient dépliée à chaque échange ; la carte en grand, comme la carte détachée, propose alors « Mesurer sur la carte », avec une liste d'outil : longueur ou surface. La mesure se fait sur la vue du dessus si elle est allumée, sinon sur le fond de carte
seul (« hors vue », sans incertitude) : la vue du dessus n'est pas nécessaire. **Surface** : un clic par sommet, le contour se referme en recliquant le dernier
sommet (ou le premier, après trois sommets) ; surface (m²) et périmètre, sans incertitude, rangés avec les autres résultats ; Effacer retire le
dernier sommet, Échap tout le tracé. **Longueur** : un clic pose le départ, le trait suit le pointeur avec sa longueur, un second clic la garde dans les
résultats, comme les autres mesures (Effacer, Refaire, commentaire, export). Pour une largeur, viser de préférence en
face de la caméra, à ±4 m (±5 % au mieux, inclinaison lue sur les façades ou, à défaut, sur la pente de la route, avec le défaut de roulis de la
caméra mesuré pour la campagne : campagne 2025, +1° (véhicule penché à droite), d'après les passages piétons). Sur une photo prise sur un pont (celle des mesures), le LiDAR HD (sol sous le
tablier) est écarté : tablier supposé plan et horizontal (±1,5° d'inclinaison par la route). Une photo juste avant le pont, sur le remblai
qui y mène, garde le relief LiDAR (pente comprise), sauf sous l'ouvrage lui-même. Photos de relevé : hauteur de
caméra de son véhicule d'après la date de prise de vue (Renault Clio 5 blanche 1,90 m jusqu'au 23/06/2025, Renault Captur bleu 2,04 m du 24/06 au 08/07, Renault Captur bicolore 2,04 m dès le 10/07/2025 ; Renault Clio 5 blanche 1,93 m le 11/06/2026 : fiche 2026, seule séquence publiée) ; autres photos : lue entre
photos sur les façades, sinon calée, sinon altitude RTK moins sol (une borne). Hors de la vue, la
longueur est mesurée sur le fond de carte seul, sans incertitude (« hors vue »), pour un contrôle rapide. Échap retire
le départ. Sans façade pour caler l'inclinaison, le tangage de fixation de la caméra est lu sur les raccords entre photos
voisines (« Véhicule masqué » allumé ; celui de la photo, qui suit une bosse ou un creux), sinon, en cas d'échec des raccords ou sans eux, sur les lignes et les bords de la route jusqu'à 25 m, qui s'écartent devant et se resserrent derrière quand le tangage est faux (terrain LiDAR HD lu sur 25 m ; médiane des photos vues de la séquence dès 3, sinon la photo seule), sinon médiane des raccords de la séquence ; les curseurs « Tangage » et « Roulis » ne sont jamais grisés (tant que l'inclinaison vient de la route) : ils montrent la valeur en usage (lue, ou celle du profil), et les toucher (glissement, molette, clavier) passe la réglette à la main (nom en orange et en gras ; état « réglé à la main » dans le sous-titre), retenu pour la séquence ; le bouton « RAZ » (à droite de « Caler sur l'orthophoto », grisé s'il n'y a rien à remettre) recale tout comme par défaut : tangage et roulis rendus au calcul, calage sur l'orthophoto annulé ; au « Plus de réglages », la ligne « Part du dévers » donne le roulis tiré du dévers de la route sous la caméra (100 % du dévers), en degrés signés (« +0,84° » ; positif : côté droit plus bas, vu dans le sens de la marche ; « — » sans LiDAR HD) ; les curseurs « Roulis » (ajouté à ce roulis) et « Tangage » (tous deux de −3 à +3°, au pas de 0,05° ; à la molette, un cran de 0,05° vers le haut pour augmenter, sans faire défiler la page ; double-clic sur une réglette : retour de celle-là au calcul, 0° pour le roulis) recalent la vue à la main (« Verticales », calage par les verticales : coché d'office en zone d'habitation, la photo calée sur ses verticales quand elle en a ; ailleurs, inclinaison par la route),
réglage retenu pour toute la séquence, dans ce navigateur. Le bouton appareil photo (carte en grand ou détachée seulement, dans l'étiquette unique de la barre, après un séparateur à droite du faucon ; absent de la carte à sa place, trop petite pour cela) télécharge une image PNG (`carte-<identifiant de la photo>-<date>.png`) de la carte entière telle qu'affichée : fond, filaire, tracés et étiquettes des mesures, vue du dessus si elle est allumée ; sans les contrôles (boutons, recherche, requêteur, filigrane, échelle, attribution « i », pastilles et messages de la vue du dessus), sauf la mention des sources, en petit et translucide en bas à droite de l'image. Le bouton « TIF », à sa droite (grisé de même), télécharge la vue du dessus seule, géoréférencée pour un SIG (QGIS…) : GeoTIFF en Lambert 93 (EPSG:2154), 30 m de côté, transparent hors de la vue, sans fond de carte ni mesures, posé exactement comme sur la carte (position calée sur l'orthophoto comprise si l'option est cochée) ; il s'ouvre en le glissant dans QGIS. Le sous-titre de la fiche de la vue du dessus, dans l'onglet Informations, ne donne que le véhicule du profil et la hauteur de caméra effectivement appliquée (tangage et dévers : fiche « Cette photo ») ; le diagnostic complet (profil, relief, hauteurs, raccords) est en infobulle, et un relief ou des hauteurs douteux, ou un calcul en cours, restent écrits dessous. « Image complète » (éteint par défaut) garde toute la vue sur 15 m autour de la caméra au lieu de la couper à 8 m de part et d'autre de l'axe de la route (bas-côtés, trottoirs et façades, déformés et grisés au-delà de 10 m). « Zone mesurable » (« Limiter à la zone mesurable » en infobulle ; éteint par défaut à chaque chargement) coupe nettement la vue, sans fondu (ni grisé ni transparence), à un rectangle centré sur la photo affichée : la zone que l'outil « Largeur dans la visionneuse » permet de mesurer sur cette photo (butée de sa droite en long, devant comme derrière, et sa portée en travers), plus 0,5 m ; il sert à voir nettement les raccords avec l'orthophoto au bord de la vue et à caler à la main. Les bords de la vue ne sont plus limités à 8 m de l'axe, comme avec « Image complète ». L'export GeoTIFF suit l'image coupée, et un point hors du rectangle est « hors vue » pour les mesures. « Sol plat » (éteint par défaut à chaque chargement) projette la vue et ses mesures sur un sol plat, plan horizontal à la hauteur de caméra, sans le relief du LiDAR HD ni du RGE ALTI ; l'étiquette d'informations dit « Sol supposé plat (option) ». À moins de 15 m d'un pont, le sol plat est imposé : la case apparaît cochée et grisée (« Pont à moins de 15 m : sol plat imposé »), puis reprend le choix de la session hors de la zone ; décocher la case relit le relief sans recharger la photo. « Véhicule masqué » (éteint par défaut) recompose la vue avec les photos précédente et suivante pour cacher le véhicule : masque au plus près de son contour (lu une fois sur 12 photos de la séquence pour les photos de relevé, environ 5 Mo ; cône de la vue retiré de la carte), photo affichée intacte hors du masque, voisines seulement dessous ; il recale chaque
photo voisine sur la photo affichée, par corrélation du sol commun (marquages, passages piétons, grain), pour effacer
les marches aux raccords, et accorde leur luminosité à celle de la photo affichée (plus de taches claires ou sombres autour des raccords) ; un message en bulle indique l'écart avant et après. « Sans cache (essais) » oublie ce que la vue du dessus a retenu et recalcule tout à chaque photo, même déjà vue. « Position calée sur l'orthophoto » (essai, décoché par défaut depuis le 20/11/2026 : à cocher pour l'activer) pose la vue sur l'orthophoto
quand ses lignes s'en écartent de plus de 30 cm en travers : le GPS est alors suspecté avant l'orthophoto. La vue montre aussi la chaussée cachée par les arbres sur l'orthophoto. Construction de
la vue et recalages : `docs/BIRDEYE.md` ; chiffres des essais : `docs/CALCULS.md`.

**Fiche « Vue du dessus »** (onglet Informations ; titre « Vue du dessus », « Vue du dessus inactive » quand elle est inactive) : sous l'en-tête (titre et état), une ligne de vide, puis, dans l'ordre, le bouton « Caler sur l'orthophoto » en pleine largeur avec « RAZ » à sa droite, les réglettes « Tangage ajouté » puis « Roulis ajouté » (toujours actives, à la main dès qu'on y touche ; double-clic : retour au calcul pour celle-là), les interrupteurs courants (« Véhicule masqué », « Image complète », « Verticales » (calage par les verticales)), enfin « Plus de réglages (3) » (haute résolution, sol plat, zone mesurable, sans cache, part du dévers). L'interrupteur « Forcer le tangage à la main » n'existe plus (gardé caché dans la page, porteur de l'état pour les essais).

**Informations de la vue du dessus** (tickets #53, #95) : le sous-titre de la fiche de la vue du dessus de l'onglet Informations tient sur une ligne (véhicule, hauteur de caméra) ; pendant un calcul ou en cas d'échec, il affiche le message correspondant à la place ; le texte complet (profil, relief, hauteurs) est en infobulle ; l'interrupteur « Afficher les informations » n'existe plus.

**Appareil tactile : étiquettes de la visionneuse masquées** : sur un appareil tactile (même condition : pointeur grossier et aucun pointeur fin), l'étiquette des boutons de capture et de plein écran (en haut à droite) et l'encart d'information de « Largeur dans la visionneuse » (`#nez-lecture` : explications, incertitude, sol, bouton « Remettre perpendiculaire ») ne sont pas affichés ; la valeur de largeur posée au-dessus de la droite reste visible. À la souris, rien ne change.

**Animations d'attente sur la carte** (petite, en grand ou détachée : toujours au centre de la carte qui montre le résultat, même
dessin que dans la visionneuse : pastille avec l'icône de l'action, ondes jaunes, message et étape, coche verte à la fin, croix
rouge et message en cas d'échec ; rien n'est montré si l'action dure moins de 0,3 s) : icône faucon : à
l'ouverture de la vue du dessus, sans titre, l'étape en cours en ligne principale (« Lecture de la photo et du terrain », « Tangage »,
« Hauteur de caméra », « Assemblage des photos », « Calage sur l'orthophoto », « Masquage du véhicule », « Inclinaison »), et pour
chaque réglage qui refait un calcul visible (« Tangage », « Roulis », « Position », « Masquage du véhicule » quand on coche l'option, « Haute
résolution »…), avec les mêmes étapes en sous-ligne (une étape qui répète le titre n'est pas répétée ; décochée, l'option n'a pas de titre : l'étape en cours est la ligne principale) ; aucun texte de pastille ne finit par « … » ; coche quand la vue est finie avec ses raffinements, croix
« la vue du dessus impossible » sinon (jamais le message technique d'une exception : il va dans la console du navigateur ; l'écran ne garde que les causes en français de notre code ou un échec de réseau reconnu) (la barre de messages en bas de la carte reste le bilan) ; export GeoTIFF (icône du
bouton, sans texte) ; capture de la carte (icône appareil photo, sans texte ; un échec est aussi annoncé par un message) ; « Recherche du PR »
(borne de PR ; croix « PR … introuvable ») et « Contour de la commune » (loupe ; pour une commune, le temps de son contour ; croix si
le contour manque, la carte restant sur le lieu), pas pendant la frappe des suggestions ; « Lecture de la couche » (icône de
couches ; croix avec le message d'échec)

