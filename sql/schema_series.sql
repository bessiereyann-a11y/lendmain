-- Tables des séries qui vivaient hors de DuckDB (chargées par nettoyage/charger_series.py).
-- Heures en UTC, comme le reste de la base.

-- Pluie radar Coméphore par commune (écrite par modeles/bassins.py, un parquet par mois)
--   pluie_locale_mm : maille la plus arrosée dans un carré de 7 km autour de la commune
--   pluie_bassin_mm : pluie moyenne sur le bassin versant en amont
CREATE OR REPLACE TABLE pluie_radar_commune (
    code_insee       VARCHAR   NOT NULL,
    date_mesure      TIMESTAMP NOT NULL,  -- heure UTC
    pluie_locale_mm  REAL,
    pluie_bassin_mm  REAL,
    PRIMARY KEY (code_insee, date_mesure)
);

-- Vent, pression, humidité (collecte/open_meteo_atmosphere.py, format commun des mesures)
--   source : open_meteo_era5 (observé) ou open_meteo_ecmwf (prévu, indicateur suffixé _prevu_jN)
CREATE OR REPLACE TABLE atmosphere (
    source        VARCHAR   NOT NULL,
    code_point    VARCHAR   NOT NULL,  -- 'mer' ou 'bassin'
    code_insee    VARCHAR,             -- vide pour le point en mer
    indicateur    VARCHAR   NOT NULL,
    valeur        DOUBLE,
    unite         VARCHAR,
    date_mesure   TIMESTAMP NOT NULL,  -- heure UTC
    date_collecte TIMESTAMP,
    PRIMARY KEY (source, code_point, indicateur, date_mesure)
);
