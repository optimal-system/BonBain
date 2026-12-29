# BonBain

Objet décoratif pour les résidences en bord de mer : il indique la meilleure
plage où aller se baigner, grâce à une carte et des indicateurs (LEDs, aiguille).

## Architecture

```
+-------------------+   Wi-Fi / HTTP (réseau local)   +---------------------------+
| Raspberry Pico W  | <------------------------------ | Serveur BonBain (Python)  |
| - LED score       |    GET /bonbain (JSON compact)    |  - base des plages        |
| - LED vent        |    GET /bonbain/plages            |  - collecte Copernicus    |
| - aiguille vent   |    GET /bonbain/carte (PNG)       |  - algorithme OPSYS       |
+-------------------+                                  |  - analyse / classement   |
                                                       |  - affichage carte        |
                                                       +---------------------------+
```

- **Base de données des plages** (`bonbain/base_plages.py`) : nom, mer,
  longitude/latitude, orientation par rapport à la mer, hauteurs d'eau selon
  coefficient de marée, type de plage, fréquentation et description.
- **Collecte** (`bonbain/collecte.py`) : une extraction groupée par évaluation
  avec la Copernicus Marine Toolbox, puis échantillonnage de la cellule marine
  valide la plus proche de chaque plage :
  - `cmems_mod_ibi_phy_anfc_0.027deg-2D_PT1H-m` : température de l'eau,
    courants et niveau de mer ;
  - `cmems_mod_ibi_wav_anfc_0.027deg_PT1H-i` : hauteur, direction et période
    des vagues ;
  - `cmems_obs-wind_glo_phy_nrt_l4_0.125deg_PT1H` : composantes est et nord
    du vent, converties en vitesse et direction météorologique.
- **Période** : sans date explicite, le dernier horodatage commun aux trois
  datasets est utilisé. Une période hors limites est refusée avant téléchargement.
- **Mode dégradé** : si les données nécessaires sont indisponibles, des
  conditions simulées permettent au serveur de répondre au Pico W.
- **Algorithme OPSYS** (`bonbain/opsys.py`) : horaire des marées, coefficient
  (20 à 120) et hauteur d'eau à partir d'un modèle harmonique simplifié calé
  sur le port de référence de Brest.
- **Analyse** (`bonbain/analyse.py`) : hauteur d'eau (25 %), force du vent
  (20 %), orientation du vent (15 %), vagues (10 %), type de plage (10 %),
  température de l'eau (15 %) et fréquentation (5 %). Les poids sont recalculés
  si un critère est absent. La note des vagues combine la hauteur significative
  (70 %) et leur direction (30 %) : 100/100 jusqu'à 0,3 m, 0/100 à partir de
  1,5 m. Les courants sont exposés sans être notés.
- **Affichage** (`bonbain/affichage.py`) : LED score global, LED vent et
  aiguille de direction. Le vent est affiché en nœuds ; les données JSON
  conservent les m/s et ajoutent aussi la valeur convertie en nœuds.
- **Serveur** (`bonbain/serveur.py`) : serveur HTTP à utiliser **sur le réseau
  local uniquement**, jamais exposé sur Internet.
- **Client Pico W** (`pico_w/pico_bonbain.py`) : client MicroPython qui
  interroge le serveur et pilote LEDs et servo.

## Installation

Python 3.10 ou plus récent est requis par la Copernicus Marine Toolbox.

```bash
python -m pip install matplotlib copernicusmarine
copernicusmarine login
```

Le compte Copernicus Marine est gratuit. Les identifiants sont lus par la
Toolbox depuis sa configuration locale ou ses variables d'environnement ; ils
ne doivent pas être écrits dans le code.

## Utilisation

Analyse ponctuelle avec le dernier horodatage commun. Le programme affiche le
détail des trois plages dans le terminal et génère deux fichiers :

- `resultats/carte_bonbain.png` : la carte et les indicateurs ;
- `resultats/resultats_bonbain.txt` : le rapport texte avec scores, notes des
  vagues, vent en nœuds, température de l'eau, source et horodatage.

```bash
python -m bonbain
```

Pour choisir un horodatage UTC explicite ou désactiver un des deux formats :

```bash
python -m bonbain --instant "2026-12-27T12:00:00Z" --sans-carte
python -m bonbain --sans-rapport
python -m bonbain --carte /tmp/bonbain.png --rapport /tmp/bonbain.txt
```

Démarrer le serveur pour le Pico W (réseau local) :

```bash
python -m bonbain --serveur --port 8266
```

Prototype de lecture texte des trois datasets sur la zone de Ploumanac'h :

```bash
python prototypes/lecture_ibi_ploumanach.py --metadata-only
python prototypes/lecture_ibi_ploumanach.py
```

Sur le Pico W : copier `pico_w/pico_bonbain.py`, renseigner `WIFI_SSID`,
`WIFI_MDP` et `SERVEUR_BONBAIN` (adresse IP du serveur sur le réseau local).

## Tests

```bash
python -m unittest discover -s tests -v
```

Les tests unitaires n'ont pas besoin d'identifiants Copernicus ni de réseau.
