"""Nettoyage des données brutes (data/brut/) vers data/propre/.

Le nettoyage se fait en 5 étapes ; ce script réalise les deux premières :
  1. un même format de date partout ;
  2. des unités harmonisées et vérifiées (m, m3/s, mm).
Les étapes suivantes viendront plus tard : 3. doublons et stations muettes,
4. rattachement de chaque mesure à une commune INSEE, 5. fichiers propres finaux.

Règle d'or : on ne modifie JAMAIS data/brut/. On lit le fichier le plus récent
de chaque type et on écrit une version nettoyée dans data/propre/<source>/.
Le nombre de lignes ne doit pas changer à ces étapes : on ne supprime rien,
on signale seulement les valeurs suspectes (une colonne « alerte_unite »).

Conventions de date choisies :
  - horodatages (mesures, collectes) : temps universel, au format ISO 8601
    avec un Z final, ex. 2026-10-03T15:10:00Z ;
  - dates simples (arrêtés, documents, ouverture de station) : AAAA-MM-JJ,
    ex. 2026-10-03.

Lancement, depuis le dossier LendMain :
    .venv/bin/python nettoyage/nettoyer.py
"""

from pathlib import Path

import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BRUT = RACINE / "data" / "brut"
PROPRE = RACINE / "data" / "propre"

FORMAT_HORODATAGE = "%Y-%m-%dT%H:%M:%SZ"
FORMAT_DATE = "%Y-%m-%d"

# Fichiers à nettoyer : (dossier, début du nom, colonnes de dates et leur nature)
#   "horodatage" -> date + heure en UTC
#   "date"       -> date seule
#   "aaaammjjhh" -> format compact de Météo-France, ex. 2026100314 (UTC)
FICHIERS = [
    ("hubeau", "mesures", {"date_mesure": "horodatage", "date_collecte": "horodatage"}),
    ("hubeau", "stations", {"date_ouverture_station": "date"}),
    ("meteo", "mesures", {"date_mesure": "horodatage", "date_collecte": "horodatage"}),
    ("meteo", "postes", {"premiere_heure": "aaaammjjhh", "derniere_heure": "aaaammjjhh"}),
    ("georisques", "catnat", {"date_debut": "date", "date_fin": "date",
                              "date_publication": "date", "date_collecte": "horodatage"}),
    ("georisques", "zonages", {"date_reference": "date"}),
    ("communes", "communes", {}),
]

# Unité attendue pour chaque indicateur, et plage de valeurs plausibles.
# Une valeur hors plage n'est pas supprimée : elle est signalée.
UNITES = {
    # hauteur à l'échelle de la station : peut être négative ; au-delà de 20 m
    # ce sont des altitudes d'ouvrages (voir notebook 01)
    "hauteur_eau_m": {"unite": "m", "min": -10, "max": 20},
    # débit : jamais négatif ; la plus forte crue connue de l'Aude dépasse
    # à peine 3 000 m3/s, 10 000 laisse une marge large
    "debit_m3s": {"unite": "m3/s", "min": 0, "max": 10_000},
    # pluie en 1 heure : le record français est d'environ 250 mm/h
    "pluie_mm": {"unite": "mm", "min": 0, "max": 250},
}


def dernier_fichier(dossier, nom):
    """Chemin du fichier brut le plus récent (les noms contiennent la date)."""
    fichiers = sorted((BRUT / dossier).glob(f"{nom}_*.csv*"))
    if not fichiers:
        raise FileNotFoundError(f"Aucun fichier {nom}_* dans data/brut/{dossier}/")
    return fichiers[-1]


# ---------- Étape 1 : un même format de date ----------

def convertir_dates(df, colonnes):
    """Met chaque colonne de date au format choisi ; renvoie le nombre d'échecs.

    Une date illisible devient vide (NaT) au lieu de faire planter le script :
    on compte ces échecs pour les afficher dans le bilan (on attend 0).
    """
    echecs = {}
    for colonne, nature in colonnes.items():
        texte = df[colonne]
        deja_vide = texte.isna().sum()
        if nature == "aaaammjjhh":
            dates = pd.to_datetime(texte, format="%Y%m%d%H", utc=True, errors="coerce")
        else:
            # format="ISO8601" accepte « 2026-10-03 », « 2026-10-03T15:10:00Z »,
            # « 2026-10-03 15:10:00+00:00 »... et utc=True ramène tout en UTC
            dates = pd.to_datetime(texte, format="ISO8601", utc=True, errors="coerce")
        echecs[colonne] = int(dates.isna().sum() - deja_vide)
        format_sortie = FORMAT_DATE if nature == "date" else FORMAT_HORODATAGE
        df[colonne] = dates.dt.strftime(format_sortie)
    return echecs


# ---------- Étape 2 : unités harmonisées ----------

def verifier_unites(df):
    """Vérifie l'unité de chaque mesure et signale les valeurs hors plage.

    Les collecteurs ont déjà converti les unités (Hub'Eau : mm -> m et
    l/s -> m3/s ; Météo-France : déjà en mm). Ici on contrôle que c'est bien
    le cas, et on ajoute une colonne « alerte_unite » (vide si tout va bien).
    """
    df["valeur"] = pd.to_numeric(df["valeur"], errors="coerce")
    df["alerte_unite"] = ""
    for indicateur, regle in UNITES.items():
        lignes = df["indicateur"] == indicateur
        if not lignes.any():
            continue
        # 1. l'unité écrite doit être celle attendue (on la corrige au besoin)
        mauvaise_unite = lignes & (df["unite"] != regle["unite"])
        if mauvaise_unite.any():
            raise ValueError(f"{indicateur} : {mauvaise_unite.sum()} lignes avec une unité "
                             f"inattendue ({df.loc[mauvaise_unite, 'unite'].unique()})")
        # 2. la valeur doit rester dans une plage plausible
        hors_plage = lignes & ((df["valeur"] < regle["min"]) | (df["valeur"] > regle["max"]))
        df.loc[hors_plage, "alerte_unite"] = f"hors plage [{regle['min']} ; {regle['max']}] {regle['unite']}"
    inconnus = set(df["indicateur"]) - set(UNITES)
    if inconnus:
        raise ValueError(f"Indicateurs sans règle d'unité : {inconnus}")
    return df


def bilan_unites(df):
    """Petit tableau min / max / nb d'alertes par indicateur."""
    return (df.groupby(["indicateur", "unite"])
            .agg(lignes=("valeur", "size"), mini=("valeur", "min"), maxi=("valeur", "max"),
                 alertes=("alerte_unite", lambda a: (a != "").sum()))
            .reset_index())


def main():
    for dossier, nom, colonnes_dates in FICHIERS:
        source = dernier_fichier(dossier, nom)
        # On lit tout en texte : les codes (INSEE, stations) gardent leurs zéros
        df = pd.read_csv(source, dtype=str, keep_default_na=True)
        lignes_avant = len(df)

        echecs = convertir_dates(df, colonnes_dates)
        if nom == "mesures":
            df = verifier_unites(df)

        compresse = nom == "mesures"
        cible = PROPRE / dossier / f"{nom}.csv{'.gz' if compresse else ''}"
        cible.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(cible, index=False)

        # Bilan du fichier : même nombre de lignes, aucune date illisible
        assert len(df) == lignes_avant, "le nombre de lignes a changé !"
        print(f"{dossier}/{nom} : {source.name} -> data/propre/{dossier}/{cible.name}")
        print(f"  lignes : {lignes_avant:,} avant, {len(df):,} après")
        if echecs:
            print(f"  dates illisibles : {echecs}")
        if nom == "mesures":
            print(bilan_unites(df).to_string(index=False))
        print()


if __name__ == "__main__":
    main()
