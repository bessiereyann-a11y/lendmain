"""Collecteur Open-Meteo : vent, pression et humidité (observés et prévus).

Sert au notebook 05, qui teste si ces variables améliorent le modèle de crue J+3.

Pourquoi le vent ? Les grosses crues de l'Aude arrivent souvent avec un vent
marin de sud-est : il pousse l'air humide de la Méditerranée contre les
Corbières et la Montagne Noire, où il se vide en pluie. La pression (une
dépression qui se creuse) et l'humidité de l'air sont deux autres signes
d'un épisode pluvieux qui se prépare.

Deux sources, toutes deux gratuites et sans clé chez Open-Meteo :
1. Le PASSÉ « observé » depuis 2015 : réanalyse ERA5 (Copernicus/ECMWF),
   https://open-meteo.com/en/docs/historical-weather-api
   Une réanalyse est une reconstitution heure par heure de la météo passée,
   faite par un modèle qui digère toutes les observations disponibles.
2. Les PRÉVISIONS archivées faites 1, 2 et 3 jours avant (même API que
   collecte/open_meteo.py) : https://open-meteo.com/en/docs/previous-runs-api
   ⚠️ On prend le modèle européen ECMWF IFS (maille 0,25°, environ 25 km) et
   non ARPEGE : Open-Meteo n'a archivé le vent prévu d'ARPEGE que depuis
   août 2026, alors que celui d'ECMWF l'est depuis début mars 2024.
   Avantage : ERA5 (le passé) est fabriquée avec ce même modèle ECMWF, donc
   le modèle apprend et est testé sur des valeurs de même nature.

Deux points seulement (on reste simple) :
    mer    : en mer au large de Gruissan, pour le vent marin qui arrive sur la côte
    bassin : Lézignan-Corbières, au cœur du bassin, pour la pression et l'humidité
On télécharge les quatre variables aux deux points.

Sortie dans data/brut/open_meteo_atmosphere/ (format commun des mesures).
Ces fichiers ne passent pas (encore) par nettoyage/ ni DuckDB : le notebook
05 les lit directement, car c'est une expérience.

Lancement, depuis le dossier LendMain (1 à 2 minutes) :
    .venv/bin/python collecte/open_meteo_atmosphere.py
"""

import time
from datetime import date, timedelta

import pandas as pd
import requests

from commun import enregistrer, maintenant_utc, verifier_format_mesures

URL_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
URL_PREVISIONS = "https://previous-runs-api.open-meteo.com/v1/forecast"
SOURCE = "open_meteo_atmosphere"
CODE_RISQUE = "inondation"
DEBUT_OBSERVE = date(2015, 1, 1)
DEBUT_PREVISIONS = date(2024, 2, 1)  # archive ECMWF complète à partir de début mars 2024

POINTS = pd.DataFrame([
    {"code_point": "mer", "nom": "En mer au large de Gruissan",
     "latitude": 43.05, "longitude": 3.30, "code_insee": None},
    {"code_point": "bassin", "nom": "Lézignan-Corbières",
     "latitude": 43.173, "longitude": 2.729, "code_insee": "11203"},
])

# Variable Open-Meteo -> (notre indicateur, unité)
VARIABLES = {
    "wind_speed_10m": ("vent_vitesse_kmh", "km/h"),         # vent à 10 m du sol
    "wind_direction_10m": ("vent_direction_deg", "degrés"),  # d'où VIENT le vent (90 = est, 135 = sud-est)
    "pressure_msl": ("pression_mer_hpa", "hPa"),             # pression ramenée au niveau de la mer
    "relative_humidity_2m": ("humidite_pct", "%"),           # humidité relative à 2 m
}
# Humidité du sol (0-7 cm et 7-28 cm), seulement pour le passé observé :
# c'est un état connu le jour J (un sol déjà gorgé d'eau ruisselle davantage),
# pas besoin de sa prévision.
VARIABLES_SOL = {
    "soil_moisture_0_to_7cm": ("humidite_sol_0_7cm", "m3/m3"),
    "soil_moisture_7_to_28cm": ("humidite_sol_7_28cm", "m3/m3"),
}


def appeler(url, params):
    """Appel à Open-Meteo avec 3 essais. Renvoie une liste (un élément par point)."""
    for essai in range(1, 4):
        try:
            reponse = requests.get(url, params=params, timeout=300)
            if reponse.status_code == 200:
                resultat = reponse.json()
                return resultat if isinstance(resultat, list) else [resultat]
            print(f"  Réponse inattendue {reponse.status_code} : {reponse.text[:200]}")
        except requests.RequestException as erreur:
            print(f"  Erreur réseau ({erreur}), essai {essai}/3")
        time.sleep(10 * essai)
    raise RuntimeError("Échec de l'appel à Open-Meteo")


def telecharger(url, variables, debut, fin, extra):
    """Télécharge année par année et recolle les morceaux, pour chaque point."""
    par_point = [[] for _ in range(len(POINTS))]
    for annee in range(debut.year, fin.year + 1):
        params = {
            "latitude": ",".join(POINTS["latitude"].astype(str)),
            "longitude": ",".join(POINTS["longitude"].astype(str)),
            "start_date": max(debut, date(annee, 1, 1)).isoformat(),
            "end_date": min(fin, date(annee, 12, 31)).isoformat(),
            "hourly": ",".join(variables),
            "timezone": "UTC",
            **extra,
        }
        for i, rep in enumerate(appeler(url, params)):
            par_point[i].append(pd.DataFrame(rep["hourly"]))
        print(f"  {annee} : téléchargé")
        time.sleep(3)  # on reste poli avec le service gratuit
    return [pd.concat(morceaux, ignore_index=True) for morceaux in par_point]


def mettre_au_format_commun(tableaux, source, suffixe, date_collecte):
    """Une ligne par point, par heure et par variable, au format commun."""
    morceaux = []
    for (_, point), horaire in zip(POINTS.iterrows(), tableaux):
        longue = horaire.melt(id_vars="time", var_name="variable", value_name="valeur")
        longue = longue.dropna(subset=["valeur"])
        base = longue["variable"].str.replace(r"_previous_day\d$", "", regex=True)
        echeance = longue["variable"].str.extract(r"_previous_day(\d)$")[0]
        noms = {**VARIABLES, **VARIABLES_SOL}
        indicateur = base.map(lambda v: noms[v][0])
        if suffixe:  # ex. vent_vitesse_kmh -> vent_vitesse_kmh_prevu_j2
            indicateur = indicateur + "_prevu_j" + echeance
        morceaux.append(pd.DataFrame({
            "code_risque": CODE_RISQUE,
            "source": source,
            "code_point": point["code_point"],
            "code_insee": point["code_insee"],
            "indicateur": indicateur,
            "valeur": longue["valeur"],
            "unite": base.map(lambda v: noms[v][1]),
            "date_mesure": pd.to_datetime(longue["time"], utc=True),
            "date_collecte": date_collecte,
        }))
    return verifier_format_mesures(pd.concat(morceaux, ignore_index=True))


def main():
    date_collecte = maintenant_utc()
    aujourd_hui = date_collecte.date()

    # ERA5 est publié avec environ 5 jours de retard
    print(f"1/3 Passé observé (réanalyse ERA5) depuis le {DEBUT_OBSERVE}")
    observe = telecharger(URL_ARCHIVE, list(VARIABLES) + list(VARIABLES_SOL), DEBUT_OBSERVE,
                          aujourd_hui - timedelta(days=6), {"models": "era5"})
    mesures_obs = mettre_au_format_commun(observe, "open_meteo_era5", False, date_collecte)

    print(f"2/3 Prévisions ECMWF archivées (1, 2 et 3 jours avant) depuis le {DEBUT_PREVISIONS}")
    variables_prev = [f"{v}_previous_day{k}" for v in VARIABLES for k in (1, 2, 3)]
    prevu = telecharger(URL_PREVISIONS, variables_prev, DEBUT_PREVISIONS, aujourd_hui,
                        {"models": "ecmwf_ifs025"})
    mesures_prev = mettre_au_format_commun(prevu, "open_meteo_ecmwf", True, date_collecte)

    print("3/3 Enregistrement")
    mesures = pd.concat([mesures_obs, mesures_prev], ignore_index=True)
    f_points = enregistrer(POINTS, SOURCE, "points")
    f_mesures = enregistrer(mesures, SOURCE, "mesures", compresser=True)

    print("\nBilan")
    print(f"  Points : {len(POINTS)} -> {f_points.name}")
    print(f"  Mesures horaires : {len(mesures):,} -> {f_mesures.name}")
    print(mesures.groupby(["source", "code_point"])["date_mesure"].agg(["min", "max", "count"]))


if __name__ == "__main__":
    main()
