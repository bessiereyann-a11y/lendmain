"""Collecteur relief : altitude au centre de chaque maille Coméphore de la zone (1 km).

Source : service de calcul altimétrique de l'IGN (Géoplateforme,
https://geoservices.ign.fr/documentation/services/services-geoplateforme/altimetrie),
gratuit, sans clé, qui renvoie l'altitude du RGE ALTI (modèle numérique de terrain
de l'IGN) pour une liste de points. (L'API d'Open-Meteo a été essayée d'abord,
mais elle compte chaque point comme une requête : limite atteinte très vite.)

À quoi ça sert : connaître la pente pour savoir où va l'eau qui tombe sur chaque
maille, et donc reconstituer le bassin versant en amont de chaque commune
(modeles/bassins.py).

Ce script enregistre data/brut/relief/altitude_zone.npz : un tableau d'altitudes
de la même taille que le rectangle Coméphore (collecte/comephore.py).
Environ 230 requêtes de 200 points, quelques minutes.

Lancement, depuis le dossier LendMain :
    .venv/bin/python collecte/relief.py
"""

import time

import numpy as np
import requests

import comephore

URL = "https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json"
RESSOURCE = "ign_rge_alti_wld"
DOSSIER = comephore.RACINE / "data" / "brut" / "relief"
PAR_REQUETE = 200  # points par requête (adresse web de taille raisonnable)
SANS_VALEUR = -99999  # valeur renvoyée en mer ou hors couverture


def main():
    l0, l1, c0, c1 = comephore.rectangle()
    lignes, colonnes = np.mgrid[l0:l1, c0:c1]
    lat, lon = comephore.vers_degres(lignes.ravel(), colonnes.ravel())
    altitudes = np.full(lat.size, np.nan)
    print(f"{lat.size} mailles, {int(np.ceil(lat.size / PAR_REQUETE))} requêtes", flush=True)
    for debut in range(0, lat.size, PAR_REQUETE):
        fin = debut + PAR_REQUETE
        params = {"lat": "|".join(f"{x:.5f}" for x in lat[debut:fin]),
                  "lon": "|".join(f"{x:.5f}" for x in lon[debut:fin]),
                  "resource": RESSOURCE, "zonly": "true"}
        for essai in range(1, 5):
            try:
                r = requests.get(URL, params=params, timeout=60)
                if r.status_code == 200:
                    altitudes[debut:fin] = r.json()["elevations"]
                    break
                print(f"  Réponse {r.status_code} : {r.text[:100]}")
            except requests.RequestException as erreur:
                print(f"  Erreur réseau ({erreur})")
            time.sleep(10 * essai)
        time.sleep(0.15)  # on reste poli avec le service gratuit
        if debut // PAR_REQUETE % 40 == 0:
            print(f"  {fin} / {lat.size}", flush=True)
    altitudes[altitudes < -500] = np.nan  # mer ou hors couverture (valeurs comme -99999) : pas d'altitude
    DOSSIER.mkdir(parents=True, exist_ok=True)
    chemin = DOSSIER / "altitude_zone.npz"
    np.savez_compressed(chemin, altitude=altitudes.reshape(lignes.shape), rectangle=np.array([l0, l1, c0, c1]))
    print(f"Enregistré : {chemin} (altitude de {np.nanmin(altitudes):.0f} à {np.nanmax(altitudes):.0f} m)")


if __name__ == "__main__":
    main()
