# Une alerte inondation « maison » : ce qui manque et comment y arriver

*Check-up du 17 octobre 2026, après les notebooks 06 à 09.*

## 1. Le diagnostic : quatre trous, pas un seul

Les notebooks 06 à 08 ont échoué avec les prévisions ARPEGE. Le notebook 09 (pluie radar de décembre 2025) montre que ce n'est pas qu'une
affaire de prévision météo. Il y a quatre trous, du plus grave au moins grave.

| # | Ce qui manque | Preuve dans nos données | Conséquence |
|---|---|---|---|
| 1 | **L'interprétation hydrologique** : on regarde la pluie sur la commune, alors qu'une commune est inondée par l'eau tombée sur **son bassin versant en amont**, selon la taille, la pente et l'humidité de ce bassin | Notebook 09 : Agde, Bessan ou Florensac ont été inondées avec 30 à 40 mm sur place ; l'eau venait de l'amont du fleuve Hérault. Et 380 communes ont reçu plus de 100 mm en 24 h pour 60 arrêtés | Même une pluie parfaite ne dit pas qui sera inondé |
| 2 | **Le bon horizon de temps** : sur un petit bassin, la crue arrive 1 à 6 h après l'averse. À J+1–J+3, aucune prévision ne place un orage à 10 km près | Notebooks 07 et 08 : ARPEGE prévoit autant de fortes pluies qu'il en tombe, mais pas au bon jour ni au bon endroit | L'alerte fiable se joue en **heures**, pas en jours |
| 3 | **Une prévision qui dit son incertitude** : une seule prévision ARPEGE donne un chiffre faux avec assurance | Décembre 2025 : 9 mm prévus, plus de 140 tombés | Il faut des prévisions **d'ensemble** (probabilités) |
| 4 | **Une bonne cible pour apprendre et vérifier** : les arrêtés CatNat sont tardifs, imprécis d'un jour et très incomplets | Notebook 09 : la moitié des communes très arrosées n'ont pas d'arrêté | On ne peut pas mesurer correctement les fausses alertes |

## 2. Les sources qui comblent ces trous (vérifiées le 17 octobre 2026)

| Source | Ce qu'elle apporte | Accès | Archive pour tester ? |
|---|---|---|---|
| **Coméphore** (Météo-France) | Pluie tombée heure par heure, au km, radar + pluviomètres | Gratuit, [data.gouv.fr](https://www.data.gouv.fr/datasets/reanalyses-comephore/), un fichier d'environ 220 Mo par mois | Oui, **depuis 1997**, avec 2 mois de retard |
| **API Données Radar** (Météo-France) | La même chose en temps réel, toutes les 5 min | Gratuit, clé du portail API (celle qu'on a déjà) | Non (on archive nous-mêmes) |
| **AROME Prévision Immédiate** (AROME-PI) | Prévision de pluie à 1 km pour les toutes prochaines heures | Gratuit, même portail | Non |
| **PIAF** (prévision immédiate radar, probabiliste, 5 min, jusqu'à +3 h) | Le meilleur produit pour l'alerte à quelques heures | Classée « API commerciale » sur le portail : **probablement payante**, à vérifier | Non |
| **PE-AROME** et **PE-ARPEGE** (prévisions d'ensemble Météo-France) | Plusieurs scénarios de pluie, donc une probabilité à J+1–J+2 (PE-ARPEGE va plus loin) | Gratuit, même portail | Non (on archive nous-mêmes) |
| **Ensemble ECMWF** (51 scénarios) via Open-Meteo | Probabilités à J+1–J+3, maille de 25 km | Gratuit, sans clé | Pas d'archive chez Open-Meteo |
| **SIM2** (Météo-France) | Humidité des sols chaque jour, maille de 8 km | Gratuit, data.gouv.fr | Oui, plusieurs décennies |
| **BD Topage** (OFB/IGN) | Contours des bassins versants et cours d'eau | Gratuit, [data.gouv.fr](https://www.data.gouv.fr/datasets/bassins-versant-topographiques-metropole-2025-bd-topage-r) | Sans objet (ne change pas) |
| **Vigilance archivée** (Météo-France) | Couleurs de vigilance par département, J et J+1 | Gratuit, [data.gouv.fr](https://www.data.gouv.fr/datasets/vigilance-meteorologique-archivee/) | Oui : permet enfin de **comparer Lendmain à la vigilance** |
| **APIC et Vigicrues Flash** | Avertissements officiels « pluie exceptionnelle » et « crue soudaine » par commune, calculés exactement comme on le voudrait | Abonnement **réservé aux communes et aux pros** ; carte publique seulement | Pas de données ouvertes trouvées |

## 3. La solution proposée : une alerte en deux temps

**Temps 1 : « Préparez-vous » (J+2 à J+1), probabiliste.**
Probabilité qu'un cumul exceptionnel *pour l'endroit* tombe sur le bassin versant de la commune, calculée à partir des prévisions d'ensemble
(PE-AROME, PE-ARPEGE, ECMWF) et de l'humidité des sols (SIM2). Message : vérifier le plan familial, recharger les téléphones,
monter les objets de valeur. Jamais présenté comme une certitude.

**Temps 2 : « Agissez » (de H-6 à H), sur ce qui tombe vraiment.**
Toutes les 15 minutes : pluie radar des dernières heures + prévision AROME-PI des prochaines heures, **cumulée sur le bassin versant en amont**
de chaque commune (BD Topage), comparée à la pluie **de période de retour 10, 30 ou 100 ans pour ce bassin**, calculée sur 30 ans de Coméphore.
C'est la logique d'APIC et de Vigicrues Flash, mais adressée directement aux familles, avec le plan d'évacuation (A, B, C) de Lendmain.

**Toujours** : relayer en priorité la vigilance Météo-France et Vigicrues, et rappeler que les consignes des autorités priment.

**Pour les communes sur les grandes rivières** (Aude, Orbieu, Hérault) : le modèle de crue J+3 à partir des débits Hub'Eau (notebook 04) reste la bonne approche.

## 4. Ce qu'il faut construire, dans l'ordre

1. **Climatologie de la pluie** : télécharger Coméphore 1997-2026 sur l'Aude et l'Hérault (environ 80 Go bruts, à réduire à la zone
   dès le téléchargement), en déduire pour chaque maille la pluie de période de retour 10, 30 et 100 ans sur 1 h, 3 h, 6 h et 24 h.
2. **Bassins versants** : pour chaque commune, le bassin en amont de son cours d'eau principal (BD Topage), sa surface et sa pente.
3. **Rejeu historique** : reconstituer, heure par heure, l'indicateur « pluie sur le bassin / pluie centennale » pour tous les épisodes depuis 1997,
   et regarder s'il distingue les communes inondées (arrêtés CatNat) des autres beaucoup mieux que la pluie brute du notebook 09.
   **C'est le test décisif** : si ça ne marche pas avec la pluie tombée, ça ne marchera pas avec une prévision.
4. **Ajouter l'humidité des sols** (SIM2) et refaire le rejeu.
5. **Comparer à la vigilance archivée** : Lendmain apporterait-il quelque chose de plus que la vigilance départementale ?
6. **Archiver dès maintenant** le radar, PE-AROME et AROME-PI chaque jour (comme AROME depuis le 17 octobre), pour tester en conditions réelles d'ici un an.
7. **Vérifier l'accès à PIAF** (gratuit ou payant) et demander à Météo-France ou au SCHAPI si l'historique APIC / Vigicrues Flash peut être obtenu
   pour un projet de recherche : ce serait une bien meilleure cible que les arrêtés.

## 5. Ce qui reste incertain

- Aucun de ces éléments n'a encore été testé au-delà du seul mois de décembre 2025.
- Un service qui alerte des particuliers engage une responsabilité. Il faudra un avis juridique avant de lancer une alerte maison, au-delà d'un relais des alertes officielles.
- La valeur de Lendmain ne dépend pas de cette alerte : la préparation (plan familial, évacuation, recommandations) et le risque futur restent la différence.

## 6. Résultat du test décisif (18 octobre 2026, notebook 10)

Sur 2015-2026, avec 1 jour d'alerte par commune et par an, la pluie radar rapportée à la pluie habituelle de la commune repère
**82 % des 994 inondations reconnues** (contre 74 % pour la pluie brute, radar ou pluviomètres). Le cumul sur le bassin versant
en amont n'apporte qu'un petit gain, et seulement pour les communes en aval des grandes rivières. Le test est donc à moitié positif :
l'alerte « Agissez » fondée sur la pluie qui tombe est réaliste, mais le bassin versant n'est pas la pièce manquante.
L'étape suivante est de mesurer combien d'heures d'avance cette alerte aurait laissé.
