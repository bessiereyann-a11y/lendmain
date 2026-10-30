"""sql/schema.sql s'exécute sans erreur dans une base DuckDB en mémoire."""
from pathlib import Path

import duckdb

SQL = Path(__file__).resolve().parent.parent / "sql"


def test_schema_se_charge():
    con = duckdb.connect(":memory:")
    con.execute((SQL / "schema.sql").read_text(encoding="utf-8"))
    tables = {t for (t,) in con.execute("SELECT table_name FROM information_schema.tables").fetchall()}
    assert {"mesures", "evenements"} <= tables
