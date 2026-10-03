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


def lire_config():
    """Lit config/projet.yaml et renvoie son contenu sous forme de dictionnaire."""
    with open(RACINE / "config" / "projet.yaml", encoding="utf-8") as f:
        return yaml.safe_load(f)


def maintenant_utc():
    """Date et heure actuelles en temps universel."""
    return datetime.now(timezone.utc)


def enregistrer(df, source, nom):
    """Enregistre un tableau en CSV dans data/brut/<source>/.

    Le nom du fichier contient la date et l'heure de collecte, pour ne jamais
    écraser une collecte précédente. Renvoie le chemin du fichier créé.
    """
    dossier = DOSSIER_BRUT / source
    dossier.mkdir(parents=True, exist_ok=True)
    horodatage = maintenant_utc().strftime("%Y%m%d_%H%M")
    chemin = dossier / f"{nom}_{horodatage}.csv"
    df.to_csv(chemin, index=False)
    return chemin


def verifier_format_mesures(df):
    """Vérifie que le tableau a exactement les colonnes communes, dans l'ordre."""
    if list(df.columns) != COLONNES_MESURES:
        raise ValueError(f"Colonnes inattendues : {list(df.columns)}")
    return df
