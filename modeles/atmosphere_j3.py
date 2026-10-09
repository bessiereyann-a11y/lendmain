"""Variables atmosphériques pour le modèle de crue J+3 (notebook 05).

Lit les fichiers de collecte/open_meteo_atmosphere.py et calcule, pour chaque
jour J, des indices du même genre que ceux de la pluie dans crue_j3.py :
- ce qu'on sait le jour J (réanalyse ERA5) ;
- ce qui est attendu de J+1 à J+3 :
    * pour l'apprentissage : les valeurs ERA5 réellement survenues (comme la
      « pluie parfaite » du notebook 03) ;
    * pour le test : les vraies prévisions ECMWF faites 1, 2 et 3 jours avant.

Le « vent marin » : on ne garde du vent que sa part qui souffle DEPUIS le
sud-est (135°), c'est-à-dire de la mer vers les Corbières.
    vent_marin = vitesse × cos(direction − 135°)
    → positif quand le vent vient du sud-est (de l'est au sud, il compte en partie),
    → négatif quand il vient du nord-ouest (tramontane, cers : vent de terre, sec).
"""

from pathlib import Path

import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "data" / "brut" / "open_meteo_atmosphere"
DIRECTION_MARIN = 135  # sud-est, en degrés (d'où vient le vent)
HORIZON_JOURS = 3


def lire_mesures():
    """Dernier fichier de mesures, une ligne par point, heure et indicateur."""
    fichier = sorted(DOSSIER.glob("mesures_*.csv.gz"))[-1]
    df = pd.read_csv(fichier, usecols=["source", "code_point", "indicateur", "valeur", "date_mesure"])
    df["date_mesure"] = pd.to_datetime(df["date_mesure"], utc=True)
    return df


def indices_par_jour(horaire):
    """Résume un tableau horaire (une colonne par point_indicateur) en indices journaliers.

    Les jours sont des jours UTC, comme pour la pluie dans crue_j3.py.
    """
    h = horaire.copy()
    angle = np.radians(h["mer_vent_direction_deg"] - DIRECTION_MARIN)
    h["vent_marin"] = h["mer_vent_vitesse_kmh"] * np.cos(angle)
    jour = h.index.tz_convert("UTC").tz_localize(None).floor("D")
    groupes = h.groupby(jour)
    resume = pd.DataFrame({
        "vent_marin_moy": groupes["vent_marin"].mean(),   # km/h, moyenne de la journée
        "vent_marin_max": groupes["vent_marin"].max(),    # km/h, l'heure la plus forte
        "pression_min": groupes["bassin_pression_mer_hpa"].min(),  # hPa, le creux de la journée
        "humidite_air": groupes["bassin_humidite_pct"].mean(),     # %, moyenne de la journée
    })
    for col in ["bassin_humidite_sol_0_7cm", "bassin_humidite_sol_7_28cm"]:
        if col in h:
            resume[col.replace("bassin_", "")] = groupes[col].mean()
    return resume


def tableau_horaire(df, source, suffixe=""):
    """Tableau large (une colonne par point et indicateur) pour une source donnée."""
    sous = df[df["source"] == source].copy()
    if suffixe:
        sous = sous[sous["indicateur"].str.endswith(suffixe)]
        sous["indicateur"] = sous["indicateur"].str.replace(suffixe, "", regex=False)
    sous["colonne"] = sous["code_point"] + "_" + sous["indicateur"]
    return sous.pivot_table(index="date_mesure", columns="colonne", values="valeur")


def observe_par_jour(df=None):
    """Indices journaliers « observés » (ERA5), depuis 2015."""
    df = lire_mesures() if df is None else df
    return indices_par_jour(tableau_horaire(df, "open_meteo_era5"))


def prevu_par_jour(df=None):
    """Indices journaliers PRÉVUS par ECMWF, un tableau par échéance (1, 2, 3 jours avant)."""
    df = lire_mesures() if df is None else df
    return {k: indices_par_jour(tableau_horaire(df, "open_meteo_ecmwf", f"_prevu_j{k}"))
            for k in range(1, HORIZON_JOURS + 1)}


def resumer_3_jours(par_echeance):
    """Combine les 3 jours à venir en un seul résumé par variable.

    par_echeance[k] = indices du jour J+k (déjà ramenés sur la ligne du jour J).
    """
    j = list(par_echeance.values())
    return pd.DataFrame({
        "vent_marin_futur_max": pd.concat([x["vent_marin_max"] for x in j], axis=1).max(axis=1, skipna=False),
        "vent_marin_futur_moy": sum(x["vent_marin_moy"] for x in j) / len(j),
        "pression_futur_min": pd.concat([x["pression_min"] for x in j], axis=1).min(axis=1, skipna=False),
        "humidite_air_futur": sum(x["humidite_air"] for x in j) / len(j),
    })


def ajouter_atmosphere(jeu, mode, df=None):
    """Ajoute les colonnes atmosphériques au jeu du modèle J+3.

    mode = "parfait" : les 3 jours à venir sont les valeurs ERA5 réellement survenues
                       (apprentissage, et plafond) ;
    mode = "prevu"   : les 3 jours à venir sont les prévisions ECMWF (le test honnête).
    Les colonnes « du jour J » viennent toujours d'ERA5.
    """
    df = lire_mesures() if df is None else df
    obs = observe_par_jour(df).reindex(jeu.index)
    sortie = jeu.copy()
    # Connu le jour J
    sortie["vent_marin_max_j"] = obs["vent_marin_max"]
    sortie["pression_min_j"] = obs["pression_min"]
    sortie["pression_baisse_1j"] = obs["pression_min"] - obs["pression_min"].shift(1)
    sortie["humidite_air_j"] = obs["humidite_air"]
    sortie["humidite_sol_0_7cm_j"] = obs["humidite_sol_0_7cm"]
    sortie["humidite_sol_7_28cm_j"] = obs["humidite_sol_7_28cm"]
    # Attendu de J+1 à J+3
    if mode == "parfait":
        par_echeance = {k: obs.shift(-k) for k in range(1, HORIZON_JOURS + 1)}
    elif mode == "prevu":
        prev = prevu_par_jour(df)
        # la valeur du jour J+k prévue k jours avant, ramenée sur la ligne du jour J
        par_echeance = {k: prev[k].reindex(jeu.index).shift(-k) for k in range(1, HORIZON_JOURS + 1)}
    else:
        raise ValueError("mode doit valoir 'parfait' ou 'prevu'")
    for col, valeurs in resumer_3_jours(par_echeance).items():
        sortie[col] = valeurs
    return sortie


# Groupes de colonnes, pour comparer les versions du modèle dans le notebook 05
VENT = ["vent_marin_max_j", "vent_marin_futur_max", "vent_marin_futur_moy"]
PRESSION_HUMIDITE = ["pression_min_j", "pression_baisse_1j", "pression_futur_min",
                     "humidite_air_j", "humidite_air_futur"]
SOL = ["humidite_sol_0_7cm_j", "humidite_sol_7_28cm_j"]
