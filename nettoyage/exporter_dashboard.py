"""Crée les vues du dashboard dans DuckDB et les exporte en CSV et Parquet.

Les vues sont définies dans sql/vues_dashboard.sql. Les fichiers exportés dans
data/propre/dashboard/ peuvent être ouverts par n'importe quel outil :
Power BI, Tableau, Looker Studio (CSV), Excel, ou une application Python.
  - CSV : lisible partout (séparateur virgule, point décimal, UTF-8) ;
  - Parquet : plus compact et garde les types (dates, nombres), idéal pour Power BI.

Lancé automatiquement à la fin de charger_duckdb.py et de modeles/predire_j3.py.
Lancement seul, depuis le dossier LendMain :
    .venv/bin/python nettoyage/exporter_dashboard.py
"""

from pathlib import Path

import duckdb

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "lendmain.duckdb"
DOSSIER = RACINE / "data" / "propre" / "dashboard"
VUES = ["v_communes_risque", "v_seuils_stations", "v_stations_dernier_niveau",
        "v_debits_journaliers", "v_pluie_journaliere", "v_alertes_modele"]


def creer_vues(con):
    """Exécute sql/vues_dashboard.sql (CREATE OR REPLACE VIEW : relançable sans risque)."""
    con.execute((RACINE / "sql" / "vues_dashboard.sql").read_text(encoding="utf-8"))


def exporter(con):
    """Écrit chaque vue en CSV et en Parquet ; renvoie le nombre de lignes par vue."""
    DOSSIER.mkdir(parents=True, exist_ok=True)
    lignes = {}
    for vue in VUES:
        con.execute(f"COPY (SELECT * FROM {vue}) TO '{DOSSIER / vue}.csv' (HEADER, DELIMITER ',')")
        con.execute(f"COPY (SELECT * FROM {vue}) TO '{DOSSIER / vue}.parquet' (FORMAT parquet)")
        lignes[vue] = con.sql(f"SELECT count(*) FROM {vue}").fetchone()[0]
    return lignes


def main(con=None):
    a_fermer = con is None
    if con is None:
        con = duckdb.connect(str(BASE))
    con.execute("SET TimeZone = 'UTC'")
    creer_vues(con)
    lignes = exporter(con)
    print(f"\nVues du dashboard exportées dans {DOSSIER.relative_to(RACINE)}/ (CSV + Parquet) :")
    for vue, n in lignes.items():
        print(f"  {vue:28} {n:>9,} lignes")
    if a_fermer:
        con.close()


if __name__ == "__main__":
    main()
