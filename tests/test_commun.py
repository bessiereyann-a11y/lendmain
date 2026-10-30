"""Format commun des collecteurs (collecte/commun.py)."""
import pandas as pd
import pytest

import commun


def test_format_mesures_accepte_les_bonnes_colonnes():
    df = pd.DataFrame(columns=commun.COLONNES_MESURES)
    assert commun.verifier_format_mesures(df) is df


def test_format_mesures_refuse_un_ordre_different():
    df = pd.DataFrame(columns=list(reversed(commun.COLONNES_MESURES)))
    with pytest.raises(ValueError):
        commun.verifier_format_mesures(df)


def test_format_mesures_refuse_une_colonne_manquante():
    df = pd.DataFrame(columns=commun.COLONNES_MESURES[:-1])
    with pytest.raises(ValueError):
        commun.verifier_format_mesures(df)


def test_format_evenements():
    commun.verifier_format_evenements(pd.DataFrame(columns=commun.COLONNES_EVENEMENTS))
    with pytest.raises(ValueError):
        commun.verifier_format_evenements(pd.DataFrame(columns=commun.COLONNES_MESURES))


def test_maintenant_utc_a_un_fuseau():
    assert commun.maintenant_utc().utcoffset().total_seconds() == 0
