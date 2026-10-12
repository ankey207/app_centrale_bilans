# -*- coding: utf-8 -*-

'''
Ce module contient toute les fonctions qui permettent de produire les tableaux de la centrale de bilans  en considérant 
le format des tableaux de 2018 (avec SYSCOHADA révisé):
1- classeur excel :Centrale Bilans(Synthese et analyse)_mis_forme.xlsx)
2- Centrale Bilans(Activités/divisions)_mis_forme.xlsx

'''

'''
Des packages natives de python ont été utilisés pour produire ce module:
1- xlwings (qui permet d'intéragir avec excel depuis python);
2- pandas (pour la mise en forme en dataframe ("tableau de python") des données extraites de la base SQL);
3- numpy  (utiliser par pandas);
4- os (qui permet d'intéragir avec le système d'exploitation pour connaître le chemin d'accès d'un dossier ou d'un fichier);
5- pyodbc (ce package a été utilisé dans le module Acces_sql pour intéragir avec SQL SERVER)
6- PyQt5 pour l'interface graphique 

NB: Si le logiciel déclare ne pas connaître ces packages, il vous faut juste les installés depuis l'invite de commande via la commande : pip install nom_du_package
(bien sur python doit être installé sur la machine).
'''

'''
Le package  Acces_sql a été développé par  DABIE ABRAHAM GNADJA (stagiaire ISE).
'''
"""
NB: Les lignes et les colonnes où l'on doit insérer les données dans les fichiers excel on été définis en considèrant le format des tableaux de 2018.

"""



## ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------

# modules et packages




from statistics import mean, median
import Acces_duckdb as Acces_sql
import duckdb
import pandas as pd
import numpy as np
import os
import gc
from pathlib import Path
from population_entreprises import (
    CODE_ACTIVITE_NON_RENSEIGNEE,
    preparer_population,
)
from excel_openpyxl import (
    DeleteShiftDirection,
    OpenPyXLBook,
    insert_in_excel as openpyxl_insert_in_excel,
    ouvrir_fichier_excel as openpyxl_ouvrir_fichier_excel,
    save_fichier as openpyxl_save_fichier,
)


class xlwings:
    Book = OpenPyXLBook


class ProductionIncomplete:
    """Production enregistree, mais certains blocs ont echoue.

    erreurs : {libelle du bloc: message d'erreur}, dans l'ordre de production.
    """

    def __init__(self, erreurs:dict):
        self.erreurs=dict(erreurs)
        self.blocs_en_echec=list(self.erreurs)

    def __bool__(self):
        return True # le fichier a bien ete produit


APP_DIR = Path(__file__).resolve().parent


def secteurs_depuis_duckdb(serveur_name:str,bd_name:str,avec_libelle:bool=False):
    database_path=serveur_name or bd_name
    with duckdb.connect(database_path, read_only=True) as conn:
        preparer_population(conn)
        rows=conn.execute(
            """
            SELECT COD_SECT_ACTI, LIB_SECT_ACTI
            FROM secteur_activite
            WHERE COD_SECT_ACTI IS NOT NULL
            ORDER BY COD_SECT_ACTI
            """
        ).fetchall()
        non_renseignee_presente=conn.execute(
            "SELECT EXISTS(SELECT 1 FROM entreprise WHERE COD_SECT_ACTI=?)",
            [CODE_ACTIVITE_NON_RENSEIGNEE],
        ).fetchone()[0]
    # La rubrique NR appartient aux syntheses, pas aux unites de maquette.
    rows=[row for row in rows if row[0]!=CODE_ACTIVITE_NON_RENSEIGNEE
          or (avec_libelle and non_renseignee_presente)]
    if avec_libelle:
        return [f"{str(code).strip()}:{'' if libelle is None else str(libelle).strip()}" for code, libelle in rows]
    return [str(code).strip() for code, _ in rows]


def mapping_unites_activites_depuis_duckdb(serveur_name:str,bd_name:str,niveau:str):
    database_path=serveur_name or bd_name
    if niveau=="groupe":
        code_column="sec.COD_SDIV_ACTI"
    else:
        code_column="sdiv.COD_DIV_ACTI"
    with duckdb.connect(database_path, read_only=True) as conn:
        preparer_population(conn)
        rows=conn.execute(
            f"""
            SELECT DISTINCT {code_column} AS code_unite, sec.COD_SECT_ACTI
            FROM activites a
            INNER JOIN secteur_activite sec
                ON a.COD_SECT_ACTI = sec.COD_SECT_ACTI
            INNER JOIN sous_division_activite sdiv
                ON sec.COD_SDIV_ACTI = sdiv.COD_SDIV_ACTI
            WHERE {code_column} IS NOT NULL
              AND sec.COD_SECT_ACTI IS NOT NULL
            ORDER BY code_unite, sec.COD_SECT_ACTI
            """
        ).fetchall()
    mapping={}
    for code_unite, code_activite in rows:
        code_unite=str(code_unite).strip()
        code_activite=str(code_activite).strip()
        if not code_unite or not code_activite:
            continue
        mapping.setdefault(code_unite, []).append(code_activite)
    return mapping






# II/ FONCTIONS D'AIDE POUR D'AUTRES FONCTIONS 


#------------------------------------------------------------------------- Début de la programmation----------------------------------------------------------#

'''
Ces fonctions servent à avoir accès au fichier excel, le remplir et le sauvegarder
'''
def ouvrir_fichier_excel(chemin_fichier_excel:str):
    return openpyxl_ouvrir_fichier_excel(chemin_fichier_excel)

def save_fichier(fichier:xlwings.Book,chemin_fichier:str):
    openpyxl_save_fichier(fichier, chemin_fichier)
     

def insert_in_excel(fichier:xlwings.Book,data,nom_feuille:str,start_row:int,start_col:str="A"):

    '''
    On définit une fonction qui permet remplir les tableaux du fichier excel Centrale Bilans(Synthese et analyse)_mis_forme.xlsx et "Centrale Bilans(Activités)_mis_forme.xlsx"
    Cette fonction prend en argument le chemin d'accès du fichier excel,
    les données à exporter,la feuille du classeur à remplir, la ligne de début (start_row) et la colonne de début(start_col)
    '''
    openpyxl_insert_in_excel(fichier, data, nom_feuille, start_row, start_col)
    

def conserver_uniquement_feuilles(fichier:xlwings.Book,prefixe_feuille:str,codes_a_conserver:list):
    codes={str(code).strip().upper() for code in codes_a_conserver if str(code).strip()}
    feuilles_a_supprimer=[]
    for feuille in list(fichier.workbook.sheetnames):
        feuille_norm=str(feuille).strip().upper()
        prefixe_norm=prefixe_feuille.upper()
        if feuille_norm.startswith(prefixe_norm):
            code=feuille_norm[len(prefixe_norm):].strip()
            if code not in codes:
                feuilles_a_supprimer.append(feuille)
        elif prefixe_norm == "DIVISION" and feuille_norm.startswith("DIVISIONS"):
            feuilles_a_supprimer.append(feuille)

    for feuille in feuilles_a_supprimer:
        if len(fichier.workbook.sheetnames) > 1:
            del fichier.workbook[feuille]
    if feuilles_a_supprimer:
        print(f"Feuilles non retenues supprimees du fichier de sortie: {len(feuilles_a_supprimer)}")


def nettoyer_codes(codes:list):
    return [str(code).strip() for code in codes if code is not None and str(code).strip()]


def statistiques_ratios_duckdb(data_secteur:list):
    rows=[]
    for ratio_index, valeurs in enumerate(data_secteur):
        for valeur in valeurs:
            if isinstance(valeur, str) == False:
                rows.append((ratio_index, float(valeur)))

    empty_stats=["N/A"] * len(data_secteur)
    ratio_moyen=empty_stats.copy()
    extreme_inf=empty_stats.copy()
    premier_quartile=empty_stats.copy()
    mediane=empty_stats.copy()
    troisieme_quartile=empty_stats.copy()
    extreme_sup=empty_stats.copy()
    ecart_type=empty_stats.copy()

    if not rows:
        return [ratio_moyen, extreme_inf, premier_quartile, mediane, troisieme_quartile, extreme_sup, ecart_type]

    conn=duckdb.connect(":memory:")
    try:
        conn.execute("CREATE TEMP TABLE ratio_values(ratio_index INTEGER, valeur DOUBLE)")
        conn.executemany("INSERT INTO ratio_values VALUES (?, ?)", rows)
        resultats=conn.execute(
            """
            SELECT
                ratio_index,
                avg(valeur) AS moyenne,
                min(valeur) AS minimum,
                quantile_cont(valeur, 0.25) AS q1,
                median(valeur) AS med,
                quantile_cont(valeur, 0.75) AS q3,
                max(valeur) AS maximum,
                stddev_pop(valeur) AS ecart_type
            FROM ratio_values
            GROUP BY ratio_index
            ORDER BY ratio_index
            """
        ).fetchall()
    finally:
        conn.close()

    for ratio_index, moyenne, minimum, q1, med, q3, maximum, ecart in resultats:
        ratio_moyen[ratio_index]=moyenne
        extreme_inf[ratio_index]=minimum
        premier_quartile[ratio_index]=q1
        mediane[ratio_index]=med
        troisieme_quartile[ratio_index]=q3
        extreme_sup[ratio_index]=maximum
        ecart_type[ratio_index]=0 if ecart is None else ecart

    return [ratio_moyen, extreme_inf, premier_quartile, mediane, troisieme_quartile, extreme_sup, ecart_type]


def dictionnaires_ratio_par_entreprise(entreprises:list,code_variable:list,montant_net:list,brut:list,effectif:list,personnel_ivoirien:list):
    dict_data={}
    dict_data_valeur_brut={}
    dict_data_effectif={}
    dict_data_personnel_ivoirien={}
    for ent, variable, net, brut_value, eff_value, ivoirien_value in zip(
        entreprises,
        code_variable,
        montant_net,
        brut,
        effectif,
        personnel_ivoirien,
    ):
        if ent not in dict_data:
            dict_data[ent]={}
            dict_data_valeur_brut[ent]={}
            dict_data_effectif[ent]={}
            dict_data_personnel_ivoirien[ent]={}
        dict_data[ent][variable]=net
        dict_data_valeur_brut[ent][variable]=brut_value
        dict_data_effectif[ent][variable]=eff_value
        dict_data_personnel_ivoirien[ent][variable]=ivoirien_value
    return dict_data,dict_data_valeur_brut,dict_data_effectif,dict_data_personnel_ivoirien
    
    
#----------------------------------------------------------------------------Fin_des_fonctions--------------------------------------------------------------------#



    


def dictionnaire_data(secteurs:list,code_variable:list,valeurs:list,nombre_data_par_sect:list):
    '''
    Cette fonction permet de créer un dictionnaire de données de la forme {"un_secteur":{"variable":valeur_variable},....}
    secteurs: liste des secteurs d'activités où l'on dispose des informations sur les variables (obtenus suite à une requête)
    code_variable= liste des codes des variables définis dans le cahier des charges
    '''
    dict_data={}
    position=0
    for i in range(len(nombre_data_par_sect)):
        id_debut=position
        id_fin=position+nombre_data_par_sect[i]
        position=id_fin
        dict_data[secteurs[i]]={k:v for (k,v) in zip(code_variable[id_debut:id_fin],valeurs[id_debut:id_fin])}
    return dict_data # Retourne le dictionnaire de données 

def aggregation_bilan(serveur_name:str,user:str,password:str,bd_name:str,elements_a_aggreger:list,total:bool,par_sect,secteurs_obtenus:list):
    '''
    cette fonction sert à faire une aggrégation principalement(une somme) de variables du bilan par secteurs et/ou tous secteurs confondus  qui seront entrées sous forme de liste à l'aide du paramètre elements_a_aggreger
    '''
    scripts=["code_bilan1.sql","code_bilan2.sql"]
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts)
    secteur=[ligne[0] for ligne in resultats[1]] # Codes des secteurs activités
    valeurs=[ligne[2] for ligne in resultats[0]] # MNT_NET_EXO
    code_lig=[ligne[0] for ligne in resultats[0]] # REF_LIG
    # Cette liste contient le nombre de résultats de la première requête lié à chaque secteur dans l'ordre de la liste secteur ci-dessus
    nombre_data=[ligne[1] for ligne in resultats[1]]
    # Création d'un dictionnaire qui a pour clé un secteur d'activité et pour valeur un dictionnaire de la forme clé=REF_LIG et 'valeur'=MNT_NET_EXO associé à REF_LIG

    dict_data=dictionnaire_data(secteur,code_lig,valeurs,nombre_data)

    data=[]
    if par_sect:
        valeurs_sect=[sum([get_value(v,element) for element in elements_a_aggreger]) for v in dict_data.values()]
        valeurs_sect=[valeurs_sect[secteur.index(secteurs_obtenus[i])] for i in range(len(secteurs_obtenus))]
        data.append(valeurs_sect)
    if total:
        valeur_total=sum([sum([get_value(v,element) for element in elements_a_aggreger]) for v in dict_data.values()])
        data.append(valeur_total)
    return data # data est une liste qui contient une liste de valeurs pour les secteurs obtenus et un entier pour la valeur totale (tous secteurs confondus)

def get_value(v:dict,x:str):
    '''
    Cette fonction permet d'obtenir une donnée dans un dictionnaire de données 
    '''
    try:
        resultat=v[x]
    except:# Si la clé ne se trouve pas dans le dictionnaire on retourne la valeur 0
        resultat=0
    if resultat==None:
        resultat=0
    if type(resultat)==str:
        if resultat.isdigit():
            resultat=float(resultat)
        else:
            resultat=0
    return(resultat)

def calcul(v1,v2):
    
    """
    Cette fonction permet de calculer un pourcentage
    """
    try:
        resultat=v1*100/v2
    except:
        resultat=" " # les cases vides dans les tableaux au niveau des pourcentages sont présentes lorsque le dénominateur est nul.
    return resultat


#-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------#








# III/ FONCTIONS PRINCIPALES DE L'APPLICATION



#___________________________________________________________________________________Les fonctions principales_________________________________________________________________________________________#
#___________________________________________________________________________________Les fonctions principales_________________________________________________________________________________________#
#___________________________________________________________________________________Les fonctions principales_________________________________________________________________________________________#
#___________________________________________________________________________________Les fonctions principales_________________________________________________________________________________________#
#___________________________________________________________________________________Les fonctions principales_________________________________________________________________________________________#



'''
On défini les fonctions pour générer tout simultanéement
'''
def centrale_synthese_analyse(serveur_name:str,user:str,password:str,bd_name:str,name_file:str):
    " Produire les tableaux de synthèse et analyse de la centrale de bilans "

    # (message de suivi, libellé du bloc, fonction de production)
    blocs=[
        ("Production du classement des entreprsies (selon la VA) en cours...","Classement selon la VA",classement_VA),
        ("Production du tableau effectif et masse salariale en cours...","Effectifs et masse salariale",effectif_salaire),
        ("Production du Bilan en cours...","Bilan",bilan),
        ("Production du tableau de Résultat en cours...","Compte de résultat",resultat),
        ("Production du Tableau de Flux de Trésorerie (TFT) en cours...","TFT",tft),
        ("Production du tableau répartition de la valeur ajoutée et Stockage Produit en cours...","Répartition de la VA et CA/stockage",repartition_va_CaStockageProduit),
        ("Production de la Structure du Bilan en cours...","Structure du bilan",StructureBilan),
        ("Production des contrôles financiers (Afrique,Europe,Asie,Amérique) en cours...","Contrôles financiers",ControleFinancier),
        ("Production du Tableau des effectifs et salaires selon l'origine du personnel en cours...","Effectifs et salaires par origine",effectif_salaire_par_origine),
        ("Production de la répartition des entreprises selon les effectifs en cours...","Répartition selon les effectifs",RepartitionEffectif),
        ("Production de la répartition du Chiffre d'Affaire et du Résultat Net en cours...","Répartition CA / résultat net",Chiffre_affaire_resultat_net_repartition),
    ]

    # Création des tableaux 
    try:
        fichier_synthese=ouvrir_fichier_excel(name_file)
        erreurs={} # libellé du bloc -> message d'erreur
        for message,libelle,production in blocs:
            try:
                print(message)
                production(serveur_name,user,password,bd_name,fichier_synthese)
            except Exception as err:
                print(err)
                erreurs[libelle]=str(err)
        if len(erreurs)==len(blocs):
            print('Pas de donnés suffissantes pour produire les tableaux !')
            return False
        
        save_fichier(fichier_synthese,name_file) # fin des ajouts et sauvegarde du fichier 
        if erreurs:
            print(f"Production incomplete, bloc(s) en echec : {', '.join(erreurs)}")
            return ProductionIncomplete(erreurs) # le fichier est produit mais incomplet
        return True
    except Exception as err:
        print(err)
        return False
     



#-----------------------------------------------------------------------------------------------------------------------------------------------------------#

def centrale_secteur(serveur_name:str,user:str,password:str,bd_name:str,name_file:str,secteurs_selectionnes:list=None):
    '''
    Cette fonction permet de générer les tableaux de la centrale de bilans pour chaque secteur present dans la table DuckDB secteur_activite.
    Elle produit seulement les tableaux suivant: effectif salaire , bilan,resultat,tft
    '''
    

    try:
    # Production des tableaux
        fichier_secteur=ouvrir_fichier_excel(name_file)
        les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name)
        if secteurs_selectionnes:
            secteurs_a_garder={str(code).strip().upper() for code in secteurs_selectionnes if str(code).strip()}
            les_secteurs_consideres=[code for code in les_secteurs_consideres if str(code).strip().upper() in secteurs_a_garder]
            if not les_secteurs_consideres:
                print("Aucun secteur selectionne ne correspond aux secteurs disponibles.")
                return False
        print(f"Secteurs retenus pour la production: {', '.join(les_secteurs_consideres)}")
        
        print("Production des tableaux effectifs et masse salriales en cours...")
        effectif_salaire_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
        print("Production des tableaux effectifs et masse salriales terminée")
        print("Production des BILANS en cours...")
        bilan_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
        print("Production des BILANS terminée")
        print("Production des Comptes de Résultat en cours...")
        resultat_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
        print("Production des Comptes de Résultat terminée")
        print("Production des Tableaux des Flux de TRésorerie (TFT) en cours...")
        tft_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
        print("Production des Tableaux des Flux de TRésorerie (TFT) terminée")
        for code_secteur in les_secteurs_consideres:
            nombre_entreprise_pour_secteur_ou_division(serveur_name,user,password,bd_name,fichier_secteur,"ACTIVITE"+" "+f"{code_secteur}",[41,42,43,81,82,83],["E","F"],code_secteur)
        print("les tableaux suivants sont produits pour les secteurs retenus: bilan,resultat,tft,effectif_salaire")

        # production des ratios
        
        for i in range(len(les_secteurs_consideres)):
            print(f'Production des ratios du secteur {les_secteurs_consideres[i]} en cours ...')
            ratio(serveur_name,user,password,bd_name,les_secteurs_consideres[i],fichier_secteur)
            print(f'Les tableaux de ratio de {i+1} secteur(s) sont produits')
        
        if secteurs_selectionnes:
            conserver_uniquement_feuilles(fichier_secteur,"ACTIVITE",les_secteurs_consideres)
        save_fichier(fichier_secteur,name_file)
        return True 
        
    except Exception as err:
        print(err)
        return False # une erreur s'est produite 





#-----------------------------------------------------------------------------------------------------------------------------------------------------------#



def centrale_division(
    serveur_name:str,
    user:str,
    password:str,
    bd_name:str,
    name_file:str,
    type_production:str=None,
    divisions_selectionnees:list=None,
    niveau_agregation:str="division",
):
    """
    
    Cette fonction utilise les productions sectorielles pour obtnir celles des divisions. Elle produit uniquement les tableaux suivant: effectif salaire, bilan ,compte de resultat, TFT
    """
    
    # sous fonction
    def obtenir_pour_la_division(data_tous_secteurs:list,secteurs_division:list):
        data_secteurs_division=data_tous_secteurs[:len(secteurs_division)]
        if len(data_tous_secteurs)>len(secteurs_division):
            data_tous_secteurs=data_tous_secteurs[len(secteurs_division):] # on retire les donnés des secteurs liés à la division considérée 
        else:
            data_tous_secteurs=[]
        return (data_secteurs_division,data_tous_secteurs)

    def calcul_pour_division(data:list):
        data=[ligne for ligne in data if ligne!=None]
        resultat=[]
        if data: # if data!=[]
            for i in range(len(data[0])): # pour avoir le nombre de variable
                liste=[ligne[i] for ligne in data]
                resultat.append([sum([element[j] for element in liste if isinstance(element[j],str)==False]) for j in range(len(liste[0]))])
        
        return resultat
    # fin des sous fonction

    niveau_agregation="groupe" if niveau_agregation=="groupe" else "division"
    libelle_unite="groupe" if niveau_agregation=="groupe" else "division"
    libelle_unite_pluriel="Groupes" if niveau_agregation=="groupe" else "Divisions"
    prefixe_feuille="GROUPE" if niveau_agregation=="groupe" else "DIVISION"
    controles_actifs=niveau_agregation=="division"

    fichier_division=ouvrir_fichier_excel(name_file)
    fichier_secteur=fichier_division
    dict_data=mapping_unites_activites_depuis_duckdb(serveur_name,bd_name,niveau_agregation)
    divisions=list(dict_data.keys())
    secteurs=[code_secteur for code_division in divisions for code_secteur in dict_data[code_division]]

    if divisions_selectionnees:
        divisions_a_garder={str(code).strip().upper() for code in divisions_selectionnees if str(code).strip()}
        dict_data={code: liste_secteurs for code, liste_secteurs in dict_data.items() if code in divisions_a_garder}
        divisions=[code for code in divisions if code in dict_data]
        secteurs=[code_secteur for code_division in divisions for code_secteur in dict_data[code_division]]
        if not dict_data:
            print(f"Aucun {libelle_unite} selectionne ne correspond aux {libelle_unite_pluriel.lower()} disponibles dans la base.")
            return False
    production_divisions_specifiques=bool(divisions_selectionnees)
            
    # nombre d'entreprise SMT  et Normal pour chaque division
    for code_division in dict_data.keys():
        nombre_entreprise_pour_secteur_ou_division(serveur_name,user,password,bd_name,fichier_division,prefixe_feuille+" "+f"{code_division}",[41,42,43,80,81,82],["E","F"],code_division)

    les_ctrl={'ENTREPRISE SOUS CONTROLE PRIVE ETRANGER':"EntrepriseEntranger",'ENTREPRISE SOUS CONTROLE PRIVE NATIONAL':"EntrepriseNational",'ENTREPRISE SOUS CONTROLE PUBLIC':"EntreprisePublic"}

    if controles_actifs and not production_divisions_specifiques:
        for ctrl in les_ctrl.keys():

            scripts=['lt_ent_ctrl1.sql']
            resultats_req=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts,replace=['type_controle_entreprise',ctrl])
            systeme=[ligne[2] for ligne in resultats_req[0]]
            systeme=[ele for ele in systeme if ele in ["NORMAL","S.M.T.","SMT"]]
            try:
                esp=systeme.count('SMT')
                        
            except:
                esp=0
                        
            nombre_entreprise_pour_secteur_ou_division(serveur_name,user,password,bd_name,fichier_division,f"Divisions{les_ctrl.get(ctrl)}",[41,42,43,80,81,82],["E","F"],ctrl,data=[len(systeme),systeme.count("NORMAL"),systeme.count("S.M.T.")+esp])

    if type_production==None:

        try:

            #1/ Effectif salaire
            print("Production des Effectifs et Masses Salariales des Divisions en cours...")
            data_des_sect=effectif_salaire_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True)   # permet d'obtenir les donnés du tableau effectif et salaire pour tous les secteurs 
            data_des_sect_interne,data_des_sect_externe=data_des_sect[0],data_des_sect[1] 
            
            for code_division,liste_secteurs in dict_data.items():
                print(code_division,liste_secteurs)
                

                data_des_sect_de_la_division_interne,data_des_sect_interne=obtenir_pour_la_division(data_des_sect_interne,liste_secteurs)
                
                data_des_sect_de_la_division_externe,data_des_sect_externe=obtenir_pour_la_division(data_des_sect_externe,liste_secteurs)
                
                # Agéger pour obtenir les données pour la division 
                effectif_salaire_interne_division=calcul_pour_division(data_des_sect_de_la_division_interne)
                effectif_salaire_externe_division=calcul_pour_division(data_des_sect_de_la_division_externe)
                

                # Création du tableau effectif salaire de la division 

                # interne
                
                if effectif_salaire_interne_division:
                    id_ligne=[8,9,10,11,12,13,14]
                    id_colonne=["C","D","E","F","G","H","I","R","S","T","U","V","W","Z"]
                    for j in range(len(effectif_salaire_interne_division)):
                        for i in range(len(effectif_salaire_interne_division[j])):
                            insert_in_excel(fichier_division,effectif_salaire_interne_division[j][i],prefixe_feuille+" "+f"{code_division}",id_ligne[i],id_colonne[j])
                
                
                

                if effectif_salaire_interne_division:
                        id_ligne=[20,21,22,23,24,25,26]
                        id_colonne=["C","D","E","F","G","H","I","C","D","E","F","G","H","I"]
                        for j in range(len(effectif_salaire_interne_division)):
                            for i in range(len(effectif_salaire_interne_division[j])):
                                insert_in_excel(fichier_division,effectif_salaire_interne_division[j][i],prefixe_feuille+" "+f"{code_division}",id_ligne[i],id_colonne[j])

                
                
                # externe
                if effectif_salaire_externe_division: 
                    effectif_salaire_externe_division[-2][-1]=" " # YO n'est pas considéré pour les factures 
                    effectif_salaire_externe_division[-1][-1]=" " # YO n'est pas considéré pour les factures
                    id_ligne=[31,32,33,34,35,36,37,38]
                    id_colonne=["C","D","E","F","G","H","I","J","K"]
                    for j in range(len(effectif_salaire_externe_division)):
                        for i in range(len(effectif_salaire_externe_division[j])):
                            insert_in_excel(fichier_division,effectif_salaire_externe_division[j][i],prefixe_feuille+" "+f"{code_division}",id_ligne[i],id_colonne[j])
                    print(f"Effectif et salaire prêt pour la division {code_division}")

                if controles_actifs and not production_divisions_specifiques:
                    for ctrl in les_ctrl.keys():
                    
                        effectif_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])


                print("Production des Effectifs et Masses Salariales des Divisions Terminée")

                

            #2/ Bilan
            print("Production des Bilans des Divisions en cours...")
            data_des_secteurs=bilan_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True) # Permet d'obtenir le bilan pour chaque secteur obtenu dans la requête
            d_actif_des_secteurs=data_des_secteurs[0]
            d_passif_des_secteurs=data_des_secteurs[1]

            for code_division,liste_secteurs in dict_data.items():
                print(code_division,liste_secteurs)

                d_actif_des_secteurs_de_la_division,d_actif_des_secteurs=obtenir_pour_la_division(d_actif_des_secteurs,liste_secteurs)
                d_passif_des_secteurs_de_la_division,d_passif_des_secteurs=obtenir_pour_la_division(d_passif_des_secteurs,liste_secteurs)

                # Agéger pour obtenir les données pour la division
                d_actif_division=calcul_pour_division(d_actif_des_secteurs_de_la_division)
                d_passif_division=calcul_pour_division(d_passif_des_secteurs_de_la_division)

                # Création du Bilan de la Division
                if d_actif_division:
                    id_actif=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74]
                    colonne=["C","D"]
                    for j in range(len(d_actif_division)): # on parcour les colonnes (Brut et Net ) 
                        for i in range(len(id_actif)): # pour chaque colonne on parcour les données obtenues 
                            insert_in_excel(fichier_division,d_actif_division[j][i],prefixe_feuille+" "+f"{code_division}",id_actif[i],colonne[j])

                if d_passif_division:
                    id_passif=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,70,71,72,73,74]
                    colonne=["J"]
                    for j in range(len(d_passif_division)): # on parcour les colonnes (Brut et Net ) 
                        for i in range(len(id_passif)): # pour chaque colonne on parcour les données obtenues 
                            insert_in_excel(fichier_division,d_passif_division[j][i],prefixe_feuille+" "+f"{code_division}",id_passif[i],colonne[j])

                    print(f"Bilan prêt pour la division {code_division}")
            if controles_actifs and not production_divisions_specifiques:
                for ctrl in les_ctrl.keys():
                    
                    bilan_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])

            print("Production des Bilans des Divisions terminée")

            #3/ Resultat
            
            print("Production des Comptes de Résultats des Divisions en cours...")
            resultat_des_secteurs=resultat_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True) # Permet d'obtenir le resultat pour chaque secteur 

            for code_division,liste_secteurs in dict_data.items():
                print(code_division,liste_secteurs)

                resultat_des_secteurs_de_la_division,resultat_des_secteurs=obtenir_pour_la_division(resultat_des_secteurs,liste_secteurs)

                # Agéger pour obtenir les données pour la division
                resultat_division=calcul_pour_division(resultat_des_secteurs_de_la_division)
                if resultat_division:
                    resultat_division=resultat_division[0] # il y a une seule colonne pour ce tableau 
                    resultat_division.insert(0," ") # il y'a une seule variable
                    data=pd.DataFrame({"Exercice N":resultat_division})
                    # Création du Resultat de la Division
                    insert_in_excel(fichier_division,data,prefixe_feuille+" "+f"{code_division}",82,"I")

                    print(f"Resultat prêt pour la division {code_division}")
            if controles_actifs and not production_divisions_specifiques:
                for ctrl in les_ctrl.keys():
                    
                    resultat_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])

            print("Production des Comptes de Résultats des Divisions terminée")

            #4/ TFT
            
            print("Production des Tableaux de Flux de Trésoreries des Divisions en cours...")
            tft_des_secteurs=tft_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True)

            for code_division,liste_secteurs in dict_data.items():
                print(code_division,liste_secteurs)

                tft_des_secteurs_de_la_division,tft_des_secteurs=obtenir_pour_la_division(tft_des_secteurs,liste_secteurs)

                # Agéger pour obtenir les données pour la division
                tft_division=calcul_pour_division(tft_des_secteurs_de_la_division)
                
                if tft_division:
                    tft_division=tft_division[0]
                    # Création du Resultat de la Division

                    id_ligne=[140,142,143,144,145,146,147,148,150,151,152,153,154,155,157,158,159,160,161,163,164,165,166,167,168,169] # V en 147, ZB en 148 ; 149 est le titre des investissements.
                    for j in range(len(tft_division)):
                        insert_in_excel(fichier_division,tft_division[j],prefixe_feuille+" "+f"{code_division}",id_ligne[j],"I")

                    print(f"TFT prêt pour la division {code_division}")
            if controles_actifs and not production_divisions_specifiques:
                for ctrl in les_ctrl.keys():
                    tft_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])

            print("Production des Tableaux de Flux de Trésoreries des Divisions terminée")

                

            # Production des ratios
            print(f"Debut de la production des ratios des {libelle_unite_pluriel}")

            for i in range(len(divisions)):

                print(f'Production des ratios du {libelle_unite} {divisions[i]} en cours...')
                if niveau_agregation=="groupe":
                    ratio_division_apartir_secteur(
                        serveur_name,
                        user,
                        password,
                        bd_name,
                        fichier_division,
                        dict_data[divisions[i]],
                        divisions[i],
                        prefixe_feuille=prefixe_feuille,
                    )
                else:
                    ratio(serveur_name,user,password,bd_name,divisions[i],fichier_division,si_pour_division=True)
                print(f'Production des ratios du {libelle_unite} {divisions[i]} terminee')
                print(f'Les tableaux de ratio de {i+1} {libelle_unite}(s) sont produits')

            if controles_actifs and not production_divisions_specifiques:
                for ctrl in les_ctrl.keys():
                    scripts=['lt_ent_ctrl1.sql','lt_ent_ctrl2.sql']
                    resultats_req=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts,replace=['type_controle_entreprise',ctrl])
                    # divsions selon les contrôles de gestion: privée, public et étranger
                    entreprises=[ligne[0] for ligne in resultats_req[0]] # les entreprises sous contrôle pubilc/privé/étranger 
                    secteurs=nettoyer_codes([ligne[0] for ligne in resultats_req[1]])
                    if not secteurs:
                        print(f"Aucun secteur valide pour {ctrl}; ratios non produits.")
                        continue
                    print(f'Production des ratios de la division {ctrl} en cours...')
                    ratio_division_apartir_secteur(serveur_name,user,password,bd_name,fichier_division,secteurs,les_ctrl.get(ctrl),cas_du_critere_controle_entreprise=entreprises)
                    print(f'Production des ratios de la division {ctrl} terminée')

            print("FIN de la production des ratios des Divisions")

            if production_divisions_specifiques:
                conserver_uniquement_feuilles(fichier_division,prefixe_feuille,divisions)
            save_fichier(fichier_division,name_file)
            return True 

        except Exception as err:
            print(err)
            return False # une erreur s'est produite 

    else:
        
        try:
            if type_production=='effectif':

                #1/ Effectif salaire
                print("production des effectifs et masses salariales des divisions en cours...")

                data_des_sect=effectif_salaire_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True)   # permet d'obtenir les donnés du tableau effectif et salaire pour tous les secteurs 
                data_des_sect_interne,data_des_sect_externe=data_des_sect[0],data_des_sect[1] 
                


                for code_division,liste_secteurs in dict_data.items():
                    print(code_division,liste_secteurs)
                    

                    data_des_sect_de_la_division_interne,data_des_sect_interne=obtenir_pour_la_division(data_des_sect_interne,liste_secteurs)
                    
                    data_des_sect_de_la_division_externe,data_des_sect_externe=obtenir_pour_la_division(data_des_sect_externe,liste_secteurs)
                    
                    # Agéger pour obtenir les données pour la division 
                    effectif_salaire_interne_division=calcul_pour_division(data_des_sect_de_la_division_interne)
                    effectif_salaire_externe_division=calcul_pour_division(data_des_sect_de_la_division_externe)
                    

                    # Création du tableau effectif salaire de la division 

                    # interne
                    
                    if effectif_salaire_interne_division:
                        id_ligne=[8,9,10,11,12,13,14]
                        id_colonne=["C","D","E","F","G","H","I","R","S","T","U","V","W","Z"]
                        for j in range(len(effectif_salaire_interne_division)):
                            for i in range(len(effectif_salaire_interne_division[j])):
                                insert_in_excel(fichier_division,effectif_salaire_interne_division[j][i],prefixe_feuille+" "+f"{code_division}",id_ligne[i],id_colonne[j])

                    if effectif_salaire_interne_division:
                        id_ligne=[20,21,22,23,24,25,26]
                        id_colonne=["C","D","E","F","G","H","I","C","D","E","F","G","H","I"]
                        for j in range(len(effectif_salaire_interne_division)):
                            for i in range(len(effectif_salaire_interne_division[j])):
                                insert_in_excel(fichier_division,effectif_salaire_interne_division[j][i],prefixe_feuille+" "+f"{code_division}",id_ligne[i],id_colonne[j])



                    # externe
                    if effectif_salaire_externe_division: 
                        effectif_salaire_externe_division[-2][-1]=" " # YO n'est pas considéré pour les factures 
                        effectif_salaire_externe_division[-1][-1]=" " # YO n'est pas considéré pour les factures
                        id_ligne=[31,32,33,34,35,36,37,38]
                        id_colonne=["C","D","E","F","G","H","I","J","K"]
                        for j in range(len(effectif_salaire_externe_division)):
                            for i in range(len(effectif_salaire_externe_division[j])):
                                insert_in_excel(fichier_division,effectif_salaire_externe_division[j][i],prefixe_feuille+" "+f"{code_division}",id_ligne[i],id_colonne[j])
                        print(f"Effectif et salaire prêt pour la division {code_division}")

                if controles_actifs and not production_divisions_specifiques:
                    for ctrl in les_ctrl.keys():
                        effectif_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])
                    
                        print(f"les tableaux: effectifs et masse salariales sont prêtes pour {ctrl}")
                print("Production des effectifs et masses salariales avec succès")
                

            #2/ Bilan
            
            if type_production=='bilan':

                print("Production des Bilans des divisions en cours...")
                data_des_secteurs=bilan_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True) # Permet d'obtenir le bilan pour chaque secteur obtenu dans la requête
                d_actif_des_secteurs=data_des_secteurs[0]
                d_passif_des_secteurs=data_des_secteurs[1]

                for code_division,liste_secteurs in dict_data.items():
                    print(code_division,liste_secteurs)

                    d_actif_des_secteurs_de_la_division,d_actif_des_secteurs=obtenir_pour_la_division(d_actif_des_secteurs,liste_secteurs)
                    d_passif_des_secteurs_de_la_division,d_passif_des_secteurs=obtenir_pour_la_division(d_passif_des_secteurs,liste_secteurs)

                    # Agéger pour obtenir les données pour la division
                    d_actif_division=calcul_pour_division(d_actif_des_secteurs_de_la_division)
                    d_passif_division=calcul_pour_division(d_passif_des_secteurs_de_la_division)

                    # Création du Bilan de la Division
                    if d_actif_division:
                        id_actif=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74]
                        colonne=["C","D"]
                        for j in range(len(d_actif_division)): # on parcour les colonnes (Brut et Net ) 
                            for i in range(len(id_actif)): # pour chaque colonne on parcour les données obtenues 
                                insert_in_excel(fichier_division,d_actif_division[j][i],prefixe_feuille+" "+f"{code_division}",id_actif[i],colonne[j])

                    if d_passif_division:
                        id_passif=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,70,71,72,73,74]

                        colonne=["J"]
                        for j in range(len(d_passif_division)): # on parcour les colonnes (Brut et Net ) 
                            for i in range(len(id_passif)): # pour chaque colonne on parcour les données obtenues 
                                insert_in_excel(fichier_division,d_passif_division[j][i],prefixe_feuille+" "+f"{code_division}",id_passif[i],colonne[j])

                        print(f"Bilan prêt pour la division {code_division}")

                if controles_actifs and not production_divisions_specifiques:
                    for ctrl in les_ctrl.keys():
                        
                        bilan_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])
                        print(f"les tableaux: bilans sont prêtes pour {ctrl}")    
                print("Production des Bilans des Divisions terminée")              

            #3/ Resultat
            
            if type_production=='resultat':
                print("production des comptes de Résultats des Divisions en cours ...")
                resultat_des_secteurs=resultat_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True) # Permet d'obtenir le resultat pour chaque secteur 

                for code_division,liste_secteurs in dict_data.items():
                    print(code_division,liste_secteurs)

                    resultat_des_secteurs_de_la_division,resultat_des_secteurs=obtenir_pour_la_division(resultat_des_secteurs,liste_secteurs)

                    # Agéger pour obtenir les données pour la division
                    resultat_division=calcul_pour_division(resultat_des_secteurs_de_la_division)
                    if resultat_division:
                        resultat_division=resultat_division[0] # il y a une seule colonne pour ce tableau 
                        resultat_division.insert(0," ") # il y'a une seule variable
                        data=pd.DataFrame({"Exercice N":resultat_division})
                        # Création du Resultat de la Division
                        insert_in_excel(fichier_division,data,prefixe_feuille+" "+f"{code_division}",82,"I")

                        print(f"Resultat prêt pour la division {code_division}")
                if controles_actifs and not production_divisions_specifiques:
                    for ctrl in les_ctrl.keys():
                        
                        resultat_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])
                        print(f"les tableaux: comptes résultats sont prêtes pour {ctrl}")
                print("production des comptes de Résultats des Divisions Terminée")

            #4/ TFT
            
            if type_production=='tft':
                print("production des Tableaux de Flux de Trésorerie des Divisions en cours ...")
                tft_des_secteurs=tft_secteur(serveur_name,user,password,bd_name,fichier_secteur,secteurs,si_pour_division=True)

                for code_division,liste_secteurs in dict_data.items():
                    print(code_division,liste_secteurs)

                    tft_des_secteurs_de_la_division,tft_des_secteurs=obtenir_pour_la_division(tft_des_secteurs,liste_secteurs)

                    # Agéger pour obtenir les données pour la division
                    tft_division=calcul_pour_division(tft_des_secteurs_de_la_division)
                    
                    if tft_division:
                        tft_division=tft_division[0]
                        # Création du Resultat de la Division

                        id_ligne=[140,142,143,144,145,146,147,148,150,151,152,153,154,155,157,158,159,160,161,163,164,165,166,167,168,169] # V en 147, ZB en 148 ; 149 est le titre des investissements.
                        for j in range(len(tft_division)):
                            insert_in_excel(fichier_division,tft_division[j],prefixe_feuille+" "+f"{code_division}",id_ligne[j],"I")

                        print(f"TFT prêt pour la division {code_division}")
            
           
                if controles_actifs and not production_divisions_specifiques:
                    for ctrl in les_ctrl.keys():
                        
                        tft_selon_controle_entreprise(serveur_name,user,password,bd_name,fichier_division,[les_ctrl.get(ctrl),ctrl])

                        print(f"les tableaux: tft sont prêtes pour {ctrl}")

                print("production des Tableaux de Flux de Trésorerie des Divisions Terminée")
            # Production des ratios
            
            if type_production=='ratio':
                for i in range(len(divisions)):
    
                    print(f'Production des ratios du {libelle_unite} {divisions[i]} en cours...')
                    if niveau_agregation=="groupe":
                        ratio_division_apartir_secteur(
                            serveur_name,
                            user,
                            password,
                            bd_name,
                            fichier_division,
                            dict_data[divisions[i]],
                            divisions[i],
                            prefixe_feuille=prefixe_feuille,
                        )
                    else:
                        ratio(serveur_name,user,password,bd_name,divisions[i],fichier_division,si_pour_division=True)
                    print(f'Production des ratios du {libelle_unite} {divisions[i]} terminee')
                    print(f'Les tableaux de ratio de {i+1} {libelle_unite}(s) sont produits')

                if controles_actifs and not production_divisions_specifiques:
                    for ctrl in les_ctrl.keys():
                        scripts=['lt_ent_ctrl1.sql','lt_ent_ctrl2.sql']
                        resultats_req=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts,replace=['type_controle_entreprise',ctrl])
                        # divsions selon les contrôles de gestion: privée, public et étranger
                        entreprises=[ligne[0] for ligne in resultats_req[0]] # les entreprises sous contrôle pubilc/privé/étranger 
                        secteurs=nettoyer_codes([ligne[0] for ligne in resultats_req[1]])
                        if not secteurs:
                            print(f"Aucun secteur valide pour {ctrl}; ratios non produits.")
                            continue
                        print(f'Production des ratios de la division {ctrl} en cours...')
                        ratio_division_apartir_secteur(serveur_name,user,password,bd_name,fichier_division,secteurs,les_ctrl.get(ctrl),cas_du_critere_controle_entreprise=entreprises)
                        print(f"Production des ratios pour {ctrl} terminée")

            if production_divisions_specifiques:
                conserver_uniquement_feuilles(fichier_division,prefixe_feuille,divisions)
            save_fichier(fichier_division,name_file)
            return True 

        except Exception as err:
            print(err)
            return False # une erreur s'est produite 




def production_details_secteur(serveur_name:str,user:str,password:str,bd_name:str,name_file:str,type_production:str,secteurs_selectionnes:list=None):
    
    
    fichier_secteur=ouvrir_fichier_excel(name_file)
    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name)
    if secteurs_selectionnes:
        secteurs_a_garder={str(code).strip().upper() for code in secteurs_selectionnes if str(code).strip()}
        les_secteurs_consideres=[code for code in les_secteurs_consideres if str(code).strip().upper() in secteurs_a_garder]
        if not les_secteurs_consideres:
            print("Aucun secteur selectionne ne correspond aux secteurs disponibles.")
            return False
    print(f"Secteurs retenus pour la production: {', '.join(les_secteurs_consideres)}")

    for code_secteur in les_secteurs_consideres:
        nombre_entreprise_pour_secteur_ou_division(serveur_name,user,password,bd_name,fichier_secteur,"ACTIVITE"+" "+f"{code_secteur}",[41,42,43,80,81,82],["E","F"],code_secteur)
    
    try:
        if type_production=='effectif':
            print("Production des tableaux effectifs et masse salriales en cours...")
            effectif_salaire_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
            print("Production des tableaux effectifs et masse salriales terminée ")
        if type_production=='bilan':
            print("Production des bilans en cours...")
            bilan_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
            print("Production des bilans terminée ")
        if type_production=='resultat': 
            print("Production des comptes de résultat en cours...") 
            resultat_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
            print("Production des comptes de résultat terminée") 
        if type_production=='tft':
            print("Production des Tableaux de Flux de Trésorerie (TFT) en cours...")    
            tft_secteur(serveur_name,user,password,bd_name,fichier_secteur,les_secteurs_consideres)
            print("Production des Tableaux de Flux de Trésorerie (TFT) Terminée") 

        if type_production=='ratio':
            for i in range(len(les_secteurs_consideres)):
                print(f'Production des ratios du secteur {les_secteurs_consideres[i]} en cours ...')
                ratio(serveur_name,user,password,bd_name,les_secteurs_consideres[i],fichier_secteur)
                print(f'fin de la production des ratios du secteur {les_secteurs_consideres[i]}')
                print(f'Les tableaux de ratio de {i+1} secteur(s) sont produits')
        if secteurs_selectionnes:
            conserver_uniquement_feuilles(fichier_secteur,"ACTIVITE",les_secteurs_consideres)
        save_fichier(fichier_secteur,name_file)
        return True     
        
    except Exception as err:
        print(err)
        return False # une erreur s'est produite 


#----------------------------------------------------------------------------Fin_de la déclaration des fonctions principales--------------------------------------------------------------------#
#----------------------------------------------------------------------------Fin_de la déclaration des fonctions principales--------------------------------------------------------------------#
#----------------------------------------------------------------------------Fin_de la déclaration des fonctions principales--------------------------------------------------------------------#
#----------------------------------------------------------------------------Fin_de la déclaration des fonctions principales--------------------------------------------------------------------#       
#----------------------------------------------------------------------------Fin_de la déclaration des fonctions principales--------------------------------------------------------------------#







# IV/ FONCTIONS ELEMENTAIRES

'''
Ces fonctions sont utiles pour les fonctions suivantes
'''

def nombre_entreprise(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,feuille:str,lignes:list,colonne:str):
    """
    Cette fonction permet d'insérer la répartition des entreprises selon le système comptable (Normal et SMT)  Centrale de bilan synthèse et analyse
    """
    scripts=['nbr_entr.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts)
    nombres=[ligne[1] for ligne in resultats[0]]
    nombres[0]=nombres[1]+nombres[2]
    for i in range(len(lignes)):
        insert_in_excel(fichier,nombres[i],feuille,lignes[i],colonne)


def nombre_entreprise_pour_secteur_ou_division(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,feuille:str,lignes:list,colonne:list,code:str,data:list=None):
    """
    Cette fonction permet d'insérer la répartition des entreprises selon le système comptable (Normal et SMT)  Centrele de bilan par secteur ou par division
    """
    if data:
        nombres=data
    else:
        scripts=['nbr_entr_grp.sql']
        resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts,replace=["code%",code+"%"])
        nombres=[ligne[1] for ligne in resultats[0]]
        nombres[0]=nombres[1]+nombres[2]

    # for i in range(len(nombres)):
     #   insert_in_excel(fichier,nombres[i],feuille,lignes[i],"E")
    # for i in range(3,len(lignes)):
     #   insert_in_excel(fichier,nombres[i-3],feuille,lignes[i],"E")




#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#


'''

Les fonctions suivantes servent à produire un ou plusieurs tableaux de la centrale de bilan le nom des fonctions vous indiquera 

'''
def classement_VA(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,code_secteur:str=None): # None veut dire par defaut pas de secteur est considéré 
   
    '''
    La fonction ci-dessous génère le classement des entreprises selon la valeur ajoutée en FCFA de la centrale de bilans
    code_secteur: le code du secteur que l'on considère pour faire le classement des entreprises de ce secteur selon la valeur ajoutée
    si le code_secteur n'est pas renseigné alors le programme considère qu'il s'agit du classement global (tous secteurs confondus).
    '''

    liste_scripts=['classement_va.sql'] # classement_va.sql est le nom du fichier script sql à lancer pour avoir les données nécessaires à la production du tableau 
    resultat_req=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_file_script=liste_scripts)[0] #lancement de la requête
    
    # Création des variables du tableau à partir des résultats obtenus.
    VA=[ligne[0] for ligne in resultat_req]
    SIGLE=[ligne[1] for ligne in resultat_req]
    NOM=[ligne[2] for ligne in resultat_req]
    rang_global=[ligne[3] for ligne in resultat_req]
    sect=[ligne[4] for ligne in resultat_req]
    sum_va_par_sect=[ligne[6] for ligne in resultat_req]
    rang_sect=[ligne[5] for ligne in resultat_req]
    pour_va=[calcul(value*10000,sum(VA)) for value in VA]
    pour_cum=list(np.array(pour_va).cumsum())
    part_sect=[calcul(VA[i],sum_va_par_sect[i]) for i in range(len(VA))] # cette part ='' si sum(va_du sect)=0
    for i in range(len(SIGLE)): 
        '''
        Ce code est fait pour remplacer certains SIGLE qui sont en entier par le Nom de l'entreprise.
        Si le SIGLE est par exemple 0 on le remplace par le nom de l'entreprise en question
        '''
        if not SIGLE[i] or SIGLE[i].isdigit(): # SIGLE absent (NULL dans DuckDB) : on prend aussi le nom
            SIGLE[i]=NOM[i]
        
    if code_secteur==None:
        VA=VA[:600] # On prend les 600 prémières entreprises. Si vous voulez plus changer 600 par le nouveau nombre
        SIGLE=SIGLE[:600]
        rang_global=rang_global[:600]
        sect=sect[:600]
        rang_sect=rang_sect[:600]
        pour_va=pour_va[:600]
        pour_cum=pour_cum[:600]
        part_sect=part_sect[:600]
        # Création du tableaux sous forme pandas dataframe
        data=pd.DataFrame({"c1":VA,"c2":SIGLE,"c3":rang_global,"c4":pour_va,"c5":pour_cum,"c6":sect,"c7":rang_sect,"c8":part_sect})
        
        # Arondir à 2 chiffres après la virgule
        liste1=["c4","c5","c8"]
        for variable in liste1:
            data[variable]=data[variable].apply(lambda x: round(x,2))
        
        # Sauvegarde du taleau dans le classeur excel nommé Centrale Bilans(Synthese et analyse)_mis_forme.xlsx

        variables=[data[col] for col in data.columns]
        index_ligne=[9 for i in range(data.shape[1])] # Nous sauvegardons les données à partir de la ligne 14 pour chaque variable du tableau.
        index_colonne=["A","B","C","D","E","F","G","H"] # Nous définissons les colonnes de chaque variable.
        for i in range(len(variables)):
            insert_in_excel(fichier,variables[i],"Classement",index_ligne[i],index_colonne[i])
        nombre_entreprise(serveur_name,user,password,bd_name,fichier,'classement',[4,5,6],"C")
        feuille=fichier.sheets["Classement"]
        feuille.range("9:9").api.Delete(DeleteShiftDirection.xlShiftUp) 
        print("Le tableau classement global est prêt!")





#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def effectif_salaire(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):
    
    '''
    Cette fonction produit le tableau des effectifs et masse salariale  de la centrale de bilans
    
    '''
    
    liste_req=['code_effectif_interne1.sql','code_effectif_interne2.sql','code_effectif_externe1.sql','code_effectif_externe2.sql']
    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_file_script=liste_req)

    secteurs=[ligne[0] for ligne in liste_resultats[1]]
    nombre_data=[ligne[1] for ligne in liste_resultats[1]]
    code_cat_interne=[ligne[0] for ligne in liste_resultats[0]]
    # L'effectif du personnel interne 
    M_nat=[ligne[2] for ligne in liste_resultats[0]]
    F_nat=[ligne[3] for ligne in liste_resultats[0]]
    F_uemoa=[ligne[4] for ligne in liste_resultats[0]]
    M_uemoa=[ligne[5] for ligne in liste_resultats[0]]
    F_hors_uemoa=[ligne[6] for ligne in liste_resultats[0]]
    M_hors_uemoa=[ligne[7] for ligne in liste_resultats[0]]
    total_eff_int=[ligne[8] for ligne in liste_resultats[0]]
    # Salaire du personnel interne 
    F_nat_sal=[ligne[9] for ligne in liste_resultats[0]]
    M_nat_sal=[ligne[10] for ligne in liste_resultats[0]]
    F_uemoa_sal=[ligne[11] for ligne in liste_resultats[0]]
    M_uemoa_sal=[ligne[12] for ligne in liste_resultats[0]]
    F_hors_uemoa_sal=[ligne[13] for ligne in liste_resultats[0]]
    M_hors_uemoa_sal=[ligne[14] for ligne in liste_resultats[0]]
    total_sal_int=[ligne[15] for ligne in liste_resultats[0]]
    
    
    global s
    s=[]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:list,id_ligne:list,code_cat:list,choix:str):
        '''
        id_lignes: Les lignes qui doivent contenir les données selon le format du tableau de 2018
        id_colonne : Les colonnes qui doivent contenir les données selon le format du tableau de 2018
        choix="interne" ou "externe" si l'on sintéresse aux personnels internes ou externes
        '''
        
        
        for j in range(len(liste_valeurs)):
            dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code_cat,valeurs=liste_valeurs[j],nombre_data_par_sect=nombre_data)
            if choix=="interne":
                YA=sum([get_value(v,"YA") for v in dict_data.values()]) # for v in dict_data.values() permet de parcourir les secteurs
                YB=sum([get_value(v,"YB") for v in dict_data.values()])
                YC=sum([get_value(v,"YC") for v in dict_data.values()])
                YD=sum([get_value(v,"YD") for v in dict_data.values()])
                YF=sum([get_value(v,"YF") for v in dict_data.values()])
                YG=sum([get_value(v,"YG") for v in dict_data.values()])
                YE=YA+YB+YC+YD
                if YF+YG==YE:
                    pass
                else:
                    YF=YF+(YE-(YF+YG))
                
                s.append(YE)
                variable=[YA,YB,YC,YD,YE,YF,YG]

            if choix=="externe":
                YH=sum([get_value(v,"YH") for v in dict_data.values()]) # for v in dict_data.values() permet de parcourir les secteurs
                YI=sum([get_value(v,"YI") for v in dict_data.values()])
                YJ=sum([get_value(v,"YJ") for v in dict_data.values()])
                YK=sum([get_value(v,"YK") for v in dict_data.values()])
                YM=sum([get_value(v,"YM") for v in dict_data.values()])
                YN=sum([get_value(v,"YN") for v in dict_data.values()])
                YL=YH+YI+YJ+YK
                if YM+YN==YL:
                    pass
                else:
                    YM=YM+(YL-(YM+YN))

                if liste_valeurs[j]==fact_F or liste_valeurs[j]==fact_M:
                    YO=" "
                else:
                    YO=s[j]+YL

                variable=[YH,YI,YJ,YK,YL,YM,YN,YO]   
            
            for i in range(len(id_ligne)):
                insert_in_excel(fichier,variable[i],feuille,id_ligne[i],id_colonne[j])
       
           
        print(f"Le tableau {feuille} est prêt!")
        
        
    # fin de la sous fonction 

    # personnel interne
    variables=[M_nat,F_nat,M_uemoa,F_uemoa,M_hors_uemoa,F_hors_uemoa,total_eff_int]
    id_ligne=[10,11,12,13,14,15,16]
    id_colonne=["C","D","E","F","G","H","I"]
    creation_tableau(fichier,variables,"EffectifSalaire",id_colonne,id_ligne,code_cat_interne,"interne")

    # saliare interne
    variables=[M_nat_sal,F_nat_sal,M_uemoa_sal,F_uemoa_sal,M_hors_uemoa_sal,F_hors_uemoa_sal,total_sal_int]
    id_ligne=[25,26,27,28,29,30,31]
    id_colonne=["C","D","E","F","G","H","I"]
    creation_tableau(fichier,variables,"EffectifSalaire",id_colonne,id_ligne,code_cat_interne,"interne")

    # L'effectif et facture du personnel externe 
    secteurs=[ligne[0] for ligne in liste_resultats[3]]
    nombre_data=[ligne[1] for ligne in liste_resultats[3]]
    code_cat_externe=[ligne[0] for ligne in liste_resultats[2]]
    M_nat_ext=[ligne[2] for ligne in liste_resultats[2]]
    F_nat_ext=[ligne[3] for ligne in liste_resultats[2]]
    F_uemoa_ext=[ligne[4] for ligne in liste_resultats[2]]
    M_uemoa_ext=[ligne[5] for ligne in liste_resultats[2]]
    F_hors_uemoa_ext=[ligne[6] for ligne in liste_resultats[2]]
    M_hors_uemoa_ext=[ligne[7] for ligne in liste_resultats[2]]
    total_eff_ext=[ligne[8] for ligne in liste_resultats[2]]
    fact_M=[ligne[10] for ligne in liste_resultats[2]]
    fact_F=[ligne[9] for ligne in liste_resultats[2]]

    # facture du personnel externe 
    variables=[M_nat_ext,F_nat_ext,M_uemoa_ext,F_uemoa_ext,M_hors_uemoa_ext,F_hors_uemoa_ext,total_eff_ext,fact_M,fact_F]
    id_ligne=[37,38,39,40,41,42,43,44]
    id_colonne=["C","D","E","F","G","H","I","J","K"]
    creation_tableau(fichier,variables,"EffectifSalaire",id_colonne,id_ligne,code_cat_externe,"externe")
    nombre_entreprise(serveur_name,user,password,bd_name,fichier,'EffectifSalaire',[2,3,4],'E')

    
    




#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def bilan(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):

    '''
    Cette fonction produit le Bilan  de la centrale de bilans
    '''

    # Lancement des requêtes
    liste_scripts=['code_bilan1.sql','code_bilan2.sql']
    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    #Organisons les résultats des requêtes sous format d'un Dataframe
    secteurs=[ligne[0] for ligne in liste_resultats[1]]
    nombre_data=[ligne[1] for ligne in liste_resultats[1]]
    code_bilan=[ligne[0] for ligne in liste_resultats[0]]
    NET=[ligne[2] for ligne in liste_resultats[0]]
    BRUT=[ligne[3] for ligne in liste_resultats[0]]
    type=[ligne[4] for ligne in liste_resultats[0]]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:list,id_ligne:list,choix:str):

        for j in range(len(liste_valeurs)):
            dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code_bilan,valeurs=liste_valeurs[j],nombre_data_par_sect=nombre_data)
            id_code_actif=[i for i in range(len(type))  if type[i]=="actif"]
            code_actif=[code_bilan[i] for i in id_code_actif]
            code_actif=list(set(code_actif)) # Les codes bilans (REF_LIG) où chaque element est pris une seule fois
            code_actif.sort() # Pour ordonner de manière alphabétique
            id_code_passif=[i for i in range(len(type))  if type[i]=="passif"]
            code_passif=[code_bilan[i] for i in id_code_passif]
            code_passif=list(set(code_passif)) # Les codes bilans (REF_LIG) où chaque element est pris une seule fois
            code_passif.sort() # Pour ordonner de manière alphabétique

            if choix=="actif":
                variable=[sum([get_value(v,var) for v in dict_data.values()]) for var in code_actif]

                variable[code_actif.index("AP")]=variable[code_actif.index("AP")]+variable[code_actif.index("GA")]
                variable[code_actif.index("BB")]=variable[code_actif.index("BB")]+variable[code_actif.index("GB")]
                variable[code_actif.index("BI")]=variable[code_actif.index("BI")]+variable[code_actif.index("GC")]
                variable[code_actif.index("BS")]=variable[code_actif.index("BS")]+variable[code_actif.index("GD")]+variable[code_actif.index("GF")]

                #formule comptable  

                variable[code_actif.index("AD")]=sum([variable[code_actif.index(ele)] for ele in ['AE','AF','AG','AH']])
                variable[code_actif.index("AI")]=sum([variable[code_actif.index(ele)] for ele in ['AJ','AK','AL','AM','AN']])
                variable[code_actif.index("AQ")]=sum([variable[code_actif.index(ele)] for ele in ['AR','AS']])
                variable[code_actif.index("AZ")]=sum([variable[code_actif.index(ele)] for ele in ['AI','AQ','AD','AP']])
                variable[code_actif.index("BG")]=sum([variable[code_actif.index(ele)] for ele in ['BH','BI','BJ']])
                variable[code_actif.index("BK")]=sum([variable[code_actif.index(ele)] for ele in ['BA','BB','BG']])
                variable[code_actif.index("BT")]=sum([variable[code_actif.index(ele)] for ele in ['BQ','BR','BS']])
                variable[code_actif.index("BZ")]=sum([variable[code_actif.index(ele)] for ele in ['AZ','BK','BT','BU']])
                variable=variable[:len(variable)-6]

            if choix=="passif":
                variable=[sum([get_value(v,element) for v in dict_data.values()]) for element in code_passif]

                variable[code_passif.index("CA")]=variable[code_passif.index("CA")]+variable[code_passif.index("HA")]
                variable[code_passif.index("CJ")]=variable[code_passif.index("CJ")]+variable[code_passif.index("HB")]
                variable[code_passif.index("DA")]=variable[code_passif.index("DA")]+variable[code_passif.index("HC")]
                variable[code_passif.index("DJ")]=variable[code_passif.index("DJ")]+variable[code_passif.index("HD")]

                #formule comptable  
                variable[code_passif.index("CP")]=sum([variable[code_passif.index(ele)] for ele in ['CA','CB','CD','CE','CF','CG','CH','CJ','CL','CM']])
                variable[code_passif.index("DD")]=sum([variable[code_passif.index(ele)] for ele in ['DA','DB','DC']])
                variable[code_passif.index("DF")]=sum([variable[code_passif.index(ele)] for ele in ['CP','DD']])
                variable[code_passif.index("DP")]=sum([variable[code_passif.index(ele)] for ele in ['DH','DI','DJ','DK','DM','DN']])
                variable[code_passif.index("DT")]=sum([variable[code_passif.index(ele)] for ele in ['DQ','DR']])
                variable[code_passif.index("DZ")]=sum([variable[code_passif.index(ele)] for ele in ['DV','DT','DP','DF']])
                variable=variable[:len(variable)-5]    

            for i in range(len(id_ligne)):
                insert_in_excel(fichier,variable[i],feuille,id_ligne[i],id_colonne[j])

        print(f"Le tableau {feuille} est prêt! ")

    
    # Sauvegarde du taleau dans le classeur excel nommé Centrale Bilans(Synthese et analyse)_mis_forme.xlsx


    # Actif
    liste_valeurs=[BRUT,NET]
    id_actif=[7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,34,35,36] # Les lignes qui doivent contenir les données (bilan actif) selon le format du tableau de 2018
    colonne=["C","D"] # Les colonnes qui doivent contenir les données selon le format du tableau de 2018
    creation_tableau(fichier,liste_valeurs,'Bilan',colonne,id_actif,"actif")

    # Passif
    id_passif=[7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,31,32,34,35,36]  # Les lignes qui doivent contenir les données (bilan passif) selon le format du tableau de 2018
    liste_valeurs=[NET]
    colonne=["H"] # AA est la colonne qui doit contenir les données (bilan passif) comme défini dans le classeur excel 
    creation_tableau(fichier,liste_valeurs,"Bilan",colonne,id_passif,choix="passif")
    nombre_entreprise(serveur_name,user,password,bd_name,fichier,'Bilan',[2,3,4],'D')
        
   






#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def resultat(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):

    '''
    Cette fonction permet de produire le tableau CompteResultat de la centrale de bilans
    '''
    # Lancement de la requête
    liste_scripts=['code_resultat1.sql','code_resultat2.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    #Création du dataframe
    secteurs=[ligne[0] for ligne in resultats[1]]
    nombre_data=[ligne[1] for ligne in resultats[1]]
    code=[ligne[0] for ligne in resultats[0]]
    montant=[ligne[2] for ligne in resultats[0]]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:str,id_ligne:int):
        dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code,valeurs=liste_valeurs,nombre_data_par_sect=nombre_data)
        code_unique=list(set(code))
        valeur=[sum([get_value(v,element) for v in dict_data.values()]) for element in code_unique]
           
        # Les calcul (noraml +smt) définits dans le cahier de charges de la centrale des bilans
    
        a=valeur[code_unique.index("KX")]-(valeur[code_unique.index("JA")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JD")]+valeur[code_unique.index("JF")]+valeur[code_unique.index("JC")]+valeur[code_unique.index("JE")])
        b=valeur[code_unique.index("KX")]-(valeur[code_unique.index("JA")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JD")]+valeur[code_unique.index("JF")]+valeur[code_unique.index("JE")])
        #c=valeur[code_unique.index("KX")]-(valeur[code_unique.index("JA")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JD")]+valeur[code_unique.index("JF")])
        d=valeur[code_unique.index("JE")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JF")]
        f=valeur[code_unique.index("KA")]+valeur[code_unique.index("KB")]
        e=f-valeur[code_unique.index("JA")]+valeur[code_unique.index("VA")]
                
        valeur[code_unique.index("TA")]=valeur[code_unique.index("TA")]+f
        valeur[code_unique.index("RA")]=valeur[code_unique.index("RA")]-valeur[code_unique.index("JA")]
        valeur[code_unique.index("RB")]=valeur[code_unique.index("RB")]+valeur[code_unique.index("VA")]
        valeur[code_unique.index("XA")]=valeur[code_unique.index("XA")]+e
        valeur[code_unique.index("RI")]=valeur[code_unique.index("RI")]-valeur[code_unique.index("JD")]
        valeur[code_unique.index("RJ")]=valeur[code_unique.index("RJ")]-d 
        valeur[code_unique.index("XC")]=valeur[code_unique.index("XC")]+b+valeur[code_unique.index("VA")]
        valeur[code_unique.index("RK")]=valeur[code_unique.index("RK")]-valeur[code_unique.index("JC")]
        valeur[code_unique.index("XD")]=valeur[code_unique.index("XD")]+a+valeur[code_unique.index("VA")]
        valeur[code_unique.index("RL")]=valeur[code_unique.index("RL")]+valeur[code_unique.index("VB")]-valeur[code_unique.index("VC")]-valeur[code_unique.index("JG")]
        valeur[code_unique.index("XB")]=valeur[code_unique.index("XB")]+f
        # cumul
        valeur[code_unique.index("XA")]=sum([valeur[code_unique.index(ele)] for ele in ['TA','RA','RB']])
        valeur[code_unique.index("XB")]=sum([valeur[code_unique.index(ele)] for ele in ['TA','TB','TC','TD']])
        valeur[code_unique.index("XC")]=sum([valeur[code_unique.index(ele)] for ele in ['XB','RA','RB','TE','TF','TG','TH','TI','RC','RD','RE','RF','RG','RH','RI','RJ']])
        valeur[code_unique.index("XD")]=sum([valeur[code_unique.index(ele)] for ele in ['XC','RK']])
        valeur[code_unique.index("XE")]=sum([valeur[code_unique.index(ele)] for ele in ['XD','TJ','RL']])
        valeur[code_unique.index("XF")]=sum([valeur[code_unique.index(ele)] for ele in ['TK','TL','TM','RM','RN']])
        valeur[code_unique.index("XG")]=sum([valeur[code_unique.index(ele)] for ele in ['XE','XF']])
        valeur[code_unique.index("XH")]=sum([valeur[code_unique.index(ele)] for ele in ['TN','TO','RO','RP']])
        valeur[code_unique.index("XI")]=sum([valeur[code_unique.index(ele)] for ele in ['XG','XH','RQ','RS']])

        code_ordonne=["TA","RA","RB","XA","TB","TC","TD","XB","TE","TF","TG","TH","TI","RC","RD","RE","RF","RG","RH",
        "RI","RJ","XC","RK","XD","TJ","RL","XE","TK","TL","TM","RM","RN","XF","XG","TN","TO","RO","RP","XH","RQ","RS","XI"]

        valeur_ord=[valeur[code_unique.index(code_ordonne[i])] for i in range(len(code_ordonne))] # Prendre les valeurs dans l'ordre des réf donné dans le fichier excel (tableaux de 2018)
        valeur_ord.insert(0," ")
        data=pd.DataFrame({"Exercice N":valeur_ord})
        insert_in_excel(fichier,data,feuille,id_ligne,id_colonne) # id_colonne est la colonne qui doit contenir les données comme défini dans le classeur excel et id_lignne est la ligne de dèbut pour chaque colonne
        print(f"Le tableau {feuille} est prêt dans le fichier!")

   
    creation_tableau(fichier,montant,"CompteResultat","F",5)
    nombre_entreprise(serveur_name,user,password,bd_name,fichier,'CompteResultat',[2,3,4],'D')
            



#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def tft(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):
    '''
    cette fonction a pour  but de produire le tableau des flux financiers  de la centrale de bilans
    '''

    liste_scripts=['code_tft1.sql','code_tft2.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)
    #Création du dataframe
    secteurs=[ligne[0] for ligne in resultats[1]]
    nombre_data=[ligne[1] for ligne in resultats[1]]
    valeurs=[ligne[2] for ligne in resultats[0]]
    code=[ligne[0] for ligne in resultats[0]]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:str,id_ligne:list):
        dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code,valeurs=liste_valeurs,nombre_data_par_sect=nombre_data)
        code_unique=list(set(code))
        
        valeur=[sum([get_value(v,element) for v in dict_data.values()]) for element in code_unique]
        # cumul
        valeur[code_unique.index("V")]=sum([valeur[code_unique.index(ele)] for ele in ['FB','FC','FD','FE']])
        valeur[code_unique.index("ZB")]=sum([valeur[code_unique.index(ele)] for ele in ['FA','FB','FC','FD','FE']])
        valeur[code_unique.index("ZC")]=sum([valeur[code_unique.index(ele)] for ele in ['FF','FG','FH','FI','FJ']])
        valeur[code_unique.index("ZD")]=sum([valeur[code_unique.index(ele)] for ele in ['FK','FL','FM','FN']])
        valeur[code_unique.index("ZE")]=sum([valeur[code_unique.index(ele)] for ele in ['FO','FP','FQ']])
        valeur[code_unique.index("ZF")]=sum([valeur[code_unique.index(ele)] for ele in ['ZD','ZE']])
        valeur[code_unique.index("ZG")]=sum([valeur[code_unique.index(ele)] for ele in ['ZB','ZC','ZF']])
        valeur[code_unique.index("ZH")]=sum([valeur[code_unique.index(ele)] for ele in ['ZG','ZA']])

        code_ordonne=["ZA","FA","FB","FC","FD","FE","V","ZB","FF","FG","FH","FI","FJ","ZC","FK","FL","FM","FN","ZD","FO","FP","FQ","ZE","ZF","ZG","ZH"]
        valeur_ord=[valeur[code_unique.index(code_ordonne[i])] for i in range(len(code_ordonne))] # Prendre les valeurs dans l'ordre des réf donné dans le fichier excel (tableaux de synthèse 2018)
        for j in range(len(valeur_ord)):
            insert_in_excel(fichier,valeur_ord[j],feuille,id_ligne[j],id_colonne)
        print(f"Le tableau {feuille} est prêt! dans le classeur!")
    
    # Sauvegarde du taleau dans le classeur excel
    
    id=[7,9,10,11,12,13,14,15,17,18,19,	20,21,22,24,25,26,27,28,30,31,32,33,34,35,36] # Les lignes qui doivent contenir les données (tft) selon le format du tableau de 2018
    creation_tableau(fichier,valeurs,'TFT',"E",id) # J est la colonne qui doit contenir les données comme défini dans le classeur excel
    nombre_entreprise(serveur_name,user,password,bd_name,fichier,'TFT',[2,3,4],"D")






    
#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def repartition_va_CaStockageProduit(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):
    '''
    Cette fonction a pour  but de produire la RepartitionVa  de la centrale de bilans (synthèse et analyse)
    '''

    # Lancement des requêtes
    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name,avec_libelle=True)
    #
    liste_scripts=['code_resultat1.sql','code_resultat2.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    secteur=[ligne[0] for ligne in resultats[1]] # Codes des secteurs activités
    valeurs=[ligne[2] for ligne in resultats[0]] # MNT_NET_EXO
    code_lig=[ligne[0] for ligne in resultats[0]] # REF_LIG

    # Cette liste contient le nombre de résultats de la première requête lié à chaque secteur dans l'ordre de la liste secteur ci-dessus
    nombre_data=[ligne[1] for ligne in resultats[1]]

    # Création d'un dictionnaire qui a pour clé un secteur d'activité et pour valeur un dictionnaire de la forme clé=REF_LIG et 'valeur'=MNT_NET_EXO associé à REF_LIG
    dict_data=dictionnaire_data(secteurs=secteur,code_variable=code_lig,valeurs=valeurs,nombre_data_par_sect=nombre_data)
    
    ## Création des variables pour le tableau de répartition de la valeur ajoutée 

    rub=sum([get_value(v,"TJ")+get_value(v,"TL")+get_value(v,"TM")+get_value(v,"TI")+get_value(v,"TN")+get_value(v,"TO")+get_value(v,"RO")+get_value(v,"RP") for v in dict_data.values()])
    va_total=sum([get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-((get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JE"))) for v in dict_data.values()])

    # REMUNERATION DU TRAVAIL
    Renumeration_travail=[get_value(v,"RK")-get_value(v,"JC") for v in dict_data.values()]
    part_Renumeration_travail=[calcul(v1=get_value(v,"RK")-get_value(v,"JC"),v2=get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JE")))
    for v in dict_data.values()]

    # REMUNERATION ETAT (BIC)
    Renumeration_etat=[get_value(v,"RS") for v in dict_data.values()]
    part_Renumeration_etat=[calcul(get_value(v,"RS"),get_value(v,"XC")) for v in dict_data.values()]
    
    # REMUNERATION DU CAPITAL
    Renumeration_capital=[get_value(v,"RM") for v in dict_data.values()]
    part_Renumeration_capital=[calcul(get_value(v,"RM"),get_value(v,"XC")) for v in dict_data.values()]

    # RECONSTITUTION DU CAPITAL
    Reconstitution_capital=[get_value(v,"RL")+get_value(v,"VB")-get_value(v,"JG")-get_value(v,"VC") for v in dict_data.values()]
    part_Reconstitution_capital=[calcul(get_value(v,"RL")+get_value(v,"VB")-get_value(v,"JG")-get_value(v,"VC"),get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JE"))) for v in dict_data.values()]

    # DIVERS
    divers=[get_value(v,"RO")+get_value(v,"RP")+get_value(v,"RQ")-get_value(v,"JE")-get_value(v,"JF") for v in dict_data.values()]
    part_divers=[calcul(get_value(v,"RO")+get_value(v,"RP")+get_value(v,"RQ")-get_value(v,"JE")-get_value(v,"JF"),get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JE")))
    for v in dict_data.values()]

    # RESULTATS NETS
    resultats_nets=[get_value(v,"XI")+get_value(v,"VA")+get_value(v,"VB")-get_value(v,"VC")-get_value(v,"JG")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JC")+get_value(v,"JE"))
    for v in dict_data.values()]
    part_resultats_nets=[calcul(v1=get_value(v,"XI")+get_value(v,"VA")+get_value(v,"VB")-get_value(v,"VC")-get_value(v,"JG")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JC")+get_value(v,"JF")+get_value(v,"JE")),v2=get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JE")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")))
    for v in dict_data.values()]

    # TOTAL VA
    total_va=[get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JE")+get_value(v,"JD")+get_value(v,"JF"))
    for v in dict_data.values()]
    part_total_va=[calcul(get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JE")+get_value(v,"JD")+get_value(v,"JF")),va_total) for v in dict_data.values()]

    #RESSOURCES HORS VA
    ressources_hors_va=[get_value(v,"TJ")+get_value(v,"TL")+get_value(v,"TM")+get_value(v,"TI")+get_value(v,"TN")+get_value(v,"TO")+get_value(v,"RO")+get_value(v,"RP")
    for v in dict_data.values()]
    part_ressources_hors_va=[calcul(get_value(v,"TJ")+get_value(v,"TL")+get_value(v,"TM")+get_value(v,"TI")+get_value(v,"TN")+get_value(v,"TO")+get_value(v,"RO")+get_value(v,"RP"),rub)
    for v in dict_data.values()]

    # Création des variables pour le tableau CaStockageProduit

    TE_TF_total=sum([get_value(v,"TE")+get_value(v,"TF") for v in dict_data.values()]) # on calcul le Stocke de chaque secteur et ensuite on fait la somme des Stockes
    CA_total=sum([get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB") for v in dict_data.values()]) # calcul le CA de chaque secteur et ensuite on fait la somme des CA

    # VENTES DES MARCHANDISES
    ventes_marchandises=[get_value(v,"TA")+get_value(v,"KA")+get_value(v,"KB") for v in dict_data.values()] # On parcours les secteurs d'acivités
    part_ventes_marchandises=[calcul(get_value(v,"TA")+get_value(v,"KA")+get_value(v,"KB"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB"))
    for v in dict_data.values()]
    # VENTE DE PRODUITS
    vente_produit=[get_value(v,"TB") for v in dict_data.values()]
    part_vente_produit=[calcul(get_value(v,"TB"),get_value(v,"XB")) for v in dict_data.values()]
    # TRVX ET SERVICE
    service=[get_value(v,"TC")+get_value(v,"TD") for v in dict_data.values()]
    part_service=[calcul(get_value(v,"TC")+get_value(v,"TD"),get_value(v,"XB")) for v in dict_data.values()]
    # TOTAL CHIFFRE D'AFFAIRE
    total_ca=[get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB") for v in dict_data.values()]
    part_total_ca=[calcul(get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB"),CA_total) for v in dict_data.values()]
    #PRODUIT STOCKE EN-COURS ET IMMOBILISE
    stocke=[get_value(v,"TE")+get_value(v,"TF") for v in dict_data.values()]
    part_stocke=[calcul(get_value(v,"TE")+get_value(v,"TF"),TE_TF_total) for v in dict_data.values()]

    # matching

    print("Début de la Production du tableau de Répartition de la Valeur Ajoutée (VA)")


    data=pd.DataFrame({"SECTEURS ACTIVITES":secteur,"REMUNERATION DU TRAVAIL":Renumeration_travail,"part_1":part_Renumeration_travail
    ,"REMUNERATION ETAT (BIC)":Renumeration_etat,"part_2":part_Renumeration_etat,"REMUNERATION capital":Renumeration_capital
    ,"part_3":part_Renumeration_capital,"RECONSTITUTION DU CAPITAL":Reconstitution_capital,"part_4":part_Reconstitution_capital
    ,"DIVERS":divers,"part_5":part_divers,"RESULTATS NETS":resultats_nets,"part_6":part_resultats_nets
    ,"TOTAL VA":total_va,"part_7":part_total_va,"RESSOURCES HORS VA":ressources_hors_va,"part_8":part_ressources_hors_va})

    for ele in les_secteurs_consideres:
        if ele not in secteur:
            vec=["N/A" for i in range(data.shape[1]-1)]
            vec.insert(0,ele)
            data.loc[data.shape[0]]=vec
        else:
            pass

    # Sauvegarde du taleau dans le classeur excel nommé Centrale Bilans(Synthese et analyse)_mis_forme.xlsx

    variables=[data[col] for col in data.columns]
    index_ligne=[9 for i in range(data.shape[1])]
    index_colonne=["A","B","C","D","E","F","G","H","I","J","K","L","M","N","O","P","Q"]

    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"RepartionVA",index_ligne[i],index_colonne[i])
    # Suppression entêtes
    feuille=fichier.sheets["RepartionVA"]
    feuille.range("9:9").api.Delete(DeleteShiftDirection.xlShiftUp)
    print("Le tableau RepartionVA est prêt dans le classeur!")
    
    print("Début de la Production du tableau de Répartition du Stock et des Produits")
    data=pd.DataFrame({"SECTEURS ACTIVITES":secteur,"VENTES DES MARCHANDISES":ventes_marchandises,"part_1":part_ventes_marchandises
    ,"VENTE DE PRODUITS":vente_produit,"part_2":part_vente_produit,"TRVX ET SERVICE":service
    ,"part_3":part_service,"TOTAL CHIFFRE D'AFFAIRE":total_ca,"part_4":part_total_ca
    ,"PRODUIT STOCKE EN-COURS ET IMMOBILISE":stocke,"part_5":part_stocke})

    for ele in les_secteurs_consideres:
        if ele not in secteur:
            vec=["N/A" for i in range(data.shape[1]-1)]
            vec.insert(0,ele)
            data.loc[data.shape[0]]=vec
        else:
            pass


    # Sauvegarde du taleau dans le classeur excel nommé Centrale Bilans(Synthese et analyse)_mis_forme.xlsx
    
    variables=[data[col] for col in data.columns]
    index_ligne=[8 for i in range(data.shape[1])]
    index_colonne=["A","B","C","D","E","F","G","H","I","J","K"]
    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"CaStockageProduit",index_ligne[i],index_colonne[i])
    
    # Suppression des entêtes 
    feuille=fichier.sheets["CaStockageProduit"]
    feuille.range("8:8").api.Delete(DeleteShiftDirection.xlShiftUp)
    print("Le tableau  CaStockageProduit est prêt!")



#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def StructureBilan(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):

    '''
    Cette fonction a pour  but de produire la StructureBilan  de la centrale de bilans (synthèse et analyse)
    '''
    # Lancement des requêtes
    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name,avec_libelle=True)

    liste_scripts=['code_bilan1.sql','code_bilan2.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    secteur=[ligne[0] for ligne in resultats[1]] # Codes des secteurs activités
    valeurs=[ligne[2] for ligne in resultats[0]] # MNT_NET_EXO
    code_lig=[ligne[0] for ligne in resultats[0]] # REF_LIG

    # Cette liste contient le nombre de résultats de la première requête lié à chaque secteur dans l'ordre de la liste secteur ci-dessus
    nombre_data=[ligne[1] for ligne in resultats[1]]

    # Création d'un dictionnaire qui a pour clé un secteur d'activité et pour valeur un dictionnaire de la forme clé=REF_LIG et 'valeur'=MNT_NET_EXO associé à REF_LIG
    dict_data=dictionnaire_data(secteurs=secteur,code_variable=code_lig,valeurs=valeurs,nombre_data_par_sect=nombre_data)

    # Création des variables 
    capitaux_stables_total=sum([get_value(v,"DF")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC") for v in dict_data.values()])
    actif_im_total=sum([get_value(v,"AZ")+get_value(v,"GA") for v in dict_data.values()])
    fond_roul_total=sum([get_value(v,"DF")-get_value(v,"AZ")+get_value(v,"HA")+(get_value(v,"HB")+get_value(v,"HC")-get_value(v,"GA")) for v in dict_data.values()])
    actif_cir_total=sum([get_value(v,"BK")+get_value(v,"GB")+get_value(v,"GC") for v in dict_data.values()])
    passif_cir_total=sum([get_value(v,"DP")+get_value(v,"HD") for v in dict_data.values()])
    treso_actif_total=sum([get_value(v,"BT")+get_value(v,"GD")+get_value(v,"GF") for v in dict_data.values()])
    treso_passif_total=sum([get_value(v,"DT") for v in dict_data.values()])
    autre_actif_total=sum([get_value(v,"BU") for v in dict_data.values()])
    autre_passif_total=sum([get_value(v,"DV") for v in dict_data.values()])
    besoin_fond_roul_total=sum([(get_value(v,"BK")+get_value(v,"BU")+get_value(v,"GB")+get_value(v,"GC"))-(get_value(v,"DP")+get_value(v,"DV")+get_value(v,"HD")) for v in dict_data.values()])

    # Actif immobilisé
    actif_im=[get_value(v,"AZ")+get_value(v,"GA") for v in dict_data.values()]
    part_actif_im=[calcul(get_value(v,"AZ")+get_value(v,"GA"),actif_im_total) for v in dict_data.values()]
    # Capitaux stables
    capitaux_stables=[get_value(v,"DF")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC") for v in dict_data.values()]
    part_capitaux_stables=[calcul(get_value(v,"DF")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC"),capitaux_stables_total) for v in dict_data.values()]
    # Fonds de roulement
    fond_roul=[get_value(v,"DF")-get_value(v,"AZ")+(get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC")-get_value(v,"GA")) for v in dict_data.values()]
    part_fond_roul=[calcul(get_value(v,"DF")-get_value(v,"AZ")+(get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC")-get_value(v,"GA")),fond_roul_total)
    for v in dict_data.values()]
    # Actif circulant
    actif_cir=[get_value(v,"BK")+get_value(v,"GB")+get_value(v,"GC") for v in dict_data.values()]
    part_actif_cir=[calcul(get_value(v,"BK")+get_value(v,"GB")+get_value(v,"GC"),actif_cir_total) for v in dict_data.values()]
    # passif circulant
    passif_cir=[get_value(v,"DP")+get_value(v,"HD") for v in dict_data.values()]
    part_passif_cir=[calcul(get_value(v,"DP")+get_value(v,"HD"),passif_cir_total) for v in dict_data.values()]
    # Trésorerie actif
    treso_actif=[get_value(v,"BT")+get_value(v,"GD")+get_value(v,"GF") for v in dict_data.values()]
    part_treso_actif=[calcul(get_value(v,"BT")+get_value(v,"GD")+get_value(v,"GF"),treso_actif_total) for v in dict_data.values()]
    # Trésorerie passif
    treso_passif=[get_value(v,"DT") for v in dict_data.values()]
    part_treso_passif=[calcul(get_value(v,"DT"),treso_passif_total) for v in dict_data.values()]
    # Autre actif
    autre_actif=[get_value(v,"BU") for v in dict_data.values()]
    part_autre_actif=[calcul(get_value(v,"BU"),autre_actif_total) for v in dict_data.values()]
    # Autre passif
    autre_passif=[get_value(v,"DV") for v in dict_data.values()]
    part_autre_passif=[calcul(get_value(v,"DV"),autre_passif_total) for v in dict_data.values()]
    # Besoin de fond de roulement
    besoin_fond_roul=[(get_value(v,"BK")+get_value(v,"BU")+get_value(v,"GB")+get_value(v,"GC"))-(get_value(v,"DP")+get_value(v,"DV")+get_value(v,"HD")) for v in dict_data.values()]
    part_besoin_fond_roul=[calcul((get_value(v,"BK")+get_value(v,"BU")+get_value(v,"GB")+get_value(v,"GC"))-(get_value(v,"DP")+get_value(v,"DV")+get_value(v,"HD")),besoin_fond_roul_total)
    for v in dict_data.values()]

    

    data=pd.DataFrame({"c0":secteur,"c1":actif_im,"c2":part_actif_im,"c3":capitaux_stables,"c4":part_capitaux_stables,"c5":fond_roul,"c6":part_fond_roul
    ,"c7":actif_cir,"c8":part_actif_cir,"c9":passif_cir,"c10":part_passif_cir,"c11":treso_actif,"c12":part_treso_actif
    ,"c13":treso_passif,"c14":part_treso_passif,"c15":autre_actif,"c16":part_autre_actif,"c17":autre_passif
    ,"c18":part_autre_passif,"c19":besoin_fond_roul,"c20":part_besoin_fond_roul})

    for ele in les_secteurs_consideres:
        if ele not in secteur:
            vec=["N/A" for i in range(data.shape[1]-1)]
            vec.insert(0,ele)
            data.loc[data.shape[0]]=vec
        else:
            pass


    # Sauvegarde du taleau dans le classeur excel nommé Centrale Bilans(Synthese et analyse)_mis_forme.xlsx

    variables=[data[col] for col in data.columns]
    index_ligne=[7 for i in range(data.shape[1])]
    index_colonne=["A","B","C","D","F","G","H","I","J","K","L","M","N","O","P","Q","R","S","T","U","V"]
    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"StructureBilan",index_ligne[i],index_colonne[i])

    # Suppression des entêtes 
    feuille=fichier.sheets["StructureBilan"]
    feuille.range("7:7").api.Delete(DeleteShiftDirection.xlShiftUp)
    print("Le tableau StructureBilan est prêt!")



#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#


def ControleFinancier(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):
    '''
    Cette fonction produit les tableaux des Controles Financiers de la centrale de bilans (synthèse et analyse)
    '''

    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name,avec_libelle=True)

    liste_scripts=["code_controlefinance1.sql","code_controlefinance2.sql"]

    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    secteur=[ligne[0] for ligne in resultats[1]] # Codes des secteurs activités
    valeurs=[ligne[2] for ligne in resultats[0]] # MNT_NET_EXO capital
    code_pays=[ligne[0] for ligne in resultats[0]] # COD_PAYS pour les capitaux

    # Cette liste contient le nombre de résultats de la première requête lié à chaque secteur dans l'ordre de la liste secteur ci-dessus
    nombre_data=[ligne[1] for ligne in resultats[1]]

    # Création d'un dictionnaire qui a pour clé un secteur d'activité et pour valeur un dictionnaire de la forme clé=REF_LIG et 'valeur'=MNT_NET_EXO associé à REF_LIG

    dict_data=dictionnaire_data(secteurs=secteur,code_variable=code_pays,valeurs=valeurs,nombre_data_par_sect=nombre_data)
    
    capital=aggregation_bilan(serveur_name,user,password,bd_name,["CA","HA"],total=True,par_sect=True,secteurs_obtenus=secteur)
    capital_par_sect,capital_total=capital[0],capital[1]

    # CAPITAL
    part_capital_sect=[calcul(valeur,capital_total) for valeur in capital_par_sect]
    
    '''
    Les calculs sont faits avec les codes pays répertoriés de 2018. Si un code_pays s'ajoute, il faut ajouter get_value(v,"code_pays") à l'endroit adéquat 
    '''
    # Cote d'Ivoire (public+privé)
    tot_cap_action=pd.DataFrame(dict_data).sum().sum()
    capitaux_CI=[get_value(v,"00")+get_value(v,"03") for v in dict_data.values()]
    part_capitaux_CI=[calcul(get_value(v,"00")+get_value(v,"03"),tot_cap_action) for v in dict_data.values()]
        # PAYS DE L'UEMOA (sauf CI)
    capitaux_UEMOA=[get_value(v,"01")+get_value(v,"02")+get_value(v,"04")+get_value(v,"05")+get_value(v,"06")+get_value(v,"07")+get_value(v,"08") for v in dict_data.values()]
    part_capitaux_UEMOA=[calcul(get_value(v,"01")+get_value(v,"02")+get_value(v,"04")+get_value(v,"05")+get_value(v,"06")+get_value(v,"07")+get_value(v,"08"),tot_cap_action) for v in dict_data.values()]
        # AUTRES PAYS DE LA REGION (CEDEAO-UEMOA) = Guinée Conakry (16)
    capitaux_autre_region=[get_value(v,"16") for v in dict_data.values()]
    part_capitaux_autre_region=[calcul(get_value(v,"16"),tot_cap_action) for v in dict_data.values()]
        # AUTRES PAYS DE L AFRIQUE (21+ Afrique du sud (20)+CEMAC+Comores(15))
    capitaux_autre_afrique=[get_value(v,"09")+get_value(v,"10")+get_value(v,"11")+get_value(v,"12")+get_value(v,"13")+get_value(v,"14")+get_value(v,"15")+get_value(v,"20")+get_value(v,"21") for v in dict_data.values()]
    part_capitaux_autre_afrique=[calcul(get_value(v,"09")+get_value(v,"10")+get_value(v,"11")+get_value(v,"12")+get_value(v,"13")+get_value(v,"14")+get_value(v,"15")+get_value(v,"20")+get_value(v,"21"),tot_cap_action) for v in dict_data.values()]
        # Suisse (22)
    capitaux_suisse=[get_value(v,"22") for v in dict_data.values()]
    part_capitaux_suisse=[calcul(get_value(v,"22"),tot_cap_action) for v in dict_data.values()]
        # France (23)
    capitaux_france=[get_value(v,'23') for v in dict_data.values()]
    part_capitaux_france=[calcul(get_value(v,'23'),tot_cap_action) for v in dict_data.values()]
        # Italie (24)
    capitaux_italie=[get_value(v,"24") for v in dict_data.values()]
    part_capitaux_italie=[calcul(get_value(v,"24"),tot_cap_action) for v in dict_data.values()]
        # Allemagne (25)
    capitaux_allemagne=[get_value(v,"25") for v in dict_data.values()]
    part_capitaux_allemagne=[calcul(get_value(v,"25"),tot_cap_action) for v in dict_data.values()]
        # Grande-Bretagne (26)
    capitaux_GB=[get_value(v,"26") for v in dict_data.values()]
    part_capitaux_GB=[calcul(get_value(v,"26"),tot_cap_action) for v in dict_data.values()]
        # BENELUXE (27)
    capitaux_beneluxe=[get_value(v,"27") for v in dict_data.values()]
    part_capitaux_beneluxe=[calcul(get_value(v,"27"),tot_cap_action) for v in dict_data.values()]
        # AUTRES PAYS de l'UE (39)
    capitaux_autre_ue=[get_value(v,"39") for v in dict_data.values()]
    part_capitaux_autre_ue=[calcul(get_value(v,"39"),tot_cap_action) for v in dict_data.values()]
        # U.S.A (40)
    capitaux_usa=[get_value(v,"40") for v in dict_data.values()]
    part_capitaux_usa=[calcul(get_value(v,"40"),tot_cap_action) for v in dict_data.values()]
        # CANADA (41)
    capitaux_canada=[get_value(v,"41") for v in dict_data.values()]
    part_capitaux_canada=[calcul(get_value(v,"41"),tot_cap_action) for v in dict_data.values()]
        # AUTRES PAYS AMERICAINS (Brazil (43)+ 49)
    capitaux_autre_americ=[get_value(v,"43")+get_value(v,"49") for v in dict_data.values()]
    part_capitaux_autre_americ=[calcul(get_value(v,"43")+get_value(v,"49"),tot_cap_action) for v in dict_data.values()]
        # JAPON (51)
    capitaux_japon=[get_value(v,"51") for v in dict_data.values()]
    part_capitaux_japon=[calcul(get_value(v,"51"),tot_cap_action) for v in dict_data.values()]
        # CHINE (50)
    capitaux_chine=[get_value(v,"50") for v in dict_data.values()]
    part_capitaux_chine=[calcul(get_value(v,"50"),tot_cap_action) for v in dict_data.values()]
        # LIBAN-SYRIE (53)
    capitaux_liban=[get_value(v,"53") for v in dict_data.values()]
    part_capitaux_liban=[calcul(get_value(v,"53"),tot_cap_action) for v in dict_data.values()]
        # ISRAEL (54)
    capitaux_israel=[get_value(v,"54") for v in dict_data.values()]
    part_capitaux_israel=[calcul(get_value(v,"54"),tot_cap_action) for v in dict_data.values()]
        # INDE-SINGAPOUR (Singapour (55)+Inde(52))
    capitaux_inde=[get_value(v,"55")+get_value(v,"52") for v in dict_data.values()]
    part_capitaux_inde=[calcul(get_value(v,"55")+get_value(v,"52"),tot_cap_action) for v in dict_data.values()]
        # AUTRES PAYS ASIATIQUES (59)
    capitaux_autre_asie=[get_value(v,"59") for v in dict_data.values()]
    part_capitaux_autre_asie=[calcul(get_value(v,"59"),tot_cap_action) for v in dict_data.values()]


    data1=pd.DataFrame({"c0":secteur,"c1":capital_par_sect,"c2":part_capital_sect,"c3":capitaux_CI,"c4":part_capitaux_CI,
    "c5":capitaux_UEMOA,"c6":part_capitaux_UEMOA,"c7":capitaux_autre_region,"c8":part_capitaux_autre_region
    ,"c9":capitaux_autre_afrique,"c10":part_capitaux_autre_afrique})


    data2=pd.DataFrame({"c0":secteur,"c1":capitaux_suisse,"c2":part_capitaux_suisse,"c3":capitaux_france,"c4":part_capitaux_france,
    "c5":capitaux_italie,"c6":part_capitaux_italie,"c7":capitaux_allemagne,"c8":part_capitaux_allemagne
    ,"c9":capitaux_GB,"c10":part_capitaux_GB,"c11":capitaux_beneluxe,"c12":part_capitaux_beneluxe,"c13":capitaux_autre_ue,"c14":part_capitaux_autre_ue})

    data3=pd.DataFrame({"c0":secteur,"c1":capitaux_usa,"c2":part_capitaux_usa,"c3":capitaux_canada,"c4":part_capitaux_canada,
    "c5":capitaux_autre_americ,"c6":part_capitaux_autre_americ})

    data4=pd.DataFrame({"c0":secteur,"c1":capitaux_japon,"c2":part_capitaux_japon,"c3":capitaux_chine,"c4":part_capitaux_chine,
    "c5":capitaux_liban,"c6":part_capitaux_liban,"c7":capitaux_israel,"c8":part_capitaux_israel
    ,"c9":capitaux_inde,"c10":part_capitaux_inde,"c11":capitaux_autre_asie,"c12":part_capitaux_autre_asie})

    for data in [data1,data2,data3,data4]:
        for ele in les_secteurs_consideres:
            if ele not in secteur:
                vec=["N/A" for i in range(data.shape[1]-1)]
                vec.insert(0,ele)
                data.loc[data.shape[0]]=vec
            else:
                pass


    # Sauvegarde du taleau dans le classeur excel nommé Centrale Bilans(Synthese et analyse)_mis_forme.xlsx

    variables=[data1[col] for col in data1.columns]
    index_ligne=[8 for i in range(data1.shape[1])]
    index_colonne=["A","B","C","D","E","F","G","H","I","J","K"]
    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"ControleFinancierAfrik",index_ligne[i],index_colonne[i])

    print("Le tableau ControleFinancierAfrik est prêt!")



    variables=[data2[col] for col in data2.columns]
    index_ligne=[ 8 for i in range(data2.shape[1])]
    index_colonne=["A","B","C","D","E","F","G","H","I","J","K","L","M","N","O"]
    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"ControleFinancierUe",index_ligne[i],index_colonne[i])

    print("Le tableau ControleFinancierUe est prêt!")

    variables=[data3[col] for col in data3.columns]
    index_ligne=[8 for i in range(data3.shape[1])]
    index_colonne=["A","B","C","D","E","F","G"]
    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"ControleFinancierAmerik",index_ligne[i],index_colonne[i])

    print("Le tableau ControleFinancierAmerik est prêt!")

    variables=[data4[col] for col in data4.columns]
    index_ligne=[6 for i in range(data4.shape[1])]
    index_colonne=["A","B","C","D","E","F","G","H","I","J","K","L","M"]
    for i in range(len(variables)):
        insert_in_excel(fichier,variables[i],"ControleFinancierAsie",index_ligne[i],index_colonne[i])

    feuille=fichier.sheets["ControleFinancierAsie"]
    feuille.range("6:6").api.Delete(DeleteShiftDirection.xlShiftUp)

    print("Le tableau ControleFinancierAsie est prêt!")
    # Suppression des entêtes 
    for nom_feuille in ["ControleFinancierUe","ControleFinancierAmerik","ControleFinancierAfrik"]:
        feuille=fichier.sheets[nom_feuille]
        feuille.range("8:8").api.Delete(DeleteShiftDirection.xlShiftUp)



#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def effectif_salaire_par_origine(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):
    
    '''
    Cette fonction produit les tableaux des effectifs et salaires selon les origines (Nationaux,UEMOA,HORS UEMOA) de la centrale de bilans (synthèse et analyse)
    
    '''
    # Lancement des requêtes
    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name,avec_libelle=True)

    scripts=["code_effectif_interne1.sql","code_effectif_interne2.sql"]
    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts)

    secteurs=[ligne[0] for ligne in liste_resultats[1]] # Codes des secteurs activités
    code_cat=[ligne[0] for ligne in liste_resultats[0]] # Codes des catégories proffesionnelles
    # Cette liste contient le nombre de résultats de la première requête lié à chaque secteur dans l'ordre de la liste secteur ci-dessus
    nombre_data=[ligne[1] for ligne in liste_resultats[1]]

    # On sauvegarde les différentes variables dans des listes
    eff_nat=[ligne[2]+ligne[3] for ligne in liste_resultats[0]] 
    eff_uemoa=[ligne[4]+ligne[5] for ligne in liste_resultats[0]] 
    eff_hors_uemoa=[ligne[6]+ligne[7] for ligne in liste_resultats[0]]
    sal_nat=[ligne[9]+ligne[10] for ligne in liste_resultats[0]]
    sal_uemoa=[ligne[11]+ligne[12] for ligne in liste_resultats[0]]
    sal_hors_uemoa=[ligne[13]+ligne[14] for ligne in liste_resultats[0]]

    def creation_tableau(valeurs:list,feuille:str,index_debut:int):

        dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code_cat,valeurs=valeurs,nombre_data_par_sect=nombre_data)
        
        YA=[get_value(v,"YA") for v in dict_data.values()] # cahque v est un dictionnaire associé à un secteur qui contient les données sur les variables (YA,...)  
        YB=[get_value(v,"YB") for v in dict_data.values()]
        YC=[get_value(v,"YC") for v in dict_data.values()]
        YD=[get_value(v,"YD") for v in dict_data.values()]
        YE=[sum([get_value(v,ele) for ele in ["YA","YB","YC","YD"]]) for v in dict_data.values()]
        YF=[get_value(v,"YF") for v in dict_data.values()]
        YG=[get_value(v,"YG") for v in dict_data.values()]

        

        data=pd.DataFrame({"c0":secteurs,"c1":YA,"c2":YB,"c3":YC,"c4":YD,"c5":YE,"c6":YF,"c7":YG})

        for ele in les_secteurs_consideres:
            if ele not in secteurs:
                vec=["N/A" for i in range(data.shape[1]-1)]
                vec.insert(0,ele)
                data.loc[data.shape[0]]=vec
            else:
                pass


        variables=[data[col] for col in data.columns]
        index_ligne=[index_debut for i in range(data.shape[1])]
        index_colonne=["A","B","C","D","E","F","G","H"] # Les colonnes qui doivent contenir les données (selon le format du fichier excel synthèse et analyse de 2018)
        for i in range(len(variables)):
            insert_in_excel(fichier,variables[i],feuille,index_ligne[i],index_colonne[i])

        feuille=fichier.sheets[feuille]
        feuille.range(f"{index_debut}:{index_debut}").api.Delete(DeleteShiftDirection.xlShiftUp)
        print(f"Le tableau {feuille} est prêt!")

        # Appliquons la fonction à chaque variable

    creation_tableau(eff_nat,"EffectifIvoirien",6) # 9 signifie qu'on insère les données à partir de la 9 ième ligne de la feuille excel (selon le format du fichier excel synthèse et analyse de 2018)
    creation_tableau(eff_uemoa,"EffectifRegion",5)
    creation_tableau(eff_hors_uemoa,"EffectifHorsRegion",8)
    creation_tableau(sal_nat,"SalaireIvoirien",5)
    creation_tableau(sal_uemoa,"SalaireRegion",5)
    creation_tableau(sal_hors_uemoa,"SalaireHorsRegion",5)



#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#   


def RepartitionEffectif(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):
    scripts=["code_repartition_effectif1.sql","code_repartition_effectif2.sql"]
    '''
    Cette fonction produit le tableaux : RepartitionEffectif de la centrale de bilans (synthèse et analyse)
    Le premier script permet de donner l'effectif de chaque entreprise pour chaque secteur d'activité 
    Le deuxième permet d'avoir pour chaque secteur le nombre d'entreprises sur lesquels on a les effectifs
    '''
    # Lancement des scripts
    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name,avec_libelle=True)

    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts)

    # Variables
    secteurs=[ligne[0] for ligne in liste_resultats[1]]
    nombre_ent_sect=[ligne[1] for ligne in liste_resultats[1]]
    effectifs=[ligne[2] for ligne in liste_resultats[0]]
    # Mise en forme de dictionnaire {"secteur":liste des effectifs des entreprises du secteur}
    dict_data={}
    position=0
    for i in range(len(secteurs)):
        id_debut=position
        id_fin=position+nombre_ent_sect[i]
        position=id_fin
        dict_data[secteurs[i]]=effectifs[id_debut:id_fin]
    
    
    def creation_tableau(liste_borne:list,feuille:str,colonnes:list,id_ligne:int): # colonnes : les colonnes de la feuille excel qui doivent contenir les resultats 

        
        for i in range(1,len(liste_borne)+1):
            variable=[] # La liste qui va contenir la moyenne des effectifs qui sont dans l'interval ]borne_inf,borne_sup]  pour chaque secteur 
            nombre=[] # La liste qui va contenir le nombre d'entreprises qui ont un effectif dans l'interval ]borne_inf,borne_sup] pour chaque secteur
            id_colonne=colonnes[i-1]
            if i==len(liste_borne):
                borne_inf=liste_borne[i-1]
                for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                    l=[data for data in v if data>borne_inf]
                    if l==[]:
                        data_moy=" "
                        nombre_ent=0
                    else:
                        data_moy=mean(l)
                        nombre_ent=len(l) # Le nombre d'entreprises qui ont un CA ou RN dans l'interval ]borne_inf,borne_sup]
                    variable.append(data_moy)
                    nombre.append(nombre_ent)
            else:
                borne_inf=liste_borne[i-1]
                borne_sup=liste_borne[i]
                
                for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                    if borne_inf:
                        l=[data for data in v if data>borne_inf and data<=borne_sup]
                        if l==[]:
                            data_moy=" "
                            nombre_ent=0
                        else:
                            data_moy=mean(l)
                            nombre_ent=len(l)
                    else:# si borne_inf=0

                        l=[data for data in v if data>=borne_inf and data<=borne_sup]
                        if l==[]:
                            data_moy=" "
                            nombre_ent=0
                        else:
                            data_moy=mean(l)
                            nombre_ent=len(l)
                    variable.append(data_moy)
                    nombre.append(nombre_ent)
                    
            

                # sauvegarde dans excel

            d1=pd.DataFrame({"c1":variable})
            d2=pd.DataFrame({"c2":nombre})
            for data in [d1,d2]:
                for ele in les_secteurs_consideres:
                    if ele not in secteurs:
                        vec=["N/A" for i in range(data.shape[1])]
                        data.loc[data.shape[0]]=vec
                    else:
                        pass
            variables=[d1,d2]
            index_ligne=[id_ligne for i in range(len(variables))]
            for i in range(len(variables)):
                insert_in_excel(fichier,variables[i],feuille,index_ligne[i],id_colonne[i])
        print(f"Le tableau {feuille} est prêt!")
        feuille=fichier.sheets[feuille]
        feuille.range(f"{id_ligne}:{id_ligne}").api.Delete(DeleteShiftDirection.xlShiftUp)
    
    # suite : Sauvegarde dans excel 
    
    d=pd.DataFrame({"c":secteurs})
    for ele in les_secteurs_consideres:
            if ele not in secteurs:
                d.loc[d.shape[0]]=[ele]
            else:
                pass
    
    insert_in_excel(fichier,d,"RepartitionEffectif",6,"A")
    liste_borne=[0,10,25,50,100,250,500,1000]
    colonnes=[["B","C"],["D","E"],["F","G"],["H","I"],["J","K"],["L","M"],["N","O"],["P","Q"]]
    creation_tableau(liste_borne,"RepartitionEffectif",colonnes,6)



#----------------------------------------------------------------------------Fin_fonction--------------------------------------------------------------------#

def Chiffre_affaire_resultat_net_repartition(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book):

    '''
    Cette fonction produit les tableaux : RepartitionCa et RepartitionResultat de la centrale de bilans (synthèse et analyse)
    '''

    scripts=["code_repartition_CA_ResuNet1.sql"]
    # Lancement des scripts
    les_secteurs_consideres=secteurs_depuis_duckdb(serveur_name,bd_name,avec_libelle=True)

    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts)

    # Le type explicite de chaque ligne évite de confondre CA et RN quand
    # l'un des deux est absent pour une entreprise ou une activité.
    dict_data={}
    for indicateur, secteur, entreprise, montant in liste_resultats[0]:
        cle={"resu_net_id": "RN", "XB+KA+KB": "CA"}.get(indicateur)
        if cle is None:
            continue
        valeurs_secteur=dict_data.setdefault(secteur, {"RN": [], "CA": []})
        if montant is not None:
            valeurs_secteur[cle].append(montant)
    secteurs=list(dict_data)
    
    def creation_tableau(cle:str,liste_borne:list,feuille:str,colonnes:list,id_ligne:int): # cle="RN" ou "CA"  et colonnes : les colonnes de la feuille excel qui doivent contenir les resultats 
        
        if cle=="CA":
            for i in range(1,len(liste_borne)+1):
                variable=[] # La liste qui va contenir la moyenne des CA ou RN  qui sont dans l'interval ]borne_inf,borne_sup]  pour chaque secteur 
                nombre=[] # La liste qui va contenir le nombre d'entreprises qui ont un CA ou RN  dans l'interval ]borne_inf,borne_sup] pour chaque secteur
                id_colonne=colonnes[i-1]
                if i==len(liste_borne):
                    borne_inf=liste_borne[i-1]

                    for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                        liste_data=get_value(v,cle)
                        l=[data for data in liste_data if data>borne_inf]
                        if l==[]:
                            data_moy=" "
                            nombre_ent=0
                        else:
                            data_moy=mean(l)
                            nombre_ent=len(l) # Le nombre d'entreprises qui ont un CA ou RN dans l'interval ]borne_inf,borne_sup]
                        variable.append(data_moy)
                        nombre.append(nombre_ent)
                else:
                    borne_inf=liste_borne[i-1]
                    borne_sup=liste_borne[i]
                
                    for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                        liste_data=get_value(v,cle)
                        if borne_inf:
                            l=[data for data in liste_data if data>borne_inf and data<=borne_sup]
                            if l==[]:
                                data_moy=" "
                                nombre_ent=0
                            else:
                                data_moy=mean(l)
                                nombre_ent=len(l)
                        else:# si borne_inf=0
                            l=[data for data in liste_data if data>=borne_inf and data<=borne_sup]
                            if l==[]:
                                data_moy=" "
                                nombre_ent=0
                            else:
                                data_moy=mean(l)
                                nombre_ent=len(l)
                        variable.append(data_moy)
                        nombre.append(nombre_ent)

                # sauvegarde dans excel
                d1=pd.DataFrame({"c1":variable})
                d2=pd.DataFrame({"c2":nombre})
                for data in [d1,d2]:
                    for ele in les_secteurs_consideres:
                        if ele not in secteurs:
                            vec=["N/A" for i in range(data.shape[1])]
                            data.loc[data.shape[0]]=vec
                        else:
                            pass

                variables=[d1,d2]
                index_ligne=[id_ligne for i in range(len(variables))]
                for i in range(len(variables)):
                    insert_in_excel(fichier,variables[i],feuille,index_ligne[i],id_colonne[i])
                           

        if cle=="RN":

            for i in range(0,len(liste_borne)+1):
                variable=[] # La liste qui va contenir la moyenne des CA ou RN  qui sont dans l'interval ]borne_inf,borne_sup]  pour chaque secteur 
                nombre=[] # La liste qui va contenir le nombre d'entreprises qui ont un CA ou RN  dans l'interval ]borne_inf,borne_sup] pour chaque secteur
                id_colonne=colonnes[i]
                if i==0:
                    borne_sup=liste_borne[i]
                    
                    for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                        liste_data=get_value(v,cle)
                        l=[data for data in liste_data if data<=borne_sup]
                        if l==[]:
                                data_moy=" "
                                nombre_ent=0
                        else:
                            data_moy=mean(l)
                            nombre_ent=len(l)
                        variable.append(data_moy)
                        nombre.append(nombre_ent)

                elif i==len(liste_borne):
                    borne_inf=liste_borne[i-1]
                    
                    for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                        liste_data=get_value(v,cle)
                        l=[data for data in liste_data if data>borne_inf]
                        if l==[]:
                                data_moy=" "
                                nombre_ent=0
                        else:
                            data_moy=mean(l)
                            nombre_ent=len(l)
                        variable.append(data_moy)
                        nombre.append(nombre_ent)
                else:
                    borne_inf=liste_borne[i-1]
                    borne_sup=liste_borne[i]
    
                    for v in dict_data.values(): # parcours les données obtenues pour chaque secteur d'activité
                        liste_data=get_value(v,cle)
                        l=[data for data in liste_data if data>borne_inf and data<=borne_sup]
                        if l==[]:
                                data_moy=" "
                                nombre_ent=0
                        else:
                            data_moy=mean(l)
                            nombre_ent=len(l)
                        variable.append(data_moy)
                        nombre.append(nombre_ent)

                # sauvegarde dans excel
                d1=pd.DataFrame({"c1":variable})
                d2=pd.DataFrame({"c2":nombre})
                for data in [d1,d2]:
                    for ele in les_secteurs_consideres:
                        if ele not in secteurs:
                            vec=["N/A" for i in range(data.shape[1])]
                            data.loc[data.shape[0]]=vec
                        else:
                            pass
                
                variables=[d1,d2]
                index_ligne=[id_ligne for i in range(len(variables))]
                for i in range(len(variables)):
                    insert_in_excel(fichier,variables[i],feuille,index_ligne[i],id_colonne[i])

        
        
        feuille=fichier.sheets[feuille]
        feuille.range(f"{id_ligne}:{id_ligne}").api.Delete(DeleteShiftDirection.xlShiftUp)
        print(f"Le tableau {feuille} est prêt!")

    d=pd.DataFrame({"c":secteurs})
    for ele in les_secteurs_consideres:
            if ele not in secteurs:
                d.loc[d.shape[0]]=[ele]
            else:
                pass

    #####
    insert_in_excel(fichier,d,"RepartitionCa",6,"A")
    insert_in_excel(fichier,d,"RepartitionResultat",7,"A")
    liste_borne=[0,25000000,50000000,100000000,250000000,500000000,1000000000,5000000000]
    colonnes=[["B","C"],["D","E"],["F","G"],["H","I"],["J","K"],["L","M"],["N","O"],["P","Q"]]
    print("Début de la Production du tableau de Répartition du Chiffre d'Affaire (CA)")
    creation_tableau("CA",liste_borne,"RepartitionCa",colonnes,6)
    liste_borne=[-100000000,0,1000000,10000000,25000000,100000000,250000000]
    colonnes=[["B","C"],["D","E"],["F","G"],["H","I"],["J","K"],["L","M"],["N","O"],["P","Q"]]
    print("Début de la Production du tableau de Répartition du Résualtat")
    creation_tableau("RN",liste_borne,"RepartitionResultat",colonnes,7)

    




#----------------------------------------------------------------------------------Fin des fonctions pour la production des tableaux de synthèse et analyse-------------------------------------------------#












# ____________________________________________________________________________________________CODE POUR LES SECTEURS___________________________________________________________________________#



def effectif_salaire_secteur(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,liste_code_secteur:list,si_pour_division=False):
    # SI si_pour_division=True cela veut dire que l'on veut faire la production pour une division et donc on doit pas sauvegarder les données du secteurs dans le fichier concernant les secteurs mais plutot obtenir les valeurs pour chaque secteur de la division pour ensuite les aggrégées pour obtenir celui de la division
    '''
    Cette fonction permet de produire le tableau effectif et salaire pour chaque secteur renseigné dans le parmètre liste_code_secteur 
    '''
    liste_req=['code_effectif_interne1.sql','code_effectif_interne2.sql','code_effectif_externe1.sql','code_effectif_externe2.sql']

    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_file_script=liste_req)

    secteurs=[ligne[0] for ligne in liste_resultats[1]]
    nombre_data=[ligne[1] for ligne in liste_resultats[1]]
    code_cat_interne=[ligne[0] for ligne in liste_resultats[0]]
    # L'effectif du personnel interne 
    M_nat=[ligne[2] for ligne in liste_resultats[0]]
    F_nat=[ligne[3] for ligne in liste_resultats[0]]
    F_uemoa=[ligne[4] for ligne in liste_resultats[0]]
    M_uemoa=[ligne[5] for ligne in liste_resultats[0]]
    F_hors_uemoa=[ligne[6] for ligne in liste_resultats[0]]
    M_hors_uemoa=[ligne[7] for ligne in liste_resultats[0]]
    total_eff_int=[ligne[8] for ligne in liste_resultats[0]]
    # Salaire du personnel interne 
    F_nat_sal=[ligne[9] for ligne in liste_resultats[0]]
    M_nat_sal=[ligne[10] for ligne in liste_resultats[0]]
    F_uemoa_sal=[ligne[11] for ligne in liste_resultats[0]]
    M_uemoa_sal=[ligne[12] for ligne in liste_resultats[0]]
    F_hors_uemoa_sal=[ligne[13] for ligne in liste_resultats[0]]
    M_hors_uemoa_sal=[ligne[14] for ligne in liste_resultats[0]]
    total_sal_int=[ligne[15] for ligne in liste_resultats[0]]
    

    

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:list,id_ligne:list,code_cat:list,choix:str,code_secteur:str):
        data_secteurs=[]
        
        for j in range(len(liste_valeurs)):
            dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code_cat,valeurs=liste_valeurs[j],nombre_data_par_sect=nombre_data)
            
            ele_match=[ele for ele in secteurs if ele[:7]==code_secteur]
            if ele_match:
                data_sect=dict_data.get(ele_match[0])
                if choix=="interne":
                    l=["YA","YB","YC","YD","YE","YF","YG"]
                    variable=[get_value(data_sect,i) for i in l]
                    variable[l.index('YE')]=variable[l.index('YA')]+variable[l.index('YB')]+variable[l.index('YC')]+variable[l.index('YD')]




                if choix=="externe":
                    l=["YH","YI","YJ","YK","YL","YM","YN","YO"]
                    variable=[get_value(data_sect,i) for i in l]
                    variable[l.index('YL')]=variable[l.index('YH')]+variable[l.index('YI')]+variable[l.index('YJ')]+variable[l.index('YK')]
                    

                    if liste_valeurs[j]==fact_F or liste_valeurs[j]==fact_M:
                        variable[-1]=" "
                data_secteurs.append(variable)
            else:
                print(f"Il n'y a pas les informations necessaires sur ce secteur {code_secteur}")
                return None 

            if si_pour_division==False:
                for i in range(len(id_ligne)):
                    insert_in_excel(fichier,variable[i],feuille,id_ligne[i],id_colonne[j])
        
        if si_pour_division:
            return data_secteurs
        else: 
            print(f"Le tableau {feuille} est prêt!")
            return None
        
    
    # interne 
  




    variables=[M_nat,F_nat,M_uemoa,F_uemoa,M_hors_uemoa,F_hors_uemoa,total_eff_int,M_nat_sal,F_nat_sal,M_uemoa_sal,F_uemoa_sal,M_hors_uemoa_sal,F_hors_uemoa_sal,total_sal_int]
    id_ligne=[8,9,10,11,12,13,14]
    id_colonne=["C","D","E","F","G","H","I","R","S","T","U","V","W","Z"]
    effctif_interne_des_secteurs=[] # Cette liste va contenir une liste  des variables pour chaque secteur composant la division
    for code_secteur in liste_code_secteur:
        data_secteurs_interne=creation_tableau(fichier,variables,"ACTIVITE"+" "+f"{code_secteur}",id_colonne,id_ligne,code_cat_interne,"interne",code_secteur)
        effctif_interne_des_secteurs.append(data_secteurs_interne)


    id_ligne=[20,21,22,23,24,25,26]
    id_colonne=["C","D","E","F","G","H","I","C","D","E","F","G","H","I"] 
    effctif_interne_des_secteurs=[] # Cette liste va contenir une liste  des variables pour chaque secteur composant la division
    for code_secteur in liste_code_secteur:
        data_secteurs_interne=creation_tableau(fichier,variables,"ACTIVITE"+" "+f"{code_secteur}",id_colonne,id_ligne,code_cat_interne,"interne",code_secteur)
        effctif_interne_des_secteurs.append(data_secteurs_interne)
     
    # externe 

    # L'effectif et facture du personnel externe 
    secteurs=[ligne[0] for ligne in liste_resultats[3]]
    nombre_data=[ligne[1] for ligne in liste_resultats[3]]
    code_cat_externe=[ligne[0] for ligne in liste_resultats[2]]
    M_nat_ext=[ligne[2] for ligne in liste_resultats[2]]
    F_nat_ext=[ligne[3] for ligne in liste_resultats[2]]
    F_uemoa_ext=[ligne[4] for ligne in liste_resultats[2]]
    M_uemoa_ext=[ligne[5] for ligne in liste_resultats[2]]
    F_hors_uemoa_ext=[ligne[6] for ligne in liste_resultats[2]]
    M_hors_uemoa_ext=[ligne[7] for ligne in liste_resultats[2]]
    total_eff_ext=[ligne[8] for ligne in liste_resultats[2]]
    fact_M=[ligne[10] for ligne in liste_resultats[2]]
    fact_F=[ligne[9] for ligne in liste_resultats[2]]

    ##
    variables=[M_nat_ext,F_nat_ext,M_uemoa_ext,F_uemoa_ext,M_hors_uemoa_ext,F_hors_uemoa_ext,total_eff_ext,fact_M,fact_F]
    id_ligne=[31,32,33,34,35,36,37,38]
    id_colonne=["C","D","E","F","G","H","I","J","K"]
    effctif_externe_des_secteurs=[]
    for code_secteur in liste_code_secteur:
        data_secteurs_externe=creation_tableau(fichier,variables,"ACTIVITE"+" "+f"{code_secteur}",id_colonne,id_ligne,code_cat_externe,"externe",code_secteur)
        effctif_externe_des_secteurs.append(data_secteurs_externe)
   

    if si_pour_division:# On retourne une liste contenant deux listes
        '''
        #La prémière liste contient les colonnes du tableau personnel interne pour la division
        #La deuxième liste contient les colonnes du tableau personnel externe pour la division 
        '''
        return [effctif_interne_des_secteurs,effctif_externe_des_secteurs]




#_____________________________________________________________________________________________________fin de la fonction _________________________________________________________________________#



def bilan_secteur(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,liste_code_secteur:list,si_pour_division=False):
    
    '''
    Cette fonction produit le Bilan  des secteurs listés 
    '''

    # Lancement des requêtes
    liste_scripts=['code_bilan1.sql','code_bilan2.sql']
    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    #Organisons les résultats des requêtes sous format d'un Dataframe
    secteurs=[ligne[0] for ligne in liste_resultats[1]]
    nombre_data=[ligne[1] for ligne in liste_resultats[1]]
    code_bilan=[ligne[0] for ligne in liste_resultats[0]]
    NET=[ligne[2] for ligne in liste_resultats[0]]
    BRUT=[ligne[3] for ligne in liste_resultats[0]]
    type=[ligne[4] for ligne in liste_resultats[0]]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:list,id_ligne:list,choix:str,code_secteur:str):
        data_secteur=[]
        for j in range(len(liste_valeurs)):
            dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code_bilan,valeurs=liste_valeurs[j],nombre_data_par_sect=nombre_data)
            id_code_actif=[i for i in range(len(type))  if type[i]=="actif"]
            code_actif=[code_bilan[i] for i in id_code_actif]
            code_actif=list(set(code_actif)) # Les codes bilans (REF_LIG) où chaque element est pris une seule fois
            code_actif.sort() # Pour ordonner de manière alphabétique
            id_code_passif=[i for i in range(len(type))  if type[i]=="passif"]
            code_passif=[code_bilan[i] for i in id_code_passif]
            code_passif=list(set(code_passif)) # Les codes bilans (REF_LIG) où chaque element est pris une seule fois
            code_passif.sort() # Pour ordonner de manière alphabétique

            ele_match=[ele for ele in secteurs if ele[:7]==code_secteur]
            if ele_match:
                data_sect=dict_data.get(ele_match[0])
                if choix=="actif":
                    variable=[get_value(data_sect,element) for element in code_actif]
                    variable[code_actif.index("AP")]=variable[code_actif.index("AP")]+variable[code_actif.index("GA")]
                    variable[code_actif.index("BB")]=variable[code_actif.index("BB")]+variable[code_actif.index("GB")]
                    variable[code_actif.index("BI")]=variable[code_actif.index("BI")]+variable[code_actif.index("GC")]
                    variable[code_actif.index("BS")]=variable[code_actif.index("BS")]+variable[code_actif.index("GD")]+variable[code_actif.index("GF")]
                    variable[code_actif.index("BT")]=variable[code_actif.index("BT")]+variable[code_actif.index("GD")]+variable[code_actif.index("GF")]
                    variable[code_actif.index("BZ")]=variable[code_actif.index("BZ")]+variable[code_actif.index("GZ")]
                    #formule comptable
                    variable[code_actif.index("AD")]=sum([variable[code_actif.index(ele)] for ele in ['AE','AF','AG','AH']])
                    variable[code_actif.index("AI")]=sum([variable[code_actif.index(ele)] for ele in ['AJ','AK','AL','AM','AN']])
                    variable[code_actif.index("AQ")]=sum([variable[code_actif.index(ele)] for ele in ['AR','AS']])
                    variable[code_actif.index("AZ")]=sum([variable[code_actif.index(ele)] for ele in ['AI','AQ','AD','AP']])
                    variable[code_actif.index("BG")]=sum([variable[code_actif.index(ele)] for ele in ['BH','BI','BJ']])
                    variable[code_actif.index("BK")]=sum([variable[code_actif.index(ele)] for ele in ['BA','BB','BG']])
                    variable[code_actif.index("BT")]=sum([variable[code_actif.index(ele)] for ele in ['BQ','BR','BS']])
                    variable[code_actif.index("BZ")]=sum([variable[code_actif.index(ele)] for ele in ['AZ','BK','BT','BU']])
                    variable=variable[:len(variable)-6]
                    
                if choix=="passif":
                    variable=[get_value(data_sect,element) for element in code_passif]
                    variable[code_passif.index("CA")]=variable[code_passif.index("CA")]+variable[code_passif.index("HA")]
                    variable[code_passif.index("CJ")]=variable[code_passif.index("CJ")]+variable[code_passif.index("HB")]
                    variable[code_passif.index("DA")]=variable[code_passif.index("DA")]+variable[code_passif.index("HC")]
                    variable[code_passif.index("DJ")]=variable[code_passif.index("DJ")]+variable[code_passif.index("HD")]
                    variable[code_passif.index("DZ")]=variable[code_passif.index("DZ")]+variable[code_passif.index("HZ")]
                    #formule comptable
                    variable[code_passif.index("CP")]=sum([variable[code_passif.index(ele)] for ele in ['CA','CB','CD','CE','CF','CG','CH','CJ','CL','CM']])
                    variable[code_passif.index("DD")]=sum([variable[code_passif.index(ele)] for ele in ['DA','DB','DC']])
                    variable[code_passif.index("DF")]=sum([variable[code_passif.index(ele)] for ele in ['CP','DD']])
                    variable[code_passif.index("DP")]=sum([variable[code_passif.index(ele)] for ele in ['DH','DI','DJ','DK','DM','DN']])
                    variable[code_passif.index("DT")]=sum([variable[code_passif.index(ele)] for ele in ['DQ','DR']])
                    variable[code_passif.index("DZ")]=sum([variable[code_passif.index(ele)] for ele in ['DV','DT','DP','DF']])
                    variable=variable[:len(variable)-5]
                data_secteur.append(variable)

            else:
                print(f"Il n'y a pas les informations necessaires sur ce secteur {code_secteur}")
                return None

            if si_pour_division==False: # on enregistre si on s'intéresse pas aux productions par division
                for i in range(len(id_ligne)):
                    insert_in_excel(fichier,variable[i],feuille,id_ligne[i],id_colonne[j])

        if si_pour_division:
            return data_secteur
        else:
            print(f"Le tableau {feuille} est prêt! ")
            return None

    # Fin de la sous fonction

    # Actif
    liste_valeurs=[BRUT,NET]
    id_actif=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74]
    colonne=["C","D"]
    actif_des_secteurs=[]
    for code_secteur in liste_code_secteur:
        data_secteur_actif=creation_tableau(fichier,liste_valeurs,"ACTIVITE"+" "+f"{code_secteur}",colonne,id_actif,"actif",code_secteur)
        actif_des_secteurs.append(data_secteur_actif)
        
    # Passif
    liste_valeurs=[NET]
    id_passif=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,70,71,72,73,74]
    colonne=["J"]
    passif_des_secteurs=[]
    for code_secteur in liste_code_secteur:
        data_secteur_passif=creation_tableau(fichier,liste_valeurs,"ACTIVITE"+" "+f"{code_secteur}",colonne,id_passif,"passif",code_secteur)
        passif_des_secteurs.append(data_secteur_passif)

    if si_pour_division:
        '''
        data_division_actif: [[montant_brut_secteur,montant_net_secteur] for chaque secteur ]
        data_division_passif: [[montant_net_secteur] pour chaque secteur ]
        '''
        return [actif_des_secteurs,passif_des_secteurs]










#_____________________________________________________________________________________________________fin de la fonction _________________________________________________________________________#


def resultat_secteur(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,liste_code_secteur:list,si_pour_division=False):
    
    
    '''
    Cette fonction permet de produire le tableau CompteResultat pour les secteurs renseignés 
    '''
    # Lancement de la requête
    liste_scripts=['code_resultat1.sql','code_resultat2.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)

    #Création du dataframe
    secteurs=[ligne[0] for ligne in resultats[1]]
    nombre_data=[ligne[1] for ligne in resultats[1]]
    code=[ligne[0] for ligne in resultats[0]]
    montant=[ligne[2] for ligne in resultats[0]]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:str,id_ligne:int,code_secteur:str):

        dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code,valeurs=liste_valeurs,nombre_data_par_sect=nombre_data)
        code_unique=list(set(code))

        ele_match=[ele for ele in secteurs if ele[:7]==code_secteur]
        if ele_match:
            data_sect=dict_data.get(ele_match[0])
            valeur=[get_value(data_sect,element) for element in code_unique]
            continuer=True
        else:
            print(f"Il n'y a pas les informations necessaires sur ce secteur {code_secteur}")
            continuer=False

        if continuer:
            # Les calcul (noraml +smt) définits dans le cahier de charges de la centrale des bilans
            a=valeur[code_unique.index("KX")]-(valeur[code_unique.index("JA")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JD")]+valeur[code_unique.index("JF")]+valeur[code_unique.index("JC")]+valeur[code_unique.index("JE")])
            b=valeur[code_unique.index("KX")]-(valeur[code_unique.index("JA")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JD")]+valeur[code_unique.index("JF")]+valeur[code_unique.index("JE")])
            # c=valeur[code_unique.index("KX")]-(valeur[code_unique.index("JA")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JD")]+valeur[code_unique.index("JF")])
            d=valeur[code_unique.index("JE")]+valeur[code_unique.index("JB")]+valeur[code_unique.index("JF")]
            f=valeur[code_unique.index("KA")]+valeur[code_unique.index("KB")]
            e=f-valeur[code_unique.index("JA")]+valeur[code_unique.index("VA")]

            valeur[code_unique.index("TA")]=valeur[code_unique.index("TA")]+f
            valeur[code_unique.index("RA")]=valeur[code_unique.index("RA")]-valeur[code_unique.index("JA")]
            valeur[code_unique.index("RB")]=valeur[code_unique.index("RB")]+valeur[code_unique.index("VA")]
            valeur[code_unique.index("XA")]=valeur[code_unique.index("XA")]+e
            valeur[code_unique.index("RI")]=valeur[code_unique.index("RI")]-valeur[code_unique.index("JD")]
            valeur[code_unique.index("RJ")]=valeur[code_unique.index("RJ")]-d
            valeur[code_unique.index("XC")]=valeur[code_unique.index("XC")]+b+valeur[code_unique.index("VA")]
            valeur[code_unique.index("RK")]=valeur[code_unique.index("RK")]-valeur[code_unique.index("JC")]
            valeur[code_unique.index("XD")]=valeur[code_unique.index("XD")]+a+valeur[code_unique.index("VA")]
            valeur[code_unique.index("RL")]=valeur[code_unique.index("RL")]+valeur[code_unique.index("VB")]-valeur[code_unique.index("VC")]-valeur[code_unique.index("JG")]
            valeur[code_unique.index("XB")]=valeur[code_unique.index("XB")]+f
            # valeur[code_unique.index("XE")]=valeur[code_unique.index("XE")]+a
            # valeur[code_unique.index("XG")]=valeur[code_unique.index("XG")]+a
            # valeur[code_unique.index("XI")]=valeur[code_unique.index("XI")]+a
            # valeur[code_unique.index("XB")]=valeur[code_unique.index("XB")]+f

            # cumul
            valeur[code_unique.index("XA")]=sum([valeur[code_unique.index(ele)] for ele in ['TA','RA','RB']])
            valeur[code_unique.index("XB")]=sum([valeur[code_unique.index(ele)] for ele in ['TA','TB','TC','TD']])
            valeur[code_unique.index("XC")]=sum([valeur[code_unique.index(ele)] for ele in ['XB','RA','RB','TE','TF','TG','TH','TI','RC','RD','RE','RF','RG','RH','RI','RJ']])
            valeur[code_unique.index("XD")]=sum([valeur[code_unique.index(ele)] for ele in ['XC','RK']])
            valeur[code_unique.index("XE")]=sum([valeur[code_unique.index(ele)] for ele in ['XD','TJ','RL']])
            valeur[code_unique.index("XF")]=sum([valeur[code_unique.index(ele)] for ele in ['TK','TL','TM','RM','RN']])
            valeur[code_unique.index("XG")]=sum([valeur[code_unique.index(ele)] for ele in ['XE','XF']])
            valeur[code_unique.index("XH")]=sum([valeur[code_unique.index(ele)] for ele in ['TN','TO','RO','RP']])
            valeur[code_unique.index("XI")]=sum([valeur[code_unique.index(ele)] for ele in ['XG','XH','RQ','RS']])

            code_ordonne=["TA","RA","RB","XA","TB","TC","TD","XB","TE","TF","TG","TH","TI","RC","RD","RE","RF","RG","RH",
            "RI","RJ","XC","RK","XD","TJ","RL","XE","TK","TL","TM","RM","RN","XF","XG","TN","TO","RO","RP","XH","RQ","RS","XI"]
            valeur_ord=[valeur[code_unique.index(code_ordonne[i])] for i in range(len(code_ordonne))] # Prendre les valeurs dans l'ordre des réf donné dans le fichier excel (tableaux de 2018)
            valeur_ord.insert(0," ")
            data=pd.DataFrame({"Exercice N":valeur_ord})

            if si_pour_division==False:
                # On enregistre les données du secteur dans le fichier excel les concernants 
                insert_in_excel(fichier,data,feuille,id_ligne,id_colonne) # id_colonne est la colonne qui doit contenir les données comme défini dans le classeur excel et id_lignne est la ligne de dèbut pour chaque colonne
                print(f"Le tableau {feuille} est prêt dans le fichier!")
                return None
            else:
                # on retourne la variable pour pourvoir aggréger pour obtenir celle de la division
                return [valeur_ord[1:]]
        else:
            return None

    resultat_des_secteurs=[creation_tableau(fichier,montant,"ACTIVITE"+" "+f"{code_secteur}","I",82,code_secteur) for code_secteur in liste_code_secteur]
    
    if si_pour_division:
        return resultat_des_secteurs





#_____________________________________________________________________________________________________fin de la fonction _________________________________________________________________________#

def tft_secteur(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,liste_code_secteur:list,si_pour_division=False):
    '''
    cette fonction a pour  but de produire le tableau des flux financiers pour les secteurs renseignés. 
    '''

    liste_scripts=['code_tft1.sql','code_tft2.sql']
    resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts)
    #Création du dataframe
    secteurs=[ligne[0] for ligne in resultats[1]]
    nombre_data=[ligne[1] for ligne in resultats[1]]
    valeurs=[ligne[2] for ligne in resultats[0]]
    code=[ligne[0] for ligne in resultats[0]]

    def creation_tableau(fichier:xlwings.Book,liste_valeurs:list,feuille:str,id_colonne:str,id_ligne:list,code_secteur:str):
        dict_data=dictionnaire_data(secteurs=secteurs,code_variable=code,valeurs=liste_valeurs,nombre_data_par_sect=nombre_data)
        code_unique=list(set(code))

        ele_match=[ele for ele in secteurs if ele[:7]==code_secteur]
        if ele_match:
            data_sect=dict_data.get(ele_match[0])
            valeur=[get_value(data_sect,element) for element in code_unique]
            # cumul
            valeur[code_unique.index("V")]=sum([valeur[code_unique.index(ele)] for ele in ['FB','FC','FD','FE']])
            valeur[code_unique.index("ZB")]=sum([valeur[code_unique.index(ele)] for ele in ['FA','FB','FC','FD','FE']])
            valeur[code_unique.index("ZC")]=sum([valeur[code_unique.index(ele)] for ele in ['FF','FG','FH','FI','FJ']])
            valeur[code_unique.index("ZD")]=sum([valeur[code_unique.index(ele)] for ele in ['FK','FL','FM','FN']])
            valeur[code_unique.index("ZE")]=sum([valeur[code_unique.index(ele)] for ele in ['FO','FP','FQ']])
            valeur[code_unique.index("ZF")]=sum([valeur[code_unique.index(ele)] for ele in ['ZD','ZE']])
            valeur[code_unique.index("ZG")]=sum([valeur[code_unique.index(ele)] for ele in ['ZB','ZC','ZF']])
            valeur[code_unique.index("ZH")]=sum([valeur[code_unique.index(ele)] for ele in ['ZG','ZA']])

            code_ordonne=["ZA","FA","FB","FC","FD","FE","V","ZB","FF","FG","FH","FI","FJ","ZC","FK","FL","FM","FN","ZD","FO","FP","FQ","ZE","ZF","ZG","ZH"]
            valeur_ord=[valeur[code_unique.index(code_ordonne[i])] for i in range(len(code_ordonne))] # Prendre les valeurs dans l'ordre des réf donné dans le fichier excel (tableaux de synthèse 2018)

            if si_pour_division:
                return [valeur_ord]
            else:
                for j in range(len(valeur_ord)):
                    insert_in_excel(fichier,valeur_ord[j],feuille,id_ligne[j],id_colonne)
                print(f"Le tableau {feuille} est prêt! dans le classeur!")
                return None
        else: # Si la requête n'a pas obtenu d'information sur le secteur, le tableau ne sera pas rempli
            return None
    


    id=[140,142,143,144,145,146,147,148,150,151,152,153,154,155,157,158,159,160,161,163,164,165,166,167,168,169] # V en 147, ZB en 148 ; 149 est le titre des investissements.
    tft_des_secteurs=[creation_tableau(fichier,valeurs,"ACTIVITE"+" "+f"{code_secteur}","I",id,code_secteur) for code_secteur in liste_code_secteur]

    if si_pour_division:
        return tft_des_secteurs








#_____________________________________________________________________________________________________fin de la fonction _________________________________________________________________________#






def adapter_libelles_ratios(fichier:xlwings.Book,feuille:str):
    """Precisations des conventions retenues dans les classeurs produits."""
    insert_in_excel(fichier,"Immobilisations nettes",feuille,197,"A")
    insert_in_excel(fichier,"(CAF / immobilisations nettes",feuille,196,"C")
    insert_in_excel(fichier,"en %)",feuille,197,"C")
    insert_in_excel(fichier,"(en million CFA, NORMAL)",feuille,252,"C")


def ratio(serveur_name:str,user:str,password:str,bd_name:str,code:str,fichier:xlwings.Book,si_pour_division=False,division_passant_par_secteur=False,cas_du_critere_controle_entreprise:list=None):
    '''
    Cette fonction permet de produire le tableau des ratios d'un secteur d'activité ou d'une division 
    code répresnte soit un code secteur d'activité ou division 
    cas_du_critere_controle_entreprise est une liste qui contient les entreprises du secteur qui sont sur un type de contrôle bien spécifique. exemple: entreprise sous contrôle privé national
    '''
    if cas_du_critere_controle_entreprise:
        cas_du_critere_controle_entreprise=set(cas_du_critere_controle_entreprise)

    if si_pour_division:
        code_division=code
        scripts1=["ratio_actif_division.sql","ratio_amortissement_division.sql","ratio_conso_inter_division.sql","ratio_frais_division.sql","ratio_passif_division.sql","ratio_provision_division.sql"
,"ratio_resultat_division.sql","ratio_YA_division.sql","ratio_YO_division.sql","ratio_YH_division.sql","ratio_tft_division.sql"]
        code_variable=[]
        montant_net=[]
        entreprises=[]
        brut=[]
        effectif=[]
        personnel_ivoirien=[]
        n=0
        for script in scripts1:
            resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,[script],replace=['code_division%',code_division+"%"])
            print(f"Nombre de sous requêtes terminés:{n+1}")
            # variables sous format liste
            code_variable+=[ligne[0] for ligne in resultats[0]]
            entreprises+=[ligne[2] for ligne in resultats[0]]
            montant_net+=[ligne[3] for ligne in resultats[0]]
            brut+=[ligne[4] for ligne in resultats[0]]
            effectif+=[ligne[5] for ligne in resultats[0]]
            personnel_ivoirien+=[ligne[6] for ligne in resultats[0]]
            n+=1
        print("Les données des ratios ont été extraites avec succès")

    else:
        code_secteur=code
        scripts=["ratio_actif_secteur.sql","ratio_amortissement_secteur.sql","ratio_conso_inter_secteur.sql","ratio_frais_secteur.sql","ratio_passif_secteur.sql","ratio_provision_secteur.sql"
,"ratio_resultat_secteur.sql","ratio_YA_secteur.sql","ratio_YO_secteur.sql","ratio_YH_secteur.sql","ratio_tft_secteur.sql"]
        code_variable=[]
        montant_net=[]
        entreprises=[]
        brut=[]
        effectif=[]
        personnel_ivoirien=[]
        n=0
        for script in scripts:
            resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,[script],replace=['code_secteur',code_secteur])
            print(f"Nombre de sous requêtes terminés:{n+1}")
            # variables sous format liste
            code_variable+=[ligne[0] for ligne in resultats[0]]
            entreprises+=[ligne[2] for ligne in resultats[0]]
            montant_net+=[ligne[3] for ligne in resultats[0]]
            brut+=[ligne[4] for ligne in resultats[0]]
            effectif+=[ligne[5] for ligne in resultats[0]]
            personnel_ivoirien+=[ligne[6] for ligne in resultats[0]]
            n+=1
        print("Les données des ratios ont été extraites avec succès")

    if entreprises: # s'il y a au moins une entreprise dans le secteur 
        dict_data,dict_data_valeur_brut,dict_data_effectif,dict_data_personnel_ivoirien=dictionnaires_ratio_par_entreprise(entreprises,code_variable,montant_net,brut,effectif,personnel_ivoirien)
    '''
     Ici chaque clé est le code d'une entreprise et les valeurs sont de la forme {variable:montant}
    '''

    def coeff_immo():# Cette fonction calcul le coefficient d'immobilisation pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"AZ")+get_value(v,"GA"),get_value(v,"BZ")+get_value(v,"GZ")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] # on s'intéresse uniquement aux entreprises qui ont le type de contrôle qu'on recherche
        else:
            liste=[calcul(get_value(v,"AZ")+get_value(v,"GA"),get_value(v,"BZ")+get_value(v,"GZ")) for k,v in dict_data.items()]
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def coeff_indep_fin():# Cette fonction calcul le coefficient d'indépendance financière pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        # SMT : HA + HB sont les capitaux propres ; HC est l'emprunt.
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"CP")+get_value(v,"HA")+get_value(v,"HB"),get_value(v,"DF")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] # idem
        else:
            liste=[calcul(get_value(v,"CP")+get_value(v,"HA")+get_value(v,"HB"),get_value(v,"DF")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC")) for k,v in dict_data.items()]
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''

    def coeff_endet_gen():# Cette fonction calcul le coefficient d'endettement générale pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        liste=[calcul(get_value(v,"DD")+get_value(v,"DP")+get_value(v,"HC")+get_value(v,"HD"),get_value(v,"DZ")+get_value(v,"HZ")) for k,v in dict_data.items() if not cas_du_critere_controle_entreprise or k in cas_du_critere_controle_entreprise]
        return [valeur for valeur in liste if isinstance(valeur,str)==False]   
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''

    def coeff_endet_court():# Cette fonction calcul le coefficient d'endettement à court terme pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"DP")+get_value(v,"HD"),get_value(v,"DZ")+get_value(v,"HZ")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]
        else:
            liste=[calcul(get_value(v,"DP")+get_value(v,"HD"),get_value(v,"DZ")+get_value(v,"HZ")) for k,v in dict_data.items()]
        return [valeur for valeur in liste if isinstance(valeur,str)==False]   
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def coeff_liqui():# Cette fonction calcul le coefficient de liquidité pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        # Maquette : fonds de roulement (ressources stables - actifs immobilisés) / valeurs de roulement (actif circulant hors trésorerie).
        # Mêmes définitions que la Structure du bilan ; les lignes G et H sont celles du système SMT.
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"DF")-get_value(v,"AZ")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC")-get_value(v,"GA"),get_value(v,"BK")+get_value(v,"GB")+get_value(v,"GC")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]
        else:
            liste=[calcul(get_value(v,"DF")-get_value(v,"AZ")+get_value(v,"HA")+get_value(v,"HB")+get_value(v,"HC")-get_value(v,"GA"),get_value(v,"BK")+get_value(v,"GB")+get_value(v,"GC")) for k,v in dict_data.items()]
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def coeff_auto_invest():
        # Convention historique retenue : CAF / immobilisations nettes.
        # Un TFT absent (notamment SMT) ne fournit pas une CAF egale a zero.
        liste=[calcul(get_value(v,"FA"),get_value(v,"AZ")+get_value(v,"GA")) for k,v in dict_data.items()
               if "FA" in v and v["FA"] is not None
               and (not cas_du_critere_controle_entreprise or k in cas_du_critere_controle_entreprise)]
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def taux_invest():# Cette fonction calcul le taux d'investissement de l'exercice pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"AZ")+get_value(v,"GA"),get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JE")+get_value(v,"JF"))) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] 
        else:
            liste=[calcul(get_value(v,"AZ")+get_value(v,"GA"),get_value(v,"XC")+get_value(v,"VA")+get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JE")+get_value(v,"JF"))) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def conso_inter():# Cette fonction calcul (Achat consommés + consommations intermédiaires (HT))/chiffre d’affaires (HT) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"CONSO_INTER")+get_value(v,"RA")+get_value(v,"RB")+get_value(v,"RC")+get_value(v,"RD")-get_value(v,"JA")+get_value(v,"VA"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] 
        else:
            liste=[calcul(get_value(v,"CONSO_INTER")+get_value(v,"RA")+get_value(v,"RB")+get_value(v,"RC")+get_value(v,"RD")-get_value(v,"JA")+get_value(v,"VA"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def charge_perso():# Cette fonction calcul Charges du personnel/chiffre d’affaires hors taxe pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"RK")-get_value(v,"JC"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] 
        else:
            liste=[calcul(get_value(v,"RK")-get_value(v,"JC"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def impot_sauf_TvaFniBic():# Cette fonction calcul Impôts (sauf TVA, FNI et BIC)/chiffres d’affaires HT pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"RI")+get_value(v,"RH")-get_value(v,"JD"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()if k in cas_du_critere_controle_entreprise]  
        else:
            liste=[calcul(get_value(v,"RI")+get_value(v,"RH")-get_value(v,"JD"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def frais_finan():# Cette fonction calcul frais financiers/chiffres d’affaires HT) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"frais_RM")+get_value(v,"frais_JE"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] 
        else:
            liste=[calcul(get_value(v,"frais_RM")+get_value(v,"frais_JE"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def amort_prov():# Cette fonction calcul Amortissements - provisions/chiffres d’affaires HT pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"14")-get_value(v,"provision"),get_value(v,"XB")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]  
        else:
            liste=[calcul(get_value(v,"14")-get_value(v,"provision"),get_value(v,"XB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def autre_charge():# Cette fonction calcul Autres charges/ chiffres d’affaires HT pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"RJ")-get_value(v,"JE")-get_value(v,"JB")-get_value(v,"JF"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] 
        else:
            liste=[calcul(get_value(v,"RJ")-get_value(v,"JE")-get_value(v,"JB")-get_value(v,"JF"),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def taux_marge_com():# Cette fonction calcul Taux de marge commercial (Marge brute commerciale/marchandises revendue en l’état) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"XA")+get_value(v,"KA")+get_value(v,"KB")-get_value(v,"JA")+get_value(v,"VA"),get_value(v,"RA")+get_value(v,"RB")+get_value(v,"JA")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]
        else:
            liste=[calcul(get_value(v,"XA")+get_value(v,"KA")+get_value(v,"KB")-get_value(v,"JA")+get_value(v,"VA"),get_value(v,"RA")+get_value(v,"RB")+get_value(v,"JA")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def impo_stock():# Cette fonction calcul Importance des stocks en jours d’achat à la clôture de l’exercice en jour (stockx360/achat) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul((get_value(v,"BB")+get_value(v,"GB"))*360,get_value(v,"RA")+get_value(v,"RC")+get_value(v,"RE")-get_value(v,"JA")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise] 
        else:
            liste=[calcul((get_value(v,"BB")+get_value(v,"GB"))*360,get_value(v,"RA")+get_value(v,"RC")+get_value(v,"RE")-get_value(v,"JA")) for k,v in dict_data.items()]  
        return [valeur/100 for valeur in liste if isinstance(valeur,str)==False]  # la fonction calcul renvoie des valeurs en pourcentage. Puisque pour ce ratio ne doit pas être en pourcentage on divise par 100
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def dur_credit_client():# Cette fonction calcul Durée moy crédit client à clôture de l’exercice en jours (clientx360/chiffre TTC (chiffres d’affaires HT *1,18) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul((get_value(v,"BI")+get_value(v,"GC"))*360,(get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB"))*1.18) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]
        else:
            liste=[calcul((get_value(v,"BI")+get_value(v,"GC"))*360,(get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB"))*1.18) for k,v in dict_data.items()]
        return [valeur/100 for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def dur_credit_fourni():# Cette fonction calcul Durée moy crédit fournisseur à clôture de l’exercice en jours (clientx360/chiffre TTC (chiffres d’affaires HT *1,18) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul((get_value(v,"DJ")+get_value(v,"HD"))*360,get_value(v,"RA")+get_value(v,"RC")+get_value(v,"RE")-get_value(v,"JA")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]  
        else:
            liste=[calcul((get_value(v,"DJ")+get_value(v,"HD"))*360,get_value(v,"RA")+get_value(v,"RC")+get_value(v,"RE")-get_value(v,"JA")) for k,v in dict_data.items()]  
        return [valeur/100 for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def rent_capital():# Cette fonction calcul Rentabilité en capital (Résultat net/(capital-dotation)) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        # « Capital-dotation » désigne le capital CA + HA, sans déduction de charges.
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"XI")+get_value(v,"VA")+get_value(v,"VB")-get_value(v,"VC")-get_value(v,"JG")+(get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JC")+get_value(v,"JE"))),get_value(v,"CA")+get_value(v,"HA")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]
        else:
            liste=[calcul(get_value(v,"XI")+get_value(v,"VA")+get_value(v,"VB")-get_value(v,"VC")-get_value(v,"JG")+(get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JC")+get_value(v,"JE"))),get_value(v,"CA")+get_value(v,"HA")) for k,v in dict_data.items()]
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def rent_acti():# Cette fonction calcul Rentabilité de l’activité (Résultat net/(chiffres d’affaires HT) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"XI")+get_value(v,"VA")+get_value(v,"VB")-get_value(v,"VC")-get_value(v,"JG")+(get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JC")+get_value(v,"JE"))),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]
        else:
            liste=[calcul(get_value(v,"XI")+get_value(v,"VA")+get_value(v,"VB")-get_value(v,"VC")-get_value(v,"JG")+(get_value(v,"KX")-(get_value(v,"JA")+get_value(v,"JB")+get_value(v,"JD")+get_value(v,"JF")+get_value(v,"JC")+get_value(v,"JE"))),get_value(v,"XB")+get_value(v,"KA")+get_value(v,"KB")) for k,v in dict_data.items()]  
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def taux_renu_capital():# Cette fonction calcul Taux de rémunération du capital (résultats distribués/(capital-dotation)) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        # FN est un decaissement negatif dans le TFT ; -FN est le dividende verse.
        liste=[calcul(-get_value(v,"FN"),get_value(v,"CA")+get_value(v,"HA")) for k,v in dict_data.items()
               if "FN" in v and v["FN"] is not None
               and (not cas_du_critere_controle_entreprise or k in cas_du_critere_controle_entreprise)]
        return [valeur for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def coeff_produc_employes():# Cette fonction calcul Coefficient de productivité par employés (valeur ajoutée/effectif clôture de l’exercice) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        # La VA SMT reconstituee n'est pas directement comparable a XC.
        # Decision retenue : NORMAL, XC observe et effectif disponible uniquement.
        filtre=code+"%" if si_pour_division else code
        resultats=Acces_sql.lancement_scripts_sql(
            serveur_name,user,password,bd_name,["entreprises_productivite_normal.sql"],
            replace=["code%",filtre],
        )
        entreprises_normal={ligne[0] for ligne in resultats[0]}
        valeurs=[]
        for entreprise, data in dict_data.items():
            if entreprise not in entreprises_normal:
                continue
            if cas_du_critere_controle_entreprise and entreprise not in cas_du_critere_controle_entreprise:
                continue
            effectif=get_value(dict_data_effectif[entreprise],"YO")
            if effectif>0:
                valeurs.append(get_value(data,"XC") / effectif / 1_000_000)
        return valeurs
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables 
        '''
    def coeff_produc_app():# Cette fonction calcul Coefficient de productivité de l’appareil productif en unité (valeur ajoutée/immobilisation corporelle nettes) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            liste=[calcul(get_value(v,"XC"),get_value(v,"AI")) for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]  
        else:
            liste=[calcul(get_value(v,"XC"),get_value(v,"AI")) for k,v in dict_data.items()]  
        return [valeur/100 for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables
        '''
    def coeff_vetu_app():# Cette fonction calcul Coefficient de evétusté de l’appareil productif en unité (amortissement des immobilisation corporelles/immobilisation corporelle brute) pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            amortissement=[get_value(v,"13") for k,v in dict_data.items() if k in cas_du_critere_controle_entreprise]  
            valeur_brut=[get_value(v,"AI") for k,v in dict_data_valeur_brut.items() if k in cas_du_critere_controle_entreprise] # AI_BRUT pour chaque entreprise
        else:
            amortissement=[get_value(v,"13") for k,v in dict_data.items()]  
            valeur_brut=[get_value(v,"AI") for k,v in dict_data_valeur_brut.items()] # AI_BRUT pour chaque entreprise
        liste=[calcul(amortissement[i],valeur_brut[i]) for i in range(len(amortissement))]
        return [valeur/100 for valeur in liste if isinstance(valeur,str)==False] 
        '''for v in dict_data.values permet d'obtenir pour chaque entreprise le dictionnaire qui contient les informations sur les variables
        '''
    def perso_ivoir():# Cette fonction calcul Personnel ivoirien/effectifs totaux pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            eff_ivoir=[get_value(v,"YO") for k,v in dict_data_personnel_ivoirien.items() if k in cas_du_critere_controle_entreprise]
            eff=[get_value(v,"YO") for k,v in dict_data_effectif.items() if k in cas_du_critere_controle_entreprise]
        else:
            eff_ivoir=[get_value(v,"YO") for k,v in dict_data_personnel_ivoirien.items()]
            eff=[get_value(v,"YO") for k,v in dict_data_effectif.items()]
        liste=[calcul(eff_ivoir[i],eff[i]) for i in range(len(eff_ivoir))]
        return [valeur for valeur in liste if isinstance(valeur,str)==False]

    def perso_ivoir_encad():# Cette fonction calcul Personnel ivoirien d’encadrement/Personnel d’encadrement total pour chaque entreprise du secteur. Ces coefficients sont sauvegardés dans une liste
        if cas_du_critere_controle_entreprise:
            eff_ivoir=[get_value(v,"YA")+get_value(v,"YH") for k,v in dict_data_personnel_ivoirien.items() if k in cas_du_critere_controle_entreprise] #Personnel ivoirien d’encadrement pour chaque entreprise
            eff=[get_value(v,"YA")+get_value(v,"YH") for k,v in dict_data_effectif.items() if k in cas_du_critere_controle_entreprise] #Personnel d’encadrement total pour chaque entreprise
        else:
            eff_ivoir=[get_value(v,"YA")+get_value(v,"YH") for k,v in dict_data_personnel_ivoirien.items()] #Personnel ivoirien d’encadrement pour chaque entreprise
            eff=[get_value(v,"YA")+get_value(v,"YH") for k,v in dict_data_effectif.items()] #Personnel d’encadrement total pour chaque entreprise
        liste=[calcul(eff_ivoir[i],eff[i]) for i in range(len(eff_ivoir))]
        return [valeur for valeur in liste if isinstance(valeur,str)==False]

    liste_des_fonctions=[coeff_immo,coeff_indep_fin,coeff_endet_gen,coeff_endet_court,coeff_liqui,coeff_auto_invest,taux_invest,conso_inter,charge_perso,impot_sauf_TvaFniBic,frais_finan
        ,amort_prov,autre_charge,taux_marge_com,impo_stock,dur_credit_client,dur_credit_fourni,rent_capital,rent_acti,taux_renu_capital,coeff_produc_employes,coeff_produc_app,coeff_vetu_app,perso_ivoir,perso_ivoir_encad]
        

    if entreprises:
    
       
        # Création des variables du tableau(ratio)
        data_secteur=[]
        for f in liste_des_fonctions:
            resultat_fonction=f()
            data_secteur.append(resultat_fonction) # resultat fonction est une liste de ratios calculés pour les entreprise du secteur 

        # Sauvegarde dans excel
        colonne=["E","F","G","H","I","J","K"]
        ligne=[182,184,187,189,191,196,199,204,207,210,213,216,219,224,229,232,235,240,243,246,251,254,257,261,264]
        liste_variable=statistiques_ratios_duckdb(data_secteur)

        if si_pour_division:
            adapter_libelles_ratios(fichier,"DIVISION"+" "+f"{code_division}")
            for i in range(len(liste_variable)):
                for j in range(len(ligne)):
                    insert_in_excel(fichier,liste_variable[i][j],"DIVISION"+" "+f"{code_division}",ligne[j],colonne[i])


        if division_passant_par_secteur:
            return data_secteur

        if si_pour_division==False and division_passant_par_secteur==False: # par secteur 
            adapter_libelles_ratios(fichier,"ACTIVITE"+" "+f"{code_secteur}")
            for i in range(len(liste_variable)):
                for j in range(len(ligne)):
                    insert_in_excel(fichier,liste_variable[i][j],"ACTIVITE"+" "+f"{code_secteur}",ligne[j],colonne[i])

    if entreprises==[] and division_passant_par_secteur==True:
        return None         
            


def ratio_division_apartir_secteur(
    serveur_name:str,
    user:str,
    password:str,
    bd_name:str,
    fichier:xlwings.Book,
    les_secteurs_de_la_division:list,
    code_division:str,
    cas_du_critere_controle_entreprise:list=None,
    prefixe_feuille:str="DIVISION",
):
    
    les_secteurs_de_la_division=nettoyer_codes(les_secteurs_de_la_division)
    if not les_secteurs_de_la_division:
        print(f"Aucun secteur valide pour la division {code_division}; ratios non produits.")
        return None
    
    if cas_du_critere_controle_entreprise:
        ratio_des_entreprises_pour_chaque_secteur=[ratio(serveur_name,user,password,bd_name,code_secteur,fichier,division_passant_par_secteur=True,cas_du_critere_controle_entreprise=cas_du_critere_controle_entreprise) for code_secteur in les_secteurs_de_la_division]
    else:
        ratio_des_entreprises_pour_chaque_secteur=[ratio(serveur_name,user,password,bd_name,code_secteur,fichier,division_passant_par_secteur=True) for code_secteur in les_secteurs_de_la_division]
    print(f"les ratios des entreprises de la division {code_division} sont ok et prêt à être sauvegarder")
    ratio_des_entreprises_pour_chaque_secteur=[donnes_secteur for donnes_secteur in ratio_des_entreprises_pour_chaque_secteur if donnes_secteur!=None]
    if not ratio_des_entreprises_pour_chaque_secteur:
        print(f"Aucune donnee de ratio exploitable pour la division {code_division}.")
        return None

    resultat=[] #les  ratios des entreprises de la division 
    for i in range(len(ratio_des_entreprises_pour_chaque_secteur[0])):
        s=[]
        for ligne in ratio_des_entreprises_pour_chaque_secteur:
            s+=ligne[i]
        resultat.append(s)

    # Sauvegarde dans excel
    colonne=["E","F","G","H","I","J","K"]
    ligne=[182,184,187,189,191,196,199,204,207,210,213,216,219,224,229,232,235,240,243,246,251,254,257,261,264]
    liste_variable=statistiques_ratios_duckdb(resultat)

    if cas_du_critere_controle_entreprise:
        adapter_libelles_ratios(fichier,f"Divisions{code_division}")
        print("debut de l'insertion")
        for i in range(len(liste_variable)):
            for j in range(len(ligne)):
                insert_in_excel(fichier,liste_variable[i][j],f"Divisions{code_division}",ligne[j],colonne[i])
        print("fin de l'insertion")
    else:
        adapter_libelles_ratios(fichier,prefixe_feuille+" "+f"{code_division}")
        print("debut de l'insertion")
        for i in range(len(liste_variable)):
            for j in range(len(ligne)):
                insert_in_excel(fichier,liste_variable[i][j],prefixe_feuille+" "+f"{code_division}",ligne[j],colonne[i])
        print("fin de l'insertion")

    






# =--------------------------------------------------------------------------------------------------F I N--------------------------------------------------------------------------------------------------------#




#_______________________________________________________________________PRODUCTION DES ENTREPRISES SELON LE SYSTEME DE CONTROLE _________________________________________________________________________#


def bilan_selon_controle_entreprise(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,type_controle:list):

    liste_scripts=['actif_fct_controle_entr.sql','passif_fct_controle_entr.sql']
    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_scripts,replace=['type_controle_entreprise',type_controle[1]])

    ### Déclaration des variables
    # Pour les actifs
    code_variable_actif=[ligne[0] for ligne in liste_resultats[0]]
    montant_brut_actif=[ligne[1] for ligne in liste_resultats[0]]
    montant_net_actif=[ligne[2] for ligne in liste_resultats[0]]
    # Pour les passifs
    code_variable_passif=[ligne[0] for ligne in liste_resultats[1]]
    montant_net_passif=[ligne[1] for ligne in liste_resultats[1]]

    def insertion_modification(variable:list,code_variable:list,fichier:xlwings.Book,id_colonne:str,id_ligne:list,choix:str):
        
        if choix=="actif":
            variable[code_variable.index("AP")]=variable[code_variable.index("AP")]+variable[code_variable.index("GA")]
            variable[code_variable.index("BB")]=variable[code_variable.index("BB")]+variable[code_variable.index("GB")]
            variable[code_variable.index("BI")]=variable[code_variable.index("BI")]+variable[code_variable.index("GC")]
            variable[code_variable.index("BS")]=variable[code_variable.index("BS")]+variable[code_variable.index("GD")]+variable[code_variable.index("GF")]
            variable[code_variable.index("BT")]=variable[code_variable.index("BT")]+variable[code_variable.index("GD")]+variable[code_variable.index("GF")]
            variable[code_variable.index("BZ")]=variable[code_variable.index("BZ")]+variable[code_variable.index("GZ")]
            # formule comptable
            variable[code_variable.index("AD")]=sum([variable[code_variable.index(ele)] for ele in ['AE','AF','AG','AH']])
            variable[code_variable.index("AI")]=sum([variable[code_variable.index(ele)] for ele in ['AJ','AK','AL','AM','AN']])
            variable[code_variable.index("AQ")]=sum([variable[code_variable.index(ele)] for ele in ['AR','AS']])
            variable[code_variable.index("AZ")]=sum([variable[code_variable.index(ele)] for ele in ['AI','AQ','AD','AP']])
            variable[code_variable.index("BG")]=sum([variable[code_variable.index(ele)] for ele in ['BH','BI','BJ']])
            variable[code_variable.index("BK")]=sum([variable[code_variable.index(ele)] for ele in ['BA','BB','BG']])
            variable[code_variable.index("BT")]=sum([variable[code_variable.index(ele)] for ele in ['BQ','BR','BS']])
            variable[code_variable.index("BZ")]=sum([variable[code_variable.index(ele)] for ele in ['AZ','BK','BT','BU']])
            variable=variable[:len(variable)-6]

        if choix=="passif":
                    
            variable[code_variable.index("CA")]=variable[code_variable.index("CA")]+variable[code_variable.index("HA")]
            variable[code_variable.index("CJ")]=variable[code_variable.index("CJ")]+variable[code_variable.index("HB")]
            variable[code_variable.index("DA")]=variable[code_variable.index("DA")]+variable[code_variable.index("HC")]
            variable[code_variable.index("DJ")]=variable[code_variable.index("DJ")]+variable[code_variable.index("HD")]
            variable[code_variable.index("DZ")]=variable[code_variable.index("DZ")]+variable[code_variable.index("HZ")]
            # formule comptable
            variable[code_variable.index("CP")]=sum([variable[code_variable.index(ele)] for ele in ['CA','CB','CD','CE','CF','CG','CH','CJ','CM','CL']])
            variable[code_variable.index("DD")]=sum([variable[code_variable.index(ele)] for ele in ['DA','DB','DC']])
            variable[code_variable.index("DF")]=sum([variable[code_variable.index(ele)] for ele in ['CP','DD']])
            variable[code_variable.index("DP")]=sum([variable[code_variable.index(ele)] for ele in ['DH','DI','DJ','DK','DM','DN']])
            variable[code_variable.index("DT")]=sum([variable[code_variable.index(ele)] for ele in ['DQ','DR']])
            variable[code_variable.index("DZ")]=sum([variable[code_variable.index(ele)] for ele in ['DV','DT','DP','DF']])
            variable=variable[:len(variable)-5]
        
        for i in range(len(variable)): # pour chaque colonne on parcour les données obtenues 
            insert_in_excel(fichier,variable[i],f"Divisions{type_controle[0]}",id_ligne[i],id_colonne)

    #  Actif
    id_ligne=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,69,70,71,72,73,74]
    insertion_modification(montant_brut_actif,code_variable_actif,fichier,"C",id_ligne,"actif")
    insertion_modification(montant_net_actif,code_variable_actif,fichier,"D",id_ligne,"actif")
    # Passif
    id_ligne=[46,47,48,49,50,51,52,53,54,55,56,57,58,59,60,61,62,63,64,65,66,67,68,70,71,72,73,74]
    insertion_modification(montant_net_passif,code_variable_passif,fichier,"J",id_ligne,"passif")

    print(f"bilan prêt pour la division {type_controle[0]}")


#__________________________________________________________________________fin de la fonction _________________________________________________________________________#


def  resultat_selon_controle_entreprise(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,type_controle:list):
    scripts=['resultat_fct_entr.sql']
    resultat_req=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts,replace=['type_controle_entreprise',type_controle[1]])

    # variables 
    code_variable=[ligne[0] for ligne in resultat_req[0]]
    montant_net=[ligne[1] for ligne in resultat_req[0]]

     # Les calcul (noraml +smt) définits dans le cahier de charges de la centrale des bilans
    a=montant_net[code_variable.index("KX")]-(montant_net[code_variable.index("JA")]+montant_net[code_variable.index("JB")]+montant_net[code_variable.index("JD")]+montant_net[code_variable.index("JF")]+montant_net[code_variable.index("JC")]+montant_net[code_variable.index("JE")])
    b=montant_net[code_variable.index("KX")]-(montant_net[code_variable.index("JA")]+montant_net[code_variable.index("JB")]+montant_net[code_variable.index("JD")]+montant_net[code_variable.index("JF")]+montant_net[code_variable.index("JE")])
    # c=montant_net[code_variable.index("KX")]-(montant_net[code_variable.index("JA")]+montant_net[code_variable.index("JB")]+montant_net[code_variable.index("JD")]+montant_net[code_variable.index("JF")])
    d=montant_net[code_variable.index("JE")]+montant_net[code_variable.index("JB")]+montant_net[code_variable.index("JF")]
    f=montant_net[code_variable.index("KA")]+montant_net[code_variable.index("KB")]
    e=f-montant_net[code_variable.index("JA")]+montant_net[code_variable.index("VA")]

    montant_net[code_variable.index("TA")]=montant_net[code_variable.index("TA")]+f
    montant_net[code_variable.index("RA")]=montant_net[code_variable.index("RA")]-montant_net[code_variable.index("JA")]
    montant_net[code_variable.index("RB")]=montant_net[code_variable.index("RB")]+montant_net[code_variable.index("VA")]
    montant_net[code_variable.index("XA")]=montant_net[code_variable.index("XA")]+e
    montant_net[code_variable.index("RI")]=montant_net[code_variable.index("RI")]-montant_net[code_variable.index("JD")]
    montant_net[code_variable.index("RJ")]=montant_net[code_variable.index("RJ")]-d
    montant_net[code_variable.index("XC")]=montant_net[code_variable.index("XC")]+b+montant_net[code_variable.index("VA")]
    montant_net[code_variable.index("RK")]=montant_net[code_variable.index("RK")]-montant_net[code_variable.index("JC")]
    montant_net[code_variable.index("XD")]=montant_net[code_variable.index("XD")]+a+montant_net[code_variable.index("VA")]
    montant_net[code_variable.index("RL")]=montant_net[code_variable.index("RL")]+montant_net[code_variable.index("VB")]-montant_net[code_variable.index("VC")]-montant_net[code_variable.index("JG")]
    montant_net[code_variable.index("XB")]=montant_net[code_variable.index("XB")]+f

    # cumul
    montant_net[code_variable.index("XA")]=sum([montant_net[code_variable.index(ele)] for ele in ['TA','RA','RB']])
    montant_net[code_variable.index("XB")]=sum([montant_net[code_variable.index(ele)] for ele in ['TA','TB','TC','TD']])
    montant_net[code_variable.index("XC")]=sum([montant_net[code_variable.index(ele)] for ele in ['XB','RA','RB','TE','TF','TG','TH','TI','RC','RD','RE','RF','RG','RH','RI','RJ']])
    montant_net[code_variable.index("XD")]=sum([montant_net[code_variable.index(ele)] for ele in ['XC','RK']])
    montant_net[code_variable.index("XE")]=sum([montant_net[code_variable.index(ele)] for ele in ['XD','TJ','RL']])
    montant_net[code_variable.index("XF")]=sum([montant_net[code_variable.index(ele)] for ele in ['TK','TL','TM','RM','RN']])
    montant_net[code_variable.index("XG")]=sum([montant_net[code_variable.index(ele)] for ele in ['XE','XF']])
    montant_net[code_variable.index("XH")]=sum([montant_net[code_variable.index(ele)] for ele in ['TN','TO','RO','RP']])
    montant_net[code_variable.index("XI")]=sum([montant_net[code_variable.index(ele)] for ele in ['XG','XH','RQ','RS']])

    code_ordonne=["TA","RA","RB","XA","TB","TC","TD","XB","TE","TF","TG","TH","TI","RC","RD","RE","RF","RG","RH",
     "RI","RJ","XC","RK","XD","TJ","RL","XE","TK","TL","TM","RM","RN","XF","XG","TN","TO","RO","RP","XH","RQ","RS","XI"]
    valeur_ord=[montant_net[code_variable.index(code_ordonne[i])] for i in range(len(code_ordonne))] # Prendre les valeurs dans l'ordre des réf donné dans le fichier excel (tableaux de 2018)
    valeur_ord.insert(0," ")
    data=pd.DataFrame({"Exercice N":valeur_ord})
    # save
    insert_in_excel(fichier,data,f"Divisions{type_controle[0]}",82,"I")
    print(f"Resultat prêt pour la division {type_controle[0]}")




#_____________________________________________________________________________________________________fin de la fonction _________________________________________________________________________#


def  tft_selon_controle_entreprise(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,type_controle:list):
    scripts=['tft_fct_entr.sql']
    resultat_req=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,scripts,replace=['type_controle_entreprise',type_controle[1]])
    # variables 
    code_variable=[ligne[0] for ligne in resultat_req[0]]
    valeur=[ligne[3] for ligne in resultat_req[0]]

    
    # cumul
    valeur[code_variable.index("V")]=sum([valeur[code_variable.index(ele)] for ele in ['FB','FC','FD','FE']])
    valeur[code_variable.index("ZB")]=sum([valeur[code_variable.index(ele)] for ele in ['FA','FB','FC','FD','FE']])
    valeur[code_variable.index("ZC")]=sum([valeur[code_variable.index(ele)] for ele in ['FF','FG','FH','FI','FJ']])
    valeur[code_variable.index("ZD")]=sum([valeur[code_variable.index(ele)] for ele in ['FK','FL','FM','FN']])
    valeur[code_variable.index("ZE")]=sum([valeur[code_variable.index(ele)] for ele in ['FO','FP','FQ']])
    valeur[code_variable.index("ZF")]=sum([valeur[code_variable.index(ele)] for ele in ['ZD','ZE']])
    valeur[code_variable.index("ZG")]=sum([valeur[code_variable.index(ele)] for ele in ['ZB','ZC','ZF']])
    valeur[code_variable.index("ZH")]=sum([valeur[code_variable.index(ele)] for ele in ['ZG','ZA']])
    
    code_ordonne=["ZA","FA","FB","FC","FD","FE","V","ZB","FF","FG","FH","FI","FJ","ZC","FK","FL","FM","FN","ZD","FO","FP","FQ","ZE","ZF","ZG","ZH"]
    valeur_ord=[valeur[code_variable.index(code_ordonne[i])] for i in range(len(code_ordonne))] # Prendre les valeurs dans l'ordre des réf donné dans le fichier excel (tableaux de synthèse 2018)

    id_ligne=[140,142,143,144,145,146,147,148,150,151,152,153,154,155,157,158,159,160,161,163,164,165,166,167,168,169] # V en 147, ZB en 148 ; 149 est le titre des investissements.
    for j in range(len(valeur_ord)):
        insert_in_excel(fichier,valeur_ord[j],f"Divisions{type_controle[0]}",id_ligne[j],"I")

    print(f"tft prêt pour la division {type_controle[0]}")



#_____________________________________________________________________________________________________fin de la fonction _________________________________________________________________________#


def  effectif_selon_controle_entreprise(serveur_name:str,user:str,password:str,bd_name:str,fichier:xlwings.Book,type_controle:list):

    liste_req=['eff_interne_fct_entr.sql','eff_externe_fct_entr.sql']

    liste_resultats=Acces_sql.lancement_scripts_sql(serveur_name,user,password,bd_name,liste_req,replace=['type_controle_entreprise',type_controle[1]])

    code_cat_interne=[ligne[0] for ligne in liste_resultats[0]]
    code_cat_externe=[ligne[0] for ligne in liste_resultats[1]]
    # L'effectif du personnel interne 
    M_nat=[ligne[1] for ligne in liste_resultats[0]]
    F_nat=[ligne[2] for ligne in liste_resultats[0]]
    M_uemoa=[ligne[3] for ligne in liste_resultats[0]]
    F_uemoa=[ligne[4] for ligne in liste_resultats[0]]
    F_hors_uemoa=[ligne[6] for ligne in liste_resultats[0]]
    M_hors_uemoa=[ligne[5] for ligne in liste_resultats[0]]
    total_eff_int=[ligne[7] for ligne in liste_resultats[0]]
    # Salaire du personnel interne 
    F_nat_sal=[ligne[9] for ligne in liste_resultats[0]]
    M_nat_sal=[ligne[8] for ligne in liste_resultats[0]]
    F_uemoa_sal=[ligne[11] for ligne in liste_resultats[0]]
    M_uemoa_sal=[ligne[10] for ligne in liste_resultats[0]]
    F_hors_uemoa_sal=[ligne[13] for ligne in liste_resultats[0]]
    M_hors_uemoa_sal=[ligne[12] for ligne in liste_resultats[0]]
    total_sal_int=[ligne[14] for ligne in liste_resultats[0]]

    # L'effectif et facture du personnel externe 
    
    M_nat_ext=[ligne[1] for ligne in liste_resultats[1]]
    F_nat_ext=[ligne[2] for ligne in liste_resultats[1]]
    F_uemoa_ext=[ligne[4] for ligne in liste_resultats[1]]
    M_uemoa_ext=[ligne[3] for ligne in liste_resultats[1]]
    F_hors_uemoa_ext=[ligne[6] for ligne in liste_resultats[1]]
    M_hors_uemoa_ext=[ligne[5] for ligne in liste_resultats[1]]
    total_eff_ext=[ligne[7] for ligne in liste_resultats[1]]
    fact_M=[ligne[8] for ligne in liste_resultats[1]]
    fact_F=[ligne[9] for ligne in liste_resultats[1]]

    

    effectif_salaire_interne_division=[M_nat,F_nat,M_uemoa,F_uemoa,M_hors_uemoa,F_hors_uemoa,total_eff_int,M_nat_sal,F_nat_sal,M_uemoa_sal,F_uemoa_sal,M_hors_uemoa_sal,F_hors_uemoa_sal,total_sal_int]
    
    s=[]
    
    for var in effectif_salaire_interne_division:
        var[code_cat_interne.index('YE')]=sum([var[code_cat_interne.index(ele)] for ele in ['YA','YB','YC','YD']])

        if var[code_cat_interne.index('YE')]==var[code_cat_interne.index('YF')]+var[code_cat_interne.index('YG')]:
            pass
        else:
            var[code_cat_interne.index('YF')]=var[code_cat_interne.index('YF')]+(var[code_cat_interne.index('YE')]-(var[code_cat_interne.index('YF')]+var[code_cat_interne.index('YG')]))
        s.append(var[code_cat_interne.index('YE')])

    id_ligne=[8,9,10,11,12,13,14]
    id_colonne=["C","D","E","F","G","H","I","R","S","T","U","V","W","Z"]

    for j in range(len(effectif_salaire_interne_division)):
        for i in range(7):
            insert_in_excel(fichier,effectif_salaire_interne_division[j][i],f"Divisions{type_controle[0]}",id_ligne[i],id_colonne[j])
    

    id_ligne=[20,21,22,23,24,25,26]
    id_colonne=["C","D","E","F","G","H","I","C","D","E","F","G","H","I"]
    for j in range(len(effectif_salaire_interne_division)):
        for i in range(7):
            insert_in_excel(fichier,effectif_salaire_interne_division[j][i],f"Divisions{type_controle[0]}",id_ligne[i],id_colonne[j])


    effectif_salaire_externe_division=[M_nat_ext,F_nat_ext,M_uemoa_ext,F_uemoa_ext,M_hors_uemoa_ext,F_hors_uemoa_ext,total_eff_ext,fact_M,fact_F]

    k=0
    for var in effectif_salaire_externe_division:
        var[code_cat_externe.index('YL')]=sum([var[code_cat_externe.index(ele)] for ele in ['YH','YI','YJ','YK']])

        if var[code_cat_externe.index('YL')]==var[code_cat_externe.index('YM')]+var[code_cat_externe.index('YN')]:
            pass
        else:
            var[code_cat_externe.index('YM')]=var[code_cat_externe.index('YM')]+(var[code_cat_externe.index('YL')]-(var[code_cat_externe.index('YM')]+var[code_cat_externe.index('YN')]))
        
        var[code_cat_externe.index('YO')]=var[code_cat_externe.index('YL')]+s[k]
        
        if var==fact_F or var==fact_M:
            var[code_cat_externe.index('YO')]=' '
        k+=1
        


    id_ligne=[31,32,33,34,35,36,37,38]
    id_colonne=["C","D","E","F","G","H","I","J","K"]
    for j in range(len(effectif_salaire_externe_division)):
        for i in range(len(id_ligne)):
            insert_in_excel(fichier,effectif_salaire_externe_division[j][i],f"Divisions{type_controle[0]}",id_ligne[i],id_colonne[j])

    print(f"effectif prêt pour la division {type_controle[0]}")
