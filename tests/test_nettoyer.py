"""Fonctions de nettoyage (nettoyage/nettoyer.py) sur de petits tableaux factices."""
import pandas as pd
import pytest

import nettoyer


def test_convertir_dates_horodatage_et_date():
    df = pd.DataFrame({"h": ["2026-10-03T17:10:00+02:00", "pas une date"],
                       "d": ["2026-10-03", None]})
    echecs = nettoyer.convertir_dates(df, {"h": "horodatage", "d": "date"})
    assert df.loc[0, "h"] == "2026-10-03T15:10:00Z"   # ramené en UTC
    assert df.loc[0, "d"] == "2026-10-03"
    assert echecs == {"h": 1, "d": 0}                  # une case vide au départ n'est pas un échec


def test_convertir_dates_format_meteo_france():
    df = pd.DataFrame({"x": ["2026100314"]})
    nettoyer.convertir_dates(df, {"x": "aaaammjjhh"})
    assert df.loc[0, "x"] == "2026-10-03T14:00:00Z"


def test_verifier_unites_signale_sans_supprimer():
    df = pd.DataFrame({"indicateur": ["debit_m3s", "debit_m3s", "pluie_mm"],
                       "unite": ["m3/s", "m3/s", "mm"],
                       "valeur": ["12.5", "-3", "300"]})
    df = nettoyer.verifier_unites(df)
    assert len(df) == 3
    assert df["alerte_unite"].tolist()[0] == ""
    assert df["alerte_unite"].tolist()[1] != ""
    assert df["alerte_unite"].tolist()[2] != ""


def test_verifier_unites_refuse_une_mauvaise_unite():
    df = pd.DataFrame({"indicateur": ["debit_m3s"], "unite": ["l/s"], "valeur": [1]})
    with pytest.raises(ValueError):
        nettoyer.verifier_unites(df)


def test_verifier_unites_refuse_un_indicateur_inconnu():
    df = pd.DataFrame({"indicateur": ["vent_kmh"], "unite": ["km/h"], "valeur": [1]})
    with pytest.raises(ValueError):
        nettoyer.verifier_unites(df)


def test_retirer_doublons_exacts_et_conflits():
    df = pd.DataFrame({
        "code_point": ["A", "A", "A"], "indicateur": ["debit_m3s"] * 3,
        "date_mesure": ["t1"] * 3, "valeur": [1.0, 1.0, 2.0],
        "date_collecte": ["c1", "c2", "c1"]})
    propre, exacts, conflits = nettoyer.retirer_doublons(df, "mesures")
    assert (len(propre), exacts, conflits) == (1, 1, 1)
    assert propre["valeur"].iloc[0] == 1.0  # on garde la première


@pytest.mark.parametrize("libelle, attendu", [
    ("L'Aude à Carcassonne", "riviere"),
    ("Barrage OUVRAGE de Puyvalador", "plan_eau_ouvrage"),
    ("Source de l'Avy à Grabels", "source_karst"),
    (None, "riviere"),
])
def test_type_de_station(libelle, attendu):
    assert nettoyer.type_de_station(libelle) == attendu


def test_classer_stations_separe_les_plans_eau():
    donnees = {
        ("hubeau", "stations"): pd.DataFrame({"code_station": ["R", "P", "M"],
                                              "libelle_station": ["Rivière", "Plan d'eau X", "Muette"]}),
        ("hubeau", "mesures"): pd.DataFrame({"code_point": ["R", "P"], "valeur": [1, 2]}),
        ("meteo", "postes"): pd.DataFrame({"code_poste": ["p1", "p2"]}),
        ("meteo", "mesures"): pd.DataFrame({"code_point": ["p1"]}),
    }
    stations = nettoyer.classer_stations(donnees)
    assert stations["a_des_mesures"].tolist() == [True, True, False]
    assert donnees[("hubeau", "mesures")]["code_point"].tolist() == ["R"]
    assert donnees[("hubeau", "mesures_plans_eau")]["code_point"].tolist() == ["P"]
    assert donnees[("meteo", "postes")]["a_des_mesures"].tolist() == [True, False]
