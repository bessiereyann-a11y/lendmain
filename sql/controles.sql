-- Requêtes de contrôle après chargement de data/lendmain.duckdb
-- (lancées par nettoyage/charger_duckdb.py, réutilisables dans DBeaver)

-- 1. Nombre de lignes par table
SELECT 'risques' AS table_, count(*) AS lignes FROM risques
UNION ALL SELECT 'communes', count(*) FROM communes
UNION ALL SELECT 'points_mesure', count(*) FROM points_mesure
UNION ALL SELECT 'mesures', count(*) FROM mesures
UNION ALL SELECT 'evenements', count(*) FROM evenements
UNION ALL SELECT 'zonages', count(*) FROM zonages;

-- 2. Mesures : période couverte et valeurs par source et indicateur (heures en UTC)
SELECT source, indicateur, unite, count(*) AS lignes,
       min(date_mesure) AS premiere, max(date_mesure) AS derniere,
       min(valeur) AS mini, max(valeur) AS maxi
FROM mesures GROUP BY ALL ORDER BY source, indicateur;

-- 3. Événements : période couverte par type de risque
SELECT code_risque, count(*) AS arretes, min(date_debut) AS premier, max(date_debut) AS dernier
FROM evenements GROUP BY ALL ORDER BY arretes DESC;

-- 4. Points de mesure par source et type
SELECT source, type_point, a_des_mesures, count(*) AS points
FROM points_mesure GROUP BY ALL ORDER BY ALL;

-- 5. Cohérence : chaque mesure a un point connu et une commune connue (on attend 0 et 0)
SELECT
  (SELECT count(*) FROM mesures m ANTI JOIN points_mesure p
     ON p.source = m.source AND p.code_point = m.code_point) AS mesures_sans_point,
  (SELECT count(*) FROM mesures m ANTI JOIN communes c ON c.code_insee = m.code_insee) AS mesures_sans_commune;
