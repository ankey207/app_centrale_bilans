"""Contrôle de la maquette avant production : immédiat, précis et sans faux blocage."""
from __future__ import annotations

import logging
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import duckdb
from openpyxl import Workbook


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "APP"))
import module_image_economique as image  # noqa: E402
import pilotage_production as pilotage  # noqa: E402


MAQUETTES = ROOT / "Maquette Excel"
FICHIERS = {
    "synthese": "modele_centrale_synthese.xlsx",
    "image": "modele_imageeco.xlsx",
    "division": "modele_centrale_division_v2.xlsx",
    "groupe": "modele_centrale_groupe_v2.xlsx",
    "activite": "modele_centrale_activite_v2.xlsx",
}


def classeur(chemin: Path, feuilles) -> Path:
    workbook = Workbook()
    workbook.active.title = feuilles[0]
    for nom in feuilles[1:]:
        workbook.create_sheet(nom)
    workbook.save(chemin)
    workbook.close()
    return chemin


class MaquettesFourniesTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.feuilles = {famille: pilotage.lire_feuilles_maquette(MAQUETTES / fichier) for famille, fichier in FICHIERS.items()}

    def test_chaque_production_accepte_sa_maquette_et_refuse_les_autres(self):
        for production in pilotage.PRODUCTIONS:
            attendue = pilotage.famille_attendue(production)
            for famille, feuilles in self.feuilles.items():
                with self.subTest(production=production, maquette=FICHIERS[famille]):
                    message = pilotage.diagnostiquer_maquette(feuilles, production)
                    if famille == attendue:
                        self.assertIsNone(message)
                    else:
                        # Le message nomme la maquette attendue et celle qui a été chargée.
                        self.assertIn(FICHIERS[attendue], message)
                        self.assertIn(FICHIERS[famille], message)

    def test_maquettes_fournies_contiennent_toutes_les_feuilles_fixes(self):
        self.assertIsNone(pilotage.diagnostiquer_maquette(self.feuilles["synthese"], "Synthese et analyse"))
        self.assertIsNone(pilotage.diagnostiquer_maquette(
            self.feuilles["division"], "Divisions - complet", [], toutes_les_unites=True
        ))


class DiagnosticTests(unittest.TestCase):
    def test_fichier_qui_n_est_pas_un_classeur(self):
        with tempfile.TemporaryDirectory() as dossier:
            faux = Path(dossier) / "modele.xlsx"
            faux.write_bytes(b"pas un classeur")
            self.assertIsNone(pilotage.lire_feuilles_maquette(faux))
            self.assertIn("n'est pas un classeur Excel", pilotage.controler_maquette(faux, "Synthese et analyse"))

    def test_feuilles_d_unites_et_de_controle_manquantes(self):
        feuilles = ["DIVISION A01"]
        selection = pilotage.diagnostiquer_maquette(feuilles, "Divisions - detail", ["A01", "A02"])
        self.assertIn("« DIVISION A02 »", selection)
        self.assertNotIn("DivisionsEntreprise", selection)
        toutes = pilotage.diagnostiquer_maquette(feuilles, "Divisions - complet", ["A01"], toutes_les_unites=True)
        for nom in pilotage.FEUILLES_CONTROLE_DIVISIONS:
            self.assertIn(nom, toutes)
        # Comme le moteur, la casse des noms de feuilles est ignorée.
        self.assertIsNone(pilotage.diagnostiquer_maquette(feuilles, "Divisions - detail", ["a01"]))

    def test_longue_liste_de_feuilles_manquantes_est_resumee(self):
        message = pilotage.diagnostiquer_maquette(["ACTIVITE X"], "Activites - complet", [f"A{i:06d}" for i in range(20)])
        self.assertIn("20 feuille(s)", message)
        self.assertIn("et 12 autre(s)", message)

    def test_maquette_image_incomplete_reste_reconnue(self):
        feuilles = [nom for nom in image.FEUILLES_MODELE if nom != "ClassementCA"]
        message = pilotage.diagnostiquer_maquette(feuilles, "Image economique - Groupes")
        self.assertIn("« ClassementCA »", message)
        self.assertNotIn("synthèse", message)

    def test_unites_lues_dans_la_base_comme_le_fait_le_moteur(self):
        with tempfile.TemporaryDirectory() as dossier:
            base = Path(dossier) / "base.duckdb"
            with duckdb.connect(str(base)) as conn:
                conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
                conn.execute("""
                    INSERT INTO secteur_activite VALUES ('A010101', 'Activite A', 'A0101'), ('B030101', 'Activite B', 'B0301');
                """)
            maquette = classeur(Path(dossier) / "modele.xlsx", ["ACTIVITE A010101"])
            self.assertIsNone(pilotage.controler_maquette(maquette, "Activites - complet", base, ["A010101"]))
            self.assertIn("« ACTIVITE B030101 »", pilotage.controler_maquette(maquette, "Activites - complet", base, None))
            # Sans base, seule la famille de la maquette est contrôlée.
            self.assertIsNone(pilotage.controler_maquette(maquette, "Activites - complet"))

    def test_lancement_refuse_avant_tout_calcul(self):
        with tempfile.TemporaryDirectory() as dossier:
            maquette = classeur(Path(dossier) / "modele.xlsx", list(image.FEUILLES_MODELE))
            with patch.object(pilotage.moteur, "centrale_synthese_analyse", side_effect=AssertionError("moteur lancé")):
                debut = time.perf_counter()
                with self.assertRaisesRegex(ValueError, "maquette de synthèse"):
                    pilotage.execute_production("Synthese et analyse", "inutile.duckdb", str(maquette), None)
                self.assertLess(time.perf_counter() - debut, 5)


class PageProductionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        logger = logging.getLogger("streamlit.runtime.scriptrunner_utils.script_run_context")
        previous_disabled = logger.disabled
        logger.disabled = True
        cls.addClassCleanup(setattr, logger, "disabled", previous_disabled)

    def test_maquette_incompatible_signalee_aussitot_et_lancement_bloque(self):
        import io
        import streamlit as st
        from streamlit.testing.v1 import AppTest

        class Upload(io.BytesIO):
            def __init__(self, path: Path, file_id: str):
                data = path.read_bytes()
                super().__init__(data)
                self.name, self.file_id, self.size = path.name, file_id, len(data)

        uploads = {"Base DuckDB": None, "Maquette Excel": Upload(MAQUETTES / FICHIERS["division"], "division")}
        self.enterContext(patch.object(st, "file_uploader", side_effect=lambda label, **kwargs: uploads[label]))
        self.enterContext(patch.object(pilotage, "run_production_with_tracking", side_effect=AssertionError("production lancée")))
        app = AppTest.from_file(str(ROOT / "APP" / "streamlit_app.py"), default_timeout=30).run()
        self.addCleanup(lambda: [app.session_state.__delitem__(cle) for cle in list(app.session_state)])

        # Production par défaut « Synthese et analyse » avec la maquette Divisions.
        self.assertFalse(app.exception)
        self.assertEqual(app.error[0].proto.title, "Maquette incompatible")
        self.assertIn("modele_centrale_synthese.xlsx", app.error[0].value)
        self.assertTrue(app.button(key="launch_production_button").disabled)

        app.selectbox(key="production_type").select("Divisions - complet").run()
        self.assertFalse(app.error)
        self.assertFalse(app.button(key="launch_production_button").disabled)


if __name__ == "__main__":
    unittest.main()
