"""Exercise the Streamlit app through its real entry point and pages."""
from __future__ import annotations

import gc
import io
import logging
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
import warnings
import zipfile

import duckdb
from openpyxl import Workbook
import streamlit as st
from streamlit.testing.v1 import AppTest


ROOT = Path(__file__).resolve().parents[1]
APP_DIR = ROOT / "APP"
ENTRYPOINT = APP_DIR / "streamlit_app.py"
sys.path.insert(0, str(APP_DIR))
import pilotage_production as pilotage  # noqa: E402


def workbook_bytes(sheet_names) -> bytes:
    workbook = Workbook()
    workbook.active.title = sheet_names[0]
    for name in sheet_names[1:]:
        workbook.create_sheet(name)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def open_app() -> AppTest:
    # The entry point renders its default page: Production.
    return AppTest.from_file(str(ENTRYPOINT), default_timeout=30).run()


class Upload(io.BytesIO):
    def __init__(self, data: bytes, name: str, file_id: str):
        super().__init__(data)
        self.name = name
        self.file_id = file_id
        self.size = len(data)


class UploadLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="upload_test_")
        self.addCleanup(self.directory.cleanup)
        previous_tempdir = tempfile.tempdir
        tempfile.tempdir = self.directory.name
        self.addCleanup(setattr, tempfile, "tempdir", previous_tempdir)
        self.ui = pilotage
        self.enterContext(patch.object(pilotage, "st", types.SimpleNamespace(session_state={})))
        self.paths = []

    def tearDown(self):
        self.ui.st.session_state.clear()
        gc.collect()
        # Clean the deliberately leaked baseline files after red tests, too.
        for path in self.paths:
            path.unlink(missing_ok=True)

    def save(self, upload, suffix=".duckdb"):
        path = self.ui.save_upload(upload, suffix)
        if path is not None:
            self.paths.append(path)
        return path

    def test_same_uploaded_file_is_reused_across_reruns(self):
        first = self.save(Upload(b"database", "base.duckdb", "one"))
        repeated = self.save(Upload(b"database", "base.duckdb", "one"))
        self.assertEqual(first, repeated)
        self.assertEqual(repeated.read_bytes(), b"database")

    def test_replacement_removes_only_the_previous_uploaded_file(self):
        first = self.save(Upload(b"old", "base.duckdb", "one"))
        template = self.save(Upload(b"template", "template.xlsx", "excel"), ".xlsx")
        replacement = self.save(Upload(b"new", "base.duckdb", "two"))
        self.assertFalse(first.exists())
        self.assertEqual(replacement.read_bytes(), b"new")
        self.assertEqual(template.read_bytes(), b"template")

    def test_removing_upload_releases_its_file(self):
        first = self.save(Upload(b"database", "base.duckdb", "one"))
        self.assertIsNone(self.save(None))
        self.assertFalse(first.exists())

    def test_releasing_session_state_releases_import_files(self):
        first = self.save(Upload(b"database", "base.duckdb", "one"))
        with warnings.catch_warnings(record=True) as cleanup_warnings:
            warnings.simplefilter("always", ResourceWarning)
            self.ui.st.session_state.clear()
            gc.collect()
        self.assertFalse(first.exists())
        self.assertEqual([warning for warning in cleanup_warnings if warning.category is ResourceWarning], [])


class ProductionPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # AppTest's deliberate access from the unittest thread has no UI context.
        logger = logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context")
        previous_disabled = logger.disabled
        logger.disabled = True
        cls.addClassCleanup(setattr, logger, "disabled", previous_disabled)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="workflow_test_")
        self.addCleanup(self.directory.cleanup)
        previous_tempdir = tempfile.tempdir
        tempfile.tempdir = self.directory.name
        self.addCleanup(setattr, tempfile, "tempdir", previous_tempdir)
        db_path = Path(self.directory.name) / "fixture.duckdb"
        with duckdb.connect(str(db_path)) as conn:
            conn.execute("CREATE TABLE fixture (value INTEGER)")
        self.db_upload = Upload(db_path.read_bytes(), "base.duckdb", "db-one")
        # Maquette de synthèse minimale : la production par défaut est « Synthese et analyse ».
        self.template_bytes = workbook_bytes(pilotage.FEUILLES_SYNTHESE)
        self.excel_upload = Upload(self.template_bytes, "template.xlsx", "excel-one")
        self.ui = pilotage
        # Ces tests de cycle de vie utilisent une base sans liasse comptable.
        self.enterContext(patch.object(pilotage, "avertissements_declarations", lambda *args: []))
        uploads = {"Base DuckDB": self.db_upload, "Maquette Excel": self.excel_upload}

        def produce(production, db_path, excel_path, *args):
            # The expensive business engine is replaced; its actual file side
            # effects remain so the page's ownership/cleanup is exercised.
            state = self.ui.st.session_state
            state["test_input_templates"] = state.get("test_input_templates", []) + [
                Path(excel_path).read_bytes()
            ]
            state["test_production_paths"] = state.get("test_production_paths", []) + [excel_path]
            Path(excel_path).write_bytes(b"produced workbook")
            if state.get("test_fail_next", False):
                return None, "failed log", RuntimeError("fixture failure"), "fixture traceback", None
            if state.get("test_zip", False):
                output = Path(excel_path).parent / "images" / "result.zip"
                output.parent.mkdir()
                output.write_bytes(b"produced archive")
                state["test_zip_path"] = str(output)
                return True, "archive log", None, None, str(output)
            if state.get("test_partial", False):
                return self.ui.moteur.ProductionIncomplete({"Bilan": "fixture block failure"}), "partial log", None, None, None
            return True, "completed log", None, None, None

        self.enterContext(patch.object(pilotage, "run_production_with_tracking", produce))
        self.enterContext(patch.object(st, "file_uploader", side_effect=lambda label, **kwargs: uploads[label]))
        self.app = open_app()
        self.assertEqual(len(self.app.exception), 0)

    def tearDown(self):
        # Session-owned files should disappear when the session is released.
        state = self.app.session_state
        try:
            paths = state["test_production_paths"]
        except KeyError:
            paths = []
        for key in list(state):
            del state[key]
        gc.collect()
        for path in paths:
            Path(path).unlink(missing_ok=True)

    def launch(self):
        self.app.button(key="launch_production_button").click().run()

    def test_download_and_success_survive_unrelated_rerun(self):
        self.launch()
        self.assertEqual(len(self.app.get("download_button")), 1)
        self.app.run()
        self.assertEqual(len(self.app.get("download_button")), 1)
        self.assertEqual(len(self.app.success), 1)
        self.assertEqual(len(self.app.session_state["test_production_paths"]), 1)

    def test_download_does_not_trigger_a_rerun(self):
        self.launch()
        download = self.app.get("download_button")[0]
        self.assertTrue(download.proto.ignore_rerun)

    def test_each_production_uses_a_fresh_copy_and_cleans_its_work_directory(self):
        self.launch()
        first_path = Path(self.app.session_state["test_production_paths"][0])
        self.assertFalse(first_path.parent.exists())
        self.launch()
        self.assertEqual(self.app.session_state["test_input_templates"], [
            self.template_bytes, self.template_bytes
        ])
        second_path = Path(self.app.session_state["test_production_paths"][1])
        self.assertNotEqual(first_path, second_path)
        self.assertFalse(second_path.parent.exists())

    def test_zip_is_read_before_cleanup_and_remains_available(self):
        self.app.session_state["test_zip"] = True
        self.launch()
        self.assertFalse(Path(self.app.session_state["test_zip_path"]).exists())
        result = self.app.session_state["production_result"]
        self.assertEqual(result["data"], b"produced archive")
        self.assertEqual(result["mime_type"], "application/zip")
        self.assertEqual(result["download_name"], "result.zip")
        self.app.run()
        self.assertEqual(len(self.app.get("download_button")), 1)

    def test_failure_cleans_work_files_and_replaces_previous_success(self):
        self.launch()
        self.app.session_state["test_fail_next"] = True
        self.launch()
        failed_path = Path(self.app.session_state["test_production_paths"][-1])
        self.assertFalse(failed_path.parent.exists())
        self.app.run()
        self.assertEqual(len(self.app.get("download_button")), 0)
        self.assertEqual(len(self.app.success), 0)
        self.assertGreater(len(self.app.error), 0)
        self.assertEqual(self.app.session_state["production_result"]["log"], "failed log")

    def test_partial_status_and_logs_survive_rerun(self):
        self.app.session_state["test_partial"] = True
        self.launch()
        self.app.run()
        self.assertEqual(len(self.app.warning), 1)
        self.assertIn("Bilan", self.app.warning[0].value)
        self.assertEqual(len(self.app.get("download_button")), 1)
        self.assertEqual(self.app.session_state["production_result"]["log"], "partial log")
        self.assertEqual(self.app.session_state["production_result"]["data"], b"produced workbook")

    def test_declaration_warnings_survive_rerun_and_allow_download(self):
        self.enterContext(patch.object(pilotage, "avertissements_declarations", lambda *args: ["Valeurs déclarées conservées"]))
        self.launch()
        self.app.run()
        self.assertEqual(len(self.app.warning),1)
        self.assertIn("Valeurs déclarées conservées",self.app.warning[0].value)
        self.assertEqual(len(self.app.get("download_button")),1)


class SelectionAndImageTrackingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logger = logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context")
        previous_disabled = logger.disabled
        logger.disabled = True
        cls.addClassCleanup(setattr, logger, "disabled", previous_disabled)

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="selection_tracking_test_")
        self.addCleanup(self.directory.cleanup)
        previous_tempdir = tempfile.tempdir
        tempfile.tempdir = self.directory.name
        self.addCleanup(setattr, tempfile, "tempdir", previous_tempdir)
        self.database = Path(self.directory.name) / "fixture.duckdb"
        with duckdb.connect(str(self.database)) as conn:
            conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
            conn.execute("""
                INSERT INTO activites VALUES
                    ('CLASS_A', 'Classe connue', ' A010101 '),
                    ('CLASS_B', 'Classe sans entreprise', 'B030101');
                INSERT INTO secteur_activite VALUES
                    (' A010101 ', 'Activite connue', ' A0101 '),
                    (' A020103 ', 'Activite de secours', ' A0201 '),
                    ('B030101', 'Activite sans entreprise', 'B0301'),
                    ('NR00000', 'Non renseignee', NULL),
                    ('   ', 'Code vide', NULL);
                INSERT INTO sous_division_activite VALUES
                    ('A0101', 'Groupe A', ' A01 '),
                    ('A0201', 'Groupe de secours', 'A02'),
                    ('B0301', 'Groupe sans entreprise', 'B03');
                INSERT INTO entreprise
                    (NCC, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI,
                     RAISON_SOCIALE, VILLE_ENT, COD_FRM_JUR, SYS_PRAT)
                VALUES
                    ('E1', 'CLASS_A', 'B030101', 'FAUX', 'Classe prioritaire', 'ABIDJAN', '3', 'NORMAL'),
                    ('E2', 'INCONNUE', ' A020103 ', 'FAUX', 'Secteur de secours', 'ABIDJAN', '3', 'NORMAL'),
                    ('E3', NULL, NULL, NULL, 'Non renseignee', 'ABIDJAN', '3', 'NORMAL');
                INSERT INTO resultat (NCC, CODE, MNT_NET_EXO, EXERCICE)
                VALUES ('E1', 'XB', '100', '2024'), ('E2', 'XB', '200', '2024');
            """)
        self.original_database = self.database.read_bytes()
        self.ui = pilotage
        template = Path(self.directory.name) / "template.xlsx"
        workbook = Workbook()
        workbook.active.title = "Analyse"
        for name in ("EffectifSalaire", "BilanTFT", "Ratio (2)", "ClassementVA", "ClassementCA"):
            workbook.create_sheet(name)
        workbook.save(template)
        workbook.close()
        self.original_template = template.read_bytes()
        self.uploads = {
            "Base DuckDB": Upload(self.original_database, "base.duckdb", "selection-db"),
            "Maquette Excel": Upload(self.original_template, "template.xlsx", "selection-excel"),
        }
        self.source_paths = []

        def create_source(database, niveau, codes, source):
            # Keep real image generation, packaging and logging; replace only
            # the independent central-balance calculation with a tiny workbook.
            workbook = Workbook()
            workbook.remove(workbook.active)
            for code in codes:
                sheet = workbook.create_sheet(f"{self.ui.imageeco.unit_prefix(niveau)} {code}")
                sheet["I168"] = 123
                sheet["E264"] = "N/A"
            workbook.save(source)
            workbook.close()
            self.source_paths.append(source)

        self.create_source = create_source
        self.app = None

    def tearDown(self):
        if self.app is not None:
            for key in list(self.app.session_state):
                del self.app.session_state[key]
        gc.collect()
        self.assertEqual(self.database.read_bytes(), self.original_database)

    def page(self):
        self.enterContext(patch.object(st, "file_uploader", side_effect=lambda label, **kwargs: self.uploads[label]))
        self.enterContext(patch.object(pilotage.imageeco, "generate_centrale_sources", side_effect=self.create_source))
        self.app = open_app()
        self.assertEqual(len(self.app.exception), 0)
        return self.app

    def test_activity_selection_includes_referenced_fallback_and_excludes_unknown_unit(self):
        app = self.page()
        app.selectbox(key="production_type").select("Activites - detail").run()
        app.segmented_control(key="production_portee_activite").set_value("specifiques").run()
        units = app.multiselect(key="production_unites_activite")
        self.assertEqual(units.options, ["A010101", "A020103", "B030101"])
        units.select("A020103").run()
        self.assertEqual(app.multiselect(key="production_unites_activite").value, ["A020103"])
        self.assertEqual(len(app.exception), 0)

    def test_group_and_division_selectors_use_the_prepared_reference_codes(self):
        self.assertEqual(self.ui.list_groups_from_db(str(self.database)), ["A0101", "A0201", "B0301"])
        self.assertEqual(self.ui.list_divisions_from_db(str(self.database)), ["A01", "A02", "B03"])

    def test_image_tracking_plans_only_units_with_attached_enterprises(self):
        for production, expected in [
            ("Image economique - Activites", ["A010101", "A020103"]),
            ("Image economique - Groupes", ["A0101", "A0201"]),
            ("Image economique - Divisions", ["A01", "A02"]),
        ]:
            with self.subTest(production=production):
                self.assertEqual(self.ui.resolve_tracking_units(production, str(self.database), None, None, None), expected)

    def test_specific_image_tracking_excludes_selected_empty_units(self):
        for production, divisions, groups, activities, expected in [
            ("Image economique - Activites", None, None, ["B030101", "A020103"], ["A020103"]),
            ("Image economique - Groupes", None, ["B0301", "A0201"], None, ["A0201"]),
            ("Image economique - Divisions", ["B03", "A02"], None, None, ["A02"]),
        ]:
            with self.subTest(production=production):
                self.assertEqual(self.ui.resolve_tracking_units(production, str(self.database), divisions, groups, activities), expected)

    def test_image_completion_counts_only_reported_planned_outputs(self):
        tracker = self.ui.ProductionTracker("Image economique - Activites", ["A010101", "A020103"], ["image"])
        tracker.update("Image économique ACTIVITE A020103 terminée (1/2)")
        tracker.update("Image économique ACTIVITE C040101 terminée (2/2)")
        tracker.mark_complete()
        self.assertEqual(tracker.completed_work_count, 1)
        self.assertEqual(tracker.total_work_count, 2)
        self.assertEqual(tracker.global_percent, 50)

    def test_image_metrics_match_the_real_archive_at_each_level(self):
        app = self.page()
        # Deux processus de remplissage : la progression affichée vient de leurs messages.
        self.enterContext(patch.object(pilotage.imageeco, "nombre_processus", return_value=2))
        for production, expected_codes in [
            ("Image economique - Activites", ["A010101", "A020103"]),
            ("Image economique - Groupes", ["A0101", "A0201"]),
            ("Image economique - Divisions", ["A01", "A02"]),
        ]:
            with self.subTest(production=production):
                app.selectbox(key="production_type").select(production).run()
                app.button(key="launch_production_button").click().run(timeout=15)
                self.assertEqual(len(app.exception), 0)
                result = app.session_state["production_result"]
                self.assertEqual(result["status"], "success", result.get("log"))
                self.assertEqual(app.metric[0].value, "2/2")
                self.assertEqual(app.metric[0].delta, "100%")
                # Les totaux de la source factice diffèrent des entreprises : chaque unité est signalée à l'écran.
                self.assertEqual(len(result["ecarts"]), 2)
                messages = [warning.value for warning in app.warning]
                for code in expected_codes:
                    self.assertTrue(any(f" {code} : " in message and "écart" in message for message in messages), messages)
                with zipfile.ZipFile(io.BytesIO(result["data"])) as archive:
                    names = archive.namelist()
                self.assertEqual(len(names), 2)
                for code in expected_codes:
                    self.assertTrue(any(f" {code})" in name for name in names), names)
                self.assertTrue(all(not path.exists() for path in self.source_paths))
                self.assertEqual(self.uploads["Maquette Excel"].getvalue(), self.original_template)


class NavigationTests(unittest.TestCase):
    PAGES = [
        ("app_pages/production.py", "Paramètres de production"),
        ("app_pages/documentation.py", "Documentation technique et fonctionnelle"),
        ("app_pages/definitions_indicateurs.py", "Définition des indicateurs"),
        ("app_pages/a_propos.py", "À propos"),
    ]

    @classmethod
    def setUpClass(cls):
        logger = logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context")
        previous_disabled = logger.disabled
        logger.disabled = True
        cls.addClassCleanup(setattr, logger, "disabled", previous_disabled)

    def test_each_page_renders_its_content_without_error(self):
        app = open_app()
        self.assertFalse(app.exception)
        self.assertEqual(app.title[0].value, "Centrale de bilans et images économiques")
        for page, heading in self.PAGES:
            with self.subTest(page=page):
                app.switch_page(page).run()
                self.assertFalse(app.exception)
                self.assertIn(heading, [element.value for element in [*app.header, *app.subheader]])
                # Contenu présent : pas d'avertissement « Contenu indisponible ».
                self.assertFalse(app.warning)
                self.assertFalse([element.value for element in app.markdown if "<div" in element.value or "<p>" in element.value])
                if page.endswith("definitions_indicateurs.py"):
                    self.assertEqual(len(app.table), 5)

    def test_interface_uses_native_elements_and_theme_instead_of_html_and_css(self):
        sources = [ENTRYPOINT, APP_DIR / "pilotage_production.py", *sorted((APP_DIR / "app_pages").glob("*.py"))]
        for source in sources:
            with self.subTest(source=source.name):
                text = source.read_text(encoding="utf-8")
                for forbidden in ("unsafe_allow_html", "<style", "st.html(", "components.v1", "use_container_width"):
                    self.assertNotIn(forbidden, text)
        self.assertTrue((APP_DIR / ".streamlit" / "config.toml").is_file())


if __name__ == "__main__":
    unittest.main()
