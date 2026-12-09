<!-- SPDX-License-Identifier: GPL-2.0-or-later -->
<!-- © Cédric COCHART -->

### Organisation

| Fichier | Rôle |
|---|---|
| `docs/analyses/SYNTHESE.md` | synthèse actualisée : limites structurelles, choix clés et pistes encore ouvertes (pas une description du code) |
| `docs/CALCULS.md` | calculs de chaque mode, seuils et précision |
| `index.html`, `src/style.css` | page et mise en page |
| `src/app.js` | socle de la page : services, état partagé (`etat`), calcul, filtre des photos, enregistrement des fichiers ; branche les fichiers ci-dessous (`X.init`) |
| `src/reglages.js` | réglages de l'affichage gardés dans le navigateur (fond, filaire, PR, cadastre…) et fenêtre du profil en travers |
| `src/resultats.js` | résultats des mesures, carte et visionneuse échangées, boutons de la carte (longueur, vue du dessus, capture, export) |
| `src/choix.js` | choix de la photo sur la carte, photo affichée, carte détachée, droite et longueur tracées, objets recalés ou posés |
| `src/favoris.js` | photo loin des mesures, aller à une photo, favoris |
| `src/objets.js` | couche importée dans la page : réglages, filtre, tableau des objets, recalages, export ; import commun des fichiers |
| `src/visionneuse.js` | visionneuse : cap et champ de la vue, chargement des photos, flèches, clics |
| `src/mesure.js` | prise de mesure : boutons de mesure de la visionneuse et commandes cachées « Mesure » et « Mode », visées et réticule, visées guidées |
| `src/releve.js` | relevé d'objets, dossier de travail, modèles de champs, import des calages |
| `src/disposition.js` | disposition de la page : hauteur de la carte, largeur de la colonne (poignées, repli), plein écran de la visionneuse |
| `src/parcours.js` | lecteur de séquence (en arrière, pause, en avant, 1x à 16x) |
| `src/fiche.js` | captures de la visionneuse (« Image seule », « Avec annotations ») et préparation des fiches PDF des points et des objets de la couche |
| `src/fiche-pdf.js` | mise en page des fiches PDF (A4 portrait, jsPDF) : en-tête, photo, tableau paginé, mini-carte, pied, QR code |
| `src/pdf.js` | socle des PDF : chargement de jsPDF et svg2pdf.js, polices Inter, rendu SVG, QR code vectoriel |
| `src/carte.js` | carte MapLibre : fonds, filaire, points de repère (PR), mesures, étiquettes, poignées, photo la plus proche |
| `src/traits.js` | surcouche des mesures dans la visionneuse, en WebGL : traits, croix, réticule glissant, étiquettes des mesures et noms des points (la couche importée reste en repères HTML) |
| `src/attente.js`, `src/attente.css` | animation d'attente au centre d'une zone (visionneuse ou carte) : pastille avec l'icône de l'action, ondes, message et étape, coche ou croix à la fin |
| `src/calcul.js` | chargement de Pyodide (page) et des fichiers Python (`fetch`, liste `PY_FILES`) |
| `src/worker-calcul.js` | Web Worker du Pyodide d'arrière-plan (module) |
| `src/services.js` | vérification de l'accès aux services |
| `src/recherche.js` | recherche de lieux sur la carte (commune, lieu-dit, voie, adresse) |
| `src/requeteur.js` | requêteur route + PR (+ distance) : routes du département affiché, côté droit par défaut |
| `src/couche.js` | couche importée (GeoJSON, Shapefile par shpjs, GeoPackage par sql.js, CSV) : lecture, Lambert 93 en WGS 84, couleur et étiquette selon une colonne |
| `src/lieu.js` | route, point de repère (PR), véloroute, écluse, hameau et commune de la photo, incrustés dans la visionneuse |
| `py/web_app.py` | application de mesure : clics → cœur de calcul → JSON pour la page (points de référence, hauteurs, relevé d'objets, recalages) |
| `py/web_chutes.py` | hauteurs de chute et dévers : sur un pont, et sur les bords de route (profils, séparateur, analyse fine) ; base de `App` |
| `py/web_pose.py` | pose de la caméra : inclinaison automatique (raison d'un échec), inclinaison par le terrain, hauteur du véhicule et défaut de roulis, pose de la vue du dessus ; base de `App` |
| `py/web_profils.py` | profils de campagne datés (`CAMPAIGN_PROFILES` : producteur, période, hauteur, roulis, méthode, provenance) et `profile_of` |
| `py/web_host.py` | accès réseau du cœur par le `fetch` du navigateur |
| `py/web_worker.py` | calculs lourds dans le Pyodide d'arrière-plan |
| `py/geoid.py` | altitude NGF (grille RAF20 de l'IGN) |
| `py/core/` | cœur de calcul : triangulation, calage, précision, mesures |
| `tests/coeur/` | tests du cœur de calcul : scènes synthétiques à réponse connue (lancés avec les tests des calculs) |
| `tests/essai-cadastre.html` | cadastre sur la mini-carte (PNG dans le journal) |
| `tests/essai-profil-pdf.html` | profil en travers en PDF : la feuille tient sur une page (sa page HTML dans le journal) |
| `tests/test_calculs_*.py`, `tests/aide_calculs.py` | essais rapides des calculs par thème, sans navigateur ni réseau (`tools/essais.sh py-rapide`, une dizaine de secondes avec `tests/coeur/` ; suite complète : `tools/essais.sh py`) |
| `tests/navigateur.html` | essai de bout en bout dans un vrai navigateur |
| `tests/commun.js` | code commun des pages d'essai : journal, attentes de condition, contrôles et bilan (« contrôles : n réussis ») |
| `tests/essai-rtk.html` | hauteur sur photos RTK, avec recalages |
| `tests/essai-calage.html` | calage de l'inclinaison : croix sélectionnée à 8 px près, au zoom fort |
| `tests/essai-profil.html` | fond du graphique du profil en travers, sur des profils synthétiques (sans réseau) : 1 m ou 0,3 m sous le point le plus bas |
| `tests/inclinaison-terrain.html` | inclinaison par le terrain hors agglomération (option) |
| `py/web_terrain.py` | inclinaison par le terrain hors agglomération : grille LiDAR HD, modèle de séquence |
| `tools/serveur-essai.py` | serveur des essais : sert le site et affiche leur journal |
| `tools/essais.sh` | lanceur des essais (`rapide`, `birdeye`, `complet` ou pages) : durée et bilan par page ; verrou global (`flock`) : un seul lancement à la fois, le second attend (`ESSAIS_SANS_ATTENTE=1` : échec immédiat) |

Un fichier Python ajouté sous `py/` s'ajoute à `PY_FILES` (`src/calcul.js`) : un test le vérifie. Tests sans navigateur : `python3 -m unittest discover -s tests`.

## Choix

D'après la feuille de route du 12/10/2026 (les suites actuelles sont dans [FEUILLE-DE-ROUTE.md](../FEUILLE-DE-ROUTE.md)) :

- **Site statique** : pas d'installation sur des postes verrouillés ; les services publics
  sont appelés directement depuis le navigateur.
- Usage **au bureau** : poste fixe, grand écran, souris, connexion filaire. Pas de tablette
  ni de 4G à prévoir.
- Carte **MapLibre** : filaire Panoramax (tuiles vectorielles), fonds de
  la Géoplateforme IGN, sans clé.
- Visionneuse officielle **`@panoramax/web-viewer`** (licence MIT) intégrée à la page.
- **Cœur de calcul en Python dans le navigateur (Pyodide)** : le code de calcul tel quel,
  sans portage, et ses tests restent la référence. Le téléchargement initial de Pyodide est
  acceptable au bureau.
- Interface réduite : hauteur, largeur, distance sur la carte ; calage seulement si
  nécessaire.
- **Indicateur de fiabilité** bien visible, d'après la vérification de la position GPS, la
  présence du LiDAR HD et le calage de l'inclinaison de la photo.
- Export CSV et GeoJSON des mesures ; base partagée plus tard.

## Accès aux services depuis le navigateur

La page liste chaque service et indique s'il répond depuis le poste (proxy, pare-feu, en-têtes
CORS). Vérifié le 13/10/2026 depuis un poste personnel, avec Chrome :

| Service | Usage | Depuis un navigateur |
|---|---|---|
| Panoramax : recherche, tuiles, photos (`api.panoramax.xyz`, `panoramax.ign.fr`) | filaire, photos, métadonnées | accessible |
| Géoplateforme IGN : WMTS | orthophoto | accessible |
| Géoplateforme IGN : altimétrie | LiDAR HD, ou RGE ALTI en secours, sous les photos et au point visé (vérification de la position RTK, sol au point, inclinaison automatique) | accessible |
| Géoplateforme IGN : WFS | BD TOPO (axe de la route, route, PR, hameau et commune de la photo, PR sur la carte, département du requêteur), ADMIN EXPRESS (limites administratives, contour de la commune cherchée) | accessible |
| Géoplateforme IGN : tuiles vectorielles (TMS) | Plan IGN (fond, routes numérotées, noms), BD TOPO (voies) | accessible |
| Géoplateforme IGN : géocodage | recherche de lieux (autocomplétion) | accessible |
| Stockage des photos Panoramax (S3 d'un hébergeur, derrière `panoramax.ign.fr`) | photos HD : capture Full HD, inclinaison automatique | accessible |

**À refaire depuis le poste des utilisateurs** (proxy ou pare-feu d'entreprise) : ouvrir la page et relever la liste.

## Étapes

1. ~~Séparer le cœur de calcul de l'hôte~~ : paquet `core/` sans dépendance à l'hôte,
   services de l'hôte (réseau, altitude NGF, décodage d'image) installés par l'application. Le
   29/10/2026, le cœur et ses tests vivent ici.
2. ~~Maquette~~ : visionneuse officielle, cœur dans Pyodide, largeur, longueur et hauteur,
   recalage sur la carte, export CSV et GeoJSON.
3. ~~Indicateur de fiabilité, inclinaison automatique, triangulation~~ : voyants RTK, LiDAR
   HD et inclinaison, inclinaison automatique en arrière-plan, mesure libre entre points
   triangulés (retirée le 20/11/2026, remplacée par la mesure sur la carte).
4. ~~Mesures appuyées sur un point triangulé~~ (16/10/2026) : hauteur et largeur depuis un
   point de référence, recalage au clic et au clavier ; longueur sur une seule photo
   et calage de la hauteur de caméra retirés.
5. ~~Mini-carte détachable sur un second écran~~ (ticket #13).
6. ~~Première version publiée~~ : 0.1.0 (17/10/2026).
7. Essais sur le terrain avec les agents (postes Edge, photos RTK).

### Pour plus tard

- **Export pour un inventaire** : tableur, une ligne par mesure (route, PR + abscisse, type,
  valeur ± incertitude, lien vers la photo Panoramax, date), à partager avec des collègues sans SIG ni
  l'application. Second bouton CSV, l'export complet (`export_csv`, `py/web_app.py`) restant pour les SIG et les
  réimports. Revu le 15/11/2026, ce qui manque à l'export actuel :
  - route et PR + abscisse : absents. La page les lit à l'ouverture d'une photo (`Lieu.describe`) ; pour une
    mesure prise plus tôt, à garder au moment de la mesure ou à relire à l'export ;
  - lien vers la photo : seuls ses identifiants sont écrits (`photos`, `photo_ref`), pas d'adresse cliquable ;
  - date : `date_mesure` est le jour de la mesure, pas la date de prise de la photo ;
  - lisibilité : une vingtaine de colonnes aujourd'hui, dont beaucoup de techniques (`horiz_m`, `camera_calee`,
    `vue_ref`, `recales`, `lon1`…`lat2`).
- **Contrôle d'une largeur sur l'image vue du ciel**, quand le PCRS (image à 5 cm) sera publié
  sur la zone d'essai (absent le 22/10/2026) : cliquer les deux bords sur
  la mini-carte, puis comparer avec la largeur mesurée sur la photo ; un écart supérieur aux
  incertitudes signale un mauvais bord visé ou un axe faux. Environ ±0,1 m avec le PCRS
  (±0,3 m avec l'orthophoto à 20 cm). L'axe de la route n'en vaut pas la peine : la trajectoire
  RTK le donne déjà à ±0,5°. Le fond PCRS de la carte a été retiré le 16/11/2026 (pas encore publié ici) : à remettre
  avec cette piste (commit « Fond PCRS retiré », couche choisie par le graphe de mosaïquage d'un organisme public national).
- **Inclinaison par le terrain en rase campagne** (ticket #29) : option expérimentale en place
  (voir « Utilisation » et « Précision »). Reste à la valider sur des longueurs connues en rase
  campagne, à plus de 70 km/h, où aucune photo n'a d'arêtes verticales, et à revoir le roulis en
  virage sur plus de virages (le 23/10, 16 photos de village le disaient utile à 3 à 6°/g ; le
  24/10, le seul virage témoin le contredisait). Essais du 23/10 sur 7 séquences : les
  verticales calent 41 % des photos en zone d'habitation, 2 % hors zone ; le modèle par le
  terrain du cœur n'est accepté que sur 2 séquences sur 7 ; le tangage au freinage n'a pas
  d'effet mesurable.
