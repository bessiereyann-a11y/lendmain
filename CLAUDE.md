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

## Prochaine étape
Phase 0 : environnement Python, Git (dépôt privé GitHub) et choix des départements faits. Reste : écrire le premier collecteur (Géorisques ou Hub'Eau).
