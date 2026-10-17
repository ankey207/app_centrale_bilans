# Résultat net provenant uniquement de la table resultat

> Rapport historique : la reconstitution SMT décrite ici a été remplacée par
> la lecture directe de KZC. Voir le [rapport RN actuel](rapport_rn_kzc.md).

Nouvelle directive du 15 octobre 2026 : le résultat doit provenir exclusivement
de la table `resultat`, dans la centrale et dans le chat. Cette directive
remplace la priorité précédemment donnée à HB du passif.

## Règle appliquée

| Système déclaré | Montant utilisé |
| --- | --- |
| NORMAL | XI de `resultat` |
| SMT | `KX + VA + VB - VC - JG - JA - JB - JC - JD - JE - JF`, à partir de `resultat`, si KX est renseigné et exploitable |
| Aucune valeur exploitable dans `resultat` | NULL dans les requêtes, N/A dans les exports ; HB ne fournit aucune valeur de remplacement |

Un KX explicitement égal à zéro est conservé. Pour la reconstitution SMT, les
autres composants absents restent traités comme zéro, conformément à la formule
déjà utilisée. Le système est déterminé par `entreprise.SYS_PRAT`.

La règle est portée par `APP/declarations_comptables.py` et utilisée dans les
synthèses, activités, groupes/divisions, tableaux par contrôle, répartitions,
ratios de rentabilité et images économiques. SLayer utilise directement cette
source commune pour le RN, séparément de son pivot des autres états financiers.
Un code XI ou KX placé dans une autre table ne peut donc pas alimenter le RN.

Les postes HB du bilan conservent leur fonction dans les calculs de capitaux
propres et de structure du bilan. La comparaison d'alerte « HB déclaré / résultat
SMT reconstitué » a été retirée des deux interfaces. Les autres contrôles restent
disponibles.

## Effet sur la base actuelle

La base utilisée a évolué depuis le premier diagnostic. Les valeurs ci-dessous
comparent les deux règles sur la même version actuellement présente du fichier.

| Mesure | Ancienne règle avec HB prioritaire | Nouvelle règle, resultat uniquement |
| --- | ---: | ---: |
| Entreprises avec un RN exploitable | 47 810 | 47 733 |
| Résultat net agrégé, FCFA | 3 693 265 308 250,63 | 3 697 811 161 178,38 |

L'écart du total est de **+4 545 852 927,75 FCFA**. Les 77 entreprises qui ne
disposent plus d'un RN exploitable restent dans la population des entreprises ;
elles ne contribuent plus aux statistiques qui exigent un RN observé.

Les montants d'impact sont enregistrés dans
[rn_resultat_seul/impact_regle.json](rn_resultat_seul/impact_regle.json).

## Vérification

**108 tests de la centrale et 45 tests de l'assistant réussis.** Les 37
comparaisons agrégées et les 6 ventilations des permanents concordent sur la
base actuelle. La tolérance financière est absolue : 0,02 FCFA.

Les tests couvrent notamment : HB différent ou égal à zéro ignoré pour le RN,
absence de compte de résultat malgré HB présent, KX zéro, variantes SMT,
variations de stocks et amortissements, codes comptables placés dans une mauvaise
table et fonctionnement de la requête RN sans table `passif` dans une base de
test. Le parcours des images économiques est vérifié jusqu'à la feuille Analyse,
avec RN absent ou réellement nul, pour préserver N/A et éviter une erreur d'export.

Les vérifications 2024 et journaux sont isolés dans
[`rn_resultat_seul/`](rn_resultat_seul/), afin de conserver les diagnostics de
l'ancienne règle. Aucun appel à DeepSeek n'est nécessaire pour ces contrôles.

La revue ciblée a identifié le parcours d'image économique avec RN absent ;
ce cas a été reproduit par un test en échec puis corrigé jusqu'à l'export de
la feuille Analyse. Les tests distinguent N/A et zéro. Les ajustements
géographiques historiques sont conservés pour les montants numériques ;
un indicateur absent ne déclenche pas d'ajustement et reste N/A.

Le stockage SLayer a été sauvegardé dans
`slayer_avant_rn_resultat_seul_20261015.db.bak`, puis ses modèles et mémoires ont
été actualisés par API. Les maquettes et la base source sont ouvertes en lecture
seule ; leurs empreintes sont vérifiées par rapport au début de cette correction.

## Utilisation

Redémarrer les deux applications et régénérer les exports existants. Démarrer
une nouvelle conversation dans le chat pour éviter de réutiliser une ancienne
requête affichée dans l'historique.

Pour relancer la comparaison :

```powershell
.\assistant_questions\.venv\Scripts\python.exe -X utf8 -B assistant_questions\diagnostics\comparer_synthese.py --resultat-seul
```
