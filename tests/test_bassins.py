"""Score d'alerte radar (modeles/bassins.score_alerte) sur des tableaux factices."""
import numpy as np
import pandas as pd

import bassins


def tableaux():
    # deux communes à plus de 10 km l'une de l'autre (pas de lissage entre elles)
    communes = pd.DataFrame({"code_insee": ["11001", "11002"],
                             "latitude": [43.0, 43.5], "longitude": [2.0, 2.5]})
    jours = pd.to_datetime(["2020-01-01", "2021-01-01"])
    tab = pd.DataFrame({
        "code_insee": ["11001", "11001", "11002", "11002"],
        "jour": list(jours) * 2,
        "locale_3h": [10.0, 30.0, 0.5, 0.5],
        "locale_24h": [20.0, 60.0, 0.5, 0.5],
        "bassin_24h": [5.0, 5.0, 0.0, 0.0],
    })
    return tab, communes


def test_score_alerte_rapport_a_la_pluie_habituelle():
    tab, communes = tableaux()
    score = bassins.score_alerte(tab, communes)
    # commune 1 : références = moyennes des maxima annuels = 20 (3 h), 40 (24 h), 5 (bassin)
    # 2021 : (30/20 + 60/40) / 2 = 1,5 ; bassin 5/5 = 1 -> score 1,5
    assert np.isclose(score.iloc[1], 1.5)
    # 2020 : local (0,5 + 0,5) / 2 = 0,5 mais bassin 5/5 = 1 -> le bassin l'emporte
    assert np.isclose(score.iloc[0], 1.0)


def test_score_alerte_reference_plancher_a_1_mm():
    # pluie habituelle quasi nulle : on divise par 1 mm au minimum, pas par 0
    tab, communes = tableaux()
    score = bassins.score_alerte(tab, communes)
    assert np.isfinite(score).all()
    assert np.isclose(score.iloc[2], 0.5)


def test_score_alerte_annees_de_reference():
    tab, communes = tableaux()
    score = bassins.score_alerte(tab, communes, annees_reference=[2020])
    # référence 2020 seule (10, 20, 5) : 2021 -> (3 + 3) / 2 = 3
    assert np.isclose(score.iloc[1], 3.0)
