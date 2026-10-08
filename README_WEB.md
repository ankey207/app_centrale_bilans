# Version web Centrale de bilans

Application web de production des tableaux de la Centrale de bilans.

## Objectif

- Interface: Streamlit au lieu de PyQt5.
- Base de donnees: DuckDB au lieu de SQL Server.
- Excel: OpenPyXL au lieu de xlwings, donc aucune ouverture d'Excel n'est
  necessaire sur le serveur.

## Structure du projet

```text
APP/
  streamlit_app.py                 interface web Streamlit
  module_centrale_bilan_web.py     moteur de production
  module_image_economique.py       moteur de production des images economiques
  Acces_duckdb.py                  acces DuckDB et execution SQL
  excel_openpyxl.py                ecriture Excel sans ouvrir Excel
  requirements.txt
  assets/                          logo et feuille de style
  content/                         textes des pages Documentation, Definition indicateur et A propos
  sql/                             scripts SQL de production

preparer_base_duckdb/
  migrate_to_duckdb.py             migration CSV/Excel vers DuckDB
  create_required_duckdb_tables.sql

data/
  exercice_2023/                   fichiers source de l'exercice
  reference/                       referentiels independants de l'exercice

database/
  centrale_bilans_2023.duckdb      base DuckDB locale
```

## Lancement local

```powershell
streamlit run APP\streamlit_app.py --server.port 8504
```

Puis ouvrir:

```text
http://localhost:8504
```

## Utilisation

1. Charger une base DuckDB (`.duckdb` ou `.db`) contenant les tables attendues
   par les scripts SQL.
2. Charger le modele Excel `.xlsx` a remplir.
3. Choisir le type de production.
4. Lancer la production.
5. Telecharger le classeur produit.

Les productions `Image economique - Activites`, `Image economique - Groupes`
et `Image economique - Divisions` utilisent le modele image economique et
generent un classeur par unite. Lorsque plusieurs unites sont produites,
l'application renvoie un fichier ZIP contenant les classeurs.

## Mise a jour des textes de l'application

Les textes longs de l'interface ne sont plus ecrits directement dans
`APP/streamlit_app.py`. Ils sont centralises dans:

```text
APP/content/documentation.md
APP/content/definitions_indicateurs.json
APP/content/a_propos.md
```

Les fichiers Markdown conservent les blocs HTML styles par
`APP/assets/style.css`. Le fichier JSON des definitions contient les libelles,
definitions, sources et formules affiches dans les tableaux Streamlit.

## Migration des donnees vers DuckDB

Pour utiliser les chemins directement configures dans
`preparer_base_duckdb/migrate_to_duckdb.py`:

```powershell
python preparer_base_duckdb\migrate_to_duckdb.py --replace
```

Par defaut, cela cree/remplit:

```text
database/centrale_bilans_2023.duckdb
```

Les chemins modifiables sont dans le haut du fichier
`preparer_base_duckdb/migrate_to_duckdb.py`:

```text
EXERCICE_SOURCE_FILES
REFERENCE_SOURCE_FILES
SOURCE_FILES
```

Par defaut, le script combine:

```text
data/exercice_2023/   donnees de l'exercice 2023
data/reference/       referentiels et tables de lignes independants de l'exercice
```

Mode alternatif, en scannant un ou plusieurs dossiers:

```powershell
python preparer_base_duckdb\migrate_to_duckdb.py --database centrale.duckdb --source "C:\chemin\vers\dossier_csv_excel" --replace
```

Il est possible de fournir plusieurs dossiers:

```powershell
python preparer_base_duckdb\migrate_to_duckdb.py --database centrale.duckdb --source "C:\data\bilan" --source "C:\data\tables" --replace
```

Le script cherche recursivement les fichiers `.csv`, `.xlsx` et `.xls`, puis
charge uniquement les tables utiles aux productions:

```text
actif, passif, tft, resultat, effectif_interne_salaire,
effectif_externe_facture, entreprise, activites, secteur_activite,
sous_division_activite, comp_charges, note_03c_t3, note_13, note_28,
ligne_actifs, ligne_passifs, ligne_resultat, ligne_tft, ligne_cat_prof,
ligne_comp_charges, ligne_note_13, pays
```

Les autres fichiers/tables sont ignores.

## Point de vigilance

Les scripts SQL actuels viennent de SQL Server. L'adaptateur convertit deja
`try_convert(float, ...)` vers `try_cast(... AS DOUBLE)`, mais il faut valider
chaque production avec une base DuckDB reelle. Si certains scripts utilisent
des fonctions T-SQL non supportees par DuckDB, il faudra les adapter dans les
fichiers `.sql`.
