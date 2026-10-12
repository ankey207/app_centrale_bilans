"""Même rattachement d'activité pour les synthèses et les images."""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "APP"))

import duckdb
import module_centrale_bilan_web as moteur
import module_image_economique as imageeco
from openpyxl import Workbook


class PopulationIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="population_integration_")
        self.addCleanup(self.directory.cleanup)
        self.database = str(Path(self.directory.name) / "fixture.duckdb")
        with duckdb.connect(self.database) as conn:
            conn.execute((ROOT / "preparer_base_duckdb/create_required_duckdb_tables.sql").read_text(encoding="utf-8"))
            conn.execute("INSERT INTO activites VALUES ('A01010101', 'Classe', 'A010101')")
            conn.execute("INSERT INTO secteur_activite VALUES ('A010101', 'Activité', 'A0101')")
            conn.execute("INSERT INTO sous_division_activite VALUES ('A0101', 'Groupe', 'A01')")
            conn.execute("INSERT INTO entreprise (GREF_REGCOM, COD_CLS_ACTI, COD_SECT_ACTI, COD_DIV_ACTI, NOM_ENT, SYS_PRAT) VALUES ('E1', 'INCONNU', 'A010101', 'MAUVAIS', 'Entreprise secteur connu', 'NORMAL')")
            conn.execute("INSERT INTO entreprise (GREF_REGCOM, NOM_ENT, SYS_PRAT) VALUES ('E2', 'Entreprise non renseignée', 'NORMAL')")
            conn.execute("INSERT INTO resultat (GREF_REGCOM, REF_LIG, MNT_NET_EXO) VALUES ('E1', 'XB', '100'), ('E1', 'XC', '50'), ('E2', 'XB', '200')")

    def test_reference_synthese_inclut_la_ligne_non_renseignee(self):
        labels = moteur.secteurs_depuis_duckdb(self.database, self.database, avec_libelle=True)
        self.assertIn("NR00000:Activité non renseignée", labels)
        # Aucune unité artificielle ne demande une feuille de maquette inexistante.
        self.assertEqual(moteur.secteurs_depuis_duckdb(self.database, self.database), ["A010101"])

    def test_images_division_utilisent_la_meme_activite_de_secours(self):
        entreprises = imageeco.load_enterprises_from_duckdb(self.database, "division")
        self.assertEqual(entreprises["Division"].tolist(), ["A01"])
        self.assertEqual(entreprises["Chiffre_Affaire"].tolist(), [100.0])

    def test_images_activite_ne_creent_pas_un_classeur_non_renseigne(self):
        entreprises = imageeco.load_enterprises_from_duckdb(self.database, "activite")
        self.assertEqual(entreprises["Division"].tolist(), ["A010101"])

    def test_image_libelle_caf_correspond_a_la_convention_retenue(self):
        source = Workbook().active
        target = Workbook().active
        imageeco.populate_ratio_sheet(target, source, "Activité", "2024")
        self.assertEqual(target["A23"].value, "Immobilisations nettes")


if __name__ == "__main__":
    unittest.main()
