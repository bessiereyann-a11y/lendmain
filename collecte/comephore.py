"""Collecteur Coméphore : pluie tombée heure par heure, en mailles de 1 km (Météo-France).

Source : https://www.data.gouv.fr/datasets/reanalyses-comephore/ (gratuit, licence ouverte).
Coméphore est une « réanalyse » : Météo-France combine après coup les radars et
les pluviomètres pour estimer la pluie de chaque heure sur chaque km² de France.
Archive depuis 1997, un fichier par mois (environ 220 Mo), publié avec 2 mois de retard.

Ce script, pour chaque mois demandé :
1. télécharge l'archive du mois (un fichier .tar contenant une image par heure) ;
2. garde uniquement les images de pluie (RR) et, dans chacune, le rectangle qui
   couvre l'Aude, l'Hérault et les montagnes en amont de leurs rivières ;
3. enregistre ce rectangle, heure par heure, dans un seul fichier compressé
   data/brut/comephore/zone_AAAAMM.npz (quelques Mo au lieu de 220) ;
4. supprime l'archive téléchargée. Le disque ne garde donc jamais plus d'un mois brut.

Un mois déjà traité est sauté : on peut arrêter et relancer le script sans tout refaire.

Lancement, depuis le dossier LendMain (plusieurs heures : environ 30 Go à télécharger) :
    .venv/bin/python collecte/comephore.py --depuis 2015-01 --jusqu-a 2026-08

Pour lire un mois :  pluie, heures = comephore.lire_mois(2025, 12)
    pluie : tableau [heure, ligne, colonne] en mm ; NaN = pas de donnée.
"""

import argparse
import io
import tarfile
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
from PIL import Image

from commun import journaliser_echec, requete_avec_reprise

RACINE = Path(__file__).resolve().parent.parent
DOSSIER = RACINE / "data" / "brut" / "comephore"
URL = ("https://meteofrance.s3.sbg.io.cloud.ovh.net/data/synchro_ftp/"
       "REANALYSES/COMEPHORE/H_COMEPHORE_{annee}{mois:02d}.tar")

# --- Grille Coméphore -------------------------------------------------------
# Lue dans les étiquettes des fichiers GeoTIFF : projection stéréographique
# polaire (pôle Nord, échelle vraie à 45° N, méridien 0°), ellipsoïde WGS84,
# 1 536 × 1 536 mailles de 1 000 m. Coin en haut à gauche en (X0, Y0).
A, F = 6378137.0, 1 / 298.257223563
E = np.sqrt(F * (2 - F))
X0, Y0, PAS = -619652.0740559181, -3526818.337931887, 1000.0
PAS_DE_DONNEE = 65535  # valeur des mailles sans mesure
DIXIEMES = 10          # les valeurs sont stockées en dixièmes de mm

# Rectangle gardé (en degrés) : Aude, Hérault et l'amont de leurs rivières
# (Pyrénées pour l'Aude, Montagne Noire et Cévennes pour l'Orb et l'Hérault).
LAT_MIN, LAT_MAX = 42.55, 44.20
LON_MIN, LON_MAX = 1.60, 4.30


def _t(phi):
    return np.tan(np.pi / 4 - phi / 2) / ((1 - E * np.sin(phi)) / (1 + E * np.sin(phi))) ** (E / 2)


def vers_grille(lat, lon):
    """Coordonnées (lignes, colonnes) dans la grille de France entière, en nombres décimaux.

    Formules de la projection stéréographique polaire (Snyder, 1987).
    """
    phi, lam, phi_c = np.radians(lat), np.radians(lon), np.radians(45)
    m_c = np.cos(phi_c) / np.sqrt(1 - E**2 * np.sin(phi_c) ** 2)
    rho = A * m_c * _t(np.asarray(phi)) / _t(phi_c)
    x, y = rho * np.sin(lam), -rho * np.cos(lam)
    return (Y0 - y) / PAS, (x - X0) / PAS


def vers_degres(lignes, colonnes):
    """L'inverse : centre des mailles (lignes, colonnes) -> (latitude, longitude)."""
    x = X0 + (np.asarray(colonnes) + 0.5) * PAS
    y = Y0 - (np.asarray(lignes) + 0.5) * PAS
    phi_c = np.radians(45)
    m_c = np.cos(phi_c) / np.sqrt(1 - E**2 * np.sin(phi_c) ** 2)
    rho = np.hypot(x, y)
    t = rho * _t(phi_c) / (A * m_c)
    lam = np.arctan2(x, -y)
    phi = np.pi / 2 - 2 * np.arctan(t)
    for _ in range(6):  # quelques itérations suffisent pour converger
        phi = np.pi / 2 - 2 * np.arctan(t * ((1 - E * np.sin(phi)) / (1 + E * np.sin(phi))) ** (E / 2))
    return np.degrees(phi), np.degrees(lam)


def rectangle():
    """Lignes et colonnes (début, fin) du rectangle gardé dans la grille de France."""
    lats = np.array([LAT_MIN, LAT_MIN, LAT_MAX, LAT_MAX])
    lons = np.array([LON_MIN, LON_MAX, LON_MIN, LON_MAX])
    l, c = vers_grille(lats, lons)
    return int(np.floor(l.min())), int(np.ceil(l.max())) + 1, int(np.floor(c.min())), int(np.ceil(c.max())) + 1


def fichier_mois(annee, mois):
    return DOSSIER / f"zone_{annee}{mois:02d}.npz"


def traiter_mois(annee, mois):
    """Télécharge un mois, garde le rectangle, enregistre, supprime l'archive."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    archive = DOSSIER / f"H_COMEPHORE_{annee}{mois:02d}.tar"
    # La reprise couvre l'ouverture de la connexion. Une coupure pendant
    # l'écriture du gros fichier (~1 Go) relance tout le téléchargement, 3 fois au plus.
    for essai in range(1, 4):
        try:
            with requete_avec_reprise(URL.format(annee=annee, mois=mois), stream=True,
                                      timeout=120, attente_s=10) as r:
                with open(archive, "wb") as f:
                    for morceau in r.iter_content(chunk_size=1 << 20):
                        f.write(morceau)
            break
        except requests.RequestException as erreur:
            journaliser_echec(f"Coupure pendant le téléchargement Coméphore {annee}-{mois:02d} "
                              f"({type(erreur).__name__}), essai {essai}/3")
            time.sleep(10 * essai)  # comme avant : on laisse le serveur souffler
    else:
        raise RuntimeError(f"Échec du téléchargement {annee}-{mois:02d}")

    l0, l1, c0, c1 = rectangle()
    heures, images = [], []
    with tarfile.open(archive) as tar:
        for membre in tar:
            if not membre.name.endswith("_RR.gtif"):
                continue  # on ignore les fichiers de qualité et d'erreur
            image = np.array(Image.open(io.BytesIO(tar.extractfile(membre).read())))
            heures.append(Path(membre.name).name[:10])  # AAAAMMJJHH (UTC, fin de l'heure)
            images.append(image[l0:l1, c0:c1].astype(np.uint16))
    ordre = np.argsort(heures)
    np.savez_compressed(fichier_mois(annee, mois),
                        pluie=np.stack(images)[ordre], heures=np.array(heures)[ordre],
                        rectangle=np.array([l0, l1, c0, c1]))
    archive.unlink()  # on ne garde pas l'archive brute
    return len(heures)


def lire_mois(annee, mois):
    """Lit un mois traité : (pluie en mm [heure, ligne, colonne], heures en dates)."""
    d = np.load(fichier_mois(annee, mois))
    pluie = d["pluie"].astype(np.float32)
    pluie[pluie == PAS_DE_DONNEE] = np.nan
    pluie /= DIXIEMES
    heures = pd.to_datetime(d["heures"], format="%Y%m%d%H")
    return pluie, heures


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--depuis", default="2015-01", help="premier mois, AAAA-MM")
    parser.add_argument("--jusqu-a", default="2026-08", help="dernier mois, AAAA-MM")
    parser.add_argument("--parallele", type=int, default=4,
                        help="nombre de mois téléchargés en même temps (le serveur est lent par fichier)")
    args = parser.parse_args()
    mois_liste = pd.period_range(args.depuis, args.jusqu_a, freq="M")
    l0, l1, c0, c1 = rectangle()
    print(f"Rectangle gardé : {l1 - l0} lignes × {c1 - c0} colonnes (km), {len(mois_liste)} mois")
    a_faire = [p for p in mois_liste if not fichier_mois(p.year, p.month).exists()]
    print(f"  {len(mois_liste) - len(a_faire)} mois déjà faits, {len(a_faire)} à faire")

    def un_mois(p):
        debut = time.time()
        nb = traiter_mois(p.year, p.month)
        print(f"  {p} : {nb} heures, {time.time() - debut:.0f} s", flush=True)

    # Plusieurs téléchargements en parallèle : chacun est lent, mais ils s'additionnent
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=args.parallele) as groupe:
        for resultat in groupe.map(un_mois, a_faire):
            pass


if __name__ == "__main__":
    main()
