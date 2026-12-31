import contextlib
import io
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import duckdb
import pandas as pd
from openpyxl import Workbook, load_workbook
from openpyxl.utils.cell import range_boundaries


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "APP"))
import declarations_comptables as declarations
import module_image_economique as image


def enterprises_fixture():
    return pd.DataFrame({
        "Division": ["01"] * 3,
        "Forme_Juridique": ["SARL"] * 3,
        "Taille_Entreprise": ["Petites Entreprises"] * 3,
        "Ville": ["ABIDJAN"] * 3,
        "Effectif": [1, 2, 3],
        "Chiffre_Affaire": [10, 20, 30],
        "Valeur_Ajoutee": [2, 4, 6],
        "Resultat": [1, 2, 3],
        "RAISON_SOCIALE": ["Entreprise A", "Entreprise B", "Entreprise C"],
        "SIGLE_ENT": ["A", "B", "C"],
        "COD_SECT_ACTI": ["0111"] * 3,
    })


class EconomicCommentsTests(unittest.TestCase):
    def setUp(self):
        self.source_wb = Workbook()
        self.target_wb = Workbook()
        self.source = self.source_wb.active
        self.target = self.target_wb.active
        self.addCleanup(self.source_wb.close)
        self.addCleanup(self.target_wb.close)

    def fill_ratios(self, value):
        for row in (182, 184, 187, 261):
            for column in ("E", "F", "G", "H", "I", "J", "K"):
                self.source[f"{column}{row}"] = value

    def populate_analysis(self, entd):
        totals = {"ca": 60, "va": 12, "resultat": 6, "effectif": 6}
        image.populate_analyse_sheet(
            self.target, "Essai", image.build_legal_table(entd),
            image.build_geo_table(entd), image.build_size_table(entd), totals, "2023",
        )

    def test_size_classification_uses_turnover_or_employment_at_all_boundaries(self):
        for ca, employees, expected in [
            (0, 0, "Micro-entreprises"), (30_000_000, 10, "Micro-entreprises"),
            (30_000_001, 0, "Petites Entreprises"), (0, 11, "Petites Entreprises"), (150_000_000, 50, "Petites Entreprises"),
            (150_000_001, 0, "Moyennes Entreprises"), (0, 51, "Moyennes Entreprises"), (1_000_000_000, 199, "Moyennes Entreprises"),
            (1_000_000_001, 0, "Grandes Entreprises"), (0, 200, "Grandes Entreprises"),
            (None, None, "Micro-entreprises"),
        ]:
            with self.subTest(ca=ca, employees=employees):
                self.assertEqual(image.classify_size({"Chiffre_Affaire": ca, "Effectif": employees}), expected)

    def test_sizes_are_written_under_the_template_headers(self):
        wb = load_workbook(ROOT / "Maquette Excel" / "modele_imageeco.xlsx")
        self.addCleanup(wb.close)
        ws = wb["Analyse"]
        entd = pd.concat([enterprises_fixture()] * 4, ignore_index=True).head(10)
        sizes = ["Grandes Entreprises"] + ["Micro-entreprises"] * 4 + ["Petites Entreprises"] * 3 + ["Moyennes Entreprises"] * 2
        entd["Taille_Entreprise"] = sizes
        entd["Chiffre_Affaire"] = [40] + [1] * 4 + [2] * 3 + [25] * 2
        totals = {"ca": 100, "va": entd["Valeur_Ajoutee"].sum(), "resultat": entd["Resultat"].sum(), "effectif": entd["Effectif"].sum()}
        image.populate_analyse_sheet(
            ws, "Essai", image.build_legal_table(entd), image.build_geo_table(entd),
            image.build_size_table(entd), totals, "2024",
        )
        # Tableau 1 : chaque nombre est sous l'en-tête de sa taille (ligne 12 : SARL, ligne 15 : TOTAL).
        for column, header, count in [("C8", "Grande entreprise", 1), ("E9", "Micro-entreprise", 4),
                                      ("G9", "Petite entreprise", 3), ("H9", "Moyenne entreprise", 2), ("I8", "TOTAL", 10)]:
            with self.subTest(header=header):
                self.assertTrue(ws[column].value.startswith(header))
                self.assertEqual([ws[f"{column[0]}{row}"].value for row in (12, 15)], [count, count])
        # Tableau 3 : chaque valeur est sur la ligne de sa taille, dont le libellé vient de la maquette.
        self.assertEqual([[ws[f"{column}{row}"].value for column in "ABD"] for row in range(49, 54)],
                         [["Grande entreprise", 1, 40], ["Moyenne entreprise", 2, 50], ["Petite entreprise", 3, 6],
                          ["Micro-entreprise", 4, 4], ["TOTAL", 10, 100]])
        self.assertEqual(ws.page_setup.fitToHeight, 1)
        self.assertLessEqual({"D52:E52", "F52:G52", "H52:I52", "A55:I58"}, {str(plage) for plage in ws.merged_cells.ranges})
        self.assertEqual(ws["A17"].value, "Par taille, on observe 4 Micro-entreprises, 3 Petites Entreprises, "
                                          "2 Moyennes Entreprises et 1 Grandes Entreprises.")
        self.assertIn("Les PME (micro, petites et moyennes entreprises) contribuent à 60.0% du chiffre d'affaires.", ws["A55"].value)

    def test_abbreviated_amounts_keep_decimal_precision_in_french(self):
        for amount, expected in [
            (1_900_000_000, "1,9 Milliards"),
            (1_855_167_356.71, "1,86 Milliards"),
            (-2_311_191_979, "-2,31 Milliards"),
            (1_250_000, "1,25 Millions"),
            (-1_250_000, "-1,25 Millions"),
            (2_000_000, "2 Millions"),
            (123_456, "123 456"),
            (0, "0"),
        ]:
            with self.subTest(amount=amount):
                self.assertEqual(image.mont(amount), expected)

    def test_negative_va_comment_reports_present_sizes_without_positive_dominance(self):
        entd = enterprises_fixture()
        entd["Valeur_Ajoutee"] = [-1_000_000, -1_000_000, -1_000_000]
        totals = {"ca": 60, "va": -3_000_000, "resultat": 6, "effectif": 6}
        image.populate_analyse_sheet(
            self.target, "Essai", image.build_legal_table(entd),
            image.build_geo_table(entd),
            image.build_size_table(entd), totals, "2024",
        )
        comment = self.target["A55"].value
        self.assertIn("négative", comment)
        self.assertIn("-3 Millions FCFA", comment)
        self.assertIn("Petites Entreprises", comment)
        self.assertNotIn("Grandes Entreprises", comment)
        self.assertNotIn("réalisée à", comment)
        self.assertNotIn("-0.0%", comment)

    def test_unavailable_ratios_remain_unavailable_in_cells_and_comment(self):
        self.fill_ratios("N/A")
        image.populate_ratio_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["P11"].value, "N/A")
        self.assertIn("N/A", self.target["A2"].value)
        self.assertNotIn("0%", self.target["A2"].value)

    def test_zero_ratios_remain_real_zero_in_comment(self):
        self.fill_ratios(0)
        image.populate_ratio_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["P11"].value, 0)
        self.assertIn("moyen est de 0%", self.target["A2"].value)
        self.assertNotIn("N/A", self.target["A2"].value)

    def test_fractional_ratios_are_not_truncated_in_comment(self):
        self.fill_ratios(42.75)
        image.populate_ratio_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["P11"].value, 42.75)
        self.assertIn("42.75%", self.target["A2"].value)
        self.assertNotIn("42%", self.target["A2"].value)

    def test_long_ratios_are_rounded_in_comment_but_not_in_cells(self):
        self.fill_ratios(5.537444853563899)
        image.populate_ratio_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["P11"].value, 5.537444853563899)
        self.assertIn("moyen est de 5.54%", self.target["A2"].value)
        self.assertNotIn("5.537", self.target["A2"].value)

    def test_productivity_label_discloses_normal_population_and_million_unit(self):
        image.populate_ratio_sheet(self.target, self.source, "Essai", "2024")
        self.assertIn("NORMAL", self.target["G68"].value or "")
        self.assertIn("million CFA", self.target["G68"].value)

    def test_tft_variation_v_is_written(self):
        self.source["I147"] = 17
        image.populate_bilan_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["J146"].value, 17)

    def test_tft_net_flow_comment_uses_zg(self):
        self.source["I168"] = 123
        self.target["J148"] = 999
        image.populate_bilan_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["J167"].value, 123)
        self.assertIn("flux de trésorerie net est de 123 FCFA", self.target["A134"].value)
        self.assertNotIn("999 FCFA", self.target["A134"].value)

    def test_absent_tft_keeps_cells_empty_and_reports_unavailable_metrics(self):
        image.populate_bilan_sheet(self.target, self.source, "Essai", "2023")
        for cell in ("J139", "J141", "J167"):
            self.assertIsNone(self.target[cell].value)
        comment = self.target["A134"].value
        self.assertNotIn("0 FCFA", comment)
        self.assertIn("N/A", comment)
        self.assertIn("indisponible", comment)
        for metric in ("trésorerie nette initiale", "capacité d'autofinancement", "flux de trésorerie net"):
            self.assertIn(metric, comment)

    def test_partial_tft_reports_only_absent_metrics_and_preserves_real_zero(self):
        self.source["I140"] = 0
        self.source["I168"] = 123
        image.populate_bilan_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["J139"].value, 0)
        self.assertIsNone(self.target["J141"].value)
        self.assertEqual(self.target["J167"].value, 123)
        comment = self.target["A134"].value
        self.assertIn("trésorerie nette initiale est de 0 FCFA", comment)
        self.assertIn("capacité d'autofinancement est indisponible (N/A)", comment)
        self.assertIn("flux de trésorerie net est de 123 FCFA", comment)
        self.assertEqual(comment.count("N/A"), 1)

    def test_tft_na_marker_is_not_rendered_as_zero(self):
        self.source["I140"] = 0
        self.source["I142"] = "N/A"
        self.source["I168"] = 0
        image.populate_bilan_sheet(self.target, self.source, "Essai", "2023")
        self.assertEqual(self.target["J141"].value, "N/A")
        comment = self.target["A134"].value
        self.assertIn("capacité d'autofinancement est indisponible (N/A)", comment)
        self.assertEqual(comment.count("0 FCFA"), 2)

    def fill_effectifs(self, total, cadres_internes):
        # Source centrale -> EffectifSalaire : I8 -> N13, I31..I34 -> N50..N53, ligne 38 -> ligne 57.
        self.source["I8"] = cadres_internes
        for row, value in zip(range(9, 12), (5, 10, 20)):
            self.source[f"I{row}"] = value
        for row, value in zip(range(31, 35), (1, 2, 3, 4)):
            self.source[f"I{row}"] = value
        for column, value in zip("CDFHI", (60, 10, 5, 5, total)):
            self.source[f"{column}38"] = value

    def test_effectif_comment_is_unchanged_when_all_counts_are_available(self):
        self.fill_effectifs(100, 15)
        self.assertEqual(image.populate_effectif_sheet(self.target, self.source, "Essai", "2023"), 100)
        self.assertEqual(self.target["A2"].value,
                         "En 2023, l'activité Essai comptait un total de 100 employés. Les cadres représentaient 23 soit 23.0%, "
                         "les techniciens 13 soit 13.0%, et les ouvriers constituaient la catégorie dominante. "
                         "Les nationaux représentaient 70.0% et les femmes 20.0% de l'effectif.")

    def test_effectif_na_total_is_reported_instead_of_failing(self):
        self.fill_effectifs("N/A", 15)
        self.assertEqual(image.populate_effectif_sheet(self.target, self.source, "Essai", "2023"), "N/A")
        self.assertEqual(self.target["A2"].value, "En 2023, l'effectif total de l'activité Essai est indisponible (N/A).")

    def test_effectif_na_line_counts_as_zero_when_total_is_declared(self):
        # Ligne non remplie par aucune entreprise (ex. cadres supérieurs) : 0, le total reste la référence.
        self.fill_effectifs(100, "N/A")
        self.assertEqual(image.populate_effectif_sheet(self.target, self.source, "Essai", "2023"), 100)
        self.assertEqual(self.target["A2"].value,
                         "En 2023, l'activité Essai comptait un total de 100 employés. Les cadres représentaient 8 soit 8.0%, "
                         "les techniciens 13 soit 13.0%, et les ouvriers constituaient la catégorie dominante. "
                         "Les nationaux représentaient 70.0% et les femmes 20.0% de l'effectif.")

    def test_bilan_na_totals_are_reported_instead_of_failing(self):
        # Source -> BilanTFT : C61 -> H29, C74 -> H42, D68 -> L36, J68 -> K72, J60 -> K64, J74 -> K78.
        for cell, value in {"C61": 40, "C74": "N/A", "D68": "N/A", "J68": 10, "J60": 30, "J74": 60}.items():
            self.source[cell] = value
        image.populate_bilan_sheet(self.target, self.source, "Essai", "2023")
        comment = self.target["A1"].value
        self.assertIn("actif immobilisé de 40 FCFA, soit N/A de l'actif total.", comment)
        self.assertIn("fonds de roulement ressort à N/A FCFA.", comment)
        self.assertIn("coefficient d'endettement est estimé à 50.0%.", comment)

    def test_gap_with_central_totals_is_reported_and_not_given_to_a_category(self):
        entd = enterprises_fixture()
        geo, size = image.build_geo_table(entd), image.build_size_table(entd)
        reported = ["valeur ajoutée : centrale 1 017, somme des entreprises 12, écart 1 005"]
        for difference, expected in [(-1.2e-07, []), (1005, reported)]:  # un résidu d'arrondi n'est pas un écart
            with self.subTest(difference=difference):
                totals = {"ca": 60, "va": 12 + difference, "resultat": 6, "effectif": 6}
                _, adjusted, gaps = image.appliquer_totaux_centrale(geo, size, totals)
                values = adjusted.set_index("Taille")["VA HT"]
                self.assertEqual(gaps, expected)
                self.assertEqual([values["GE"], values["ME"], values["PE"], values["Micro"]], [0, 0, 12, 0])
                self.assertEqual(values["TOTAL"], 12 + difference)

    def test_gap_alerts_are_limited_and_name_each_unit(self):
        gaps = {f"ACTIVITE {number:03d}": ["effectif : centrale 2, somme des entreprises 1, écart 1"] for number in range(25)}
        lines = image.alerte_ecarts(gaps)
        self.assertEqual(len(lines), image.ALERTES_MAX + 1)
        self.assertEqual(lines[0], "ALERTE écart avec la centrale : ACTIVITE 000 : effectif : centrale 2, somme des entreprises 1, écart 1.")
        self.assertIn("5 autre(s) unité(s)", lines[-1])
        self.assertEqual(image.alerte_ecarts({}), [])

    def test_unavailable_central_total_with_known_companies_is_reported(self):
        entd = enterprises_fixture()
        geo, size = image.build_geo_table(entd), image.build_size_table(entd)
        _, _, gaps = image.appliquer_totaux_centrale(geo, size, {"ca": "N/A", "va": 12, "resultat": 6, "effectif": 6})
        self.assertEqual(gaps, ["chiffre d'affaires : centrale N/A, somme des entreprises 60, écart N/A"])

    def test_legal_comment_excludes_total_and_absent_forms_when_counts_tie(self):
        self.populate_analysis(enterprises_fixture())
        comment = self.target["A1"].value
        self.assertIn("3 entreprises", comment)
        self.assertIn("SARL", comment)
        for excluded in ("Total", "TOTAL", "Etablissement public", "Société Anonyme", "Entreprise individuelle", "Autres"):
            self.assertNotIn(excluded, comment)

    def test_geo_comment_does_not_claim_a_zero_count_city_is_dominant(self):
        entd = enterprises_fixture()
        entd["Ville"] = "AUTRES"
        self.populate_analysis(entd)
        comment = self.target["A41"].value
        self.assertNotIn("ABIDJAN", comment)
        self.assertNotIn("majoritairement", comment)
        self.assertIn("6 FCFA", comment)

    def test_geo_comment_supports_no_named_city_rows(self):
        entd = enterprises_fixture()
        entd["Ville"] = "AUTRES"
        self.populate_analysis(entd)
        self.assertNotIn("majoritairement", self.target["A41"].value)
        self.assertIn("6 FCFA", self.target["A41"].value)


class RankingTieTests(unittest.TestCase):
    def test_ties_are_ranked_by_name_then_identifier(self):
        rows = [("N4", "BETA", "0"), ("N3", "ALPHA", "0"), ("N1", "BETA", "0"), ("N2", "ZETA", "50"), ("N5", None, "0")]
        orders = []
        for entries in (rows, rows[::-1]):  # l'ordre de la base ne doit rien changer
            with tempfile.TemporaryDirectory() as temp:
                database = str(Path(temp) / "fixture.duckdb")
                with duckdb.connect(database) as conn:
                    conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
                    conn.execute("INSERT INTO secteur_activite VALUES ('A010101', 'Activité', 'A0101')")
                    for ncc, name, amount in entries:
                        conn.execute("INSERT INTO entreprise (NCC, COD_SECT_ACTI, RAISON_SOCIALE, SIGLE_ENT, SYS_PRAT) "
                                     "VALUES (?, 'A010101', ?, ?, 'NORMAL')", [ncc, name, ncc])
                        conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES (?, 'XB', ?), (?, 'XC', ?)", [ncc, amount] * 2)
                enterprises = image.load_enterprises_from_duckdb(database, "activite")
            workbook = Workbook()
            self.addCleanup(workbook.close)
            va, ca = workbook.active, workbook.create_sheet()
            image.populate_classement_va(va, enterprises, "Essai", "2024")
            image.populate_classement_ca(ca, enterprises)
            orders.append(([va[f"B{row}"].value for row in range(6, 11)], [ca[f"C{row}"].value for row in range(14, 19)]))
        self.assertEqual(orders[0], orders[1])
        self.assertEqual(orders[0], (["N2", "N3", "N1", "N4", "N5"],) * 2)


class LegalFormClassificationTests(unittest.TestCase):
    def test_legal_form_lines_follow_the_dictionary(self):
        # Dictionnaire data/reference/FORME_JURIDIQUE.xlsx : 09 = Autre forme juridique, 10 = Entreprise individuelle.
        # Un code absent du dictionnaire (13, 18, 19...) va dans « Autres » en attendant la correction de la base.
        expected = {
            "01": "Société Anonyme", "02": "Société Anonyme", "03": "SARL", "3": "SARL", "3.0": "SARL",
            "00": "Etablissement public", "0": "Etablissement public", "10": "Entreprise individuelle",
            "09": "Autres", "11": "Autres", "12": "Autres", "13": "Autres", "18": "Autres", "19": "Autres",
            "08": "Autres", "SARL": "Autres", None: "Autres",
        }
        with tempfile.TemporaryDirectory() as temp:
            database = str(Path(temp) / "fixture.duckdb")
            with duckdb.connect(database) as conn:
                conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
                conn.execute("INSERT INTO secteur_activite VALUES ('A010101', 'Activité', 'A0101')")
                for number, code in enumerate(expected):
                    conn.execute(
                        "INSERT INTO entreprise (NCC, COD_SECT_ACTI, RAISON_SOCIALE, COD_FRM_JUR, SYS_PRAT) VALUES (?, 'A010101', ?, ?, 'NORMAL')",
                        [f"E{number}", f"code {code}", code],
                    )
                    conn.execute("INSERT INTO resultat (NCC, CODE, MNT_NET_EXO) VALUES (?, 'XB', '100')", [f"E{number}"])
            enterprises = image.load_enterprises_from_duckdb(database, "activite")
        forms = dict(zip(enterprises["RAISON_SOCIALE"], enterprises["Forme_Juridique"]))
        self.assertEqual(forms, {f"code {code}": label for code, label in expected.items()})
        # Chaque forme doit tomber sur une ligne existante du tableau 1 de la maquette.
        self.assertTrue(set(forms.values()) <= set(image.LEGAL_ORDER))

    def test_grouping_matches_dictionary_labels(self):
        dictionnaire = pd.read_excel(ROOT / "data/reference/FORME_JURIDIQUE.xlsx", dtype=str)
        libelles = {int(code): libelle for code, libelle in zip(dictionnaire["CODE"], dictionnaire["LIBELLE"])}
        self.assertEqual(sorted(libelles), list(range(13)))
        self.assertIn("participation publique", libelles[0])
        self.assertIn("(SA)", libelles[1])
        self.assertIn("(SAS)", libelles[2])
        self.assertIn("(SARL)", libelles[3])
        self.assertIn("Autre forme juridique", libelles[declarations.CODE_FORME_AUTRE])
        self.assertEqual(libelles[10], "Entreprise individuelle")
        self.assertEqual(image.LEGAL_ORDER, ["Etablissement public", "Société Anonyme", "SARL", "Entreprise individuelle", "Autres"])

    def test_codes_outside_dictionary_are_reported(self):
        with duckdb.connect() as conn:
            conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
            for number, code in enumerate(["03", "3.0", "10", "13", "19", "19", None, " ", "SARL"]):
                conn.execute("INSERT INTO entreprise (NCC, COD_FRM_JUR) VALUES (?, ?)", [f"E{number}", code])
            self.assertEqual(declarations.formes_juridiques_hors_dictionnaire(conn), (0, []))  # dictionnaire non chargé
            conn.executemany("INSERT INTO forme_juridique VALUES (?, ?)", [(str(c), f"forme {c}") for c in range(13)])
            self.assertEqual(declarations.formes_juridiques_hors_dictionnaire(conn), (4, ["13", "19", "SARL"]))
        message = declarations.messages_coherence_declarations(
            [{"type": "forme_juridique", "libelle": "code de forme juridique absent du dictionnaire",
              "entreprises": 1298, "codes": ["13", "19"]}])
        self.assertEqual(message, ["1 298 entreprise(s) à vérifier : code de forme juridique absent du dictionnaire (13, 19). "
                                   "Elles sont classées dans « Autre forme juridique » en attendant la correction de la base."])


class EconomicTemplateLayoutTests(unittest.TestCase):
    def setUp(self):
        self.template = Path(__file__).resolve().parents[1] / "Maquette Excel" / "modele_imageeco.xlsx"
        self.workbook = load_workbook(self.template)
        self.addCleanup(self.workbook.close)

    def test_short_geography_clears_old_cities_and_keeps_other_total_rows(self):
        ws = self.workbook["Analyse"]
        old_style = ws["A28"]._style
        old_merges = set(str(item) for item in ws.merged_cells.ranges)
        entd = enterprises_fixture()
        image.populate_analyse_sheet(
            ws, "Essai", image.build_legal_table(entd),
            image.build_geo_table(entd),
            image.build_size_table(entd),
            {"ca": 60, "va": 12, "resultat": 6, "effectif": 6}, "2024",
        )
        self.assertEqual(ws["A25"].value, "ABIDJAN")
        self.assertEqual(ws["C25"].value, 3)
        self.assertTrue(all(ws[f"A{row}"].value is None for row in range(26, 38)))
        self.assertEqual([row for row in range(25, 40) if ws.row_dimensions[row].hidden], list(range(26, 38)))
        self.assertEqual(ws["A38"].value, "AUTRES")
        self.assertEqual(ws["C38"].value, 0)
        self.assertEqual(ws["A39"].value, "TOTAL")
        self.assertEqual(ws["C39"].value, 3)
        self.assertEqual(ws["E39"].value, 60)
        self.assertEqual(ws["A28"]._style, old_style)
        self.assertEqual(set(str(item) for item in ws.merged_cells.ranges), old_merges)

    def test_geography_lists_the_main_cities_of_the_unit(self):
        # V00 : 15 entreprises, V01 : 14... V14 : 1 ; BONON et V13 à égalité (2) ; une ville non renseignée.
        cities = [f"V{number:02d}" for number in range(15) for _ in range(15 - number)] + ["BONON"] * 2 + ["AUTRES"]
        cities = [city.replace("V", "VILLE ").translate(str.maketrans("0123456789", "ABCDEFGHIJ")) for city in cities]
        entd = pd.concat([enterprises_fixture().head(1)] * len(cities), ignore_index=True).assign(Ville=cities)
        geo = image.build_geo_table(entd).set_index("Localité")["Nombre d'entreprises"]
        self.assertEqual(list(geo.items())[:2], [("VILLE AA", 15), ("VILLE AB", 14)])
        self.assertEqual(len(geo), 15)  # 13 villes, AUTRES et TOTAL
        self.assertEqual(geo["AUTRES"], 2 + 1 + 2 + 1)  # 14e et 15e villes, BONON et non renseignée
        self.assertEqual(geo["TOTAL"], len(cities))
        tied = image.villes_principales(pd.Series(["B", "A", "C", "C", "AUTRES", "AUTRES", "AUTRES"]))
        self.assertEqual(tied, ["C", "A", "B"])
        self.assertEqual(image.villes_principales(pd.Series(["AUTRES"])), [])

    def test_geo_comment_names_every_city_tied_for_first_place(self):
        ws = self.workbook["Analyse"]
        for cities, expected in [
            (["DALOA", "BONON", "ABIDJAN"], "Les localités qui regroupent le plus d'entreprises renseignées sont, à égalité, ABIDJAN, BONON et DALOA."),
            (["DALOA", "DALOA", "ABIDJAN"], "La localité qui regroupe le plus d'entreprises renseignées est DALOA."),
        ]:
            with self.subTest(cities=cities):
                entd = enterprises_fixture().assign(Ville=cities)
                image.populate_analyse_sheet(
                    ws, "Essai", image.build_legal_table(entd), image.build_geo_table(entd), image.build_size_table(entd),
                    {"ca": 60, "va": 12, "resultat": 6, "effectif": 6}, "2024",
                )
                self.assertTrue(ws["A41"].value.startswith(expected), ws["A41"].value)

    def test_rankings_saved_print_areas_cover_all_rows_and_amount_columns(self):
        for sheet, count, expected_bounds in [
            ("ClassementVA", 350, (1, 1, 5, 355)),
            ("ClassementCA", 141, (1, 1, 6, 154)),
            ("ClassementCA", 3, (1, 1, 6, 16)),
        ]:
            with self.subTest(sheet=sheet, count=count):
                entd = pd.concat([enterprises_fixture()] * count, ignore_index=True).head(count)
                workbook = load_workbook(self.template)
                self.addCleanup(workbook.close)
                ws = workbook[sheet]
                if sheet == "ClassementVA":
                    image.populate_classement_va(ws, entd, "Essai", "2024")
                else:
                    image.populate_classement_ca(ws, entd)
                with tempfile.TemporaryDirectory() as temp:
                    output = Path(temp) / "ranking.xlsx"
                    workbook.save(output)
                    with output.open("rb") as stream:
                        saved = load_workbook(stream)
                    try:
                        print_range = str(saved[sheet].print_area).split("!", 1)[1]
                        self.assertEqual(range_boundaries(print_range), expected_bounds)
                        final_row = expected_bounds[3]
                        amount_column = expected_bounds[2]
                        self.assertIsNotNone(saved[sheet].cell(final_row, amount_column).value)
                    finally:
                        saved.close()


class EconomicWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.template = self.root / "template.xlsx"
        workbook = Workbook()
        workbook.active.title = "Analyse"
        for name in ("EffectifSalaire", "BilanTFT", "Ratio (2)", "ClassementVA", "ClassementCA"):
            workbook.create_sheet(name)
        workbook.save(self.template)
        workbook.close()
        self.workspace = self.root / "images"
        self.workspace.mkdir()
        self.sentinel = self.workspace / "user_file.txt"
        self.sentinel.write_text("keep", encoding="utf-8")
        self.source_paths = []
        real_load_workbook = image.load_workbook

        def tracked_load_workbook(*args, **kwargs):
            workbook = real_load_workbook(*args, **kwargs)
            self.addCleanup(workbook.close)
            return workbook

        workbook_patch = patch.object(image, "load_workbook", side_effect=tracked_load_workbook)
        workbook_patch.start()
        self.addCleanup(workbook_patch.stop)
        for name, value in [
            ("infer_exercice", "2023"), ("load_labels", {"01": "Essai"}),
            ("load_enterprises_from_duckdb", enterprises_fixture()),
        ]:
            mocked = patch.object(image, name, return_value=value)
            mocked.start()
            self.addCleanup(mocked.stop)
        source_patch = patch.object(image, "generate_centrale_sources", side_effect=self.create_source)
        source_patch.start()
        self.addCleanup(source_patch.stop)

    def create_source(self, database, niveau, codes, path):
        workbook = Workbook()
        workbook.remove(workbook.active)
        for number, code in enumerate(codes):
            sheet = workbook.create_sheet(f"DIVISION {code}")
            sheet["I168"] = 123 + number
            sheet["E264"] = "N/A"
        workbook.save(path)
        workbook.close()
        self.source_paths.append(path)

    def produce(self, **kwargs):
        return image.produire_images_economiques("unused.db", str(self.template), "division", ["01"], **kwargs)

    def test_supplied_workspace_contains_final_artifact_and_no_source(self):
        output = self.produce(work_dir=self.workspace)
        self.assertEqual(output.parent, self.workspace / "sorties")
        self.assertTrue(output.is_file())
        self.assertTrue(self.sentinel.is_file())
        self.assertTrue(self.source_paths)
        self.assertTrue(all(not path.exists() for path in self.source_paths))
        workbook = load_workbook(output, read_only=True)
        try:
            self.assertIn("123 FCFA", workbook["BilanTFT"]["A134"].value)
            self.assertEqual(len(workbook.sheetnames), 6)
        finally:
            workbook.close()

    def test_wrong_template_fails_before_any_unit_is_computed(self):
        wrong = self.root / "centrale.xlsx"
        workbook = Workbook()
        workbook.active.title = "DIVISION 01"
        workbook.save(wrong)
        workbook.close()
        with self.assertRaisesRegex(ValueError, "« Analyse »"):
            image.produire_images_economiques("unused.db", str(wrong), "division", ["01"], work_dir=self.workspace)
        self.assertEqual(self.source_paths, [])

    def test_failure_preserves_supplied_workspace_but_removes_temporary_source(self):
        with patch.object(image, "populate_ratio_sheet", side_effect=RuntimeError("test failure")):
            with self.assertRaisesRegex(RuntimeError, "test failure"):
                self.produce(work_dir=self.workspace)
        self.assertTrue(self.sentinel.is_file())
        self.assertTrue(self.source_paths)
        self.assertTrue(all(not path.exists() for path in self.source_paths))

    def several_units(self, count):
        """Unités de 1 à ``count`` entreprises, toutes calculées par une seule source."""
        codes = [f"{number:02d}" for number in range(1, count + 1)]
        entd = pd.concat([enterprises_fixture().head(1).assign(Division=code, RAISON_SOCIALE=f"{code}-{rank}")
                          for number, code in enumerate(codes, start=1) for rank in range(number)], ignore_index=True)
        self.enterContext(patch.object(image, "load_enterprises_from_duckdb", return_value=entd))
        return codes

    def cells(self, archive):
        with zipfile.ZipFile(archive) as files:
            content = {}
            for name in files.namelist():
                workbook = load_workbook(io.BytesIO(files.read(name)))
                content[name] = {(ws.title, cell.coordinate): cell.value for ws in workbook for row in ws for cell in row}
                workbook.close()
            return content

    def test_parallel_filling_gives_the_same_files_as_one_process(self):
        codes = self.several_units(5)
        contents, logs = {}, {}
        for processes in (1, 2):
            workspace = self.root / f"images_{processes}"
            workspace.mkdir()
            log = io.StringIO()
            with patch.object(image, "nombre_processus", return_value=processes), contextlib.redirect_stdout(log):
                output = image.produire_images_economiques("unused.db", str(self.template), "division", codes, work_dir=workspace)
            contents[processes], logs[processes] = self.cells(output), log.getvalue()
            self.assertEqual([path.name for path in workspace.iterdir()], ["sorties"])  # ni source ni lot restants
        self.assertEqual(len(self.source_paths), 2)  # une passe de calcul par production, quel que soit le nombre d'unités
        self.assertEqual(list(contents[1]), list(contents[2]))
        self.assertEqual(contents[1], contents[2])
        for number, code in enumerate(codes):
            name = next(name for name in contents[2] if f"DIVISION {code})" in name)
            self.assertIn(f"{123 + number} FCFA", contents[2][name]["BilanTFT", "A134"])
            self.assertEqual(contents[2][name]["ClassementVA", "A6"], f"{code}-0")
            self.assertRegex(logs[2], rf"Image économique DIVISION {code} terminée \(\d/5\)")
        # Écarts de la source factice : mêmes alertes, transmises aussi par les processus séparés.
        alerts = {processes: [line for line in log.splitlines() if line.startswith(image.PREFIXE_ALERTE)] for processes, log in logs.items()}
        self.assertEqual(len(alerts[1]), 5)
        self.assertEqual(alerts[1], alerts[2])

    def test_parallel_failure_names_the_unit_and_stops(self):
        codes = self.several_units(4)
        # Une colonne absente fait échouer le remplissage dans le processus séparé.
        broken = image.load_enterprises_from_duckdb.return_value.drop(columns="Valeur_Ajoutee")
        with patch.object(image, "load_enterprises_from_duckdb", return_value=broken), \
                patch.object(image, "nombre_processus", return_value=2):
            with self.assertRaisesRegex(RuntimeError, r"Le remplissage de l'image 0\d a échoué : KeyError"):
                image.produire_images_economiques("unused.db", str(self.template), "division", codes, work_dir=self.workspace)
        self.assertEqual(sorted(path.name for path in self.workspace.iterdir()), ["sorties", "user_file.txt"])

    def test_missing_source_sheet_is_reported(self):
        codes = self.several_units(2)
        with patch.object(image, "generate_centrale_sources",
                          side_effect=lambda database, niveau, codes, path: self.create_source(database, niveau, codes[:1], path)):
            with self.assertRaisesRegex(KeyError, "DIVISION 02"):
                image.produire_images_economiques("unused.db", str(self.template), "division", codes, work_dir=self.workspace)
        self.assertEqual(sorted(path.name for path in self.workspace.iterdir()), ["sorties", "user_file.txt"])

    def test_process_count_stays_bounded(self):
        with patch.object(image.os, "cpu_count", return_value=12):
            self.assertEqual([image.nombre_processus(n) for n in (1, 3, 4, 7, 8, 300)], [1, 1, 2, 3, 4, 4])
        with patch.object(image.os, "cpu_count", return_value=2):
            self.assertEqual(image.nombre_processus(300), 1)

    def test_failure_removes_automatically_owned_workspace(self):
        owned = self.root / "automatically_owned"
        owned.mkdir()
        with patch.object(image.tempfile, "mkdtemp", return_value=str(owned)):
            with patch.object(image, "populate_ratio_sheet", side_effect=RuntimeError("test failure")):
                with self.assertRaisesRegex(RuntimeError, "test failure"):
                    self.produce()
        self.assertFalse(owned.exists())


if __name__ == "__main__":
    unittest.main()
