"""Contrats de production : les déclarations ne sont pas redressées implicitement."""

import contextlib
import io
import unittest
from pathlib import Path

import test_centrale_calculs as fixtures
from test_centrale_calculs import duckdb, moteur


class ConcordanceDeclarations(unittest.TestCase):
    setUp = fixtures.CalculsTest.setUp
    enterprise = fixtures.CalculsTest.enterprise
    book = fixtures.CalculsTest.book
    run_function = fixtures.CalculsTest.run_function
    ratios = fixtures.CalculsTest.ratios

    def effectifs(self):
        with duckdb.connect(self.database) as con:
            for cat in "YA YB YC YD YE YF YG YH YI YJ YK YL YM YN YO".split():
                con.execute("INSERT INTO ligne_cat_prof (COD_CAT) VALUES (?)",[cat])
            for cat, effectif, national, salaire in [
                ("YA", 5, 5, 100), ("YB", 5, 5, 100), ("YC", 5, 5, 100),
                ("YD", 5, 5, 100), ("YE", 30, 25, 1000),
                ("YF", 25, 22, 800), ("YG", 5, 3, 200),
            ]:
                con.execute("""INSERT INTO effectif_interne_salaire
                    (GREF_REGCOM,COD_CAT,TOT_EFECT_INT,TOT_SAL,EFECT_NAT_M_INT,
                     EFECT_NAT_F_INT,EFECT_UEMOA_M_INT,EFECT_UEMOA_F_INT,
                     EFECT_HORS_UEMOA_M_INT,EFECT_HORS_UEMOA_F_INT,
                     SAL_NAT_M,SAL_NAT_F,SAL_UEMOA_M,SAL_UEMOA_F,SAL_HORS_UEMOA_M,SAL_HORS_UEMOA_F)
                    VALUES ('E1',?,?,?,?,'0',?,'0','0','0','50','0','0','0','0','0')""",
                    [cat,str(effectif),str(salaire),str(national),str(effectif-national)])
            for cat, effectif in [("YH",1),("YI",1),("YJ",1),("YK",1),
                                  ("YL",10),("YM",8),("YN",2),("YO",40)]:
                con.execute("""INSERT INTO effectif_externe_facture
                    (GREF_REGCOM,COD_CAT,TOT_EFECT_EXT,EFECT_NAT_M_EXT,EFECT_NAT_F_EXT,
                     EFECT_UEMOA_M_EXT,EFECT_UEMOA_F_EXT,EFECT_HORS_UEMOA_M_EXT,
                     EFECT_HORS_UEMOA_F_EXT,FACT_M,FACT_F)
                    VALUES ('E1',?,?,?,'0','0','0','0','0','0','0')""",[cat,str(effectif),str(effectif)])

    def synthese_effectifs(self):
        self.effectifs()
        book=self.book("EffectifSalaire")
        self.run_function(moteur.effectif_salaire,book)
        return book.workbook.active

    def test_permanents_nationaux_ne_sont_pas_ajustes_depuis_les_qualifications(self):
        s=self.synthese_effectifs()
        self.assertEqual(s["C15"].value+s["D15"].value,22)
        self.assertEqual(sum(s[f"{c}15"].value for c in "EFGH"),3)
        self.assertEqual(s["I15"].value,25)

    def test_totaux_ye_yl_yo_conservent_les_declarations(self):
        s=self.synthese_effectifs()
        self.assertEqual([s[c].value for c in ("I14","I41","I44")],[30,10,40])

    def test_masse_salariale_reste_tot_sal_ye(self):
        self.assertEqual(self.synthese_effectifs()["I29"].value,1000)

    def bilan_fixture(self):
        actif="AD AE AF AG AH AI AJ AK AL AM AN AP AQ AR AS AZ BA BB BG BH BI BJ BK BQ BR BS BT BU BZ GA GB GC GD GF GZ".split()
        passif="CA CB CD CE CF CG CH CJ CL CM CP DA DB DC DD DF DH DI DJ DK DM DN DP DQ DR DT DV DZ HA HB HC HD HZ".split()
        with duckdb.connect(self.database) as con:
            for table,codes,ref_table in [("actif",actif,"ligne_actifs"),("passif",passif,"ligne_passifs")]:
                for code in codes:
                    con.execute(f"INSERT INTO {ref_table} (REF_LIG) VALUES (?)",[code])
                    con.execute(f"INSERT INTO {table} (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1',?,'0')",[code])
            con.execute("UPDATE actif SET MNT_NET_EXO='999' WHERE REF_LIG='AI'")
            con.execute("UPDATE actif SET MNT_NET_EXO='1' WHERE REF_LIG='AJ'")
            con.execute("UPDATE actif SET MNT_NET_EXO='2000' WHERE REF_LIG='BZ'")

    def test_bilan_conserve_ai_declare_quand_le_detail_est_incoherent(self):
        self.bilan_fixture()
        book=self.book("Bilan")
        self.run_function(moteur.bilan,book)
        self.assertEqual(book.workbook.active["D12"].value,999)

    def test_bilan_conserve_total_bz_declare(self):
        self.bilan_fixture()
        book=self.book("Bilan")
        self.run_function(moteur.bilan,book)
        self.assertEqual(book.workbook.active["D36"].value,2000)

    def resultat_fixture(self):
        codes="TA RA RB XA TB TC TD XB TE TF TG TH TI RC RD RE RF RG RH RI RJ XC RK XD TJ RL XE TK TL TM RM RN XF XG TN TO RO RP XH RQ RS XI KA KB KX VA VB VC JA JB JC JD JE JF JG".split()
        with duckdb.connect(self.database) as con:
            self.enterprise(con,"E2")
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT' WHERE GREF_REGCOM='E2'")
            for code in codes:
                con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1',?,'0')",[code])
            con.execute("UPDATE resultat SET MNT_NET_EXO='30' WHERE REF_LIG='XI'")
            con.execute("UPDATE resultat SET MNT_NET_EXO='100' WHERE REF_LIG IN ('TA','XB','XC')")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E2','HB','7')")
            con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E2','KX','50'),('E2','KZC','13')")

    def test_compte_resultat_utilise_uniquement_table_resultat(self):
        self.resultat_fixture()
        book=self.book("CompteResultat")
        self.run_function(moteur.resultat,book)
        self.assertEqual(book.workbook.active["F48"].value,43)

    def test_repartition_va_respecte_la_meme_regle_rn(self):
        self.resultat_fixture()
        book=self.book("RepartionVA")
        book.workbook.create_sheet("CaStockageProduit")
        self.run_function(moteur.repartition_va_CaStockageProduit,book)
        self.assertEqual(book.workbook["RepartionVA"]["L9"].value,43)

    def test_bilan_total_absent_reste_indisponible_meme_si_detail_present(self):
        self.bilan_fixture()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE actif SET MNT_NET_EXO=NULL WHERE REF_LIG='AI'")
        book=self.book("Bilan")
        self.run_function(moteur.bilan,book)
        self.assertEqual(book.workbook.active["D12"].value,"N/A")

    def test_effectif_total_absent_ne_devient_pas_zero(self):
        self.effectifs()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE effectif_interne_salaire SET TOT_EFECT_INT=NULL WHERE COD_CAT='YE'")
        book=self.book("EffectifSalaire")
        self.run_function(moteur.effectif_salaire,book)
        self.assertEqual(book.workbook.active["I14"].value,"N/A")

    def test_alertes_signalent_les_contradictions_sans_changer_la_source(self):
        import declarations_comptables as declarations
        self.effectifs()
        self.bilan_fixture()
        if not hasattr(declarations,"inspecter_coherence_declarations"):
            self.fail("Le controle des declarations incoherentes doit etre implemente")
        avant=Path(self.database).read_bytes()
        alertes=declarations.inspecter_coherence_declarations(self.database)
        familles={a["type"] for a in alertes}
        self.assertTrue({"effectifs","salaires","bilan"} <= familles)
        self.assertEqual(Path(self.database).read_bytes(),avant)

    def test_hb_zero_ne_remplace_pas_le_resultat_smt(self):
        self.resultat_fixture()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE passif SET MNT_NET_EXO='0' WHERE REF_LIG='HB'")
        book=self.book("CompteResultat")
        self.run_function(moteur.resultat,book)
        self.assertEqual(book.workbook.active["F48"].value,43)

    def test_permanents_controle_conservent_les_declarations(self):
        self.effectifs()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET CTROL_ENT='ENTITE SOUS CONTROLE PRIVE NATIONAL'")
        book=self.book("DivisionsEntrepriseNational")
        self.run_function(moteur.effectif_selon_controle_entreprise,book,["EntrepriseNational","ENTREPRISE SOUS CONTROLE PRIVE NATIONAL"])
        s=book.workbook.active
        self.assertEqual(s["C13"].value+s["D13"].value,22)
        self.assertEqual([s[c].value for c in ("I12","I13","I35","I36","I38")],[30,25,10,8,40])

    def test_activite_total_absent_reste_na_et_permanents_declares(self):
        self.effectifs()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE effectif_interne_salaire SET TOT_EFECT_INT=NULL WHERE COD_CAT='YE'")
        book=self.book("ACTIVITE A010101")
        self.run_function(moteur.effectif_salaire_secteur,book,["A010101"])
        self.assertEqual(book.workbook.active["I12"].value,"N/A")
        self.assertEqual(book.workbook.active["I13"].value,25)

    def test_bilan_controle_smt_seul_garde_total_declare(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT',CTROL_ENT='ENTITE SOUS CONTROLE PRIVE NATIONAL'")
            for table,ref,amount in [("actif","GA",15),("actif","GZ",70),("passif","HA",30),("passif","HZ",70)]:
                con.execute(f"INSERT INTO {'ligne_actifs' if table=='actif' else 'ligne_passifs'} (REF_LIG) VALUES (?)",[ref])
                con.execute(f"INSERT INTO {table} (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1',?,?)",[ref,str(amount)])
        book=self.book("DivisionsEntrepriseNational")
        self.run_function(moteur.bilan_selon_controle_entreprise,book,["EntrepriseNational","ENTREPRISE SOUS CONTROLE PRIVE NATIONAL"])
        self.assertEqual(book.workbook.active["D74"].value,70)
        self.assertEqual(book.workbook.active["J74"].value,70)

    def test_rn_smt_sans_compte_resultat_est_na_meme_avec_hb(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT',CTROL_ENT='ENTITE SOUS CONTROLE PRIVE NATIONAL'")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HB','7')")
        for fonction,feuille,args,cellule in [
            (moteur.resultat,"CompteResultat",[],"F48"),
            (moteur.resultat_secteur,"ACTIVITE A010101",[["A010101"]],"I125"),
            (moteur.resultat_selon_controle_entreprise,"DivisionsEntrepriseNational",[["EntrepriseNational","ENTREPRISE SOUS CONTROLE PRIVE NATIONAL"]],"I125"),
        ]:
            with self.subTest(production=fonction.__name__):
                book=self.book(feuille)
                self.run_function(fonction,book,*args)
                self.assertEqual(book.workbook.active[cellule].value,"N/A")

    def test_division_agrege_valeurs_observees_sans_inventer_total_absent(self):
        from unittest.mock import patch
        self.effectifs()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE effectif_interne_salaire SET TOT_EFECT_INT=NULL WHERE COD_CAT='YE'")
        book=self.book("DIVISION A01")
        with patch.object(moteur,"ouvrir_fichier_excel",return_value=book),patch.object(moteur,"save_fichier"):
            self.run_function(moteur.centrale_division,"unused.xlsx",type_production="effectif",divisions_selectionnees=["A01"])
        self.assertEqual(book.workbook.active["I12"].value,"N/A")
        self.assertEqual(book.workbook.active["I13"].value,25)

    def test_controle_signale_total_non_nul_sans_ventilation(self):
        import declarations_comptables as declarations
        with duckdb.connect(self.database) as con:
            con.execute("INSERT INTO effectif_interne_salaire (GREF_REGCOM,COD_CAT,TOT_EFECT_INT) VALUES ('E1','YE','30')")
        alertes=declarations.inspecter_coherence_declarations(self.database)
        self.assertTrue(any(a["type"]=="effectifs" and a.get("sans_detail")==1 for a in alertes))

    def test_repartition_va_hb_seul_ne_cree_pas_un_resultat(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HB','7')")
        book=self.book("RepartionVA")
        book.workbook.create_sheet("CaStockageProduit")
        self.run_function(moteur.repartition_va_CaStockageProduit,book)
        self.assertEqual(book.workbook["RepartionVA"]["L9"].value,"N/A")
        self.assertEqual(book.workbook["RepartionVA"]["M9"].value,"N/A")

    def test_ventilation_permanents_absente_reste_indisponible(self):
        self.effectifs()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE effectif_interne_salaire SET EFECT_NAT_M_INT=NULL,EFECT_NAT_F_INT=NULL WHERE COD_CAT='YF'")
        for fonction,feuille,args,cellule in [
            (moteur.effectif_salaire,"EffectifSalaire",[],"C15"),
            (moteur.effectif_salaire_secteur,"ACTIVITE A010101",[["A010101"]],"C13"),
        ]:
            with self.subTest(production=fonction.__name__):
                book=self.book(feuille)
                self.run_function(fonction,book,*args)
                self.assertEqual(book.workbook.active[cellule].value,"N/A")

    def test_export_origine_supporte_une_ventilation_absente(self):
        self.effectifs()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE effectif_interne_salaire SET EFECT_NAT_M_INT=NULL,EFECT_NAT_F_INT=NULL WHERE COD_CAT='YF'")
        book=self.book("EffectifIvoirien")
        for feuille in ("EffectifRegion","EffectifHorsRegion","SalaireIvoirien","SalaireRegion","SalaireHorsRegion"):
            book.workbook.create_sheet(feuille)
        self.run_function(moteur.effectif_salaire_par_origine,book)
        self.assertEqual(book.workbook["EffectifIvoirien"]["G6"].value,"N/A")

    def test_ratios_rn_normal_ignore_recettes_smt_parasites(self):
        with duckdb.connect(self.database) as con:
            for ref,montant in [("XI",10),("XB",100),("KX",50)]:
                con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1',?,?)",[ref,str(montant)])
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','CA','100')")
        ratios=self.ratios()
        self.assertEqual(ratios[17],[10])
        self.assertEqual(ratios[18],[10])

    def test_ratios_rn_smt_proviennent_de_resultat_malgre_hb_zero(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            for ref,montant in [("KA",100),("KX",50),("KZC",7)]:
                con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1',?,?)",[ref,str(montant)])
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HA','100'),('E1','HB','0')")
        ratios=self.ratios()
        self.assertEqual(ratios[17],[7])
        self.assertEqual(ratios[18],[7])

    def test_ratios_rn_absent_exclu(self):
        with duckdb.connect(self.database) as con:
            con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','XB','100')")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','CA','100')")
        ratios=self.ratios()
        self.assertEqual(ratios[17],[])
        self.assertEqual(ratios[18],[])


    def test_requete_rn_fonctionne_sans_table_passif(self):
        from declarations_comptables import resultats_declares_sql
        with duckdb.connect(self.database) as con:
            con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','XI','10')")
            con.execute("DROP TABLE passif")
            try:
                rn=con.execute("SELECT resultat_net FROM ("+resultats_declares_sql()+")").fetchone()[0]
            except duckdb.Error as err:
                self.fail("Le resultat net doit fonctionner sans table passif : "+str(err))
            self.assertEqual(rn,10)

    def test_controle_ne_compare_plus_resultat_au_hb_du_bilan(self):
        from declarations_comptables import inspecter_coherence_declarations
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','KX','50')")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HB','7')")
        self.assertFalse(any(a["type"]=="resultat_net" for a in inspecter_coherence_declarations(self.database)))

    def test_compteurs_repartition_ignorent_hb_sans_resultat(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HB','7')")
        with contextlib.redirect_stdout(io.StringIO()),fixtures.Acces_duckdb.session_sql():
            resultats=fixtures.Acces_duckdb.lancement_scripts_sql(self.database,"","",self.database,
                ["code_repartition_CA_ResuNet2.sql","code_repartition_CA_ResuNet3.sql"])
        self.assertEqual(resultats,[[],[]])

    def test_images_economiques_utilisent_le_meme_rn_normal_et_smt(self):
        self.resultat_fixture()
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE resultat SET MNT_NET_EXO='100' WHERE GREF_REGCOM='E1' AND REF_LIG='KX'")
        data=fixtures.image.load_enterprises_from_duckdb(self.database,niveau="activite")
        resultats=dict(zip(data["NOM_ENT"],data["Resultat"]))
        self.assertEqual(resultats["E1"],30)
        self.assertEqual(resultats["E2"],13)

    def test_image_hb_seul_conserve_na_jusqua_analyse(self):
        import pandas as pd
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT',VILLE_ENT='ABIDJAN'")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HB','7')")
        source=self.book("ACTIVITE A010101")
        self.run_function(moteur.resultat_secteur,source,["A010101"])
        data=fixtures.image.load_enterprises_from_duckdb(self.database,"activite")
        geo=fixtures.image.build_geo_table(data,["ABIDJAN","AUTRES"])
        tailles=fixtures.image.build_size_table(data)
        self.assertTrue(pd.isna(geo.loc[geo["Localité"]=="TOTAL","Résultat net"].iloc[0]))
        self.assertTrue(pd.isna(tailles.loc[tailles["Taille"]=="TOTAL","Résultat Net"].iloc[0]))
        bilan=self.book("BilanTFT").workbook.active
        totaux=fixtures.image.populate_bilan_sheet(bilan,source.workbook.active,"Essai","2024")
        totaux["effectif"]=0
        analyse=self.book("Analyse").workbook.active
        fixtures.image.populate_analyse_sheet(analyse,"Essai",fixtures.image.build_legal_table(data),geo,tailles,totaux,"2024")
        self.assertEqual(analyse["G39"].value,"N/A")
        self.assertEqual(analyse["H52"].value,"N/A")
        self.assertIn("N/A",analyse["A41"].value)
        self.assertIn("N/A",bilan["A83"].value)

    def test_image_rn_zero_reste_zero_jusqua_analyse(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT',VILLE_ENT='ABIDJAN'")
            con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','KZC','0')")
            con.execute("INSERT INTO passif (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','HB','7')")
        source=self.book("ACTIVITE A010101").workbook.active
        source["I125"]=0
        data=fixtures.image.load_enterprises_from_duckdb(self.database,"activite")
        bilan=self.book("BilanTFT").workbook.active
        totaux=fixtures.image.populate_bilan_sheet(bilan,source,"Essai","2024")
        totaux["effectif"]=0
        analyse=self.book("Analyse").workbook.active
        fixtures.image.populate_analyse_sheet(analyse,"Essai",fixtures.image.build_legal_table(data),
            fixtures.image.build_geo_table(data,["ABIDJAN","AUTRES"]),fixtures.image.build_size_table(data),totaux,"2024")
        self.assertEqual(analyse["G39"].value,0)
        self.assertEqual(analyse["H52"].value,0)
        self.assertNotIn("N/A",analyse["A41"].value)


    def test_kzc_seul_est_exporte_sans_reconstitution(self):
        with duckdb.connect(self.database) as con:
            con.execute("UPDATE entreprise SET SYS_PRAT='SMT',CTROL_ENT='ENTITE SOUS CONTROLE PRIVE NATIONAL'")
            con.execute("INSERT INTO resultat (GREF_REGCOM,REF_LIG,MNT_NET_EXO) VALUES ('E1','KZC','31')")
            con.execute("INSERT INTO ligne_resultat (REF_LIG) VALUES ('KZC')")
        for fonction,feuille,args,cellule in [
            (moteur.resultat,"CompteResultat",[],"F48"),
            (moteur.resultat_secteur,"ACTIVITE A010101",[["A010101"]],"I125"),
            (moteur.resultat_selon_controle_entreprise,"DivisionsEntrepriseNational",[["EntrepriseNational","ENTREPRISE SOUS CONTROLE PRIVE NATIONAL"]],"I125"),
        ]:
            with self.subTest(production=fonction.__name__):
                book=self.book(feuille)
                self.run_function(fonction,book,*args)
                self.assertEqual(book.workbook.active[cellule].value,31)



if __name__=="__main__":
    unittest.main()
