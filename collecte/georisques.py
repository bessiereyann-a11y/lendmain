"""Collecteur Géorisques : catastrophes naturelles et zones inondables par commune.

Source : https://www.georisques.gouv.fr/doc-api (API publique v1, sans clé)

Ce script, pour chaque commune des départements du projet :
1. récupère la liste des communes (population, coordonnées) ;
2. télécharge les arrêtés de catastrophe naturelle (« CatNat »), tous risques
   confondus, en indiquant pour chacun le type de risque (dont submersion_marine
   pour la submersion marine et les chocs de vagues) ;
3. télécharge les documents qui décrivent le risque inondation de la commune :
   - AZI : atlas des zones inondables (cartes d'information),
   - TRI : territoire à risque important d'inondation,
   - PPR : plan de prévention des risques (réglementaire : zones rouges, bleues...) ;
4. enregistre trois fichiers CSV dans data/brut/ (communes/ et georisques/).

Lancement, depuis le dossier LendMain (compter 3 à 5 minutes) :
    .venv/bin/python collecte/georisques.py
"""

import time

import pandas as pd

from commun import (enregistrer, lire_config, maintenant_utc, recuperer_communes,
                    requete_avec_reprise, verifier_format_evenements)

URL_API = "https://georisques.gouv.fr/api/v1/gaspar"
SOURCE = "georisques"

# Nombre de communes interrogées en une seule requête (catnat, azi, tri).
# Au-delà de 20 environ, l'API répond par une erreur 500 : on reste prudent.
TAILLE_PAQUET = 20
# Petite pause entre deux requêtes, pour ne pas surcharger le service public
PAUSE_S = 0.2

# Correspondance entre le libellé officiel d'un arrêté et nos codes de risque.
# On cherche un mot-clé dans le libellé ; le premier qui correspond l'emporte.
MOTS_CLES_RISQUE = [
    # Mer d'abord : « Inondations par submersion marine » contient aussi « inond ».
    # Libellés officiels des arrêtés (champ libelle_risque_jo) :
    # « Inondations par submersion marine » et « Chocs Mécaniques liés à l'action des Vagues ».
    ("submersion marine", "submersion_marine"),
    ("vagues", "submersion_marine"),
    ("inond", "inondation"),       # « Inondations et/ou Coulées de Boue »...
    ("crue", "inondation"),
    ("coulée", "inondation"),      # les coulées de boue sont classées avec les inondations
    ("submersion", "inondation"),  # autre submersion (rare) : on reste sur l'inondation
    ("sécheresse", "secheresse"),
    ("mouvement", "mouvement_de_terrain"),
    ("glissement", "mouvement_de_terrain"),
    ("éboulement", "mouvement_de_terrain"),
    ("eboulement", "mouvement_de_terrain"),  # le libellé officiel est parfois sans accent
    ("séisme", "seisme"),
    ("sismique", "seisme"),
    ("tempête", "tempete"),
    ("vent", "tempete"),
    ("neige", "neige"),
]


def code_risque_depuis_libelle(libelle):
    """Traduit un libellé d'arrêté en code de risque (« autre » si inconnu)."""
    texte = str(libelle).lower()
    for mot, code in MOTS_CLES_RISQUE:
        if mot in texte:
            return code
    return "autre"


def concerne_submersion_marine(texte, modele=""):
    """Vrai si un document (TRI, AZI, PPR) vise la submersion marine.

    - TRI / AZI : la liste des risques contient « submersion marine » ;
    - PPR : modèle PPRN-L (PPR littoral) ou « PPRL » dans le nom.
    """
    texte = str(texte or "").lower()
    return ("submersion marine" in texte or modele == "PPRN-L"
            or "pprl" in texte or "littora" in texte)


def date_iso(texte):
    """Convertit une date « 31/12/2020 » en « 2020-12-31 » (vide si absente)."""
    if not texte:
        return None
    return pd.to_datetime(texte, format="%d/%m/%Y").date().isoformat()


def appeler_api(url, params):
    """Requête GET avec reprise en cas d'erreur passagère ; renvoie le JSON."""
    reponse = requete_avec_reprise(url, params)
    time.sleep(PAUSE_S)
    return reponse.json()


def lire_par_paquets(point_acces, codes_insee):
    """Interroge un point d'accès (catnat, azi, tri) par paquets de communes.

    Ces points d'accès acceptent plusieurs codes INSEE séparés par des virgules
    et découpent la réponse en pages (champ total_pages) : on les lit toutes.
    """
    donnees = []
    for i in range(0, len(codes_insee), TAILLE_PAQUET):
        paquet = ",".join(codes_insee[i:i + TAILLE_PAQUET])
        page, total_pages = 1, 1
        while page <= total_pages:
            reponse = appeler_api(f"{URL_API}/{point_acces}",
                                  {"code_insee": paquet, "page": page, "page_size": 1000})
            donnees.extend(reponse["data"])
            total_pages = reponse["total_pages"] or 1
            page += 1
    return donnees


def recuperer_catnat(codes_insee, date_collecte):
    """Arrêtés CatNat au format commun des événements.

    Une ligne = un arrêté, pour une commune et un type de péril. Un même arrêté
    peut donc apparaître plusieurs fois pour une commune (ex. novembre 1982 :
    « Inondations » et « Tempête ») : ce n'est pas un doublon.
    """
    brut = lire_par_paquets("catnat", codes_insee)
    df = pd.DataFrame(brut)
    evenements = pd.DataFrame({
        "code_risque": df["libelle_risque_jo"].map(code_risque_depuis_libelle),
        "source": SOURCE,
        "identifiant": df["code_national_catnat"],
        "code_insee": df["code_insee"],
        "date_debut": df["date_debut_evt"].map(date_iso),
        "date_fin": df["date_fin_evt"].map(date_iso),
        "date_publication": df["date_publication_jo"].map(date_iso),
        "description": df["libelle_risque_jo"],
        "date_collecte": date_collecte,
    })
    return verifier_format_evenements(evenements)


def risques_en_texte(liste):
    """Transforme la liste de risques d'un document en texte lisible."""
    return " | ".join(r["libelle_risque_long"] for r in (liste or []))


def recuperer_zonages(codes_insee):
    """AZI, TRI et PPR de chaque commune, dans un seul tableau.

    Une ligne = un document qui concerne une commune.
    Les colonnes `concerne_inondation` et `concerne_submersion_marine` permettent
    de ne garder ensuite qu'un risque (un PPR littoral compte pour les deux).
    """
    lignes = []

    # AZI et TRI : par paquets de communes
    for point_acces, type_doc, champ_id, champ_libelle, champ_date in [
        ("azi", "AZI", "code_national_azi", "libelle_azi", "date_diffusion"),
        ("tri", "TRI", "code_national_tri", "libelle_tri", "date_arrete_approbation"),
    ]:
        for d in lire_par_paquets(point_acces, codes_insee):
            risques = risques_en_texte(d.get("liste_libelle_risque"))
            lignes.append({
                "code_insee": d["code_insee"],
                "type_document": type_doc,
                "identifiant": d[champ_id],
                "libelle": d[champ_libelle],
                "detail": risques,
                "date_reference": date_iso(d.get(champ_date)),
                "concerne_inondation": "inondation" in risques.lower(),
                "concerne_submersion_marine": concerne_submersion_marine(risques),
            })
        print(f"  {type_doc} : terminé")

    # PPR : ce point d'accès n'accepte qu'une commune à la fois
    for n, code in enumerate(codes_insee, start=1):
        reponse = appeler_api(f"{URL_API}/pprn", {"codeInsee": code, "page_size": 100})
        for p in reponse.get("content", []):
            zones = (p.get("zonageReglementaire") or {}).get("listTypeReg") or []
            modele = p.get("modeleProcedure") or ""
            libelle = p.get("libPpr") or ""
            lignes.append({
                "code_insee": code,
                "type_document": "PPR",
                "identifiant": p["idGaspar"],
                "libelle": libelle,
                # le détail liste les zones réglementaires (ex. « R : Interdiction »)
                "detail": " | ".join(f"{z.get('codeZone')} : {z.get('libelle')}" for z in zones),
                "date_reference": date_iso(p.get("dateModification")),
                # PPRN-I = inondation, PPRN-L = littoral (submersion), sinon on regarde le nom
                "concerne_inondation": modele in ("PPRN-I", "PPRN-L") or "PPRI" in libelle.upper(),
                "concerne_submersion_marine": concerne_submersion_marine(libelle, modele),
            })
        if n % 100 == 0:
            print(f"  PPR : {n}/{len(codes_insee)} communes")
    print("  PPR : terminé")
    return pd.DataFrame(lignes)


def main():
    date_collecte = maintenant_utc()
    departements = lire_config()["departements"]

    print(f"1/3 Communes des départements {', '.join(departements)}")
    communes = recuperer_communes(departements)
    codes = communes["code_insee"].tolist()
    print(f"  {len(communes)} communes")

    print("2/3 Arrêtés de catastrophe naturelle")
    catnat = recuperer_catnat(codes, date_collecte)
    print(f"  {len(catnat)} arrêtés x communes")

    print("3/3 Zones inondables et plans de prévention (AZI, TRI, PPR)")
    zonages = recuperer_zonages(codes)

    f_communes = enregistrer(communes, "communes", "communes")
    f_catnat = enregistrer(catnat, SOURCE, "catnat")
    f_zonages = enregistrer(zonages, SOURCE, "zonages")

    # Bilan
    inond = catnat[catnat["code_risque"] == "inondation"]
    print("\nBilan")
    print(f"  Communes : {len(communes)} -> {f_communes.name}")
    print(f"  Arrêtés CatNat : {len(catnat)} -> {f_catnat.name}")
    print(f"    dont inondation : {len(inond)}, sur {inond['code_insee'].nunique()} communes")
    mer = catnat[catnat["code_risque"] == "submersion_marine"]
    print(f"    dont submersion marine : {len(mer)}, sur {mer['code_insee'].nunique()} communes")
    print(f"    période : {catnat['date_debut'].min()} -> {catnat['date_debut'].max()}")
    print("    par type de risque :")
    print(catnat["code_risque"].value_counts().to_string())
    print(f"  Documents de zonage : {len(zonages)} -> {f_zonages.name}")
    print(zonages.groupby("type_document")["code_insee"].agg(documents="size", communes="nunique").to_string())


if __name__ == "__main__":
    main()
