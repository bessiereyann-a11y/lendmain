"""Charge dans DuckDB les séries qui vivaient hors de la base.

- pluie radar Coméphore par commune : data/propre/comephore_communes/AAAAMM.parquet
  (écrits par modeles/bassins.preparer_series ; colonnes à deux niveaux
  ('locale' ou 'bassin', code_insee), une ligne par heure) -> table pluie_radar_commune
- atmosphère : dernier data/brut/open_meteo_atmosphere/mesures_*.csv.gz
  (collecte/open_meteo_atmosphere.py, format commun) -> table atmosphere

Les tables sont recréées à chaque lancement (sql/schema_series.sql).
À lancer APRÈS charger_duckdb.py, qui recrée la base de zéro :
    .venv/bin/python nettoyage/charger_duckdb.py
    .venv/bin/python nettoyage/charger_series.py

Options (utiles pour tester) : --base, --comephore, --atmosphere (chemins).
"""

import argparse
from pathlib import Path

import duckdb
import pandas as pd

RACINE = Path(__file__).resolve().parent.parent
BASE = RACINE / "data" / "lendmain.duckdb"
DOSSIER_COMEPHORE = RACINE / "data" / "propre" / "comephore_communes"
DOSSIER_ATMOSPHERE = RACINE / "data" / "brut" / "open_meteo_atmosphere"
SCHEMA = RACINE / "sql" / "schema_series.sql"


def mois_en_lignes(chemin):
    """Un fichier mensuel (heures x communes) -> une ligne par commune et par heure."""
    large = pd.read_parquet(chemin)
    morceaux = {}
    for type_pluie in ("locale", "bassin"):
        bloc = large[type_pluie].copy()      # colonnes = codes INSEE
        bloc.index.name = "date_mesure"
        morceaux[type_pluie] = bloc.stack()  # série indexée par (heure, commune)
    longue = pd.DataFrame({"pluie_locale_mm": morceaux["locale"],
                           "pluie_bassin_mm": morceaux["bassin"]})
    longue.index.names = ["date_mesure", "code_insee"]
    longue = longue.reset_index()
    # Heures en UTC sans fuseau (comme le reste de la base)
    heures = pd.to_datetime(longue["date_mesure"])
    if heures.dt.tz is not None:
        heures = heures.dt.tz_convert("UTC").dt.tz_localize(None)
    longue["date_mesure"] = heures
    longue["code_insee"] = longue["code_insee"].astype(str)
    return longue[["code_insee", "date_mesure", "pluie_locale_mm", "pluie_bassin_mm"]]


def charger_comephore(con, dossier):
    """Insère les fichiers mois par mois (pour ne pas saturer la mémoire)."""
    fichiers = sorted(Path(dossier).glob("*.parquet"))
    for f in fichiers:
        mois = mois_en_lignes(f)
        con.register("mois_df", mois)
        con.execute("INSERT INTO pluie_radar_commune SELECT * FROM mois_df")
        con.unregister("mois_df")
        print(f"  {f.name} : {len(mois):,} lignes")
    return len(fichiers)


def charger_atmosphere(con, dossier):
    """Dernier fichier de mesures (comme modeles/atmosphere_j3.lire_mesures)."""
    fichiers = sorted(Path(dossier).glob("mesures_*.csv.gz"))
    if not fichiers:
        print("  aucun fichier d'atmosphère trouvé")
        return None
    fichier = fichiers[-1]
    # DuckDB lit le CSV compressé directement ; on convertit les dates en UTC sans fuseau
    con.execute("""
        INSERT INTO atmosphere
        SELECT source, code_point, CAST(code_insee AS VARCHAR), indicateur, valeur, unite,
               CAST(timezone('UTC', CAST(date_mesure AS TIMESTAMPTZ)) AS TIMESTAMP),
               CAST(timezone('UTC', CAST(date_collecte AS TIMESTAMPTZ)) AS TIMESTAMP)
        FROM read_csv(?, header = true, all_varchar = true,
                      columns = {'code_risque': 'VARCHAR', 'source': 'VARCHAR',
                                 'code_point': 'VARCHAR', 'code_insee': 'VARCHAR',
                                 'indicateur': 'VARCHAR', 'valeur': 'DOUBLE',
                                 'unite': 'VARCHAR', 'date_mesure': 'VARCHAR',
                                 'date_collecte': 'VARCHAR'})
    """, [str(fichier)])
    print(f"  {fichier.name} chargé")
    return fichier


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--base", default=BASE)
    p.add_argument("--comephore", default=DOSSIER_COMEPHORE)
    p.add_argument("--atmosphere", default=DOSSIER_ATMOSPHERE)
    args = p.parse_args()

    con = duckdb.connect(str(args.base))
    con.execute("SET TimeZone = 'UTC'")
    con.execute(SCHEMA.read_text(encoding="utf-8"))
    print("1/2 Pluie radar par commune")
    charger_comephore(con, args.comephore)
    print("2/2 Atmosphère")
    charger_atmosphere(con, args.atmosphere)
    for table in ("pluie_radar_commune", "atmosphere"):
        n = con.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
        print(f"{table} : {n:,} lignes")
    con.close()


if __name__ == "__main__":
    main()
