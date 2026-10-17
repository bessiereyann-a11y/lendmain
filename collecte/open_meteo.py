"""Collecteur Open-Meteo : prévisions de pluie archivées du modèle ARPEGE (Météo-France).

Source : https://open-meteo.com/en/docs/previous-runs-api (gratuit, sans clé,
usage non commercial). Open-Meteo redistribue les modèles de Météo-France et
garde, pour chaque heure, ce qui avait été prévu 1, 2 ou 3 jours avant :
    precipitation_previous_day1 -> pluie prévue environ 1 jour à l'avance
    precipitation_previous_day2 -> environ 2 jours à l'avance
    precipitation_previous_day3 -> environ 3 jours à l'avance
Pour ARPEGE, cette archive commence le 21 janvier 2024.

À quoi ça sert : tester le modèle de crue J+3 avec de VRAIES prévisions, comme
il les aurait eues à l'époque (et non la pluie réellement tombée).

Ce script :
1. lit les coordonnées des pluviomètres utilisés par le modèle de crue J+3
   (modeles/crue_j3.py) et par la pré-alerte par commune
   (modeles/prealerte_communes.py), dans le dernier fichier de postes Météo-France ;
2. demande à Open-Meteo les prévisions archivées en ces points, année par année ;
3. met les valeurs au format commun (indicateurs pluie_prevue_j1_mm, j2, j3) ;
4. enregistre dans data/brut/open_meteo/ : les points et les prévisions.

Lancement, depuis le dossier LendMain (environ 1 minute) :
    .venv/bin/python collecte/open_meteo.py
"""

import sys
import time
from datetime import date

import pandas as pd
import requests

from commun import (DOSSIER_BRUT, RACINE, enregistrer, maintenant_utc,
                    verifier_format_mesures)

sys.path.append(str(RACINE / "modeles"))
import crue_j3  # noqa: E402  (liste des pluviomètres du modèle)
import prealerte_communes  # noqa: E402  (pluviomètres de la pré-alerte par commune)

URL_API = "https://previous-runs-api.open-meteo.com/v1/forecast"
SOURCE = "open_meteo"
CODE_RISQUE = "inondation"
MODELE = "meteofrance_arpege_europe"
DEBUT_ARCHIVE = date(2024, 1, 21)  # première date disponible pour ARPEGE

# Variable Open-Meteo -> notre indicateur (en mm, pluie de l'heure)
VARIABLES = {
    "precipitation_previous_day1": "pluie_prevue_j1_mm",
    "precipitation_previous_day2": "pluie_prevue_j2_mm",
    "precipitation_previous_day3": "pluie_prevue_j3_mm",
}


def lire_points():
    """Coordonnées des pluviomètres des deux modèles, depuis le dernier fichier de postes."""
    fichier = sorted((DOSSIER_BRUT / "meteo").glob("postes_[0-9]*.csv"))[-1]
    postes = pd.read_csv(fichier, dtype={"code_poste": str, "code_insee": str})
    # Union des deux listes, sans doublon (la plupart des postes sont communs)
    codes = sorted(set(crue_j3.PLUVIO_ORBIEU + crue_j3.PLUVIO_AUDE
                       + prealerte_communes.PLUVIO_COMMUNES))
    points = postes[postes["code_poste"].isin(codes)][
        ["code_poste", "nom", "latitude", "longitude", "altitude_m", "code_insee"]]
    # Même identifiant que le pluviomètre, pour pouvoir comparer prévu et observé
    return points.rename(columns={"code_poste": "code_point"}).reset_index(drop=True)


def telecharger_annee(points, debut, fin):
    """Prévisions archivées pour tous les points entre deux dates (une seule requête).

    Open-Meteo accepte plusieurs points à la fois : latitudes et longitudes
    séparées par des virgules. La réponse est alors une liste, un élément par point.
    """
    params = {
        "latitude": ",".join(points["latitude"].astype(str)),
        "longitude": ",".join(points["longitude"].astype(str)),
        "start_date": debut.isoformat(),
        "end_date": fin.isoformat(),
        "hourly": ",".join(VARIABLES),
        "models": MODELE,
        "timezone": "UTC",
    }
    for essai in range(1, 4):
        try:
            reponse = requests.get(URL_API, params=params, timeout=300)
            if reponse.status_code == 200:
                resultat = reponse.json()
                return resultat if isinstance(resultat, list) else [resultat]
            print(f"  Réponse inattendue {reponse.status_code} : {reponse.text[:200]}")
        except requests.RequestException as erreur:
            print(f"  Erreur réseau ({erreur}), essai {essai}/3")
        time.sleep(5 * essai)
    raise RuntimeError("Échec de l'appel à Open-Meteo")


def mettre_au_format_commun(points, reponses, date_collecte):
    """Une ligne par point, par heure et par échéance (j1, j2, j3)."""
    morceaux = []
    for (_, point), rep in zip(points.iterrows(), reponses):
        horaire = pd.DataFrame(rep["hourly"])
        longue = horaire.melt(id_vars="time", var_name="variable", value_name="valeur")
        longue = longue.dropna(subset=["valeur"])  # heures sans prévision archivée
        morceaux.append(pd.DataFrame({
            "code_risque": CODE_RISQUE,
            "source": SOURCE,
            "code_point": point["code_point"],
            "code_insee": point["code_insee"],
            "indicateur": longue["variable"].map(VARIABLES),
            "valeur": longue["valeur"],
            "unite": "mm",
            "date_mesure": pd.to_datetime(longue["time"], utc=True),
            "date_collecte": date_collecte,
        }))
    return verifier_format_mesures(pd.concat(morceaux, ignore_index=True))


def main():
    date_collecte = maintenant_utc()
    points = lire_points()
    print(f"1/3 {len(points)} points (pluviomètres du modèle J+3 et de la pré-alerte)")

    print(f"2/3 Prévisions ARPEGE archivées depuis le {DEBUT_ARCHIVE}")
    reponses_par_point = [[] for _ in range(len(points))]
    aujourd_hui = date_collecte.date()
    for annee in range(DEBUT_ARCHIVE.year, aujourd_hui.year + 1):
        debut = max(DEBUT_ARCHIVE, date(annee, 1, 1))
        fin = min(aujourd_hui, date(annee, 12, 31))
        reponses = telecharger_annee(points, debut, fin)
        for i, rep in enumerate(reponses):
            reponses_par_point[i].append(rep)
        print(f"  {annee} : téléchargé")
        time.sleep(2)  # on reste poli avec le service gratuit

    # On recolle les années de chaque point
    fusion = []
    for liste in reponses_par_point:
        horaire = {cle: sum((r["hourly"][cle] for r in liste), []) for cle in liste[0]["hourly"]}
        fusion.append({"hourly": horaire})

    print("3/3 Mise au format commun et enregistrement")
    mesures = mettre_au_format_commun(points, fusion, date_collecte)
    points["type_point"] = "prevision_arpege"
    f_points = enregistrer(points, SOURCE, "points")
    f_mesures = enregistrer(mesures, SOURCE, "mesures", compresser=True)

    print("\nBilan")
    print(f"  Points : {len(points)} -> {f_points.name}")
    print(f"  Prévisions horaires : {len(mesures):,} -> {f_mesures.name}")
    print(f"  Période : du {mesures['date_mesure'].min()} au {mesures['date_mesure'].max()}")
    print(mesures.groupby("indicateur")["valeur"].agg(["count", "sum", "max"]).round(1))


if __name__ == "__main__":
    main()
