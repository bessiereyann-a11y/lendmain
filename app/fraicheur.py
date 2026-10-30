"""Fraîcheur des données : chaque source est-elle à jour, en retard ou en panne ?

Pour chaque source on cherche la date de la dernière donnée :
1. d'abord dans DuckDB (table mesures, colonne date_mesure, par source) ;
2. sinon dans les noms de fichiers de data/brut/<source>/ (les collecteurs
   écrivent « nom_AAAAMMJJ_HHMM.csv », voir collecte/commun.enregistrer).

L'état dépend de l'âge de cette donnée, avec deux seuils simples par source :
- âge < seuil « retard »  -> à jour
- âge < seuil « panne »   -> en retard
- sinon (ou aucune date)  -> en panne

Les échecs d'API sont notés dans data/brut/echecs_api.csv par commun.noter_echec()
(une ligne par échec : date UTC, source, message), aussi bien par les collecteurs
(requete_avec_reprise -> journaliser_echec) que par l'onglet Alertes officielles. Le bandeau affiche le dernier.

Tout est testable sans Streamlit : la fonction etat() reçoit la date « maintenant »
en paramètre, on peut donc lui donner des dates factices.
"""

import csv
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.append(str(RACINE / "collecte"))
import commun  # noqa: E402  (journal des échecs d'API partagé avec les collecteurs)

DOSSIER_BRUT = RACINE / "data" / "brut"
BASE = RACINE / "data" / "lendmain.duckdb"
JOURNAL_ECHECS = commun.JOURNAL_ECHECS  # data/brut/echecs_api.csv

# Seuils (en heures) : au-delà de « retard » la source est en retard,
# au-delà de « panne » elle est considérée en panne.
SOURCES = {
    "hubeau": {"nom": "Hub'Eau (hauteurs et débits)", "retard": 3, "panne": 24},
    "meteo": {"nom": "Météo-France (pluie horaire)", "retard": 6, "panne": 48},
    "open_meteo": {"nom": "Prévision ARPEGE (Open-Meteo)", "retard": 24, "panne": 72},
    "meteofrance_arome": {"nom": "Prévision AROME (archive)", "retard": 30, "panne": 72},
    "georisques": {"nom": "Géorisques (CatNat, zonages)", "retard": 24 * 60, "panne": 24 * 365},
    "vigilance_mf": {"nom": "Vigilance Météo-France", "retard": 1, "panne": 6},
    "vigicrues": {"nom": "Vigicrues", "retard": 1, "panne": 6},
}

A_JOUR, EN_RETARD, EN_PANNE = "à jour", "en retard", "en panne"

# Dernières lectures réussies des API lues en direct (rempli par alertes_officielles.py)
LECTURES_REUSSIES = {}

# Repère « _20261030_0915 » dans un nom de fichier
MOTIF_DATE = re.compile(r"_(\d{8})_(\d{4})")


# ---------- 1. Calcul de l'état (logique pure, facile à tester) ----------

def etat(derniere_date, seuils, maintenant):
    """Renvoie « à jour », « en retard » ou « en panne » selon l'âge de la donnée."""
    if derniere_date is None:
        return EN_PANNE
    age = maintenant - derniere_date
    if age < timedelta(hours=seuils["retard"]):
        return A_JOUR
    if age < timedelta(hours=seuils["panne"]):
        return EN_RETARD
    return EN_PANNE


def date_dans_nom(nom_fichier):
    """Extrait la date UTC d'un nom comme « mesures_20261030_0915.csv » (None si absente)."""
    trouve = MOTIF_DATE.search(nom_fichier)
    if not trouve:
        return None
    return datetime.strptime(trouve.group(1) + trouve.group(2), "%Y%m%d%H%M").replace(tzinfo=timezone.utc)


def en_utc(date):
    """Ajoute le fuseau UTC à une date qui n'en a pas (DuckDB stocke les heures en UTC)."""
    if date is None:
        return None
    if hasattr(date, "to_pydatetime"):  # date pandas -> date Python
        date = date.to_pydatetime()
    return date if date.tzinfo else date.replace(tzinfo=timezone.utc)


# ---------- 2. Lecture des dates (DuckDB, fichiers, journal des échecs) ----------

# Sources de prévision : leur date_mesure est dans le futur (jusqu'à J+3), elle
# paraîtrait toujours « à jour ». On juge donc leur fraîcheur sur date_collecte.
SOURCES_PREVISION = {"open_meteo", "meteofrance_arome"}


def dates_duckdb(base=BASE):
    """Dernière donnée par source dans la table mesures ({} si la base est absente).

    date_mesure pour les observations, date_collecte pour les prévisions.
    """
    if not Path(base).exists():
        return {}
    try:
        import duckdb
        with duckdb.connect(str(base), read_only=True) as con:
            lignes = con.execute("""SELECT source, max(date_mesure), max(date_collecte)
                                    FROM mesures GROUP BY source""").fetchall()
        dates = {source: (collecte if source in SOURCES_PREVISION else mesure)
                 for source, mesure, collecte in lignes}
        return {source: en_utc(date) for source, date in dates.items() if date is not None}
    except Exception:
        # Base verrouillée ou table absente : on se rabat sur les fichiers
        return {}


def date_fichiers(source, dossier_brut=DOSSIER_BRUT):
    """Date du fichier le plus récent de data/brut/<source>/ (lue dans son nom)."""
    dossier = Path(dossier_brut) / source
    if not dossier.is_dir():
        return None
    dates = [date_dans_nom(f.name) for f in dossier.iterdir()]
    dates = [d for d in dates if d is not None]
    return max(dates) if dates else None


def noter_echec(source, message, journal=JOURNAL_ECHECS, maintenant=None):
    """Ajoute une ligne au journal des échecs d'API. Ne plante jamais l'appelant.

    Un seul journal pour tout le projet : l'écriture est faite par
    collecte/commun.noter_echec, que les collecteurs utilisent aussi
    (via journaliser_echec, appelé par requete_avec_reprise).
    Attention : ne jamais passer la clé API dans le message.
    """
    commun.noter_echec(source, message, journal=journal, maintenant=maintenant)


def derniers_echecs(journal=JOURNAL_ECHECS):
    """Dernier échec connu par source : {source: (date, message)}.

    Une ligne abîmée (écriture interrompue...) est ignorée : le bandeau ne doit
    jamais faire planter le tableau de bord.
    """
    journal = Path(journal)
    if not journal.exists():
        return {}
    echecs = {}
    try:
        with open(journal, encoding="utf-8", errors="replace") as f:
            for ligne in csv.DictReader(f):
                try:
                    date = en_utc(datetime.fromisoformat(ligne["date_utc"]))
                except (KeyError, TypeError, ValueError):
                    continue
                # Le fichier est écrit dans l'ordre : la dernière ligne lue est la plus récente
                echecs[ligne.get("source")] = (date, ligne.get("message") or "")
    except OSError:
        return {}
    return echecs


# ---------- 3. Tableau récapitulatif ----------

def tableau_fraicheur(maintenant=None, base=BASE, dossier_brut=DOSSIER_BRUT,
                      journal=JOURNAL_ECHECS, dates_connues=None):
    """Une ligne par source : nom, dernière donnée, âge, état, dernier échec.

    dates_connues permet de fournir des dates (ex. date de lecture réussie
    d'une API en direct) qui priment sur DuckDB et les fichiers.
    """
    maintenant = maintenant or datetime.now(timezone.utc)
    en_base = dates_duckdb(base)
    echecs = derniers_echecs(journal)
    dates_connues = dates_connues or {}
    lignes = []
    for code, seuils in SOURCES.items():
        derniere = dates_connues.get(code) or en_base.get(code) or date_fichiers(code, dossier_brut)
        derniere = en_utc(derniere)
        echec = echecs.get(code)
        lignes.append({
            "source": code,
            "nom": seuils["nom"],
            "derniere_donnee": derniere,
            "age_heures": None if derniere is None else round((maintenant - derniere).total_seconds() / 3600, 1),
            "etat": etat(derniere, seuils, maintenant),
            "dernier_echec": None if echec is None else f"{echec[0]:%d/%m %H:%M} UTC : {echec[1]}",
        })
    return lignes


# ---------- 4. Affichage Streamlit (bandeau repliable) ----------

PASTILLES = {A_JOUR: "🟢", EN_RETARD: "🟠", EN_PANNE: "🔴"}


def afficher_bandeau(dates_connues=None):
    """Petit bandeau « Fraîcheur des données » à placer en haut d'une page."""
    import streamlit as st

    lignes = tableau_fraicheur(dates_connues=dates_connues)
    resume = " · ".join(f"{PASTILLES[l['etat']]} {l['nom'].split(' (')[0]}" for l in lignes)
    with st.expander(f"Fraîcheur des données : {resume}", expanded=False):
        for l in lignes:
            date = "aucune donnée" if l["derniere_donnee"] is None else f"{l['derniere_donnee']:%d/%m/%Y %H:%M} UTC"
            texte = f"{PASTILLES[l['etat']]} **{l['nom']}** : {l['etat']} (dernière donnée : {date})"
            if l["dernier_echec"]:
                texte += f"  \n  dernier échec : {l['dernier_echec']}"
            st.markdown(texte)
        st.caption("Seuils : voir SOURCES dans app/fraicheur.py. Une source en panne n'empêche pas "
                   "de suivre les consignes officielles (Vigicrues, Météo-France, 112).")
