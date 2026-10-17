# Comparaison du chat et de la synthèse centrale

Diagnostic du 15 octobre 2026, sur la base actuelle de l'exercice 2024 et les fichiers locaux, y compris non commités.

La maquette `Maquette Excel/modele_centrale_synthese.xlsx` est vide dans les cellules chiffrées examinées. Les valeurs centrales ci-dessous ont donc été reproduites en exécutant les vraies fonctions qui la remplissent. Leurs écritures ont été capturées dans un dictionnaire, sans modifier ou exporter le classeur. Les requêtes de la couche du chat ont été exécutées par SLayer sur la même base source, en lecture seule.

Neuf blocs de production ont été exécutés dans l'environnement de la centrale (DuckDB 1.3.0). Les requêtes SLayer ont été exécutées dans l'environnement de l'assistant (DuckDB 1.5.6). Les 37 comparaisons agrégées donnent 26 concordances et 11 divergences. Sept contrôles arithmétiques réconcilient entièrement les causes. Six comparaisons supplémentaires couvrent la question des permanents.

## Cas demandé : salariés permanents nationaux et non nationaux

Pour le personnel interne, la catégorie concernée est **YF**. Les nationaux sont les Ivoiriens ; les non nationaux regroupent les autres pays de l'UEMOA et les pays hors UEMOA.

| Personnel interne permanent | Centrale — EffectifSalaire | Requête SLayer | SLayer − centrale |
|---|---:|---:|---:|
| Nationaux — C15 + D15 | 537 560 | 540 821 | +3 261 |
| Non nationaux — E15 + F15 + G15 + H15 | 34 399 | 34 731 | +332 |
| Ensemble — I15 | 571 959 | 575 552 | +3 593 |

**Cause vérifiée.** Dans `APP/module_centrale_bilan_web.py`, la fonction `effectif_salaire` reconstruit le total interne `YE = YA + YB + YC + YD`. Elle ajuste ensuite les permanents lorsqu'ils ne s'équilibrent pas avec les saisonniers :

```python
YF = YF + (YE - (YF + YG))
```

Cette opération revient à retenir `YF = YA + YB + YC + YD − YG`. Elle est appliquée séparément aux colonnes de nationalité et de sexe, ainsi qu'à la colonne totale. Le chat additionne les valeurs YF déclarées, sans ce redressement.

La reconstitution à partir des catégories sources reproduit exactement les trois valeurs centrales du tableau. Elle explique donc intégralement les écarts de 3 261 nationaux et 332 non nationaux. Il ne s'agit pas d'un arrondi ou d'une mauvaise conversion numérique.

Le personnel extérieur permanent appartient à **YM**, et doit être distingué du personnel interne :

| Personnel extérieur permanent | Centrale — EffectifSalaire | Requête SLayer | SLayer − centrale |
|---|---:|---:|---:|
| Nationaux — C42 + D42 | 62 552 | 69 700 | +7 148 |
| Non nationaux — E42 + F42 + G42 + H42 | 1 762 | 1 796 | +34 |
| Ensemble — I42 | 64 314 | 71 496 | +7 182 |

La même règle existe pour l'extérieur : `YM = YH + YI + YJ + YK − YN`. Les trois écarts extérieurs sont également entièrement réconciliés.

Les valeurs, la requête exécutée et les catégories utilisées pour vérifier ces égalités sont conservées dans [permanents.json](permanents.json).

## Autres divergences reproduites

### Effectif total : deux méthodes au sein de la centrale

- `EffectifSalaire!I44` : **760 636**, issu de la somme des catégories détaillées internes et extérieures.
- Couche du chat, colonne `effectif_total` : **771 411**, lecture du total YO déclaré.
- Reconstitution depuis les moyennes et nombres de la feuille `RepartitionEffectif` : **771 411**, comme le chat.

Le détail interne vaut 675 950, contre 679 543 pour YE déclaré : écart de 3 593. Le détail extérieur vaut 84 686, contre 91 868 pour YL déclaré : écart de 7 182. Leur somme explique les **10 775** personnes d'écart. Les totaux déclarés ne concordent pas avec les catégories détaillées dans 484 entreprises pour l'interne et 598 pour l'extérieur ; ces populations peuvent se recouper.

### Résultat net : la règle SMT n'est pas appliquée partout

| Source | Résultat net, FCFA |
|---|---:|
| CompteResultat!F48 | 3 697 811 161 178,38 |
| Somme des activités de RepartionVA | 3 697 811 161 178,38 |
| Reconstitution depuis RepartitionResultat | 3 693 265 308 250,63 |
| Couche du chat | 3 693 265 308 250,63 |

L'écart chat moins CompteResultat est **−4 545 852 927,75 FCFA**.

Le chat et `RepartitionResultat` respectent la règle déjà retenue : XI pour le NORMAL ; HB déclaré au bilan pour le SMT, puis reconstitution à défaut. `CompteResultat` et `RepartionVA` conservent la reconstitution historique depuis les lignes du compte de résultat SMT.

La décomposition des écarts est la suivante :

- 2 447 SMT avec HB et KX disponibles : −4 591 874 291,75 FCFA.
- 16 SMT avec HB disponible mais sans KX : +46 021 364 FCFA.
- Aucun écart matériel pour les NORMAL dans cette comparaison.

Ces contributions expliquent exactement l'écart total, aux imprécisions de somme en double précision près. La cause concerne la propagation incomplète d'une règle de calcul entre les feuilles ; changer la règle approuvée du chat ne serait pas une conclusion justifiée par ce test.

### Bilan : totaux déclarés et recomposition des détails

Le chat retient les postes de total déclarés. La fonction centrale `bilan` recalcule les totaux depuis leurs composants. Certaines liasses contiennent des contradictions :

| Contrôle des postes | Entreprises en écart | Total déclaré − détail, FCFA |
|---|---:|---:|
| AI − (AJ + AK + AL + AM + AN) | 2 | 756 443 |
| BG − (BH + BI + BJ) | 2 | 4 772 229 |
| BK − (BA + BB + BG) | 3 | 310 935 751 |

Les nombres d'entreprises de ces trois lignes ne doivent pas être additionnés sans dédoublonnage. Les trois montants se répercutent dans l'actif reconstitué et expliquent les **316 464 423 FCFA** d'écart :

- `Bilan!D36`, actif reconstitué : **61 998 381 813 212 FCFA**.
- Chat, total de bilan déclaré : **61 998 698 277 635 FCFA**.
- `Bilan!H36`, passif : **61 998 698 277 635 FCFA**.

La feuille centrale `Bilan` présente donc elle-même un actif et un passif différents. Pour l'actif immobilisé, le chat concorde avec la feuille centrale `StructureBilan`, qui utilise elle aussi les totaux déclarés.

### Masse salariale : deux niveaux de reconstitution

Le chat utilise `TOT_SAL` de YE. La synthèse utilise les salaires détaillés par origine et sexe des catégories YA à YD.

| Niveau de calcul | Masse salariale, FCFA |
|---|---:|
| TOT_SAL de YE — chat | 2 569 076 384 325,17 |
| Somme des TOT_SAL de YA à YD | 2 565 848 225 801,17 |
| Somme des origines et sexes de YA à YD — EffectifSalaire!I29 | 2 565 218 881 869,17 |

L'écart total de **3 857 502 456 FCFA** s'explique par 3 228 158 524 FCFA entre YE et les catégories, puis 629 343 932 FCFA entre les totaux de catégories et leurs détails par origine et sexe.

## Différence de périmètre : répartition du chiffre d'affaires

`RepartitionCa` commence à zéro. Elle exclut donc **15 entreprises ayant un CA négatif**, dont la somme vaut **−1 508 584 856 FCFA**.

Une somme de tous les CA ne peut pas être comparée directement à cette feuille. Avec le filtre `chiffre_affaires >= 0`, SLayer et la répartition centrale concordent. Ce cas correspond à un périmètre différent, et non à une erreur de somme.

## Vérifications complémentaires

- Même population : 47 955 entreprises, dont 15 485 NORMAL et 32 470 SMT.
- Concordance du CA global, de la VA, de l'EBE et des cinq indicateurs TFT testés.
- Concordance du capital social, des capitaux propres, des ressources stables et du total passif.
- Les SQL des huit modèles persistés correspondent au code actuel : aucune ancienne définition stockée n'a été trouvée.
- Aucun montant différent n'a été trouvé entre les deux méthodes de conversion numérique sur les tables actif, passif, résultat et TFT examinées.
- Les petits écarts restants des sommes concordantes sont inférieurs à 0,02 FCFA et relèvent de la double précision.
- Les empreintes de 63 fichiers sources, incluant la base, la maquette et les calculs de production, sont restées inchangées pendant l'exécution complète.

Ce diagnostic porte sur des requêtes SLayer représentatives, dont celle correspondant à la question des permanents. Aucun appel à DeepSeek n'a été effectué. Il confirme les différences de calcul de la couche du chat ; il n'évalue pas le choix de requête d'une réponse DeepSeek particulière.

## Reproduire les vérifications

Depuis la racine du projet :

```powershell
.\assistant_questions\.venv\Scripts\python.exe -X utf8 -B assistant_questions/diagnostics/comparer_synthese.py
```

Le script écrit uniquement ses résultats dans ce dossier de diagnostics. Il capture les écritures du moteur central et utilise une copie temporaire du stockage SLayer. Il n'enregistre aucun classeur Excel.

- [comparaisons.json](comparaisons.json) : les 37 rapprochements agrégés.
- [permanents.json](permanents.json) : le cas demandé et les six réconciliations détaillées.
- [explications.json](explications.json) : les causes chiffrées et leurs sept contrôles arithmétiques.
- [verification_sources.json](verification_sources.json) : le contrôle d'absence de modification des sources.

Aucune correction de formule, de règle métier, de maquette ou de base source n'a été appliquée.
