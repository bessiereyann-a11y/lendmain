"""Collecteur météo : pluie observée heure par heure (Météo-France).

Source : meteo.data.gouv.fr, jeu « Données climatologiques de base - horaires »
(open data, sans clé). Météo-France publie un fichier par département et par
période (le plus récent est mis à jour chaque jour) :
    H_<département>_latest-2025-2026.csv.gz       -> du 1er janvier 2025 à hier
    H_<département>_previous-2020-2024.csv.gz     -> 2020 à 2024
    H_<département>_2010-2019.csv.gz              -> 2010 à 2019

Ce script :
1. télécharge le fichier « latest » de chaque département du projet
   (et les fichiers plus anciens avec l'option --depuis) ;
2. garde la pluie horaire (colonne RR1, en mm) et la liste des postes météo ;
3. met les mesures au format commun (voir collecte/commun.py) ;
4. enregistre deux fichiers dans data/brut/meteo/ (mesures compressées en .csv.gz).

Lancement, depuis le dossier LendMain :
    .venv/bin/python collecte/meteo.py                 # 2025 à aujourd'hui
    .venv/bin/python collecte/meteo.py --depuis 2015   # de 2015 à aujourd'hui (plus long)

Bon à savoir :
- les heures sont en temps universel (UTC) ; la valeur à 14h est la pluie
  tombée entre 13h et 14h ;
- le code INSEE de la commune est contenu dans le numéro du poste : ce sont
  ses 5 premiers chiffres (ex. poste 11069001 -> commune 11069, Carcassonne) ;
- les données récentes ne sont pas encore toutes validées par Météo-France
  (colonne QRR1 du fichier d'origine) : on les garde, le tri se fera au nettoyage.
"""

import argparse
import io

import pandas as pd

from commun import (enregistrer, lire_config, maintenant_utc, requete_avec_reprise,
                    verifier_format_mesures)

URL_FICHIERS = "https://meteofrance.s3.sbg.io.cloud.ovh.net/data/synchro_ftp/BASE/HOR"
SOURCE = "meteo"
CODE_RISQUE = "inondation"

# Périodes disponibles : (nom dans le fichier Météo-France, première année, dernière année)
PERIODES = [
    ("2010-2019", 2010, 2019),
    ("previous-2020-2024", 2020, 2024),
    ("latest-2025-2026", 2025, 2026),
]
ANNEE_PAR_DEFAUT = 2025  # sans option, on ne prend que le fichier le plus récent

# Seules colonnes utiles parmi la centaine du fichier (on économise la mémoire)
COLONNES = ["NUM_POSTE", "NOM_USUEL", "LAT", "LON", "ALTI", "AAAAMMJJHH", "RR1"]


def telecharger(departement, periode):
    """Télécharge et lit le fichier horaire d'un département pour une période."""
    url = f"{URL_FICHIERS}/H_{departement}_{periode}.csv.gz"
    print(f"  Téléchargement de {url.rsplit('/', 1)[-1]}...")
    reponse = requete_avec_reprise(url, timeout=300, attente_s=10)
    # Le fichier est compressé (gzip) et ses colonnes sont séparées par des « ; »
    df = pd.read_csv(io.BytesIO(reponse.content), sep=";", compression="gzip",
                     usecols=COLONNES, dtype={"NUM_POSTE": str, "AAAAMMJJHH": str})
    print(f"    {len(df):,} lignes, {df['NUM_POSTE'].nunique()} postes")
    return df


def extraire_postes(brut):
    """Liste des postes météo (un poste = une station de mesure)."""
    postes = (brut.groupby("NUM_POSTE")
              .agg(nom=("NOM_USUEL", "first"), latitude=("LAT", "first"),
                   longitude=("LON", "first"), altitude_m=("ALTI", "first"),
                   premiere_heure=("AAAAMMJJHH", "min"), derniere_heure=("AAAAMMJJHH", "max"),
                   nb_heures_pluie=("RR1", "count"))
              .reset_index()
              .rename(columns={"NUM_POSTE": "code_poste"}))
    postes["code_insee"] = postes["code_poste"].str[:5]
    return postes


def mettre_au_format_commun(brut, date_collecte):
    """Pluie horaire au format commun des mesures."""
    pluie = brut.dropna(subset=["RR1"])  # on ignore les heures sans mesure de pluie
    mesures = pd.DataFrame({
        "code_risque": CODE_RISQUE,
        "source": SOURCE,
        "code_point": pluie["NUM_POSTE"],
        "code_insee": pluie["NUM_POSTE"].str[:5],
        "indicateur": "pluie_mm",
        "valeur": pluie["RR1"],
        "unite": "mm",
        "date_mesure": pd.to_datetime(pluie["AAAAMMJJHH"], format="%Y%m%d%H", utc=True),
        "date_collecte": date_collecte,
    })
    return verifier_format_mesures(mesures)


def main():
    parser = argparse.ArgumentParser(description="Collecte de la pluie horaire Météo-France")
    parser.add_argument("--depuis", type=int, default=ANNEE_PAR_DEFAUT,
                        help="première année à collecter (2010 au plus tôt, défaut : 2025)")
    args = parser.parse_args()
    # On garde les fichiers dont la période se termine après l'année demandée
    periodes = [nom for nom, debut, fin in PERIODES if fin >= args.depuis]

    date_collecte = maintenant_utc()
    departements = lire_config()["departements"]

    print(f"1/3 Téléchargement des fichiers horaires ({', '.join(departements)})")
    morceaux = [telecharger(dep, periode) for dep in departements for periode in periodes]
    brut = pd.concat(morceaux, ignore_index=True)
    # Un fichier de 10 ans peut commencer avant l'année demandée : on coupe
    brut = brut[brut["AAAAMMJJHH"] >= f"{args.depuis}010100"]

    print("2/3 Postes météo et mise au format commun")
    postes = extraire_postes(brut)
    mesures = mettre_au_format_commun(brut, date_collecte)

    print("3/3 Enregistrement")
    f_postes = enregistrer(postes, SOURCE, "postes")
    f_mesures = enregistrer(mesures, SOURCE, "mesures", compresser=True)

    # Bilan
    actifs = postes[postes["nb_heures_pluie"] > 0]
    print("\nBilan")
    print(f"  Postes : {len(postes)} (dont {len(actifs)} mesurent la pluie) -> {f_postes.name}")
    print(f"  Mesures de pluie horaire : {len(mesures):,} -> {f_mesures.name}")
    print(f"  Période : du {mesures['date_mesure'].min()} au {mesures['date_mesure'].max()}")
    print(f"  Pluie horaire maximale : {mesures['valeur'].max()} mm")
    top = (mesures.nlargest(5, "valeur")
           .merge(postes[["code_poste", "nom"]], left_on="code_point", right_on="code_poste"))
    print("  Les 5 heures les plus pluvieuses :")
    print(top[["nom", "date_mesure", "valeur"]].to_string(index=False))


if __name__ == "__main__":
    main()
