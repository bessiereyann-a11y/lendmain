"""« Mon trajet » : repérer les points inondables sur les trajets habituels d'un foyer.

Le foyer décrit ses trajets (maison -> école, maison -> travail) dans
config/trajets.yaml. Pour chaque trajet, ce module :
  1. trouve les coordonnées des adresses (géocodage IGN) ;
  2. calcule l'itinéraire en voiture ou à pied (calcul d'itinéraire IGN) ;
  3. repère les points de vigilance le long du trajet :
     - gués et routes signalées inondables dans OpenStreetMap
       (collecte/osm_gues.py doit avoir été lancé avant) ;
     - franchissements de cours d'eau sans pont (BD TOPO de l'IGN) :
       la route passe au niveau du ruisseau, souvent un radier ou une buse
       qui peut être submergé en cas d'orage ;
     - passages dans une zone inondable cartographiée (Géorisques,
       territoires à risque important d'inondation, TRI) ;
  4. compare deux variantes d'itinéraire (le plus rapide et le plus court)
     pour proposer celle qui évite le plus de points (plan de repli).

Les conseils à afficher sont dans reco/conseils_trajet.csv (sources officielles).

Services utilisés, tous gratuits et sans clé, avec leurs limites (par adresse IP) :
  - géocodage IGN : 50 requêtes/s ; calcul d'itinéraire IGN : 10 requêtes/s ;
  - WFS IGN (BD TOPO) : 30 requêtes/s ; WFS Géorisques : pas de limite publiée,
    on reste très en dessous (quelques requêtes par trajet).
  Au-delà, l'IGN renvoie une erreur 429 et bloque 5 secondes : on fait donc
  une pause de 0,15 s entre deux requêtes (moins de 7 par seconde).

Limites à garder en tête (à dire à l'utilisateur) :
  - un point repéré n'est pas forcément dangereux, et un point dangereux peut
    manquer (OpenStreetMap est rempli par des bénévoles, la BD TOPO peut se
    tromper sur les ponts) : c'est une aide pour regarder son trajet, pas une
    garantie ;
  - les zones TRI ne couvrent que les secteurs les plus peuplés (Narbonne,
    Carcassonne, Béziers-Agde, Montpellier-Lunel-Sète...) ;
  - les consignes des autorités priment toujours.

Lancement, depuis le dossier LendMain :
    .venv/bin/python modeles/mon_trajet.py
Résultat dans data/propre/trajets/ : points_vigilance.csv, resume_trajets.csv,
un fichier GPX par trajet (trajet_1.gpx...), et un résumé à l'écran.
Une page web permet aussi de saisir un trajet : app/mon_trajet.py.
"""

import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests
import yaml
from matplotlib.path import Path as Contour  # sert à tester si un point est dans un polygone

RACINE = Path(__file__).resolve().parent.parent
FICHIER_TRAJETS = RACINE / "config" / "trajets.yaml"
FICHIER_GUES = RACINE / "data" / "brut" / "osm" / "gues_routes_inondables.csv"
FICHIER_CONSEILS = RACINE / "reco" / "conseils_trajet.csv"
DOSSIER_SORTIE = RACINE / "data" / "propre" / "trajets"

URL_GEOCODAGE = "https://data.geopf.fr/geocodage/search"
URL_ITINERAIRE = "https://data.geopf.fr/navigation/itineraire"
URL_WFS_IGN = "https://data.geopf.fr/wfs/ows"
URL_WFS_GEORISQUES = "https://www.georisques.gouv.fr/services"

PAUSE = 0.15            # secondes entre deux requêtes (voir les limites plus haut)
RAYON_GUE_M = 30        # un gué OSM à moins de 30 m de l'itinéraire est sur le trajet
PAS_DENSIFIER_M = 20    # on ajoute un point tous les 20 m le long du trajet
LONGUEUR_MORCEAU_M = 3000  # on interroge la BD TOPO par morceaux de 3 km de trajet

# Zones inondables Géorisques (débordement de cours d'eau, couches « ALEA_SYNT_01 »).
# Scénario fréquent (crue d'environ 10 à 30 ans), moyen (environ 100 ans), extrême (environ 1000 ans).
SCENARIOS_TRI = [
    ("ALEA_SYNT_01_01FOR_FXX", "zone_inondable_frequente",
     "dès une crue fréquente (environ tous les 10 à 30 ans)"),
    ("ALEA_SYNT_01_02MOY_FXX", "zone_inondable_moyenne",
     "à partir d'une crue moyenne (environ centennale)"),
    ("ALEA_SYNT_01_04FAI_FXX", "zone_inondable_extreme",
     "seulement en crue extrême (environ millénale)"),
]

# Ordre d'affichage et niveau de vigilance de chaque type de point
NIVEAUX = {
    "gue": "fort",
    "route_inondable": "fort",
    # Moyen et pas fort : la BD TOPO ne dessine pas les petites buses sous les routes,
    # donc beaucoup de ces passages sont en fait des buses qui ne débordent qu'en forte crue
    "franchissement_sans_pont": "moyen",
    "zone_inondable_frequente": "fort",
    "zone_inondable_moyenne": "moyen",
    "zone_inondable_extreme": "faible",
}

session = requests.Session()
session.headers["User-Agent"] = "Lendmain (projet portfolio, inondation Aude/Hérault)"


# ---------------------------------------------------------------------------
# Outils réseau
# ---------------------------------------------------------------------------

def appeler(url, params, essais=4, vide_possible=False):
    """GET avec pause de politesse et nouvelles tentatives (erreur 429 ou réseau).

    vide_possible : le WFS de Géorisques renvoie une réponse vide (pas du JSON)
    quand il n'y a aucun objet dans le rectangle ; on la traduit en « aucun objet ».
    """
    for essai in range(1, essais + 1):
        time.sleep(PAUSE)
        try:
            r = session.get(url, params=params, timeout=120)
            if r.status_code == 200:
                if vide_possible and not r.text.strip():
                    return {"features": []}
                return r.json()
            print(f"  Réponse {r.status_code} de {url} : {r.text[:120]}")
        except requests.RequestException as erreur:
            print(f"  Erreur réseau ({erreur})")
        time.sleep(6 * essai)  # l'IGN bloque 5 s après un dépassement
    raise RuntimeError(f"Le service {url} ne répond pas, réessayer plus tard.")


# ---------------------------------------------------------------------------
# Étapes 1 et 2 : adresses et itinéraire
# ---------------------------------------------------------------------------

def geocoder(adresse):
    """Renvoie (longitude, latitude, libellé trouvé) pour une adresse ou un lieu.

    On garde le premier résultat, on affiche le libellé pour que l'utilisateur
    vérifie que c'est bien le bon endroit (le géocodage peut se tromper).
    """
    reponse = appeler(URL_GEOCODAGE, {"q": adresse, "limit": 1})
    if not reponse["features"]:
        raise ValueError(f"Adresse introuvable : {adresse}")
    f = reponse["features"][0]
    lon, lat = f["geometry"]["coordinates"]
    return lon, lat, f["properties"]["label"]


def itineraire(depart, arrivee, profil="car", optimisation="fastest"):
    """Calcule un itinéraire IGN (ressource bdtopo-osrm).

    depart, arrivee : (longitude, latitude)
    profil : "car" (voiture) ou "pedestrian" (à pied)
    optimisation : "fastest" (le plus rapide) ou "shortest" (le plus court)
    Renvoie un dictionnaire : coordonnées (tableau N x 2 lon/lat), distance en m, durée en s.
    """
    params = {
        "resource": "bdtopo-osrm",
        "start": f"{depart[0]},{depart[1]}",
        "end": f"{arrivee[0]},{arrivee[1]}",
        "profile": profil,
        "optimization": optimisation,
        "geometryFormat": "geojson",
        "getSteps": "false",
        "distanceUnit": "meter",
        "timeUnit": "second",
    }
    r = appeler(URL_ITINERAIRE, params)
    return {
        "coords": np.array(r["geometry"]["coordinates"]),
        "distance_m": r["distance"],
        "duree_s": r["duration"],
        "profil": profil,
        "optimisation": optimisation,
    }


# ---------------------------------------------------------------------------
# Géométrie simple, sans bibliothèque spécialisée
# ---------------------------------------------------------------------------
# Sur quelques dizaines de kilomètres, on peut assimiler la Terre à un plan :
# 1 degré de latitude = 111,32 km, 1 degré de longitude = 111,32 km x cos(latitude).
# L'erreur est de quelques mètres, largement suffisante ici.

def vers_metres(lon, lat, lat0):
    """Convertit des degrés en mètres (x vers l'est, y vers le nord)."""
    return (np.asarray(lon) * 111_320 * np.cos(np.radians(lat0)),
            np.asarray(lat) * 111_320)


def densifier(coords, pas_m=PAS_DENSIFIER_M):
    """Ajoute des points le long du trajet (un tous les `pas_m` mètres).

    Renvoie les coordonnées densifiées (lon/lat) et, pour chacune, la distance
    parcourue depuis le départ en km (le « point kilométrique »).
    """
    lat0 = coords[:, 1].mean()
    x, y = vers_metres(coords[:, 0], coords[:, 1], lat0)
    points, km = [], []
    parcouru = 0.0
    for i in range(len(coords) - 1):
        longueur = np.hypot(x[i + 1] - x[i], y[i + 1] - y[i])
        n = max(1, int(np.ceil(longueur / pas_m)))
        for t in np.arange(n) / n:
            points.append(coords[i] + t * (coords[i + 1] - coords[i]))
            km.append((parcouru + t * longueur) / 1000)
        parcouru += longueur
    points.append(coords[-1])
    km.append(parcouru / 1000)
    return np.array(points), np.array(km)


def distance_au_trajet(lon, lat, trajet, km_trajet):
    """Pour chaque point (lon, lat), distance au trajet densifié (m) et point kilométrique.

    Le trajet est densifié tous les 20 m : la distance au plus proche de ses
    points suffit (erreur maximale d'une dizaine de mètres).
    """
    lat0 = trajet[:, 1].mean()
    tx, ty = vers_metres(trajet[:, 0], trajet[:, 1], lat0)
    px, py = vers_metres(lon, lat, lat0)
    distances = np.hypot(px[:, None] - tx[None, :], py[:, None] - ty[None, :])
    plus_proche = distances.argmin(axis=1)
    return distances.min(axis=1), km_trajet[plus_proche]


def intersections(trajet, lignes):
    """Points où le trajet coupe une ligne (ex. un cours d'eau).

    trajet : tableau N x 2 (lon, lat) ; lignes : liste de tableaux M x 2.
    Renvoie une liste de (indice de la ligne, lon, lat, indice du segment du trajet).
    Méthode : pour chaque couple de segments, on résout l'équation des deux
    droites et on garde la solution si elle tombe à l'intérieur des deux segments.
    """
    lat0 = trajet[:, 1].mean()
    ax, ay = vers_metres(trajet[:-1, 0], trajet[:-1, 1], lat0)
    bx, by = vers_metres(trajet[1:, 0], trajet[1:, 1], lat0)
    resultats = []
    for k, ligne in enumerate(lignes):
        cx, cy = vers_metres(ligne[:-1, 0], ligne[:-1, 1], lat0)
        dx, dy = vers_metres(ligne[1:, 0], ligne[1:, 1], lat0)
        # r = B - A (segment du trajet), s = D - C (segment du cours d'eau)
        rx, ry = (bx - ax)[:, None], (by - ay)[:, None]
        sx, sy = (dx - cx)[None, :], (dy - cy)[None, :]
        denominateur = rx * sy - ry * sx
        with np.errstate(divide="ignore", invalid="ignore"):
            t = ((cx[None, :] - ax[:, None]) * sy - (cy[None, :] - ay[:, None]) * sx) / denominateur
            u = ((cx[None, :] - ax[:, None]) * ry - (cy[None, :] - ay[:, None]) * rx) / denominateur
        i_trajet, j_ligne = np.nonzero((denominateur != 0) & (t >= 0) & (t <= 1) & (u >= 0) & (u <= 1))
        for i, ti in zip(i_trajet, t[i_trajet, j_ligne]):
            point = trajet[i] + ti * (trajet[i + 1] - trajet[i])
            resultats.append((k, point[0], point[1], i))
    return resultats


def dans_polygones(points, geometrie):
    """Masque des points (lon, lat) situés dans un polygone GeoJSON (Polygon ou MultiPolygon).

    Un polygone a un contour extérieur et parfois des trous (îlots non inondables) :
    un point est dedans s'il est dans le contour et dans aucun trou.
    """
    polygones = geometrie["coordinates"]
    if geometrie["type"] == "Polygon":
        polygones = [polygones]
    dedans = np.zeros(len(points), dtype=bool)
    for anneaux in polygones:
        exterieur = Contour(np.array(anneaux[0])[:, :2])
        masque = exterieur.contains_points(points)
        for trou in anneaux[1:]:
            masque &= ~Contour(np.array(trou)[:, :2]).contains_points(points)
        dedans |= masque
    return dedans


def boite(coords, marge_deg=0.002):
    """Rectangle englobant (lat_min, lon_min, lat_max, lon_max), avec une marge (~200 m)."""
    return (coords[:, 1].min() - marge_deg, coords[:, 0].min() - marge_deg,
            coords[:, 1].max() + marge_deg, coords[:, 0].max() + marge_deg)


def morceaux(trajet, km_trajet, longueur_m=LONGUEUR_MORCEAU_M):
    """Découpe le trajet densifié en morceaux d'environ 3 km (petites requêtes WFS)."""
    numero = (km_trajet * 1000 // longueur_m).astype(int)
    return [trajet[numero == n] for n in np.unique(numero)]


# ---------------------------------------------------------------------------
# Étape 3 : points de vigilance
# ---------------------------------------------------------------------------

def wfs_ign(couche, bbox, filtre=None):
    """Objets d'une couche BD TOPO dans un rectangle (GeoJSON, coordonnées lon/lat)."""
    lat_min, lon_min, lat_max, lon_max = bbox
    params = {
        "service": "WFS", "version": "2.0.0", "request": "GetFeature",
        "typeNames": f"BDTOPO_V3:{couche}", "outputFormat": "application/json",
        "srsName": "EPSG:4326", "count": 5000,
    }
    # Attention : dans le filtre CQL, l'ordre est longitude puis latitude
    rectangle = f"BBOX(geometrie,{lon_min},{lat_min},{lon_max},{lat_max},'EPSG:4326')"
    params["cql_filter"] = rectangle if filtre is None else f"{rectangle} AND {filtre}"
    return appeler(URL_WFS_IGN, params)["features"]


def points_osm(trajet, km_trajet):
    """Gués et routes inondables OpenStreetMap à moins de 30 m du trajet."""
    if not FICHIER_GUES.exists():
        print("  (gués OSM absents : lancer d'abord collecte/osm_gues.py)")
        return []
    gues = pd.read_csv(FICHIER_GUES)
    lat_min, lon_min, lat_max, lon_max = boite(trajet)
    gues = gues[gues.latitude.between(lat_min, lat_max) & gues.longitude.between(lon_min, lon_max)]
    if gues.empty:
        return []
    distance, km = distance_au_trajet(gues.longitude.values, gues.latitude.values, trajet, km_trajet)
    # Une route inondable OSM est un tronçon : son centre peut être plus loin que 30 m
    rayon = np.where(gues.nature == "gue", RAYON_GUE_M, 150)
    points = []
    for (_, g), d, k, r in zip(gues.iterrows(), distance, km, rayon):
        if d <= r:
            nom = g.nom if isinstance(g.nom, str) else ""
            libelle = "Gué" if g.nature == "gue" else "Route signalée inondable"
            points.append({
                "type": g.nature, "km": k, "latitude": g.latitude, "longitude": g.longitude,
                "description": f"{libelle} {nom}".strip() + " (OpenStreetMap)",
                "source": f"OpenStreetMap {g.osm_id}",
            })
    return points


def radiers_bdtopo(trajet, km_trajet):
    """Tronçons de route marqués « Gué ou radier » dans la BD TOPO, empruntés par le trajet.

    Dans la BD TOPO, la case « position par rapport au sol » d'une route vaut
    « Gué ou radier » quand la route passe dans le lit du cours d'eau
    (environ 1 200 tronçons sur l'Aude et l'Hérault). L'itinéraire IGN suit les
    routes de la BD TOPO : un tronçon dont la moitié des points est à moins de
    15 m du trajet est considéré comme emprunté.
    """
    vus, points = set(), []
    for morceau in morceaux(trajet, km_trajet):
        for f in wfs_ign("troncon_de_route", boite(morceau, 0.001),
                         "position_par_rapport_au_sol='Gué ou radier'"):
            p = f["properties"]
            if p["cleabs"] in vus:
                continue
            vus.add(p["cleabs"])
            g = f["geometry"]
            coords = np.array(g["coordinates"] if g["type"] == "LineString" else g["coordinates"][0])[:, :2]
            troncon, _ = densifier(coords, 5)
            distance, km = distance_au_trajet(troncon[:, 0], troncon[:, 1], trajet, km_trajet)
            if (distance <= 15).mean() < 0.5:
                continue
            milieu = len(troncon) // 2
            nom = p.get("cpx_numero") or p.get("nom_collaboratif_gauche") or ""
            points.append({
                "type": "gue", "km": km[milieu], "latitude": troncon[milieu, 1],
                "longitude": troncon[milieu, 0],
                "description": f"Gué ou radier {nom}".strip() + " (IGN BD TOPO)",
                "source": f"IGN BD TOPO {p['cleabs']}",
            })
    return points


def franchissements(trajet, km_trajet):
    """Cours d'eau traversés sans pont, d'après la BD TOPO de l'IGN.

    1. On récupère les cours d'eau naturels (pas les canaux ni les fossés) autour du trajet.
    2. On calcule où le trajet les coupe.
    3. À chaque croisement, on regarde la route la plus proche dans la BD TOPO :
       si elle est « au-dessus du sol » (position_par_rapport_au_sol >= 1), c'est un pont.
       Sinon la route est au niveau du ruisseau (radier, buse, gué) : point de vigilance.
    """
    cours_d_eau = {}
    for morceau in morceaux(trajet, km_trajet):
        # (les grandes rivières ont un axe « fictif » qui passe au milieu de leur surface : on le garde)
        filtre = "nature='Ecoulement naturel'"
        for f in wfs_ign("troncon_hydrographique", boite(morceau, 0.001), filtre):
            p = f["properties"]
            if p.get("fosse") or p.get("position_par_rapport_au_sol") not in ("0", 0):
                continue  # fossés et cours d'eau souterrains écartés
            cours_d_eau[p["cleabs"]] = f
    if not cours_d_eau:
        return []
    objets = list(cours_d_eau.values())
    lignes = []
    for f in objets:
        g = f["geometry"]
        parties = [g["coordinates"]] if g["type"] == "LineString" else g["coordinates"]
        lignes.append([np.array(c)[:, :2] for c in parties])
    # On aplatit (un cours d'eau peut avoir plusieurs parties) en gardant le lien avec l'objet
    plat, origine = [], []
    for k, parties in enumerate(lignes):
        for partie in parties:
            plat.append(partie)
            origine.append(k)
    points = []
    deja_vus = []
    for k, lon, lat, _ in intersections(trajet, plat):
        # Deux croisements à moins de 50 m l'un de l'autre = le même passage
        if any(abs(lon - a) < 0.0006 and abs(lat - b) < 0.0004 for a, b in deja_vus):
            continue
        deja_vus.append((lon, lat))
        propriete = objets[origine[k]]["properties"]
        nom = propriete.get("cpx_toponyme_de_cours_d_eau") or "ruisseau sans nom"
        if est_un_pont(lon, lat):
            continue
        _, km = distance_au_trajet(np.array([lon]), np.array([lat]), trajet, km_trajet)
        # Un ruisseau « intermittent » est à sec la plupart du temps mais monte très vite en cas d'orage
        detail = " (souvent à sec)" if propriete.get("persistance") == "Intermittent" else ""
        points.append({
            "type": "franchissement_sans_pont", "km": km[0], "latitude": lat, "longitude": lon,
            "description": f"Passage sans pont repéré sur {nom}{detail} : "
                           f"radier ou buse probable (BD TOPO, à vérifier sur place)",
            "source": f"IGN BD TOPO {propriete['cleabs']}",
        })
    return points


def est_un_pont(lon, lat, rayon_deg=0.00025):
    """Vrai si une route au-dessus du sol (pont) passe à moins d'environ 25 m du point."""
    bbox = (lat - rayon_deg, lon - rayon_deg, lat + rayon_deg, lon + rayon_deg)
    routes = wfs_ign("troncon_de_route", bbox)
    # position_par_rapport_au_sol vaut -1, 0, 1, 2... ou le texte « Gué ou radier »
    return any(str(r["properties"].get("position_par_rapport_au_sol")) in ("1", "2", "3", "4")
               for r in routes)


def zones_inondables(trajet, km_trajet):
    """Portions du trajet en zone inondable Géorisques (TRI).

    Les trois scénarios se recouvrent (la zone « fréquente » est incluse dans la
    « moyenne », elle-même incluse dans l'« extrême »). Pour chaque point du trajet,
    on garde donc le scénario le plus fréquent qui le touche : 3 = fréquent,
    2 = moyen, 1 = extrême, 0 = hors zone. Puis on regroupe les points consécutifs
    en zone en portions (on recolle deux portions séparées de moins de 100 m),
    et on décrit chaque portion en une ligne.
    """
    lat_min, lon_min, lat_max, lon_max = boite(trajet)
    niveau_point = np.zeros(len(trajet), dtype=int)
    for rang, (couche, _, _) in zip((3, 2, 1), SCENARIOS_TRI):
        params = {
            "service": "WFS", "version": "2.0.0", "request": "GetFeature",
            "typeNames": f"ms:{couche}", "outputFormat": "geojson", "srsName": "EPSG:4326",
            "bbox": f"{lat_min},{lon_min},{lat_max},{lon_max},urn:ogc:def:crs:EPSG::4326",
        }
        for f in appeler(URL_WFS_GEORISQUES, params, vide_possible=True).get("features", []):
            dedans = dans_polygones(trajet, f["geometry"])
            niveau_point[dedans] = np.maximum(niveau_point[dedans], rang)
    # Portions : suites de points en zone, en recollant les trous de moins de 100 m
    en_zone = np.flatnonzero(niveau_point > 0)
    if en_zone.size == 0:
        return []
    groupes = np.split(en_zone, np.flatnonzero(np.diff(km_trajet[en_zone]) > 0.1) + 1)
    points = []
    for g in groupes:
        d, f = g[0], g[-1]
        longueur = (km_trajet[f] - km_trajet[d]) * 1000
        if longueur < 30:
            continue  # bord de zone effleuré : on l'ignore
        pire = niveau_point[d:f + 1].max()
        type_point, libelle = {3: SCENARIOS_TRI[0][1:], 2: SCENARIOS_TRI[1][1:], 1: SCENARIOS_TRI[2][1:]}[pire]
        # Longueur touchée dès les crues fréquentes : somme des petits pas du trajet
        # dont les deux extrémités sont en zone « fréquente »
        frequent = (niveau_point[d:f] == 3) & (niveau_point[d + 1:f + 1] == 3)
        frequent_m = np.diff(km_trajet[d:f + 1])[frequent].sum() * 1000
        if pire == 3 and frequent_m < 0.9 * longueur:
            texte = f"{longueur:.0f} m en zone inondable, dont environ {frequent_m:.0f} m {libelle}"
        else:
            texte = f"{longueur:.0f} m en zone inondable {libelle}"
        milieu = g[len(g) // 2]
        points.append({
            "type": type_point, "km": km_trajet[d], "latitude": trajet[milieu, 1],
            "longitude": trajet[milieu, 0],
            "description": f"Km {km_trajet[d]:.1f} à {km_trajet[f]:.1f} : {texte} (Géorisques)",
            "source": "Géorisques, zones inondables des TRI",
        })
    return points


def analyser(chemin):
    """Tous les points de vigilance d'un itinéraire, triés du départ vers l'arrivée."""
    trajet, km = densifier(chemin["coords"])
    # Ordre = priorité : si deux sources signalent le même passage (à moins de 60 m),
    # on garde la première (un gué OSM ou IGN plutôt qu'un « passage sans pont » déduit)
    ponctuels = points_osm(trajet, km) + radiers_bdtopo(trajet, km) + franchissements(trajet, km)
    gardes = []
    for p in ponctuels:
        if all(abs(p["km"] - q["km"]) > 0.06 for q in gardes):
            gardes.append(p)
    points = gardes + zones_inondables(trajet, km)
    df = pd.DataFrame(points, columns=["type", "km", "latitude", "longitude", "description", "source"])
    df["niveau"] = df["type"].map(NIVEAUX)
    return df.sort_values("km").reset_index(drop=True)


# ---------------------------------------------------------------------------
# Étape 4 : plan de repli et conseils
# ---------------------------------------------------------------------------

def score_danger(points):
    """Nombre de points « fort » (gués, routes inondables, zone inondable fréquente), pour comparer deux itinéraires."""
    return int((points["niveau"] == "fort").sum()) if len(points) else 0


def etudier_trajet(nom, depart, arrivee, profil="car"):
    """Analyse un trajet et sa variante ; renvoie (résumé, points de vigilance)."""
    lon1, lat1, libelle1 = geocoder(depart)
    lon2, lat2, libelle2 = geocoder(arrivee)
    variantes = []
    for optimisation in ("fastest", "shortest"):
        chemin = itineraire((lon1, lat1), (lon2, lat2), profil, optimisation)
        variantes.append((chemin, analyser(chemin)))
    (principal, points), (autre, points_autre) = variantes
    resume = {
        "trajet": nom, "profil": profil,
        "depart": libelle1, "arrivee": libelle2,
        "distance_km": round(principal["distance_m"] / 1000, 1),
        "duree_min": round(principal["duree_s"] / 60),
        "points_forts": score_danger(points),
        "points_total": len(points),
        "variante_distance_km": round(autre["distance_m"] / 1000, 1),
        "variante_points_forts": score_danger(points_autre),
    }
    # Plan de repli : la variante la plus courte évite-t-elle des points forts ?
    if resume["points_forts"] == 0:
        resume["repli"] = ("Aucun gué ni zone souvent inondée repéré sur l'itinéraire habituel "
                           "(regarder quand même les points « moyen » éventuels).")
    elif resume["variante_points_forts"] < resume["points_forts"]:
        resume["repli"] = (f"L'itinéraire le plus court ({resume['variante_distance_km']} km) a "
                           f"{resume['variante_points_forts']} point(s) fort(s) au lieu de "
                           f"{resume['points_forts']} : à repérer à l'avance comme itinéraire de repli.")
    else:
        resume["repli"] = ("Pas de variante plus sûre trouvée automatiquement : en cas d'alerte, "
                           "reporter le trajet ou attendre la décrue plutôt que chercher un détour.")
    points.insert(0, "trajet", nom)
    # Les itinéraires eux-mêmes, pour la carte et l'export GPX (pas dans le CSV)
    resume["itineraire"] = principal
    resume["variante"] = autre
    resume["points_variante"] = points_autre
    return resume, points


def en_gpx(nom, chemin, points):
    """Fichier GPX (texte) de l'itinéraire et de ses points de vigilance.

    Le GPX s'ouvre dans une application GPS hors connexion (Organic Maps, OsmAnd) :
    le trajet reste consultable sans réseau, ce qui arrive souvent pendant une crue.
    """
    from xml.sax.saxutils import escape
    lignes = ['<?xml version="1.0" encoding="UTF-8"?>',
              '<gpx version="1.1" creator="Lendmain" xmlns="http://www.topografix.com/GPX/1/1">']
    for _, p in points.iterrows():
        lignes.append(f'  <wpt lat="{p.latitude:.6f}" lon="{p.longitude:.6f}">'
                      f'<name>{escape(f"[{p.niveau}] km {p.km:.1f}")}</name>'
                      f'<desc>{escape(p.description)}</desc></wpt>')
    lignes.append(f"  <trk><name>{escape(nom)}</name><trkseg>")
    for lon, lat in chemin["coords"][:, :2]:
        lignes.append(f'    <trkpt lat="{lat:.6f}" lon="{lon:.6f}"/>')
    lignes += ["  </trkseg></trk>", "</gpx>"]
    return "\n".join(lignes)


def conseils(types_presents):
    """Conseils de reco/conseils_trajet.csv utiles pour les types de points du trajet."""
    tableau = pd.read_csv(FICHIER_CONSEILS)
    utiles = tableau["type_point"].isin(list(types_presents) + ["tous"])
    return tableau[utiles].sort_values(["moment", "priorite"])


def lire_trajets():
    """Lit les trajets du foyer dans config/trajets.yaml."""
    with open(FICHIER_TRAJETS, encoding="utf-8") as f:
        return yaml.safe_load(f)["trajets"]


def main():
    DOSSIER_SORTIE.mkdir(parents=True, exist_ok=True)
    resumes, tous_points = [], []
    for t in lire_trajets():
        print(f"\n=== {t['nom']} ===")
        resume, points = etudier_trajet(t["nom"], t["depart"], t["arrivee"], t.get("profil", "car"))
        print(f"{resume['depart']} -> {resume['arrivee']} : {resume['distance_km']} km, "
              f"{resume['duree_min']} min, {resume['points_forts']} point(s) fort(s) "
              f"sur {resume['points_total']}")
        for _, p in points.iterrows():
            print(f"  km {p.km:5.1f}  [{p.niveau}]  {p.description}")
        print(f"  Repli : {resume['repli']}")
        # Trajet au format GPX pour un GPS hors connexion (un fichier par trajet)
        numero = len(resumes) + 1
        gpx = en_gpx(t["nom"], resume["itineraire"], points.drop(columns="trajet"))
        (DOSSIER_SORTIE / f"trajet_{numero}.gpx").write_text(gpx, encoding="utf-8")
        for cle in ("itineraire", "variante", "points_variante"):
            resume.pop(cle)
        resumes.append(resume)
        tous_points.append(points)
    pd.DataFrame(resumes).to_csv(DOSSIER_SORTIE / "resume_trajets.csv", index=False)
    points = pd.concat(tous_points, ignore_index=True)
    points.to_csv(DOSSIER_SORTIE / "points_vigilance.csv", index=False)
    print(f"\nEnregistré dans {DOSSIER_SORTIE}")
    print("\nConseils en cas d'alerte :")
    for _, c in conseils(set(points["type"])).iterrows():
        print(f"  - [{c.moment}] {c.conseil} ({c.source_nom})")


if __name__ == "__main__":
    main()
