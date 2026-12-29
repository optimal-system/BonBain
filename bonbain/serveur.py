"""Serveur BonBain pour Raspberry Pico W.

Le Pico W se connecte à ce serveur sur le réseau local et interroge :
- GET /bonbain        : état global — meilleure plage, LEDs, aiguille ;
- GET /bonbain/plages : classement détaillé de toutes les plages ;
- GET /bonbain/carte  : carte des plages avec indicateurs (PNG).

Les conditions proviennent de Copernicus Marine. Si la collecte est
indisponible, des conditions simulées permettent au serveur de répondre.
Le serveur ne doit jamais être exposé sur Internet.
"""

import json
import logging
from datetime import date
from http.server import BaseHTTPRequestHandler, HTTPServer

import bonbain.analyse as analyse
import bonbain.base_plages as base_plages
import bonbain.collecte as collecte
import bonbain.opsys as opsys

LOGGER = logging.getLogger("bonbain.serveur")

PERIODE_DEFAUT = 5


def _conditions_simulees(plage):
    """Conditions de repli déterministes quand Copernicus est indisponible."""
    return {
        "vent_est_ms": 2.97,
        "vent_nord_ms": -2.97,
        "vent_vitesse_ms": 4.2,
        "vent_direction_deg": 315.0,
        "temperature_mer_c": 16.0,
        "niveau_mer_m": 1.0,
        "courant_est_ms": 0.1,
        "courant_nord_ms": 0.1,
        "courant_vitesse_ms": 0.14,
        "vague_hauteur_m": 0.4,
        "vague_direction_deg": 250.0,
        "vague_periode_s": 4.0,
        "vague_periode_pic_s": 6.0,
        "source": "simulation",
        "horodatage": None,
    }


def collecter_conditions_plages(plages, instant=None, datasets=None):
    """Collecte groupée puis repli individuel sur les conditions simulées."""
    plages = list(plages)
    collectes = collecte.collecter_copernicus_plages(plages, instant, datasets)
    conditions = []
    for plage, valeurs in zip(plages, collectes):
        if valeurs is None:
            LOGGER.warning("Copernicus indisponible pour %s : simulation", plage["nom"])
            valeurs = _conditions_simulees(plage)
        conditions.append(valeurs)
    return conditions


def collecter_conditions(plage, instant=None, datasets=None):
    return collecter_conditions_plages([plage], instant, datasets)[0]


def evaluer_toutes_plages(
    jour=None, periode=PERIODE_DEFAUT, instant=None, datasets=None
):
    """Évalue toutes les plages avec une seule collecte Copernicus groupée."""
    if jour is None:
        jour = date.today()
    coefficient = opsys.coefficient_maree(jour)
    plages = base_plages.base_plages()
    conditions = collecter_conditions_plages(plages, instant, datasets)
    rapports = [
        analyse.evaluer_plage(plage, valeurs, coefficient, periode)
        for plage, valeurs in zip(plages, conditions)
    ]
    return analyse.classer_plages(rapports), coefficient


def etat_compact(classement, coefficient):
    """État minimal destiné au Pico W : une seule plage, LEDs et aiguille."""
    meilleur = classement[0]
    return {
        "meilleure_plage": meilleur["nom"],
        "score": meilleur["score"],
        "led_score": meilleur["couleur_led"],
        "led_vent": meilleur["led_vent"],
        "aiguille_vent_deg": meilleur["direction_vent_deg"],
        "vitesse_vent_noeuds": meilleur.get("vitesse_vent_noeuds"),
        "vague_hauteur_m": meilleur.get("vague_hauteur_m"),
        "coefficient_maree": coefficient,
    }


class RequeteHandler(BaseHTTPRequestHandler):
    serveur_options = None

    def do_GET(self):
        if self.path == "/bonbain":
            self._repondre_json(self._etat())
        elif self.path == "/bonbain/plages":
            self._repondre_json(self._classement())
        elif self.path == "/bonbain/carte":
            self._repondre_carte()
        else:
            self.send_error(404, "Route inconnue")

    def _evaluer(self):
        options = self.serveur_options or {}
        return evaluer_toutes_plages(
            periode=options.get("periode", PERIODE_DEFAUT),
            instant=options.get("instant"),
        )

    def _etat(self):
        classement, coefficient = self._evaluer()
        return etat_compact(classement, coefficient)

    def _classement(self):
        classement, coefficient = self._evaluer()
        return {"coefficient_maree": coefficient, "plages": classement}

    def _repondre_json(self, donnees):
        corps = json.dumps(donnees).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def _repondre_carte(self):
        import io

        import bonbain.affichage as affichage

        classement, _coefficient = self._evaluer()
        fig = affichage.afficher_resultats(classement, chemin_image=None)
        tampon = io.BytesIO()
        fig.savefig(tampon, format="png", dpi=100)
        corps = tampon.getvalue()
        self.send_response(200)
        self.send_header("Content-Type", "image/png")
        self.send_header("Content-Length", str(len(corps)))
        self.end_headers()
        self.wfile.write(corps)

    def log_message(self, format, *args):
        LOGGER.info("HTTP %s %s", self.address_string(), format % args)


def demarrer(hote="0.0.0.0", port=8266, periode=PERIODE_DEFAUT, instant=None):
    """Démarre le serveur HTTP pour le Pico W sur le réseau local."""
    handler = type(
        "HandlerBonBain",
        (RequeteHandler,),
        {"serveur_options": {"periode": periode, "instant": instant}},
    )
    serveur = HTTPServer((hote, port), handler)
    LOGGER.info("Serveur BonBain sur http://%s:%d (réseau local)", hote, port)
    try:
        serveur.serve_forever()
    except KeyboardInterrupt:
        LOGGER.info("Arrêt du serveur")
    finally:
        serveur.server_close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s : %(message)s")
    demarrer()
