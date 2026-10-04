"""Calcule les probabilités de crue du modèle J+3 et les range dans la base.

Pour chaque jour J, la forêt aléatoire (réglages du notebook 02) donne la
probabilité que l'Aude à Saint-Marcel dépasse le seuil entre J+1 et J+3.
Deux versions :
  - sans_prevision : pluie déjà tombée et débits (tous les jours depuis 2015) ;
  - avec_prevision_arpege : en plus, la pluie prévue par ARPEGE (depuis le
    21/01/2024, quand les prévisions archivées existent).
Le modèle apprend sur 2015-2022 : les probabilités de cette période sont donc
flatteuses (le modèle connaît déjà la réponse). Seule la période « test »
(2023 et après) montre la vraie qualité. La colonne « periode » le rappelle.

Résultat : table predictions_crue de data/lendmain.duckdb, puis export des vues
du dashboard. À relancer après chaque charger_duckdb.py (qui recrée la base).

Lancement, depuis le dossier LendMain :
    .venv/bin/python modeles/predire_j3.py
"""

import sys
from pathlib import Path

import duckdb
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

import crue_j3

RACINE = Path(__file__).resolve().parent.parent
sys.path.append(str(RACINE / "nettoyage"))
import exporter_dashboard  # noqa: E402

FIN_APPRENTISSAGE = "2023-01-01"
SEUIL_ALERTE = 0.5


def foret():
    """Même forêt aléatoire que dans les notebooks 02 à 04."""
    return RandomForestClassifier(n_estimators=300, min_samples_leaf=5,
                                  class_weight="balanced", random_state=0, n_jobs=-1)


def main():
    jeu_complet, qmax_cible = crue_j3.construire_jeu()
    seuil = qmax_cible[qmax_cible.index < FIN_APPRENTISSAGE].dropna().quantile(0.99)

    avec_obs = crue_j3.ajouter_pluie_parfaite(jeu_complet)   # pour apprendre
    avec_prev = crue_j3.ajouter_pluie_prevue(jeu_complet)    # pour prédire
    indices_sans = crue_j3.colonnes_indices(crue_j3.ajouter_cible(jeu_complet, seuil))
    indices_avec = crue_j3.colonnes_indices(crue_j3.ajouter_cible(avec_obs, seuil))
    futures = [c for c in indices_avec if c not in indices_sans]

    app = crue_j3.ajouter_cible(avec_obs, seuil)
    app = app[app.index < FIN_APPRENTISSAGE].dropna(subset=futures)
    modele_sans = foret().fit(app[indices_sans], app["crue_3j"])
    modele_avec = foret().fit(app[indices_avec], app["crue_3j"])

    morceaux = []
    # Version sans prévision : tous les jours où au moins un débit est connu
    jours = jeu_complet.dropna(subset=["st_marcel_qmax"]).index
    morceaux.append(pd.DataFrame({
        "jour": jours, "version": "sans_prevision",
        "probabilite": modele_sans.predict_proba(jeu_complet.loc[jours, indices_sans])[:, 1]}))
    # Version avec prévisions : seulement les jours où les prévisions J+1 à J+3 existent
    jours = avec_prev.dropna(subset=futures + ["st_marcel_qmax"]).index
    morceaux.append(pd.DataFrame({
        "jour": jours, "version": "avec_prevision_arpege",
        "probabilite": modele_avec.predict_proba(avec_prev.loc[jours, indices_avec])[:, 1]}))

    predictions = pd.concat(morceaux, ignore_index=True)
    predictions["code_point"] = crue_j3.STATION_CIBLE
    predictions["alerte"] = predictions["probabilite"] >= SEUIL_ALERTE
    predictions["seuil_m3s"] = round(seuil, 1)
    predictions["periode"] = predictions["jour"].lt(FIN_APPRENTISSAGE).map(
        {True: "apprentissage", False: "test"})
    predictions["jour"] = predictions["jour"].dt.date
    predictions = predictions[["code_point", "jour", "version", "probabilite",
                               "alerte", "seuil_m3s", "periode"]]

    con = duckdb.connect(str(crue_j3.BASE))
    con.execute("DELETE FROM predictions_crue")
    con.execute("INSERT INTO predictions_crue SELECT * FROM predictions")
    print(f"Seuil : {seuil:.0f} m³/s · {len(predictions):,} probabilités enregistrées")
    print(con.sql("""SELECT version, periode, count(*) AS jours, sum(alerte::INT) AS jours_en_alerte,
                            min(jour) AS du, max(jour) AS au
                     FROM predictions_crue GROUP BY ALL ORDER BY version, periode""").df().to_string(index=False))
    exporter_dashboard.main(con)
    con.close()


if __name__ == "__main__":
    main()
