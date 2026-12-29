"""Analyse des données Copernicus : note de baignade puis classement.

Les critères utilisent uniquement les données disponibles :
- hauteur d'eau disponible (28 %) ;
- force du vent (22 %) ;
- orientation du vent par rapport à la plage (17 %) ;
- type de plage (11 %) ;
- température de l'eau (17 %) ;
- fréquentation (5 %).

Si un critère est absent, les poids des autres critères sont recalculés.
Les vagues et les courants sont collectés et exposés sans être notés.
"""

SEUILS_COULEURS = ((50.0, "rouge"), (75.0, "orange"), (101.0, "vert"))
SEUILS_VENT = ((8.0, "bleu"), (101.0, "violet"))
TYPES_PLAGE_SCORE = {"sable": 100.0, "galets": 70.0, "boue": 30.0}
FREQUENTATION_SCORE = {"faible": 100.0, "moyen": 80.0, "bondé": 40.0}

POIDS_CRITERES = {
    "hauteur_eau": 0.28,
    "vent_force": 0.22,
    "vent_orientation": 0.17,
    "type_plage": 0.11,
    "temperature": 0.17,
    "frequentation": 0.05,
}


def _borne(valeur, minimum=0.0, maximum=100.0):
    return max(minimum, min(maximum, valeur))


def _arrondir(valeur, chiffres):
    return round(float(valeur), chiffres) if valeur is not None else None


def note_hauteur_eau(hauteur_m):
    """Note selon la hauteur d'eau disponible (m). Croissante : plus d'eau
    disponible = meilleure baignade (0 m = impossible, 5 m et plus = parfait)."""
    if hauteur_m <= 0.0:
        return 0.0
    return _borne(20.0 * hauteur_m)


def note_vent_force(vitesse_ms):
    """Note selon la force du vent. Moins de 3 m/s = parfait, au-delà de
    12 m/s = baignade déplaisante."""
    vitesse = float(vitesse_ms)
    if vitesse <= 3.0:
        return 100.0
    if vitesse >= 12.0:
        return 0.0
    return _borne(100.0 * (12.0 - vitesse) / 9.0)


def note_vent_orientation(vent_deg, orientation_mer):
    """Note selon l'orientation du vent par rapport à la plage.

    `orientation_mer` est un couple (min, max) délimitant les directions où
    la plage fait face à la mer. Un vent de terre (offshore) est idéal pour
    la nage (mer calme), un vent de mer (onshore) apporte houle et déferlantes.
    La note vaut 100 pour un vent offshore et décroît vers 0 à l'onshore.
    """
    min_mer, max_mer = orientation_mer
    vent = float(vent_deg) % 360.0
    if min_mer <= max_mer:
        dans_mer = min_mer <= vent <= max_mer
        centre_mer = (min_mer + max_mer) / 2.0
    else:
        dans_mer = vent >= min_mer or vent <= max_mer
        centre_mer = ((min_mer + max_mer + 360.0) / 2.0) % 360.0
    ecart = abs(((vent - centre_mer) + 180.0) % 360.0 - 180.0)
    if dans_mer:
        return _borne(100.0 * (ecart / (180.0 * 0.5)))
    if ecart <= 90.0:
        return _borne(100.0 - (100.0 * ecart) / 90.0)
    return 100.0


def note_type_plage(type_plage_str):
    return _borne(TYPES_PLAGE_SCORE.get(type_plage_str, 50.0))


def note_temperature(mer_c):
    """Note selon la température de l'eau : 14 °C = 0, 22 °C et plus = 100."""
    return _borne((float(mer_c) - 14.0) * (100.0 / 8.0))


def note_frequentation(niveau):
    return _borne(FREQUENTATION_SCORE.get(niveau, 50.0))


def note_globale(notes):
    """Moyenne pondérée en recalculant les poids des critères disponibles."""
    criteres = [critere for critere in POIDS_CRITERES if critere in notes]
    poids_total = sum(POIDS_CRITERES[critere] for critere in criteres)
    if poids_total == 0.0:
        return 0.0
    total = sum(
        POIDS_CRITERES[critere] * notes[critere] for critere in criteres
    )
    return round(total / poids_total, 1)


def couleur_score(score):
    """Couleur LED score global : vert si bon, orange si correct, rouge si mauvais."""
    for seuil, couleur in SEUILS_COULEURS:
        if score < seuil:
            return couleur
    return "vert"


def couleur_vent(vitesse_ms):
    """Couleur LED vent : bleu si calme, violet si fort."""
    for seuil, couleur in SEUILS_VENT:
        if vitesse_ms < seuil:
            return couleur
    return "violet"


def niveau_frequentation(plage, periode):
    """Niveau de fréquentation selon la période, depuis la table de la plage.
    La valeur s'applique au-dessus du seuil du même rang que la période."""
    table = list(plage["frequentation_periode"])
    table.sort(key=lambda point: point[0])
    for seuil, niveau in table:
        if periode <= seuil:
            return niveau
    return table[-1][1]


def evaluer_plage(plage, conditions, coefficient, periode):
    """Évalue une plage à partir des conditions Copernicus ou simulées."""
    import bonbain.opsys as opsys

    hauteur_eau, type_plage_str = opsys.hauteur_eau_plage(plage, coefficient)
    vitesse_vent = conditions.get("vent_vitesse_ms")
    direction_vent = conditions.get("vent_direction_deg")
    temperature_mer = conditions.get("temperature_mer_c")
    frequentation = niveau_frequentation(plage, periode)

    notes = {"hauteur_eau": note_hauteur_eau(hauteur_eau)}
    if vitesse_vent is not None:
        notes["vent_force"] = note_vent_force(vitesse_vent)
    if direction_vent is not None:
        notes["vent_orientation"] = note_vent_orientation(
            direction_vent, plage["orientation_mer"]
        )
    notes["type_plage"] = note_type_plage(type_plage_str)
    if temperature_mer is not None:
        notes["temperature"] = note_temperature(temperature_mer)
    notes["frequentation"] = note_frequentation(frequentation)
    score = note_globale(notes)

    return {
        "nom": plage["nom"],
        "score": score,
        "couleur_led": couleur_score(score),
        "led_vent": couleur_vent(vitesse_vent) if vitesse_vent is not None else None,
        "direction_vent_deg": _arrondir(direction_vent, 1),
        "vitesse_vent_ms": _arrondir(vitesse_vent, 1),
        "hauteur_eau_m": round(hauteur_eau, 2),
        "type_plage": type_plage_str,
        "frequentation": frequentation,
        "notes_detail": {
            critere: round(valeur, 1) for critere, valeur in notes.items()
        },
        "temperature_mer_c": _arrondir(temperature_mer, 2),
        "niveau_mer_m": _arrondir(conditions.get("niveau_mer_m"), 3),
        "courant_vitesse_ms": _arrondir(conditions.get("courant_vitesse_ms"), 3),
        "vague_hauteur_m": _arrondir(conditions.get("vague_hauteur_m"), 2),
        "vague_direction_deg": _arrondir(conditions.get("vague_direction_deg"), 1),
        "vague_periode_s": _arrondir(conditions.get("vague_periode_s"), 2),
        "vague_periode_pic_s": _arrondir(conditions.get("vague_periode_pic_s"), 2),
        "source": conditions.get("source"),
        "horodatage": conditions.get("horodatage"),
        "description": plage["description"],
        "longitude": plage["longitude"],
        "latitude": plage["latitude"],
    }


def classer_plages(rapports):
    """Classe les plages par note globale décroissante."""
    return sorted(rapports, key=lambda rapport: rapport["score"], reverse=True)
