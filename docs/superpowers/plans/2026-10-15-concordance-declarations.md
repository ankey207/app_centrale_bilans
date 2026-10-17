# Concordance des déclarations — Implementation Plan

> Historique : la directive ultérieure « résultat provenant uniquement de la
> table resultat, SMT KZC directement » remplace les mentions HB prioritaire
> ci-dessous. Voir `assistant_questions/diagnostics/rapport_rn_kzc.md` pour la règle actuelle.

> **For agentic workers:** Execute inline with superpowers:executing-plans. Use test-driven-development and verification-before-completion.

**Goal:** La centrale et le chat utilisent les mêmes valeurs déclarées et règles RN ; les contradictions des liasses sont signalées.

**Architecture:** Corrections ciblées des fonctions et requêtes existantes. Un module commun dans APP porte les conversions, fusions NORMAL/SMT et la règle de résultat net ; SLayer les réutilise. Les totaux déclarés ne sont plus remplacés implicitement par leurs détails.

**Tech Stack:** Python 3.12, DuckDB 1.3.0 et 1.5.6, Streamlit existant, SLayer 1.2.0.

**Spec:** Proposition approuvée par « Vas y » le 15 octobre 2026 ; diagnostic `assistant_questions/diagnostics/rapport_divergences.md`.

## Global Constraints

- Travailler sur les fichiers locaux actuels, y compris non commités. Conserver les modifications existantes et ne pas créer un checkout différent.
- Maquettes et bases sources inchangées ; connexions sources en lecture seule.
- Valeurs déclarées prioritaires ; anomalies signalées sans imputer leurs écarts à un poste.
- RN NORMAL = XI ; SMT = HB déclaré prioritaire, puis reconstitution si KX observé. Zéro déclaré conservé.
- Conserver les périmètres et décisions antérieures : TFT/productivité NORMAL, données manquantes N/A, CAF/immobilisations nettes, codes d'activité inconnus inclus.
- Les résultats et alertes sur les données ne sont pas transmis au modèle DeepSeek.
- Ne pas implémenter les cinq optimisations SLayer mises de côté par l'utilisateur.

## Review Focus

- Totaux déclarés présents, nuls, absents et incohérents avec leurs détails.
- SMT avec HB sans compte de résultat et NORMAL avec lignes SMT parasites.
- Même règle dans synthèse, activités, groupes/divisions et contrôle du capital.
- Dénominateurs et tranches CA inchangés, y compris exclusion explicite des CA négatifs pour la répartition.
- Alertes locales sans divulgation au modèle ni modification des sources.

### Task 1: Effectifs, salaires et bilan

**Files:** `APP/module_centrale_bilan_web.py`, scripts d'effectifs concernés, nouveau `APP/declarations_comptables.py`, `tests/test_concordance_declarations.py`.

- [x] Écrire et exécuter des tests montrant le redressement incorrect des permanents et totaux.
- [x] Supprimer les ajustements implicites YF/YM et les recalculs de YE/YL/YO ; utiliser TOT_EFECT et TOT_SAL déclarés.
- [x] Utiliser les totaux du bilan déclarés, avec les seules fusions de postes NORMAL/SMT nécessaires à la maquette.
- [x] Vérifier aussi activités, divisions/groupes et contrôles.

### Task 2: Résultat net commun

**Files:** module commun, moteur central, `assistant_questions/configurer_slayer.py`, requête de répartition RN.

- [x] Écrire les tests de concordance XI/HB dans CompteResultat et RepartionVA.
- [x] Partager la définition RN avec SLayer et l'utiliser dans les différentes productions.
- [x] Ajouter les cas HB zéro, SMT sans compte de résultat et absence de valeur exploitable.

### Task 3: Signalement et validation

**Files:** contrôle commun, interfaces existantes, tests, documentation et diagnostics.

- [x] Ajouter un contrôle local de cohérence des déclarations avec affichage des anomalies.
- [x] Adapter les mémoires et exemples SLayer pour les permanents et le périmètre de RepartitionCa.
- [x] Reconstruire le stockage SLayer, en conservant une sauvegarde.
- [x] Relancer les suites des deux applications et les comparaisons 2024 ; conserver un rapport avant/après.
- [x] Vérifier les empreintes des maquettes et de la base, puis effectuer une revue finale.

## Execution

- In-place sur les derniers fichiers locaux comme demande ; aucune modification de la base ou des maquettes, aucun commit/push.
- Tests RED observes : ajustements des permanents, totaux remplaces, RN SMT different, N/A remplace par zero, export de HB sans compte de resultat, avertissements absents.
- Regle : les donnees absentes dans un groupe restent N/A si aucune valeur n’est observee ; les groupes agregent uniquement les valeurs observees.
- Regle : HB seul permet un RN, les autres postes sans compte de resultat restent N/A.
- Assistant : 40 tests passes, dont execution reelle de tous les exemples SLayer et verification des avertissements hors historique DeepSeek.
- Stockage SLayer reconstruit : 8 modeles, 13 memoires, 8 exemples ; sauvegarde slayer_avant_harmonisation_20261015.db.bak conservee.

- Validation finale : 102 tests centrale, 42 tests assistant ; 37 comparaisons agregees +6 permanents concordantes (tolerance absolue 0,02 FCFA, maximum observe 0,015625 FCFA).
- Empreintes : base source +5 maquettes intactes ; 8 definitions SQL SLayer conformes au code.
- Revue finale : aucun Critical, un Important HB seul dans RepartionVA reproduit puis corrige RED/GREEN ; aucun autre Important retenu. Corrections RN dans les2 ratios couvertes RED/GREEN et suite complete.
- Revue : optimisations SLayer exclues selon demande ; hypotheses generales de codes CR clairsemes et autres indicateurs historiques hors diagnostic conserves ; montants sources non rectifies ; choix de requete DeepSeek non teste a distance. Consequences detaillees dans rapport_corrections.md.
- Travail laisse dans le checkout courant, sans commit, push ou modification des sources protegees.
