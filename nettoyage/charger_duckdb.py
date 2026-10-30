"""Chargement des fichiers propres (data/propre/) dans la base DuckDB.

Deux modes :
- par défaut, la base data/lendmain.duckdb est recréée entièrement à chaque lancement
  à partir de sql/schema.sql : on peut relancer ce script autant de fois qu'on veut ;
- avec --incremental, la base existante est gardée et on n'ajoute que les lignes
  nouvelles (INSERT OR IGNORE : une ligne dont la clé existe déjà est ignorée).
  Plus rapide quand on vient juste de collecter quelques jours de plus.
  Limite : une ligne déjà présente n'est pas mise à jour (ex. population d'une
  commune corrigée) ; pour cela, relancer le mode par défaut.
Elle n'est pas versionnée dans Git (voir .gitignore) : elle se reconstruit
avec les deux commandes ci-dessous.

Lancement, depuis le dossier LendMain :
    .venv/bin/python nettoyage/nettoyer.py        # data/brut -> data/propre
    .venv/bin/python nettoyage/charger_duckdb.py  # data/propre -> data/lendmain.duckdb
    .venv/bin/python nettoyage/charger_duckdb.py --incremental  # ajoute seulement le nouveau
    .venv/bin/python modeles/predire_j3.py        # probabilités de crue du modèle J+3

⚠️ Fermez d'abord toute connexion DBeaver ouverte sur data/lendmain.duckdb :
DuckDB n'accepte qu'un seul programme à la fois pour écrire dans le fichier.
"""

import argparse
from pathlib import Path

import duckdb
import yaml

import exporter_dashboard

RACINE = Path(__file__).resolve().parent.parent
PROPRE = RACINE / "data" / "propre"
BASE = RACINE / "data" / "lendmain.duckdb"

# Libellés lisibles des codes de risque (les codes viennent de config/risques.yaml
# et du classement des arrêtés CatNat dans collecte/georisques.py)
LIBELLES_RISQUES = {
    "inondation": "Inondation",
    "submersion_marine": "Submersion marine",
    "secheresse": "Sécheresse",
    "canicule": "Canicule",
    "feux_de_foret": "Feux de forêt",
    "tempete": "Tempête",
    "vent": "Vent violent / tornade",
    "neige": "Poids de la neige",
    "mouvement_de_terrain": "Mouvement de terrain",
    "seisme": "Séisme",
    "autre": "Autre",
}

# Format des horodatages écrits par nettoyer.py (heures en UTC)
FORMAT_HORODATAGE = "%Y-%m-%dT%H:%M:%SZ"


def fichier(chemin):
    """Chemin d'un fichier propre, en texte, pour l'utiliser dans une requête SQL."""
    return str(PROPRE / chemin)


def charger(con):
    """Remplit les tables, dans l'ordre imposé par les clés étrangères.

    On lit chaque CSV en texte (all_varchar) puis on convertit explicitement
    chaque colonne : aucune surprise de type, et les codes gardent leurs zéros.

    Toutes les insertions sont des « INSERT OR IGNORE » : une ligne dont la clé
    (PRIMARY KEY ou UNIQUE, voir sql/schema.sql) existe déjà est ignorée au lieu
    de faire planter le chargement. Sur une base vide, cela retire aussi les
    éventuels doublons des CSV ; en mode --incremental, cela n'ajoute que le nouveau.
    """
    # 1. risques : actifs selon config/risques.yaml
    with open(RACINE / "config" / "risques.yaml", encoding="utf-8") as f:
        config = yaml.safe_load(f)["risques"]
    for code, libelle in LIBELLES_RISQUES.items():
        actif = bool(config.get(code, {}).get("actif", False))
        con.execute("INSERT OR IGNORE INTO risques VALUES (?, ?, ?)", [code, libelle, actif])
        # en mode --incremental le risque peut déjà exister : on met à jour « actif »
        con.execute("UPDATE risques SET actif = ? WHERE code_risque = ?", [actif, code])

    # 2. communes
    con.execute(f"""
        INSERT OR IGNORE INTO communes
        SELECT code_insee, nom, departement, population::INTEGER,
               latitude::DOUBLE, longitude::DOUBLE
        FROM read_csv('{fichier("communes/communes.csv")}', all_varchar = true)
    """)

    # 3. points de mesure : stations Hub'Eau + postes météo dans une même table
    con.execute(f"""
        INSERT OR IGNORE INTO points_mesure
        SELECT code_station, 'hubeau', libelle_station, libelle_cours_eau,
               code_commune_station, latitude_station::DOUBLE, longitude_station::DOUBLE,
               NULL, type_point, a_des_mesures::BOOLEAN
        FROM read_csv('{fichier("hubeau/stations.csv")}', all_varchar = true)
    """)
    con.execute(f"""
        INSERT OR IGNORE INTO points_mesure
        SELECT code_poste, 'meteo', nom, NULL, code_insee, latitude::DOUBLE,
               longitude::DOUBLE, altitude_m::DOUBLE,
               -- certains postes mesurent la température mais pas la pluie
               CASE WHEN a_des_mesures::BOOLEAN THEN 'pluviometre' ELSE 'poste_sans_pluie' END,
               a_des_mesures::BOOLEAN
        FROM read_csv('{fichier("meteo/postes.csv")}', all_varchar = true)
    """)

    # Points de prévision Open-Meteo (mêmes codes que les pluviomètres, source à part)
    if (PROPRE / "open_meteo/points.csv").exists():
        con.execute(f"""
            INSERT OR IGNORE INTO points_mesure
            SELECT code_point, 'open_meteo', nom, NULL, code_insee, latitude::DOUBLE,
                   longitude::DOUBLE, altitude_m::DOUBLE, type_point, TRUE
            FROM read_csv('{fichier("open_meteo/points.csv")}', all_varchar = true)
        """)

    # 4. mesures : rivières, pluie, et niveaux des plans d'eau.
    # Les plans d'eau donnent une altitude, pas une hauteur de rivière : on les
    # range sous un indicateur à part pour ne jamais les mélanger.
    # Pour les plans d'eau : hauteur_eau_m -> altitude_plan_eau_m,
    # hauteur_max_journaliere_m -> altitude_plan_eau_max_journaliere_m, etc.
    renommage_plan_eau = """CASE indicateur
        WHEN 'hauteur_eau_m' THEN 'altitude_plan_eau_m'
        WHEN 'hauteur_max_journaliere_m' THEN 'altitude_plan_eau_max_journaliere_m'
        ELSE 'plan_eau_' || indicateur END"""
    # Pour les sources et le karst : niveau de nappe, préfixe « source_karst_ »
    renommage_source = "'source_karst_' || indicateur"
    for chemin, indicateur in [("hubeau/mesures.csv.gz", "indicateur"),
                               ("hubeau/mesures_journalieres.csv.gz", "indicateur"),
                               ("meteo/mesures.csv.gz", "indicateur"),
                               ("open_meteo/mesures.csv.gz", "indicateur"),
                               ("hubeau/mesures_plans_eau.csv.gz", renommage_plan_eau),
                               ("hubeau/mesures_journalieres_plans_eau.csv.gz", renommage_plan_eau),
                               ("hubeau/mesures_sources.csv.gz", renommage_source),
                               ("hubeau/mesures_journalieres_sources.csv.gz", renommage_source)]:
        if not (PROPRE / chemin).exists():
            continue  # ex. pas d'historique collecté
        con.execute(f"""
            INSERT OR IGNORE INTO mesures
            SELECT code_risque, source, code_point, code_insee, {indicateur},
                   valeur::DOUBLE, unite,
                   strptime(date_mesure, '{FORMAT_HORODATAGE}'),
                   strptime(date_collecte, '{FORMAT_HORODATAGE}')
            FROM read_csv('{fichier(chemin)}', all_varchar = true)
        """)

    # 5. événements : arrêtés CatNat
    con.execute(f"""
        INSERT OR IGNORE INTO evenements
        SELECT code_risque, source, identifiant, code_insee,
               date_debut::DATE, date_fin::DATE, date_publication::DATE, description,
               strptime(date_collecte, '{FORMAT_HORODATAGE}')
        FROM read_csv('{fichier("georisques/catnat.csv")}', all_varchar = true)
    """)

    # 7. catalogue des actions de prévention (fichier versionné dans reco/, pas dans data/)
    con.execute(f"""
        INSERT OR IGNORE INTO actions_prevention
        SELECT id, code_risque, moment, public, priorite::INTEGER, priorite_libelle, titre, action,
               nullif(cout_min_eur, '')::DOUBLE, nullif(cout_max_eur, '')::DOUBLE, note_cout,
               nullif(niveau_evacuation, ''), condition_exposition, protege_contre, aides,
               offre_partenaire, source_nom, source_url
        FROM read_csv('{RACINE / "reco" / "actions_inondation.csv"}', all_varchar = true)
    """)

    # 6. zonages : AZI, TRI, PPR
    con.execute(f"""
        INSERT OR IGNORE INTO zonages
        SELECT code_insee, 'georisques', type_document, identifiant, libelle, detail,
               date_reference::DATE, concerne_inondation::BOOLEAN
        FROM read_csv('{fichier("georisques/zonages.csv")}', all_varchar = true)
    """)


# Tables chargées par charger(), pour compter les lignes ajoutées
TABLES = ["risques", "communes", "points_mesure", "mesures", "evenements",
          "zonages", "actions_prevention"]


def compter(con):
    """Nombre de lignes de chaque table, sous forme de dictionnaire."""
    return {t: con.execute(f"SELECT count(*) FROM {t}").fetchall()[0][0] for t in TABLES}


def a_les_cles(con):
    """Vrai si la table mesures a sa clé primaire (base créée avec le schéma récent).

    Une base créée avant l'ajout des clés n'en a pas : CREATE TABLE IF NOT EXISTS
    ne modifie pas une table existante, et INSERT OR IGNORE échouerait.
    """
    n = con.execute("""
        SELECT count(*) FROM duckdb_constraints()
        WHERE table_name = 'mesures' AND constraint_type = 'PRIMARY KEY'
    """).fetchall()[0][0]
    return n > 0


def lancer_controles(con):
    """Exécute et affiche chaque requête de sql/controles.sql."""
    texte = (RACINE / "sql" / "controles.sql").read_text(encoding="utf-8")
    for requete in texte.split(";"):
        # on retire les lignes de commentaire pour savoir s'il reste une requête
        lignes = [l for l in requete.splitlines() if l.strip() and not l.strip().startswith("--")]
        if not lignes:
            continue
        # le titre est le dernier commentaire placé juste avant la requête
        commentaires = [l for l in requete.splitlines() if l.strip().startswith("--")]
        titre = commentaires[-1] if commentaires else ""
        print(f"\n{titre.strip('- ').strip()}")
        con.sql(requete).show(max_width=200)


def main():
    parser = argparse.ArgumentParser(description="Charge data/propre dans DuckDB.")
    parser.add_argument("--incremental", action="store_true",
                        help="garder la base existante et n'ajouter que les lignes nouvelles")
    args = parser.parse_args()

    if args.incremental and not BASE.exists():
        print("Pas de base existante : chargement complet à la place.")
        args.incremental = False

    if not args.incremental:
        # Mode par défaut : on repart d'une base vide (le fichier est entièrement regénéré)
        for chemin in [BASE, BASE.with_suffix(".duckdb.wal")]:
            chemin.unlink(missing_ok=True)

    con = duckdb.connect(str(BASE))
    con.execute("SET TimeZone = 'UTC'")  # pour afficher les heures en UTC
    # CREATE TABLE IF NOT EXISTS : sans effet sur les tables déjà présentes
    con.execute((RACINE / "sql" / "schema.sql").read_text(encoding="utf-8"))
    if args.incremental:
        if not a_les_cles(con):
            con.close()
            raise SystemExit("Base créée avant l'ajout des clés : relancez une fois "
                             "sans --incremental pour la recréer.")
        print(f"Base existante complétée : {BASE.relative_to(RACINE)}")
    else:
        print(f"Base créée : {BASE.relative_to(RACINE)}")

    avant = compter(con)
    charger(con)
    apres = compter(con)
    print("\nLignes ajoutées par table :")
    for table in TABLES:
        print(f"  {table:<20} +{apres[table] - avant[table]}")
    lancer_controles(con)
    # Vues du dashboard + export CSV/Parquet (sans probabilités du modèle : elles
    # sont ajoutées ensuite par modeles/predire_j3.py)
    exporter_dashboard.main(con)
    con.close()
    print(f"\nTerminé. Taille de la base : {BASE.stat().st_size / 1e6:.1f} Mo")


if __name__ == "__main__":
    main()
