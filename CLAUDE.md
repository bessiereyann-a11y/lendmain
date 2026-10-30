# Lendmain — contexte du projet pour Claude Code

## En bref
Lendmain aide les familles et les professionnels à anticiper les risques naturels, aujourd'hui et demain (projections 2030-2050), et leur dit concrètement quoi faire, combien ça coûte et contre quoi ça protège.
Priorité absolue : la survie (protéger les vies), puis la résilience durable, la protection des biens, la sécurité financière.

## Qui je suis
Je suis en reconversion : formation data analyst DataBird (début 14/09/2026, 3 mois). Ce projet sert d'abord mon portfolio, avec une possible suite en startup.
Je débute : explique chaque étape, commente le code en français, privilégie des solutions simples avant les solutions avancées.
Sois honnête avec moi : signale clairement les erreurs, les risques et les mauvaises idées, ne valide pas juste pour me faire plaisir.

## Décisions déjà prises
- Nom de travail : Lendmain (lendemain + « lend a hand »). Disponibilité INPI à vérifier. Le nom n'apparaît que dans config/projet.yaml pour pouvoir le changer facilement.
- MVP : un seul risque (inondation) sur deux départements voisins, Aude (11) et Hérault (34). Collecte et dashboard sur les deux ; modèle de crue à J+3 d'abord sur le bassin de l'Aude, puis l'Hérault.
- Architecture extensible multi-risques dès le départ : une colonne type de risque plutôt qu'une table par risque, un collecteur par source, risques actifs listés dans config/risques.yaml.
- Différenciation : risque futur (projections climatiques) + impact financier + recommandations actionnables.
- Plan familial « Mon ancre » : point de retrouvailles, qui fait quoi, contact relais hors zone.
- Évacuation en 3 niveaux : Plan A en voiture, Plan B à pied (point haut le plus proche), Plan C rester à l'abri en hauteur.
- Hors connexion : export GPX vers une app GPS hors ligne (Organic Maps), carte téléchargée, version papier. Boutons Waze / Google Maps / Plans en complément.
- Recommandations indépendantes : toute offre partenaire est signalée.
- L'app rappelle toujours que les consignes des autorités priment.

## Sources de données (open data)
Géorisques (arrêtés catastrophe naturelle, zones inondables), Hub'Eau hydrométrie (hauteurs et débits), meteo.data.gouv.fr (précipitations), DRIAS (projections climatiques), DVF (prix immobiliers), INSEE (population par commune).

## Stack
Python (pandas, requests), DuckDB pour commencer (schéma dans sql/schema.sql), notebooks Jupyter pour l'exploration, scikit-learn pour les modèles, un outil de dashboard (Power BI, Looker Studio ou Tableau selon la formation). GitHub pour versionner.

## Arborescence
- config/ : projet.yaml (nom, département), risques.yaml (risques actifs et sources)
- collecte/ : un script par source, même format de sortie
- data/brut, data/propre : données (non versionnées)
- sql/ : schéma et requêtes
- notebooks/ : exploration
- modeles/ : un modèle par risque, structure commune
- reco/ : catalogue des actions de prévention
- app/ : dashboard et interfaces
- docs/ : notes, méthode, sources

## Feuille de route
- Phase 0, fondations (oct. 2026) : repo, environnement Python, cadrage, choix du département.
- Phase 1, MVP portfolio (oct.-déc. 2026) : collecte, nettoyage, exploration, dashboard, modèle crues à J+3, catalogue de recommandations.
- Phase 2, validation (janv.-mars 2027) : entretiens utilisateurs, prototype.
- Phase 3, lancement (avr.-juin 2027) : une seule porte d'entrée (particuliers ou pros).
- Phase 4, extension (fin 2027) : multi-risques, second public, alertes, assistant IA, guidage intégré.

## Maquettes
Esquisse produit, directions de marque et logos : https://claude.ai/artifact/QecG5eDZACLECMF7MAUWNo

## Avancement (4 octobre 2026)
- Phase 0 terminée : environnement Python, Git (dépôt privé GitHub), départements choisis.
- Collecteurs écrits et testés (sortie dans data/brut/, format commun dans collecte/commun.py) :
  hubeau_hydrometrie.py (hauteurs et débits temps réel, option --depuis pour l'historique journalier),
  georisques.py (communes, arrêtés CatNat, AZI/TRI/PPR), meteo.py (pluie horaire Météo-France, option --depuis).
- Historique depuis 2015 collecté et chargé (crue d'octobre 2018 visible : pluie et débits).
- Notebook 01 : exploration Hub'Eau (stations « altitude » à écarter, crue de l'Aude aval du 3/10 probablement venue de l'Orbieu).
- sql/schema.sql aligné sur les collecteurs.
- Nettoyage fait (étapes 1 à 5) : nettoyage/nettoyer.py (data/brut -> data/propre), puis
  nettoyage/charger_duckdb.py (data/propre -> data/lendmain.duckdb, recréée à chaque lancement,
  contrôles dans sql/controles.sql). Heures stockées en UTC.
- Modèle de crue J+3 (Saint-Marcel-sur-Aude) : modeles/crue_j3.py + notebooks 02 (sans prévision),
  03 (plafond pluie parfaite), 04 (vraies prévisions ARPEGE archivées via collecte/open_meteo.py, depuis 21/01/2024).
- Tableau de bord Streamlit (app/tableau_de_bord.py, lancement : .venv/bin/streamlit run app/tableau_de_bord.py) :
  onglet En direct (Hub'Eau temps réel + pluie Météo-France + prévision ARPEGE Open-Meteo, un modèle par jeu de
  stations qui transmettent, modeles/direct_j3.py), communes (carte, fiche, recommandations en menus dépliants),
  stations, débits/pluie, historique du modèle. Vues SQL dans sql/vues_dashboard.sql, export CSV/Parquet dans
  data/propre/dashboard pour un outil BI ; probabilités via modeles/predire_j3.py (à relancer après charger_duckdb.py).
- Catalogue de recommandations : reco/actions_inondation.csv (27 actions, sources officielles uniquement, aucune
  offre partenaire), chargé dans actions_prevention. Peu de contenu spécifique « pro » : à compléter.
- Ne pas lancer de serveur Streamlit de test pendant que Yann utilise le tableau de bord (ports 8501/8502).
- Clé API Météo-France rangée par Yann dans .env (METEOFRANCE_API_KEY, ignoré par Git) : ne jamais l'afficher.
- Prévision AROME (Météo-France, API WCS, maille 1 km, jusqu'à +51 h) : collecte/meteofrance_arome.py
  (clé lue par commun.lire_cle_api, environ 1 min car une requête par heure). Bouton « Comparer avec AROME »
  dans l'onglet En direct : affichage seulement, le modèle J+3 utilise toujours ARPEGE.
- Notebook 05 (9 octobre) : vent marin de sud-est, pression, humidité de l'air et du sol (collecte/open_meteo_atmosphere.py,
  ERA5 + prévisions ECMWF, lus par modeles/atmosphere_j3.py, hors DuckDB). Gain quasi nul car redondant avec la pluie
  prévue : le modèle J+3 du 04 est conservé. Archive du vent prévu ARPEGE chez Open-Meteo : seulement depuis août 2026.
- Notebook 06 (17 octobre) : pré-alerte J+1 à J+3 par commune (Aude), cible = débuts d'inondation CatNat, pluie des
  3 pluviomètres voisins (modeles/prealerte_communes.py ; ARPEGE désormais collecté sur 16 postes). 2015-2022 avec pluie
  parfaite : ~80 % des inondations vues pour ~2,5 jours d'alerte à tort par commune et par an, régression logistique à peine
  meilleure que la règle « pluie à venir ≥ 80 mm ». Test ARPEGE 2024-2026 : 1 inondation vue sur 9 (ARPEGE a raté l'orage
  du 15/12/2025) ; trop peu d'épisodes pour conclure. Pistes : Hérault, archiver AROME, prévisions d'ensemble, lame d'eau radar.
- Notebook 07 (17 octobre) : même pré-alerte sur Aude + Hérault (36 pluviomètres, ARPEGE collecté sur 36 postes).
  Test ARPEGE 2024-2026 : 75 inondations dont 51 le 18/12/2025 (Hérault) ; 7 vues sur 75 aux seuils appris sur le passé.
  ARPEGE sous-estime les gros cumuls ; baisser le seuil à 50 mm donne ~50 % vues mais ~16 jours d'alerte à tort/commune/an.
  La zone touchée est bien vue la veille, pas la commune : piste = pré-vigilance par zone, archiver AROME, ensembles, radar.
- Notebook 08 (17 octobre) : pré-vigilance par zone (10 zones k-moyennes). Pluie parfaite : ~70 % des gros épisodes vus
  pour ~4 jours d'alerte à tort/zone/an ; ARPEGE 2024-2026 : 0 gros épisode sur 6 à 80 mm. ARPEGE n'est pas biaisé en
  fréquence (correction par quantiles inutile) : il rate le moment et le lieu. Conclusion : pas d'alerte maison J+1 à J+3
  hors grandes rivières, relayer la vigilance. AROME archivé chaque jour depuis le 17/10/2026 (collecte/archiver_arome.sh,
  tâche planifiée de l'app Claude à 9 h ; launchd/cron bloqués par macOS sur le Bureau).
- Notebook 09 + docs/alerte_maison_diagnostic.md (17 octobre) : pluie radar Coméphore (data.gouv, 1 km, horaire, depuis 1997,
  données brutes dans data/brut/comephore) sur décembre 2025. 380 communes > 100 mm/24 h pour 60 arrêtés ; les communes en aval
  du fleuve Hérault inondées avec 30-40 mm sur place. Il manque surtout la pluie sur le bassin versant amont rapportée à sa
  période de retour (logique APIC / Vigicrues Flash), puis l'horizon de quelques heures (radar, AROME-PI) et les ensembles (PE-AROME).
- Notebook 10 (18 octobre) : test décisif 2015-2026 avec la pluie radar Coméphore (collecte/comephore.py, 140 mois découpés
  dans data/brut/comephore/zone_AAAAMM.npz ; relief IGN collecte/relief.py ; bassins et séries par commune modeles/bassins.py,
  séries dans data/propre/comephore_communes). À 1 jour d'alerte/commune/an : pluie brute 74 % des 994 inondations vues
  (radar = pluviomètres), pluie ÷ pluie habituelle (médiane des maxima annuels) 82 %. Le bassin amont n'aide qu'un peu
  (grandes rivières 81 % vs 78 %). Test à moitié positif : détection possible, gain du bassin infirmé. Prochain test : avance en heures.
- Notebook 11 (18 octobre) : viser 90 %. Score retenu (bassins.score_alerte) = max(moyenne des rapports locaux 3 h et 24 h,
  rapport bassin 24 h), référence = moyenne des maxima annuels lissée sur 10 km. Vérifié sur 2021-2026 jamais vues (référence
  calculée sur 2015-2020) : 90,8 % des inondations vues pendant la période officielle de l'arrêté (début-1 à fin+1, max 7 j),
  mais 60 % avec ±1 jour autour du début (décembre 2025). Sol mouillé, voisins, population, historique, saison, gradient boosting : aucun gain.
- Onglet « Alertes officielles » (21 octobre, app/alertes_officielles.py, premier onglet du tableau de bord) : vigilance
  Météo-France, Vigicrues, lien APIC, traduits en gestes pour la famille. Au 25/10 l'API Vigilance répond 403 : la clé du
  .env n'est pas abonnée à cette API (à faire par Yann sur le portail des API Météo-France) ; la page l'affiche proprement.
- Page « Mon trajet » (21 octobre, application séparée : .venv/bin/streamlit run app/mon_trajet.py --server.port 8503) :
  gués et routes inondables OpenStreetMap (collecte/osm_gues.py), zones inondables traversées, conseils (reco/conseils_trajet.csv),
  plan de repli, export GPX ; trajets du foyer dans config/trajets.yaml, calcul dans modeles/mon_trajet.py. Au 25/10 le calcul
  d'itinéraire IGN (data.geopf.fr/navigation/itineraire) répond 404 même sur l'exemple officiel, et la ressource bdtopo-osrm
  n'est plus listée dans getcapabilities (restent bdtopo-pgr, bdtopo-valhalla) : réessayer, sinon changer de ressource.
- Branches gksidj (notebooks 05-11), 3lm6zd (Alertes officielles) et p7c3fm (Mon trajet) fusionnées dans main le 25/10.
- Outils : SQL dans DBeaver (connexion DuckDB en mémoire + read_csv_auto) ou commande duckdb (-ui).

## Fiabilisation (30 octobre)
Neuf chantiers fusionnés dans la branche chantier/integration (non poussée) :
- 2. Versions figées dans requirements.txt (dont scipy et pillow) ; requirements-dev.txt = requirements.txt + pytest + ruff.
- 3. Tests pytest dans tests/ (sans Internet ni data/) et intégration continue .github/workflows/tests.yml
  (installe requirements-dev.txt). Lancement : .venv/bin/pytest
- 4. Archivage AROME fiabilisé : collecte/archiver_arome.sh (3 tentatives, vérification du fichier du jour, journal dans
  data/journal/, option --rattrapage des calculs manqués) ; workflow GitHub Actions archiver_arome.yml prêt mais
  désactivé (secret METEOFRANCE_API_KEY à créer, cron à décommenter).
- 5. Clés primaires sur mesures, evenements, zonages (sql/schema.sql) et charger_duckdb.py --incremental (garde la base,
  ajoute seulement le nouveau) ; contrôles ajoutés dans sql/controles.sql.
- 6. Reprise réseau commune : commun.requete_avec_reprise (attente croissante, Retry-After sur 429, arrêt immédiat sur
  404/401/403, journal data/brut/journal_reseau.log), utilisée par tous les collecteurs, y compris meteofrance_arome.py.
- 7. pipeline.py : collecte -> nettoyage -> chargement (charger_duckdb.py puis charger_series.py) -> prédiction -> export.
  Options --sans-reseau et --a-sec (affiche le plan sans rien lancer).
- 8. Séries radar Coméphore et atmosphère dans DuckDB : nettoyage/charger_series.py, sql/schema_series.sql.
- 9. Méthode du score d'exposition à l'adresse écrite avant le code (seuils de validation/abandon figés) :
  docs/methode_score_exposition_adresse.md.
- 10. Bandeau « Fraîcheur des données » dans le tableau de bord (app/fraicheur.py) : à jour / en retard / en panne par source.
- Mis de côté pour l'instant, sur décision de Yann : la carte d'itinéraire et l'export GPX de « Mon trajet »
  (le calcul d'itinéraire IGN ne répond plus, voir plus haut).

## Prochaine étape
Dashboard BI (outil de la formation DataBird) à partir de data/propre/dashboard ; recommandations « pro » ; modèle J+3 sur l'Hérault ; alerte maison : mesurer l'avance en heures de l'alerte radar (notebook 10), puis radar en direct + AROME-PI. Restent à collecter : DRIAS, DVF.
