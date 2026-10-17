from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import duckdb
from streamlit.testing.v1 import AppTest

from fixtures import base_test, connaissances, inserer, entreprise


class AvertissementInterface(unittest.TestCase):
    def test_coherence_effectifs_signalee_localement_sans_historique_llm(self):
        with tempfile.TemporaryDirectory(prefix="test_coherence_interface_") as dossier:
            base=Path(dossier)/"source.duckdb"
            con=base_test(base)
            entreprise(con,"test")
            for cat,nombre in [("YA",5),("YB",5),("YC",5),("YD",5),("YE",30),("YF",25),("YG",5)]:
                inserer(con,"effectif_interne_salaire",GREF_REGCOM="test",COD_CAT=cat,TOT_EFECT_INT=nombre)
            con.close()
            app=Path(__file__).resolve().parents[1]/"app.py"
            with patch.object(connaissances.config,"BASE_SOURCE",base):
                at=AppTest.from_file(str(app),default_timeout=30).run()
                self.assertFalse(at.exception)
                self.assertTrue(any("effectifs internes" in w.value for w in at.warning))
                self.assertEqual(at.session_state["historique_llm"],[])
                self.assertEqual(at.session_state["conversation"],[])

    def test_avertissement_local_hors_historique_et_actualise_apres_correction_source(self):
        with tempfile.TemporaryDirectory(prefix="test_interface_charges_") as dossier:
            base = Path(dossier) / "source.duckdb"
            con = base_test(base)
            inserer(con, "comp_charges", GREF_REGCOM="test", NO_CPTE="RM", MNT_CHRG_EXO="3e24")
            con.close()
            app = Path(__file__).resolve().parents[1] / "app.py"
            with patch.object(connaissances.config, "BASE_SOURCE", base):
                at = AppTest.from_file(str(app), default_timeout=30).run()
                self.assertFalse(at.exception)
                self.assertEqual(len(at.warning), 1)
                self.assertIn("3,00e+24", at.warning[0].value)
                self.assertIn("RM", at.warning[0].value)
                self.assertEqual(at.session_state["historique_llm"], [])
                self.assertEqual(at.session_state["conversation"], [])
                with duckdb.connect(str(base)) as con:
                    con.execute("UPDATE comp_charges SET MNT_CHRG_EXO='100'")
                at.run()
                self.assertFalse(at.exception)
                self.assertFalse(at.warning)

    def test_controle_indisponible_affiche_une_alerte_sans_creer_la_base(self):
        with tempfile.TemporaryDirectory(prefix="test_interface_absente_") as dossier:
            base = Path(dossier) / "absente.duckdb"
            app = Path(__file__).resolve().parents[1] / "app.py"
            with patch.object(connaissances.config, "BASE_SOURCE", base):
                at = AppTest.from_file(str(app), default_timeout=30).run()
                self.assertFalse(at.exception)
                self.assertEqual(len(at.warning), 1)
                self.assertFalse(base.exists())


if __name__ == "__main__":
    unittest.main()
