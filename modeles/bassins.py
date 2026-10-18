"""Bassins versants sur la grille Coméphore (1 km) : d'où vient l'eau de chaque commune ?

Une commune n'est pas seulement inondée par la pluie tombée sur elle, mais par
toute l'eau tombée en amont de sa rivière (notebook 09 : Agde inondée avec 30 mm
sur place). Ce module reconstitue, à partir du relief, le chemin de l'eau :

1. « Remplir les cuvettes » : sur un relief en mailles de 1 km, certaines mailles
   sont plus basses que toutes leurs voisines (erreurs ou vraies cuvettes) et
   l'eau y resterait bloquée. L'algorithme « priority-flood » part des bords et
   de la mer, et remonte vers l'intérieur en visitant toujours la maille la plus
   basse déjà atteinte. Chaque maille reçoit ainsi une maille « aval » (celle
   par laquelle on l'a atteinte) : c'est là que son eau s'écoule.
2. « Accumuler » : en parcourant les mailles de l'amont vers l'aval, on compte
   combien de mailles (de km²) se déversent dans chacune : sa surface drainée.
3. Pour chaque commune, la maille de sa rivière principale = celle qui draine la
   plus grande surface dans un carré de 7 km autour du centre de la commune.
   Son bassin versant = toutes les mailles dont l'eau passe par elle.

Limites : relief échantillonné tous les km (les petits vallons disparaissent),
centre de la commune au lieu de son contour, et les bassins qui débordent du
rectangle Coméphore sont coupés (l'amont hors zone n'est pas compté).
"""

import heapq
import sys
from pathlib import Path

import numpy as np
from scipy import sparse

RACINE = Path(__file__).resolve().parent.parent
sys.path.append(str(RACINE / "collecte"))
import comephore  # noqa: E402

FICHIER_RELIEF = RACINE / "data" / "brut" / "relief" / "altitude_zone.npz"
RAYON_KM = 3  # demi-côté du carré autour du centre de la commune


def lire_relief():
    d = np.load(FICHIER_RELIEF)
    return d["altitude"]


def ecoulement(altitude):
    """Priority-flood : renvoie (aval, ordre).

    aval[i]  = indice (à plat) de la maille vers laquelle s'écoule la maille i
               (-1 pour les mailles de bord ou de mer, qui sortent de la zone) ;
    ordre    = les mailles dans l'ordre où on les a atteintes (de l'aval vers l'amont).
    """
    nl, nc = altitude.shape
    alt = np.where(np.isnan(altitude), -1.0, altitude)
    mer = alt <= 0
    aval = np.full(nl * nc, -1, dtype=np.int64)
    vu = np.zeros(nl * nc, dtype=bool)
    tas = []  # file de priorité : (altitude, ordre d'arrivée, indice)
    compteur = 0
    for i in range(nl * nc):
        l, c = divmod(i, nc)
        if mer[l, c] or l in (0, nl - 1) or c in (0, nc - 1):
            vu[i] = True
            heapq.heappush(tas, (alt[l, c], compteur, i))
            compteur += 1
    voisins = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1)]
    ordre = []
    while tas:
        h, _, i = heapq.heappop(tas)
        ordre.append(i)
        l, c = divmod(i, nc)
        for dl, dc in voisins:
            ll, cc = l + dl, c + dc
            if 0 <= ll < nl and 0 <= cc < nc:
                j = ll * nc + cc
                if not vu[j]:
                    vu[j] = True
                    aval[j] = i
                    # une maille plus basse que celle qui l'a atteinte est « remplie » à son niveau
                    heapq.heappush(tas, (max(alt[ll, cc], h), compteur, j))
                    compteur += 1
    return aval, np.array(ordre)


def surface_drainee(aval, ordre):
    """Nombre de mailles (km²) dont l'eau passe par chaque maille, elle comprise."""
    surface = np.ones(aval.size)
    for i in ordre[::-1]:  # de l'amont vers l'aval
        if aval[i] >= 0:
            surface[aval[i]] += surface[i]
    return surface


def exutoires(communes, surface, forme):
    """Pour chaque commune : la maille de sa rivière principale (plus grande surface drainée près du centre)."""
    l0, _, c0, _ = comephore.rectangle()
    lig, col = comephore.vers_grille(communes["latitude"].values, communes["longitude"].values)
    lig, col = lig.astype(int) - l0, col.astype(int) - c0
    s = surface.reshape(forme)
    res = []
    for l, c in zip(lig, col):
        carre = s[l - RAYON_KM:l + RAYON_KM + 1, c - RAYON_KM:c + RAYON_KM + 1]
        dl, dc = np.unravel_index(np.argmax(carre), carre.shape)
        res.append((l - RAYON_KM + dl) * forme[1] + (c - RAYON_KM + dc))
    return np.array(res), lig, col


def matrice_bassins(points, aval):
    """Matrice creuse M (une ligne par commune) telle que M @ pluie = pluie moyenne sur le bassin.

    « Creuse » : on ne stocke que les cases non nulles (les mailles du bassin).
    """
    enfants = [[] for _ in range(aval.size)]
    for i, j in enumerate(aval):
        if j >= 0:
            enfants[j].append(i)
    lignes, colonnes, valeurs = [], [], []
    for k, depart in enumerate(points):
        bassin, pile = [], [depart]
        while pile:  # on remonte vers l'amont, de proche en proche
            i = pile.pop()
            bassin.append(i)
            pile.extend(enfants[i])
        lignes += [k] * len(bassin)
        colonnes += bassin
        valeurs += [1 / len(bassin)] * len(bassin)
    return sparse.csr_matrix((valeurs, (lignes, colonnes)), shape=(len(points), aval.size))


DOSSIER_SERIES = RACINE / "data" / "propre" / "comephore_communes"


def series_mois(annee, mois, M, lig, col):
    """Pluie horaire d'un mois pour chaque commune, de deux façons.

    - locale : la maille la plus arrosée dans un carré de 7 km autour du centre ;
    - bassin : la pluie moyenne sur tout le bassin versant en amont.
    Renvoie deux tableaux (heures × communes), en mm.
    """
    from scipy.ndimage import maximum_filter
    pluie, heures = comephore.lire_mois(annee, mois)
    nh = pluie.shape[0]
    plat = np.nan_to_num(pluie.reshape(nh, -1), nan=0.0)  # une maille sans donnée compte 0 mm
    bassin = (M @ plat.T).T                               # moyenne sur chaque bassin
    taille = 2 * RAYON_KM + 1
    locale = np.stack([maximum_filter(np.nan_to_num(p, nan=0.0), size=taille)[lig, col] for p in pluie])
    return heures, locale.astype(np.float32), bassin.astype(np.float32)


def preparer_series(communes, mois_liste):
    """Calcule et enregistre (un fichier par mois) les séries horaires de toutes les communes."""
    import pandas as pd
    altitude = lire_relief()
    aval, ordre = ecoulement(altitude)
    surface = surface_drainee(aval, ordre)
    points, lig, col = exutoires(communes, surface, altitude.shape)
    M = matrice_bassins(points, aval)
    DOSSIER_SERIES.mkdir(parents=True, exist_ok=True)
    for p in mois_liste:
        chemin = DOSSIER_SERIES / f"{p.year}{p.month:02d}.parquet"
        if chemin.exists() or not comephore.fichier_mois(p.year, p.month).exists():
            continue
        heures, locale, bassin = series_mois(p.year, p.month, M, lig, col)
        codes = list(communes["code_insee"])
        df = pd.concat({"locale": pd.DataFrame(locale, index=heures, columns=codes),
                        "bassin": pd.DataFrame(bassin, index=heures, columns=codes)}, axis=1)
        df.to_parquet(chemin)
    return surface[points]


# --- Rejeu : indicateurs journaliers et évaluation (notebook 10) -------------

DUREES_H = [1, 3, 6, 24, 72]  # durées de cumul regardées, en heures


def lire_series():
    """Toutes les séries horaires enregistrées, recollées dans l'ordre du temps."""
    import pandas as pd
    fichiers = sorted(DOSSIER_SERIES.glob("*.parquet"))
    return pd.concat([pd.read_parquet(f) for f in fichiers]).sort_index()


def indicateurs_journaliers(series):
    """Pour chaque commune et chaque jour : le pire cumul sur 1, 3, 6, 24 et 72 h.

    Un cumul de 24 h « glissant » regarde les 24 dernières heures à chaque heure ;
    on garde la valeur la plus forte de la journée. Deux versions : pluie locale
    et pluie moyenne sur le bassin en amont. Renvoie un tableau long :
    jour, code_insee, puis une colonne par (version, durée), ex. « bassin_24h ».
    """
    import pandas as pd
    jours_avec_donnees = pd.DatetimeIndex(sorted(set(series.index.normalize())))
    # calendrier horaire complet : une heure manquante compte comme 0 mm
    heures = pd.date_range(series.index.min(), series.index.max(), freq="h")
    series = series.reindex(heures).fillna(0)
    morceaux = {}
    for version in ["locale", "bassin"]:
        for d in DUREES_H:
            cumul = series[version].rolling(d, min_periods=1).sum()
            # l'heure 01:00 contient la pluie de 00:00 à 01:00 : on décale d'une heure
            # pour que chaque heure tombe dans la bonne journée (UTC)
            jour = cumul.shift(-1).resample("D").max()
            morceaux[f"{version}_{d}h"] = jour.stack().rename(f"{version}_{d}h")
    tableau = pd.concat(morceaux.values(), axis=1)
    tableau.index.names = ["jour", "code_insee"]
    tableau = tableau.reset_index()
    # on ne garde que les jours couverts par les mois téléchargés
    return tableau[tableau["jour"].isin(jours_avec_donnees)]


def ajouter_rapports(tableau):
    """Rapporte chaque cumul à la « pluie habituelle forte » de la commune.

    Référence = médiane des maxima annuels (ce qui arrive environ une année sur deux)
    pour la même commune, la même version et la même durée. Un rapport de 2 veut dire
    « deux fois plus que le gros orage habituel d'ici ». Ajoute aussi, pour chaque version,
    le rapport le plus fort toutes durées confondues (ex. « indice_bassin »).
    """
    t = tableau.copy()
    t["annee"] = t["jour"].dt.year
    colonnes = [c for c in t.columns if c.startswith(("locale_", "bassin_"))]
    maxima = t.groupby(["code_insee", "annee"])[colonnes].max()
    reference = maxima.groupby("code_insee").median()
    ref = reference.reindex(t["code_insee"]).values
    for i, c in enumerate(colonnes):
        t[f"rapport_{c}"] = t[c].values / np.maximum(ref[:, i], 1.0)  # au moins 1 mm pour éviter /0
    for version in ["locale", "bassin"]:
        t[f"indice_{version}"] = t[[f"rapport_{version}_{d}h" for d in DUREES_H]].max(axis=1)
    t["indice_combine"] = t[["indice_locale", "indice_bassin"]].max(axis=1)
    return t.drop(columns="annee")


def recall_a_budget(t, colonne, cle_inondations, budget_par_commune_an=1.0, fenetre=1):
    """Part des inondations « vues » si on n'autorise que budget_par_commune_an jours d'alerte par commune et par an.

    On choisit le seuil qui donne exactement ce nombre total de jours d'alerte, pour comparer
    des indicateurs différents à armes égales. Une inondation (commune, jour) est vue si la
    commune est en alerte entre jour - fenetre et jour + fenetre.
    """
    nb_annees = t["jour"].nunique() / 365.25
    nb_alertes = int(budget_par_commune_an * t["code_insee"].nunique() * nb_annees)
    # exactement nb_alertes jours d'alerte : les plus fortes valeurs (en cas d'égalité, on coupe)
    plus_forts = t[colonne].nlargest(nb_alertes).index
    seuil = t.loc[plus_forts, colonne].min()
    alerte = t.loc[plus_forts, ["code_insee", "jour"]]
    en_alerte = set(zip(alerte["code_insee"], alerte["jour"]))
    import pandas as pd
    vues = [any((c, j + pd.Timedelta(days=k)) in en_alerte for k in range(-fenetre, fenetre + 1))
            for c, j in cle_inondations]
    return {"seuil": round(float(seuil), 2), "inondations vues": int(sum(vues)),
            "inondations": len(cle_inondations), "rappel": round(sum(vues) / max(len(cle_inondations), 1), 2)}


# --- Score d'alerte retenu (notebook 11) ---------------------------------------

def reference_lissee(tab, colonne, communes, annees=None, rayon_km=10):
    """« Grosse pluie habituelle » d'une commune : moyenne de ses maxima annuels,
    puis moyenne avec les communes à moins de rayon_km (12 ans de données, c'est peu :
    lisser avec les voisines réduit le hasard). annees : années utilisées pour la calculer."""
    import pandas as pd
    sys.path.append(str(RACINE / "modeles"))
    from prealerte_communes import distance_km
    t = tab if annees is None else tab[tab["jour"].dt.year.isin(annees)]
    maxima = t.groupby(["code_insee", t["jour"].dt.year])[colonne].max()
    ref = maxima.groupby("code_insee").mean().reindex(communes["code_insee"])
    lat, lon = communes["latitude"].values, communes["longitude"].values
    proches = (distance_km(lat[:, None], lon[:, None], lat[None, :], lon[None, :]) <= rayon_km).astype(float)
    lisse = pd.Series(proches @ ref.fillna(ref.mean()).values / proches.sum(axis=1), index=communes["code_insee"].values)
    return tab["code_insee"].map(lisse)


def score_alerte(tab, communes, annees_reference=None):
    """Score retenu : le plus fort entre
    - la pluie locale (moyenne des rapports sur 3 h et sur 24 h : orage court OU pluie longue),
    - la pluie moyenne sur le bassin en amont sur 24 h (crue qui vient d'en haut),
    chaque cumul étant divisé par la grosse pluie habituelle de l'endroit."""
    r = {c: tab[c] / np.maximum(reference_lissee(tab, c, communes, annees_reference), 1.0)
         for c in ["locale_3h", "locale_24h", "bassin_24h"]}
    return np.maximum((r["locale_3h"] + r["locale_24h"]) / 2, r["bassin_24h"])


def rappel_periode_officielle(t, colonne, debuts, budget_par_commune_an=1.0, max_jours=7):
    """Comme recall_a_budget, mais une inondation est vue si l'alerte tombe entre la veille du début
    et le lendemain de la FIN indiquée par l'arrêté (au plus max_jours après le début)."""
    import pandas as pd
    nb_alertes = int(budget_par_commune_an * t["code_insee"].nunique() * t["jour"].nunique() / 365.25)
    plus_forts = t[colonne].nlargest(nb_alertes).index
    en_alerte = set(zip(t.loc[plus_forts, "code_insee"], t.loc[plus_forts, "jour"]))
    vues = []
    for c, j, f in zip(debuts["code_insee"], debuts["jour"], debuts["fin"]):
        fin = min(f, j + pd.Timedelta(days=max_jours - 1))
        jours = pd.date_range(j - pd.Timedelta(days=1), fin + pd.Timedelta(days=1))
        vues.append(any((c, d) in en_alerte for d in jours))
    return round(float(np.mean(vues)), 3)
