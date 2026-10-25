"""Collecteur OpenStreetMap : gués et routes signalées inondables (Aude, Hérault).

Pourquoi OpenStreetMap ? Il n'existe pas (octobre 2026) de jeu de données
ouvert des départements sur les routes submersibles ou les radiers, et la
BD TOPO de l'IGN a une case « Gué ou radier » presque jamais remplie
(1 seul objet trouvé sur l'Aude). Les contributeurs d'OpenStreetMap, eux,
ont noté environ 3 000 gués sur les deux départements.

Ce qu'on récupère :
  - ford=*        : gué (la route ou le chemin traverse le cours d'eau à même le lit) ;
  - flood_prone=yes : tronçon de route connu pour être inondé (route submersible).

Licence : ODbL, il faut citer « © les contributeurs d'OpenStreetMap ».

Quota : le serveur public Overpass demande moins de 10 000 requêtes et 1 Go
par jour (divisés par 100 pour un usage régulier). Ce script fait UNE seule
requête (environ 1 Mo) : on peut le relancer une fois par mois sans souci.

Sortie : data/brut/osm/gues_routes_inondables.csv (une ligne par objet,
avec un point représentatif : le point lui-même ou le centre du tronçon).

Lancement, depuis le dossier LendMain :
    .venv/bin/python collecte/osm_gues.py
"""

import time

import pandas as pd
import requests

from commun import DOSSIER_BRUT, lire_config, maintenant_utc

URL = "https://overpass-api.de/api/interpreter"
# Overpass demande qu'on se présente (nom de l'application)
ENTETES = {"User-Agent": "Lendmain (projet portfolio, données inondation Aude/Hérault)"}
DOSSIER = DOSSIER_BRUT / "osm"


def requete_overpass(departements):
    """Construit la requête Overpass (langage propre à Overpass, voir son wiki).

    `area[...]` désigne les départements par leur code INSEE ; `out tags center`
    renvoie les étiquettes et un point central pour les tronçons (way).
    """
    codes = "|".join(departements)
    return f"""
    [out:json][timeout:180];
    area["ref:INSEE"~"^({codes})$"]["admin_level"="6"]->.dep;
    (
      node["ford"]["ford"!="no"](area.dep);
      way["ford"]["ford"!="no"](area.dep);
      way["flood_prone"="yes"](area.dep);
    );
    out tags center;
    """


def telecharger(requete):
    """Envoie la requête, avec quelques nouvelles tentatives si le serveur est chargé."""
    for essai in range(1, 5):
        try:
            r = requests.post(URL, data={"data": requete}, headers=ENTETES, timeout=240)
            if r.status_code == 200:
                return r.json()["elements"]
            # 429 = trop de requêtes, 504 = serveur surchargé : on attend
            print(f"  Réponse {r.status_code}, nouvel essai dans {30 * essai} s")
        except requests.RequestException as erreur:
            print(f"  Erreur réseau ({erreur}), nouvel essai dans {30 * essai} s")
        time.sleep(30 * essai)
    raise RuntimeError("Overpass ne répond pas, réessayer plus tard.")


def en_tableau(elements):
    """Transforme la réponse d'Overpass en tableau pandas, une ligne par objet."""
    lignes = []
    for el in elements:
        etiquettes = el.get("tags", {})
        # Un point (node) a lat/lon ; un tronçon (way) a un centre
        position = el if el["type"] == "node" else el.get("center", {})
        if "lat" not in position:
            continue
        if etiquettes.get("ford", "no") != "no":
            nature = "gue"
        else:
            nature = "route_inondable"
        lignes.append({
            "osm_id": f"{el['type']}/{el['id']}",
            "nature": nature,
            "latitude": position["lat"],
            "longitude": position["lon"],
            "type_voie": etiquettes.get("highway"),       # track, residential, primary...
            "nom": etiquettes.get("name"),
            "detail_gue": etiquettes.get("ford"),          # yes, stepping_stones...
            "cours_d_eau": etiquettes.get("waterway"),
        })
    return pd.DataFrame(lignes)


def main():
    departements = lire_config()["departements"]
    print(f"Téléchargement des gués et routes inondables OpenStreetMap ({', '.join(departements)})")
    df = en_tableau(telecharger(requete_overpass(departements)))
    df["date_collecte"] = maintenant_utc()
    DOSSIER.mkdir(parents=True, exist_ok=True)
    chemin = DOSSIER / "gues_routes_inondables.csv"
    df.to_csv(chemin, index=False)
    print(f"Enregistré : {chemin}")
    print(df["nature"].value_counts().to_string())


if __name__ == "__main__":
    main()
