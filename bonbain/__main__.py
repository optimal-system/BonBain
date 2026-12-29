"""Point d'entrée du projet BonBain.

Collecte les données Copernicus, analyse les plages, produit un rapport texte
et une carte, puis lance si nécessaire le serveur pour le Pico W.
"""

import argparse
import logging
import os
import sys

import bonbain.analyse as analyse
import bonbain.serveur as serveur

LOGGER = logging.getLogger("bonbain")


def analyser(jour=None, periode=5, instant=None, datasets=None):
    """Pipeline complet : marées (OPSYS) + collecte + notes + classement."""
    return serveur.evaluer_toutes_plages(jour, periode, instant, datasets)


def _nombre(valeur, chiffres=1, suffixe=""):
    if valeur is None:
        return "indisponible"
    return f"{float(valeur):.{chiffres}f}{suffixe}"


def formater_classement(classement, coefficient):
    """Formate le rapport détaillé de toutes les plages en texte UTF-8."""
    lignes = [
        "BonBain — résultats des plages",
        f"Nombre de plages : {len(classement)}",
        f"Coefficient de marée : {coefficient}",
        "",
    ]
    for index, rapport in enumerate(classement, start=1):
        vitesse_noeuds = rapport.get("vitesse_vent_noeuds")
        if vitesse_noeuds is None:
            vitesse_noeuds = analyse.noeuds_depuis_ms(
                rapport.get("vitesse_vent_ms")
            )
        lignes.append(
            f"{index}. {rapport['nom']} — "
            f"{_nombre(rapport['score'], 1, '/100')} — "
            f"LED {rapport['couleur_led']}"
        )
        lignes.append(
            f"   Vent : {_nombre(rapport.get('direction_vent_deg'), 0, '°')}, "
            f"{_nombre(vitesse_noeuds, 1, ' nœuds')}, "
            f"LED {rapport.get('led_vent') or 'indisponible'}"
        )
        if rapport.get("vague_hauteur_m") is None:
            lignes.append("   Vagues : indisponibles")
        else:
            note_vagues = rapport.get("notes_detail", {}).get("vagues")
            lignes.append(
                f"   Vagues : {_nombre(rapport['vague_hauteur_m'], 2, ' m')}, "
                f"{_nombre(rapport.get('vague_direction_deg'), 0, '°')}, "
                f"période {_nombre(rapport.get('vague_periode_s'), 2, ' s')}, "
                f"pic {_nombre(rapport.get('vague_periode_pic_s'), 2, ' s')}, "
                f"note {_nombre(note_vagues, 1, '/100')}"
            )
        lignes.append(
            f"   Eau : {_nombre(rapport.get('temperature_mer_c'), 2, ' °C')} ; "
            f"hauteur d'eau : {_nombre(rapport.get('hauteur_eau_m'), 2, ' m')} ; "
            f"plage : {rapport.get('type_plage') or 'indisponible'} ; "
            f"fréquentation : {rapport.get('frequentation') or 'indisponible'}"
        )
        notes = ", ".join(
            f"{critere}={_nombre(valeur, 1)}"
            for critere, valeur in rapport.get("notes_detail", {}).items()
        )
        lignes.append(f"   Notes : {notes or 'indisponibles'}")
        lignes.append(
            f"   Source : {rapport.get('source') or 'indisponible'} ; "
            f"horodatage : {rapport.get('horodatage') or 'indisponible'}"
        )
        lignes.append("")
    meilleur = classement[0]
    lignes.append(f"Meilleure plage : {meilleur['nom']}")
    lignes.append(meilleur["description"])
    return "\n".join(lignes) + "\n"


def afficher_classement(classement, coefficient):
    texte = formater_classement(classement, coefficient)
    print(texte, end="")
    return texte


def enregistrer_rapport(chemin, classement, coefficient):
    """Écrit le même rapport que celui affiché dans le terminal."""
    texte = formater_classement(classement, coefficient)
    chemin = os.fspath(chemin)
    dossier = os.path.dirname(os.path.abspath(chemin))
    os.makedirs(dossier, exist_ok=True)
    with open(chemin, "w", encoding="utf-8", newline="\n") as fichier:
        fichier.write(texte)
    LOGGER.info("Rapport texte généré : %s", chemin)
    return texte


def main(argv=None):
    parseur = argparse.ArgumentParser(
        prog="bonbain",
        description="BonBain : trouve la meilleure plage pour se baigner.",
    )
    parseur.add_argument(
        "--serveur", action="store_true",
        help="démarre le serveur HTTP pour le Raspberry Pico W (réseau local)",
    )
    parseur.add_argument("--port", type=int, default=8266, help="port du serveur")
    parseur.add_argument(
        "--periode", type=int, default=5, help="indice de fréquentation (1-9)"
    )
    parseur.add_argument(
        "--instant",
        help="horodatage Copernicus UTC ; par défaut, dernier horodatage commun",
    )
    parseur.add_argument(
        "--carte", default="resultats/carte_bonbain.png",
        help="chemin de l'image de la carte générée",
    )
    parseur.add_argument(
        "--sans-carte", action="store_true", help="ne pas générer la carte",
    )
    parseur.add_argument(
        "--rapport", default="resultats/resultats_bonbain.txt",
        help="chemin du rapport texte des plages",
    )
    parseur.add_argument(
        "--sans-rapport", action="store_true", help="ne pas écrire le rapport texte",
    )
    arguments = parseur.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s : %(message)s")

    if arguments.serveur:
        serveur.demarrer(
            port=arguments.port,
            periode=arguments.periode,
            instant=arguments.instant,
        )
        return 0

    classement, coefficient = analyser(
        periode=arguments.periode, instant=arguments.instant
    )
    afficher_classement(classement, coefficient)
    if not arguments.sans_rapport:
        enregistrer_rapport(arguments.rapport, classement, coefficient)
    if not arguments.sans_carte:
        import matplotlib

        if not os.environ.get("BONBAIN_INTERACTIF"):
            matplotlib.use("Agg")
        import bonbain.affichage as affichage

        affichage.afficher_resultats(classement, chemin_image=arguments.carte)
        LOGGER.info("Carte générée : %s", arguments.carte)
        if os.environ.get("BONBAIN_INTERACTIF"):
            import matplotlib.pyplot as plt

            plt.show()
    return 0


if __name__ == "__main__":
    sys.exit(main())
