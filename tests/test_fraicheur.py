"""Tests de app/fraicheur.py avec des dates et des fichiers factices.

Lancement : python tests/test_fraicheur.py  (ou pytest tests/)
"""
import sys
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent / "app"))
import fraicheur as f  # noqa: E402

MAINTENANT = datetime(2026, 10, 30, 12, 0, tzinfo=timezone.utc)
SEUILS = {"retard": 3, "panne": 24}


def test_etat():
    assert f.etat(MAINTENANT - timedelta(hours=1), SEUILS, MAINTENANT) == f.A_JOUR
    assert f.etat(MAINTENANT - timedelta(hours=5), SEUILS, MAINTENANT) == f.EN_RETARD
    assert f.etat(MAINTENANT - timedelta(days=2), SEUILS, MAINTENANT) == f.EN_PANNE
    assert f.etat(None, SEUILS, MAINTENANT) == f.EN_PANNE


def test_date_dans_nom():
    assert f.date_dans_nom("mesures_20261030_0915.csv.gz") == datetime(2026, 10, 30, 9, 15, tzinfo=timezone.utc)
    assert f.date_dans_nom("journal_archivage.log") is None


def test_tableau_complet():
    with tempfile.TemporaryDirectory() as dossier:
        brut = Path(dossier) / "brut"
        # Fichiers factices : Hub'Eau il y a 1 h (à jour), Météo il y a 10 h (en retard)
        (brut / "hubeau").mkdir(parents=True)
        (brut / "hubeau" / "mesures_20261030_1100.csv").write_text("x")
        (brut / "hubeau" / "stations_20261001_0800.csv").write_text("x")
        (brut / "meteo").mkdir()
        (brut / "meteo" / "mesures_20261030_0200.csv.gz").write_text("x")
        journal = brut / "echecs_api.csv"
        f.noter_echec("vigilance_mf", "accès refusé (code 403)", journal, MAINTENANT - timedelta(hours=2))
        f.noter_echec("vigilance_mf", "délai dépassé", journal, MAINTENANT - timedelta(hours=1))

        lignes = f.tableau_fraicheur(MAINTENANT, base=Path(dossier) / "absente.duckdb", dossier_brut=brut,
                                     journal=journal,
                                     dates_connues={"vigicrues": MAINTENANT - timedelta(minutes=10)})
        par_source = {l["source"]: l for l in lignes}
        assert par_source["hubeau"]["etat"] == f.A_JOUR
        assert par_source["meteo"]["etat"] == f.EN_RETARD
        assert par_source["open_meteo"]["etat"] == f.EN_PANNE  # aucun fichier
        assert par_source["vigicrues"]["etat"] == f.A_JOUR
        assert "délai dépassé" in par_source["vigilance_mf"]["dernier_echec"]  # le plus récent
        assert par_source["hubeau"]["dernier_echec"] is None


def test_duckdb():
    import duckdb
    with tempfile.TemporaryDirectory() as dossier:
        base = Path(dossier) / "test.duckdb"
        with duckdb.connect(str(base)) as con:
            con.execute("CREATE TABLE mesures (source TEXT, date_mesure TIMESTAMP, date_collecte TIMESTAMP)")
            con.execute("""INSERT INTO mesures VALUES
                ('hubeau', '2026-10-30 10:30', '2026-10-30 11:00'),
                ('hubeau', '2026-10-29 10:00', '2026-10-30 11:00'),
                -- prévision : l'heure prévue est dans le futur, la collecte date d'hier
                ('open_meteo', '2026-11-02 00:00', '2026-10-29 06:00')""")
        dates = f.dates_duckdb(base)
        assert dates["hubeau"] == datetime(2026, 10, 30, 10, 30, tzinfo=timezone.utc)
        assert dates["open_meteo"] == datetime(2026, 10, 29, 6, 0, tzinfo=timezone.utc)


if __name__ == "__main__":
    for nom, test in list(globals().items()):
        if nom.startswith("test_"):
            test()
            print("OK", nom)
