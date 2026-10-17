# Concordance du chat et de la centrale après correction

> Historique : la priorité HB décrite dans ce rapport a depuis été remplacée
> à la demande de l'utilisateur. La règle actuelle et sa validation figurent
> dans [le rapport RN depuis resultat uniquement](rapport_rn_resultat_seul.md).

Validation du 15 octobre 2026 sur les fichiers locaux actuels et la base 2024.
Le [diagnostic initial](rapport_divergences.md) est conservé avec ses résultats avant correction.

## Corrections appliquées

- **Permanents** : suppression des ajustements automatiques de YF et YM à partir des autres catégories. YF désigne les salariés internes permanents ; YM, le personnel extérieur permanent.
- **Effectifs et salaires** : utilisation des totaux déclarés YE, YL, YO, TOT_EFECT_INT, TOT_EFECT_EXT et TOT_SAL. Les ventilations par origine et sexe conservent leurs propres montants. Un total peut donc différer de la somme de ses détails ; cette différence est signalée sans être affectée à un poste.
- **Bilan** : conservation des totaux et sous-totaux déclarés. Les fusions des postes NORMAL/SMT nécessaires à la présentation restent appliquées. Un total absent reste N/A, même si des composants existent.
- **Résultat net** : règle commune dans les synthèses, les activités, les groupes/divisions, le contrôle du capital, les répartitions et les deux ratios de rentabilité concernés. NORMAL utilise XI. SMT utilise HB prioritairement, y compris zéro et sans compte de résultat. À défaut de HB exploitable, la reconstitution reste conditionnée à KX observé.
- **Données partielles** : les sommes conservent les contributions observées ; aucune contribution disponible donne N/A. L'exemple SLayer des permanents gère aussi une ventilation partiellement renseignée.
- **Avertissements** : contrôles locaux dans les deux interfaces, sans modification des données ni transmission des alertes à DeepSeek.

Les conversions numériques, les fusions du bilan et la définition du RN sont regroupées dans
[`APP/declarations_comptables.py`](../../APP/declarations_comptables.py).
Les définitions affichées dans l'application et les deux README ont été actualisés.

## Résultats vérifiés

Les **37 comparaisons agrégées concordent**, contre 26 avant correction. Les **6 ventilations des permanents concordent exactement**. Pour les montants financiers, l'écart maximal observé entre les deux environnements DuckDB est **0,015625 FCFA** ; le diagnostic impose une tolérance absolue de **0,02 FCFA**, sans tolérance relative.

| Personnel permanent | Nationaux | Non nationaux | Total déclaré |
| --- | ---: | ---: | ---: |
| Interne, YF | 540 821 | 34 731 | 575 552 |
| Extérieur, YM | 69 700 | 1 796 | 71 496 |

| Indicateur | Centrale avant | Centrale et chat après |
| --- | ---: | ---: |
| Effectif interne, YE | 675 950 | 679 543 |
| Effectif extérieur, YL | 84 686 | 91 868 |
| Effectif général, YO | 760 636 | 771 411 |
| Résultat net, FCFA | 3 697 811 161 178,38 | 3 693 265 308 250,63 |
| Total actif, FCFA | 61 998 381 813 212 | 61 998 698 277 635 |
| Masse salariale interne, FCFA | 2 565 218 881 869,168 | 2 569 076 384 325,168 |

Les chiffres après correction sont les valeurs déclarées agrégées, selon les règles approuvées. Leur concordance entre applications ne certifie pas l'exactitude des déclarations source.

Le contrôle local retrouve notamment 484 totaux internes et 598 totaux extérieurs non nuls sans catégories détaillées exploitables, 167 masses salariales sans détail par catégorie, 190 entreprises avec un écart entre salaires et ventilation par origine/sexe, 7 entreprises avec des contradictions dans les postes de l'actif, et 2 447 SMT dont HB diffère du RN reconstitué. Ces populations peuvent se recouper et ne doivent pas être additionnées. HB reste prioritaire pour ces SMT.

## Validation et conservation des sources

- **102 tests de la centrale réussis**, y compris les exports par activité, division, contrôle, les valeurs absentes, HB seul, HB zéro et les numérateurs des ratios de rentabilité.
- **42 tests de l'assistant réussis**, avec de vrais moteurs DuckDB et SLayer et des tests d'interface. Aucun appel à DeepSeek n'est nécessaire pour ces tests.
- Le stockage SLayer contient les 8 modèles, 13 mémoires et 8 exemples actualisés. La sauvegarde `slayer_avant_harmonisation_20261015.db.bak` est conservée.
- Les empreintes SHA-256 de la base source et des cinq maquettes sont inchangées. Les huit définitions SQL persistées dans SLayer correspondent au code actuel.

Les résultats détaillés figurent dans [apres_corrections/comparaisons.json](apres_corrections/comparaisons.json), [permanents.json](apres_corrections/permanents.json), [alertes_declarations.json](apres_corrections/alertes_declarations.json) et [verification_finale_sources_modeles.json](verification_finale_sources_modeles.json). Les journaux des suites sont [tests_centrale_final.log](tests_centrale_final.log) et [tests_assistant_final.log](tests_assistant_final.log).

## Utilisation

Redémarrer les deux applications et régénérer les classeurs déjà produits. Les anciens exports et conversations conservent leurs anciens tableaux.

Pour comparer avec `RepartitionCa`, conserver le filtre **CA ≥ 0**. Le CA global inclut les CA négatifs déclarés : cette différence de périmètre reste intentionnelle. Les règles antérieures TFT/productivité NORMAL et CAF/immobilisations nettes sont conservées.

Cette validation porte sur les calculs et requêtes exécutés. Le choix de la requête par DeepSeek n'a pas été testé par un appel distant ; l'interface permet d'inspecter le périmètre et les filtres de chaque requête proposée.

## Revue finale et périmètre conservé

La revue indépendante a reproduit l'omission de HB dans `RepartionVA` lorsqu'une activité n'avait aucun compte de résultat. Ce cas a été corrigé avec un test d'abord en échec puis réussi. Aucun autre problème critique ou important n'a été retenu dans cette revue initiale. Les corrections complémentaires des ventilations et ratios ont été validées par les tests, sans seconde revue indépendante.

Les points suivants restent hors de cette correction ciblée :

| Point laissé de côté | Motif et conséquence |
| --- | --- |
| Optimisations générales SLayer | Explicitement mises de côté par l'utilisateur ; le fonctionnement général de l'assistant est conservé |
| Robustesse générale des comptes de résultat très clairsemés | Hypothèses préexistantes sur la présence des codes ; des productions autres que le cas HB sans compte de résultat testé peuvent encore échouer sur de tels jeux de données |
| Autres indicateurs historiques traitant une absence comme zéro | Aucune refonte générale de tous les indicateurs ; seuls les exports harmonisés et les ratios RN concernés sont couverts ici |
| Exactitude économique des déclarations et nouveaux seuils | Les montants sources sont conservés ; des valeurs erronées peuvent donc rester dans les calculs malgré les avertissements |
| Choix de la requête par DeepSeek | Aucun appel distant ; une interprétation différente de la question ou du périmètre reste possible et doit être vérifiée dans la requête affichée |
