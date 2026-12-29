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
import math
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bonbain.collecte as collecte

DATASETS = collecte.DATASETS

LIMITES = {
    "minimum_longitude": -3.56,
    "maximum_longitude": -3.44,
    "minimum_latitude": 48.79,
    "maximum_latitude": 48.87,
}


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
        default=collecte.executable_defaut(),
        help="chemin de l'exécutable Copernicus Marine Toolbox",
    )
    return analyseur.parse_args()


def _afficher_metadonnees(executable, specification):
    dataset_id = specification["dataset_id"]
    metadonnees = collecte.decrire(executable, dataset_id)
    produit, dataset = collecte.trouver_dataset(metadonnees, dataset_id)
    version = dataset["versions"][0]
    variables = collecte.service(dataset, "original-files")["variables"]
    service_arco = collecte.service(dataset, "arco-geo-series")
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
            minimum = collecte.formater_temps_metadata(coordonnee, "minimum_value")
            maximum = collecte.formater_temps_metadata(coordonnee, "maximum_value")
            print(f"  {nom} : {minimum} à {maximum}")
        else:
            print(
                f"  {nom} : {coordonnee['minimum_value']} à "
                f"{coordonnee['maximum_value']}, pas {coordonnee.get('step')}"
            )


def _extraire(executable, specification, debut, fin, dossier):
    return collecte.extraire(
        executable, specification, debut, fin, dossier, LIMITES
    )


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
        f"Zone : longitude {LIMITES['minimum_longitude']} à "
        f"{LIMITES['maximum_longitude']}, latitude "
        f"{LIMITES['minimum_latitude']} à {LIMITES['maximum_latitude']}",
        flush=True,
    )
    if arguments.metadata_only:
        for specification in DATASETS:
            _afficher_metadonnees(arguments.copernicusmarine, specification)
        return 0

    debut, fin, automatique = collecte.periode_demandee(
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
