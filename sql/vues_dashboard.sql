-- Vues pour le dashboard, quel que soit l'outil (Power BI, Tableau, Looker Studio, Streamlit...).
-- Créées par nettoyage/charger_duckdb.py, puis exportées en CSV et Parquet dans
-- data/propre/dashboard/ par nettoyage/exporter_dashboard.py.
-- Une vue = une requête enregistrée : elle se recalcule à chaque lecture.

-- 1. Communes : population, historique des arrêtés inondation et documents de zonage
CREATE OR REPLACE VIEW v_communes_risque AS
WITH arretes AS (
  SELECT code_insee,
         count(*) AS nb_arretes_inondation,
         count(*) FILTER (WHERE date_debut >= DATE '2000-01-01') AS nb_arretes_inondation_depuis_2000,
         max(date_debut) AS dernier_arrete_inondation
  FROM evenements WHERE code_risque = 'inondation' GROUP BY code_insee
), docs AS (
  SELECT code_insee,
         bool_or(type_document = 'AZI') AS a_azi,
         bool_or(type_document = 'TRI') AS a_tri,
         bool_or(type_document = 'PPR' AND concerne_inondation) AS a_ppr_inondation
  FROM zonages GROUP BY code_insee
)
SELECT c.code_insee, c.nom, c.departement, c.population, c.latitude, c.longitude,
       coalesce(a.nb_arretes_inondation, 0) AS nb_arretes_inondation,
       coalesce(a.nb_arretes_inondation_depuis_2000, 0) AS nb_arretes_inondation_depuis_2000,
       a.dernier_arrete_inondation,
       coalesce(d.a_azi, false) AS a_azi,
       coalesce(d.a_tri, false) AS a_tri,
       coalesce(d.a_ppr_inondation, false) AS a_ppr_inondation
FROM communes c
LEFT JOIN arretes a USING (code_insee)
LEFT JOIN docs d USING (code_insee);

-- 2. Seuil statistique de chaque station de rivière : 99e centile du débit max
--    journalier sur 2015-2022 (même règle que le modèle ; pas un seuil officiel Vigicrues)
CREATE OR REPLACE VIEW v_seuils_stations AS
SELECT code_point, quantile_cont(valeur, 0.99) AS seuil_debit_m3s, count(*) AS nb_jours
FROM mesures
WHERE indicateur = 'debit_max_journalier_m3s'
  AND date_mesure < TIMESTAMP '2023-01-01'
GROUP BY code_point
HAVING count(*) >= 365;  -- au moins un an de données pour que le seuil ait un sens

-- 3. Dernier relevé temps réel de chaque station de rivière, comparé à son seuil
CREATE OR REPLACE VIEW v_stations_dernier_niveau AS
WITH dernier AS (
  SELECT code_point, indicateur, valeur, date_mesure,
         row_number() OVER (PARTITION BY code_point, indicateur ORDER BY date_mesure DESC) AS rang
  FROM mesures
  WHERE source = 'hubeau' AND indicateur IN ('hauteur_eau_m', 'debit_m3s')
), par_station AS (
  -- une ligne par station : hauteur et débit les plus récents côte à côte
  SELECT code_point,
         max(valeur) FILTER (WHERE indicateur = 'hauteur_eau_m') AS hauteur_m,
         max(valeur) FILTER (WHERE indicateur = 'debit_m3s') AS debit_m3s,
         max(date_mesure) AS date_releve_utc
  FROM dernier WHERE rang = 1
  GROUP BY code_point
)
SELECT p.code_point, p.nom, p.cours_eau, p.code_insee, p.latitude, p.longitude,
       d.hauteur_m, d.debit_m3s, d.date_releve_utc, s.seuil_debit_m3s,
       round(d.debit_m3s / s.seuil_debit_m3s, 2) AS ratio_seuil,
       CASE
         WHEN s.seuil_debit_m3s IS NULL OR d.debit_m3s IS NULL THEN 'pas de seuil'
         WHEN d.debit_m3s >= s.seuil_debit_m3s THEN 'au-dessus du seuil'
         WHEN d.debit_m3s >= 0.5 * s.seuil_debit_m3s THEN 'à surveiller'
         ELSE 'normal'
       END AS statut
FROM points_mesure p
JOIN par_station d ON d.code_point = p.code_point
LEFT JOIN v_seuils_stations s ON s.code_point = p.code_point
WHERE p.source = 'hubeau' AND p.type_point = 'riviere';

-- 4. Débits et hauteurs journaliers par station de rivière (historique)
CREATE OR REPLACE VIEW v_debits_journaliers AS
SELECT m.code_point, p.nom, p.cours_eau, m.date_mesure::DATE AS jour,
       max(m.valeur) FILTER (WHERE m.indicateur = 'debit_max_journalier_m3s') AS debit_max_m3s,
       max(m.valeur) FILTER (WHERE m.indicateur = 'debit_moyen_journalier_m3s') AS debit_moyen_m3s,
       max(m.valeur) FILTER (WHERE m.indicateur = 'hauteur_max_journaliere_m') AS hauteur_max_m
FROM mesures m
JOIN points_mesure p ON p.source = m.source AND p.code_point = m.code_point
WHERE m.indicateur IN ('debit_max_journalier_m3s', 'debit_moyen_journalier_m3s', 'hauteur_max_journaliere_m')
  AND p.type_point = 'riviere'
GROUP BY ALL;

-- 5. Pluie journalière par pluviomètre (somme des 24 heures, jour UTC)
CREATE OR REPLACE VIEW v_pluie_journaliere AS
SELECT m.code_point, p.nom, p.code_insee, p.latitude, p.longitude,
       m.date_mesure::DATE AS jour, round(sum(m.valeur), 1) AS pluie_mm,
       count(*) AS nb_heures_mesurees
FROM mesures m
JOIN points_mesure p ON p.source = m.source AND p.code_point = m.code_point
WHERE m.indicateur = 'pluie_mm'
GROUP BY ALL;

-- 6. Alertes du modèle J+3 à Saint-Marcel-sur-Aude, avec le débit observé
CREATE OR REPLACE VIEW v_alertes_modele AS
SELECT pc.jour, pc.code_point, p.nom AS station, pc.version, round(pc.probabilite, 3) AS probabilite,
       pc.alerte, pc.seuil_m3s, pc.periode, d.debit_max_m3s AS debit_max_jour_m3s
FROM predictions_crue pc
LEFT JOIN points_mesure p ON p.source = 'hubeau' AND p.code_point = pc.code_point
LEFT JOIN v_debits_journaliers d ON d.code_point = pc.code_point AND d.jour = pc.jour;
