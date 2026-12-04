"""configurer_slayer.py signale les données inexploitables au lieu de les ignorer : la construction s'arrête."""

from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fixtures import base_test, connaissances, effectif, entreprise, inserer, postes


class ControlesConstruction(unittest.TestCase):
    def base(self, entreprise_millesimee=False):
        dossier = tempfile.TemporaryDirectory(prefix="test_controles_")
        self.addCleanup(dossier.cleanup)
        chemin = Path(dossier.name) / "source.duckdb"
        con = base_test(chemin, entreprise_millesimee=entreprise_millesimee)
        entreprise(con, "a")
        postes(con, "a", "resultat", XB=100, XI=10)
        effectif(con, "a", 5)
        return chemin, con

    def test_base_propre_sans_anomalie(self):
        chemin, con = self.base()
        con.close()
        self.assertEqual(connaissances.controler_base(chemin), [])

    def test_montant_illisible_signale(self):
        chemin, con = self.base()
        postes(con, "a", "actif", AZ="non renseigné", BZ="1 234,50")  # nombre mal écrit : non corrigé, signalé
        inserer(con, "effectif_interne_salaire", GREF_REGCOM="a", COD_CAT="YE", TOT_EFECT_INT="-")
        con.close()
        problemes = connaissances.controler_base(chemin)
        self.assertEqual(len(problemes), 2)
        self.assertTrue(any(p.startswith("actif.MNT_NET_EXO : 2 montant(s) illisible(s)") and "non renseigné" in p for p in problemes))
        self.assertTrue(any(p.startswith("effectif_interne_salaire.TOT_EFECT_INT") for p in problemes))

    def test_valeurs_non_finies_signalees(self):
        chemin, con = self.base()
        postes(con, "a", "passif", CA="NaN", CP="Infinity", DZ="1e309")
        con.close()
        problemes = connaissances.controler_base(chemin)
        self.assertTrue(any(p.startswith("passif.MNT_NET_EXO : 3 montant(s) illisible(s)") for p in problemes))

    def test_exercice_invalide_signale(self):
        chemin, con = self.base(entreprise_millesimee=True)
        postes(con, "a", "resultat", exercice="748365386", XB=1)
        con.execute("UPDATE entreprise SET AN_EXO = '20x4'")
        entreprise(con, "b", AN_EXO=None)  # fiche sans exercice : rattachée aux dépôts, ce n'est pas une anomalie
        con.close()
        problemes = connaissances.controler_base(chemin)
        self.assertTrue(any(p.startswith("resultat.AN_EXO : 1 ligne(s) sans exercice valide") and "748365386" in p for p in problemes))
        self.assertTrue(any(p.startswith("entreprise.AN_EXO : 1 ligne(s)") for p in problemes))

    def test_construction_interrompue_sans_toucher_au_stockage(self):
        chemin, con = self.base()
        postes(con, "a", "resultat", RK="?")
        con.close()
        stockage = chemin.parent / "slayer.db"
        stockage.write_bytes(b"stockage existant")
        with patch.object(connaissances.config, "BASE_SOURCE", chemin), patch.object(connaissances.config, "STOCKAGE_SLAYER", stockage):
            with self.assertRaises(SystemExit) as arret:
                connaissances.construire()
        self.assertIn("Construction interrompue", str(arret.exception))
        self.assertEqual(stockage.read_bytes(), b"stockage existant")

    def test_ca_negatif_signale_par_exercice(self):
        chemin, con = self.base()
        entreprise(con, "b")
        postes(con, "b", "resultat", XB=-50)
        postes(con, "b", "resultat", exercice="2023", XB=-5, KA=10)
        con.close()
        self.assertEqual(connaissances.chiffres_affaires_negatifs(chemin), [(2024, 1)])


if __name__ == "__main__":
    unittest.main()
