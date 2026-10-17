"""Conformité des ratios à la maquette, via SQL réel sur bases jetables."""

import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from openpyxl import Workbook

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "APP"))

import duckdb
import Acces_duckdb
import excel_openpyxl
import module_centrale_bilan_web as moteur


class RatiosConformiteTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory(prefix="ratios_conformite_")
        self.addCleanup(directory.cleanup)
        self.database = str(Path(directory.name) / "fixture.duckdb")
        with duckdb.connect(self.database) as conn:
            conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
            conn.execute("INSERT INTO activites VALUES ('A01010101', 'Classe test', 'A010101')")
            conn.execute("INSERT INTO secteur_activite VALUES ('A010101', 'Activité test', 'A0101')")
            conn.execute("INSERT INTO sous_division_activite VALUES ('A0101', 'Groupe test', 'A01')")
            self.enterprise(conn, "E1")

    def enterprise(self, conn, code, system="NORMAL"):
        conn.execute(
            "INSERT INTO entreprise (GREF_REGCOM, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI, SYS_PRAT) VALUES (?, 'A01010101', 'A010101', 'A01', ?)",
            [code, system],
        )

    def amounts(self, conn, table, values, enterprise="E1"):
        for ref, amount in values.items():
            conn.execute(
                f"INSERT INTO {table} (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES (?, ?, ?)",
                [enterprise, ref, str(amount)],
            )

    def use_smt(self, conn):
        conn.execute("UPDATE entreprise SET SYS_PRAT='SMT' WHERE GREF_REGCOM='E1'")

    def run_function(self, function, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()), Acces_duckdb.session_sql():
            return function(self.database, "", "", self.database, *args, **kwargs)

    def ratios(self, selected=None):
        return self.run_function(
            moteur.ratio, "A010101", None,
            division_passant_par_secteur=True,
            cas_du_critere_controle_entreprise=selected,
        )

    def book(self, name):
        book = SimpleNamespace(workbook=Workbook())
        book.workbook.active.title = name
        book.sheets = excel_openpyxl.SheetCollection(book)
        return book

    def test_rentabilite_capital_normal_ne_deduit_pas_les_dotations(self):
        with duckdb.connect(self.database) as conn:
            self.amounts(conn, "passif", {"CA": 100})
            self.amounts(conn, "resultat", {"XI": 20, "RL": -30, "RN": -10})
        for selected in (None, ["E1"]):
            with self.subTest(selected=selected):
                self.assertEqual(self.ratios(selected)[17], [20.0])

    def test_rentabilite_capital_smt_ne_deduit_pas_les_amortissements(self):
        with duckdb.connect(self.database) as conn:
            self.use_smt(conn)
            self.amounts(conn, "passif", {"HA": 100})
            self.amounts(conn, "resultat", {"KX": 100, "JA": 50, "JG": 10, "KZC": 40})
        for selected in (None, ["E1"]):
            with self.subTest(selected=selected):
                self.assertEqual(self.ratios(selected)[17], [40.0])

    def test_capital_nul_reste_un_ratio_indisponible_malgre_les_dotations(self):
        with duckdb.connect(self.database) as conn:
            self.amounts(conn, "passif", {"CA": 0})
            self.amounts(conn, "resultat", {"XI": 20, "RN": -10})
        self.assertEqual(self.ratios()[17], [])

    def test_independance_financiere_smt_inclut_le_resultat_beneficiaire(self):
        with duckdb.connect(self.database) as conn:
            self.use_smt(conn)
            self.amounts(conn, "passif", {"HA": 300, "HB": 100, "HC": 100})
        for selected in (None, ["E1"]):
            with self.subTest(selected=selected):
                self.assertEqual(self.ratios(selected)[1], [80.0])

    def test_independance_financiere_smt_inclut_aussi_les_pertes(self):
        with duckdb.connect(self.database) as conn:
            self.use_smt(conn)
            self.amounts(conn, "passif", {"HA": 300, "HB": -100, "HC": 100})
        self.assertAlmostEqual(self.ratios()[1][0], 66.66666666666667)

    def test_endettement_smt_inclut_les_emprunts_sans_perdre_le_filtre(self):
        with duckdb.connect(self.database) as conn:
            self.use_smt(conn)
            self.amounts(conn, "passif", {"HA": 300, "HB": 100, "HC": 100, "HD": 50, "HZ": 550})
            self.enterprise(conn, "E2", "SMT")
            self.amounts(conn, "passif", {"HC": 900, "HD": 100, "HZ": 1000}, "E2")
        self.assertEqual(len(self.ratios(["E1"])[2]), 1)
        self.assertAlmostEqual(self.ratios(["E1"])[2][0], 27.272727272727273)

    def test_productivite_normal_exportee_en_millions_cfa_a_tous_les_niveaux(self):
        with duckdb.connect(self.database) as conn:
            self.amounts(conn, "resultat", {"XC": 20_000_000})
            self.enterprise(conn, "E2")
            self.amounts(conn, "resultat", {"XC": 60_000_000}, "E2")
            conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT) VALUES ('E1', 'YO', '10'), ('E2', 'YO', '20')")

        self.assertEqual(sorted(self.ratios()[20]), [2.0, 3.0])
        expected = [2.5, 2.0, 2.25, 2.5, 2.75, 3.0, 0.5]
        for name, mode in (("ACTIVITE A010101", "activite"), ("DIVISION A01", "division"), ("GROUPE A0101", "groupe"), ("DivisionsEntrepriseNational", "controle")):
            with self.subTest(mode=mode):
                book = self.book(name)
                if mode == "activite":
                    self.run_function(moteur.ratio, "A010101", book)
                elif mode == "division":
                    self.run_function(moteur.ratio, "A01", book, si_pour_division=True)
                elif mode == "groupe":
                    self.run_function(moteur.ratio_division_apartir_secteur, book, ["A010101"], "A0101", prefixe_feuille="GROUPE")
                else:
                    self.run_function(moteur.ratio_division_apartir_secteur, book, ["A010101"], "EntrepriseNational", cas_du_critere_controle_entreprise=["E1", "E2"])
                self.assertEqual([book.workbook.active.cell(251, column).value for column in range(5, 12)], expected)
                self.assertIn("NORMAL", book.workbook.active["C252"].value or "")

    def test_productivite_smt_exclue_meme_si_un_xc_parasite_est_present(self):
        with duckdb.connect(self.database) as conn:
            self.use_smt(conn)
            self.amounts(conn, "resultat", {"KX": 100_000_000, "JA": 20_000_000, "XC": 20_000_000})
            conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT) VALUES ('E1', 'YO', '10')")
        self.assertEqual(self.ratios()[20], [])
        book = self.book("ACTIVITE A010101")
        self.run_function(moteur.ratio, "A010101", book)
        self.assertEqual([book.workbook.active.cell(251, column).value for column in range(5, 12)], ["N/A"] * 7)

    def test_productivite_mixte_ne_dilue_pas_la_moyenne_par_un_zero_smt(self):
        with duckdb.connect(self.database) as conn:
            self.amounts(conn, "resultat", {"XC": 20_000_000})
            self.enterprise(conn, "E2", "SMT")
            self.amounts(conn, "resultat", {"KX": 100_000_000, "JA": 20_000_000}, "E2")
            conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT) VALUES ('E1', 'YO', '10'), ('E2', 'YO', '10')")
        book = self.book("ACTIVITE A010101")
        self.run_function(moteur.ratio, "A010101", book)
        self.assertEqual(book.workbook.active["E251"].value, 2.0)
        self.assertEqual(self.ratios(["E2"])[20], [])

    def test_productivite_normal_xc_absent_reste_indisponible(self):
        with duckdb.connect(self.database) as conn:
            self.amounts(conn, "resultat", {"XI": 20})
            conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT) VALUES ('E1', 'YO', '10')")
        self.assertEqual(self.ratios()[20], [])

    def test_productivite_normal_xc_nul_reste_un_vrai_zero(self):
        with duckdb.connect(self.database) as conn:
            self.amounts(conn, "resultat", {"XC": 0})
            conn.execute("INSERT INTO effectif_externe_facture (GREF_REGCOM, COD_CAT, TOT_EFECT_EXT) VALUES ('E1', 'YO', '10')")
        self.assertEqual(self.ratios()[20], [0.0])


if __name__ == "__main__":
    unittest.main()
