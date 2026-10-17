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
            "INSERT INTO entreprise (GREF_REGCOM, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI, SYS_PRAT) VALUES (?, 'A01010101', 'A010101', 'A01', 'NORMAL')",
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
                conn.execute("INSERT INTO actif (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
            for ref, amount in [("DD", 100), ("DP", 100), ("DZ", 1000), ("CA", 500)]:
                conn.execute("INSERT INTO passif (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XB', '1180')")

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
            conn.execute("UPDATE entreprise SET CTROL_ENT='NATIONAL'")
            for rank, code in enumerate(codes):
                conn.execute("INSERT INTO ligne_tft (REF_LIG, RANG) VALUES (?, ?)", [code, str(rank)])
                conn.execute("INSERT INTO tft (GREF_REGCOM, REF_LIG, MNT_EXO) VALUES ('E1', ?, ?)", [code, str(amounts.get(code, 0))])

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
        self.run_function(moteur.tft_selon_controle_entreprise, book, ["EntrepriseNational", "NATIONAL"])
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
                conn.execute("INSERT INTO passif (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E2', ?, ?)", [ref, str(amount)])
        self.assertEqual(self.ratios(["E1"])[2], [20.0])

    def test_autofinancement_charge_la_caf_du_tft(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (GREF_REGCOM, REF_LIG, MNT_EXO) VALUES ('E1', 'FA', '100')")
        self.assertEqual(self.ratios()[5], [50.0])

    def test_dividendes_verses_rapportes_au_capital_sans_deduire_des_charges(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (GREF_REGCOM, REF_LIG, MNT_EXO) VALUES ('E1', 'FN', '-50')")
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'RN', '100'), ('E1', 'RL', '50')")
        self.assertEqual(self.ratios()[19], [10.0])

    def test_smt_sans_tft_ne_fournit_pas_de_caf_ou_dividendes_inventes(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT' WHERE GREF_REGCOM='E1'")
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'KX', '200')")
        ratios = self.ratios()
        self.assertEqual(ratios[5], [])
        self.assertEqual(ratios[19], [])

    def test_tft_renseigne_a_zero_reste_un_vrai_zero(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (GREF_REGCOM, REF_LIG, MNT_EXO) VALUES ('E1', 'FA', '0'), ('E1', 'FN', '0')")
        ratios = self.ratios()
        self.assertEqual(ratios[5], [0.0])
        self.assertEqual(ratios[19], [0.0])

    def test_tft_ligne_sans_montant_reste_indisponible(self):
        self.ratio_fixture()
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO tft (GREF_REGCOM, REF_LIG) VALUES ('E1', 'FA'), ('E1', 'FN')")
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
                conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT) VALUES (?, 'YO', ?)", [code, str(value)])
        book = self.book("RepartitionEffectif")
        self.run_function(moteur.RepartitionEffectif, book)
        sheet = book.workbook.active
        counts = [sheet.cell(6, column).value for column in [3, 5, 7, 9, 11, 13, 15, 17]]
        self.assertEqual(counts, [2, 2, 2, 2, 2, 2, 2, 1])
        self.assertEqual(sum(counts), 15)

    def test_facturation_externe_conserve_le_sexe_du_montant(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, FACT_M, FACT_F) VALUES ('E1', 'YH', '2000', '500')")
        book = self.book("ACTIVITE A010101")
        self.run_function(moteur.effectif_salaire_secteur, book, ["A010101"])
        sheet = book.workbook.active
        self.assertEqual(sheet["J31"].value, 2000)
        self.assertEqual(sheet["K31"].value, 500)

    def test_premiere_tranche_resultat_ne_cree_pas_de_lignes_sans_activite(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XB', '100')")
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XI', '-200000000')")
        book = self.book("RepartitionCa")
        book.workbook.create_sheet("RepartitionResultat")
        self.run_function(moteur.Chiffre_affaire_resultat_net_repartition, book)
        sheet = book.workbook["RepartitionResultat"]
        self.assertEqual(sheet["C7"].value, 1)
        self.assertIsNone(sheet["C8"].value)

    def test_chiffre_affaires_seul_ne_devient_pas_un_resultat_net(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XB', '100')")
        book = self.book("RepartitionCa")
        book.workbook.create_sheet("RepartitionResultat")
        self.run_function(moteur.Chiffre_affaire_resultat_net_repartition, book)
        self.assertEqual(book.workbook["RepartitionCa"]["C6"].value, 1)
        counts = [book.workbook["RepartitionResultat"].cell(7, col).value for col in (3, 5, 7, 9, 11, 13, 15, 17)]
        self.assertEqual(sum(counts), 0)

    def test_resultat_net_seul_ne_devient_pas_un_chiffre_affaires(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XI', '100')")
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
                conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
        rows = [row for row in self.repartition_query() if row[0] == "resu_net_id"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", 20.0)])

    def test_regle_du_systeme_pour_rn_ne_reduit_pas_le_ca_total_de_la_maquette(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XB', '100'), ('E1', 'KA', '50')")
        rows = [row for row in self.repartition_query() if row[0] == "XB+KA+KB"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", 150.0)])

    def test_resultat_smt_calcule_depuis_resultat_malgre_hb(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            conn.execute("INSERT INTO passif (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'HB', '25')")
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'KX', '100'), ('E1', 'JA', '20'), ('E1', 'KZC', '-5')")
        rows = [row for row in self.repartition_query() if row[0] == "resu_net_id"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", -5.0)])

    def test_resultat_smt_kzc_prioritaire_sur_les_composants(self):
        with duckdb.connect(self.database) as conn:
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT'")
            for ref, amount in [("KX", 100), ("JA", 40), ("JC", 10), ("VA", 20), ("VB", 10), ("VC", 3), ("JG", 5), ("KZC", -12)]:
                conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', ?, ?)", [ref, str(amount)])
        rows = [row for row in self.repartition_query() if row[0] == "resu_net_id"]
        self.assertEqual([(row[2], row[3]) for row in rows], [("E1", -12.0)])

    def mixed_synthesis_book(self):
        with duckdb.connect(self.database) as conn:
            self.enterprise(conn, "E2")
            conn.execute("UPDATE entreprise SET SYS_PRAT='SMT' WHERE GREF_REGCOM='E2'")
            for rank, ref in enumerate(("XB", "TB", "XC", "RS", "RM", "KA", "KX")):
                conn.execute("INSERT INTO ligne_resultat (REF_LIG, RANG) VALUES (?, ?)", [ref, str(rank)])
            for code, ref, amount in [("E1", "XB", 100), ("E1", "TB", 100), ("E1", "XC", 100), ("E1", "RS", 20), ("E1", "RM", 10), ("E2", "KA", 100), ("E2", "KX", 100)]:
                conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES (?, ?, ?)", [code, ref, str(amount)])
        book = self.book("RepartionVA")
        book.workbook.create_sheet("CaStockageProduit")
        self.run_function(moteur.repartition_va_CaStockageProduit, book)
        return book

    def test_produits_et_services_conservent_le_denominateur_normal_de_la_maquette(self):
        sheet = self.mixed_synthesis_book().workbook["CaStockageProduit"]
        self.assertEqual(sheet["H8"].value, 200)  # CA total NORMAL + SMT.
        self.assertEqual(sheet["C8"].value, 50)  # Marchandises / CA total.
        self.assertEqual(sheet["E8"].value, 100)  # Produits / XB NORMAL, prescrit par la maquette.

    def test_etat_et_capital_conservent_le_denominateur_xc_de_la_maquette(self):
        sheet = self.mixed_synthesis_book().workbook["RepartionVA"]
        self.assertEqual(sheet["N9"].value, 200)  # VA totale NORMAL + SMT.
        self.assertEqual(sheet["E9"].value, 20)  # RS / XC NORMAL.
        self.assertEqual(sheet["G9"].value, 10)  # RM / XC NORMAL.


if __name__ == "__main__":
    unittest.main()
