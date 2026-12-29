"""Prototype de lecture texte des datasets Copernicus à Ploumanac'h.

Installation dans un environnement virtuel :
    python -m pip install copernicusmarine
    copernicusmarine login

Métadonnées sans téléchargement de données :
    python prototypes/lecture_ibi_ploumanach.py --metadata-only

Lecture d'un horodatage et affichage des cellules, sans graphique. Sans dates
explicites, le dernier horodatage commun aux datasets est utilisé :
    python prototypes/lecture_ibi_ploumanach.py
    python prototypes/lecture_ibi_ploumanach.py \
        --start-datetime "2026-12-27T00:00:00Z" \
        --end-datetime "2026-12-27T23:00:00Z"

Les identifiants sont lus par la Toolbox depuis sa configuration locale ou ses
variables d'environnement. Ils ne doivent pas être écrits dans ce fichier.
"""

import argparse
import json
import math
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DATASETS = (
    {
        "cle": "phy",
        "titre": "IBI Physics — champs de surface horaires moyens",
        "dataset_id": "cmems_mod_ibi_phy_anfc_0.027deg-2D_PT1H-m",
        "variables": ("thetao", "uo", "vo", "zos"),
    },
    {
        "cle": "wav",
        "titre": "IBI Waves — champs de vagues horaires instantanés",
        "dataset_id": "cmems_mod_ibi_wav_anfc_0.027deg_PT1H-i",
        "variables": ("VHM0", "VMDR", "VTM02", "VTPK"),
    },
    {
        "cle": "wind",
        "titre": "WIND_GLO_PHY_L4_NRT_012_004 — vent de surface horaire L4 NRT",
        "dataset_id": "cmems_obs-wind_glo_phy_nrt_l4_0.125deg_PT1H",
        "variables": ("eastward_wind", "northward_wind"),
    },
)

LONGITUDE_MIN = -3.56
LONGITUDE_MAX = -3.44
LATITUDE_MIN = 48.79
LATITUDE_MAX = 48.87


def _analyser_date(valeur):
    date = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return date.astimezone(timezone.utc).isoformat()


def _executable_defaut():
    voisin = Path(sys.executable).with_name("copernicusmarine")
    if voisin.is_file():
        return str(voisin)
    return shutil.which("copernicusmarine") or "copernicusmarine"


def _analyser_arguments():
    analyseur = argparse.ArgumentParser(
        description="Lit les datasets Copernicus et affiche leurs valeurs en texte."
    )
    analyseur.add_argument(
        "--metadata-only",
        action="store_true",
        help="affiche les métadonnées sans télécharger les valeurs",
    )
    analyseur.add_argument(
        "--start-datetime",
        default=None,
        help="début UTC ; par défaut, dernier horodatage commun aux datasets",
    )
    analyseur.add_argument(
        "--end-datetime",
        default=None,
        help="fin UTC ; par défaut, identique au début",
    )
    analyseur.add_argument(
        "--copernicusmarine",
        default=_executable_defaut(),
        help="chemin de l'exécutable Copernicus Marine Toolbox",
    )
    return analyseur.parse_args()


def _decrire(executable, dataset_id):
    resultat = subprocess.run(
        [
            executable,
            "describe",
            "--dataset-id",
            dataset_id,
            "--return-fields",
            "all",
            "--disable-progress-bar",
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(resultat.stdout)


def _trouver_dataset(metadonnees, dataset_id):
    for produit in metadonnees.get("products", []):
        for dataset in produit.get("datasets", []):
            if dataset.get("dataset_id") == dataset_id:
                return produit, dataset
    raise ValueError(f"Dataset absent des métadonnées : {dataset_id}")


def _service(dataset, nom):
    version = dataset["versions"][0]
    for service in version["parts"][0]["services"]:
        if service.get("service_name") == nom:
            return service
    raise ValueError(f"Service {nom} absent du dataset {dataset['dataset_id']}")


def _date_metadata(coordonnee, cle):
    valeur = float(coordonnee[cle])
    unite = coordonnee.get("coordinate_unit", "")
    if "milliseconds" in unite:
        valeur /= 1000.0
    return datetime.fromtimestamp(valeur, tz=timezone.utc)


def _formater_temps_metadata(coordonnee, cle):
    return _date_metadata(coordonnee, cle).isoformat()


def _afficher_metadonnees(executable, specification):
    dataset_id = specification["dataset_id"]
    metadonnees = _decrire(executable, dataset_id)
    produit, dataset = _trouver_dataset(metadonnees, dataset_id)
    version = dataset["versions"][0]
    variables = _service(dataset, "original-files")["variables"]
    service_arco = _service(dataset, "arco-geo-series")
    coordonnees = service_arco["variables"][0].get("coordinates", [])

    print(f"\n=== {specification['titre']} ===")
    print(f"Produit : {produit['product_id']} — {produit['title']}")
    print(f"Dataset : {dataset_id}")
    print(f"Nom : {dataset.get('dataset_name', 'non renseigné')}")
    print(f"Version : {version.get('label', 'non renseignée')}")
    print("Variables :")
    for variable in variables:
        print(
            f"  {variable['short_name']} [{variable.get('units', '')}] — "
            f"{variable.get('standard_name', '')}"
        )
    print("Coordonnées du service ARCO :")
    for coordonnee in coordonnees:
        nom = coordonnee["coordinate_id"]
        if nom == "time":
            minimum = _formater_temps_metadata(coordonnee, "minimum_value")
            maximum = _formater_temps_metadata(coordonnee, "maximum_value")
            print(f"  {nom} : {minimum} à {maximum}")
        else:
            print(
                f"  {nom} : {coordonnee['minimum_value']} à "
                f"{coordonnee['maximum_value']}, pas {coordonnee.get('step')}"
            )


def _bornes_temps(executable, specification):
    dataset_id = specification["dataset_id"]
    metadonnees = _decrire(executable, dataset_id)
    _, dataset = _trouver_dataset(metadonnees, dataset_id)
    service = _service(dataset, "arco-geo-series")
    coordonnees = service["variables"][0].get("coordinates", [])
    for coordonnee in coordonnees:
        if coordonnee.get("coordinate_id") == "time":
            return (
                _date_metadata(coordonnee, "minimum_value"),
                _date_metadata(coordonnee, "maximum_value"),
            )
    raise ValueError(f"Coordonnée time absente du dataset {dataset_id}")


def _periode_demandee(executable, arguments):
    bornes = {
        specification["cle"]: _bornes_temps(executable, specification)
        for specification in DATASETS
    }
    if arguments.start_datetime is None and arguments.end_datetime is None:
        debut_commun = max(minimum for minimum, _ in bornes.values())
        fin_commune = min(maximum for _, maximum in bornes.values())
        if fin_commune < debut_commun:
            raise ValueError("Les datasets n'ont aucun horodatage commun")
        return fin_commune, fin_commune, True

    debut = datetime.fromisoformat(
        _analyser_date(arguments.start_datetime or arguments.end_datetime)
    )
    fin = datetime.fromisoformat(
        _analyser_date(arguments.end_datetime or arguments.start_datetime)
    )
    if debut > fin:
        raise ValueError("La date de début doit précéder la date de fin")
    for specification in DATASETS:
        minimum, maximum = bornes[specification["cle"]]
        if debut < minimum or fin > maximum:
            raise ValueError(
                f"Période [{debut.isoformat()}, {fin.isoformat()}] hors limites "
                f"pour {specification['dataset_id']} : "
                f"[{minimum.isoformat()}, {maximum.isoformat()}]"
            )
    return debut, fin, False


def _extraire(executable, specification, debut, fin, dossier):
    sortie = dossier / f"copernicus-{specification['cle']}.nc"
    commande = [
        executable,
        "subset",
        "--dataset-id",
        specification["dataset_id"],
        "--start-datetime",
        debut,
        "--end-datetime",
        fin,
        "--minimum-longitude",
        str(LONGITUDE_MIN),
        "--maximum-longitude",
        str(LONGITUDE_MAX),
        "--minimum-latitude",
        str(LATITUDE_MIN),
        "--maximum-latitude",
        str(LATITUDE_MAX),
        "--coordinates-selection-method",
        "outside",
        "--output-directory",
        str(dossier),
        "--output-filename",
        sortie.name,
        "--file-format",
        "netcdf",
        "--overwrite",
        "--disable-progress-bar",
    ]
    for variable in specification["variables"]:
        commande.extend(["--variable", variable])
    subprocess.run(commande, check=True)
    return sortie


def _formater_nombre(valeur):
    nombre = float(valeur)
    if not math.isfinite(nombre):
        return "NaN"
    return f"{nombre:.6g}"


def _formater_temps(valeur):
    texte = str(valeur).replace("T", " ")
    if texte.endswith("Z"):
        return texte
    return f"{texte[:19]}Z"


def _afficher_valeurs(chemin, specification):
    import xarray as xr

    with xr.open_dataset(chemin) as dataset:
        print(f"Fichier : {chemin.name}")
        print(f"Dimensions : {dict(dataset.sizes)}")
        unites = ", ".join(
            f"{nom} [{dataset[nom].attrs.get('units', '')}]"
            for nom in specification["variables"]
        )
        print(f"Unités : {unites}")
        for temps in dataset["time"].values:
            for latitude in dataset["latitude"].values:
                for longitude in dataset["longitude"].values:
                    selection = dataset[list(specification["variables"])].sel(
                        time=temps, latitude=latitude, longitude=longitude
                    ).squeeze()
                    valeurs = []
                    for nom in specification["variables"]:
                        tableau = selection[nom].values
                        if tableau.size != 1:
                            raise ValueError(
                                f"Valeur non scalaire pour {nom} : dimensions {tableau.shape}"
                            )
                        valeurs.append(f"{nom}={_formater_nombre(tableau.item())}")
                    print(
                        f"temps={_formater_temps(temps)} "
                        f"lat={float(latitude):.6f} lon={float(longitude):.6f} "
                        + " ".join(valeurs)
                    )


def _executer(arguments):
    print("Prototype BonBain — Copernicus Marine — Ploumanac'h")
    print(
        f"Zone : longitude {LONGITUDE_MIN} à {LONGITUDE_MAX}, "
        f"latitude {LATITUDE_MIN} à {LATITUDE_MAX}",
        flush=True,
    )
    if arguments.metadata_only:
        for specification in DATASETS:
            _afficher_metadonnees(arguments.copernicusmarine, specification)
        return 0

    debut, fin, automatique = _periode_demandee(
        arguments.copernicusmarine, arguments
    )
    if automatique:
        print(f"Dernier horodatage commun : {debut.isoformat()}")
    else:
        print(f"Période : {debut.isoformat()} à {fin.isoformat()}")

    with tempfile.TemporaryDirectory(
        prefix="bonbain-copernicus-"
    ) as dossier_temporaire:
        dossier = Path(dossier_temporaire)
        for specification in DATASETS:
            print(f"\n=== {specification['titre']} ===")
            print(f"Dataset : {specification['dataset_id']}", flush=True)
            chemin = _extraire(
                arguments.copernicusmarine,
                specification,
                debut.isoformat(),
                fin.isoformat(),
                dossier,
            )
            _afficher_valeurs(chemin, specification)
    return 0


def main():
    arguments = _analyser_arguments()
    try:
        return _executer(arguments)
    except ImportError:
        print(
            "Dépendance Python manquante : installez copernicusmarine dans "
            "le même environnement que ce script.",
            file=sys.stderr,
        )
        return 2
    except (FileNotFoundError, ValueError) as erreur:
        print(f"Erreur : {erreur}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as erreur:
        print(
            "La Toolbox Copernicus a échoué. Vérifiez votre connexion avec "
            "`copernicusmarine login` et la période demandée.",
            file=sys.stderr,
        )
        return erreur.returncode or 1


if __name__ == "__main__":
    sys.exit(main())
