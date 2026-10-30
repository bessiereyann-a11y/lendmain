"""Les CSV du catalogue reco/ ont les colonnes attendues et des valeurs cohérentes."""
from pathlib import Path

import pandas as pd

import mon_trajet

RECO = Path(__file__).resolve().parent.parent / "reco"

COLONNES_ACTIONS = ["id", "code_risque", "moment", "public", "priorite", "priorite_libelle", "titre",
                    "action", "cout_min_eur", "cout_max_eur", "note_cout", "niveau_evacuation",
                    "condition_exposition", "protege_contre", "aides", "offre_partenaire",
                    "source_nom", "source_url"]
COLONNES_CONSEILS = ["id", "type_point", "moment", "priorite", "conseil", "source_nom", "source_url"]


def test_actions_inondation():
    df = pd.read_csv(RECO / "actions_inondation.csv")
    assert list(df.columns) == COLONNES_ACTIONS
    assert df["id"].is_unique
    assert df[["titre", "action", "source_url"]].notna().all().all()
    assert df["source_url"].str.startswith("http").all()
    assert set(df["offre_partenaire"]) <= {"oui", "non"}  # toute offre partenaire est signalée
    couts = df.dropna(subset=["cout_min_eur", "cout_max_eur"])
    assert (couts["cout_min_eur"] <= couts["cout_max_eur"]).all()


def test_conseils_trajet():
    df = pd.read_csv(RECO / "conseils_trajet.csv")
    assert list(df.columns) == COLONNES_CONSEILS
    assert df["id"].is_unique
    assert df["conseil"].notna().all()
    # chaque type de point cité doit exister dans mon_trajet.NIVEAUX (ou « tous »)
    assert set(df["type_point"]) <= set(mon_trajet.NIVEAUX) | {"tous"}
