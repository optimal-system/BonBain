"""Collecte Copernicus Marine partagée par BonBain et ses prototypes.

Trois datasets sont extraits avec la Copernicus Marine Toolbox :
- IBI Physics : température de l'eau, courants et niveau de mer ;
- IBI Waves : hauteur, direction et période des vagues ;
- Wind global : composantes est et nord du vent de surface.

Les dépendances xarray et numpy sont chargées à la demande. La normalisation
reste ainsi testable avec la bibliothèque standard. En cas d'indisponibilité,
la collecte retourne None pour laisser le serveur utiliser son mode dégradé.
"""

import json
import logging
import math
import shutil
import subprocess
import sys
import tempfile
from argparse import Namespace
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

LOGGER = logging.getLogger("bonbain.collecte")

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

MARGE_DEGRE = 0.08
VARIABLES_REQUISES = (
    "temperature_mer_c",
    "vent_vitesse_ms",
    "vent_direction_deg",
)


def analyser_date(valeur):
    date = datetime.fromisoformat(valeur.replace("Z", "+00:00"))
    if date.tzinfo is None:
        date = date.replace(tzinfo=timezone.utc)
    return date.astimezone(timezone.utc).isoformat()


def executable_defaut():
    voisin = Path(sys.executable).with_name("copernicusmarine")
    if voisin.is_file():
        return str(voisin)
    return shutil.which("copernicusmarine") or "copernicusmarine"


def decrire(executable, dataset_id):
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


def trouver_dataset(metadonnees, dataset_id):
    for produit in metadonnees.get("products", []):
        for dataset in produit.get("datasets", []):
            if dataset.get("dataset_id") == dataset_id:
                return produit, dataset
    raise ValueError(f"Dataset absent des métadonnées : {dataset_id}")


def service(dataset, nom):
    version = dataset["versions"][0]
    for service_dataset in version["parts"][0]["services"]:
        if service_dataset.get("service_name") == nom:
            return service_dataset
    raise ValueError(f"Service {nom} absent du dataset {dataset['dataset_id']}")


def date_metadata(coordonnee, cle):
    valeur = float(coordonnee[cle])
    unite = coordonnee.get("coordinate_unit", "")
    if "milliseconds" in unite:
        valeur /= 1000.0
    return datetime.fromtimestamp(valeur, tz=timezone.utc)


def formater_temps_metadata(coordonnee, cle):
    return date_metadata(coordonnee, cle).isoformat()


def bornes_temps(executable, specification):
    dataset_id = specification["dataset_id"]
    metadonnees = decrire(executable, dataset_id)
    _, dataset = trouver_dataset(metadonnees, dataset_id)
    service_arco = service(dataset, "arco-geo-series")
    coordonnees = service_arco["variables"][0].get("coordinates", [])
    for coordonnee in coordonnees:
        if coordonnee.get("coordinate_id") == "time":
            return (
                date_metadata(coordonnee, "minimum_value"),
                date_metadata(coordonnee, "maximum_value"),
            )
    raise ValueError(f"Coordonnée time absente du dataset {dataset_id}")


def periode_demandee(executable, arguments):
    bornes = {
        specification["cle"]: bornes_temps(executable, specification)
        for specification in DATASETS
    }
    if arguments.start_datetime is None and arguments.end_datetime is None:
        debut_commun = max(minimum for minimum, _ in bornes.values())
        fin_commune = min(maximum for _, maximum in bornes.values())
        if fin_commune < debut_commun:
            raise ValueError("Les datasets n'ont aucun horodatage commun")
        return fin_commune, fin_commune, True

    debut = datetime.fromisoformat(
        analyser_date(arguments.start_datetime or arguments.end_datetime)
    )
    fin = datetime.fromisoformat(
        analyser_date(arguments.end_datetime or arguments.start_datetime)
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


def limites_plages(plages):
    plages = list(plages)
    if not plages:
        raise ValueError("Au moins une plage est nécessaire")
    return {
        "minimum_longitude": min(p["longitude"] for p in plages) - MARGE_DEGRE,
        "maximum_longitude": max(p["longitude"] for p in plages) + MARGE_DEGRE,
        "minimum_latitude": min(p["latitude"] for p in plages) - MARGE_DEGRE,
        "maximum_latitude": max(p["latitude"] for p in plages) + MARGE_DEGRE,
    }


def extraire(executable, specification, debut, fin, dossier, limites):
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
    for nom, valeur in limites.items():
        commande.extend([f"--{nom.replace('_', '-')}", str(valeur)])
    for variable in specification["variables"]:
        commande.extend(["--variable", variable])
    subprocess.run(commande, check=True)
    return sortie


def _datetime_instant(valeur):
    if valeur is None:
        return None
    if isinstance(valeur, datetime):
        if valeur.tzinfo is None:
            return valeur.replace(tzinfo=timezone.utc)
        return valeur.astimezone(timezone.utc)
    return datetime.fromisoformat(analyser_date(valeur))


def _iso_instant(valeur):
    instant = _datetime_instant(valeur)
    return instant.isoformat() if instant is not None else None


def _datetime_valeur(valeur):
    if isinstance(valeur, datetime):
        return _datetime_instant(valeur)
    texte = str(valeur).replace("T", " ")
    if texte.endswith("Z"):
        texte = texte[:-1]
    return datetime.fromisoformat(texte[:19]).replace(tzinfo=timezone.utc)


def _bornes_xarray(dataset):
    temps = dataset["time"].values
    if len(temps) == 0:
        raise ValueError("Dataset sans horodatage")
    return _datetime_valeur(temps[0]), _datetime_valeur(temps[-1])


def instant_commun(datasets):
    if not datasets:
        raise ValueError("Aucun dataset Copernicus chargé")
    bornes = [_bornes_xarray(dataset) for dataset in datasets.values()]
    debut = max(minimum for minimum, _ in bornes)
    fin = min(maximum for _, maximum in bornes)
    if fin < debut:
        raise ValueError("Les datasets chargés n'ont aucun horodatage commun")
    return fin


@contextmanager
def charger_datasets(plages, instant=None):
    import xarray as xr

    executable = executable_defaut()
    arguments = Namespace(
        start_datetime=_iso_instant(instant),
        end_datetime=_iso_instant(instant),
    )
    debut, fin, _ = periode_demandee(executable, arguments)
    limites = limites_plages(plages)
    with tempfile.TemporaryDirectory(prefix="bonbain-copernicus-") as dossier_temp:
        dossier = Path(dossier_temp)
        datasets = {}
        try:
            for specification in DATASETS:
                try:
                    chemin = extraire(
                        executable,
                        specification,
                        debut.isoformat(),
                        fin.isoformat(),
                        dossier,
                        limites,
                    )
                    datasets[specification["cle"]] = xr.open_dataset(chemin)
                except (OSError, subprocess.CalledProcessError, ValueError) as erreur:
                    LOGGER.warning(
                        "Dataset %s indisponible : %s",
                        specification["dataset_id"],
                        erreur,
                    )
            yield datasets, debut
        finally:
            for dataset in datasets.values():
                dataset.close()


def echantillonner_dataset(dataset, specification, plage, instant):
    import numpy as np

    minimum, maximum = _bornes_xarray(dataset)
    if instant < minimum or instant > maximum:
        raise ValueError(
            f"Horodatage {instant.isoformat()} hors limites "
            f"[{minimum.isoformat()}, {maximum.isoformat()}]"
        )
    variables = list(specification["variables"])
    instant_xarray = np.datetime64(
        instant.astimezone(timezone.utc).replace(tzinfo=None).isoformat(), "ns"
    )
    selection = dataset[variables].sel(
        time=instant_xarray, method="nearest"
    ).squeeze()
    tableaux = {}
    for nom in variables:
        donnees = selection[nom]
        if set(donnees.dims) != {"latitude", "longitude"}:
            raise ValueError(f"Dimensions inattendues pour {nom} : {donnees.dims}")
        tableaux[nom] = donnees.transpose("latitude", "longitude").values
    masque = np.logical_and.reduce(
        [np.isfinite(tableau) for tableau in tableaux.values()]
    )
    if not masque.any():
        return None

    latitudes, longitudes = np.meshgrid(
        dataset["latitude"].values,
        dataset["longitude"].values,
        indexing="ij",
    )
    lat_plage = math.radians(plage["latitude"])
    lon_plage = math.radians(plage["longitude"])
    lat_cellules = np.radians(latitudes)
    lon_cellules = np.radians(longitudes)
    delta_lat = lat_cellules - lat_plage
    delta_lon = lon_cellules - lon_plage
    haversine = (
        np.sin(delta_lat / 2.0) ** 2
        + math.cos(lat_plage)
        * np.cos(lat_cellules)
        * np.sin(delta_lon / 2.0) ** 2
    )
    distances = 2.0 * np.arcsin(np.sqrt(haversine))
    indices_valides = np.flatnonzero(masque.ravel())
    index = indices_valides[
        np.argmin(distances.ravel()[indices_valides])
    ]
    index_lat, index_lon = np.unravel_index(index, masque.shape)
    temps = selection["time"].values if "time" in selection.coords else instant
    return {
        "variables": {
            nom: float(tableau[index_lat, index_lon])
            for nom, tableau in tableaux.items()
        },
        "latitude": float(latitudes[index_lat, index_lon]),
        "longitude": float(longitudes[index_lat, index_lon]),
        "temps": _datetime_valeur(temps),
    }


def _copier_variables(variables, conditions, correspondances):
    for source, cible in correspondances.items():
        if source in variables and variables[source] is not None:
            conditions[cible] = float(variables[source])


def normaliser_copernicus(echantillons):
    conditions = {"source": "copernicus", "datasets": {}}
    horodatages = []
    for specification in DATASETS:
        cle = specification["cle"]
        echantillon = echantillons.get(cle)
        if not echantillon:
            continue
        variables = echantillon["variables"]
        horodatage = echantillon.get("temps")
        if horodatage is not None:
            horodatage = _datetime_valeur(horodatage)
            horodatages.append(horodatage)
        conditions["datasets"][cle] = {
            "dataset_id": specification["dataset_id"],
            "latitude": echantillon.get("latitude"),
            "longitude": echantillon.get("longitude"),
            "horodatage": horodatage.isoformat() if horodatage else None,
        }
        if cle == "phy":
            _copier_variables(
                variables,
                conditions,
                {
                    "thetao": "temperature_mer_c",
                    "uo": "courant_est_ms",
                    "vo": "courant_nord_ms",
                    "zos": "niveau_mer_m",
                },
            )
        elif cle == "wav":
            _copier_variables(
                variables,
                conditions,
                {
                    "VHM0": "vague_hauteur_m",
                    "VMDR": "vague_direction_deg",
                    "VTM02": "vague_periode_s",
                    "VTPK": "vague_periode_pic_s",
                },
            )
        elif cle == "wind":
            _copier_variables(
                variables,
                conditions,
                {
                    "eastward_wind": "vent_est_ms",
                    "northward_wind": "vent_nord_ms",
                },
            )

    if "courant_est_ms" in conditions and "courant_nord_ms" in conditions:
        conditions["courant_vitesse_ms"] = math.hypot(
            conditions["courant_est_ms"], conditions["courant_nord_ms"]
        )
    if "vent_est_ms" in conditions and "vent_nord_ms" in conditions:
        est = conditions["vent_est_ms"]
        nord = conditions["vent_nord_ms"]
        vitesse = math.hypot(est, nord)
        conditions["vent_vitesse_ms"] = vitesse
        conditions["vent_direction_deg"] = (
            0.0 if vitesse == 0.0 else math.degrees(math.atan2(-est, -nord)) % 360.0
        )
    if horodatages:
        conditions["horodatage"] = max(horodatages).isoformat()
    return conditions


def conditions_exploitables(conditions):
    if not conditions:
        return False
    for nom in VARIABLES_REQUISES:
        valeur = conditions.get(nom)
        if valeur is None or not math.isfinite(float(valeur)):
            return False
    return True


def conditions_depuis_datasets(plages, datasets, instant=None):
    plages = list(plages)
    if not datasets:
        return [None for _ in plages]
    instant_effectif = _datetime_instant(instant) or instant_commun(datasets)
    resultats = []
    for plage in plages:
        echantillons = {}
        for specification in DATASETS:
            dataset = datasets.get(specification["cle"])
            if dataset is None:
                continue
            try:
                echantillon = echantillonner_dataset(
                    dataset, specification, plage, instant_effectif
                )
            except (KeyError, OSError, ValueError) as erreur:
                LOGGER.warning(
                    "Échantillonnage %s impossible pour %s : %s",
                    specification["cle"],
                    plage["nom"],
                    erreur,
                )
                continue
            if echantillon is not None:
                echantillons[specification["cle"]] = echantillon
        conditions = normaliser_copernicus(echantillons)
        resultats.append(conditions if conditions_exploitables(conditions) else None)
    return resultats


def collecter_copernicus_plages(plages, instant=None, datasets=None):
    plages = list(plages)
    if not plages:
        return []
    if datasets is not None:
        return conditions_depuis_datasets(plages, datasets, instant)
    try:
        with charger_datasets(plages, instant) as (datasets_charges, debut):
            return conditions_depuis_datasets(plages, datasets_charges, debut)
    except (ImportError, OSError, subprocess.CalledProcessError, ValueError) as erreur:
        LOGGER.warning("Copernicus indisponible : %s", erreur)
        return [None for _ in plages]


def collecter_copernicus(plage, instant=None, datasets=None):
    return collecter_copernicus_plages([plage], instant, datasets)[0]
