# Résultat net : lecture directe de XI et KZC

Correction selon la directive utilisateur, validée le 16 octobre 2026 dans
la centrale et dans le chat.

## Règle actuelle

| Système déclaré de l'entreprise | Résultat net utilisé |
| --- | --- |
| NORMAL | XI de la table `resultat` |
| SMT | KZC de la table `resultat` |
| Poste absent ou inexploitable | NULL dans les requêtes, N/A dans les exports |

Le résultat SMT n'est plus reconstitué. KZC suffit, même sans KX ni autres
composants du compte de résultat. Un KZC déclaré égal à zéro est conservé.
HB du passif ne fournit aucune valeur de remplacement ; un XI présent dans
une liasse SMT ne remplace pas KZC non plus. Le système retenu est celui de
`entreprise.SYS_PRAT`.

La règle commune de `APP/declarations_comptables.py` alimente les synthèses,
les tableaux par activité et contrôle, les répartitions, les ratios fondés
sur le résultat net et les images économiques. Le modèle SLayer réutilise
cette même requête. Ses descriptions, mémoires et les instructions du chat
ont été actualisées. Les autres calculs de VA et d'EBE sont conservés.

## Vérifications

- **109 tests de la centrale et 47 tests du chat réussis.**
- **37 comparaisons d'indicateurs et 6 ventilations des permanents concordantes**
  entre les fonctions de production de la centrale et les requêtes SLayer,
  sur la base actuellement présente. Tolérance financière absolue : 0,02 FCFA.
- Les tests distinguent KZC de sa reconstitution, y compris lorsqu'ils donnent
  des montants différents. Ils couvrent aussi KZC seul, nul, absent ou
  non numérique, HB ignoré et les codes placés dans une mauvaise table.
- Les 8 modèles SQL enregistrés dans SLayer correspondent au code courant ;
  les mémoires métier décrivent la lecture directe de KZC.
- La base source et les cinq maquettes sont inchangées, selon leurs empreintes
  SHA-256 prises au début de cette correction. Le diagnostic contrôle également
  l'absence de modification de ses 64 fichiers de référence pendant son exécution.

Les journaux et résultats sont dans [`rn_kzc/`](rn_kzc/), notamment
[`comparaisons.json`](rn_kzc/comparaisons.json),
[`tests_centrale.log`](rn_kzc/tests_centrale.log) et
[`tests_assistant.log`](rn_kzc/tests_assistant.log). Ces contrôles n'appellent
pas DeepSeek.

## Effet sur les données actuelles

Les **47 733 entreprises ayant un résultat exploitable** totalisent
**3 697 811 161 178,38 FCFA**. Sur cette version de la base, aucun résultat
individuel ne diffère de la reconstitution précédente, au centime près.
L'écart entre les sommes brutes des deux méthodes est inférieur à 0,01 FCFA
et provient de l'ordre des additions en virgule flottante. Voir
[`impact_regle.json`](rn_kzc/impact_regle.json).

Les diagnostics des anciennes règles sont conservés dans les dossiers
`apres_corrections/` et `rn_resultat_seul/`. Le stockage SLayer a été sauvegardé
dans `slayer_avant_kzc_20261015.db.bak` avant son actualisation par API.

## Utilisation

Redémarrer les deux applications, démarrer une nouvelle conversation dans le
chat et régénérer les exports existants pour utiliser la règle actuelle.

Pour reproduire la comparaison sans modifier les maquettes :

```powershell
.\assistant_questions\.venv\Scripts\python.exe -X utf8 -B assistant_questions\diagnostics\comparer_synthese.py --kzc
```
