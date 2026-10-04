"""Outils partagés par tous les collecteurs.

Chaque collecteur (une source = un script) produit ses mesures dans le
même format, celui de la table `mesures` de sql/schema.sql, avec en plus
le type de risque, l'identifiant du point de mesure et la date de collecte.
Ainsi, ajouter une source ou un risque ne change pas la suite du projet.
"""

from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import yaml

# Dossier racine du projet (le dossier parent de collecte/)
RACINE = Path(__file__).resolve().parent.parent
DOSSIER_BRUT = RACINE / "data" / "brut"

# Colonnes communes à toutes les mesures, quelle que soit la source
COLONNES_MESURES = [
    "code_risque",   # ex. inondation (voir config/risques.yaml)
    "source",        # ex. hubeau
    "code_point",    # identifiant du point de mesure (station, capteur...)
    "code_insee",    # commune où se trouve le point de mesure
    "indicateur",    # ex. hauteur_eau_m, debit_m3s
    "valeur",
    "unite",
    "date_mesure",   # en temps universel (UTC)
    "date_collecte", # quand on a téléchargé la donnée (UTC)
]


# Colonnes communes à tous les événements (arrêtés, crues historiques...),
# proches de la table `evenements` de sql/schema.sql
COLONNES_EVENEMENTS = [
    "code_risque",       # ex. inondation, secheresse
    "source",            # ex. georisques
    "identifiant",       # identifiant de l'événement chez la source
    "code_insee",        # commune concernée
    "date_debut",
    "date_fin",
    "date_publication",  # ex. parution au Journal officiel
    "description",       # libellé d'origine, gardé tel quel
    "date_collecte",
]


def lire_config():
    """Lit config/projet.yaml et renvoie son contenu sous forme de dictionnaire."""
    with open(RACINE / "config" / "projet.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def lire_cle_api(nom):
    """Lit une clé d'API dans le fichier .env (à la racine du projet).

    Le fichier .env contient des lignes NOM=valeur. Il est ignoré par Git
    (voir .gitignore) : les clés ne partent jamais sur GitHub. On cherche
    d'abord une variable d'environnement du même nom, puis le fichier.
    Ne jamais afficher la valeur renvoyée (print, logs, captures d'écran).
    """
    import os

    if os.environ.get(nom):
        return os.environ[nom]
    fichier = RACINE / ".env"
    if fichier.exists():
        for ligne in fichier.read_text(encoding="utf-8").splitlines():
            cle, _, valeur = ligne.partition("=")
            if cle.strip() == nom:
                return valeur.strip().strip('"').strip("'")
    raise RuntimeError(f"Clé {nom} introuvable : l'ajouter dans le fichier .env (ligne {nom}=...)")


def maintenant_utc():
    """Date et heure actuelles en temps universel."""
    return datetime.now(timezone.utc)


def enregistrer(df, source, nom, compresser=False):
    """Enregistre un tableau en CSV dans data/brut/<source>/.

    Le nom du fichier contient la date et l'heure de collecte, pour ne jamais
    écraser une collecte précédente. Renvoie le chemin du fichier créé.
    Avec compresser=True, le fichier est compressé (.csv.gz, environ 10 fois
    plus petit) : pandas, DuckDB et DBeaver savent le lire directement.
    """
    dossier = DOSSIER_BRUT / source
    dossier.mkdir(parents=True, exist_ok=True)
    horodatage = maintenant_utc().strftime("%Y%m%d_%H%M")
    extension = ".csv.gz" if compresser else ".csv"
    chemin = dossier / f"{nom}_{horodatage}{extension}"
    df.to_csv(chemin, index=False)
    return chemin


def verifier_format_mesures(df):
    """Vérifie que le tableau a exactement les colonnes communes, dans l'ordre."""
    if list(df.columns) != COLONNES_MESURES:
        raise ValueError(f"Colonnes inattendues : {list(df.columns)}")
    return df


def verifier_format_evenements(df):
    """Même vérification pour les événements."""
    if list(df.columns) != COLONNES_EVENEMENTS:
        raise ValueError(f"Colonnes inattendues : {list(df.columns)}")
    return df


def recuperer_communes(departements):
    """Liste des communes des départements, avec population et coordonnées.

    Source : API Découpage administratif (geo.api.gouv.fr), open data sans clé,
    population issue de l'INSEE. Sert de référentiel à plusieurs collecteurs
    et alimente la table `communes` de sql/schema.sql.
    """
    import requests  # importé ici : seuls les collecteurs qui en ont besoin l'utilisent

    lignes = []
    for dep in departements:
        url = f"https://geo.api.gouv.fr/departements/{dep}/communes"
        reponse = requests.get(url, params={"fields": "nom,code,population,centre"}, timeout=60)
        reponse.raise_for_status()
        for c in reponse.json():
            lon, lat = c["centre"]["coordinates"] if c.get("centre") else (None, None)
            lignes.append({
                "code_insee": c["code"],
                "nom": c["nom"],
                "departement": dep,
                "population": c.get("population"),
                "latitude": lat,
                "longitude": lon,
            })
    return pd.DataFrame(lignes)
