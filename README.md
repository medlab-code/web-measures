# Mesures Panoramax (web-measures)

Application web de mesure sur les photos de rue [Panoramax](https://panoramax.fr), utilisable
dans un simple navigateur : hauteur d'un objet, longueur et surface sur la carte, à préparer ou
vérifier depuis le bureau. Site : <https://mesures-panoramax-web.medlab-code.workers.dev/>.

Ses calculs sont validés sur des photos de routes réelles, prises par une caméra 360° HD à
position RTK.

![Mesures Panoramax : hauteur d'un objet sur une route réelle, visionneuse, carte et résultats](docs/demo.webp)

## Principe

Une **hauteur** s'appuie sur un point de référence triangulé : le pied de l'objet est visé depuis
au moins deux photos, sa position est l'intersection des visées, puis le sommet est visé sur une
photo. La profondeur vient de la triangulation, et ni le terrain ni la hauteur de caméra n'y
interviennent. La **largeur** d'une chaussée et les **profils** (chute et dévers des bords, pente
en long) lisent au contraire le sol : intersection du rayon de visée avec le terrain LiDAR HD
(RGE ALTI à défaut), à la hauteur de caméra connue.

La précision dépend de la position et du cap des photos : les mesures sont fiables sur des photos
à **position GPS RTK vérifiée** et avec le LiDAR HD sous la photo (l'état est dans la liste « Position »
de l'onglet Informations). Ailleurs, elles restent possibles, mais la page prévient qu'elles
seront probablement incohérentes. L'inclinaison de la photo (tangage, roulis) est calée
automatiquement (verticales de la photo, sinon pente et dévers de la route), ou réglée dans la vue du dessus.

## Grandes fonctions

- **Hauteur d'un objet**, guidée pas à pas depuis la visionneuse : pied triangulé, puis sommet.
  Chaque résultat porte son incertitude, et ses points se recalent en glissant leurs poignées sur
  la carte.
- **Longueur et surface sur la carte**, avec incertitude sur la vue du dessus (sinon sur le fond de
  carte), et **relevé d'objets** en couche SIG (points triangulés depuis plusieurs photos, ou
  gardés sur une seule).
- **Largeur dans la visionneuse** (expérimental, bouton ↔) : droite au sol devant le véhicule,
  dont on glisse les extrémités jusqu'aux bords de la route.
- **Mesures automatiques** : hauteur de chute sur un pont (nuage LiDAR HD), chute et dévers des
  bords de route (bouton « Profil en travers »), pente en long, analyse fine du nuage LiDAR.
- **Vue du dessus** (essai) : la photo 360° reprojetée au sol sur la carte, pour mesurer des longueurs
  vues du dessus. Le véhicule peut être masqué par les photos voisines, l'inclinaison est lue sur
  les raccords, la vue peut être calée sur l'orthophoto, et la carte se capture en PNG.
- **Carte** : fonds IGN (plan, orthophotos, modèle de hauteur…), filaire des photos, points de
  repère des routes, cadastre, couche importée (GeoJSON, Shapefile, GeoPackage, CSV), recherche de lieux et requêteur
  route + PR. Elle peut être agrandie ou détachée dans une autre fenêtre.
- **Résultats** : liste « Mesures » gardée dans le navigateur (dernière série reprise à la visite
  suivante), export CSV et GeoJSON, fiches PDF des points et des objets (enregistrées directement,
  sans boîte d'impression), import d'un export GeoJSON pour revoir les mesures sur leur photo.

## Démarrage

La page est servie par un serveur web (le site publié, ou n'importe quel serveur web statique) : elle ne
s'ouvre plus par double-clic sur `index.html` (les fichiers Python sont lus par `fetch`). Il faut une
connexion à internet (bibliothèques, Pyodide, services de l'IGN et de Panoramax). En local, depuis
l'archive « Source code (zip) » de la dernière version (page *Releases*) décompressée :

```
python3 -m http.server 8765    # puis http://127.0.0.1:8765/
```

À la première ouverture, l'instance Panoramax de l'IGN et un jeu de photos de relevé
sont choisis par défaut : ils remplissent les prérequis des mesures. Le mode
d'emploi complet est dans [docs/GUIDE.md](docs/GUIDE.md).

## Précision

Contrôle automatique (`tests/essai-rtk.html`) : deux photos réelles à position RTK (±0,1 m), distantes de 5 m, et une
cible fictive dont la position est connue ; les visées sont calculées par l'essai, non cliquées sur le terrain. Ce n'est donc
pas une validation sur des objets mesurés sur place, mais un contrôle des calculs et de l'incertitude annoncée.

| Contrôle | Résultat | Attendu |
|---|---|---|
| Point de référence triangulé (visées croisées à 54°) | ± 0,17 m, à 1,1 cm de la cible | cible connue |
| Incertitude avant la 2e visée / obtenue | ± 0,166 m / ± 0,175 m | accord à 30 % près |
| Hauteur 1 | 3,78 m ± 0,12 m | 3,769 m |
| Hauteur 2 | 3,17 m ± 0,10 m | 3,175 m |
| Hauteur 3 | 3,47 m ± 0,11 m | 3,470 m |

Les trois hauteurs sont comparées à la valeur géométrique calculée par l'essai (accord exigé à 2 cm près ; écarts de 0 à 1 cm).

Les largeurs (bouton ↔ de la visionneuse), les chutes de pont, les dévers et l'analyse fine du LiDAR attendent encore une
comparaison à des relevés sur place. Essais détaillés et limites : [docs/GUIDE.md](docs/GUIDE.md),
rubrique « Précision ».

## Documentation

| Document | Contenu |
|---|---|
| [docs/GUIDE.md](docs/GUIDE.md) | Mode d'emploi détaillé, précision et essais, organisation du code, choix techniques |
| [docs/CALCULS.md](docs/CALCULS.md) | Calcul de chaque mesure |
| [docs/BIRDEYE.md](docs/BIRDEYE.md) | Construction de la vue du dessus et ses recalages |
| [docs/MESURES.md](docs/MESURES.md) | Modèle de caméra et moteur de calcul |
| [docs/VERSIONS.md](docs/VERSIONS.md) | Historique des versions |
| [docs/FEUILLE-DE-ROUTE.md](docs/FEUILLE-DE-ROUTE.md) | Feuille de route : calage par campagne, ajustement des raccords |
| [LICENCES-TIERCES.md](LICENCES-TIERCES.md) | Bibliothèques, données et services tiers |

## Version

**0.8.4** (10/12/2026) : calage de l'inclinaison par campagne et par véhicule (#77 : fiches des 40 journées, hauteurs de caméra ramenées à 1,90 m pour la Clio 5 blanche et 2,04 m pour les Captur), verticales automatiques en agglomération dense seulement, calage vertical manuel retiré, précision RTK vérifiée à 15 cm en altitude, carte détachée en fenêtre ordinaire (#102) et outils de travail plus rapides (#103). Détail et versions précédentes : [docs/VERSIONS.md](docs/VERSIONS.md).

## Licence

GPL v2 ou ultérieure (fichier `LICENSE`). Bibliothèques, données et
services tiers, avec leurs licences et les mentions à garder : `LICENCES-TIERCES.md`.

Données hébergées avec le site : `donnees/fr_ign_RAF20.tif`, grille du géoïde RAF20 (altitudes NGF), « Dérivé d'un
travail de l'IGN France », [Licence Ouverte Etalab](https://www.etalab.gouv.fr/licence-ouverte-open-licence/),
copie du fichier `fr_ign_RAF20.tif` du dépôt PROJ-data (cdn.proj.org).
