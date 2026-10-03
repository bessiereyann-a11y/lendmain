"""Collecteur Hub'Eau hydrométrie : hauteurs d'eau et débits des rivières.

Source : https://hubeau.eaufrance.fr/page/api-hydrometrie (open data, sans clé)

Ce script :
1. récupère la liste des stations de mesure en service dans les départements
   du projet (config/projet.yaml) ;
2. télécharge leurs observations récentes (temps réel : 1 mois maximum) ;
3. avec l'option --depuis, télécharge aussi l'historique en valeurs
   journalières (« observations élaborées ») depuis l'année choisie ;
4. convertit les unités (mm -> m, l/s -> m3/s) et met les mesures au format
   commun (voir collecte/commun.py) ;
5. enregistre les fichiers CSV dans data/brut/hubeau/.

Lancement, depuis le dossier LendMain :
    .venv/bin/python collecte/hubeau_hydrometrie.py                # dernières 24 h
    .venv/bin/python collecte/hubeau_hydrometrie.py --jours 7      # 7 derniers jours
    .venv/bin/python collecte/hubeau_hydrometrie.py --depuis 2015  # + historique journalier

Temps réel et historique ne se mélangent pas : les valeurs journalières ont
leurs propres noms d'indicateur (ex. debit_moyen_journalier_m3s) et leur
propre fichier (mesures_journalieres_*.csv.gz). Une valeur journalière est
datée du jour à 00:00 UTC.
"""

import argparse
import time
from datetime import timedelta

import pandas as pd
import requests

from commun import enregistrer, lire_config, maintenant_utc, verifier_format_mesures

URL_API = "https://hubeau.eaufrance.fr/api/v2/hydrometrie"
SOURCE = "hubeau"
CODE_RISQUE = "inondation"

# Hub'Eau donne les hauteurs en millimètres et les débits en litres par seconde.
# On convertit vers les unités prévues dans sql/schema.sql.
GRANDEURS = {
    "H": {"indicateur": "hauteur_eau_m", "unite": "m", "diviseur": 1000},
    "Q": {"indicateur": "debit_m3s", "unite": "m3/s", "diviseur": 1000},
}

# Grandeurs journalières de l'historique (codes Hub'Eau -> nos indicateurs).
# Mêmes unités d'origine : mm pour les hauteurs, l/s pour les débits.
GRANDEURS_JOURNALIERES = {
    "QmnJ": {"indicateur": "debit_moyen_journalier_m3s", "unite": "m3/s", "diviseur": 1000},
    "QIXnJ": {"indicateur": "debit_max_journalier_m3s", "unite": "m3/s", "diviseur": 1000},
    "HIXnJ": {"indicateur": "hauteur_max_journaliere_m", "unite": "m", "diviseur": 1000},
}

# On interroge l'API par paquets de stations pour garder des URL courtes
TAILLE_PAQUET = 50


def appeler_api(url, params=None):
    """Fait une requête GET et renvoie la réponse JSON.

    En cas d'erreur réseau passagère, on réessaie jusqu'à 3 fois.
    Hub'Eau répond 200 (tout est là) ou 206 (résultat partiel, il y a une
    page suivante) : les deux sont normaux.
    """
    for essai in range(1, 4):
        try:
            reponse = requests.get(url, params=params, timeout=60)
            if reponse.status_code in (200, 206):
                return reponse.json()
            print(f"  Réponse inattendue {reponse.status_code}, essai {essai}/3")
        except requests.RequestException as erreur:
            print(f"  Erreur réseau ({erreur}), essai {essai}/3")
        time.sleep(2 * essai)  # on patiente un peu plus à chaque essai
    raise RuntimeError(f"Échec de l'appel à {url}")


def lire_toutes_les_pages(url, params):
    """Parcourt toutes les pages d'un résultat et renvoie la liste complète.

    L'API découpe les gros résultats en pages ; chaque page donne l'adresse
    de la suivante dans le champ "next" (None quand c'est la dernière).
    """
    donnees = []
    page = appeler_api(url, params)
    donnees.extend(page["data"])
    while page.get("next"):
        page = appeler_api(page["next"])  # l'adresse contient déjà les paramètres
        donnees.extend(page["data"])
    return donnees


def recuperer_stations(departements):
    """Liste des stations en service pour les départements demandés."""
    stations = []
    for dep in departements:
        params = {"code_departement": dep, "en_service": "true", "size": 1000, "format": "json"}
        resultat = lire_toutes_les_pages(f"{URL_API}/referentiel/stations", params)
        print(f"  Département {dep} : {len(resultat)} stations en service")
        stations.extend(resultat)

    colonnes = [
        "code_station", "libelle_station", "libelle_cours_eau", "code_commune_station",
        "libelle_commune", "code_departement", "latitude_station", "longitude_station",
        "date_ouverture_station",
    ]
    return pd.DataFrame(stations)[colonnes]


def recuperer_observations(codes_stations, jours):
    """Observations temps réel (hauteurs et débits) des N derniers jours."""
    debut = (maintenant_utc() - timedelta(days=jours)).strftime("%Y-%m-%dT%H:%M:%S")
    observations = []
    for i in range(0, len(codes_stations), TAILLE_PAQUET):
        paquet = codes_stations[i:i + TAILLE_PAQUET]
        params = {
            "code_entite": ",".join(paquet),
            "date_debut_obs": debut,
            "size": 20000,  # maximum autorisé par page
            "format": "json",
        }
        resultat = lire_toutes_les_pages(f"{URL_API}/observations_tr", params)
        print(f"  Stations {i + 1} à {i + len(paquet)} : {len(resultat)} observations")
        observations.extend(resultat)
    return pd.DataFrame(observations)


def mettre_au_format_commun(obs, stations, date_collecte):
    """Transforme les observations Hub'Eau en mesures au format commun."""
    # On ajoute la commune de chaque station (jointure sur le code station)
    obs = obs.merge(
        stations[["code_station", "code_commune_station"]], on="code_station", how="left"
    )
    # On ne garde que les grandeurs connues (H et Q)
    obs = obs[obs["grandeur_hydro"].isin(GRANDEURS)]

    mesures = pd.DataFrame({
        "code_risque": CODE_RISQUE,
        "source": SOURCE,
        "code_point": obs["code_station"],
        "code_insee": obs["code_commune_station"],
        "indicateur": obs["grandeur_hydro"].map(lambda g: GRANDEURS[g]["indicateur"]),
        "valeur": obs["resultat_obs"] / obs["grandeur_hydro"].map(lambda g: GRANDEURS[g]["diviseur"]),
        "unite": obs["grandeur_hydro"].map(lambda g: GRANDEURS[g]["unite"]),
        "date_mesure": pd.to_datetime(obs["date_obs"], utc=True),
        "date_collecte": date_collecte,
    })
    return verifier_format_mesures(mesures)


def recuperer_historique(stations, annee_debut, date_collecte):
    """Historique journalier (débit moyen, débit max, hauteur max) depuis annee_debut.

    On fait une requête par grandeur et par paquet de stations ; l'API découpe
    les gros résultats en pages qu'on lit toutes (voir lire_toutes_les_pages).
    """
    codes = stations["code_station"].tolist()
    morceaux = []
    for grandeur in GRANDEURS_JOURNALIERES:
        for i in range(0, len(codes), TAILLE_PAQUET):
            params = {
                "code_entite": ",".join(codes[i:i + TAILLE_PAQUET]),
                "grandeur_hydro_elab": grandeur,
                "date_debut_obs_elab": f"{annee_debut}-01-01",
                "size": 20000,
                "format": "json",
            }
            resultat = lire_toutes_les_pages(f"{URL_API}/obs_elab", params)
            morceaux.extend(resultat)
        print(f"  {grandeur} : terminé ({len(morceaux):,} valeurs au total)")

    obs = pd.DataFrame(morceaux)
    obs = obs.merge(stations[["code_station", "code_commune_station"]], on="code_station", how="left")
    regle = obs["grandeur_hydro_elab"].map(GRANDEURS_JOURNALIERES)
    mesures = pd.DataFrame({
        "code_risque": CODE_RISQUE,
        "source": SOURCE,
        "code_point": obs["code_station"],
        "code_insee": obs["code_commune_station"],
        "indicateur": regle.map(lambda r: r["indicateur"]),
        "valeur": obs["resultat_obs_elab"] / regle.map(lambda r: r["diviseur"]),
        "unite": regle.map(lambda r: r["unite"]),
        "date_mesure": pd.to_datetime(obs["date_obs_elab"], utc=True),
        "date_collecte": date_collecte,
    })
    return verifier_format_mesures(mesures)


def main():
    parser = argparse.ArgumentParser(description="Collecte Hub'Eau hydrométrie")
    parser.add_argument("--jours", type=int, default=1,
                        help="nombre de jours d'historique (1 à 30, défaut : 1)")
    parser.add_argument("--depuis", type=int,
                        help="ajoute l'historique journalier depuis cette année (ex. 2015)")
    args = parser.parse_args()
    jours = max(1, min(args.jours, 30))  # l'API temps réel ne remonte qu'à 1 mois

    date_collecte = maintenant_utc()
    departements = lire_config()["departements"]

    print(f"1/3 Stations des départements {', '.join(departements)}")
    stations = recuperer_stations(departements)

    print(f"2/3 Observations des {jours} dernier(s) jour(s)")
    obs = recuperer_observations(stations["code_station"].tolist(), jours)
    if obs.empty:
        print("Aucune observation reçue : rien à enregistrer.")
        return

    print("3/3 Mise au format commun et enregistrement")
    mesures = mettre_au_format_commun(obs, stations, date_collecte)
    fichier_stations = enregistrer(stations, SOURCE, "stations")
    fichier_mesures = enregistrer(mesures, SOURCE, "mesures")

    # Petit bilan pour vérifier d'un coup d'œil que tout s'est bien passé
    print("\nBilan")
    print(f"  Stations : {len(stations)} -> {fichier_stations.name}")
    print(f"  Mesures  : {len(mesures)} -> {fichier_mesures.name}")
    print(f"  Stations avec au moins une mesure : {mesures['code_point'].nunique()}")
    print(f"  Période : du {mesures['date_mesure'].min()} au {mesures['date_mesure'].max()}")
    print(mesures.groupby("indicateur")["valeur"].describe()[["count", "min", "max"]])

    if args.depuis:
        print(f"\nHistorique journalier depuis {args.depuis}")
        historique = recuperer_historique(stations, args.depuis, date_collecte)
        fichier_hist = enregistrer(historique, SOURCE, "mesures_journalieres", compresser=True)
        print(f"  Valeurs journalières : {len(historique):,} -> {fichier_hist.name}")
        print(f"  Stations : {historique['code_point'].nunique()}")
        print(f"  Période : du {historique['date_mesure'].min().date()} au {historique['date_mesure'].max().date()}")
        print(historique.groupby("indicateur")["valeur"].describe()[["count", "min", "max"]])


if __name__ == "__main__":
    main()
