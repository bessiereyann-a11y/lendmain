"""Calcul EN DIRECT de la probabilité de crue à J+3 (Saint-Marcel-sur-Aude).

Utilisé par le bouton « Actualiser » du tableau de bord. Rien n'est écrit dans
la base : tout est téléchargé, calculé, puis affiché.

Trois sources, toutes ouvertes et sans clé :
1. Hub'Eau temps réel : débits des stations du modèle sur les 8 derniers jours ;
2. Météo-France (meteo.data.gouv.fr) : pluie observée aux pluviomètres du modèle,
   fichier horaire mis à jour une fois par jour (environ 6 h du matin) ;
3. Open-Meteo : prévision de pluie ARPEGE pour les 3 prochains jours
   (le même modèle météo que celui qui a servi à tester le modèle, notebook 04).

Le modèle (forêt aléatoire avec prévisions) est réentraîné sur 2015-2022 à
partir de la base, en ne gardant que les stations qui transmettent aujourd'hui
(voir entrainer_pour) : une station muette ne laisse pas de case vide.

Limites affichées dans l'application : une station sans données récentes
devient une case vide (le modèle fait avec, mais il est moins fiable) ; la pluie
d'aujourd'hui n'est connue que jusqu'à la dernière mise à jour Météo-France.
"""

import io
import time
from datetime import timedelta
from functools import lru_cache

import pandas as pd
import requests
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import confusion_matrix, precision_score, recall_score

import crue_j3

URL_HUBEAU = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/observations_tr"
URL_METEO = "https://meteofrance.s3.sbg.io.cloud.ovh.net/data/synchro_ftp/BASE/HOR/H_11_latest-2025-2026.csv.gz"
URL_PREVISION = "https://api.open-meteo.com/v1/forecast"
FIN_APPRENTISSAGE = "2023-01-01"
DEBUT_TEST = "2024-01-21"  # début de l'archive des prévisions ARPEGE


@lru_cache(maxsize=1)
def jeux_de_base():
    """Prépare une seule fois les tableaux historiques (apprentissage et test).

    - apprentissage : 2015-2022, pluie future = pluie réellement tombée (notebook 04) ;
    - test : à partir du 21/01/2024, pluie future = vraie prévision ARPEGE archivée.
    """
    jeu_complet, qmax_cible = crue_j3.construire_jeu()
    seuil = qmax_cible[qmax_cible.index < FIN_APPRENTISSAGE].dropna().quantile(0.99)
    avec_obs = crue_j3.ajouter_cible(crue_j3.ajouter_pluie_parfaite(jeu_complet), seuil)
    avec_prev = crue_j3.ajouter_cible(crue_j3.ajouter_pluie_prevue(jeu_complet), seuil)
    futures = [c for c in crue_j3.colonnes_indices(avec_obs) if "future" in c]
    app = avec_obs[avec_obs.index < FIN_APPRENTISSAGE].dropna(subset=futures)
    jours_test = avec_prev.dropna(subset=futures).index.intersection(avec_obs.dropna(subset=futures).index)
    jours_test = jours_test[jours_test >= DEBUT_TEST]
    return seuil, app, avec_obs, avec_prev, jours_test, qmax_cible


@lru_cache(maxsize=None)
def entrainer_pour(stations_presentes):
    """Entraîne un modèle qui n'utilise QUE les stations qui transmettent aujourd'hui.

    Idée simple : si une station est muette, plutôt que de laisser une case vide
    (que le modèle n'a presque jamais vue en apprentissage), on entraîne un modèle
    qui ne connaît pas du tout cette station. Il garde toujours la pluie
    (observée et prévue) et la saison. Un modèle par combinaison de stations,
    gardé en mémoire (@lru_cache) pour ne pas le réentraîner à chaque clic.

    Renvoie un dictionnaire : modèle, seuil, indices utilisés et scores de test
    (même protocole que le notebook 04 : test 2024-2026 avec les vraies prévisions).
    """
    seuil, app, avec_obs, avec_prev, jours_test, qmax_cible = jeux_de_base()
    absentes = [s for s in crue_j3.STATIONS_DEBIT.values() if s not in stations_presentes]
    indices = [c for c in crue_j3.colonnes_indices(avec_obs)
               if not any(c.startswith(f"{s}_") for s in absentes)]
    modele = RandomForestClassifier(n_estimators=300, min_samples_leaf=5, class_weight="balanced",
                                    random_state=0, n_jobs=-1).fit(app[indices], app["crue_3j"])

    # Scores sur la période de test, avec les vraies prévisions ARPEGE
    y_test = avec_obs.loc[jours_test, "crue_3j"]
    p_test = modele.predict(avec_prev.loc[jours_test, indices])
    vn, fp, fn, vp = confusion_matrix(y_test, p_test, labels=[0, 1]).ravel()
    # Épisodes vus 1 à 3 jours avant le premier jour de dépassement
    depasse = (qmax_cible > seuil).astype(int)
    debuts = depasse[(depasse == 1) & (depasse.shift(1) == 0)].index
    debuts = debuts[debuts >= DEBUT_TEST]
    alertes = pd.Series(p_test, index=jours_test)
    vus = sum(alertes.reindex(pd.date_range(d - timedelta(days=3), d - timedelta(days=1))).fillna(0).max() == 1
              for d in debuts)
    scores = {"rappel": recall_score(y_test, p_test, zero_division=0),
              "precision": precision_score(y_test, p_test, zero_division=0),
              "crues_manquees": int(fn), "fausses_alertes": int(fp),
              "episodes_vus": int(vus), "episodes": len(debuts),
              "periode": f"{jours_test.min():%d/%m/%Y} - {jours_test.max():%d/%m/%Y}"}
    return {"modele": modele, "seuil": seuil, "indices": indices, "scores": scores,
            "stations": list(stations_presentes)}


def telecharger(url, params=None, essais=3, delai=30):
    """Requête GET avec quelques essais : les services publics coupent parfois la connexion."""
    for essai in range(1, essais + 1):
        try:
            reponse = requests.get(url, params=params, timeout=delai)
            reponse.raise_for_status()
            return reponse
        except requests.RequestException:
            if essai == essais:
                raise
            time.sleep(2 * essai)


def get_json(url, params=None):
    """Comme telecharger, mais renvoie directement le JSON."""
    return telecharger(url, params).json()


def debits_temps_reel(jours=8):
    """Débits journaliers (max, moyen) calculés à partir des relevés temps réel Hub'Eau."""
    debut = (pd.Timestamp.now(tz="UTC") - timedelta(days=jours)).strftime("%Y-%m-%dT%H:%M:%S")
    params = {"code_entite": ",".join(crue_j3.STATIONS_DEBIT), "grandeur_hydro": "Q",
              "date_debut_obs": debut, "size": 20000}
    donnees, url = [], URL_HUBEAU
    while url:  # l'API découpe en pages ; « next » donne la suivante
        page = get_json(url, params)
        donnees.extend(page["data"])
        url, params = page.get("next"), None
    obs = pd.DataFrame(donnees)
    if obs.empty:
        return pd.DataFrame(), pd.DataFrame()
    obs["jour"] = pd.to_datetime(obs["date_obs"], utc=True).dt.tz_localize(None).dt.normalize()
    obs["debit_m3s"] = obs["resultat_obs"] / 1000  # l/s -> m3/s
    obs["station"] = obs["code_station"].map(crue_j3.STATIONS_DEBIT)
    jour = obs.groupby(["jour", "station"])["debit_m3s"].agg(qmax="max", qmoy="mean").unstack()
    jour.columns = [f"{station}_{mesure}" for mesure, station in jour.columns]
    fraicheur = obs.groupby("station")["date_obs"].max().rename("dernier_releve_utc")
    return jour, fraicheur


def pluie_observee():
    """Pluie journalière observée, une colonne par pluviomètre (fichier Météo-France du jour).

    Renvoie aussi la dernière heure disponible : la journée en cours n'est
    observée que jusqu'à cette heure-là.
    """
    reponse = telecharger(URL_METEO, delai=120)
    brut = pd.read_csv(io.BytesIO(reponse.content), sep=";", compression="gzip",
                       usecols=["NUM_POSTE", "AAAAMMJJHH", "RR1"],
                       dtype={"NUM_POSTE": str, "AAAAMMJJHH": str})
    brut = brut[brut["NUM_POSTE"].isin(crue_j3.PLUVIO_ORBIEU + crue_j3.PLUVIO_AUDE)].dropna(subset=["RR1"])
    brut["heure"] = pd.to_datetime(brut["AAAAMMJJHH"], format="%Y%m%d%H")
    brut = brut[brut["heure"] >= pd.Timestamp.now().normalize() - timedelta(days=10)]
    derniere_heure = brut["heure"].max()
    brut["jour"] = brut["heure"].dt.normalize()
    par_poste = brut.pivot_table(index="jour", columns="NUM_POSTE", values="RR1", aggfunc="sum")
    return par_poste, derniere_heure


def pluie_prevue():
    """Pluie prévue par ARPEGE, heure par heure, une colonne par pluviomètre (aujourd'hui + 3 jours)."""
    con = __import__("duckdb").connect(str(crue_j3.BASE), read_only=True)
    postes = con.sql("""SELECT code_point, latitude, longitude FROM points_mesure
                        WHERE source = 'meteo'""").df()
    con.close()
    postes = postes[postes["code_point"].isin(crue_j3.PLUVIO_ORBIEU + crue_j3.PLUVIO_AUDE)]
    params = {"latitude": ",".join(postes["latitude"].astype(str)),
              "longitude": ",".join(postes["longitude"].astype(str)),
              "hourly": "precipitation", "models": "meteofrance_arpege_europe",
              "forecast_days": 4, "timezone": "UTC"}
    resultats = get_json(URL_PREVISION, params)
    resultats = resultats if isinstance(resultats, list) else [resultats]
    colonnes = {code: pd.Series(rep["hourly"]["precipitation"], index=pd.to_datetime(rep["hourly"]["time"]))
                 for code, rep in zip(postes["code_point"], resultats)}
    return pd.DataFrame(colonnes)


def calculer():
    """Télécharge les données du jour et renvoie un dictionnaire de résultats à afficher."""
    aujourd_hui = pd.Timestamp.now(tz="UTC").tz_localize(None).normalize()
    # Chaque source est téléchargée à part, pour dire clairement laquelle a échoué
    etapes = {"Hub'Eau (débits)": debits_temps_reel, "Météo-France (pluie observée)": pluie_observee,
              "Open-Meteo (prévision ARPEGE)": pluie_prevue}
    resultats = {}
    for source, fonction in etapes.items():
        try:
            resultats[source] = fonction()
        except requests.RequestException as erreur:
            raise RuntimeError(f"{source} ne répond pas pour le moment ({erreur.__class__.__name__}). "
                               "Réessayez dans quelques minutes.") from erreur
    debits, fraicheur = resultats["Hub'Eau (débits)"]
    observee, derniere_heure_pluie = resultats["Météo-France (pluie observée)"]
    prevue_horaire = resultats["Open-Meteo (prévision ARPEGE)"]

    # Aujourd'hui n'est observé que jusqu'à la dernière heure du fichier Météo-France :
    # on complète les heures suivantes de la journée avec la prévision ARPEGE.
    reste_du_jour = prevue_horaire[(prevue_horaire.index > derniere_heure_pluie)
                                   & (prevue_horaire.index.normalize() == aujourd_hui)].sum()
    observee = observee.reindex(pd.date_range(observee.index.min(), aujourd_hui, freq="D"))
    observee.loc[aujourd_hui] = observee.loc[aujourd_hui].fillna(0).add(reste_du_jour, fill_value=0)
    pluie = crue_j3.pluie_par_groupe(observee)
    pluie_aujourdhui_completee = {"Orbieu": pluie.loc[aujourd_hui, "pluie_orbieu_moy"],
                                  "Aude": pluie.loc[aujourd_hui, "pluie_aude_moy"]}
    # Prévision journalière pour les jours suivants
    prevue = crue_j3.pluie_par_groupe(
        prevue_horaire.groupby(prevue_horaire.index.normalize()).sum(min_count=1))

    jeu, _ = crue_j3.calculer_indices(debits, pluie)
    ligne = jeu.loc[[aujourd_hui]].copy()
    # Pluie à venir : prévision ARPEGE pour J+1 et le cumul J+1 à J+3
    demain = [aujourd_hui + timedelta(days=k) for k in range(1, crue_j3.HORIZON_JOURS + 1)]
    for nom in ["orbieu", "aude"]:
        ligne[f"pluie_{nom}_future_1j"] = prevue[f"pluie_{nom}_moy"].get(demain[0])
        ligne[f"pluie_{nom}_future_3j"] = prevue[f"pluie_{nom}_moy"].reindex(demain).sum(min_count=1)

    # Choix du modèle selon les stations qui transmettent aujourd'hui
    stations_vides = [s for s in crue_j3.STATIONS_DEBIT.values() if pd.isna(ligne[f"{s}_qmax"].iloc[0])]
    presentes = tuple(s for s in crue_j3.STATIONS_DEBIT.values() if s not in stations_vides)
    choisi = entrainer_pour(presentes)
    seuil = choisi["seuil"]
    probabilite = float(choisi["modele"].predict_proba(ligne[choisi["indices"]])[:, 1][0])
    return {
        "jour": aujourd_hui.date(),
        "probabilite": probabilite,
        "alerte": probabilite >= 0.5,
        "seuil": seuil,
        "debit_st_marcel": ligne["st_marcel_qmax"].iloc[0],
        "pluie_7j": {"Orbieu": ligne["pluie_orbieu_7j"].iloc[0], "Aude": ligne["pluie_aude_7j"].iloc[0]},
        "pluie_aujourdhui": pluie_aujourdhui_completee,
        "pluie_prevue_3j": {"Orbieu": ligne["pluie_orbieu_future_3j"].iloc[0],
                            "Aude": ligne["pluie_aude_future_3j"].iloc[0]},
        "prevision_par_jour": prevue.reindex(demain)[["pluie_orbieu_moy", "pluie_aude_moy"]].round(1),
        # Prévision ARPEGE heure par heure : sert seulement à la comparaison avec AROME (affichage)
        "prevision_horaire": prevue_horaire,
        "stations_sans_donnees_du_jour": stations_vides,
        "stations_utilisees": list(presentes),
        "scores_modele": choisi["scores"],
        "fraicheur_stations": fraicheur,
        "derniere_heure_pluie_utc": derniere_heure_pluie,
    }


if __name__ == "__main__":
    resultat = calculer()
    for cle, valeur in resultat.items():
        print(f"{cle} : {valeur}")
