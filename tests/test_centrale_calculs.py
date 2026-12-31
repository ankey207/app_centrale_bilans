"""Régressions des calculs, exercées sur de petites bases DuckDB jetables."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "APP"))

import duckdb
import Acces_duckdb
import excel_openpyxl
import module_centrale_bilan_web as moteur
import module_image_economique as image


class CalculsTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="centrale_test_")
        self.addCleanup(self.directory.cleanup)
        self.database = str(Path(self.directory.name) / "fixture.duckdb")
        with duckdb.connect(self.database) as conn:
            conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
            conn.execute("INSERT INTO activites VALUES ('A01010101', 'Classe test', 'A010101')")
            conn.execute("INSERT INTO secteur_activite VALUES ('A010101', 'Activité test', 'A0101')")
            conn.execute("INSERT INTO sous_division_activite VALUES ('A0101', 'Groupe test', 'A01')")
            self.enterprise(conn, "E1")

    def enterprise(self, conn, code):
        conn.execute(
            "INSERT INTO entreprise (NCC, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI, SYS_PRAT) VALUES (?, 'A01010101', 'A010101', 'A01', 'NORMAL')",
            [code],
        )

    def book(self, name):
        book = SimpleNamespace(workbook=Workbook())
        book.workbook.active.title = name
        book.sheets = excel_openpyxl.SheetCollection(book)
        return book

    def run_function(self, function, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()), Acces_duckdb.session_sql():
            return function(self.database, "", "", self.database, *args, **kwargs)

    def ratio_fixture(self):
        with duckdb.connect(self.database) as conn:
            for ref, amount in [("AZ", 200), ("BZ", 1000), ("BI", 118)]:
                conn.execute("INSERT INTO actif (NCC, CODE, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
            for ref, amount in [("DD", 100), ("DP", 100), ("DZ", 1000), ("CA", 500)]:
                conn.execute("INSERT INTO passif (NCC, CODE, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XB', '1180')")

    def ratios(self, selected=None):
        return self.run_function(
            moteur.ratio, "A010101", None,
            division_passant_par_secteur=True,
            cas_du_critere_controle_entreprise=selected,
        )

    def tft_fixture(self):
        codes = ["ZA", "FA", "FB", "FC", "FD", "FE", "V", "ZB", "FF", "FG", "FH", "FI", "FJ", "ZC", "FK", "FL", "FM", "FN", "ZD", "FO", "FP", "FQ", "ZE", "ZF", "ZG", "ZH"]
        amounts = {"FA": 100, "FB": 10, "FC": 20, "FD": 30, "FE": 40}
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET CTROL_ENT='ENTITE SOUS CONTROLE PRIVE NATIONAL'")
            for rank, code in enumerate(codes):
                conn.execute("INSERT INTO ligne_tft (CODE, RANG) VALUES (?, ?)", [code, str(rank)])
                conn.execute("INSERT INTO tft (NCC, CODE, MNT_EXO) VALUES ('E1', ?, ?)", [code, str(amounts.get(code, 0))])

    def test_tft_activite_aligne_variation_et_flux_operationnels_dans_export_image(self):
        self.tft_fixture()
        book = self.book("ACTIVITE A010101")
        self.run_function(moteur.tft_secteur, book, ["A010101"])
        source = book.workbook.active
        self.assertEqual(source["I147"].value, 100)  # Variation du besoin de financement.
        self.assertEqual(source["I148"].value, 200)  # CAF + variation = flux opérationnels ZB.
        self.assertIsNone(source["I149"].value)  # Ligne de titre des investissements.
        self.assertEqual(source["I150"].value, 0)  # Investissements incorporels FF.
        target = Workbook().active
        image.populate_bilan_sheet(target, source, "Activité test", "2024")
        self.assertEqual(target["J146"].value, 100)
        self.assertEqual(target["J147"].value, 200)

    def test_tft_controle_aligne_variation_et_flux_operationnels(self):
        self.tft_fixture()
        book = self.book("DivisionsEntrepriseNational")
        self.run_function(moteur.tft_selon_controle_entreprise, book, ["EntrepriseNational", "ENTREPRISE SOUS CONTROLE PRIVE NATIONAL"])
        self.assertEqual(book.workbook.active["I147"].value, 100)
        self.assertEqual(book.workbook.active["I148"].value, 200)
        self.assertIsNone(book.workbook.active["I149"].value)
        self.assertEqual(book.workbook.active["I150"].value, 0)

    def test_tft_division_aligne_variation_et_flux_operationnels(self):
        self.tft_fixture()
        book = self.book("DIVISION A01")
        with patch.object(moteur, "ouvrir_fichier_excel", return_value=book), patch.object(moteur, "save_fichier"):
            result = self.run_function(moteur.centrale_division, "unused.xlsx", type_production="tft", divisions_selectionnees=["A01"])
        self.assertTrue(result)
        self.assertEqual(book.workbook.active["I147"].value, 100)
        self.assertEqual(book.workbook.active["I148"].value, 200)
        self.assertIsNone(book.workbook.active["I149"].value)
        self.assertEqual(book.workbook.active["I150"].value, 0)

    def test_credit_client_exprime_en_jours(self):
        self.ratio_fixture()
        self.assertAlmostEqual(self.ratios()[15][0], 30.50847457627119)

    def test_endettement_general_respecte_les_entreprises_selectionnees(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            self.enterprise(conn, "E2")
            for ref, amount in [("DD", 900), ("DP", 100), ("DZ", 1000)]:
                conn.execute("INSERT INTO passif (NCC, CODE, MNT_NET_EXO) VALUES ('E2', ?, ?)", [ref, str(amount)])
        self.assertEqual(self.ratios(["E1"])[2], [20.0])

    def test_autofinancement_charge_la_caf_du_tft(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (NCC, CODE, MNT_EXO) VALUES ('E1', 'FA', '100')")
        self.assertEqual(self.ratios()[5], [50.0])

    def test_dividendes_verses_rapportes_au_capital_sans_deduire_des_charges(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (NCC, CODE, MNT_EXO) VALUES ('E1', 'FN', '-50')")
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'RN', '100'), ('E1', 'RL', '50')")
        self.assertEqual(self.ratios()[19], [10.0])

    def test_smt_sans_tft_ne_fournit_pas_de_caf_ou_dividendes_inventes(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT' WHERE NCC='E1'")
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'KX', '200')")
        ratios = self.ratios()
        self.assertEqual(ratios[5], [])
        self.assertEqual(ratios[19], [])

    def test_tft_renseigne_a_zero_reste_un_vrai_zero(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (NCC, CODE, MNT_EXO) VALUES ('E1', 'FA', '0'), ('E1', 'FN', '0')")
        ratios = self.ratios()
        self.assertEqual(ratios[5], [0.0])
        self.assertEqual(ratios[19], [0.0])

    def test_tft_ligne_sans_montant_reste_indisponible(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (NCC, CODE) VALUES ('E1', 'FA'), ('E1', 'FN')")
        ratios = self.ratios()
        self.assertEqual(ratios[5], [])
        self.assertEqual(ratios[19], [])

    def test_libelle_du_ratio_caf_decrit_les_immobilisations_nettes(self):
        self.ratio_fixture()
        book = self.book("ACTIVITE A010101")
        self.run_function(moteur.ratio, "A010101", book)
        self.assertEqual(book.workbook.active["A197"].value, "Immobilisations nettes")

    def test_libelle_du_ratio_caf_est_aussi_adapte_aux_groupes(self):
        self.ratio_fixture()
        book = self.book("GROUPE A0101")
        self.run_function(moteur.ratio_division_apartir_secteur, book, ["A010101"], "A0101", prefixe_feuille="GROUPE")
        self.assertEqual(book.workbook.active["A197"].value, "Immobilisations nettes")

    def test_toutes_les_bornes_des_effectifs_sont_comptees_une_fois(self):
        values = [0, 10, 11, 25, 26, 50, 51, 100, 101, 250, 251, 500, 501, 1000, 1001]
        with duckdb.connect(self.database) as conn:
            for index, value in enumerate(values):
                code = f"B{index}"
                self.enterprise(conn, code)
                conn.execute("INSERT INTO effectif_externe_facture (NCC, CODE, TOT_EFECT_EXT) VALUES (?, 'YO', ?)", [code, str(value)])
        book = self.book("RepartitionEffectif")
        self.run_function(moteur.RepartitionEffectif, book)
        sheet = book.workbook.active
        counts = [sheet.cell(6, column).value for column in [3, 5, 7, 9, 11, 13, 15, 17]]
        self.assertEqual(counts, [2, 2, 2, 2, 2, 2, 2, 1])
        self.assertEqual(sum(counts), 15)

    def test_facturation_externe_conserve_le_sexe_du_montant(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO effectif_externe_facture (NCC, CODE, FACT_M, FACT_F) VALUES ('E1', 'YH', '2000', '500')")
        book = self.book("ACTIVITE A010101")
        self.run_function(moteur.effectif_salaire_secteur, book, ["A010101"])
        sheet = book.workbook.active
        self.assertEqual(sheet["J31"].value, 2000)
        self.assertEqual(sheet["K31"].value, 500)

    def test_premiere_tranche_resultat_ne_cree_pas_de_lignes_sans_activite(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XB', '100')")
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XI', '-200000000')")
        book = self.book("RepartitionCa")
        book.workbook.create_sheet("RepartitionResultat")
        self.run_function(moteur.Chiffre_affaire_resultat_net_repartition, book)
        sheet = book.workbook["RepartitionResultat"]
        self.assertEqual(sheet["C7"].value, 1)
        self.assertIsNone(sheet["C8"].value)

    def test_chiffre_affaires_seul_ne_devient_pas_un_resultat_net(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XB', '100')")
        book = self.book("RepartitionCa")
        book.workbook.create_sheet("RepartitionResultat")
        self.run_function(moteur.Chiffre_affaire_resultat_net_repartition, book)
        self.assertEqual(book.workbook["RepartitionCa"]["C6"].value, 1)
        counts = [book.workbook["RepartitionResultat"].cell(7, col).value for col in (3, 5, 7, 9, 11, 13, 15, 17)]
        self.assertEqual(sum(counts), 0)

    def test_resultat_net_seul_ne_devient_pas_un_chiffre_affaires(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XI', '100')")
        book = self.book("RepartitionCa")
        book.workbook.create_sheet("RepartitionResultat")
        self.run_function(moteur.Chiffre_affaire_resultat_net_repartition, book)
        self.assertEqual(book.workbook["RepartitionResultat"]["G7"].value, 1)
        counts = [book.workbook["RepartitionCa"].cell(6, col).value for col in (3, 5, 7, 9, 11, 13, 15, 17)]
        self.assertEqual(sum(counts), 0)

    def repartition_query(self, script="code_repartition_CA_ResuNet1.sql"):
        with contextlib.redirect_stdout(io.StringIO()), Acces_duckdb.session_sql():
            return Acces_duckdb.lancement_scripts_sql(self.database, "", "", self.database, [script])[0]

    def test_resultat_normal_prioritaire_sur_les_lignes_smt_parasites(self):
        with duckdb.connect(self.database) as conn:
            for ref, amount in [("XI", 20), ("XB", 100), ("KX", 100), ("JA", 20)]:
                conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
        rows = [row for row in self.repartition_query() if row[0] == "resu_net_id"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", 20.0)])

    def test_regle_du_systeme_pour_rn_ne_reduit_pas_le_ca_total_de_la_maquette(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XB', '100'), ('E1', 'KA', '50')")
        rows = [row for row in self.repartition_query() if row[0] == "XB+KA+KB"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", 150.0)])

    def test_resultat_smt_calcule_depuis_resultat_malgre_hb(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            conn.execute("INSERT INTO passif (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'HB', '25')")
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'KX', '100'), ('E1', 'JA', '20'), ('E1', 'KZC', '-5')")
        rows = [row for row in self.repartition_query() if row[0] == "resu_net_id"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", -5.0)])

    def test_resultat_smt_kzc_prioritaire_sur_les_composants(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            for ref, amount in [("KX", 100), ("JA", 40), ("JC", 10), ("VA", 20), ("VB", 10), ("VC", 3), ("JG", 5), ("KZC", -12)]:
                conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
        rows = [row for row in self.repartition_query() if row[0] == "resu_net_id"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", -12.0)])

    def mixed_synthesis_book(self):
        with duckdb.connect(self.database) as conn:
            self.enterprise(conn, "E2")
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT' WHERE NCC='E2'")
            for rank, ref in enumerate(("XB", "TB", "XC", "RS", "RM", "KA", "KX")):
                conn.execute("INSERT INTO ligne_resultat (CODE, RANG) VALUES (?, ?)", [ref, str(rank)])
            for code, ref, amount in [("E1", "XB", 100), ("E1", "TB", 100), ("E1", "XC", 100), ("E1", "RS", 20), ("E1", "RM", 10), ("E2", "KA", 100), ("E2", "KX", 100)]:
                conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES (?, ?, ?)", [code, ref, str(amount)])
        book = self.book("RepartionVA")
        book.workbook.create_sheet("CaStockageProduit")
        self.run_function(moteur.repartition_va_CaStockageProduit, book)
        return book

    def test_produits_et_services_conservent_le_denominateur_normal_de_la_maquette(self):
        sheet = self.mixed_synthesis_book().workbook["CaStockageProduit"]
        self.assertEqual(sheet["H8"].value, 200)  # CA total NORMAL + SMT.
        self.assertEqual(sheet["C8"].value, 50)  # Marchandises / CA total.
        self.assertEqual(sheet["E8"].value, 100)  # Produits / XB NORMAL, prescrit par la maquette.

    def test_repartition_va_en_montants_positifs(self):
        with duckdb.connect(self.database) as conn:
            montants = [("XC", 100), ("RK", -50), ("RS", -20), ("RM", -10), ("RL", -15), ("RO", -5)]
            for rank, (ref, amount) in enumerate(montants):
                conn.execute("INSERT INTO ligne_resultat (CODE, RANG) VALUES (?, ?)", [ref, str(rank)])
                conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
        book = self.book("RepartionVA")
        book.workbook.create_sheet("CaStockageProduit")
        self.run_function(moteur.repartition_va_CaStockageProduit, book)
        sheet = book.workbook["RepartionVA"]
        # Travail, État, capital, reconstitution, divers : montant puis part de la VA (100).
        self.assertEqual([sheet[f"{c}9"].value for c in "BCDEFGHIJK"], [50, 50, 20, 20, 10, 10, 15, 15, 5, 5])

    def test_classement_va_nomme_les_entreprises_par_leur_raison_sociale(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET RAISON_SOCIALE = 'ORANGE COTE D''IVOIRE SA', SIGLE_ENT = 'OCI' WHERE NCC = 'E1'")
            self.enterprise(conn, "E2")
            conn.execute("UPDATE entreprise SET SIGLE_ENT = 'SANS NOM' WHERE NCC = 'E2'")
            conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XC', '100'), ('E2', 'XC', '50')")
        book = self.book("Classement")
        self.run_function(moteur.classement_VA, book)
        sheet = book.workbook["Classement"]
        self.assertEqual([sheet["B9"].value, sheet["B10"].value], ["ORANGE COTE D'IVOIRE SA", "SANS NOM"])

    def test_etat_et_capital_conservent_le_denominateur_xc_de_la_maquette(self):
        sheet = self.mixed_synthesis_book().workbook["RepartionVA"]
        self.assertEqual(sheet["N9"].value, 200)  # VA totale NORMAL + SMT.
        self.assertEqual(sheet["E9"].value, 20)  # RS / XC NORMAL.
        self.assertEqual(sheet["G9"].value, 10)  # RM / XC NORMAL.


class NombresEntreprisesTest(unittest.TestCase):
    """Blocs « Nombre d'entreprises concernées » des feuilles ACTIVITE, GROUPE et DIVISION."""

    setUp = CalculsTest.setUp
    enterprise = CalculsTest.enterprise
    book = CalculsTest.book

    def feuille_unite(self, nom):
        book = self.book(nom)
        sheet = book.workbook.active
        for ligne, colonne in ((41, "C"), (80, "D"), (136, "D")):  # bilan, compte de résultat, TFT
            sheet[f"{colonne}{ligne}"] = "Nombre d'entreprises concernées :"
            sheet[f"{colonne}{ligne + 1}"] = "Entreprises utilisant le système comptable normal :"
            sheet[f"{colonne}{ligne + 2}"] = "Entreprises utilisant le système comptable SMT  :"
        sheet["C140"] = "ZA"  # première référence du TFT
        sheet["E138"] = 505  # valeur résiduelle de la maquette, à remplacer
        return book, sheet

    def test_les_trois_blocs_sont_remplis(self):
        book, sheet = self.feuille_unite("DIVISION A01")
        self.assertEqual(moteur.ecrire_nombres_entreprises(book, "DIVISION A01", [7, 3, 4]), 3)
        for cellules in (("D41", "D42", "D43"), ("E80", "E81", "E82")):
            self.assertEqual([sheet[c].value for c in cellules], [7, 3, 4])
        # Le TFT ne concerne que le système normal : ni nombre ni libellé SMT.
        self.assertEqual([sheet[c].value for c in ("E136", "E137", "E138", "D138")], [3, 3, None, None])
        self.assertIn("SMT", sheet["D82"].value)

    def test_tft_de_la_synthese_limite_au_systeme_normal(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO entreprise (NCC, COD_CLS_ACTI, COD_SECT_ACTI, SYS_PRAT) VALUES ('E2', 'A01010101', 'A010101', 'SMT')")
        for normal_seul, attendu in ((False, [2, 1, 1]), (True, [1, 1, None])):
            book = self.book("TFT")
            book.workbook.active["D4"] = 505  # valeur résiduelle de la maquette
            moteur.nombre_entreprise(self.database, "", "", self.database, book, "TFT", [2, 3, 4], "D", normal_seul=normal_seul)
            with self.subTest(normal_seul=normal_seul):
                self.assertEqual([book.workbook.active[f"D{ligne}"].value for ligne in (2, 3, 4)], attendu)

    def test_libelle_fusionne(self):
        book = self.book("Bilan")
        sheet = book.workbook.active
        sheet["A2"] = "Nombre d'entreprises concernées :"
        sheet.merge_cells("A2:C2")
        moteur.ecrire_nombres_entreprises(book, "Bilan", [7, 3, 4])
        self.assertEqual([sheet[f"D{ligne}"].value for ligne in (2, 3, 4)], [7, 3, 4])

    def test_unite_somme_ses_activites_comme_ses_tableaux(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO activites VALUES ('A01010201', 'Classe 2', 'A010102')")
            conn.execute("INSERT INTO secteur_activite VALUES ('A010102', 'Activité 2', 'A0101')")
            conn.execute("INSERT INTO entreprise (NCC, COD_CLS_ACTI, COD_SECT_ACTI, SYS_PRAT) VALUES "
                         "('E2', 'A01010201', 'A010102', 'SMT'), ('E3', 'A01010201', 'A010102', 'S.M.T.'), "
                         "('E4', '', '', 'NORMAL')")  # E4 : activité non renseignée, hors de toute unité
        nombres = moteur.nombres_entreprises_par_activite(self.database, self.database)
        self.assertEqual(moteur.repartition_systeme_comptable(nombres, ["A010101"]), [1, 1, 0])
        self.assertEqual(moteur.repartition_systeme_comptable(nombres, ["A010101", "A010102"]), [3, 1, 2])
        self.assertEqual(moteur.repartition_systeme_comptable(nombres, ["Z999999"]), [0, 0, 0])


class ProductionRatiosEnLotTest(unittest.TestCase):
    """Ratios : une seule exécution SQL pour toutes les unités, sans changer les valeurs lues."""

    setUp = CalculsTest.setUp
    enterprise = CalculsTest.enterprise
    SCRIPTS = ["actif", "amortissement", "conso_inter", "frais", "passif", "provision", "resultat", "YA", "YO", "YH", "tft"]

    def test_scripts_division_et_secteur_identiques_hors_filtre(self):
        for script in self.SCRIPTS:
            with self.subTest(script=script):
                requetes = [" ".join(Acces_duckdb._prepare_ratio_batch_query(
                    Acces_duckdb._read_sql_script(ROOT / f"APP/sql/ratio_{script}_{mode}.sql")).lower().split())
                    for mode in ("division", "secteur")]
                self.assertEqual(*requetes)
                self.assertNotIn("code_secteur", requetes[0])
                self.assertNotIn("code_division", requetes[0])

    def test_script_sans_filtre_reconnu_refuse(self):
        with self.assertRaises(ValueError):
            Acces_duckdb._prepare_ratio_batch_query("select 1")

    def test_lecture_par_lot_identique_aux_requetes_par_unite(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO activites VALUES ('B02020202', 'Autre classe', 'B020202')")
            conn.execute("INSERT INTO secteur_activite VALUES ('B020202', 'Autre activité', 'B0202')")
            conn.execute("INSERT INTO sous_division_activite VALUES ('B0202', 'Autre groupe', 'B02')")
            conn.execute("INSERT INTO entreprise (NCC, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI, SYS_PRAT) "
                         "VALUES ('E2', 'B02020202', 'B020202', 'B02', 'NORMAL')")
            for rang, code in enumerate(("E1", "E2"), start=1):
                conn.execute("INSERT INTO actif (NCC, CODE, MNT_NET_EXO) VALUES (?, 'AZ', ?), (?, 'BZ', ?)",
                             [code, str(200 * rang), code, str(1000 * rang)])
                conn.execute("INSERT INTO passif (NCC, CODE, MNT_NET_EXO) VALUES (?, 'CA', ?)", [code, str(500 * rang)])
                conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES (?, 'XB', ?)", [code, str(1180 * rang)])
                conn.execute("INSERT INTO tft (NCC, CODE, MNT_EXO) VALUES (?, 'FN', ?)", [code, str(-10 * rang)])
        lignes_lues = 0
        with contextlib.redirect_stdout(io.StringIO()), Acces_duckdb.session_sql() as session:
            for script in self.SCRIPTS:
                for mode, codes, fictif in (("division", ("A01", "B02", "Z99"), "code_division%"),
                                            ("secteur", ("A010101", "B020202", "Z999999"), "code_secteur")):
                    for code in codes:
                        fichier = f"ratio_{script}_{mode}.sql"
                        lot = Acces_duckdb.lancement_ratio_batch_sql(self.database, "", "", self.database, fichier, mode, code)[0]
                        unite = Acces_duckdb.lancement_scripts_sql(
                            self.database, "", "", self.database, [fichier],
                            replace=[fictif, code + ("%" if mode == "division" else "")])[0]
                        with self.subTest(fichier=fichier, code=code):
                            self.assertEqual(sorted(lot, key=repr), sorted(unite, key=repr))
                        lignes_lues += len(lot)
            self.assertEqual(len(session.ratio_tables), len(self.SCRIPTS))  # une table par script, toutes unités confondues
        self.assertGreater(lignes_lues, 0)

    def test_statistiques_sur_l_ensemble_seulement_et_nan_signale(self):
        colonnes = moteur.statistiques_ratios_duckdb([[1.0, 2.0, 3.0, 4.0, "N/A"], []])
        self.assertEqual([c[0] for c in colonnes[:6]], [2.5, 1.0, 1.75, 2.5, 3.25, 4.0])
        self.assertAlmostEqual(colonnes[6][0], 1.25 ** 0.5)
        self.assertEqual({c[1] for c in colonnes}, {"N/A"})
        with self.assertRaises(duckdb.OutOfRangeException):  # un NaN est signalé, jamais ignoré comme une valeur absente
            moteur.statistiques_ratios_duckdb([[float("nan"), 1.0]])
        with contextlib.redirect_stdout(io.StringIO()), Acces_duckdb.session_sql(), \
                patch.object(moteur, "statistiques_ratios_duckdb") as statistiques:
            with duckdb.connect(self.database) as conn:
                conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES ('E1', 'XB', '10')")
            self.assertIsNotNone(moteur.ratio(self.database, "", "", self.database, "A010101", None, division_passant_par_secteur=True))
        statistiques.assert_not_called()


class PaysControleTest(unittest.TestCase):
    """Pays de contrôle des feuilles ControleFinancier : égalités de parts départagées par la proximité."""

    setUp = CalculsTest.setUp
    enterprise = CalculsTest.enterprise
    run_function = CalculsTest.run_function

    APPORTEURS = "APPORTEURS, CAPITAL NON APPELE"
    # entreprise : (actionnaires [(pays, parts, montant[, nom])], pays attendu, None = aucun pays) ; capitaux en puissances
    # de 2, distincts et exacts en double, pour lire chaque décision dans les totaux par pays.
    CAS = {
        "E1": ([("00", 50, 0), ("03", 50, 0)], "03"),          # capitaux privés avant capitaux publics
        "E2": ([("53", 50, 0), ("27", 50, 0)], "27"),          # Benelux face à Liban-Syrie
        "E3": ([("21", 10, 0), ("01", 10, 0)], "01"),          # Bénin face à Autres pays africains
        "E4": ([("53", 5, 0), ("23", 5, 0)], "23"),            # France face à Liban-Syrie
        "E5": ([("07", 30, 0), ("02", 30, 0)], "02"),          # pays voisin avant le reste de l'UEMOA
        "E6": ([("24", 40, 10), ("25", 40, 90)], "25"),        # même rang (Italie, Allemagne) : montant des parts
        "E7": ([("40", 0, 0), ("40", 0, 0)], "40"),            # parts à 0, une seule nationalité
        "E8": ([("99", 7, 0), ("59", 7, 0)], "59"),            # Asie avant les autres pays
        "E9": ([("23", 60, 0), ("03", 40, 0)], "23"),          # sans égalité, la majorité des parts décide
        "E10": ([("24", 8, 90), ("23", 8, 10)], "23"),         # France devant les autres pays d'Europe
        "E11": ([("39", 3, 0), ("30", 3, 0)], "30"),           # Autres européens hors UE devant Autres pays de l'UE
        "E12": ([("21", 4, 0), ("20", 4, 0)], "20"),           # Afrique du Sud devant Autres pays africains
        "E13": ([("59", 6, 0), ("52", 6, 0)], "52"),           # Inde devant Autres pays asiatiques
        "E14": ([("23", None, 5), ("23", None, 0)], "23"),     # parts non renseignées, un seul pays : ce pays
        "E15": ([("23", None, 0), ("03", None, 9)], None),     # parts non renseignées, plusieurs pays : aucun pays
        "E16": ([("23", None, 0), (None, None, 0)], None),     # parts non renseignées, un pays inconnu : aucun pays
        "E17": ([("23", 10, 0), ("03", None, 0)], "23"),       # parts sur une partie des lignes : ces lignes décident
        "E18": ([("23", None, 0, APPORTEURS)], "23"),  # aucun actionnaire : pays des apporteurs
        "E19": ([(None, None, 0, ""), ("40", None, 0, APPORTEURS)], "40"),     # une ligne vide n'est pas un actionnaire
        "E20": ([("23", None, 0, APPORTEURS), ("03", None, 0, APPORTEURS)], None),  # apporteurs de plusieurs pays : aucun pays
        "E21": ([("40", None, 0, APPORTEURS), ("23", 5, 0)], "23"),            # un actionnaire déclaré l'emporte
        "E22": ([("40", None, 0, APPORTEURS), (None, None, 0)], None),         # actionnaire sans pays : pas de remplacement
    }

    def test_pays_retenu_selon_la_proximite_avec_la_cote_d_ivoire(self):
        codes = sorted({pays for actionnaires, _ in self.CAS.values() for pays, *_ in actionnaires if pays})
        attendu = {}
        with duckdb.connect(self.database) as conn:
            conn.executemany("INSERT INTO pays (COD_PAYS, LIB_PAYS) VALUES (?, ?)", [(c, f"Pays {c}") for c in codes])
            for rang, (code, (actionnaires, pays)) in enumerate(self.CAS.items()):
                if code != "E1":
                    self.enterprise(conn, code)
                capital = 2 ** rang
                conn.execute("INSERT INTO passif (NCC, CODE, MNT_NET_EXO) VALUES (?, 'CA', ?)", [code, str(capital)])
                for ligne, (cod_pays, parts, montant, *nom) in enumerate(actionnaires, start=1):
                    conn.execute("INSERT INTO note_13 (NCC, CODE, ACTIONNAIRE, COD_PAYS, NBRE_PART, MNT_TOT_PART) "
                                 "VALUES (?, ?, ?, ?, ?, ?)", [code, str(ligne), nom[0] if nom else f"Actionnaire {ligne}", cod_pays,
                                                                 None if parts is None else str(parts), str(montant)])
                if pays:
                    attendu[pays] = attendu.get(pays, 0) + capital
        with contextlib.redirect_stdout(io.StringIO()):
            capitaux, nombres = Acces_duckdb.lancement_scripts_sql(
                self.database, "", "", self.database, ["code_controlefinance1.sql", "code_controlefinance2.sql"])
        self.assertEqual({pays: capital for pays, _, capital in capitaux}, attendu)
        self.assertEqual([nombre for _, nombre in nombres], [len(attendu)])  # les deux scripts restent alignés


SEUIL = moteur.MINIMUM_ENTREPRISES_RENTABILITE


class FortTauxRentabiliteTest(unittest.TestCase):
    """Top 5 par groupe sectoriel retenu, classé sur EBE / total actif."""

    # Mêmes base et classeur jetables que CalculsTest, sans rejouer ses tests.
    setUp = CalculsTest.setUp
    enterprise = CalculsTest.enterprise
    book = CalculsTest.book
    run_function = CalculsTest.run_function

    def declarer(self, conn, code, activite, systeme="NORMAL", **montants):
        conn.execute("INSERT INTO entreprise (NCC, COD_SECT_ACTI, SYS_PRAT) VALUES (?, ?, ?)", [code, activite, systeme])
        for ref, montant in montants.items():
            table = "actif" if ref in ("BZ", "GZ") else "resultat"
            conn.execute(f"INSERT INTO {table} (NCC, CODE, MNT_NET_EXO) VALUES (?, ?, ?)", [code, ref, str(montant)])

    def produire(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("""INSERT INTO secteur_activite VALUES
                ('A010102', 'Culture
                de  tubercules', 'A0101'), ('A010103', 'Petite activité', 'A0101'),
                ('G450100', 'Automobiles', 'G4501'), ('G460100', 'Gros', 'G4601'), ('N770001', 'Location', 'N7700')""")
            # A010101 : E1 existe déjà. E3 et les suivants n'ont pas de CA : ils n'entrent que dans EBE / total actif,
            # au même taux de 15 % que l'activité, pour atteindre le seuil sans changer les ratios attendus.
            for ref, montant in {"XD": 3e8, "BZ": 1e9, "XB": 3e9, "XI": 1.5e8}.items():
                table = "actif" if ref == "BZ" else "resultat"
                conn.execute(f"INSERT INTO {table} (NCC, CODE, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(montant)])
            self.declarer(conn, "E2", "A010101", XD=1e8, BZ=1e9, XB=1e9, XI=5e7)
            self.declarer(conn, "E3", "A010101", XD=2e8, BZ=2e9, XI=1e8)
            for i in range(4, SEUIL + 1):
                self.declarer(conn, f"E{i}", "A010101", XD=1.5e8, BZ=1e9)
            for i in range(SEUIL):  # SMT : EBE = KX - (JA + JC) = 70.
                self.declarer(conn, f"S{i}", "A010102", "SMT", KX=100, JA=20, JC=10, GZ=100, KA=200, KZC=50)
            for i in range(SEUIL - 1):  # Une entreprise de moins que le seuil : jamais classée.
                self.declarer(conn, f"P{i}", "A010103", XD=900, BZ=1000, XB=1000)
            for i in range(SEUIL):
                self.declarer(conn, f"V{i}", "G450100", XD=20, BZ=100, XB=100)
                self.declarer(conn, f"G{i}", "G460100", XD=10, BZ=100, XB=100)
                self.declarer(conn, f"L{i}", "N770001", XD=5, BZ=100)  # Sans chiffre d'affaires.
                self.declarer(conn, f"X{i}", "INCONNUE", XD=99, BZ=100, XB=100)  # -> NR00000, qui commence aussi par N.
        book = self.book("FortTauxRentabilite")
        sheet = book.workbook.active
        for groupe, premiere_ligne, _ in moteur.GROUPES_FORT_TAUX_RENTABILITE:  # Disposition de la maquette.
            sheet[f"C{premiere_ligne - 1}"] = groupe
            for rang in range(1, 6):
                sheet[f"A{premiere_ligne + rang - 1}"] = rang
        for row in range(6, 11):
            for column in "BCDEFGH":
                sheet[f"{column}{row}"] = "ancien"
        self.run_function(moteur.FortTauxRentabilite, book)
        return sheet

    def test_activites_classees_sur_le_ratio_des_totaux(self):
        sheet = self.produire()
        self.assertEqual([sheet["B6"].value, sheet["C6"].value, sheet["H6"].value], ["A010102", "Culture de tubercules", SEUIL])
        self.assertAlmostEqual(sheet["D6"].value, 0.70)
        self.assertAlmostEqual(sheet["E6"].value, 0.35)
        self.assertAlmostEqual(sheet["F6"].value, 0.25)
        self.assertEqual([sheet["B7"].value, sheet["H7"].value], ["A010101", SEUIL])
        self.assertAlmostEqual(sheet["D7"].value, 0.15)  # Entreprises sans CA comprises.
        self.assertAlmostEqual(sheet["E7"].value, 0.10)  # 4e8 / 4e9, sans E3 faute de CA.
        self.assertAlmostEqual(sheet["F7"].value, 0.05)
        self.assertAlmostEqual(sheet["G7"].value, 2.0)  # CA moyen en milliards.
        self.assertEqual((sheet["G7"].number_format, sheet["H7"].number_format), ("#,##0.00", "#,##0"))

    def test_rangs_non_atteints_supprimes_et_rattachement_des_groupes(self):
        sheet = self.produire()
        contenu = [sheet[f"B{row}"].value or f"# {sheet[f'C{row}'].value}" for row in range(5, sheet.max_row + 1)]
        self.assertEqual(contenu, [
            "# Primaire", "A010102", "A010101",  # A010103 est sous le seuil.
            "# Industrie & Extraction", "# BTP",
            "# Commerce et réparation d'automobiles et de motocycles", "G450100",
            "# Commerce de détail", "# Commerce de gros", "G460100",
            "# Transports et logistique", "# Services à forte valeur ajoutée (SVA)", "# Immobilier",
            "# Services opérationnels", "N770001",  # NR00000 n'est pas une activité de la section N.
            "# Services sociaux marchands", "# Autres services marchands aux ménages",
        ])
        ligne = 5 + contenu.index("N770001")
        self.assertEqual(sheet[f"A{ligne}"].value, 1)
        self.assertEqual([sheet[f"{column}{ligne}"].value for column in "EFG"], ["N/A"] * 3)


if __name__ == "__main__":
    unittest.main()
