"""Tests du projet BonBain."""

import io
import tempfile
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

import bonbain.__main__ as principal
import bonbain.analyse as analyse
import bonbain.base_plages as base_plages
import bonbain.collecte as collecte
import bonbain.opsys as opsys
import bonbain.serveur as serveur


def echantillons_exemple():
    temps = datetime(2026, 12, 27, 23, tzinfo=timezone.utc)
    return {
        "phy": {
            "variables": {"thetao": 16.4, "uo": 0.3, "vo": -0.4, "zos": 1.2},
            "latitude": 48.83,
            "longitude": -3.50,
            "temps": temps,
        },
        "wav": {
            "variables": {"VHM0": 0.8, "VMDR": 250.0, "VTM02": 4.5, "VTPK": 7.0},
            "latitude": 48.83,
            "longitude": -3.50,
            "temps": temps,
        },
        "wind": {
            "variables": {"eastward_wind": 3.0, "northward_wind": 4.0},
            "latitude": 48.875,
            "longitude": -3.4375,
            "temps": temps,
        },
    }


def conditions_exemple():
    return collecte.normaliser_copernicus(echantillons_exemple())


def classement_exemple():
    rapports = [
        analyse.evaluer_plage(plage, conditions_exemple(), 100, 5)
        for plage in base_plages.base_plages()
    ]
    return analyse.classer_plages(rapports)


class TestBasePlages(unittest.TestCase):
    def test_tourony(self):
        plage = base_plages.tourony()
        self.assertEqual(plage["nom"], "Tourony")
        self.assertEqual(plage["mer"], "Manche")
        self.assertAlmostEqual(plage["latitude"], 48.829045)
        self.assertAlmostEqual(plage["longitude"], -3.495338)
        self.assertEqual(plage["orientation_mer"], (340, 30))
        self.assertEqual(plage["hauteurs_eau_coef"], ((20, 0), (50, 5), (70, 7), (120, 10)))
        self.assertIn("château", plage["description"])

    def test_base_non_vide(self):
        plages = base_plages.base_plages()
        self.assertGreaterEqual(len(plages), 1)
        for plage in plages:
            self.assertIn("nom", plage)
            self.assertIn("hauteurs_eau_coef", plage)


class TestOPSYS(unittest.TestCase):
    def test_hauteur_mer_positive(self):
        for heure in range(24):
            instant = datetime(2025, 7, 15, heure, tzinfo=timezone.utc)
            self.assertGreaterEqual(opsys.hauteur_mer(instant), 0.0)

    def test_deux_marees_par_jour(self):
        horaire = opsys.horaire_marees(date(2025, 7, 15))
        self.assertGreaterEqual(len(horaire), 2)
        types = [entree["type"] for entree in horaire]
        self.assertIn("PM", types)
        self.assertIn("BM", types)

    def test_coefficient_borne(self):
        for jour in (date(2025, 1, 1), date(2025, 7, 15), date(2025, 10, 5)):
            coefficient = opsys.coefficient_maree(jour)
            self.assertGreaterEqual(coefficient, 20)
            self.assertLessEqual(coefficient, 120)

    def test_hauteur_eau_plage_interpolation(self):
        plage = base_plages.tourony()
        self.assertEqual(opsys.hauteur_eau_plage(plage, 20)[0], 0)
        self.assertEqual(opsys.hauteur_eau_plage(plage, 50)[0], 5)
        self.assertEqual(opsys.hauteur_eau_plage(plage, 70)[0], 7)
        self.assertEqual(opsys.hauteur_eau_plage(plage, 120)[0], 10)
        self.assertAlmostEqual(opsys.hauteur_eau_plage(plage, 60)[0], 6.0)

    def test_type_plage_selon_coef(self):
        plage = base_plages.tourony()
        self.assertEqual(opsys.type_plage(plage, 20), "boue")
        self.assertEqual(opsys.type_plage(plage, 50), "galets")
        self.assertEqual(opsys.type_plage(plage, 100), "sable")
        self.assertEqual(opsys.type_plage(plage, 120), "sable")


class TestCollecte(unittest.TestCase):
    def test_normaliser_copernicus(self):
        conditions = conditions_exemple()
        self.assertAlmostEqual(conditions["temperature_mer_c"], 16.4)
        self.assertAlmostEqual(conditions["courant_vitesse_ms"], 0.5)
        self.assertAlmostEqual(conditions["niveau_mer_m"], 1.2)
        self.assertAlmostEqual(conditions["vague_hauteur_m"], 0.8)
        self.assertAlmostEqual(conditions["vague_direction_deg"], 250.0)
        self.assertAlmostEqual(conditions["vague_periode_s"], 4.5)
        self.assertAlmostEqual(conditions["vague_periode_pic_s"], 7.0)
        self.assertAlmostEqual(conditions["vent_vitesse_ms"], 5.0)
        self.assertAlmostEqual(conditions["vent_direction_deg"], 216.869898, places=5)
        self.assertEqual(conditions["source"], "copernicus")
        self.assertEqual(
            conditions["horodatage"], "2026-12-27T23:00:00+00:00"
        )
        self.assertEqual(set(conditions["datasets"]), {"phy", "wav", "wind"})

    def test_normaliser_vent_calme(self):
        conditions = collecte.normaliser_copernicus({
            "wind": {"variables": {"eastward_wind": 0.0, "northward_wind": 0.0}}
        })
        self.assertEqual(conditions["vent_vitesse_ms"], 0.0)
        self.assertEqual(conditions["vent_direction_deg"], 0.0)

    def test_directions_cardinales_du_vent(self):
        cas = (
            (1.0, 0.0, 270.0),
            (0.0, 1.0, 180.0),
            (-1.0, 0.0, 90.0),
            (0.0, -1.0, 0.0),
        )
        for est, nord, direction in cas:
            with self.subTest(est=est, nord=nord):
                conditions = collecte.normaliser_copernicus({
                    "wind": {
                        "variables": {
                            "eastward_wind": est,
                            "northward_wind": nord,
                        }
                    }
                })
                self.assertAlmostEqual(conditions["vent_direction_deg"], direction)

    def test_conditions_exploitables(self):
        self.assertTrue(collecte.conditions_exploitables(conditions_exemple()))
        self.assertFalse(collecte.conditions_exploitables({}))
        incomplet = conditions_exemple()
        del incomplet["temperature_mer_c"]
        self.assertFalse(collecte.conditions_exploitables(incomplet))

    def test_limites_plages(self):
        plages = base_plages.base_plages()
        limites = collecte.limites_plages(plages)
        self.assertLessEqual(
            limites["minimum_longitude"], min(p["longitude"] for p in plages)
        )
        self.assertGreaterEqual(
            limites["maximum_longitude"], max(p["longitude"] for p in plages)
        )
        self.assertLessEqual(
            limites["minimum_latitude"], min(p["latitude"] for p in plages)
        )
        self.assertGreaterEqual(
            limites["maximum_latitude"], max(p["latitude"] for p in plages)
        )

    def test_collecte_vide_ou_sans_dataset(self):
        self.assertEqual(collecte.collecter_copernicus_plages([]), [])
        plage = base_plages.tourony()
        self.assertEqual(
            collecte.collecter_copernicus_plages([plage], datasets={}), [None]
        )

    def test_periode_automatique_et_validation(self):
        bornes = {
            "phy": (
                datetime(2024, 10, 18, tzinfo=timezone.utc),
                datetime(2027, 1, 6, 23, tzinfo=timezone.utc),
            ),
            "wav": (
                datetime(2024, 11, 25, tzinfo=timezone.utc),
                datetime(2027, 1, 6, 23, tzinfo=timezone.utc),
            ),
            "wind": (
                datetime(2024, 6, 13, 4, tzinfo=timezone.utc),
                datetime(2026, 12, 27, 23, tzinfo=timezone.utc),
            ),
        }
        with patch(
            "bonbain.collecte.bornes_temps",
            side_effect=lambda executable, spec: bornes[spec["cle"]],
        ):
            arguments = Namespace(start_datetime=None, end_datetime=None)
            debut, fin, automatique = collecte.periode_demandee("factice", arguments)
            self.assertTrue(automatique)
            self.assertEqual(debut, bornes["wind"][1])
            self.assertEqual(fin, bornes["wind"][1])

            arguments = Namespace(
                start_datetime="2026-12-28T12:00:00Z", end_datetime=None
            )
            with self.assertRaisesRegex(ValueError, "hors limites"):
                collecte.periode_demandee("factice", arguments)


class TestEchantillonnageXarray(unittest.TestCase):
    def test_selection_utc_et_cellule_valide(self):
        try:
            import numpy as np
            import xarray as xr
        except ImportError:
            self.skipTest("numpy et xarray sont optionnels pour les tests unitaires")

        specification = collecte.DATASETS[0]
        donnees = {}
        for index, nom in enumerate(specification["variables"]):
            valeurs = np.full((1, 2, 2), 99.0)
            valeurs[0, 1, 1] = np.nan
            valeurs[0, 1, 0] = 16.4 + index
            donnees[nom] = (("time", "latitude", "longitude"), valeurs)
        dataset = xr.Dataset(
            donnees,
            coords={
                "time": np.array(["2026-12-27T23:00:00"], dtype="datetime64[ns]"),
                "latitude": np.array([48.80, 48.84]),
                "longitude": np.array([-3.52, -3.48]),
            },
        )
        try:
            echantillon = collecte.echantillonner_dataset(
                dataset,
                specification,
                base_plages.tourony(),
                datetime(2026, 12, 27, 23, tzinfo=timezone.utc),
            )
        finally:
            dataset.close()
        self.assertEqual(echantillon["latitude"], 48.84)
        self.assertEqual(echantillon["longitude"], -3.52)
        self.assertEqual(echantillon["variables"]["thetao"], 16.4)
        self.assertEqual(
            echantillon["temps"],
            datetime(2026, 12, 27, 23, tzinfo=timezone.utc),
        )


class TestAnalyse(unittest.TestCase):
    def test_note_hauteur_eau(self):
        self.assertEqual(analyse.note_hauteur_eau(0.0), 0.0)
        self.assertEqual(analyse.note_hauteur_eau(5.0), 100.0)
        self.assertLess(analyse.note_hauteur_eau(1.5), analyse.note_hauteur_eau(5.0))

    def test_note_vent_force(self):
        self.assertEqual(analyse.note_vent_force(2.0), 100.0)
        self.assertEqual(analyse.note_vent_force(15.0), 0.0)
        self.assertGreater(analyse.note_vent_force(4.0), analyse.note_vent_force(9.0))

    def test_note_vent_orientation(self):
        self.assertLess(analyse.note_vent_orientation(0.0, (340, 30)), 50.0)
        self.assertGreater(analyse.note_vent_orientation(180.0, (340, 30)), 80.0)
        self.assertLess(analyse.note_vent_orientation(265.0, (240, 290)), 50.0)
        self.assertGreater(analyse.note_vent_orientation(65.0, (240, 290)), 50.0)

    def test_note_vague_hauteur(self):
        self.assertEqual(analyse.note_vague_hauteur(0.3), 100.0)
        self.assertEqual(analyse.note_vague_hauteur(1.5), 0.0)
        self.assertEqual(analyse.note_vague_hauteur(0.9), 50.0)
        self.assertGreater(
            analyse.note_vague_hauteur(0.4), analyse.note_vague_hauteur(1.0)
        )

    def test_note_vagues(self):
        self.assertAlmostEqual(
            analyse.note_vagues(0.9, 180.0, (340, 30)), 65.0
        )
        self.assertAlmostEqual(
            analyse.note_vagues(0.3, 5.0, (340, 30)), 70.0
        )

    def test_conversion_noeuds(self):
        self.assertAlmostEqual(analyse.noeuds_depuis_ms(1.0), 1.94384449244)
        self.assertIsNone(analyse.noeuds_depuis_ms(None))

    def test_note_temperature(self):
        self.assertEqual(analyse.note_temperature(22.0), 100.0)
        self.assertEqual(analyse.note_temperature(14.0), 0.0)
        self.assertGreater(analyse.note_temperature(22.0), analyse.note_temperature(16.0))

    def test_couleur_score(self):
        self.assertEqual(analyse.couleur_score(80.0), "vert")
        self.assertEqual(analyse.couleur_score(60.0), "orange")
        self.assertEqual(analyse.couleur_score(30.0), "rouge")

    def test_couleur_vent(self):
        self.assertEqual(analyse.couleur_vent(3.0), "bleu")
        self.assertEqual(analyse.couleur_vent(9.0), "violet")

    def test_note_globale_ponderee(self):
        notes = {critere: 100.0 for critere in analyse.POIDS_CRITERES}
        self.assertEqual(analyse.note_globale(notes), 100.0)
        notes = {critere: 0.0 for critere in analyse.POIDS_CRITERES}
        self.assertEqual(analyse.note_globale(notes), 0.0)

    def test_note_globale_repondere(self):
        notes = {"hauteur_eau": 100.0, "vent_force": 0.0}
        self.assertEqual(analyse.note_globale(notes), 55.6)
        self.assertEqual(analyse.note_globale({}), 0.0)

    def test_frequentation(self):
        plage = base_plages.tourony()
        self.assertEqual(analyse.niveau_frequentation(plage, 1), "faible")
        self.assertEqual(analyse.niveau_frequentation(plage, 5), "moyen")
        self.assertEqual(analyse.niveau_frequentation(plage, 8), "bondé")

    def test_evaluer_plage_complete(self):
        plage = base_plages.tourony()
        rapport = analyse.evaluer_plage(
            plage, conditions_exemple(), coefficient=100, periode=2
        )
        self.assertEqual(rapport["nom"], "Tourony")
        self.assertEqual(rapport["couleur_led"], "vert")
        self.assertEqual(rapport["led_vent"], "bleu")
        self.assertEqual(rapport["type_plage"], "sable")
        self.assertGreater(rapport["score"], 75.0)
        self.assertEqual(rapport["vague_hauteur_m"], 0.8)
        self.assertAlmostEqual(rapport["notes_detail"]["vagues"], 70.8, places=1)
        self.assertEqual(rapport["vitesse_vent_noeuds"], 9.7)
        self.assertEqual(rapport["vitesse_vent_ms"], 5.0)
        self.assertEqual(rapport["source"], "copernicus")
        self.assertNotIn("ensoleillement", rapport["notes_detail"])

    def test_evaluer_plage_sans_temperature(self):
        plage = base_plages.tourony()
        conditions = conditions_exemple()
        del conditions["temperature_mer_c"]
        rapport = analyse.evaluer_plage(plage, conditions, coefficient=100, periode=2)
        self.assertNotIn("temperature", rapport["notes_detail"])
        self.assertIsNone(rapport["temperature_mer_c"])

    def test_evaluer_plage_sans_vagues(self):
        plage = base_plages.tourony()
        conditions = conditions_exemple()
        del conditions["vague_hauteur_m"]
        del conditions["vague_direction_deg"]
        rapport = analyse.evaluer_plage(plage, conditions, coefficient=100, periode=2)
        self.assertNotIn("vagues", rapport["notes_detail"])
        self.assertIsNone(rapport["vague_hauteur_m"])
        self.assertIsNone(rapport["vague_direction_deg"])

    def test_classer_plages(self):
        rapports = [
            {"nom": "a", "score": 40.0},
            {"nom": "b", "score": 90.0},
            {"nom": "c", "score": 65.0},
        ]
        classement = analyse.classer_plages(rapports)
        self.assertEqual([r["nom"] for r in classement], ["b", "c", "a"])


class TestServeur(unittest.TestCase):
    def test_etat_compact(self):
        classement = [
            {"nom": "Tourony", "score": 80.0, "couleur_led": "vert",
             "led_vent": "bleu", "direction_vent_deg": 180.0,
             "vitesse_vent_ms": 2.0, "vitesse_vent_noeuds": 3.9,
             "vague_hauteur_m": 0.4},
        ]
        etat = serveur.etat_compact(classement, 70)
        self.assertEqual(etat["meilleure_plage"], "Tourony")
        self.assertEqual(etat["led_score"], "vert")
        self.assertEqual(etat["led_vent"], "bleu")
        self.assertEqual(etat["aiguille_vent_deg"], 180.0)
        self.assertEqual(etat["vitesse_vent_noeuds"], 3.9)
        self.assertEqual(etat["vague_hauteur_m"], 0.4)
        self.assertEqual(etat["coefficient_maree"], 70)

    def test_collecte_degradee_simulation(self):
        plage = base_plages.tourony()
        with patch(
            "bonbain.serveur.collecte.collecter_copernicus_plages",
            return_value=[None],
        ):
            conditions = serveur.collecter_conditions(plage)
        self.assertEqual(conditions["source"], "simulation")
        self.assertNotIn("temperature_air_c", conditions)
        self.assertNotIn("ensoleillement_pct", conditions)

    def test_collecte_groupee_avec_repli_individuel(self):
        plages = base_plages.base_plages()[:2]
        with patch(
            "bonbain.serveur.collecte.collecter_copernicus_plages",
            return_value=[conditions_exemple(), None],
        ):
            conditions = serveur.collecter_conditions_plages(plages)
        self.assertEqual(
            [valeurs["source"] for valeurs in conditions],
            ["copernicus", "simulation"],
        )

    def test_pipeline_complet_serveur(self):
        plages = base_plages.base_plages()
        with patch(
            "bonbain.serveur.collecte.collecter_copernicus_plages",
            return_value=[conditions_exemple() for _ in plages],
        ) as collecter:
            classement, coefficient = serveur.evaluer_toutes_plages(
                jour=date(2025, 7, 15), periode=5
            )
        self.assertEqual(collecter.call_count, 1)
        self.assertGreaterEqual(len(classement), 1)
        self.assertGreaterEqual(coefficient, 20)
        scores = [r["score"] for r in classement]
        self.assertEqual(scores, sorted(scores, reverse=True))
        for rapport in classement:
            self.assertIn(rapport["couleur_led"], ("vert", "orange", "rouge"))
            self.assertIn(rapport["led_vent"], ("bleu", "violet"))
            self.assertGreaterEqual(rapport["direction_vent_deg"], 0.0)
            self.assertLessEqual(rapport["direction_vent_deg"], 360.0)
            self.assertIn("vague_hauteur_m", rapport)
            self.assertNotIn("ensoleillement", rapport["notes_detail"])


class TestRapportTexte(unittest.TestCase):
    def test_contient_trois_plages_vagues_et_noeuds(self):
        texte = principal.formater_classement(classement_exemple(), 33)
        for plage in base_plages.base_plages():
            self.assertIn(plage["nom"], texte)
        self.assertEqual(texte.count("   Vent :"), 3)
        self.assertEqual(texte.count("   Vagues :"), 3)
        self.assertIn("nœuds", texte)
        self.assertNotIn("m/s", texte)
        self.assertIn("Vagues : 0.80 m", texte)
        self.assertIn("vagues=", texte)

    def test_affichage_et_fichier_sont_identiques(self):
        classement = classement_exemple()
        attendu = principal.formater_classement(classement, 33)
        with redirect_stdout(io.StringIO()) as sortie:
            affiche = principal.afficher_classement(classement, 33)
        self.assertEqual(affiche, attendu)
        self.assertEqual(sortie.getvalue(), attendu)
        with tempfile.TemporaryDirectory() as dossier:
            chemin = Path(dossier) / "rapport.txt"
            ecrit = principal.enregistrer_rapport(chemin, classement, 33)
            self.assertEqual(ecrit, attendu)
            self.assertEqual(chemin.read_text(encoding="utf-8"), attendu)


class TestAffichageNoeuds(unittest.TestCase):
    def test_image_utilise_noeuds(self):
        try:
            import matplotlib
            matplotlib.use("Agg")
            import matplotlib.pyplot as plt
            import bonbain.affichage as affichage
        except ImportError:
            self.skipTest("matplotlib est optionnel pour ce test")

        rapport = classement_exemple()[0]
        figure = plt.figure()
        try:
            affichage.tableau_leds(figure, rapport)
            affichage.aiguille_vent(
                figure,
                rapport["direction_vent_deg"],
                rapport["vitesse_vent_ms"],
            )
            textes = [
                texte.get_text()
                for axe in figure.axes
                for texte in axe.texts
            ]
        finally:
            plt.close(figure)
        contenu = " ".join(textes)
        self.assertIn("nœuds", contenu)
        self.assertNotIn("m/s", contenu)
        self.assertIn(f"{rapport['vitesse_vent_noeuds']:.1f} nœuds", contenu)


if __name__ == "__main__":
    unittest.main()
