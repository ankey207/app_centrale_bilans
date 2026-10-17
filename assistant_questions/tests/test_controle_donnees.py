import importlib
import importlib.util
from pathlib import Path
import tempfile
import unittest

from fixtures import base_test, connaissances, entreprise, inserer


class ControleDonnees(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="test_charges_source_")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / "source.duckdb"

    def controle(self):
        self.assertIsNotNone(importlib.util.find_spec("controle_donnees"), "Le contrôle local des charges manque")
        return importlib.import_module("controle_donnees").inspecter_charges(self.base)

    def test_charge_extreme_signalee_et_conservee_dans_le_modele(self):
        con = base_test(self.base)
        entreprise(con, "test")
        inserer(con, "comp_charges", GREF_REGCOM="test", NO_CPTE="RM", MNT_CHRG_EXO="3e24")
        inserer(con, "comp_charges", GREF_REGCOM="test", NO_CPTE="6051", MNT_CHRG_EXO="100")
        con.close()
        avant = self.base.read_bytes()
        r = self.controle()
        self.assertEqual(r.nombre, 1)
        self.assertEqual(r.maximum, 3e24)
        self.assertEqual(r.comptes, ("RM",))
        import duckdb
        with duckdb.connect(str(self.base), read_only=True) as source:
            montant = source.execute("SELECT montant FROM (" + connaissances.modele_charges().sql + ") WHERE compte='RM'").fetchone()[0]
        self.assertEqual(montant, 3e24)
        self.assertEqual(self.base.read_bytes(), avant)

    def test_absence_de_charge_extreme_ne_produit_pas_dalerte(self):
        con = base_test(self.base)
        inserer(con, "comp_charges", GREF_REGCOM="test", NO_CPTE="RM", MNT_CHRG_EXO="1 234,50")
        con.close()
        r = self.controle()
        self.assertEqual(r.nombre, 0)
        self.assertIsNone(r.maximum)
        self.assertEqual(r.comptes, ())

    def test_base_absente_non_creee_par_le_controle(self):
        self.assertIsNotNone(importlib.util.find_spec("controle_donnees"), "Le contrôle local des charges manque")
        module = importlib.import_module("controle_donnees")
        with self.assertRaises(Exception):
            module.inspecter_charges(self.base)
        self.assertFalse(self.base.exists())


if __name__ == "__main__":
    unittest.main()
