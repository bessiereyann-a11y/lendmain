-- Schéma DuckDB, pensé multi-risques
-- Les colonnes suivent les formats communs des collecteurs (collecte/commun.py).
--
-- Avancement des données (octobre 2026) :
--   communes          <- collecte/georisques.py (geo.api.gouv.fr, INSEE)         collecté
--   points_mesure     <- hubeau_hydrometrie.py (stations), meteo.py (postes)     collecté
--   mesures           <- hubeau (hauteur_eau_m, debit_m3s), meteo (pluie_mm)    collecté
--   evenements        <- georisques.py (arrêtés CatNat)                         collecté
--   zonages           <- georisques.py (AZI, TRI, PPR)                           collecté
--   projections       <- DRIAS                                                   à faire
--   actions_prevention <- reco/actions_inondation.csv (sources officielles)      fait
--   (prix immobiliers DVF : à faire, table à définir)
--   Chargement : nettoyage/nettoyer.py (data/brut -> data/propre), puis
--   nettoyage/charger_duckdb.py (data/propre -> data/lendmain.duckdb).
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
-- Une ligne = un arrêté pour une commune et un type de péril
-- (un même arrêté peut couvrir plusieurs périls : ce n'est pas un doublon)
CREATE TABLE IF NOT EXISTS evenements (
  code_risque TEXT REFERENCES risques(code_risque),
  source TEXT,
  identifiant TEXT,     -- identifiant chez la source, ex. code national CatNat
  code_insee TEXT REFERENCES communes(code_insee),
  date_debut DATE,
  date_fin DATE,
  date_publication DATE, -- ex. parution au Journal officiel
  description TEXT,      -- libellé d'origine
  date_collecte TIMESTAMP,
  -- Clé « métier » : un arrêté (identifiant) pour une commune, un péril (description)
  -- et une période. Même clé que nettoyage/nettoyer.py (CLES["catnat"]) : un arrêté
  -- peut couvrir plusieurs périls rangés sous le même code_risque (ex. « Inondations
  -- et coulées de boue » et « Inondations par remontées de nappe ») ou plusieurs
  -- périodes ; sans description et dates dans la clé, INSERT OR IGNORE les jetterait.
  -- UNIQUE plutôt que PRIMARY KEY car l'identifiant pourrait manquer (NULL autorisé).
  UNIQUE (source, identifiant, code_insee, code_risque, description, date_debut, date_fin)
);
-- Stations hydrométriques (Hub'Eau) et postes météo : là où sont prises les mesures
CREATE TABLE IF NOT EXISTS points_mesure (
  code_point TEXT,
  source TEXT,          -- hubeau, meteo
  nom TEXT,
  cours_eau TEXT,       -- vide pour les postes météo
  code_insee TEXT,
  latitude DOUBLE,
  longitude DOUBLE,
  altitude_m DOUBLE,
  type_point TEXT,      -- riviere, plan_eau_ouvrage (altitude), source_karst (nappe), pluviometre, poste_sans_pluie
  a_des_mesures BOOLEAN, -- faux = station muette lors de la dernière collecte
  PRIMARY KEY (source, code_point)
);
-- Une ligne = une valeur d'un point de mesure à un instant (heures en UTC)
CREATE TABLE IF NOT EXISTS mesures (
  code_risque TEXT,
  source TEXT,
  code_point TEXT,      -- voir points_mesure
  code_insee TEXT,
  indicateur TEXT,      -- ex. pluie_mm, hauteur_eau_m, debit_m3s
  valeur DOUBLE,
  unite TEXT,
  date_mesure TIMESTAMP,
  date_collecte TIMESTAMP,
  -- Une seule valeur par point, indicateur et instant (date_collecte n'en fait pas
  -- partie : recollecter la même heure ne doit pas créer de doublon)
  PRIMARY KEY (source, code_point, indicateur, date_mesure)
);
-- Documents qui décrivent le risque d'une commune (AZI, TRI, PPR)
CREATE TABLE IF NOT EXISTS zonages (
  code_insee TEXT REFERENCES communes(code_insee),
  source TEXT,
  type_document TEXT,   -- AZI, TRI, PPR
  identifiant TEXT,
  libelle TEXT,
  detail TEXT,          -- risques concernés ou zones réglementaires
  date_reference DATE,
  concerne_inondation BOOLEAN,
  -- Un document (identifiant) d'un type donné pour une commune
  UNIQUE (code_insee, source, type_document, identifiant)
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
-- Catalogue des actions de prévention (source versionnée : reco/actions_inondation.csv)
-- Uniquement des sources officielles ; aucune offre partenaire (offre_partenaire = 'non')
CREATE TABLE IF NOT EXISTS actions_prevention (
  id TEXT PRIMARY KEY,         -- ex. INO-001
  code_risque TEXT REFERENCES risques(code_risque),
  moment TEXT,                 -- avant, pendant, apres
  public TEXT,                 -- famille, pro, les_deux
  priorite INTEGER,            -- 1 = vie, 2 = résilience (logement), 3 = biens, 4 = finances
  priorite_libelle TEXT,
  titre TEXT,
  action TEXT,                 -- en français simple
  cout_min_eur DOUBLE,         -- ordre de grandeur officiel quand il existe (souvent HT, prix 2011)
  cout_max_eur DOUBLE,
  note_cout TEXT,
  niveau_evacuation TEXT,      -- voiture (Plan A), a_pied_point_haut (Plan B), abri_sur_place (Plan C)
  condition_exposition TEXT,   -- toutes, zone_inondable (AZI/TRI/PPR), ppr_inondation
  protege_contre TEXT,
  aides TEXT,
  offre_partenaire TEXT,       -- toujours 'non' : recommandations indépendantes
  source_nom TEXT,
  source_url TEXT
);
-- Probabilités de crue calculées par le modèle J+3 (remplie par modeles/predire_j3.py)
CREATE TABLE IF NOT EXISTS predictions_crue (
  code_point TEXT,       -- station cible, ex. Y145202001 (Saint-Marcel-sur-Aude)
  jour DATE,             -- jour J où la prévision est faite (le soir)
  version TEXT,          -- sans_prevision, avec_prevision_arpege
  probabilite DOUBLE,    -- probabilité de dépasser le seuil entre J+1 et J+3
  alerte BOOLEAN,        -- probabilite >= 0,5
  seuil_m3s DOUBLE,
  periode TEXT           -- apprentissage (résultat flatteur) ou test (résultat honnête)
);
