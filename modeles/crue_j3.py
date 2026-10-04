"""Préparation des données du modèle de crue à J+3 (bassin de l'Aude).

Question posée au modèle, chaque jour J :
    « Le débit maximum journalier à la station cible va-t-il dépasser le seuil
      de crue au moins une fois dans les 3 prochains jours (J+1, J+2 ou J+3) ? »

Règle d'or contre la triche (« fuite de données ») : pour prédire depuis le
jour J, on n'utilise QUE des informations connues le soir du jour J
(pluie et débits jusqu'à J inclus). Jamais de données de J+1 ou après.

Ce module est utilisé par notebooks/02_modele_crue_j3_aude.ipynb.
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "lendmain.duckdb"

# Station dont on prévoit la crue : en aval de la confluence avec l'Orbieu
STATION_CIBLE = "Y145202001"  # L'Aude à Saint-Marcel-sur-Aude

# Stations dont le débit du jour sert d'indice (amont -> aval)
STATIONS_DEBIT = {
    "Y123201001": "carcassonne",   # L'Aude à Carcassonne - Pont-Vieux
    "Y142203001": "trebes",        # L'Aude à Trèbes
    "Y142201001": "puicheric",     # L'Aude à Puichéric
    "Y156401001": "luc_orbieu",    # L'Orbieu à Luc-sur-Orbieu
    "Y158402001": "villedaigne",   # L'Orbieu à Villedaigne
    STATION_CIBLE: "st_marcel",    # la station cible elle-même
}

# Pluviomètres du bassin, en deux groupes (tous ont un historique depuis 2015)
PLUVIO_ORBIEU = ["11016003", "11260002", "11203004", "11412001"]
#   Arquettes-en-Val, Mouthoumet, Lézignan-Corbières, Villardebelle
PLUVIO_AUDE = ["11069001", "11081003", "11221004", "11004001", "11168001",
               "11028001", "11136001", "11181002", "11076001"]
#   Carcassonne, Caunes-Minervois, Les Martys, Alaigne, Granes,
#   Belcaire, Fanjeaux, Labécède-Lauragais, Castelnaudary

HORIZON_JOURS = 3


def lire_debits(con):
    """Débits journaliers (max et moyen) des stations choisies, un jour par ligne."""
    codes = ", ".join(f"'{c}'" for c in STATIONS_DEBIT)
    df = con.sql(f"""
        SELECT code_point, indicateur, date_mesure::DATE AS jour, valeur
        FROM mesures
        WHERE indicateur IN ('debit_max_journalier_m3s', 'debit_moyen_journalier_m3s')
          AND code_point IN ({codes})
    """).df()
    df["colonne"] = (df["code_point"].map(STATIONS_DEBIT) + "_"
                     + df["indicateur"].map({"debit_max_journalier_m3s": "qmax",
                                             "debit_moyen_journalier_m3s": "qmoy"}))
    # « pivot » : une colonne par station et par indicateur
    return df.pivot_table(index="jour", columns="colonne", values="valeur")


def lire_pluie(con):
    """Pluie journalière (somme des 24 h, en UTC) moyenne et maximale par groupe."""
    tous = PLUVIO_ORBIEU + PLUVIO_AUDE
    codes = ", ".join(f"'{c}'" for c in tous)
    df = con.sql(f"""
        SELECT code_point, date_mesure::DATE AS jour, sum(valeur) AS pluie_jour
        FROM mesures
        WHERE indicateur = 'pluie_mm' AND code_point IN ({codes})
        GROUP BY ALL
    """).df()
    par_poste = df.pivot_table(index="jour", columns="code_point", values="pluie_jour")
    return pluie_par_groupe(par_poste)


def pluie_par_groupe(par_poste):
    """Pluie journalière moyenne et maximale par groupe, à partir d'une colonne par poste."""
    pluie = pd.DataFrame(index=par_poste.index)
    for nom, groupe in [("orbieu", PLUVIO_ORBIEU), ("aude", PLUVIO_AUDE)]:
        presents = [c for c in groupe if c in par_poste.columns]
        pluie[f"pluie_{nom}_moy"] = par_poste[presents].mean(axis=1)
        pluie[f"pluie_{nom}_max"] = par_poste[presents].max(axis=1)
    return pluie


def calculer_indices(debits, pluie):
    """Calcule les indices de chaque jour à partir des débits et de la pluie journaliers.

    Utilisée pour l'historique (construire_jeu) ET pour le calcul du jour en
    direct (modeles/direct_j3.py) : les deux passent exactement par les mêmes règles.
    Renvoie (indices, débit max de la station cible).
    """
    # Calendrier complet : un jour manquant devient une ligne vide (NaN)
    jours = pd.date_range(min(debits.index.min(), pluie.index.min()),
                          max(debits.index.max(), pluie.index.max()), freq="D")
    df = debits.reindex(jours).join(pluie.reindex(jours))
    for station in STATIONS_DEBIT.values():  # une station absente devient une colonne vide
        for suffixe in ["qmax", "qmoy"]:
            if f"{station}_{suffixe}" not in df:
                df[f"{station}_{suffixe}"] = np.nan

    indices = pd.DataFrame(index=jours)
    # Pluie : cumuls sur 1, 3 et 7 jours qui se terminent le jour J
    for nom in ["orbieu", "aude"]:
        for n in [1, 3, 7]:
            indices[f"pluie_{nom}_{n}j"] = df[f"pluie_{nom}_moy"].rolling(n, min_periods=1).sum()
        indices[f"pluie_{nom}_max_poste_1j"] = df[f"pluie_{nom}_max"]
    # Débits : valeur du jour J et évolution depuis la veille (la rivière monte ?)
    for station in STATIONS_DEBIT.values():
        indices[f"{station}_qmax"] = df[f"{station}_qmax"]
        indices[f"{station}_qmoy"] = df[f"{station}_qmoy"]
        indices[f"{station}_hausse_1j"] = df[f"{station}_qmax"] - df[f"{station}_qmax"].shift(1)
    # Saison : les crues de l'Aude arrivent surtout en automne (épisodes méditerranéens).
    # sin/cos du mois pour que décembre et janvier soient « voisins »
    mois = jours.month
    indices["mois_sin"] = np.sin(2 * np.pi * mois / 12)
    indices["mois_cos"] = np.cos(2 * np.pi * mois / 12)

    # Débit max des 3 jours SUIVANTS à la station cible (c'est l'avenir : la cible)
    qmax_cible = df["st_marcel_qmax"]
    futur = pd.concat([qmax_cible.shift(-k) for k in range(1, HORIZON_JOURS + 1)], axis=1)
    indices["qmax_3j_suivants"] = futur.max(axis=1, skipna=False)  # inconnu si un jour manque
    return indices, qmax_cible


def construire_jeu(chemin_base=BASE):
    """Tableau final : une ligne par jour J, les indices connus à J et la cible.

    Renvoie aussi le débit max de la station cible (utile pour fixer le seuil).
    """
    con = duckdb.connect(str(chemin_base), read_only=True)
    debits = lire_debits(con)
    pluie = lire_pluie(con)
    con.close()
    return calculer_indices(debits, pluie)


def ajouter_cible(jeu, seuil):
    """Ajoute la colonne cible (1 = crue dans les 3 jours) et retire les lignes sans réponse."""
    jeu = jeu.dropna(subset=["qmax_3j_suivants"]).copy()
    jeu["crue_3j"] = (jeu["qmax_3j_suivants"] > seuil).astype(int)
    return jeu


def colonnes_indices(jeu):
    """Liste des colonnes utilisées comme indices (tout sauf la cible et le futur)."""
    return [c for c in jeu.columns if c not in ("qmax_3j_suivants", "crue_3j")]


def ajouter_pluie_parfaite(jeu_complet):
    """Ajoute la pluie RÉELLEMENT tombée les jours suivants, comme une prévision parfaite.

    ⚠️ Ce n'est PAS utilisable en vrai : le jour J, personne ne connaît la pluie
    exacte de J+1 à J+3. Ça sert uniquement à mesurer un PLAFOND : la meilleure
    performance qu'on pourrait espérer avec une prévision de pluie sans erreur.
    """
    jeu = jeu_complet.copy()
    for nom in ["orbieu", "aude"]:
        pluie_jour = jeu[f"pluie_{nom}_1j"]
        jeu[f"pluie_{nom}_future_1j"] = pluie_jour.shift(-1)
        jeu[f"pluie_{nom}_future_3j"] = sum(pluie_jour.shift(-k) for k in range(1, HORIZON_JOURS + 1))
    return jeu


def lire_pluie_prevue(chemin_base=BASE):
    """Pluie journalière PRÉVUE par ARPEGE (Open-Meteo), moyenne par groupe de postes.

    Renvoie une colonne par groupe et par échéance, ex. « orbieu_j2 » = pluie du
    jour prévue environ 2 jours avant, moyenne des postes côté Orbieu.
    """
    con = duckdb.connect(str(chemin_base), read_only=True)
    df = con.sql("""
        SELECT code_point, indicateur, date_mesure::DATE AS jour, sum(valeur) AS pluie_jour
        FROM mesures
        WHERE source = 'open_meteo'
        GROUP BY ALL
    """).df()
    con.close()
    df["echeance"] = df["indicateur"].str.extract(r"_(j\d)_")[0]
    prevue = pd.DataFrame()
    for nom, groupe in [("orbieu", PLUVIO_ORBIEU), ("aude", PLUVIO_AUDE)]:
        sous = df[df["code_point"].isin(groupe)]
        moyenne = sous.groupby(["jour", "echeance"])["pluie_jour"].mean().unstack()
        moyenne.columns = [f"{nom}_{e}" for e in moyenne.columns]
        prevue = moyenne if prevue.empty else prevue.join(moyenne, how="outer")
    prevue.index = pd.to_datetime(prevue.index)
    return prevue


def ajouter_pluie_prevue(jeu_complet, chemin_base=BASE):
    """Remplit les colonnes « pluie future » avec les VRAIES prévisions ARPEGE.

    Mêmes noms de colonnes que ajouter_pluie_parfaite, pour pouvoir utiliser le
    même modèle : le jour J, la pluie de J+k est celle prévue environ k jours avant,
    donc calculée vers le jour J (ce qu'on savait vraiment ce jour-là).
    Les jours sans prévision archivée (avant le 21/01/2024) restent vides.
    """
    jeu = jeu_complet.copy()
    prevue = lire_pluie_prevue(chemin_base).reindex(jeu.index)
    for nom in ["orbieu", "aude"]:
        jeu[f"pluie_{nom}_future_1j"] = prevue[f"{nom}_j1"].shift(-1)
        jeu[f"pluie_{nom}_future_3j"] = sum(prevue[f"{nom}_j{k}"].shift(-k)
                                            for k in range(1, HORIZON_JOURS + 1))
    return jeu
