-- Schéma DuckDB, pensé multi-risques
CREATE TABLE IF NOT EXISTS risques (
  code_risque TEXT PRIMARY KEY,
  libelle TEXT,
  actif BOOLEAN
);
CREATE TABLE IF NOT EXISTS communes (
  code_insee TEXT PRIMARY KEY,
  nom TEXT,
  departement TEXT,
  population INTEGER,
  latitude DOUBLE,
  longitude DOUBLE
);
CREATE TABLE IF NOT EXISTS evenements (
  id INTEGER PRIMARY KEY,
  code_risque TEXT REFERENCES risques(code_risque),
  code_insee TEXT REFERENCES communes(code_insee),
  date_debut DATE,
  date_fin DATE,
  source TEXT,
  description TEXT
);
CREATE TABLE IF NOT EXISTS mesures (
  code_insee TEXT,
  source TEXT,
  indicateur TEXT,      -- ex. pluie_mm, hauteur_eau_m, debit_m3s
  valeur DOUBLE,
  unite TEXT,
  date_mesure TIMESTAMP
);
CREATE TABLE IF NOT EXISTS projections (
  code_insee TEXT,
  code_risque TEXT,
  indicateur TEXT,
  horizon INTEGER,      -- ex. 2030, 2050
  scenario TEXT,
  valeur DOUBLE,
  source TEXT
);
CREATE TABLE IF NOT EXISTS actions_prevention (
  id INTEGER PRIMARY KEY,
  code_risque TEXT REFERENCES risques(code_risque),
  titre TEXT,
  public TEXT,          -- particulier, pro, les_deux
  type_bien TEXT,
  priorite INTEGER,     -- 1 = survie, 2 = logement, 3 = biens, 4 = finances
  cout_min DOUBLE,
  cout_max DOUBLE,
  protege_contre TEXT,
  aides TEXT,
  source TEXT
);
