"""Revalidation honnête de la détection radar (notebook 12).

Le notebook 11 annonçait 90,8 %. L'audit y a relevé trois fuites, corrigées ici :
- le seuil d'alerte était recalculé sur la période de test : ici il est FIGÉ sur 2015-2020 ;
- la formule a été conçue en regardant décembre 2025 : on donne aussi le résultat sans lui ;
- une alerte comptait si elle tombait dans une fenêtre allant jusqu'à 9 jours : ici ±1 et ±3 jours.

Tout travaille sur une matrice « alerte » : une ligne par jour, une colonne par commune,
True si la commune est en alerte ce jour-là. La matrice « début » a la même forme et vaut
True le jour où commence une inondation reconnue par un arrêté.
"""

import numpy as np
import pandas as pd

# Seules ces années servent à calculer le seuil et la pluie habituelle.
ANNEES_APPRENTISSAGE = range(2015, 2021)
ANNEES_TEST = range(2021, 2027)
# Décembre 2025 : le mois étudié au notebook 09, d'où vient le morceau « bassin » de la formule.
DEBUT_DECEMBRE_2025 = pd.Timestamp("2025-12-01")
FIN_DECEMBRE_2025 = pd.Timestamp("2025-12-31")
ECART_MAX_EPISODE_JOURS = 2  # deux débuts séparés de plus de 2 jours = deux épisodes différents


def seuil_fige(apprentissage, colonne, budget_par_commune_an=1.0):
    """Seuil qui donne budget_par_commune_an jours d'alerte, calculé UNIQUEMENT sur l'apprentissage."""
    nb_annees = apprentissage["jour"].nunique() / 365.25
    nb_alertes = int(budget_par_commune_an * apprentissage["code_insee"].nunique() * nb_annees)
    return float(apprentissage[colonne].nlargest(nb_alertes).min())


def matrice_alerte(t, colonne, seuil):
    """Tableau jours × communes : True si le score atteint le seuil (un jour sans donnée = pas d'alerte)."""
    return t.pivot(index="jour", columns="code_insee", values=colonne).sort_index() >= seuil


def matrice_debuts(debuts, modele):
    """Même forme que modele : True le jour où une inondation commence dans la commune."""
    m = pd.DataFrame(False, index=modele.index, columns=modele.columns)
    for c, j in zip(debuts["code_insee"], debuts["jour"]):
        if c in m.columns and j in m.index:
            m.loc[j, c] = True
    return m


def matrice_periodes(debuts, modele, max_jours=7):
    """True de la veille du début au lendemain de la fin officielle (9 jours au plus)."""
    m = pd.DataFrame(False, index=modele.index, columns=modele.columns)
    for c, j, f in zip(debuts["code_insee"], debuts["jour"], debuts["fin"]):
        fin = min(f, j + pd.Timedelta(days=max_jours - 1)) + pd.Timedelta(days=1)
        m.loc[j - pd.Timedelta(days=1):fin, c] = True
    return m


def elargir(tableau, tolerance):
    """True dans une case si le tableau contient un True à ±tolerance jours (même commune)."""
    v = np.asarray(tableau, dtype=int)
    cumul = np.vstack([np.zeros((1, v.shape[1]), dtype=int), v.cumsum(axis=0)])
    n = v.shape[0]
    haut = np.minimum(np.arange(n) + tolerance + 1, n)
    bas = np.maximum(np.arange(n) - tolerance, 0)
    return (cumul[haut] - cumul[bas]) > 0


def positions(debuts, alerte):
    """Lignes et colonnes de chaque inondation dans la matrice d'alerte."""
    lig = alerte.index.get_indexer(debuts["jour"])
    col = alerte.columns.get_indexer(debuts["code_insee"])
    return lig, col


def inondations_vues(alerte, debuts, tolerance):
    """Pour chaque inondation : True si la commune est en alerte à ±tolerance jours du début."""
    lig, col = positions(debuts, alerte)
    return elargir(alerte.values, tolerance)[lig, col]


def inondations_vues_periode_officielle(alerte, debuts, max_jours=7):
    """Le compte du notebook 11 (fenêtre jusqu'à 9 jours), gardé pour comparer."""
    vues = []
    for c, j, f in zip(debuts["code_insee"], debuts["jour"], debuts["fin"]):
        fin = min(f, j + pd.Timedelta(days=max_jours - 1)) + pd.Timedelta(days=1)
        vues.append(bool(alerte.loc[j - pd.Timedelta(days=1):fin, c].any()))
    return np.array(vues)


def sans_decembre_2025(tableau):
    """Retire les jours de décembre 2025 d'une matrice jours × communes."""
    return tableau[(tableau.index < DEBUT_DECEMBRE_2025) | (tableau.index > FIN_DECEMBRE_2025)]


# --- Précision : combien d'alertes étaient justes ? ----------------------------

def alertes_commune(alerte):
    """Regroupe les jours d'alerte consécutifs d'une même commune en une seule alerte.

    Renvoie un tableau : commune (indice), premier et dernier jour (indices de ligne).
    Sans ça, une pluie de 3 jours compterait pour 3 alertes.
    """
    lignes = []
    v = alerte.values
    for c in range(v.shape[1]):
        jours = np.flatnonzero(v[:, c])
        if len(jours):
            coupures = np.flatnonzero(np.diff(jours) > 1)
            for d, f in zip(np.r_[0, coupures + 1], np.r_[coupures, len(jours) - 1]):
                lignes.append((c, jours[d], jours[f]))
    return pd.DataFrame(lignes, columns=["commune", "debut", "fin"])


def alertes_confirmees(alertes, debut, tolerance):
    """Pour chaque alerte : True si un arrêté de cette commune commence à ±tolerance jours."""
    proche = elargir(debut, tolerance)
    cumul = np.vstack([np.zeros((1, proche.shape[1]), dtype=int), proche.astype(int).cumsum(axis=0)])
    c = alertes["commune"].values
    return (cumul[alertes["fin"].values + 1, c] - cumul[alertes["debut"].values, c]) > 0


def episodes_alerte(alerte, alertes):
    """Numéro de l'épisode d'alerte de chaque alerte : un épisode = une suite de jours
    avec au moins une commune en alerte, quelle qu'elle soit."""
    actif = alerte.values.any(axis=1)
    numero = np.cumsum(actif & ~np.r_[False, actif[:-1]])
    return numero[alertes["debut"].values]


# --- Comptage par épisode météo ------------------------------------------------

def numeroter_episodes(debuts):
    """Regroupe les arrêtés en épisodes : un nouvel épisode si plus de 2 jours sépare deux débuts.

    Une commune, c'est un chiffre trompeur : 51 communes inondées le même jour, c'est UN événement
    pluvieux, pas 51 essais indépendants.
    """
    jours = np.sort(debuts["jour"].unique())
    ecarts = np.diff(jours) > np.timedelta64(ECART_MAX_EPISODE_JOURS, "D")
    numero = pd.Series(np.r_[0, ecarts.cumsum()], index=jours)
    return debuts["jour"].map(numero).values


def bilan_episodes(vues, episodes):
    """Un tableau avec une ligne par épisode : nombre de communes inondées et de communes vues."""
    return pd.DataFrame({"episode": episodes, "vue": vues}).groupby("episode")["vue"].agg(communes="size", vues="sum")


def bootstrap_episodes(bilan, nb_tirages=10000, graine=0):
    """Intervalle de confiance à 95 %, en tirant les ÉPISODES au hasard avec remise.

    Pourquoi : si on tire les communes, on fait comme si elles étaient indépendantes, et
    l'intervalle est beaucoup trop étroit. Renvoie, pour chaque mesure, (valeur, bas, haut) :
    - par_commune : part des communes vues, toutes ensemble ;
    - moyenne_episodes : moyenne des taux de chaque épisode (chaque épisode pèse pareil) ;
    - episodes_touches : part des épisodes avec au moins une commune vue.
    """
    rng = np.random.default_rng(graine)
    n, v = bilan["communes"].values, bilan["vues"].values
    tirages = rng.integers(0, len(bilan), size=(nb_tirages, len(bilan)))
    mesures = {
        "par_commune": (v.sum() / n.sum(), v[tirages].sum(axis=1) / n[tirages].sum(axis=1)),
        "moyenne_episodes": ((v / n).mean(), (v / n)[tirages].mean(axis=1)),
        "episodes_touches": ((v > 0).mean(), (v > 0)[tirages].mean(axis=1)),
    }
    return {nom: (float(valeur), *np.percentile(t, [2.5, 97.5]).tolist()) for nom, (valeur, t) in mesures.items()}


# --- Comparaison au hasard -----------------------------------------------------

def hasard_uniforme(alerte, debuts, tolerance, nb_tirages=500, graine=0):
    """Rappel d'alertes tirées n'importe où : même nombre d'alertes, communes et jours au hasard."""
    rng = np.random.default_rng(graine)
    lig, col = positions(debuts, alerte)
    n_jours, n_communes = alerte.shape
    n = int(alerte.values.sum())
    res = []
    for _ in range(nb_tirages):
        a = np.zeros(n_jours * n_communes, dtype=bool)
        a[rng.choice(a.size, size=n, replace=False)] = True
        res.append(elargir(a.reshape(n_jours, n_communes), tolerance)[lig, col].mean())
    return np.array(res)


def hasard_meme_saison(alerte, debuts, tolerance, nb_tirages=500, graine=0):
    """Hasard plus exigeant : on garde chaque journée d'alerte telle quelle (les mêmes communes ensemble)
    mais on la replace sur un autre jour du même mois de l'année, une autre année.

    Il garde donc le fait que les alertes arrivent en groupe, et en automne comme les inondations.
    Battre ce hasard-là prouve qu'on trouve le bon épisode, pas seulement la bonne saison.
    """
    rng = np.random.default_rng(graine)
    lig, col = positions(debuts, alerte)
    mois = alerte.index.month.values
    groupes = [np.flatnonzero(mois == m) for m in range(1, 13)]
    v = alerte.values
    res = []
    for _ in range(nb_tirages):
        ordre = np.arange(v.shape[0])
        for g in groupes:
            ordre[g] = rng.permutation(g)
        res.append(elargir(v[ordre], tolerance)[lig, col].mean())
    return np.array(res)


# --- Crues mesurées dans les rivières (notebook 13) -----------------------------

JOURS_MIN_PAR_AN = 300     # une année compte si la station a mesuré au moins 300 jours
ANNEES_MIN = 5             # sur les 6 années d'apprentissage
COUVERTURE_MIN_TEST = 0.8  # et au moins 80 % des jours de la période de test
ECART_MAX_CRUE_JOURS = 3   # deux dépassements séparés de plus de 3 jours = deux crues


def seuils_de_crue(debits):
    """Seuils de chaque station, calculés UNIQUEMENT sur 2015-2020, stations mal suivies retirées.

    debits : tableau long (code_point, jour, debit). Renvoie un tableau par station :
    - q2 : médiane des maxima annuels, le débit atteint à peu près une année sur deux ;
    - q5 : quantile 80 % des maxima annuels, le débit atteint à peu près une année sur cinq.
    Six années, c'est court : ces deux seuils sont des ordres de grandeur.
    """
    appris = debits[debits["jour"].dt.year.isin(ANNEES_APPRENTISSAGE)]
    test = debits[debits["jour"].dt.year.isin(ANNEES_TEST)]
    jours_par_an = appris.groupby(["code_point", appris["jour"].dt.year]).size().unstack(fill_value=0)
    bien_suivies = jours_par_an.index[(jours_par_an >= JOURS_MIN_PAR_AN).sum(axis=1) >= ANNEES_MIN]
    jours_test = test.groupby("code_point").size().reindex(bien_suivies, fill_value=0)
    gardees = jours_test.index[jours_test >= COUVERTURE_MIN_TEST * test["jour"].nunique()]
    maxima = (appris[appris["code_point"].isin(gardees)]
              .groupby(["code_point", appris["jour"].dt.year])["debit"].max().unstack())
    return pd.DataFrame({"q2": maxima.median(axis=1), "q5": maxima.quantile(0.8, axis=1)})


def crues_mesurees(debits_large, seuils):
    """Liste les crues : suites de jours où le débit dépasse le seuil de la station.

    debits_large : jours × stations. Renvoie (code_insee, jour, fin). La colonne garde le nom
    code_insee pour réutiliser les fonctions des inondations, mais elle contient une station.
    """
    lignes = []
    depasse = debits_large >= seuils.reindex(debits_large.columns)
    for station in depasse.columns:
        jours = np.flatnonzero(depasse[station].values)
        if len(jours):
            coupures = np.flatnonzero(np.diff(jours) > ECART_MAX_CRUE_JOURS)
            for d, f in zip(np.r_[0, coupures + 1], np.r_[coupures, len(jours) - 1]):
                lignes.append((station, depasse.index[jours[d]], depasse.index[jours[f]]))
    return pd.DataFrame(lignes, columns=["code_insee", "jour", "fin"])
