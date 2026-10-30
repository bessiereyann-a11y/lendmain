# Méthode : score d'exposition au risque climatique à l'adresse (inondation)

> Statut : protocole écrit **avant tout code** (30/10/2026). Les seuils de validation et
> d'abandon ci-dessous sont fixés maintenant et ne seront pas modifiés après avoir vu les résultats.
> Aucun code de score n'existe encore.

## 1. La question posée

Pour une adresse de l'Aude (11) ou de l'Hérault (34) : **le bâtiment à cette adresse a-t-il
une probabilité nettement plus forte que ses voisins de la même commune d'être touché par l'eau
lors d'une grosse crue ?**

Trois précisions honnêtes :
- On classe les adresses entre elles (« plus exposée / moins exposée ») ; on ne promet pas
  une probabilité exacte ni une hauteur d'eau.
- Le score doit faire **mieux que ce que l'État publie déjà** (être ou non en zone AZI/PPRI).
  Sinon il n'apporte rien et on garde l'information officielle.
- Le risque futur (DRIAS 2030-2050) viendra plus tard, en modulant ce score ; il n'est pas
  validable aujourd'hui (pas de vérité terrain du futur).

## 2. Sources

| Source | Ce qu'on en prend | Lien |
|---|---|---|
| BAN (Base Adresse Nationale) | point de l'adresse, `type_position` (entrée, bâtiment, parcelle, segment, interpolé…) | https://adresse.data.gouv.fr/data/ban/adresses/latest/csv/ |
| BD TOPO IGN, couche BATIMENT | emprise du bâtiment, usage, hauteur, nombre d'étages, altitude min/max | https://geoservices.ign.fr/bdtopo |
| RNB (Référentiel national des bâtiments) | lien officiel adresse ↔ bâtiment (`rnb_id`) | https://rnb.beta.gouv.fr |
| Géorisques : AZI, TRI, PPRI (zonage réglementaire) | zones inondables, aléa (faible/moyen/fort) quand disponible | https://www.georisques.gouv.fr/donnees/bases-de-donnees |
| GASPAR | arrêtés CatNat par commune, PPR prescrits/approuvés | https://www.georisques.gouv.fr/donnees/bases-de-donnees/base-gaspar |
| RGE ALTI 1 m / 5 m (IGN) | altitude du terrain, hauteur au-dessus du cours d'eau le plus proche | https://geoservices.ign.fr/rgealti |
| BD TOPO hydrographie | distance au cours d'eau | (même lien BD TOPO) |
| INSEE | population, logements (carroyage Filosofi 200 m) pour pondérer et chiffrer | https://www.insee.fr/fr/statistiques/7655475 |
| DVF | **uniquement pour chiffrer l'impact** (valeur exposée), jamais comme variable du score | https://www.data.gouv.fr/fr/datasets/demandes-de-valeurs-foncieres/ |

DVF est exclu du score : le prix reflète déjà en partie le risque connu (cercle vicieux) et
désavantagerait les quartiers modestes.

## 3. Jointure à l'adresse et ses pièges

Chaîne prévue : adresse BAN → bâtiment (RNB, sinon point BAN dans l'emprise BD TOPO,
sinon bâtiment le plus proche à moins de 15 m) → variables calculées sur l'emprise du bâtiment.

Pièges connus, à mesurer et à afficher :
1. **Précision du point BAN** : `type_position` = « interpolation » ou « segment » place le point
   sur la rue, pas sur la maison. Ces adresses sont comptées à part ; si elles dépassent 20 %
   dans une commune, le score n'y est pas donné à l'adresse (repli commune).
2. **Plusieurs bâtiments par adresse** (maison + garage + hangar) : on retient le bâtiment
   d'habitation le plus grand, et on garde la cote la plus basse de tous.
3. **Plusieurs adresses par bâtiment** (immeuble) : même score, mais l'étage compte pour
   les gestes (logement au rez-de-chaussée ou non) ; la BAN ne connaît pas l'étage.
4. **Bord de zone** : un bâtiment à cheval sur une limite AZI/PPRI : on prend la part de
   l'emprise en zone, pas un oui/non.
5. **Millésimes** : BD TOPO, BAN et zonages changent ; noter la date de chaque fichier.
   Un bâtiment construit après 2018 ne peut pas avoir été inondé en 2018 (à exclure du test 2018).
6. **Projections** : tout ramener en Lambert-93 (EPSG:2154) avant de mesurer des distances.
7. **Échelle des AZI** : cartes au 1/25 000, faites pour l'information, pas pour la parcelle.
   C'est justement ce que le score doit améliorer… ou constater qu'il ne peut pas.

## 4. Variables du score (candidates)

Toutes calculées **sans regarder la vérité terrain** (sections 5-6).
- Part de l'emprise en zone AZI, en zone PPRI, classe d'aléa PPRI si connue, présence dans un TRI.
- Hauteur du sol du bâtiment au-dessus du cours d'eau le plus proche (HAND, depuis le RGE ALTI).
- Distance au cours d'eau, ordre du cours d'eau (taille du bassin amont).
- Pente locale, position en creux (altitude du bâtiment moins altitude moyenne dans 100 m).
- Nombre d'arrêtés CatNat inondation de la commune (GASPAR) depuis 1982 : contexte, pas adresse.
- Usage et hauteur du bâtiment (BD TOPO) : sert aux gestes et à l'impact, pas au classement de l'exposition.

Modèle visé : d'abord une règle simple à points, puis une régression logistique.
Rien de plus complexe tant que la règle simple n'est pas battue.

## 5. Vérité terrain (fixée à l'avance)

Un bâtiment est « inondé » s'il est dans l'emprise observée d'une crue, ou à moins de 50 m
d'un repère de crue de l'épisode situé plus haut que son sol.

| Épisode | Jeu de données | Lien / statut |
|---|---|---|
| Aude, 15 octobre 2018 | Emprises des crues du 15/10/2018 publiées par la préfecture de l'Aude (porter à connaissance par commune, PDF) | ex. https://www.aude.gouv.fr/contenu/telechargement/15153/113361/file/cavanac_pac_emprise_crues20181015_final.pdf (Cavanac), même forme pour Moux, Homps, Saint-Hilaire… Demander à la **DDTM 11** la couche SIG (shapefile) d'origine plutôt que de numériser les PDF. |
| Aude, octobre 2018 | Copernicus EMS Rapid Mapping (activation de l'épisode Aude 2018, emprises satellite) | https://mapping.emergency.copernicus.eu/activations/ (numéro d'activation à confirmer, probablement EMSR324). Attention : satellite = eau visible au passage, sous-estime les villes et les crues rapides. |
| Hérault / Aude, décembre 2025 | Copernicus EMS si activé ; sinon emprises DDTM 34 / DREAL Occitanie | **À vérifier** : aucun jeu trouvé à ce jour (recherche du 30/10/2026). Si rien n'existe, cet épisode ne sert que via les repères de crue. |
| Tous épisodes | Repères de crue (plateforme nationale) | https://www.reperesdecrues.developpement-durable.gouv.fr (export par site/repère) et jeux sur data.gouv.fr (ex. https://www.data.gouv.fr/datasets/reperes-de-crues) |
| Contexte | Retours d'expérience DREAL Occitanie sur 2018 | https://www.dre.paca.developpement-durable.gouv.fr/IMG/pdf/rex_aude_dreal_occ.pdf |

Limites : une emprise dit « l'eau est passée là », pas « l'eau est entrée dans la maison » ;
les bâtiments surélevés seront comptés inondés à tort. On l'accepte et on le dit.

## 6. Test par épisode et par zone

- **Unité** : le bâtiment (habitation), dans les communes couvertes par la vérité terrain.
- **Par épisode** : variables et poids réglés sans l'épisode testé (ex. on règle sur 2018, on
  teste sur 2025 et inversement). Pas de mélange aléatoire de bâtiments d'un même épisode.
- **Par zone** : on retire une zone entière (bassin ou groupe de communes) à l'apprentissage
  et on teste dessus, pour ne pas apprendre « le quartier » au lieu de la règle.
- **Mesure principale** : AUC (aire sous la courbe ROC) : probabilité qu'un bâtiment inondé
  tiré au hasard ait un score plus haut qu'un bâtiment non inondé. 0,5 = hasard, 1 = parfait.
- **Comparaison obligatoire** avec la règle naïve : « en zone AZI ou PPRI = fort, sinon faible »
  (son AUC se calcule aussi, avec un seul seuil). Le gain = AUC du score − AUC de la règle naïve,
  avec intervalle de confiance par bootstrap **par zone** (pas par bâtiment).
- On publie aussi : part des bâtiments inondés **hors** zone AZI/PPRI que le score met en « fort »,
  et nombre d'alertes à tort.

## 7. Critères d'abandon et repli au niveau commune

Le score **à l'adresse** est abandonné (et on affiche seulement un niveau **commune** :
CatNat GASPAR, part des bâtiments en zone AZI/PPRI, PPRI en vigueur) si **un seul** de ces cas se présente :

1. **moins de 300 bâtiments inondés géolocalisés** dans la vérité terrain (trop peu pour conclure) ;
2. **AUC < 0,70** en test (par épisode ou par zone) ;
3. **gain < 0,05** d'AUC sur la règle naïve AZI/PPRI (le score n'apporte rien de plus que l'officiel) ;
4. **géocodage imprécis** : plus de 20 % des adresses de test en `interpolation`/`segment`,
   ou plus de 10 % sans bâtiment trouvé à moins de 15 m.

Dans le cas 3 on peut quand même afficher « en zone inondable officielle : oui/non » à l'adresse,
puisque c'est l'information de l'État, citée comme telle.

## 8. Vocabulaire public

- Nom affiché : **« exposition au risque climatique à l'adresse »** (pour l'instant : inondation).
- Toujours en 3 niveaux (faible / moyen / fort) avec la phrase « estimation Lendmain, non officielle ;
  les zonages et consignes des autorités priment ».
- Ne jamais dire « votre maison sera inondée » ni « vous êtes protégé ».
- Toujours montrer la source de chaque élément (AZI, PPRI, relief) et la date des données.
- Si repli commune : « exposition de la commune », jamais présentée comme celle de l'adresse.
