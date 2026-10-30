"""Collecteur Météo-France AROME : pluie prévue heure par heure, jusqu'à environ 2 jours.

Source : portail des API de Météo-France (https://portail-api.meteofrance.fr),
API « AROME », service WCS. Gratuit mais avec une clé personnelle, rangée dans
le fichier .env (ligne METEOFRANCE_API_KEY=...), jamais versionnée.

AROME, c'est quoi ? Le modèle de prévision « fine échelle » de Météo-France :
une maille d'environ 1 km (contre une dizaine pour ARPEGE), bien meilleur pour
les orages et les pluies cévenoles, mais il ne voit pas loin : 51 heures au
maximum (calculs de 0 h, 6 h, 12 h et 18 h UTC). Il ne couvre donc PAS J+3 :
c'est un complément d'ARPEGE pour aujourd'hui, demain et après-demain.

Comment marche le service WCS (Web Coverage Service) :
- GetCapabilities : la liste de toutes les « couvertures » disponibles. Une
  couverture = une variable pour un calcul (« run ») donné, par exemple
  TOTAL_PRECIPITATION__GROUND_OR_WATER_SURFACE___2026-10-04T00.00.00Z_PT1H
  (pluie totale cumulée sur 1 heure, calcul du 4 octobre à 0 h UTC) ;
- GetCoverage : une image (GeoTIFF) de la variable pour UNE heure d'échéance,
  sur le rectangle demandé. Il faut donc une requête par heure (51 requêtes).
Le service limite à 50 requêtes par minute : on attend un peu entre deux.

Ce script :
1. lit les coordonnées des pluviomètres du modèle J+3 (comme collecte/open_meteo.py) ;
2. trouve le calcul AROME le plus récent qui va jusqu'à 51 heures ;
3. télécharge la pluie heure par heure sur un rectangle autour des pluviomètres,
   puis lit la valeur du point de grille le plus proche de chaque pluviomètre ;
4. enregistre dans data/brut/meteofrance_arome/ : les points et les prévisions
   (indicateur pluie_prevue_arome_mm), au format commun.

Lancement, depuis le dossier LendMain (environ 1 minute) :
    .venv/bin/python collecte/meteofrance_arome.py
Rattrapage des calculs encore proposés par Météo-France et pas encore archivés
(environ 1 minute par calcul) :
    .venv/bin/python collecte/meteofrance_arome.py --rattrapage

Rattrapage, ce qui est possible (honnêtement) : la documentation du portail
Météo-France ne promet pas de durée de conservation des anciens calculs. En
pratique, GetCapabilities liste seulement les calculs récents (de l'ordre de
quelques jours, à vérifier sur le Mac avec --lister). Le rattrapage ne peut donc
combler qu'un trou de quelques jours : au-delà, la prévision est perdue.
Le script ne suppose rien : il prend exactement ce que GetCapabilities annonce.

Bon à savoir :
- les heures sont en temps universel (UTC) ; comme pour les pluviomètres, la
  valeur à 14h est la pluie prévue entre 13h et 14h ;
- le nom du fichier de mesures contient l'heure du calcul AROME utilisé.
"""

import argparse
import re
import struct
import sys
import time

import numpy as np
import pandas as pd
import requests

from commun import DOSSIER_BRUT, RACINE, enregistrer, lire_cle_api, maintenant_utc, verifier_format_mesures

URL_WCS = ("https://public-api.meteofrance.fr/public/arome/1.0/wcs/"
           "MF-NWP-HIGHRES-AROME-001-FRANCE-WCS")  # grille à 0,01° (environ 1 km)
VARIABLE = "TOTAL_PRECIPITATION__GROUND_OR_WATER_SURFACE"
SOURCE = "meteofrance_arome"
CODE_RISQUE = "inondation"
HEURES_DES_GRANDS_CALCULS = (0, 6, 12, 18)  # ces calculs vont jusqu'à 51 h (les autres 21 h)
ECHEANCE_MAX_H = 51
MARGE_DEG = 0.05  # marge autour des pluviomètres pour le rectangle demandé (environ 5 km)
PAUSE_S = 1.3     # 50 requêtes par minute au maximum -> une toutes les 1,2 s


def appeler(operation, params, essais=4):
    """Appelle le service WCS de Météo-France avec la clé (en-tête « apikey »).

    En cas de trop nombreuses requêtes (code 429) ou de coupure réseau, on
    attend et on réessaie. La clé n'est jamais affichée.
    """
    entetes = {"apikey": lire_cle_api("METEOFRANCE_API_KEY")}
    params = {"service": "WCS", "version": "2.0.1", **params}
    for essai in range(1, essais + 1):
        try:
            reponse = requests.get(f"{URL_WCS}/{operation}", params=params, headers=entetes, timeout=60)
            if reponse.status_code == 200:
                return reponse
            if reponse.status_code in (401, 403):
                raise RuntimeError("Clé Météo-France refusée (expirée, ou API AROME non souscrite "
                                   "sur portail-api.meteofrance.fr)")
            print(f"  Réponse {reponse.status_code}, essai {essai}/{essais}")
        except requests.RequestException as erreur:
            print(f"  Erreur réseau ({erreur.__class__.__name__}), essai {essai}/{essais}")
        time.sleep(10 * essai)  # le quota se libère au bout d'une minute
    raise RuntimeError(f"Météo-France AROME ne répond pas ({operation})")


def calculs_disponibles(texte=None):
    """Tous les « grands » calculs AROME (0, 6, 12, 18 h UTC) encore proposés, du plus ancien au plus récent.

    On lit la liste des couvertures (GetCapabilities, environ 2 Mo) et on garde
    celles de la pluie cumulée sur 1 heure (suffixe _PT1H).
    texte : réponse déjà téléchargée (utile pour les tests avec un faux texte).
    """
    if texte is None:
        texte = appeler("GetCapabilities", {"language": "fre"}).text
    motif = rf"{VARIABLE}___(\d{{4}}-\d\d-\d\dT\d\d)\.00\.00Z_PT1H<"
    calculs = sorted(pd.Timestamp(t, tz="UTC") for t in set(re.findall(motif, texte)))
    return [c for c in calculs if c.hour in HEURES_DES_GRANDS_CALCULS]


def dernier_calcul():
    """Heure (UTC) du calcul AROME le plus récent qui va jusqu'à 51 heures."""
    grands = calculs_disponibles()
    if not grands:
        raise RuntimeError("Aucun calcul AROME disponible pour la pluie")
    return grands[-1]


def deja_archive(calcul):
    """Vrai si un fichier non vide existe déjà pour ce calcul (pour ne pas le refaire)."""
    dossier = DOSSIER_BRUT / SOURCE
    motif = f"mesures_calcul{calcul:%Y%m%d%H}_*.csv.gz"
    return any(f.stat().st_size > 0 for f in dossier.glob(motif))


def lire_geotiff(contenu):
    """Lit le GeoTIFF renvoyé par Météo-France : un tableau de nombres + sa position.

    Le fichier n'est pas compressé et contient des nombres à virgule sur 64 bits,
    que Pillow ne sait pas ouvrir. On lit donc nous-mêmes l'en-tête TIFF (une
    liste d'« étiquettes » numérotées), ce qui évite une bibliothèque de plus :
        256/257 : largeur/hauteur en pixels ; 273/279 : où sont les données ;
        33550 : taille d'un pixel en degrés ; 33922 : coordonnées du coin haut-gauche.
    Renvoie (tableau lignes x colonnes, longitude du coin, latitude du coin, pas en degrés).
    """
    tailles = {3: ("H", 2), 4: ("I", 4), 12: ("d", 8)}  # type TIFF -> (format struct, octets)
    debut = struct.unpack("<I", contenu[4:8])[0]
    nb = struct.unpack("<H", contenu[debut:debut + 2])[0]
    tags = {}
    for i in range(nb):
        entree = contenu[debut + 2 + 12 * i: debut + 14 + 12 * i]
        tag, typ, compte = struct.unpack("<HHI", entree[:8])
        if typ not in tailles:
            continue  # étiquettes de texte : inutiles ici
        fmt, octets = tailles[typ]
        brut = entree[8:8 + octets * compte] if octets * compte <= 4 else \
            contenu[struct.unpack("<I", entree[8:12])[0]:][:octets * compte]
        tags[tag] = struct.unpack("<" + fmt * compte, brut)
    largeur, hauteur = tags[256][0], tags[257][0]
    donnees = b"".join(contenu[o:o + n] for o, n in zip(tags[273], tags[279]))
    tableau = np.frombuffer(donnees, dtype="<f8").reshape(hauteur, largeur)
    pas = tags[33550][0]
    lon0, lat0 = tags[33922][3], tags[33922][4]
    return tableau, lon0, lat0, pas


def pluie_horaire(points, calcul):
    """Pluie prévue par AROME, heure par heure, une colonne par point (index : heure UTC).

    points : tableau avec les colonnes code_point, latitude, longitude.
    calcul : heure du calcul AROME (voir dernier_calcul).
    """
    rectangle = {
        "lat": (points["latitude"].min() - MARGE_DEG, points["latitude"].max() + MARGE_DEG),
        "long": (points["longitude"].min() - MARGE_DEG, points["longitude"].max() + MARGE_DEG),
    }
    couverture = f"{VARIABLE}___{calcul:%Y-%m-%dT%H}.00.00Z_PT1H"
    lignes = {}
    for h in range(1, ECHEANCE_MAX_H + 1):
        heure = calcul + pd.Timedelta(hours=h)
        params = {"coverageid": couverture, "format": "image/tiff",
                  "subset": [f"lat({rectangle['lat'][0]:.2f},{rectangle['lat'][1]:.2f})",
                             f"long({rectangle['long'][0]:.2f},{rectangle['long'][1]:.2f})",
                             f"time({heure:%Y-%m-%dT%H:%M:%SZ})"]}
        tableau, lon0, lat0, pas = lire_geotiff(appeler("GetCoverage", params).content)
        # Point de grille le plus proche de chaque pluviomètre (ligne = latitude, colonne = longitude)
        lig = ((lat0 - points["latitude"]) / pas).astype(int).clip(0, tableau.shape[0] - 1)
        col = ((points["longitude"] - lon0) / pas).astype(int).clip(0, tableau.shape[1] - 1)
        lignes[heure] = dict(zip(points["code_point"], tableau[lig, col].round(2)))
        time.sleep(PAUSE_S)
    pluie = pd.DataFrame.from_dict(lignes, orient="index")
    pluie.index = pluie.index.tz_localize(None) if pluie.index.tz else pluie.index
    return pluie


def mettre_au_format_commun(pluie, points, date_collecte):
    """Une ligne par point et par heure prévue."""
    longue = pluie.rename_axis("heure").reset_index().melt(
        id_vars="heure", var_name="code_point", value_name="valeur")
    insee = points.set_index("code_point")["code_insee"]
    mesures = pd.DataFrame({
        "code_risque": CODE_RISQUE,
        "source": SOURCE,
        "code_point": longue["code_point"],
        "code_insee": longue["code_point"].map(insee),
        "indicateur": "pluie_prevue_arome_mm",
        "valeur": longue["valeur"],
        "unite": "mm",
        "date_mesure": pd.to_datetime(longue["heure"], utc=True),
        "date_collecte": date_collecte,
    })
    return verifier_format_mesures(mesures)


def charger_points():
    """Pluviomètres à suivre.

    Sur le Mac : depuis data/brut/meteo (comme open_meteo.py). Ailleurs (GitHub
    Actions, où data/ n'existe pas) : depuis config/points_arome.csv, une petite
    copie versionnée (colonnes code_point, nom, latitude, longitude, altitude_m,
    code_insee) que Yann crée une fois, voir .github/workflows/archiver_arome.yml.
    """
    if list((DOSSIER_BRUT / "meteo").glob("postes_[0-9]*.csv")):
        # Import ici seulement : open_meteo charge les modèles (duckdb), inutiles sur GitHub
        from open_meteo import lire_points  # mêmes pluviomètres que pour ARPEGE
        return lire_points()
    secours = RACINE / "config" / "points_arome.csv"
    if secours.exists():
        return pd.read_csv(secours, dtype={"code_point": str, "code_insee": str})
    raise RuntimeError("Aucun fichier de pluviomètres (data/brut/meteo ou config/points_arome.csv)")


def archiver(points, calcul):
    """Télécharge et enregistre un calcul AROME. Renvoie (pluie, mesures)."""
    date_collecte = maintenant_utc()
    print(f"3/4 Téléchargement heure par heure ({ECHEANCE_MAX_H} requêtes, environ 1 minute)")
    pluie = pluie_horaire(points, calcul)

    print("4/4 Mise au format commun et enregistrement")
    mesures = mettre_au_format_commun(pluie, points, date_collecte)
    if mesures.empty or mesures["valeur"].isna().all():
        raise RuntimeError(f"Calcul {calcul:%Y%m%d%H} : aucune valeur reçue, rien n'est enregistré")
    f_mesures = enregistrer(mesures, SOURCE, f"mesures_calcul{calcul:%Y%m%d%H}", compresser=True)
    print(f"  Prévisions horaires : {len(mesures):,} -> {f_mesures.name}")
    return pluie, mesures


def main():
    parser = argparse.ArgumentParser(description="Archive la pluie prévue par AROME.")
    parser.add_argument("--rattrapage", action="store_true",
                        help="archive aussi les calculs passés encore proposés et pas encore archivés")
    parser.add_argument("--lister", action="store_true",
                        help="affiche seulement les calculs proposés (pour savoir jusqu'où remonte l'API)")
    args = parser.parse_args()

    calculs = calculs_disponibles()
    if not calculs:
        raise RuntimeError("Aucun calcul AROME disponible pour la pluie")
    if args.lister:
        print(f"{len(calculs)} calculs proposés, du {calculs[0]:%d/%m/%Y %H} h au {calculs[-1]:%d/%m/%Y %H} h UTC :")
        for c in calculs:
            print(f"  {c:%d/%m/%Y %H} h UTC" + ("  (déjà archivé)" if deja_archive(c) else ""))
        return

    points = charger_points()
    print(f"1/4 {len(points)} points (pluviomètres du modèle J+3)")
    points_a_enregistrer = points.copy()
    points_a_enregistrer["type_point"] = "prevision_arome"
    f_points = enregistrer(points_a_enregistrer, SOURCE, "points")

    if args.rattrapage:
        # Tous les calculs proposés, sauf ceux déjà archivés. Un calcul qui échoue
        # n'empêche pas les autres ; on signale l'échec à la fin (code de sortie 1).
        a_faire = [c for c in calculs if not deja_archive(c)]
        print(f"2/4 Rattrapage : {len(a_faire)} calcul(s) à archiver sur {len(calculs)} proposés")
        echecs = []
        for c in a_faire:
            print(f"--- Calcul du {c:%d/%m/%Y %H} h UTC")
            try:
                archiver(points, c)
            except Exception as erreur:  # on continue avec le calcul suivant
                print(f"  ÉCHEC : {erreur}")
                echecs.append(c)
        print(f"\nBilan : {len(a_faire) - len(echecs)} archivé(s), {len(echecs)} échec(s)")
        if echecs:
            sys.exit(1)
        return

    calcul = calculs[-1]
    print(f"2/4 Calcul AROME le plus récent : {calcul:%d/%m/%Y %H:%M} UTC")
    if deja_archive(calcul):
        print("  Déjà archivé : rien à faire.")
        return
    pluie, mesures = archiver(points, calcul)

    print("\nBilan")
    print(f"  Points : {len(points)} -> {f_points.name}")
    print(f"  Période : du {mesures['date_mesure'].min()} au {mesures['date_mesure'].max()}")
    noms = points.set_index("code_point")["nom"]
    par_jour = pluie.groupby(pluie.index.normalize()).sum().T.round(1)
    par_jour.index = par_jour.index.map(noms)
    par_jour.columns = [f"{j:%d/%m}" for j in par_jour.columns]
    print("  Pluie prévue par jour (mm, jours UTC, le premier et le dernier sont incomplets) :")
    print(par_jour.to_string())


if __name__ == "__main__":
    main()
