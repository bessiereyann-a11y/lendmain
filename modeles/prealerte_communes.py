"""Préparation des données de la pré-alerte J+1 à J+3 par commune (Aude).

Question posée au modèle, pour chaque commune et chaque jour J :
    « Un épisode d'inondation reconnu catastrophe naturelle (arrêté CatNat)
      va-t-il commencer dans cette commune dans les 3 prochains jours ? »

Pourquoi les arrêtés CatNat ? La plupart des communes n'ont pas de station
de rivière : on n'a pas de débit à prévoir. Les arrêtés donnent, commune par
commune, les dates des inondations reconnues : c'est la seule « vérité »
disponible partout. Elle est imparfaite (voir les limites dans le notebook 06).

Règle d'or contre la triche (comme crue_j3.py) : les indices du jour J ne
contiennent que ce qui est connu le soir de J, plus la pluie des 3 jours
suivants, qui sera soit la pluie tombée (apprentissage, « prévision parfaite »),
soit la pluie PRÉVUE par ARPEGE (test honnête).

Ce module est utilisé par notebooks/06_prealerte_communes_aude.ipynb (Aude seule)
et notebooks/07_prealerte_communes_aude_herault.ipynb (Aude + Hérault).
"""

from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "lendmain.duckdb"

# Départements étudiés par défaut (11 = Aude). Le notebook 07 passe ("11", "34").
DEPARTEMENTS = ("11",)
HORIZON_JOURS = 3
DEBUT_DONNEES = "2015-01-01"  # début de l'historique de pluie collecté

# Pluviomètres de l'Aude qui mesurent sans interruption depuis 2015.
# Les postes plus récents (Limoux, Fitou, Lagrasse...) sont écartés : le modèle
# doit voir les mêmes pluviomètres pendant l'apprentissage et pendant le test.
# Saint-Benoit est aussi écarté : il s'arrête en 2022.
PLUVIO_COMMUNES = [
    "11004001",  # Alaigne
    "11016003",  # Arquettes-en-Val
    "11028001",  # Belcaire
    "11069001",  # Carcassonne
    "11076001",  # Castelnaudary
    "11081003",  # Caunes-Minervois
    "11124003",  # Durban-Corbières
    "11136001",  # Fanjeaux
    "11168001",  # Granès
    "11181002",  # Labécède-Lauragais
    "11202001",  # Leucate
    "11203004",  # Lézignan-Corbières
    "11221004",  # Les Martys
    "11260002",  # Mouthoumet
    "11262005",  # Narbonne
    "11412001",  # Villardebelle
    # Hérault (34), mêmes règles. Écartés : Octon (s'arrête en 2018),
    # Marsillargues (s'arrête en janvier 2026) et les postes ouverts après 2015.
    "34028003",  # Bédarieux
    "34032002",  # Béziers-Courtade
    "34055003",  # Castanet-le-Haut
    "34064003",  # Le Caylar
    "34107006",  # Murat-sur-Vèbre
    "34150001",  # Marseillan
    "34154001",  # Montpellier-Aéroport
    "34178001",  # Murviel-lès-Béziers
    "34205001",  # Les Plans
    "34209002",  # Béziers-Vias
    "34217001",  # Prades-le-Lez
    "34237001",  # Roujan
    "34239002",  # Saint-André-de-Sangonis
    "34269001",  # Saint-Jean-de-Minervois
    "34274001",  # Saint-Martin-de-Londres
    "34301002",  # Sète
    "34306001",  # Soumont
    "34311001",  # Pézenas
    "34317001",  # La Vacquerie
    "34337001",  # Villeneuve-lès-Maguelone
]

# Nombre de pluviomètres voisins regardés pour chaque commune
NB_VOISINS = 3

# Types d'arrêtés gardés : ceux causés par la pluie.
# Écartés : « Remontée de nappe » (lente, plusieurs semaines) et « Chocs
# mécaniques liés à l'action des vagues » (tempête marine, pas la pluie).
TYPES_GARDES = ("Inondations et/ou Coulées de Boue", "Coulée de Boue")


def distance_km(lat1, lon1, lat2, lon2):
    """Distance à vol d'oiseau entre deux points (formule de haversine), en km."""
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = (np.sin((lat2 - lat1) / 2) ** 2
         + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2)
    return 6371 * 2 * np.arcsin(np.sqrt(a))


def liste_sql(departements):
    """("11", "34") -> "'11', '34'" pour l'insérer dans une requête SQL."""
    return ", ".join(f"'{d}'" for d in departements)


def lire_communes(con, departements=DEPARTEMENTS):
    """Communes des départements choisis, avec ce qu'on sait d'elles AVANT 2015 (pas de triche).

    - nb_arretes_avant_2015 : inondations reconnues entre 1982 et 2014,
      un bon résumé de la « sensibilité » de la commune ;
    - a_azi, a_ppr : la commune a un atlas des zones inondables / un plan de
      prévention (ce sont des documents récents, mais qui décrivent le terrain,
      qui ne change pas : on accepte de les utiliser).
    """
    types = ", ".join(f"'{t}'" for t in TYPES_GARDES)
    return con.sql(f"""
        SELECT c.code_insee, c.nom, c.population, c.latitude, c.longitude,
               coalesce(h.nb, 0) AS nb_arretes_avant_2015,
               v.a_azi::INT AS a_azi, v.a_ppr_inondation::INT AS a_ppr
        FROM communes c
        LEFT JOIN (SELECT code_insee, count(*) AS nb FROM evenements
                   WHERE code_risque = 'inondation' AND description IN ({types})
                     AND date_debut < DATE '{DEBUT_DONNEES}'
                   GROUP BY 1) h USING (code_insee)
        LEFT JOIN v_communes_risque v USING (code_insee)
        WHERE c.departement IN ({liste_sql(departements)})
        ORDER BY c.code_insee
    """).df()


def lire_pluviometres(con, departements=DEPARTEMENTS):
    """Coordonnées des pluviomètres retenus dans les départements choisis.

    Le numéro d'un poste commence par le code du département (11069001 -> Aude).
    """
    codes = ", ".join(f"'{c}'" for c in PLUVIO_COMMUNES if c[:2] in departements)
    return con.sql(f"""
        SELECT code_point, nom, latitude, longitude FROM points_mesure
        WHERE code_point IN ({codes}) AND source = 'meteo'
    """).df()


def voisins(communes, pluvios, n=NB_VOISINS):
    """Pour chaque commune, les n pluviomètres les plus proches (du plus proche au plus loin).

    Renvoie un tableau : code_insee, rang (1 = le plus proche), code_point, distance_km.
    """
    lignes = []
    for _, c in communes.iterrows():
        d = distance_km(c["latitude"], c["longitude"], pluvios["latitude"], pluvios["longitude"])
        ordre = np.argsort(d.values)[:n]
        for rang, i in enumerate(ordre, start=1):
            lignes.append({"code_insee": c["code_insee"], "rang": rang,
                           "code_point": pluvios["code_point"].iloc[i],
                           "distance_km": round(float(d.iloc[i]), 1)})
    return pd.DataFrame(lignes)


def lire_pluie_observee(con):
    """Pluie journalière observée (somme des 24 h en UTC) : une colonne par pluviomètre."""
    codes = ", ".join(f"'{c}'" for c in PLUVIO_COMMUNES)
    df = con.sql(f"""
        SELECT code_point, date_mesure::DATE AS jour, sum(valeur) AS pluie
        FROM mesures
        WHERE indicateur = 'pluie_mm' AND code_point IN ({codes})
        GROUP BY ALL
    """).df()
    tableau = df.pivot_table(index="jour", columns="code_point", values="pluie")
    tableau.index = pd.to_datetime(tableau.index)
    jours = pd.date_range(tableau.index.min(), tableau.index.max(), freq="D")
    return tableau.reindex(jours)  # un jour manquant devient une ligne vide


def lire_pluie_prevue(con):
    """Pluie journalière PRÉVUE par ARPEGE (Open-Meteo), par pluviomètre et par échéance.

    Renvoie un dictionnaire {1: tableau, 2: tableau, 3: tableau} : le tableau k
    contient, pour chaque jour, la pluie prévue environ k jours avant
    (une colonne par pluviomètre).
    """
    codes = ", ".join(f"'{c}'" for c in PLUVIO_COMMUNES)
    df = con.sql(f"""
        SELECT code_point, indicateur, date_mesure::DATE AS jour, sum(valeur) AS pluie
        FROM mesures
        WHERE source = 'open_meteo' AND code_point IN ({codes})
        GROUP BY ALL
    """).df()
    df["echeance"] = df["indicateur"].str.extract(r"_j(\d)_")[0].astype(int)
    prevue = {}
    for k in range(1, HORIZON_JOURS + 1):
        t = df[df["echeance"] == k].pivot_table(index="jour", columns="code_point", values="pluie")
        t.index = pd.to_datetime(t.index)
        prevue[k] = t
    return prevue


def pluie_future_observee(obs):
    """« Prévision parfaite » : la pluie réellement tombée en J+1, J+2, J+3."""
    return {k: obs.shift(-k) for k in range(1, HORIZON_JOURS + 1)}


def pluie_future_prevue(prevue, jours):
    """Ce qu'ARPEGE annonçait le jour J pour J+1, J+2 et J+3.

    La pluie du jour J+k prévue environ k jours avant : c'est le tableau k,
    décalé de k jours pour être rangé sur la ligne du jour J.
    """
    return {k: prevue[k].reindex(jours.union(prevue[k].index)).shift(-k).reindex(jours)
            for k in range(1, HORIZON_JOURS + 1)}


def lire_cible(con, departements=DEPARTEMENTS):
    """Jours de DÉBUT d'inondation reconnue, par commune : (code_insee, jour)."""
    types = ", ".join(f"'{t}'" for t in TYPES_GARDES)
    df = con.sql(f"""
        SELECT DISTINCT code_insee, date_debut AS jour FROM evenements
        WHERE code_risque = 'inondation' AND description IN ({types})
          AND left(code_insee, 2) IN ({liste_sql(departements)}) AND date_debut >= DATE '{DEBUT_DONNEES}'
    """).df()
    df["jour"] = pd.to_datetime(df["jour"])
    return df


def construire_jeu(future, obs, communes, vois, debuts):
    """Tableau final : une ligne par commune et par jour J.

    future : dictionnaire {k: pluie du jour J+k, une colonne par pluviomètre},
             soit observée (apprentissage), soit prévue (test).
    Indices calculés pour chaque commune à partir de ses 3 pluviomètres voisins :
      - pluie passée : cumuls 1, 3 et 7 jours (jusqu'à J inclus), au plus proche
        et au maximum des 3 voisins (un orage peut tomber à côté du pluviomètre) ;
      - pluie à venir : cumul J+1..J+3 et pire jour, au plus proche et au max des voisins ;
      - la commune : historique d'arrêtés avant 2015, AZI, PPR, position ;
      - la saison.
    Cible crue_3j = 1 si un épisode reconnu commence en J+1, J+2 ou J+3.
    """
    jours = obs.index
    # Cumuls par pluviomètre (une colonne par pluviomètre, une ligne par jour)
    passe = {n: obs.rolling(n, min_periods=1).sum() for n in [1, 3, 7]}
    futur_3j = sum(future[k] for k in range(1, HORIZON_JOURS + 1))  # vide si un jour manque
    futur_max = pd.concat([future[k] for k in range(1, HORIZON_JOURS + 1)]).groupby(level=0).max()
    futur_max = futur_max.reindex(jours).where(futur_3j.notna())

    morceaux = []
    for code_insee, v in vois.groupby("code_insee"):
        proche = v.sort_values("rang")["code_point"].iloc[0]
        tous = list(v["code_point"])
        m = pd.DataFrame(index=jours)
        for n, t in passe.items():
            m[f"pluie_{n}j_proche"] = t[proche]
            m[f"pluie_{n}j_max_voisins"] = t[tous].max(axis=1)
        m["pluie_future_3j_proche"] = futur_3j[proche]
        m["pluie_future_3j_max_voisins"] = futur_3j[tous].max(axis=1, skipna=False)
        m["pluie_future_pire_jour_max_voisins"] = futur_max[tous].max(axis=1, skipna=False)
        m["distance_pluvio_km"] = v["distance_km"].min()
        m["code_insee"] = code_insee
        morceaux.append(m)
    jeu = pd.concat(morceaux).rename_axis("jour").reset_index()

    # Ce qu'on sait de la commune (ne change pas d'un jour à l'autre)
    statiques = communes[["code_insee", "nb_arretes_avant_2015", "a_azi", "a_ppr",
                          "latitude", "longitude"]]
    jeu = jeu.merge(statiques, on="code_insee", how="left")

    # Saison : sin/cos du jour de l'année, pour que décembre et janvier soient voisins
    jour_an = jeu["jour"].dt.dayofyear
    jeu["saison_sin"] = np.sin(2 * np.pi * jour_an / 365.25)
    jeu["saison_cos"] = np.cos(2 * np.pi * jour_an / 365.25)

    # Cible : un début d'épisode reconnu dans les 3 jours suivants ?
    cles = set(zip(debuts["code_insee"], debuts["jour"]))
    cible = np.zeros(len(jeu), dtype=int)
    for k in range(1, HORIZON_JOURS + 1):
        futur = jeu["jour"] + pd.Timedelta(days=k)
        cible |= np.array([(c, j) in cles for c, j in zip(jeu["code_insee"], futur)])
    jeu["crue_3j"] = cible
    return jeu


INDICES = [
    "pluie_1j_proche", "pluie_1j_max_voisins", "pluie_3j_proche", "pluie_3j_max_voisins",
    "pluie_7j_proche", "pluie_7j_max_voisins",
    "pluie_future_3j_proche", "pluie_future_3j_max_voisins", "pluie_future_pire_jour_max_voisins",
    "distance_pluvio_km", "nb_arretes_avant_2015", "a_azi", "a_ppr",
    "latitude", "longitude", "saison_sin", "saison_cos",
]


def tout_charger(departements=DEPARTEMENTS, chemin_base=BASE):
    """Lit tout ce qu'il faut depuis DuckDB, en une fois.

    Renvoie un dictionnaire : communes, pluviomètres, voisins, pluie observée,
    pluie prévue (ARPEGE) et débuts d'épisodes reconnus.
    """
    con = duckdb.connect(str(chemin_base), read_only=True)
    communes = lire_communes(con, departements)
    pluvios = lire_pluviometres(con, departements)
    donnees = {
        "communes": communes,
        "pluvios": pluvios,
        "voisins": voisins(communes, pluvios),
        "obs": lire_pluie_observee(con),
        "prevue": lire_pluie_prevue(con),
        "debuts": lire_cible(con, departements),
    }
    con.close()
    return donnees


def evaluer(jeu, alerte, debuts, cle="code_insee"):
    """Bilan d'une série d'alertes (0/1, une par ligne de jeu), compté comme un humain le ferait.

    - épisodes vus : pour chaque inondation reconnue (une commune, un jour de
      début) de la période, y a-t-il eu une alerte pour CETTE commune 1 à 3
      jours avant ?
    - fausses alertes : jours d'alerte sans inondation reconnue dans les 3 jours,
      ramenés à « par commune et par an » (plus parlant qu'un pourcentage).
    cle : "code_insee" pour des alertes par commune, "zone" pour des alertes par zone
    (jeu et debuts doivent alors avoir une colonne zone).
    """
    alerte = pd.Series(np.asarray(alerte), index=jeu.index)
    alertes = set(zip(jeu.loc[alerte == 1, cle], jeu.loc[alerte == 1, "jour"]))
    periode = debuts[(debuts["jour"] > jeu["jour"].min())
                     & (debuts["jour"] <= jeu["jour"].max() + pd.Timedelta(days=HORIZON_JOURS))]
    vus = [any((c, j - pd.Timedelta(days=k)) in alertes for k in range(1, HORIZON_JOURS + 1))
           for c, j in zip(periode[cle], periode["jour"])]
    nb_fausses = int(((alerte == 1) & (jeu["crue_3j"] == 0)).sum())
    nb_annees = jeu["jour"].nunique() / 365.25
    return {
        "épisodes (commune, jour)": len(periode),
        "vus 1 à 3 j avant": int(sum(vus)),
        "rappel": round(sum(vus) / len(periode), 2) if len(periode) else np.nan,
        "fausses alertes": nb_fausses,
        f"fausses alertes / {'commune' if cle == 'code_insee' else cle} / an":
            round(nb_fausses / jeu[cle].nunique() / nb_annees, 2),
    }


def episodes_vus(jeu, alerte, debuts, cle="code_insee"):
    """Détail épisode par épisode (commune, jour de début) : vu ou manqué."""
    alerte = pd.Series(np.asarray(alerte), index=jeu.index)
    alertes = set(zip(jeu.loc[alerte == 1, cle], jeu.loc[alerte == 1, "jour"]))
    periode = debuts[(debuts["jour"] > jeu["jour"].min())
                     & (debuts["jour"] <= jeu["jour"].max() + pd.Timedelta(days=HORIZON_JOURS))].copy()
    periode["vu"] = [any((c, j - pd.Timedelta(days=k)) in alertes for k in range(1, HORIZON_JOURS + 1))
                     for c, j in zip(periode[cle], periode["jour"])]
    return periode.sort_values(["jour", cle])


# --- Pré-vigilance par zone (notebook 08) ---------------------------------

def definir_zones(communes, nb_zones=10):
    """Regroupe les communes en zones de communes voisines (méthode des k-moyennes).

    L'algorithme place nb_zones « centres » sur la carte, puis rattache chaque
    commune au centre le plus proche, en ajustant les centres jusqu'à ce que
    les groupes soient stables. random_state fixe : mêmes zones à chaque lancement.
    Renvoie une Series code_insee -> numéro de zone (1 à nb_zones, d'ouest en est).
    """
    from sklearn.cluster import KMeans
    # Une latitude vaut ~111 km, une longitude ~81 km à cette latitude :
    # on corrige pour que les distances soient à peu près en km.
    xy = np.column_stack([communes["longitude"] * 81, communes["latitude"] * 111])
    km = KMeans(n_clusters=nb_zones, n_init=10, random_state=0).fit(xy)
    # Numéroter les zones d'ouest en est, pour qu'elles soient faciles à lire
    ordre = np.argsort(np.argsort(km.cluster_centers_[:, 0])) + 1
    return pd.Series(ordre[km.labels_], index=communes["code_insee"].values, name="zone")


# Indices d'une zone : le pire de ses communes (pluie la plus forte), la moyenne
# pour l'historique, et la saison.
INDICES_ZONE = [
    "pluie_1j_max", "pluie_3j_max", "pluie_7j_max",
    "pluie_future_3j_max", "pluie_future_3j_moy", "pluie_future_pire_jour_max",
    "nb_arretes_avant_2015_moy", "saison_sin", "saison_cos",
]


def jeu_par_zone(jeu, zones):
    """Passe du tableau commune × jour au tableau zone × jour.

    Cible : 1 si au moins une commune de la zone a une inondation reconnue
    qui commence en J+1, J+2 ou J+3.
    """
    j = jeu.assign(zone=jeu["code_insee"].map(zones))
    agg = j.groupby(["zone", "jour"]).agg(
        pluie_1j_max=("pluie_1j_max_voisins", "max"),
        pluie_3j_max=("pluie_3j_max_voisins", "max"),
        pluie_7j_max=("pluie_7j_max_voisins", "max"),
        pluie_future_3j_max=("pluie_future_3j_max_voisins", lambda x: x.max(skipna=False)),
        pluie_future_3j_moy=("pluie_future_3j_proche", "mean"),
        pluie_future_pire_jour_max=("pluie_future_pire_jour_max_voisins", lambda x: x.max(skipna=False)),
        nb_arretes_avant_2015_moy=("nb_arretes_avant_2015", "mean"),
        saison_sin=("saison_sin", "first"),
        saison_cos=("saison_cos", "first"),
        crue_3j=("crue_3j", "max"),
    )
    return agg.reset_index()


def episodes_par_zone(debuts, zones):
    """Épisodes à l'échelle des zones : un par zone et par jour de début,
    avec le nombre de communes reconnues inondées (colonne n)."""
    dz = debuts.assign(zone=debuts["code_insee"].map(zones))
    return dz.groupby(["zone", "jour"]).size().rename("n").reset_index()


def evaluer_zones(jeu_zone, alerte, episodes, seuil_gros=3):
    """Bilan d'alertes par zone, en séparant gros et petits épisodes.

    - gros épisodes : au moins seuil_gros communes inondées dans la zone le même jour ;
    - communes couvertes : communes inondées dont la zone était en alerte 1 à 3 jours avant.
    """
    e = episodes_vus(jeu_zone, alerte, episodes[["zone", "jour"]], cle="zone").merge(episodes, on=["zone", "jour"])
    gros, petits = e[e["n"] >= seuil_gros], e[e["n"] < seuil_gros]
    r = evaluer(jeu_zone, alerte, episodes[["zone", "jour"]], cle="zone")
    return {
        "gros épisodes vus": f"{int(gros['vu'].sum())} / {len(gros)}",
        "petits épisodes vus": f"{int(petits['vu'].sum())} / {len(petits)}",
        "communes inondées couvertes": f"{int((e['vu'] * e['n']).sum())} / {int(e['n'].sum())}",
        "part des communes couvertes": round((e["vu"] * e["n"]).sum() / e["n"].sum(), 2) if len(e) else np.nan,
        "fausses alertes / zone / an": r["fausses alertes / zone / an"],
    }
