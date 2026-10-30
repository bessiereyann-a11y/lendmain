"""Classement des arrêtés CatNat et des documents « submersion marine » (sans Internet)."""
import georisques as g


def test_libelles_catnat():
    # l'inondation par la pluie reste de l'inondation
    assert g.code_risque_depuis_libelle("Inondations et/ou Coulées de Boue") == "inondation"
    assert g.code_risque_depuis_libelle("Inondations par remontées de nappe phréatique") == "inondation"
    # la mer a son propre code
    assert g.code_risque_depuis_libelle("Inondations par submersion marine") == "submersion_marine"
    assert g.code_risque_depuis_libelle("Chocs Mécaniques liés à l'action des Vagues") == "submersion_marine"
    assert g.code_risque_depuis_libelle("Tempête") == "tempete"


def test_documents_submersion():
    assert g.concerne_submersion_marine("Inondation - Par submersion marine")
    assert g.concerne_submersion_marine("PPR Gruissan", "PPRN-L")
    assert g.concerne_submersion_marine("PPRL de Sète")
    assert not g.concerne_submersion_marine("Inondation - Par une crue à débordement lent", "PPRN-I")
    assert not g.concerne_submersion_marine(None)


def test_codes_dans_charger_duckdb():
    # sinon la clé étrangère evenements -> risques bloquerait le chargement
    import yaml
    import charger_duckdb
    assert "submersion_marine" in charger_duckdb.LIBELLES_RISQUES
    with open(charger_duckdb.RACINE / "config" / "risques.yaml", encoding="utf-8") as f:
        assert "submersion_marine" in yaml.safe_load(f)["risques"]
