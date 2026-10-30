"""Fonctions pures de modeles/mon_trajet.py (sans appel réseau)."""
import numpy as np
import pandas as pd

import mon_trajet


def test_chaque_type_de_point_a_un_niveau_connu():
    assert set(mon_trajet.NIVEAUX.values()) <= {"fort", "moyen", "faible"}
    assert mon_trajet.NIVEAUX["gue"] == "fort"
    for _, type_point, _ in mon_trajet.SCENARIOS_TRI:
        assert type_point in mon_trajet.NIVEAUX


def test_score_danger_compte_les_points_forts():
    points = pd.DataFrame({"niveau": ["fort", "moyen", "fort", "faible"]})
    assert mon_trajet.score_danger(points) == 2
    assert mon_trajet.score_danger(pd.DataFrame(columns=["niveau"])) == 0


def test_densifier_ajoute_des_points_et_compte_les_km():
    # 0,01° de latitude ≈ 1,11 km
    coords = np.array([[2.0, 43.0], [2.0, 43.01]])
    points, km = mon_trajet.densifier(coords, pas_m=100)
    assert len(points) == 13           # 12 morceaux de moins de 100 m + l'arrivée
    assert np.isclose(km[-1], 1.1132, atol=1e-3)
    assert np.all(np.diff(km) > 0)


def test_en_gpx_contient_points_et_trace():
    chemin = {"coords": np.array([[2.0, 43.0], [2.1, 43.1]])}
    points = pd.DataFrame({"latitude": [43.05], "longitude": [2.05], "niveau": ["fort"],
                           "km": [1.0], "description": ["Gué <Orbieu>"]})
    gpx = mon_trajet.en_gpx("Maison & école", chemin, points)
    assert "<wpt" in gpx and gpx.count("<trkpt") == 2
    assert "Maison &amp; école" in gpx and "&lt;Orbieu&gt;" in gpx  # caractères échappés


def test_conseils_garde_les_conseils_generaux():
    tableau = mon_trajet.conseils(["gue"])
    assert set(tableau["type_point"]) <= {"gue", "tous"}
    assert (tableau["type_point"] == "tous").any()
