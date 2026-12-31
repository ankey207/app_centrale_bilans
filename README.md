# Centrale de bilans — version web

Application de production des tableaux de la Centrale de bilans et des images
économiques par activité, groupe ou division. Elle utilise Streamlit pour
l'interface, DuckDB pour les données et OpenPyXL pour les classeurs Excel.
Excel et SQL Server ne sont pas nécessaires à son fonctionnement.

## Structure du projet

```text
APP/
  streamlit_app.py                 point d'entrée : configuration et navigation
  app_pages/                       une page par menu (production, documentation…)
  pilotage_production.py           chargements, lancement et suivi des productions
  .streamlit/config.toml           thème de l'interface (couleurs ANStat)
  module_centrale_bilan_web.py     synthèses, répartitions, classements et ratios
  module_image_economique.py       images économiques Excel et archives ZIP
  Acces_duckdb.py                  connexions et exécution des requêtes SQL
  population_entreprises.py        rattachement des entreprises aux activités
  excel_openpyxl.py                écriture Excel compatible avec le moteur
  journal_par_thread.py            capture des journaux de production
  requirements.txt                versions des dépendances
  assets/                         logo
  content/                        documentation, définitions et présentation
  sql/                            requêtes de production

Maquette Excel/                   modèles des cinq familles de classeurs

preparer_base_duckdb/
  migrate_to_duckdb.py             import CSV/Excel vers DuckDB
  create_required_duckdb_tables.sql

data/
  exercice_2024/                   sources de l'exercice configuré
  reference/                      référentiels et tables de lignes comptables

database/
  centrale_bilans_2024.duckdb       base locale de l'exercice configuré

tests/                            tests des calculs, exports et parcours Streamlit
```

La configuration actuelle de la migration utilise **l'exercice 2024**. Les
dossiers d'autres exercices peuvent être conservés pour les archives.

## Installation et lancement

Depuis la racine du projet, avec Python 3.12, créer un environnement virtuel
puis installer les dépendances :

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r APP\requirements.txt
```

L'environnement utilisé pour les dernières validations est Python 3.12.7.
Les versions de Streamlit, DuckDB, OpenPyXL, pandas et NumPy sont fixées dans
`APP/requirements.txt`, qui inclut également `xlrd` pour les fichiers `.xls`.

Lancer l'application :

```powershell
.\.venv\Scripts\python.exe -m streamlit run APP\streamlit_app.py --server.port 8504
```

Ouvrir <http://localhost:8504>. Pour un lancement sans ouverture automatique du
navigateur, ajouter `--server.headless true`.

## Utilisation et choix de la maquette

1. Charger une base DuckDB `.duckdb` ou `.db` contenant les tables attendues.
2. Charger la maquette Excel `.xlsx` correspondant à la production.
3. Choisir le type de production, puis toutes les unités ou une sélection.
4. Pour une production « détail », choisir le bloc : `effectif`, `bilan`,
   `resultat`, `tft` ou `ratio`.
5. Lancer la production et attendre sa fin avant de modifier les paramètres
   ou de naviguer dans l'application.
6. Consulter le statut et les journaux, puis télécharger le résultat.

| Production | Maquette dans `Maquette Excel/` | Résultat |
| --- | --- | --- |
| Synthèse et analyse | `modele_centrale_synthese.xlsx` | Un classeur de synthèse et d'analyse |
| Activités, complet ou détail | `modele_centrale_activite_v2.xlsx` | Un classeur contenant les activités retenues |
| Groupes, complet ou détail | `modele_centrale_groupe_v2.xlsx` | Un classeur contenant les groupes retenus |
| Divisions, complet ou détail | `modele_centrale_division_v2.xlsx` | Un classeur contenant les divisions retenues |
| Images économiques, aux trois niveaux | `modele_imageeco.xlsx` | Un classeur par unité ; ZIP si plusieurs unités |

La maquette est contrôlée dès son chargement, en une à deux secondes et avant
tout calcul. Si elle ne correspond pas au type de production choisi (par
exemple la maquette Divisions pour une image économique), ou s'il lui manque
une feuille que la production doit remplir (feuille d'une unité retenue,
feuilles de contrôle `DivisionsEntreprise…`, feuilles de synthèse), un message
nomme la maquette attendue ou les feuilles absentes et le bouton
**Lancer la production** reste désactivé. Le même contrôle est refait au
lancement, y compris hors de l'interface.

La maquette image économique doit contenir les feuilles `Analyse`,
`EffectifSalaire`, `BilanTFT`, `Ratio (2)`, `ClassementVA` et `ClassementCA`.
Les feuilles `ClassementSalaire` et `ClassementRNet` ne sont plus utilisées.
Les zones d'impression des classements sont ajustées à toutes les entreprises
produites, avec les montants du CA inclus en colonne F. Les entreprises à
égalité y sont départagées par raison sociale, puis par NCC : l'ordre est le même
à chaque production.

Les images économiques sont produites en deux temps : les tableaux de toutes les
unités sont calculés en une seule passe (le compteur reste alors à zéro), puis les
classeurs sont remplis en parallèle, par quatre processus au plus
(`PROCESSUS_MAX` dans `APP/module_image_economique.py`).

Le tableau 2 de la feuille `Analyse` présente les 13 villes qui comptent le plus
d'entreprises dans l'unité (à égalité, par ordre alphabétique) ; les autres sont
regroupées dans AUTRES. Les villes diffèrent donc d'une image à l'autre.

Les bases chargées sont consultées en **lecture seule**. La production travaille
sur une copie de la maquette ; le fichier original reste intact. Les imports
temporaires sont réutilisés dans la session et libérés lors de leur remplacement
ou de la libération de la session. Les dossiers de travail des productions sont
nettoyés après la récupération du résultat.

Le dernier résultat reste disponible en mémoire dans la session après les
réexécutions Streamlit. Une nouvelle production le remplace ; une nouvelle
session ne récupère pas le résultat de la précédente. Le téléchargement ne
déclenche pas de réexécution.

Pour les images économiques, le suivi compte les unités ayant des entreprises
et les fichiers dont la fin de production a été signalée. Une synthèse partielle
est signalée par un avertissement avec le détail des blocs en erreur.

## Population et règles de calcul

### Rattachement des entreprises

Le rattachement utilisé par les sélections et les productions est préparé dans
des vues temporaires, sans réécrire les tables sources :

- une classe d'activité connue et rattachée à un seul secteur référencé est
  prioritaire ;
- sinon, le secteur déclaré par l'entreprise est retenu s'il existe dans le
  référentiel ;
- sans rattachement exploitable, l'entreprise est incluse dans la ligne
  **« Activité non renseignée »**, code `NR00000`, des synthèses et répartitions.

Cette dernière catégorie ne crée pas de classeur individuel d'activité, groupe
ou division. Les divisions sont déduites du référentiel de rattachement.

### Conventions NORMAL et SMT

Les indicateurs suivent les libellés et formules des maquettes, avec les règles
de population retenues pour l'application :

| Indicateur | Règle appliquée |
| --- | --- |
| Taille des entreprises | Première condition remplie, selon le CA ou l'emploi (effectif total YO), absents comptés 0 : grande si CA > 1 milliard FCFA ou emploi >= 200 ; moyenne si CA > 150 millions ou emploi > 50 ; petite si CA > 30 millions ou emploi > 10 ; micro-entreprise sinon. Les PME réunissent moyennes, petites et micro |
| Rentabilité du capital | Dénominateur `CA + HA`, sans déduire les charges d'amortissement ou de provision du capital |
| Indépendance financière | `(CP + HA + HB) / (DF + HA + HB + HC)`, en % ; HB représente le résultat SMT |
| Endettement global | `(DD + DP + HC + HD) / (DZ + HZ)`, en % ; HC inclut les emprunts SMT |
| CAF / immobilisations nettes | Convention conservée : `FA / (AZ + GA)`, en % ; CAF issue du TFT NORMAL |
| Rémunération du capital | `-FN / (CA + HA)`, en % ; FN est le décaissement de dividendes du TFT NORMAL |
| Productivité par salarié | NORMAL uniquement : `XC / YO / 1 000 000`, en millions de FCFA ; XC observé et effectif positif requis |
| Résultat net des synthèses, répartitions et ratios de rentabilité | Table `resultat` exclusivement : XI pour NORMAL, KZC pour SMT, sans reconstitution. Poste absent ou inexploitable : N/A ; zéro déclaré conservé |
| Effectifs et salaires | Totaux déclarés : YE interne, YL extérieur, YO général ; TOT_EFECT_INT / TOT_EFECT_EXT et TOT_SAL. YF et YM ne sont pas ajustés depuis les autres catégories |
| Bilan | Totaux et sous-totaux déclarés conservés ; seules les fusions NORMAL/SMT nécessaires à la présentation sont appliquées |

Les conversions numériques, fusions du bilan et règles de résultat net sont
partagées avec le chat dans `APP/declarations_comptables.py`. Les contradictions
entre totaux et composants sont signalées dans les interfaces sans redressement
automatique. Le contrôle central concerne le jeu de données complet, même si
la production porte sur une sélection. Il ne modifie ni la base ni les maquettes.

Pour les salariés permanents internes, utiliser **YF** : nationaux = hommes +
femmes nationaux ; non nationaux = UEMOA + hors UEMOA, hommes et femmes.
Les permanents extérieurs **YM** sont présentés séparément. La feuille
`RepartitionCa` retient les CA **≥ 0** ; le CA global inclut les CA négatifs déclarés.

Le TFT concerne le système NORMAL. Une activité sans entreprise NORMAL peut
donc légitimement avoir un TFT vide. Les ratios dépendant de la CAF ou des
dividendes ne reçoivent pas de valeur SMT inventée. Pour la productivité par
salarié, les SMT sont exclues des statistiques, y compris si une ligne XC
parasite existe dans leurs données.

Pour la CAF, les dividendes et la productivité, les valeurs absentes sont
exclues des statistiques ; un zéro explicitement renseigné reste une valeur
valide si le dénominateur permet le calcul. Sans valeur exploitable, les
statistiques affichent **N/A**. Les répartitions CA/RN distinguent leurs lignes
par le type d'indicateur, même lorsqu'un seul des deux montants est disponible.

Les bases de pourcentage suivantes sont explicitement prescrites par la
maquette et restent distinctes :

- `CaStockageProduit` : marchandises rapportées à `XB + KA + KB`, produits et
  services rapportés à `XB` ;
- `RepartionVA` : rémunération de l'État et du capital rapportée à `XC`.

Les autres formules détaillées sont accessibles dans la page **Définition des
indicateurs** et dans `APP/content/definitions_indicateurs.json`.

Le modèle comptable SMT et ses états financiers sont décrits dans le
[référentiel officiel SYSCOHADA](https://biblio.ohada.org/doc_num.php?explnum_id=2063#page=1081).
La [procédure BCEAO des accords de classement](https://www.bceao.int/sites/default/files/inline-files/ANNEXE_Avis%20sur%20le%20dispositif%20des%20accords%20de%20classement.pdf)
définit des ratios de décision propres à la cotation ; elle ne constitue pas
une règle unique de population pour tous les tableaux statistiques de la maquette.

## Migration des données vers DuckDB

Avant de reconstruire une base, terminer les productions et fermer les
programmes qui utilisent le fichier cible.

Pour utiliser les chemins configurés dans
`preparer_base_duckdb/migrate_to_duckdb.py` :

```powershell
.\.venv\Scripts\python.exe preparer_base_duckdb\migrate_to_duckdb.py
```

La configuration actuelle charge `data/exercice_2024/` et `data/reference/`,
puis construit `database/centrale_bilans_2024.duckdb`.

La base est **toujours reconstruite entièrement**. La nouvelle base est créée
à côté de la cible, avec le suffixe `.tmp`, puis remplace celle-ci une fois le
chargement terminé. Si un import échoue avant le remplacement, l'ancienne base
reste en place. L'option `--replace` est acceptée pour compatibilité et n'a plus
d'effet.

Pour préparer un autre exercice, adapter `EXERCICE` et les chemins de
`EXERCICE_SOURCE_FILES`. Les noms des fichiers CSV contiennent actuellement
`2024` : changer `EXERCICE` seul ne les met pas à jour. Les références sont
configurées dans `REFERENCE_SOURCE_FILES` ; `SOURCE_FILES` regroupe les deux
ensembles. La variable `BASES_2023_DIR` conserve un nom historique, mais pointe
actuellement vers `data/exercice_2024/`.

### Noms des colonnes

Toutes les tables de la base utilisent les mêmes noms, ceux des fichiers de
`data/exercice_2024/` :

| Colonne | Contenu | Ancien nom |
|---|---|---|
| `NCC` | identifiant de l'entreprise | `GREF_REGCOM` |
| `RAISON_SOCIALE` | nom de l'entreprise | `NOM_ENT` |
| `EXERCICE` | exercice comptable | `AN_EXO` |
| `CODE` | poste comptable, ligne ou catégorie | `REF_LIG`, `COD_CAT`, `NO_CPTE` |

Cas particuliers :

- dans `note_13`, `ACTIONNAIRE` est le nom de l'actionnaire, et
  `RAISON_SOCIALE` celui de l'entreprise déclarante ;
- dans `ligne_cat_prof`, `CODE` est la catégorie (YA à YO) et `RANG` son
  ordre d'affichage (l'ancien `REF_LIG`) ;
- `ligne_comp_charges` garde `REF_CHRG` ;
- `entreprise` porte `EXERCICE` et `LIBELLE_ACTIVITE` (ancien `LIB_ACTI`) ;
- `COD_SYS` des fichiers actif et passif est chargé dans `COD_SYST`.

La migration accepte encore les anciens noms (`ANCIENS_NOMS` et
`COLUMN_ALIASES`) : fichiers des exercices précédents et fichiers de référence
`LIGNE_*`, qui n'ont pas été renommés. Elle ne s'en sert que si la colonne
nouvelle est absente du fichier.

Mode alternatif, avec recherche récursive dans les dossiers fournis :

```powershell
.\.venv\Scripts\python.exe preparer_base_duckdb\migrate_to_duckdb.py --database "database\centrale_bilans_2024.duckdb" --source "C:\data\exercice_2024" --source "C:\data\reference"
```

Le scan reconnaît les fichiers `.csv`, `.xlsx` et `.xls` dont le nom correspond
à une table attendue ou à un alias défini dans `FILE_ALIASES`. Si plusieurs
fichiers correspondent à une table, seul le premier rencontré est retenu.
Fournir les données d'un seul exercice avec leurs références.

Tables prises en charge :

```text
actif, passif, tft, resultat, effectif_interne_salaire,
effectif_externe_facture, entreprise, activites, secteur_activite,
sous_division_activite, comp_charges, note_03c_t3, note_13, note_28,
ligne_actifs, ligne_passifs, ligne_resultat, ligne_tft, ligne_cat_prof,
ligne_comp_charges, pays, forme_juridique
```

`forme_juridique` est le dictionnaire des formes juridiques (NOTE 36), chargé
depuis `data/reference/FORME_JURIDIQUE.xlsx` (codes 0 à 12). L'image
économique (tableau 1) et l'assistant lisent le code déclaré en entier :
00 Etablissement public, 01 et 02 Société Anonyme, 03 SARL, 10 Entreprise
individuelle, tout autre code dans « Autres ». Un code absent du dictionnaire
est classé « Autre forme juridique » et signalé dans les avertissements de
production (règle commune : `APP/declarations_comptables.py`).

Les fichiers introuvables sont signalés et les tables sans source sont créées
vides. Vérifier le journal de migration avant la production : une migration
terminée ne garantit pas que toutes les données attendues étaient présentes.

## Textes de l'application

Les textes des pages sont centralisés dans :

```text
APP/content/documentation.md
APP/content/definitions_indicateurs.json
APP/content/a_propos.md
```

Ces textes sont rédigés en Markdown, sans HTML : l'apparence vient du thème
défini dans `APP/.streamlit/config.toml`. Dans le JSON, `intro_md`, `pre_md` et
`post_md` encadrent les tableaux ; `rows` contient les libellés, définitions,
sources et formules affichés dans les tableaux Streamlit. Mettre à jour ces définitions
lorsqu'une règle de calcul ou de population change.

## Vérifications et tests

Depuis la racine du projet :

```powershell
.\.venv\Scripts\python.exe -X utf8 -B -m unittest discover -s tests -v
```

La suite couvre le rattachement des entreprises, les calculs et bornes de
répartition, les règles NORMAL/SMT, les N/A et zéros, les commentaires et
classements Excel, les zones d'impression, les sélections, les compteurs,
les téléchargements et le nettoyage des fichiers temporaires. Les bases et
classeurs de test sont créés en mémoire ou dans des dossiers temporaires.

Dernière validation des corrections, le **12 octobre 2026** : **78 tests
réussis**, **53 scripts SQL exécutés sans erreur** sur la base 2024, avec
contrôle d'une synthèse enregistrée et d'images économiques réelles.

Validation de la concordance avec le chat, le **15 octobre 2026** : **102 tests
centrale et 42 tests assistant réussis**, 37 comparaisons d'indicateurs et 6
ventilations des permanents concordantes. Voir le
[rapport des corrections](assistant_questions/diagnostics/rapport_corrections.md).

Dernière validation du RN, le **16 octobre 2026** : **table `resultat`
exclusivement, XI pour NORMAL et KZC pour SMT, sans reconstitution**.
**109 tests centrale et 47 tests assistant réussis**,
avec 37 comparaisons d'indicateurs et 6 ventilations concordantes sur la base
actuelle. Voir le [rapport RN actualisé](assistant_questions/diagnostics/rapport_rn_kzc.md).

Pour un nouvel exercice ou une nouvelle maquette, vérifier aussi un échantillon
de classeurs : feuilles attendues, totaux, unités, populations, N/A, tranches
et plages d'impression. L'exécution d'une requête sans erreur ne suffit pas à
valider la justesse de ses résultats.

## Limites conservées

- L'application est utilisée par une seule personne à la fois. Pendant une
  production, attendre sa fin avant de changer les paramètres ou de naviguer.
- Images économiques, tableaux 2 et 3 de la feuille `Analyse` : la ligne TOTAL
  reprend le total de la centrale. S'il diffère de la somme des entreprises, l'écart
  n'est attribué à aucune ligne ; une alerte de l'interface donne l'unité et les
  montants (aucun cas sur la base 2024).
- Les compteurs d'entreprises (total, NORMAL, SMT) sont écrits à droite de leurs
  libellés. Les TFT (synthèse, activités, groupes, divisions) ne concernent que le
  système normal : les SMT n'y sont ni affichées ni comptées dans le total.
