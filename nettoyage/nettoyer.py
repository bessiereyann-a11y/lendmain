"""Nettoyage des données brutes (data/brut/) vers data/propre/.

Le nettoyage se fait en 5 étapes :
  1. un même format de date partout ;
  2. des unités harmonisées et vérifiées (m, m3/s, mm) ;
  3. doublons, stations muettes et stations « plans d'eau / ouvrages » ;
  4. rattachement de chaque point de mesure (et donc de chaque mesure)
     à une commune INSEE existante ;
  5. écriture des fichiers propres finaux dans data/propre/.
Le chargement dans la base DuckDB se fait ensuite avec nettoyage/charger_duckdb.py.

Règle d'or : on ne modifie JAMAIS data/brut/. On lit le fichier le plus récent
de chaque type et on écrit une version nettoyée dans data/propre/<source>/.
Étapes 1 et 2 : on ne supprime rien, on signale seulement les valeurs
suspectes (colonne « alerte_unite »).
Étape 3 : on retire uniquement les vrais doublons ; les mesures des plans
d'eau sont déplacées dans un fichier à part, pas supprimées.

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
    ("hubeau", "mesures_journalieres", {"date_mesure": "horodatage", "date_collecte": "horodatage"}),
    ("hubeau", "stations", {"date_ouverture_station": "date"}),
    ("meteo", "mesures", {"date_mesure": "horodatage", "date_collecte": "horodatage"}),
    ("meteo", "postes", {"premiere_heure": "aaaammjjhh", "derniere_heure": "aaaammjjhh"}),
    ("georisques", "catnat", {"date_debut": "date", "date_fin": "date",
                              "date_publication": "date", "date_collecte": "horodatage"}),
    ("georisques", "zonages", {"date_reference": "date"}),
    ("communes", "communes", {}),
    # prévisions de pluie archivées (facultatif : seulement si collecte/open_meteo.py a tourné)
    ("open_meteo", "mesures", {"date_mesure": "horodatage", "date_collecte": "horodatage"}),
    ("open_meteo", "points", {}),
]

# Fichiers dont l'absence n'est pas une erreur (collectes optionnelles)
FACULTATIFS = {("hubeau", "mesures_journalieres"), ("open_meteo", "mesures"), ("open_meteo", "points")}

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
    # historique journalier Hub'Eau : mêmes plages que les valeurs instantanées
    "debit_moyen_journalier_m3s": {"unite": "m3/s", "min": 0, "max": 10_000},
    "debit_max_journalier_m3s": {"unite": "m3/s", "min": 0, "max": 10_000},
    "hauteur_max_journaliere_m": {"unite": "m", "min": -10, "max": 20},
    # pluie prévue par ARPEGE 1, 2 ou 3 jours à l'avance (mm en 1 heure)
    "pluie_prevue_j1_mm": {"unite": "mm", "min": 0, "max": 250},
    "pluie_prevue_j2_mm": {"unite": "mm", "min": 0, "max": 250},
    "pluie_prevue_j3_mm": {"unite": "mm", "min": 0, "max": 250},
}


def dernier_fichier(dossier, nom):
    """Chemin du fichier brut le plus récent (les noms contiennent la date)."""
    # « _[0-9]* » : le nom doit être suivi directement de la date, pour que
    # « mesures » ne récupère pas aussi « mesures_journalieres »
    fichiers = sorted((BRUT / dossier).glob(f"{nom}_[0-9]*.csv*"))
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


# ---------- Étape 3 : doublons et stations à part ----------

# Une station dont le nom contient l'un de ces mots est un ouvrage de
# régulation ou un plan d'eau : elle transmet une altitude (en m NGF), pas une
# hauteur de rivière (voir notebook 01). Le nom est plus fiable qu'un seuil
# chiffré : une de ces stations est à environ 14 m, sous le seuil de 20 m.
MOTS_PLAN_EAU = ["ouvrage", "ouv-", "plan d'eau"]
# Même principe pour les sources et les réseaux souterrains (karst, grottes) :
# leurs niveaux sont ceux d'une nappe ou d'une source, pas d'une rivière
# (ex. la source de l'Avy à Grabels est autour de -57 m).
MOTS_SOURCE_KARST = ["karst", "grotte", "source"]

# Types de stations mises à part, avec le suffixe du fichier qui reçoit leurs mesures
TYPES_A_PART = {"plan_eau_ouvrage": "plans_eau", "source_karst": "sources"}

# Clé qui identifie une ligne de façon unique, pour chaque type de fichier
CLES = {
    "mesures": ["code_point", "indicateur", "date_mesure"],
    "mesures_journalieres": ["code_point", "indicateur", "date_mesure"],
    "stations": ["code_station"],
    "postes": ["code_poste"],
    "points": ["code_point"],
    # un arrêté peut couvrir plusieurs périodes ou plusieurs périls pour une
    # même commune : la clé inclut donc les dates et le libellé
    "catnat": ["identifiant", "code_insee", "description", "date_debut", "date_fin"],
    "zonages": ["code_insee", "type_document", "identifiant"],
    "communes": ["code_insee"],
}


def retirer_doublons(df, nom):
    """Retire les doublons sur la clé du fichier ; renvoie (df, nb retirés, nb conflits).

    Doublon exact : même clé, mêmes valeurs -> on garde une seule ligne.
    Conflit : même clé mais des valeurs différentes (ex. deux débits pour la
    même station à la même heure) -> on garde la première et on les compte.
    """
    cle = CLES[nom]
    # lignes identiques sur toutes les colonnes (hors date de collecte)
    colonnes_comparees = [c for c in df.columns if c != "date_collecte"]
    exacts = df.duplicated(subset=colonnes_comparees)
    df = df[~exacts]
    conflits = df.duplicated(subset=cle)
    df = df[~conflits]
    return df, int(exacts.sum()), int(conflits.sum())


def type_de_station(libelle):
    """Type d'une station d'après son nom : plan d'eau, source/karst ou rivière."""
    texte = str(libelle).lower()
    if any(mot in texte for mot in MOTS_PLAN_EAU):
        return "plan_eau_ouvrage"
    if any(mot in texte for mot in MOTS_SOURCE_KARST):
        return "source_karst"
    return "riviere"


def classer_stations(donnees):
    """Stations Hub'Eau : type de point, présence de mesures, mesures séparées.

    - type_point : « riviere », « plan_eau_ouvrage » ou « source_karst » ;
    - a_des_mesures : la station a-t-elle envoyé au moins une mesure ?
      Les stations muettes sont gardées (elles peuvent se réveiller lors
      d'une prochaine collecte) mais signalées.
    - les mesures des plans d'eau et des sources partent dans des fichiers
      à part (ex. hubeau/mesures_plans_eau, hubeau/mesures_journalieres_sources).
    """
    stations = donnees[("hubeau", "stations")]
    mesures = donnees[("hubeau", "mesures")]  # temps réel : dit si la station émet encore
    stations["type_point"] = stations["libelle_station"].map(type_de_station)
    stations["a_des_mesures"] = stations["code_station"].isin(set(mesures["code_point"]))

    for nom in ["mesures", "mesures_journalieres"]:
        if ("hubeau", nom) not in donnees:
            continue
        for type_point, suffixe in TYPES_A_PART.items():
            df = donnees[("hubeau", nom)]
            codes = set(stations.loc[stations["type_point"] == type_point, "code_station"])
            a_part = df["code_point"].isin(codes)
            donnees[("hubeau", f"{nom}_{suffixe}")] = df[a_part]
            donnees[("hubeau", nom)] = df[~a_part]

    # Même indicateur de présence de mesures pour les postes météo
    postes = donnees[("meteo", "postes")]
    postes["a_des_mesures"] = postes["code_poste"].isin(set(donnees[("meteo", "mesures")]["code_point"]))
    return stations


# ---------- Étape 4 : rattachement aux communes INSEE ----------

def commune_par_coordonnees(latitude, longitude):
    """Code INSEE de la commune qui contient un point GPS (geo.api.gouv.fr)."""
    import requests

    reponse = requests.get("https://geo.api.gouv.fr/communes",
                           params={"lat": latitude, "lon": longitude, "fields": "code"}, timeout=30)
    reponse.raise_for_status()
    resultat = reponse.json()
    return resultat[0]["code"] if resultat else None


def rattacher_communes(donnees):
    """Donne à chaque point de mesure un code INSEE présent dans le fichier communes.

    1. on garde le code fourni par la source s'il existe dans nos communes ;
    2. sinon (code absent, ancienne commune fusionnée...), on cherche la commune
       à partir des coordonnées GPS du point ;
    3. les mesures reprennent ensuite le code de leur point, pour être cohérentes.
    Renvoie la liste des points restés hors de nos communes (on attend aucun).
    """
    codes_valides = set(donnees[("communes", "communes")]["code_insee"])
    hors_zone = []
    for dossier, nom, col_code, col_insee, col_lat, col_lon in [
        ("hubeau", "stations", "code_station", "code_commune_station", "latitude_station", "longitude_station"),
        ("meteo", "postes", "code_poste", "code_insee", "latitude", "longitude"),
        ("open_meteo", "points", "code_point", "code_insee", "latitude", "longitude"),
    ]:
        if (dossier, nom) not in donnees:
            continue
        points = donnees[(dossier, nom)]
        a_corriger = ~points[col_insee].isin(codes_valides)
        for i in points.index[a_corriger]:
            nouveau = commune_par_coordonnees(points.at[i, col_lat], points.at[i, col_lon])
            print(f"  {dossier} {points.at[i, col_code]} : code {points.at[i, col_insee]} "
                  f"inconnu -> {nouveau} d'après les coordonnées")
            points.at[i, col_insee] = nouveau
            if nouveau not in codes_valides:
                hors_zone.append((dossier, points.at[i, col_code], nouveau))
        print(f"  {dossier}/{nom} : {len(points)} points, {int(a_corriger.sum())} corrigés")

        # Les mesures reprennent le code INSEE de leur point
        correspondance = points.set_index(col_code)[col_insee]
        for cle in [k for k in donnees if k[0] == dossier and k[1].startswith("mesures")]:
            mesures = donnees[cle]
            avant = mesures["code_insee"].copy()
            mesures["code_insee"] = mesures["code_point"].map(correspondance)
            sans_point = mesures["code_insee"].isna().sum()
            changes = (mesures["code_insee"] != avant).sum()
            print(f"  {cle[0]}/{cle[1]} : {changes} codes INSEE modifiés, "
                  f"{sans_point} mesures sans point connu")

    # Les arrêtés et les zonages doivent aussi viser une commune connue
    for cle in [("georisques", "catnat"), ("georisques", "zonages")]:
        inconnues = (~donnees[cle]["code_insee"].isin(codes_valides)).sum()
        print(f"  {cle[0]}/{cle[1]} : {inconnues} lignes avec une commune inconnue")
    return hors_zone


def main():
    donnees = {}

    print("=== Étapes 1 et 2 : dates et unités ===")
    for dossier, nom, colonnes_dates in FICHIERS:
        try:
            source = dernier_fichier(dossier, nom)
        except FileNotFoundError:
            if (dossier, nom) in FACULTATIFS:
                print(f"{dossier}/{nom} : pas encore collecté, ignoré")
                continue
            raise
        # On lit tout en texte : les codes (INSEE, stations) gardent leurs zéros
        df = pd.read_csv(source, dtype=str, keep_default_na=True)
        echecs = convertir_dates(df, colonnes_dates)
        if nom.startswith("mesures"):
            df = verifier_unites(df)
        donnees[(dossier, nom)] = df
        print(f"{dossier}/{nom} ({source.name}) : {len(df):,} lignes, "
              f"dates illisibles : {sum(echecs.values())}")
        if nom.startswith("mesures"):
            print(bilan_unites(df).to_string(index=False))

    print("\n=== Étape 3 : doublons ===")
    lignes_avant = {cle: len(df) for cle, df in donnees.items()}
    for (dossier, nom), df in list(donnees.items()):
        df, exacts, conflits = retirer_doublons(df, nom)
        donnees[(dossier, nom)] = df
        print(f"{dossier}/{nom} : {exacts} doublons exacts retirés, {conflits} conflits")

    print("\n=== Étape 3 : stations muettes, plans d'eau et sources ===")
    stations = classer_stations(donnees)
    print(stations.groupby(["type_point", "a_des_mesures"]).size().to_string())
    for nom in ["mesures", "mesures_journalieres"]:
        if ("hubeau", nom) not in donnees:
            continue
        for suffixe in TYPES_A_PART.values():
            deplacees = len(donnees[("hubeau", f"{nom}_{suffixe}")])
            print(f"  hubeau/{nom} : {deplacees:,} mesures déplacées vers {nom}_{suffixe}")
        alertes = donnees[("hubeau", nom)]["alerte_unite"].ne("").sum()
        print(f"  hubeau/{nom} : {alertes:,} alertes d'unité restantes dans les mesures de rivière")

    print("\n=== Étape 4 : rattachement aux communes INSEE ===")
    hors_zone = rattacher_communes(donnees)
    print(f"Points hors des {len(donnees[('communes', 'communes')])} communes du projet : "
          f"{hors_zone if hors_zone else 'aucun'}")

    print("\n=== Étape 5 : écriture dans data/propre/ ===")
    for (dossier, nom), df in donnees.items():
        compresse = nom.startswith("mesures")
        cible = PROPRE / dossier / f"{nom}.csv{'.gz' if compresse else ''}"
        cible.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(cible, index=False)
        avant = lignes_avant.get((dossier, nom))
        detail = f"{avant:,} -> {len(df):,} lignes" if avant is not None else f"{len(df):,} lignes (nouveau)"
        print(f"  {dossier}/{cible.name} : {detail}")

    # Contrôle : aucune mesure Hub'Eau perdue (rivière + plans d'eau + sources)
    for nom in ["mesures", "mesures_journalieres"]:
        if ("hubeau", nom) in donnees:
            total = len(donnees[("hubeau", nom)]) + sum(
                len(donnees[("hubeau", f"{nom}_{suffixe}")]) for suffixe in TYPES_A_PART.values())
            assert total <= lignes_avant[("hubeau", nom)], "plus de mesures qu'au départ !"
    print("\nFichiers propres prêts. Étape suivante : .venv/bin/python nettoyage/charger_duckdb.py")


if __name__ == "__main__":
    main()
