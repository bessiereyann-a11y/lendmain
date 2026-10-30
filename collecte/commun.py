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
    lignes = []
    for dep in departements:
        url = f"https://geo.api.gouv.fr/departements/{dep}/communes"
        reponse = requete_avec_reprise(url, {"fields": "nom,code,population,centre"})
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


# --- Reprise réseau -------------------------------------------------------
# Codes HTTP « passagers » : le serveur est surchargé ou nous demande
# de ralentir. Cela vaut la peine de réessayer un peu plus tard.
#   408 = délai dépassé, 429 = trop de requêtes, 5xx = erreur du serveur
CODES_A_REESSAYER = {408, 429, 500, 502, 503, 504}
JOURNAL_RESEAU = DOSSIER_BRUT / "journal_reseau.log"
# Journal commun des échecs d'API, lu par le bandeau « Fraîcheur des données »
# (app/fraicheur.py) : une ligne CSV par échec (date UTC, source, message).
JOURNAL_ECHECS = DOSSIER_BRUT / "echecs_api.csv"

# Script lancé -> code de source utilisé par app/fraicheur.py (SOURCES)
SOURCE_DU_SCRIPT = {
    "hubeau_hydrometrie": "hubeau",
    "meteo": "meteo",
    "open_meteo": "open_meteo",
    "meteofrance_arome": "meteofrance_arome",
    "georisques": "georisques",
}


def source_courante():
    """Code de la source d'après le script lancé (ex. collecte/meteo.py -> « meteo »)."""
    import sys
    nom = Path(sys.argv[0]).stem if sys.argv and sys.argv[0] else "inconnue"
    return SOURCE_DU_SCRIPT.get(nom, nom)


def noter_echec(source, message, journal=None, maintenant=None):
    """Ajoute une ligne au journal des échecs d'API (data/brut/echecs_api.csv).

    Ne plante jamais l'appelant. Attention : ne jamais passer la clé API dans le message.
    """
    import csv
    try:
        maintenant = maintenant or maintenant_utc()
        journal = Path(journal or JOURNAL_ECHECS)
        journal.parent.mkdir(parents=True, exist_ok=True)
        nouveau = not journal.exists()
        with open(journal, "a", newline="", encoding="utf-8") as f:
            ecrivain = csv.writer(f)
            if nouveau:
                ecrivain.writerow(["date_utc", "source", "message"])
            ecrivain.writerow([maintenant.isoformat(timespec="seconds"), source, str(message)[:200]])
    except OSError:
        pass


def journaliser_echec(message, source=None):
    """Note un échec réseau : écran, journal détaillé (data/brut/journal_reseau.log)
    et journal des échecs d'API lu par le tableau de bord (data/brut/echecs_api.csv).

    source : code de la source ; par défaut, déduit du script lancé.
    Si on ne peut pas écrire (dossier absent, disque plein...), on n'arrête
    pas la collecte pour autant : on se contente de l'affichage à l'écran.
    """
    ligne = f"{maintenant_utc().isoformat(timespec='seconds')} {message}"
    print(f"  {message}", flush=True)
    try:
        JOURNAL_RESEAU.parent.mkdir(parents=True, exist_ok=True)
        with open(JOURNAL_RESEAU, "a", encoding="utf-8") as f:
            f.write(ligne + "\n")
    except OSError:
        pass
    noter_echec(source or source_courante(), message)


def _attente_retry_after(reponse):
    """Lit l'en-tête Retry-After (nombre de secondes) ; None s'il est absent ou illisible.

    Le serveur peut aussi donner une date HTTP : on la convertit en secondes.
    """
    valeur = reponse.headers.get("Retry-After")
    if not valeur:
        return None
    try:
        return max(0.0, float(valeur))
    except ValueError:
        pass
    try:
        from email.utils import parsedate_to_datetime
        return max(0.0, (parsedate_to_datetime(valeur) - maintenant_utc()).total_seconds())
    except (TypeError, ValueError):
        return None


def requete_avec_reprise(url, params=None, methode="GET", essais=4, attente_s=2,
                         attente_max_s=120, timeout=60, codes_ok=(200,), **options):
    """Envoie une requête HTTP en réessayant en cas d'erreur passagère.

    - essais : nombre total de tentatives ;
    - attente_s : attente avant le 2e essai, doublée à chaque essai (2, 4, 8 s...) ;
    - attente_max_s : on n'attend jamais plus longtemps que cela entre deux essais ;
    - codes_ok : codes HTTP considérés comme une réussite (Hub'Eau renvoie aussi 206) ;
    - options : passées telles quelles à requests (headers, data, stream...).

    On réessaie après une coupure réseau, un 429 (en respectant l'en-tête
    Retry-After si le serveur le donne) ou une erreur 5xx. Une autre erreur
    (404 page absente, 401/403 clé refusée...) ne s'arrangera pas toute seule :
    on s'arrête tout de suite. Chaque échec est noté dans le journal.
    Renvoie l'objet réponse de requests ; lève RuntimeError si tout échoue.
    """
    import time
    import requests

    adresse = url.split("?")[0]  # pour le journal : sans les paramètres (pas de clé affichée)
    for essai in range(1, essais + 1):
        attente = min(attente_s * 2 ** (essai - 1), attente_max_s)
        try:
            reponse = requests.request(methode, url, params=params, timeout=timeout, **options)
        except requests.RequestException as erreur:
            journaliser_echec(f"Erreur réseau sur {adresse} ({type(erreur).__name__}), essai {essai}/{essais}")
        else:
            if reponse.status_code in codes_ok:
                return reponse
            journaliser_echec(f"Réponse {reponse.status_code} de {adresse}, essai {essai}/{essais}")
            if reponse.status_code not in CODES_A_REESSAYER:
                raise RuntimeError(f"Échec de l'appel à {adresse} : code {reponse.status_code}")
            demande = _attente_retry_after(reponse)
            if demande is not None:
                attente = min(demande, attente_max_s)
        if essai < essais:
            time.sleep(attente)
    raise RuntimeError(f"Échec de l'appel à {adresse} après {essais} essais")
