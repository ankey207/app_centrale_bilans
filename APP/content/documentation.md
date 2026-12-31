### 1. Objectif general

L'application produit les tableaux de la centrale de bilans a partir
des donnees issues des liasses d'entreprises. Le flux cible est web :
les donnees sont chargees dans une base **DuckDB**, les
traitements sont executes cote serveur, puis les resultats sont ecrits
dans des modeles Excel avec **OpenPyXL**, sans ouverture
d'Excel. L'interface Streamlit sert uniquement au parametrage, au suivi
et au telechargement du classeur produit.

### 2. Architecture generale

Le projet est organise autour de quatre composants. L'interface est formee de
`APP/streamlit_app.py` (point d'entree, navigation), des pages de `APP/app_pages/`
et de `APP/pilotage_production.py` (controles de saisie, lancement et suivi des
productions) ; son theme est defini dans `APP/.streamlit/config.toml`.
`preparer_base_duckdb/migrate_to_duckdb.py` cree ou recharge la base DuckDB.
`APP/module_centrale_bilan_web.py` contient le moteur de
production : execution des requetes, agregations et ecriture Excel.
`APP/sql/` contient les requetes DuckDB utilisees par le
moteur. Les donnees source sont rangees dans `data/exercice_2023/`
pour les donnees dependantes de l'exercice et dans `data/reference/`
pour les referentiels permanents.

### 3. Role de la base DuckDB

DuckDB remplace SQL Server pour cette version web. La base est un fichier
autonome, par exemple `database/centrale_bilans_2023.duckdb`.
Elle contient les tables de faits de l'exercice, les referentiels, et les
tables de lignes necessaires aux tableaux. L'application Streamlit ne
modifie pas la base pendant la production : elle l'ouvre en lecture pour
executer les scripts SQL et produire le classeur Excel.

### 4. Creation ou actualisation de la base

Depuis la racine du projet, lancer la migration avec :
`python preparer_base_duckdb\migrate_to_duckdb.py`. La base est
toujours recreee entierement : la nouvelle base est construite a cote de
l'ancienne, qui n'est remplacee qu'une fois la migration terminee sans
erreur. L'option `--replace` reste acceptee mais n'est plus
necessaire. Le fichier de sortie par defaut
est defini dans `DEFAULT_DATABASE`. Pour pointer vers une
autre base, utiliser l'argument `--database` si necessaire.

### 5. Parametrer un nouvel exercice

Pour produire une annee ulterieure, modifier d'abord la constante
`EXERCICE` dans `preparer_base_duckdb/migrate_to_duckdb.py`, par
exemple `EXERCICE = "2024"`. Creer ensuite un dossier du
type `data/exercice_2024/` et y deposer les fichiers source
de l'exercice. Adapter `BASES_2023_DIR` ou creer une variable
equivalente pointee vers le nouveau dossier. Mettre enfin a jour les
chemins de `EXERCICE_SOURCE_FILES` pour chaque table :
`actif`, `passif`, `tft`,
`resultat`, `effectif_interne_salaire`,
`effectif_externe_facture`, `entreprise`,
`comp_charges` et `note_13`. Les referentiels
de `REFERENCE_SOURCE_FILES` peuvent rester inchanges s'ils
sont toujours valides.

### 6. Fichiers source attendus

Les fichiers source peuvent etre en `.xlsx`, `.xls`
ou `.csv`. Le script normalise les noms de colonnes, applique
des alias connus et force certaines colonnes numeriques. Les fichiers
d'exercice doivent fournir les donnees comptables et administratives :
actif, passif, resultat, TFT, effectifs internes, effectifs externes,
entreprises, charges et notes. Les fichiers de reference doivent fournir
les nomenclatures : `ACTIVITES.xlsx`,
`SECTEUR_ACTIVITE.xlsx`, `SOUS_DIVISION_ACTIVITE.xlsx`,
les lignes des tableaux, les categories professionnelles, les charges,
les notes et les pays.

### 7. Tables minimales utilisees

La production utilise uniquement les tables necessaires aux tableaux :
`actif`, `passif`, `resultat`,
`tft`, `entreprise`, `activites`,
`secteur_activite`, `sous_division_activite`,
`effectif_interne_salaire`, `effectif_externe_facture`,
`comp_charges`, `note_03c_t3`, `note_13`,
`note_28`, ainsi que les tables de lignes de reference
comme `ligne_actifs`, `ligne_passifs`,
`ligne_resultat`, `ligne_tft`,
`ligne_cat_prof`, `ligne_comp_charges`
et `pays`.

### 8. Nomenclature activites, groupes et divisions

Le niveau **Activites** correspond aux codes
`COD_SECT_ACTI`. Le niveau **Groupes** correspond
aux codes `COD_SDIV_ACTI` de la table
`sous_division_activite`. Le niveau **Divisions**
correspond aux codes `COD_DIV_ACTI`. Les groupes et divisions
sont produits par agregation des activites rattachees via
`secteur_activite.COD_SDIV_ACTI` puis
`sous_division_activite.COD_DIV_ACTI`. Les listes proposees
dans l'interface sont lues directement depuis la base DuckDB chargee.

### 9. Choix du modele Excel

Le modele Excel charge doit correspondre au type de production choisi.
Les noms des feuilles, les lignes et les colonnes du modele sont
importants, car le moteur ecrit les resultats dans des cellules precises.
Pour les activites, les feuilles attendues sont du type
`ACTIVITE A010101`. Pour les groupes, elles sont du type
`GROUPE A0101`. Pour les divisions, elles sont du type
`DIVISION A01`. L'application controle la maquette des son chargement,
avant tout calcul : si elle ne correspond pas au type de production choisi,
ou s'il manque une feuille attendue, un message nomme la maquette ou les
feuilles en cause et le lancement reste bloque. Les modeles doivent donc etre
mis a jour avant d'ajouter un nouveau niveau ou un nouvel exercice.

### 10. Types de production disponibles

**Synthese et analyse** produit les tableaux globaux de la
centrale de bilans. **Activites - complet** produit les
tableaux par activite et les ratios par activite.
**Groupes - complet** agrege les activites au niveau
`COD_SDIV_ACTI` de la table `sous_division_activite`.
**Divisions - complet** agrege les donnees des activites
au niveau des divisions. Les modes
**Activites - detail**, **Groupes - detail**
et **Divisions - detail**
permettent de relancer uniquement un bloc : effectif, bilan, resultat,
TFT ou ratios. Les modes **Image economique - Activites**,
**Image economique - Groupes** et
**Image economique - Divisions** produisent un classeur
image economique complet par unite demandee. Ces productions utilisent
la meme base DuckDB et ne demandent pas de classeur centrale deja produit.
Les tableaux de toutes les unites sont d'abord calcules en une seule passe,
pendant laquelle le compteur d'images reste a zero, puis les classeurs sont
remplis en parallele. Dans les classements, les entreprises a egalite sont
departagees par raison sociale, puis par NCC.

### 11. Procedure de production

La procedure standard est la suivante : creer ou actualiser la base
DuckDB avec le script de migration, lancer l'application avec
`streamlit run APP\streamlit_app.py --server.port 8504`,
ouvrir l'onglet Production, charger le fichier DuckDB, charger le modele
Excel approprie, choisir le type de production, selectionner
eventuellement des activites, groupes ou divisions specifiques, lancer
le traitement puis telecharger le classeur produit. Le fichier telecharge
est une copie du modele rempli, la base DuckDB n'est pas modifiee. Pour
les images economiques, charger la maquette image economique fournie
par l'utilisateur, par exemple `modele_imageeco.xlsx`.
Si une seule unite est produite, l'application renvoie un fichier
`.xlsx`. Si plusieurs unites sont produites, les classeurs
sont regroupes dans un fichier `.zip`.

### 12. Selection partielle

Pour les productions Activites, Groupes et Divisions, l'option par
defaut produit toutes les unites disponibles dans la base. Le choix
**specifiques** permet de limiter la production a une ou
plusieurs unites. Dans ce cas, les feuilles non retenues sont supprimees
du fichier de sortie lorsque le moteur le permet. Cette option est utile
pour tester un modele, diagnostiquer une anomalie ou relancer uniquement
une partie des tableaux. Pour les images economiques, la selection
partielle limite directement le nombre de classeurs images generes.

### 13. Nommage des fichiers produits

Le fichier telecharge est automatiquement nomme selon le format
`nom_modele_date-du-jour.xlsx`. Par exemple, un modele nomme
`centrale_synthese.xlsx`, produit le 08 juin 2026, sera
telecharge sous le nom `centrale_synthese_2026-06-08.xlsx`.
L'annee d'exercice n'est pas ajoutee automatiquement au nom final :
elle doit etre portee par le nom du modele ou de la base si l'equipe
souhaite l'identifier dans le fichier.

### 14. Controles recommandes apres production

Apres telechargement, ouvrir le classeur produit et verifier la presence
des feuilles attendues, la coherence des totaux, le nombre d'entreprises,
les valeurs nulles inhabituelles et les cellules qui auraient conserve
une valeur de modele. Pour les productions par activites, groupes ou divisions,
verifier egalement que les codes activites, groupes ou divisions sont conformes
aux referentiels charges dans `data/reference/`. Pour un nouvel
exercice, comparer un echantillon de tableaux avec l'ancienne version ou
avec des calculs manuels : effectifs, bilan, resultat, TFT et ratios.

### 15. Depannage courant

Si la production echoue avec une erreur SQL, verifier que la base DuckDB
contient toutes les tables necessaires et que la migration a bien ete
relancee apres modification des fichiers source. Si l'erreur concerne
une feuille Excel, verifier que le modele charge correspond au type de
production. Si un fichier source change de nom, mettre a jour les chemins
dans `EXERCICE_SOURCE_FILES` ou `REFERENCE_SOURCE_FILES`
dans `preparer_base_duckdb/migrate_to_duckdb.py`.

### 16. Points techniques sensibles

Les requetes SQL doivent rester dans `APP/sql/` et doivent
etre compatibles DuckDB. Les remplacements de parametres dans les scripts
utilisent des marqueurs textuels historiques comme `code%`,
`code_secteur` ou `code_division%`. Les colonnes
attendues par table sont declarees dans `TABLE_COLUMNS` du
script de migration ; si un fichier source change de structure, il faut
mettre a jour cette configuration, les alias eventuels et les valeurs par
defaut. Les colonnes monetaires, effectifs et montants (`NUMERIC_COLUMNS`)
sont chargees telles que recues, sans correction : les fichiers source
doivent etre deja apures.

### 17. Deploiement serveur

Sur un serveur, installer les dependances avec le fichier
`APP/requirements.txt`, placer les donnees dans
`data/`, creer la base avec le script de migration puis lancer
Streamlit en mode headless. Exemple :
`streamlit run APP\streamlit_app.py --server.headless true --server.port 8504`.
La machine serveur n'a pas besoin d'Excel installe, car l'ecriture est
assuree par OpenPyXL.
