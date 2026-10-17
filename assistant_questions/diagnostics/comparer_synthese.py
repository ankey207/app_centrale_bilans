"""Compare la production centrale aux requêtes SLayer, sans modifier leurs sources.

Lancer depuis le projet avec le Python de assistant_questions. Le moteur central
est exécuté dans son propre environnement. Ses écritures Excel sont capturées
dans un dictionnaire : aucun classeur n'est modifié ou exporté.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import io
import json
import math
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import time

PROJET = Path(__file__).resolve().parents[2]
DOSSIER = Path(__file__).resolve().parent
BASE = PROJET / "database/centrale_bilans_2024.duckdb"
STOCKAGE = PROJET / "assistant_questions/slayer_data/slayer.db"
MAQUETTE = PROJET / "Maquette Excel/modele_centrale_synthese.xlsx"

COLONNES = [
    "chiffre_affaires", "valeur_ajoutee", "excedent_brut_exploitation", "resultat_net",
    "total_bilan", "actif_immobilise", "immobilisations_incorporelles",
    "immobilisations_corporelles", "immobilisations_financieres", "actif_circulant",
    "stocks", "creances_clients", "tresorerie_actif", "capitaux_propres", "capital_social",
    "dettes_financieres", "ressources_stables", "passif_circulant", "tresorerie_passif",
    "total_passif", "fonds_de_roulement", "besoin_fonds_de_roulement",
    "capacite_autofinancement", "flux_tresorerie_operationnels",
    "flux_tresorerie_investissement", "flux_tresorerie_financement", "variation_tresorerie",
    "tresorerie_debut_exercice", "tresorerie_fin_exercice", "effectif_total",
    "effectif_interne", "effectif_exterieur", "effectif_permanent", "effectif_saisonnier",
    "masse_salariale", "charges_personnel", "impot_sur_resultat", "frais_financiers",
]


def empreinte(path):
    with path.open("rb") as fichier:
        return hashlib.file_digest(fichier, "sha256").hexdigest()


def ecrire_json(path, valeur):
    path.write_text(json.dumps(valeur, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf8")


def lire_json(path):
    return json.loads(path.read_text(encoding="utf8"))


def phase_centrale(sortie):
    sys.path.insert(0, str(PROJET / "APP"))
    import duckdb
    import pandas as pd
    from openpyxl.utils.cell import column_index_from_string, get_column_letter
    import module_centrale_bilan_web as centrale

    cellules = {}

    def inserer(fichier, data, feuille, ligne, colonne="A"):
        table = cellules.setdefault(feuille.lower(), {})
        if isinstance(data, pd.DataFrame):
            lignes = [list(data.columns), *data.itertuples(index=False, name=None)]
        elif isinstance(data, pd.Series):
            lignes = [[data.name], *[[x] for x in data.tolist()]]
        elif isinstance(data, list):
            lignes = data if data and isinstance(data[0], (list, tuple)) else [[x] for x in data]
        else:
            lignes = [[data]]
        for i, valeurs in enumerate(lignes):
            for j, valeur in enumerate(valeurs):
                if hasattr(valeur, "item"):
                    valeur = valeur.item()
                table[f"{get_column_letter(column_index_from_string(colonne) + j)}{ligne + i}"] = valeur

    class Plage:
        def __init__(self, feuille, adresse):
            self.feuille, self.adresse, self.api = feuille, adresse, self

        def Delete(self, *args):
            debut, fin = map(int, self.adresse.split(":"))
            table = cellules.setdefault(self.feuille.lower(), {})
            nouvelles = {}
            for adresse, valeur in table.items():
                col = adresse.rstrip("0123456789")
                ligne = int(adresse[len(col):])
                if debut <= ligne <= fin:
                    continue
                nouvelles[f"{col}{ligne - (fin-debut+1) if ligne > fin else ligne}"] = valeur
            cellules[self.feuille.lower()] = nouvelles

    class Feuille:
        def __init__(self, nom):
            self.nom = nom

        def range(self, adresse):
            return Plage(self.nom, adresse)

    class Feuilles:
        def __getitem__(self, nom):
            return Feuille(nom)

    class Capture:
        sheets = Feuilles()

    centrale.insert_in_excel = inserer
    blocs = ["effectif_salaire", "bilan", "resultat", "tft",
             "repartition_va_CaStockageProduit", "StructureBilan",
             "effectif_salaire_par_origine", "RepartitionEffectif",
             "Chiffre_affaire_resultat_net_repartition"]
    statut = {}
    with centrale.Acces_sql.session_sql():
        for nom in blocs:
            debut = time.perf_counter()
            with contextlib.redirect_stdout(io.StringIO()):
                try:
                    getattr(centrale, nom)(str(BASE), "", "", str(BASE), Capture())
                    statut[nom] = {"ok": True, "secondes": round(time.perf_counter()-debut, 3)}
                except Exception as err:
                    statut[nom] = {"ok": False, "erreur": f"{type(err).__name__}: {err}"}
            print(nom, statut[nom], flush=True)
    ecrire_json(sortie, {"duckdb": duckdb.__version__, "blocs": statut, "cellules": cellules})


async def phase_slayer(sortie):
    import duckdb
    from slayer.storage.sqlite_storage import SQLiteStorage
    from slayer.engine.query_engine import SlayerQueryEngine

    with tempfile.TemporaryDirectory(prefix="comparaison_slayer_") as temporaire:
        copie = Path(temporaire) / "slayer.db"
        lecture = sqlite3.connect(STOCKAGE.as_uri()+"?mode=ro", uri=True)
        destination = sqlite3.connect(copie)
        try:
            lecture.backup(destination)
        finally:
            destination.close()
            lecture.close()
        storage = SQLiteStorage(db_path=str(copie))
        engine = SlayerQueryEngine(storage=storage)
        mesures = [{"formula": f"sum({col})", "name": f"total_{col}"} for col in COLONNES]
        requetes = {
            "totaux": {"source_model": "indicateurs_entreprises", "measures": mesures},
            "activites": {"source_model": "indicateurs_entreprises", "measures": mesures,
                          "dimensions": ["entreprises.activite_code"]},
            "entreprises": {"source_model": "entreprises", "measures": ["nombre_entreprises"],
                            "dimensions": ["systeme_comptable"]},
            "ca_non_negatif": {"source_model": "indicateurs_entreprises",
                               "measures": [{"formula":"sum(chiffre_affaires)","name":"ca_repartition"},
                                            {"formula":"count(chiffre_affaires)","name":"entreprises_observees"}],
                               "filters": ["chiffre_affaires >= 0"]},
            "categories": {"source_model": "effectifs_par_categorie",
                           "dimensions": ["categorie_code", "personnel"],
                           "measures": [{"formula": "sum(effectif)", "name": "nombre"},
                                        {"formula": "sum(masse_salariale)", "name": "salaires"}]},
        }
        reponses = {"duckdb": duckdb.__version__, "requetes": requetes}
        try:
            for nom, requete in requetes.items():
                debut = time.perf_counter()
                resultat = await engine.execute(query=requete)
                reponses[nom] = [{cle.split(".")[-1]: v for cle, v in ligne.items()} for ligne in resultat.data]
                print("SLayer", nom, len(resultat.data), "lignes", round(time.perf_counter()-debut, 3), "s", flush=True)
        finally:
            await engine.aclose()
            engine.close()
        ecrire_json(sortie, reponses)


async def verifier_permanents(apres_corrections=False):
    """Cas demandé : salariés permanents nationaux et non nationaux."""
    from slayer.storage.sqlite_storage import SQLiteStorage
    from slayer.engine.query_engine import SlayerQueryEngine
    nationaux = "sum(nationaux_hommes) + sum(nationaux_femmes)"
    non_nationaux = "sum(uemoa_hommes) + sum(uemoa_femmes) + sum(hors_uemoa_hommes) + sum(hors_uemoa_femmes)"
    requete = {"source_model":"effectifs_par_categorie", "dimensions":["categorie_code","personnel"],
               "filters":["categorie_code IN ('YA','YB','YC','YD','YE','YF','YG','YH','YI','YJ','YK','YL','YM','YN')"],
               "measures":[{"formula":nationaux,"name":"nationaux"},
                           {"formula":non_nationaux,"name":"non_nationaux"},
                           {"formula":"sum(effectif)","name":"nombre_total"}]}
    with tempfile.TemporaryDirectory(prefix="audit_permanents_") as task_dir:
        copie=Path(task_dir)/"slayer.db"
        lecture=sqlite3.connect(STOCKAGE.as_uri()+"?mode=ro",uri=True)
        destination=sqlite3.connect(copie)
        try:
            lecture.backup(destination)
        finally:
            destination.close()
            lecture.close()
        engine=SlayerQueryEngine(storage=SQLiteStorage(db_path=str(copie)))
        try:
            r=await engine.execute(query=requete)
            lignes=[{k.split(".")[-1]:v for k,v in row.items()} for row in r.data]
        finally:
            await engine.aclose()
            engine.close()
    cellules=lire_json(DOSSIER/"resultats_centrale.json")["cellules"]["effectifsalaire"]
    comparaisons=[]
    for ligne in lignes:
        if ligne["categorie_code"] not in ("YF","YM"):
            continue
        row=15 if ligne["categorie_code"]=="YF" else 42
        for groupe,cols in [("nationaux","CD"),("non_nationaux","EFGH"),("nombre_total","I")]:
            central=sum(cellules.get(f"{c}{row}",0) for c in cols)
            comparaisons.append({"categorie":ligne["categorie_code"],"personnel":ligne["personnel"],
                                "groupe":groupe,"cellules":[f"{c}{row}" for c in cols],
                                "centrale":central,"slayer":ligne[groupe],"ecart_slayer_moins_centrale":ligne[groupe]-central})
    par_categorie={x["categorie_code"]:x for x in lignes}
    for comparaison in comparaisons:
        interne=comparaison["categorie"]=="YF"
        details=("YA","YB","YC","YD") if interne else ("YH","YI","YJ","YK")
        saisonniers="YG" if interne else "YN"
        groupe=comparaison["groupe"]
        detail=sum(par_categorie[c][groupe] or 0 for c in details)
        saisonnier=par_categorie[saisonniers][groupe] or 0
        comparaison.update({"somme_categories_detail":detail,"saisonniers_declares":saisonnier,
                            "permanents_reconstitues":detail-saisonnier,
                            "cause_verifiee":math.isclose(comparaison["centrale"],detail-saisonnier,abs_tol=.01)})
    resultat={"question":"nombre de salariés permanents nationaux et non nationaux", "requete":requete,
              "categories_source":lignes, "comparaisons":comparaisons}
    ecrire_json(DOSSIER/"permanents.json", resultat)
    if apres_corrections:
        for c in comparaisons:
            c["concordance"]=math.isclose(c["centrale"],c["slayer"],rel_tol=0,abs_tol=.01)
            c.pop("cause_verifiee",None)
        ecrire_json(DOSSIER/"permanents.json",resultat)
        print(json.dumps(resultat,ensure_ascii=False,indent=2))
        if any(not c["concordance"] for c in comparaisons):
            raise AssertionError("Les permanents declares ne concordent pas")
        return
    print(json.dumps(resultat,ensure_ascii=False,indent=2))
    if any(not c["cause_verifiee"] for c in comparaisons):
        raise AssertionError("L'ajustement des permanents n'explique pas toutes les différences")


def comparer():
    centrale, chat = lire_json(DOSSIER/"resultats_centrale.json"), lire_json(DOSSIER/"resultats_slayer.json")
    cellules, totaux = centrale["cellules"], chat["totaux"][0]
    cas = []

    def ajouter(libelle, feuille, cellule, indicateur, valeur=None, valeur_slayer=None):
        central = cellules[feuille.lower()].get(cellule) if cellule else valeur
        slayer = totaux["total_"+indicateur] if valeur_slayer is None else valeur_slayer
        egal = central is not None and slayer is not None and math.isclose(central, slayer, rel_tol=0, abs_tol=.02)
        cas.append({"cas": libelle, "feuille": feuille, "cellule": cellule, "indicateur": indicateur,
                    "centrale": central, "slayer": slayer, "ecart_slayer_moins_centrale": slayer-central if central is not None and slayer is not None else None,
                    "concordance": egal})

    for nom, cellule, indicateur in [
        ("Chiffre d'affaires", "F14", "chiffre_affaires"), ("Valeur ajoutée", "F28", "valeur_ajoutee"),
        ("EBE", "F30", "excedent_brut_exploitation"), ("Résultat net", "F48", "resultat_net")]:
        ajouter(nom, "CompteResultat", cellule, indicateur)
    for nom, cellule, indicateur in [
        ("Immobilisations incorporelles", "D7", "immobilisations_incorporelles"),
        ("Immobilisations corporelles", "D12", "immobilisations_corporelles"),
        ("Immobilisations financières", "D19", "immobilisations_financieres"),
        ("Actif immobilisé", "D22", "actif_immobilise"), ("Actif circulant", "D29", "actif_circulant"),
        ("Trésorerie actif", "D34", "tresorerie_actif"), ("Total bilan actif", "D36", "total_bilan"),
        ("Capital social", "H7", "capital_social"), ("Capitaux propres", "H17", "capitaux_propres"),
        ("Ressources stables", "H22", "ressources_stables"), ("Total bilan passif", "H36", "total_passif")]:
        ajouter(nom, "Bilan", cellule, indicateur)
    for nom, cellule, indicateur in [
        ("CAF", "E9", "capacite_autofinancement"), ("Flux opérationnels", "E15", "flux_tresorerie_operationnels"),
        ("Flux investissement", "E22", "flux_tresorerie_investissement"),
        ("Flux financement", "E34", "flux_tresorerie_financement"), ("Variation trésorerie", "E35", "variation_tresorerie")]:
        ajouter(nom, "TFT", cellule, indicateur)
    for nom, cellule, indicateur in [
        ("Effectif interne", "I14", "effectif_interne"), ("Effectif extérieur", "I41", "effectif_exterieur"),
        ("Effectif total", "I44", "effectif_total"), ("Effectif permanent interne", "I15", "effectif_permanent"),
        ("Masse salariale interne", "I29", "masse_salariale")]:
        ajouter(nom, "EffectifSalaire", cellule, indicateur)
    for feuille, colonne, indicateur in [
        ("CaStockageProduit", "H", "chiffre_affaires"), ("RepartionVA", "N", "valeur_ajoutee"),
        ("RepartionVA", "L", "resultat_net"), ("StructureBilan", "B", "actif_immobilise"),
        ("StructureBilan", "D", "ressources_stables"), ("StructureBilan", "G", "fonds_de_roulement")]:
        valeur = sum(v for a, v in cellules[feuille.lower()].items()
                     if a.rstrip("0123456789")==colonne and isinstance(v, (float, int)))
        ajouter("Somme des activités : "+indicateur, feuille, None, indicateur, valeur)
    for feuille, indicateur in [("RepartitionEffectif", "effectif_total"),
                                ("RepartitionResultat", "resultat_net"),
                                ("RepartitionCa", "chiffre_affaires")]:
        table = cellules[feuille.lower()]
        valeur = 0
        for col_moyenne, col_nombre in zip("BDFHJLNP", "CEGIKMOQ"):
            for adresse, moyenne in table.items():
                if adresse.rstrip("0123456789") != col_moyenne or not isinstance(moyenne, (int, float)):
                    continue
                nombre = table.get(col_nombre+adresse[len(col_moyenne):])
                if isinstance(nombre, (int,float)):
                    valeur += moyenne*nombre
        if feuille=="RepartitionCa":
            ajouter("Total reconstitué : CA non négatif", feuille, None, indicateur, valeur,
                    chat["ca_non_negatif"][0]["ca_repartition"])
        else:
            ajouter("Total reconstitué : moyenne × nombre", feuille, None, indicateur, valeur)
    populations = {x["systeme_comptable"]: x["nombre_entreprises"] for x in chat["entreprises"]}
    for libelle, cellule, valeur in [("Toutes les entreprises", "D2", sum(populations.values())),
                                     ("Entreprises NORMAL", "D3", populations["NORMAL"]),
                                     ("Entreprises SMT", "D4", populations["SMT"])]:
        ajouter(libelle, "Bilan", cellule, "nombre_entreprises", valeur_slayer=valeur)
    ecrire_json(DOSSIER/"comparaisons.json", cas)
    for c in cas:
        print(json.dumps(c, ensure_ascii=False))


def expliquer_divergences():
    """Réconcilie les différences avec les postes et catégories sous-jacents."""
    import duckdb
    sys.path.insert(0, str(PROJET/"assistant_questions"))
    import configurer_slayer as definitions

    lecture = sqlite3.connect(STOCKAGE.as_uri()+"?mode=ro", uri=True)
    try:
        modeles = {nom: json.loads(data) for nom, data in lecture.execute("SELECT name,data FROM models")}
    finally:
        lecture.close()
    con = duckdb.connect(str(BASE), read_only=True)

    def resultats(sql):
        r = con.execute(sql)
        return [dict(zip([c[0] for c in r.description], ligne)) for ligne in r.fetchall()]

    def somme(*codes):
        return "("+" + ".join(f'coalesce(p."{c}",0)' for c in codes)+")"

    try:
        print("Diagnostic : résultat net et systèmes", flush=True)
        con.execute("CREATE TEMP TABLE audit_ind AS SELECT identifiant, chiffre_affaires, resultat_net, effectif_total, effectif_interne, effectif_exterieur FROM ("+modeles["indicateurs_entreprises"]["sql"]+")")
        con.execute("CREATE TEMP TABLE audit_ent AS SELECT identifiant, systeme_comptable FROM ("+modeles["entreprises"]["sql"]+")")
        codes = sorted({"AI","AJ","AK","AL","AM","AN","BG","BH","BI","BJ","BK","BA","BB",
                        "AZ","AD","AP","AQ","BZ","BT","BU","XI","KX","VA","VB","VC","JG",
                        "JA","JB","JC","JD","JE","JF","HB"})
        pivot = ", ".join(f"sum(net) FILTER (WHERE REF_LIG='{c}') AS \"{c}\"" for c in codes)
        liste_codes = ",".join("'"+c+"'" for c in codes)
        print("Diagnostic : postes nécessaires", flush=True)
        con.execute(f"CREATE TEMP TABLE audit_pivot AS SELECT GREF_REGCOM AS identifiant, {pivot} FROM ({definitions.LIGNES_ETATS}) WHERE REF_LIG IN ({liste_codes}) GROUP BY 1")
        corpus = "audit_ind i JOIN audit_ent e USING(identifiant) LEFT JOIN audit_pivot p USING(identifiant)"
        bilans = {}
        print("Diagnostic : écarts du bilan", flush=True)
        for nom, parent, enfants in [
            ("AI_vs_detail_corporel", "AI", ["AJ","AK","AL","AM","AN"]),
            ("BG_vs_detail_creances", "BG", ["BH","BI","BJ"]),
            ("BK_vs_sous_totaux", "BK", ["BA","BB","BG"]),
            ("AZ_vs_sous_totaux", "AZ", ["AD","AI","AP","AQ"]),
            ("BZ_vs_sous_totaux", "BZ", ["AZ","BK","BT","BU"]),
        ]:
            delta = somme(parent)+" - "+somme(*enfants)
            bilans[nom] = resultats(f"SELECT count(*) FILTER(WHERE abs({delta})>.01) AS entreprises_en_ecart, sum({delta}) AS ecart_declare_moins_detail FROM {corpus}")[0]

        rn_smt = somme("KX","VA","VB")+" - "+somme("JA","JB","JC","JD","JE","JF","VC","JG")
        historique = somme("XI")+" + "+rn_smt
        rn = resultats(f"""
            SELECT e.systeme_comptable,
                CASE WHEN p."HB" IS NOT NULL THEN 'HB disponible' ELSE 'HB absent' END AS bilan_smt,
                CASE WHEN p."KX" IS NOT NULL THEN 'KX disponible' ELSE 'KX absent' END AS recettes_smt,
                count(*) FILTER(WHERE abs(coalesce(i.resultat_net,0)-({historique}))>.01) AS entreprises_en_ecart,
                sum(coalesce(i.resultat_net,0)-({historique})) AS ecart_chat_moins_ancienne_formule
            FROM {corpus} GROUP BY 1,2,3 ORDER BY 1,2,3
        """)
        effet_absence = resultats(f"SELECT sum({historique}) AS rn_ancienne_formule, sum(i.resultat_net) AS rn_slayer FROM {corpus}")[0]

        categories = [
            ("effectif_interne", "effectif_interne_salaire", "TOT_EFECT_INT", "YE", ["YA","YB","YC","YD"]),
            ("effectif_exterieur", "effectif_externe_facture", "TOT_EFECT_EXT", "YL", ["YH","YI","YJ","YK"]),
            ("masse_salariale", "effectif_interne_salaire", "TOT_SAL", "YE", ["YA","YB","YC","YD"]),
        ]
        effectifs = {}
        print("Diagnostic : catégories d'effectifs", flush=True)
        for nom, table, colonne, total, detail in categories:
            expr = definitions.num(colonne)
            liste = ",".join("'"+c+"'" for c in detail)
            if nom == "masse_salariale":
                composants = ["SAL_NAT_M", "SAL_NAT_F", "SAL_UEMOA_M", "SAL_UEMOA_F", "SAL_HORS_UEMOA_M", "SAL_HORS_UEMOA_F"]
            else:
                suffixe = "INT" if nom=="effectif_interne" else "EXT"
                composants = [f"EFECT_{origine}_{sexe}_{suffixe}" for origine in ["NAT","UEMOA","HORS_UEMOA"] for sexe in ["M","F"]]
            detail_composants = " + ".join("coalesce(("+definitions.num(c)+"),0)" for c in composants)
            effectifs[nom] = resultats(f"""
                WITH x AS (
                    SELECT GREF_REGCOM, sum({expr}) FILTER(WHERE COD_CAT='{total}') AS declare,
                           sum({expr}) FILTER(WHERE COD_CAT IN ({liste})) AS reconstitue,
                           sum({detail_composants}) FILTER(WHERE COD_CAT IN ({liste})) AS detail_composants
                    FROM (SELECT DISTINCT * FROM {table}) GROUP BY 1
                ) SELECT sum(x.declare) AS declare, sum(x.reconstitue) AS detail,
                    sum(coalesce(x.declare,0)-coalesce(x.reconstitue,0)) AS ecart,
                    count(*) FILTER(WHERE abs(coalesce(x.declare,0)-coalesce(x.reconstitue,0))>.01) AS entreprises_en_ecart,
                    sum(detail_composants) AS detail_origines_sexes,
                    sum(coalesce(x.reconstitue,0)-coalesce(x.detail_composants,0)) AS ecart_detail_et_origines,
                    count(*) FILTER(WHERE abs(coalesce(x.reconstitue,0)-coalesce(x.detail_composants,0))>.01) AS entreprises_detail_origines_en_ecart
                FROM x JOIN audit_ent e ON x.GREF_REGCOM=e.identifiant
            """)[0]
        echantillon = resultats(f"SELECT sum(i.effectif_total) AS yo, sum(coalesce(i.effectif_interne,0)+coalesce(i.effectif_exterieur,0)) AS ye_plus_yl FROM {corpus}")[0]
        ca_negatifs = resultats("""SELECT count(*) FILTER(WHERE chiffre_affaires<0) AS entreprises_ca_negatif,
            sum(chiffre_affaires) FILTER(WHERE chiffre_affaires<0) AS ca_negatif,
            sum(chiffre_affaires) FILTER(WHERE chiffre_affaires>=0) AS ca_repartition
            FROM audit_ind""")[0]
        conversions = {}
        for table, colonne in [("actif","MNT_NET_EXO"),("passif","MNT_NET_EXO"),("resultat","MNT_NET_EXO"),("tft","MNT_EXO")]:
            robuste = definitions.num(colonne)
            historique_num = f"coalesce(try_cast(trim(replace({colonne}, ' ', '')) AS double), 0)"
            conversions[table] = resultats(f"SELECT count(*) FILTER(WHERE abs(coalesce(({robuste}),0)-({historique_num}))>.01) AS montants_differents FROM {table}")[0]
        ecarts_modeles = [m.name for m in definitions.modeles() if m.sql != modeles[m.name]["sql"]]
        explications = {"bilans":bilans, "resultat_net":rn, "totaux_rn":effet_absence,
                        "effectifs":effectifs, "effectif_total":echantillon,
                        "chiffres_affaires_negatifs":ca_negatifs,
                        "conversions":conversions, "modeles_sql_differents_du_code":ecarts_modeles}
        cas = lire_json(DOSSIER/"comparaisons.json")
        def trouver(feuille, cellule):
            return next(c for c in cas if c["feuille"]==feuille and c["cellule"]==cellule)
        controles = []
        def controle(nom, observe, explique):
            controles.append({"controle":nom, "observe":observe, "explique":explique,
                              "reussi":math.isclose(observe, explique, rel_tol=0, abs_tol=.1)})
        controle("Écart du total bilan expliqué par AI, BG et BK",
                 trouver("Bilan","D36")["ecart_slayer_moins_centrale"],
                 sum(bilans[c]["ecart_declare_moins_detail"] for c in ["AI_vs_detail_corporel","BG_vs_detail_creances","BK_vs_sous_totaux"]))
        controle("Ancienne formule RN égale au CompteResultat",
                 trouver("CompteResultat","F48")["centrale"], effet_absence["rn_ancienne_formule"])
        controle("Écart RN expliqué par le traitement des SMT",
                 trouver("CompteResultat","F48")["ecart_slayer_moins_centrale"],
                 sum(x["ecart_chat_moins_ancienne_formule"] for x in rn))
        controle("Écart effectif total expliqué par YE et YL",
                 trouver("EffectifSalaire","I44")["ecart_slayer_moins_centrale"],
                 effectifs["effectif_interne"]["ecart"]+effectifs["effectif_exterieur"]["ecart"])
        controle("Masse salariale centrale égale aux catégories et origines détaillées",
                 trouver("EffectifSalaire","I29")["centrale"], effectifs["masse_salariale"]["detail_origines_sexes"])
        controle("Écart salarial expliqué par les totaux et le détail des origines",
                 trouver("EffectifSalaire","I29")["ecart_slayer_moins_centrale"],
                 effectifs["masse_salariale"]["ecart"]+effectifs["masse_salariale"]["ecart_detail_et_origines"])
        controle("CA négatif explique l'écart de périmètre de RepartitionCa",
                 ca_negatifs["ca_repartition"]-lire_json(DOSSIER/"resultats_slayer.json")["totaux"][0]["total_chiffre_affaires"],
                 -ca_negatifs["ca_negatif"])
        explications["controles_explications"] = controles
        ecrire_json(DOSSIER/"explications.json",explications)
        print(json.dumps(explications, ensure_ascii=False, indent=2))
        if any(not c["reussi"] for c in controles):
            raise AssertionError("Une différence n'est pas entièrement expliquée ; consulter explications.json")
    finally:
        con.close()


def main():
    global DOSSIER
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--centrale", action="store_true")
    parser.add_argument("--comparer", action="store_true")
    parser.add_argument("--expliquer", action="store_true")
    parser.add_argument("--permanents", action="store_true")
    parser.add_argument("--apres-corrections", action="store_true",
                        help="Conserve le diagnostic initial et controle les concordances apres correction")
    parser.add_argument("--resultat-seul", action="store_true",
                        help="Valide la regle RN issue uniquement de resultat, dans un dossier distinct")
    parser.add_argument("--kzc", action="store_true",
                        help="Valide RN NORMAL XI et SMT KZC, sans reconstitution")
    args = parser.parse_args()
    if args.resultat_seul or args.kzc:
        args.apres_corrections=True
    if args.apres_corrections:
        DOSSIER=DOSSIER/("rn_kzc" if args.kzc else "rn_resultat_seul" if args.resultat_seul else "apres_corrections")
        DOSSIER.mkdir(exist_ok=True)
    if args.centrale:
        phase_centrale(DOSSIER/"resultats_centrale.json")
        return
    if args.comparer:
        comparer()
        return
    if args.expliquer:
        expliquer_divergences()
        return
    if args.permanents:
        asyncio.run(verifier_permanents(args.apres_corrections))
        return
    chemins = [BASE, STOCKAGE, MAQUETTE, *sorted((PROJET/"APP").rglob("*.py")), *sorted((PROJET/"APP/sql").glob("*.sql"))]
    avant = {str(p.relative_to(PROJET)): empreinte(p) for p in chemins}
    python_centrale = PROJET/".venv/Scripts/python.exe"
    subprocess.run([str(python_centrale), "-X", "utf8", "-B", str(Path(__file__)), "--centrale"]+(["--kzc"] if args.kzc else ["--resultat-seul"] if args.resultat_seul else ["--apres-corrections"] if args.apres_corrections else []), check=True)
    asyncio.run(phase_slayer(DOSSIER/"resultats_slayer.json"))
    comparer()
    # Un processus distinct évite les différences d'options entre le connecteur
    # SQLAlchemy de SLayer et la connexion DuckDB native utilisée pour l'analyse.
    if not args.apres_corrections:
        subprocess.run([sys.executable, "-X", "utf8", "-B", str(Path(__file__)), "--expliquer"], check=True)
    asyncio.run(verifier_permanents(args.apres_corrections))
    if args.apres_corrections:
        cas=lire_json(DOSSIER/"comparaisons.json")
        if any(not c["concordance"] for c in cas):
            raise AssertionError("Au moins une comparaison reste divergente")
        print(f"Concordances apres correction : {len(cas)} indicateurs et 6 ventilations des permanents")
    apres = {str(p.relative_to(PROJET)): empreinte(p) for p in chemins}
    modifications = [p for p in avant if avant[p]!=apres[p]]
    ecrire_json(DOSSIER/"verification_sources.json", {"sources_controlees":len(avant), "sources_modifiees":modifications})
    if modifications:
        raise RuntimeError("Sources modifiées pendant le diagnostic : "+", ".join(modifications))


if __name__ == "__main__":
    main()
