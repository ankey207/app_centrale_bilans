<div class="doc-block">
            <h3>1. Objectif general</h3>
            <p>
                L'application produit les tableaux de la centrale de bilans a partir
                des donnees issues des liasses d'entreprises. Le flux cible est web :
                les donnees sont chargees dans une base <strong>DuckDB</strong>, les
                traitements sont executes cote serveur, puis les resultats sont ecrits
                dans des modeles Excel avec <strong>OpenPyXL</strong>, sans ouverture
                d'Excel. L'interface Streamlit sert uniquement au parametrage, au suivi
                et au telechargement du classeur produit.
            </p>
        </div>
        <div class="doc-block">
            <h3>2. Architecture generale</h3>
            <p>
                Le projet est organise autour de quatre composants. <code>APP/streamlit_app.py</code>
                contient l'interface, les menus, les controles de saisie et le suivi.
                <code>preparer_base_duckdb/migrate_to_duckdb.py</code> cree ou recharge la base DuckDB.
                <code>APP/module_centrale_bilan_web.py</code> contient le moteur de
                production : execution des requetes, agregations et ecriture Excel.
                <code>APP/sql/</code> contient les requetes DuckDB utilisees par le
                moteur. Les donnees source sont rangees dans <code>data/exercice_2023/</code>
                pour les donnees dependantes de l'exercice et dans <code>data/reference/</code>
                pour les referentiels permanents.
            </p>
        </div>
        <div class="doc-block">
            <h3>3. Role de la base DuckDB</h3>
            <p>
                DuckDB remplace SQL Server pour cette version web. La base est un fichier
                autonome, par exemple <code>database/centrale_bilans_2023.duckdb</code>.
                Elle contient les tables de faits de l'exercice, les referentiels, et les
                tables de lignes necessaires aux tableaux. L'application Streamlit ne
                modifie pas la base pendant la production : elle l'ouvre en lecture pour
                executer les scripts SQL et produire le classeur Excel.
            </p>
        </div>
        <div class="doc-block">
            <h3>4. Creation ou actualisation de la base</h3>
            <p>
                Depuis la racine du projet, lancer la migration avec :
                <code>python preparer_base_duckdb\migrate_to_duckdb.py</code>. La base est
                toujours recreee entierement : la nouvelle base est construite a cote de
                l'ancienne, qui n'est remplacee qu'une fois la migration terminee sans
                erreur. L'option <code>--replace</code> reste acceptee mais n'est plus
                necessaire. Le fichier de sortie par defaut
                est defini dans <code>DEFAULT_DATABASE</code>. Pour pointer vers une
                autre base, utiliser l'argument <code>--database</code> si necessaire.
            </p>
        </div>
        <div class="doc-block">
            <h3>5. Parametrer un nouvel exercice</h3>
            <p>
                Pour produire une annee ulterieure, modifier d'abord la constante
                <code>EXERCICE</code> dans <code>preparer_base_duckdb/migrate_to_duckdb.py</code>, par
                exemple <code>EXERCICE = "2024"</code>. Creer ensuite un dossier du
                type <code>data/exercice_2024/</code> et y deposer les fichiers source
                de l'exercice. Adapter <code>BASES_2023_DIR</code> ou creer une variable
                equivalente pointee vers le nouveau dossier. Mettre enfin a jour les
                chemins de <code>EXERCICE_SOURCE_FILES</code> pour chaque table :
                <code>actif</code>, <code>passif</code>, <code>tft</code>,
                <code>resultat</code>, <code>effectif_interne_salaire</code>,
                <code>effectif_externe_facture</code>, <code>entreprise</code>,
                <code>comp_charges</code> et <code>note_13</code>. Les referentiels
                de <code>REFERENCE_SOURCE_FILES</code> peuvent rester inchanges s'ils
                sont toujours valides.
            </p>
        </div>
        <div class="doc-block">
            <h3>6. Fichiers source attendus</h3>
            <p>
                Les fichiers source peuvent etre en <code>.xlsx</code>, <code>.xls</code>
                ou <code>.csv</code>. Le script normalise les noms de colonnes, applique
                des alias connus et force certaines colonnes numeriques. Les fichiers
                d'exercice doivent fournir les donnees comptables et administratives :
                actif, passif, resultat, TFT, effectifs internes, effectifs externes,
                entreprises, charges et notes. Les fichiers de reference doivent fournir
                les nomenclatures : <code>ACTIVITES.xlsx</code>,
                <code>SECTEUR_ACTIVITE.xlsx</code>, <code>SOUS_DIVISION_ACTIVITE.xlsx</code>,
                les lignes des tableaux, les categories professionnelles, les charges,
                les notes et les pays.
            </p>
        </div>
        <div class="doc-block">
            <h3>7. Tables minimales utilisees</h3>
            <p>
                La production utilise uniquement les tables necessaires aux tableaux :
                <code>actif</code>, <code>passif</code>, <code>resultat</code>,
                <code>tft</code>, <code>entreprise</code>, <code>activites</code>,
                <code>secteur_activite</code>, <code>sous_division_activite</code>,
                <code>effectif_interne_salaire</code>, <code>effectif_externe_facture</code>,
                <code>comp_charges</code>, <code>note_03c_t3</code>, <code>note_13</code>,
                <code>note_28</code>, ainsi que les tables de lignes de reference
                comme <code>ligne_actifs</code>, <code>ligne_passifs</code>,
                <code>ligne_resultat</code>, <code>ligne_tft</code>,
                <code>ligne_cat_prof</code>, <code>ligne_comp_charges</code>
                et <code>pays</code>.
            </p>
        </div>
        <div class="doc-block">
            <h3>8. Nomenclature activites, groupes et divisions</h3>
            <p>
                Le niveau <strong>Activites</strong> correspond aux codes
                <code>COD_SECT_ACTI</code>. Le niveau <strong>Groupes</strong> correspond
                aux codes <code>COD_SDIV_ACTI</code> de la table
                <code>sous_division_activite</code>. Le niveau <strong>Divisions</strong>
                correspond aux codes <code>COD_DIV_ACTI</code>. Les groupes et divisions
                sont produits par agregation des activites rattachees via
                <code>secteur_activite.COD_SDIV_ACTI</code> puis
                <code>sous_division_activite.COD_DIV_ACTI</code>. Les listes proposees
                dans l'interface sont lues directement depuis la base DuckDB chargee.
            </p>
        </div>
        <div class="doc-block">
            <h3>9. Choix du modele Excel</h3>
            <p>
                Le modele Excel charge doit correspondre au type de production choisi.
                Les noms des feuilles, les lignes et les colonnes du modele sont
                importants, car le moteur ecrit les resultats dans des cellules precises.
                Pour les activites, les feuilles attendues sont du type
                <code>ACTIVITE A010101</code>. Pour les groupes, elles sont du type
                <code>GROUPE A0101</code>. Pour les divisions, elles sont du type
                <code>DIVISION A01</code>. Si une feuille attendue est absente ou
                renommee, l'ecriture peut echouer ou laisser des cellules vides. Les
                modeles doivent donc etre mis a jour avant d'ajouter un nouveau niveau
                ou un nouvel exercice.
            </p>
        </div>
        <div class="doc-block">
            <h3>10. Types de production disponibles</h3>
            <p>
                <strong>Synthese et analyse</strong> produit les tableaux globaux de la
                centrale de bilans. <strong>Activites - complet</strong> produit les
                tableaux par activite et les ratios par activite.
                <strong>Groupes - complet</strong> agrege les activites au niveau
                <code>COD_SDIV_ACTI</code> de la table <code>sous_division_activite</code>.
                <strong>Divisions - complet</strong> agrege les donnees des activites
                au niveau des divisions. Les modes
                <strong>Activites - detail</strong>, <strong>Groupes - detail</strong>
                et <strong>Divisions - detail</strong>
                permettent de relancer uniquement un bloc : effectif, bilan, resultat,
                TFT ou ratios. Les modes <strong>Image economique - Activites</strong>,
                <strong>Image economique - Groupes</strong> et
                <strong>Image economique - Divisions</strong> produisent un classeur
                image economique complet par unite demandee. Ces productions utilisent
                la meme base DuckDB et ne demandent pas de classeur centrale deja produit.
            </p>
        </div>
        <div class="doc-block">
            <h3>11. Procedure de production</h3>
            <p>
                La procedure standard est la suivante : creer ou actualiser la base
                DuckDB avec le script de migration, lancer l'application avec
                <code>streamlit run APP\streamlit_app.py --server.port 8504</code>,
                ouvrir l'onglet Production, charger le fichier DuckDB, charger le modele
                Excel approprie, choisir le type de production, selectionner
                eventuellement des activites, groupes ou divisions specifiques, lancer
                le traitement puis telecharger le classeur produit. Le fichier telecharge
                est une copie du modele rempli, la base DuckDB n'est pas modifiee. Pour
                les images economiques, charger la maquette image economique fournie
                par l'utilisateur, par exemple <code>modele_imageeco.xlsx</code>.
                Si une seule unite est produite, l'application renvoie un fichier
                <code>.xlsx</code>. Si plusieurs unites sont produites, les classeurs
                sont regroupes dans un fichier <code>.zip</code>.
            </p>
        </div>
        <div class="doc-block">
            <h3>12. Selection partielle</h3>
            <p>
                Pour les productions Activites, Groupes et Divisions, l'option par
                defaut produit toutes les unites disponibles dans la base. Le choix
                <strong>specifiques</strong> permet de limiter la production a une ou
                plusieurs unites. Dans ce cas, les feuilles non retenues sont supprimees
                du fichier de sortie lorsque le moteur le permet. Cette option est utile
                pour tester un modele, diagnostiquer une anomalie ou relancer uniquement
                une partie des tableaux. Pour les images economiques, la selection
                partielle limite directement le nombre de classeurs images generes.
            </p>
        </div>
        <div class="doc-block">
            <h3>13. Nommage des fichiers produits</h3>
            <p>
                Le fichier telecharge est automatiquement nomme selon le format
                <code>nom_modele_date-du-jour.xlsx</code>. Par exemple, un modele nomme
                <code>centrale_synthese.xlsx</code>, produit le 08 juin 2026, sera
                telecharge sous le nom <code>centrale_synthese_2026-06-08.xlsx</code>.
                L'annee d'exercice n'est pas ajoutee automatiquement au nom final :
                elle doit etre portee par le nom du modele ou de la base si l'equipe
                souhaite l'identifier dans le fichier.
            </p>
        </div>
        <div class="doc-block">
            <h3>14. Controles recommandes apres production</h3>
            <p>
                Apres telechargement, ouvrir le classeur produit et verifier la presence
                des feuilles attendues, la coherence des totaux, le nombre d'entreprises,
                les valeurs nulles inhabituelles et les cellules qui auraient conserve
                une valeur de modele. Pour les productions par activites, groupes ou divisions,
                verifier egalement que les codes activites, groupes ou divisions sont conformes
                aux referentiels charges dans <code>data/reference/</code>. Pour un nouvel
                exercice, comparer un echantillon de tableaux avec l'ancienne version ou
                avec des calculs manuels : effectifs, bilan, resultat, TFT et ratios.
            </p>
        </div>
        <div class="doc-block">
            <h3>15. Depannage courant</h3>
            <p>
                Si la production echoue avec une erreur SQL, verifier que la base DuckDB
                contient toutes les tables necessaires et que la migration a bien ete
                relancee apres modification des fichiers source. Si l'erreur concerne
                une feuille Excel, verifier que le modele charge correspond au type de
                production. Si un fichier source change de nom, mettre a jour les chemins
                dans <code>EXERCICE_SOURCE_FILES</code> ou <code>REFERENCE_SOURCE_FILES</code>
                dans <code>preparer_base_duckdb/migrate_to_duckdb.py</code>.
            </p>
        </div>
        <div class="doc-block">
            <h3>16. Points techniques sensibles</h3>
            <p>
                Les requetes SQL doivent rester dans <code>APP/sql/</code> et doivent
                etre compatibles DuckDB. Les remplacements de parametres dans les scripts
                utilisent des marqueurs textuels historiques comme <code>code%</code>,
                <code>code_secteur</code> ou <code>code_division%</code>. Les colonnes
                attendues par table sont declarees dans <code>TABLE_COLUMNS</code> du
                script de migration ; si un fichier source change de structure, il faut
                mettre a jour cette configuration, les alias eventuels et les valeurs par
                defaut. Les colonnes monetaires, effectifs et montants sont forcees en
                numerique via <code>NUMERIC_COLUMNS</code>.
            </p>
        </div>
        <div class="doc-block">
            <h3>17. Deploiement serveur</h3>
            <p>
                Sur un serveur, installer les dependances avec le fichier
                <code>APP/requirements.txt</code>, placer les donnees dans
                <code>data/</code>, creer la base avec le script de migration puis lancer
                Streamlit en mode headless. Exemple :
                <code>streamlit run APP\streamlit_app.py --server.headless true --server.port 8504</code>.
                La machine serveur n'a pas besoin d'Excel installe, car l'ecriture est
                assuree par OpenPyXL.
            </p>
        </div>
